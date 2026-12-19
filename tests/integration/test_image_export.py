import io
import json
from pathlib import Path

import pytest
from jsonschema import validate
from PIL import Image

from imagen_cli.cli.entrypoint import main
from imagen_cli.cli.human import render
from imagen_cli.cli.registry import discover
from tests.integration.test_local_cli import invoke, seed_job


def export(root, *args):
    out = io.StringIO()
    code = main(
        [
            "--workspace",
            str(root / "work"),
            "--en",
            "image",
            "export",
            *map(str, args),
            "--output=json",
        ],
        stdout=out,
        stderr=io.StringIO(),
    )
    result = json.loads(out.getvalue())
    assert result["ok"] == (code == 0)
    return result


@pytest.mark.parametrize("fmt", ["PNG", "JPEG", "BMP", "TIFF", "GIF", "WEBP", "AVIF"])
def test_export_bytes(tmp_path, fmt):
    Image.init()
    if fmt not in Image.SAVE:
        pytest.skip("encoder unavailable")
    source = tmp_path / "in.png"
    exif = Image.Exif()
    exif[274], exif[315] = 6, "private"
    Image.new("RGBA", (40, 20), (0, 0, 0, 0)).save(source, exif=exif)
    target = tmp_path / ("out." + fmt.lower())
    options = {
        "PNG": ["--png-compression", 9],
        "WEBP": ["--lossless"],
        "JPEG": ["--background", "#ff0000", "--quality", 95],
    }
    result = export(tmp_path, "--file", source, "--to", target, *options.get(fmt, []))
    assert result["ok"], result
    validate(result, discover("image export")["output_schema"])
    assert result["data"]["bytes"] == target.stat().st_size
    assert str(target) in render(result)
    with Image.open(target) as image:
        assert image.format == fmt and image.size == (20, 40)
        assert 315 not in image.getexif() and 274 not in image.getexif()
        if fmt == "JPEG":
            assert image.getpixel((0, 0))[0] >= 250
        elif fmt != "BMP":
            assert image.convert("RGBA").getpixel((0, 0))[3] == 0
    before = target.read_bytes()
    assert not export(tmp_path, "--file", source, "--to", target)["ok"]
    assert target.read_bytes() == before


@pytest.mark.parametrize(
    ("args", "size"),
    [
        ("--percent 12.5", (10, 5)),
        ("--width 20", (20, 10)),
        ("--height 12", (24, 12)),
        ("--max-edge 200", (80, 40)),
        ("--max-edge 30", (30, 15)),
        ("--width 160 --enlarge", (160, 80)),
        ("--width 20 --height 20", (20, 10)),
        ("--width 20 --height 20 --fit cover", (20, 20)),
        ("--width 20 --height 20 --fit pad", (20, 20)),
        ("--width 20 --height 20 --fit stretch", (20, 20)),
    ],
)
def test_geometry(tmp_path, args, size):
    source = tmp_path / "in.png"
    Image.new("RGB", (80, 40), "red").save(source)
    result = export(
        tmp_path, "--file", source, "--format", "png", "--resample", "nearest", *args.split()
    )
    assert result["ok"], result
    with Image.open(result["data"]["path"]) as image:
        assert image.size == size
        if "pad" in args:
            assert image.convert("RGBA").getpixel((0, 0))[3] == 0


def test_cap_and_invalid_options(tmp_path):
    source, target = tmp_path / "in.png", tmp_path / "out.jpg"
    Image.effect_noise((200, 200), 60).save(source)
    args = ["--file", source, "--to", target]
    for flags in [
        "--max-bytes 1",
        "--lossless",
        "--format png",
        "--quality 101",
        "--width 40000 --height 40000 --fit pad",
        "--height 1 --percent 20",
    ]:
        assert not export(tmp_path, *args, *flags.split())["ok"]
        assert not target.exists()
    result = export(tmp_path, *args, "--max-bytes", 9000)
    assert result["ok"] and target.stat().st_size <= 9000
    assert 1 <= result["data"]["quality"] < 85
    with Image.open(target) as image:
        assert image.size == (200, 200)


def test_directory_conflicts_and_animation(tmp_path):
    folder, dest = tmp_path / "inputs", tmp_path / "outputs"
    (folder / "sub").mkdir(parents=True)
    image = Image.new("RGB", (3, 3))
    image.save(folder / "a.png")
    image.save(folder / "a.jpg")
    image.save(folder / "sub/b.png")
    image.save(folder / "anim.gif", save_all=True, append_images=[Image.new("RGB", (3, 3), "red")])
    (folder / "bad.png").write_bytes(b"corrupt")
    args = ["--directory", folder, "--recursive", "--format", "png", "--to"]
    assert not export(tmp_path, *args, folder / "out")["ok"]
    result = export(tmp_path, *args, dest)
    assert result["status"] == "partial_success", result
    validate(result, discover("image export")["output_schema"])
    assert result["data"]["failed"] == 4 and result["data"]["succeeded"] == 1
    assert "anim.gif" in render(result)
    assert (dest / "sub/b.png").is_file() and not (dest / "a.png").exists()
    assert not (dest / "anim.png").exists()


