from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from imagen_cli.application import image_export


def export(source: Path, target: Path, **options: Any) -> dict[str, Any]:
    status, data = image_export.export_images({"file": source, "to": target, **options})
    assert status == "succeeded"
    return data


@pytest.fixture
def still(tmp_path: Path) -> Path:
    path = tmp_path / "input.png"
    Image.new("RGBA", (32, 16), (20, 40, 60, 80)).save(path)
    return path


@pytest.mark.parametrize("fmt", "tga qoi jp2 ppm pcx ico pdf".split())
def test_formats(still: Path, fmt: str) -> None:
    target = still.with_suffix("." + fmt)
    report = export(still, target)
    assert report["format"] == fmt
    if fmt == "pdf":
        assert target.read_bytes().startswith(b"%PDF-")
        return
    with Image.open(target) as image:
        assert image.size == (32, 16)
        assert image.format == ("JPEG2000" if fmt == "jp2" else fmt.upper())
        if fmt in {"ppm", "pcx"}:
            assert image.getpixel((0, 0)) == (181, 188, 194)
        else:
            assert image.convert("RGBA").getpixel((0, 0)) == (20, 40, 60, 80)


def test_budget_per_file(tmp_path: Path) -> None:
    folder = tmp_path / "in"
    folder.mkdir()
    for side in (128, 256):
        Image.effect_noise((side, side), 60).save(folder / f"{side}.png")
    status, result = image_export.export_images(
        {"directory": folder, "to": tmp_path / "out", "format": "jpg", "max_percent": 25.5}
    )
    assert status == "succeeded"
    for item in result["items"]:
        size = Path(item["source"]).stat().st_size
        assert item["input_bytes"] == size
        assert item["bytes"] <= size * 0.255
        assert item["saved_percent"] == round(100 * (size - item["bytes"]) / size, 2)


@pytest.mark.parametrize(
    ("alpha", "expected"),
    [
        ("keep", 80),
        ("invert", 175),
        ("remove", 255),
        ("red", 20),
        ("green", 40),
        ("blue", 60),
        ("luma", 36),
    ],
)
def test_alpha(still: Path, alpha: str, expected: int) -> None:
    target = still.with_name("out.png")
    export(still, target, alpha=alpha)
    with Image.open(target) as image:
        assert image.convert("RGBA").getpixel((0, 0)) == (20, 40, 60, expected)


def test_mask_and_extract(still: Path) -> None:
    mask = still.with_name("mask.png")
    target = still.with_name("out.png")
    export(still, mask, alpha="extract")
    with Image.open(mask) as image:
        assert image.convert("RGBA").getpixel((0, 0)) == (80, 80, 80, 255)
    export(still, target, alpha="mask", alpha_mask=mask, opacity=50, width=16)
    with Image.open(target) as image:
        assert image.size == (16, 8)
        assert image.getchannel("A").getextrema() == (40, 40)


@pytest.fixture
def animation(tmp_path: Path) -> Path:
    path = tmp_path / "source.png"
    first = Image.new("RGBA", (16, 8), "red")
    second = Image.new("RGBA", first.size)
    second.paste("blue", (8, 0, 16, 8))
    first.save(path, save_all=True, append_images=[second], duration=[80, 130], loop=3)
    return path


@pytest.mark.parametrize("fmt", ["gif", "apng", "webp"])
def test_animation_roundtrip(animation: Path, fmt: str) -> None:
    target = animation.with_name("out." + fmt)
    export(animation, target, animated=True, width=8, resample="nearest")
    with Image.open(target) as image:
        assert image.size == (8, 4) and image.info["loop"] == 3
        for index, duration in enumerate([80, 130]):
            image.seek(index)
            pixels = image.convert("RGBA")
            assert image.info["duration"] == duration
            assert pixels.getchannel("A").getpixel((0, 0)) == (255 if index == 0 else 0)
            assert pixels.getchannel(index * 2).tobytes()[7] > 220
    final = animation.with_name("final.png")
    export(target, final, animated=True, duration_ms=40, loop=0)
    with Image.open(final) as image:
        image.seek(1)
        assert image.info["duration"] == 40 and image.info["loop"] == 0
    single = animation.with_name("frame.png")
    export(target, single, frame=1)
    with Image.open(single) as image:
        assert not getattr(image, "is_animated", False)
        assert image.convert("RGBA").getchannel("B").tobytes()[7] > 220


@pytest.mark.parametrize(
    ("fmt", "options"),
    [
        ("jpg", {"max_percent": 1}),
        ("jpg", {"max_percent": 95, "max_bytes": 4096}),
        ("png", {"max_percent": 50}),
        ("png", {"alpha": "mask"}),
        ("png", {"opacity": 101}),
        ("png", {"frame": 2}),
        ("png", {"duration_ms": 10}),
        ("png", {"loop": 1}),
        ("jpg", {"animated": True}),
        ("gif", {"animated": True, "frame": 0}),
        ("ico", {"width": 257, "enlarge": True}),
    ],
)
def test_invalid(still: Path, fmt: str, options: dict[str, Any]) -> None:
    target = still.with_name("out." + fmt)
    with pytest.raises(ValueError):
        export(still, target, **options)
    assert not target.exists()


def test_animation_caps(animation: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = animation.with_name("out.gif")
    for key, limit in [("MAX_FRAMES", 1), ("MAX_ANIMATION_PIXELS", 200)]:
        with monkeypatch.context() as patch:
            patch.setattr(image_export, key, limit)
            with pytest.raises(ValueError):
                export(animation, target, animated=True)
            assert not target.exists()


def test_oriented_mask_before_resize(still: Path) -> None:
    mask = still.with_name("mask.png")
    target = still.with_name("out.png")
    Image.new("L", (16, 8), 128).save(mask)
    with pytest.raises(ValueError):
        export(still, target, alpha="mask", alpha_mask=mask, width=16)
    assert not target.exists()
    exif = Image.Exif()
    exif[274] = 6
    oriented = still.with_name("oriented.png")
    Image.new("RGB", (16, 32), "red").save(oriented, exif=exif)
    export(still, target, alpha="mask", alpha_mask=oriented, width=16)
    with Image.open(target) as image:
        assert image.getchannel("A").getextrema() == (76, 76)


def test_apng_poster_is_not_a_frame(tmp_path: Path) -> None:
    path = tmp_path / "poster.png"
    target = tmp_path / "frame.png"
    frames = [Image.new("RGB", (8, 8), color) for color in ("red", "blue")]
    Image.new("RGB", (8, 8), "yellow").save(
        path, save_all=True, default_image=True, append_images=frames, duration=[90, 150]
    )
    export(path, target, frame=0)
    with Image.open(target) as image:
        assert image.convert("RGB").getpixel((0, 0)) == (255, 0, 0)
    animated = tmp_path / "out.gif"
    export(path, animated, animated=True)
    with Image.open(animated) as image:
        assert getattr(image, "n_frames", 0) == 2
        assert image.info["duration"] == 90