def test_artifact_export(tmp_path: Path):
    workspace = tmp_path / "work"
    job = seed_job(workspace, staging=True)
    assert invoke(workspace, "job", "reconcile", job)[0] == 0
    target = tmp_path / "out.bmp"
    code, result = invoke(workspace, "image", "export", "art_" + "1" * 32, "--to", str(target))
    assert code == 0, result
    assert target.read_bytes().startswith(b"BM")


def test_alpha_mapping_and_size_ratio_through_cli(tmp_path):
    source = tmp_path / "source.png"
    Image.new("RGBA", (8, 10), (37, 100, 200, 150)).save(source)
    alpha = export(tmp_path, "--file", source, "--alpha", "red", "--format", "png")
    assert alpha["ok"], alpha
    validate(alpha, discover("image export")["output_schema"])
    with Image.open(alpha["data"]["path"]) as result:
        assert result.getpixel((1, 1)) == (37, 100, 200, 37)
    noise = tmp_path / "noise.png"
    Image.effect_noise((256, 256), 65).save(noise)
    result = export(tmp_path, "--file", noise, "--max-percent", 30, "--format", "jpeg")
    assert result["ok"], result
    data = result["data"]
    assert data["input_bytes"] == noise.stat().st_size
    assert Path(data["path"]).stat().st_size <= 0.3 * data["input_bytes"]
    assert data["saved_percent"] >= 70


def test_explicit_animation_preserves_frames_through_cli(tmp_path):
    source = tmp_path / "animated.gif"
    Image.new("RGB", (24, 16), "red").save(
        source,
        save_all=True,
        append_images=[Image.new("RGB", (24, 16), "blue")],
        duration=[100, 200],
        loop=3,
    )
    result = export(tmp_path, "--file", source, "--animated", "--format", "png", "--percent", 50)
    assert result["ok"], result
    validate(result, discover("image export")["output_schema"])
    with Image.open(result["data"]["path"]) as im:
        assert im.size == (12, 8) and im.n_frames == 2 and im.info["loop"] == 3
        im.seek(1)
        assert im.info["duration"] == 200


def test_recursive_export_refuses_linked_output_ancestor(tmp_path):
    folder, dest = tmp_path / "inputs", tmp_path / "outputs"
    (folder / "sub/deep").mkdir(parents=True)
    dest.mkdir()
    (dest / "sub").symlink_to(folder, target_is_directory=True)
    Image.new("RGB", (3, 2)).save(folder / "sub/deep/example.png")
    result = export(tmp_path, "--directory", folder, "--recursive", "--format", "jpg", "--to", dest)
    assert result["status"] == "failed"
    assert result["data"]["failed"] == 1
    assert not (folder / "deep").exists()
    validate(result, discover("image export")["output_schema"])


def test_cover_uses_bounded_crop(tmp_path, monkeypatch):
    source, target = tmp_path / "wide.png", tmp_path / "out.png"
    Image.new("RGB", (32000, 2), "blue").save(source)
    resize = Image.Image.resize

    def bounded_resize(image, size, *args, **kwargs):
        assert size[0] * size[1] <= 128 * 128
        return resize(image, size, *args, **kwargs)

    monkeypatch.setattr(Image.Image, "resize", bounded_resize)
    result = export(
        tmp_path,
        "--file",
        source,
        "--to",
        target,
        "--width",
        128,
        "--height",
        128,
        "--fit",
        "cover",
        "--enlarge",
    )
    assert result["ok"], result
    with Image.open(target) as image:
        assert image.size == (128, 128)


def test_palette_png_alpha_survives_metadata_strip(tmp_path):
    source, target = tmp_path / "indexed.png", tmp_path / "out.png"
    indexed = Image.new("P", (3, 1))
    indexed.putpalette([255, 0, 0, 0, 255, 0, 0, 0, 255])
    indexed.putdata([0, 1, 2])
    indexed.save(source, transparency=bytes([0, 127, 255]))
    result = export(tmp_path, "--file", source, "--to", target)
    assert result["ok"], result
    with Image.open(target) as image:
        assert image.convert("RGBA").getchannel("A").tobytes() == bytes([0, 127, 255])
