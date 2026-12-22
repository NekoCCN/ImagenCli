from importlib import import_module

import pytest
from PIL import Image, ImageFilter

np = pytest.importorskip("numpy")
repair = import_module("imagen_cli.application.filters_repair")


@pytest.mark.parametrize("op", ["derain", "desnow"])
def test_weather_removal_preserves_edges_and_coverage(op):
    from imagen_cli.application.media_ops import OPS

    base = np.full((52, 60, 4), [40, 68, 91, 180], dtype=np.uint8)
    base[:, 30:, :3] += 70
    base[:, 48, :3] = 220
    base[:4, :, 3] = 0
    noisy = base.copy()
    if op == "derain":
        for y in range(12, 27):
            noisy[y, 10 + y // 3, :3] += 105
    else:
        noisy[12:15, 13:16, :3] = 244
    result = np.asarray(OPS[op](Image.fromarray(noisy)))
    assert np.array_equal(result[..., 3], base[..., 3])
    assert np.array_equal(result[:, 28:], base[:, 28:])
    assert (
        np.mean(abs(result.astype(float) - base)) < np.mean(abs(noisy.astype(float) - base)) * 0.5
    )
    noisy[:4, :, :3] = 255
    assert np.array_equal(np.asarray(OPS[op](Image.fromarray(noisy)))[4:], result[4:])


def test_deblur_recovers_blurred_bars_and_regularization_limits_gain() -> None:
    target = np.full((12, 48, 3), 40, dtype=np.uint8)
    target[:, 10:14] = target[:, 28:32] = 215
    blurred = Image.fromarray(target).filter(ImageFilter.GaussianBlur(1.2))
    image = np.asarray(blurred, dtype=float)
    restored = np.asarray(repair.OPS["rl_deblur"](blurred), dtype=float)
    damped = np.asarray(repair.OPS["rl_deblur"](blurred, regularization=0.5), dtype=float)
    assert np.mean((restored - target) ** 2) < np.mean((image - target) ** 2)
    assert np.max(abs(damped - image)) < np.max(abs(restored - image))


def test_soft_shadow_lifts_shaded_patch_without_dimming_lit_areas() -> None:
    pixels = np.full((9, 80, 3), (200, 160, 120), dtype=np.uint8)
    pixels[:, 30:50] //= 2
    pixels[:, 40] = 0
    out = np.asarray(repair.OPS["soft_shadow"](Image.fromarray(pixels), radius=16))
    assert np.all(out[4, 39] > pixels[4, 39])
    assert abs(float(out[4, 39, 0]) / out[4, 39, 2] - 5 / 3) < 0.02
    assert np.array_equal(out[:, :30], pixels[:, :30])
    assert np.array_equal(out[:, 40], pixels[:, 40])


def test_decontamination_favors_matching_opaque_side_of_color_edge() -> None:
    pixels = np.array([[[255, 0, 0, 255], [255, 96, 96, 128], [0, 0, 255, 255]]], dtype=np.uint8)
    out = np.asarray(repair.OPS["alpha_decontaminate"](Image.fromarray(pixels)))
    assert out[0, 1, 0] >= 250
    assert max(out[0, 1, 1:3]) < 80
    assert np.array_equal(out[:, ::2], pixels[:, ::2])


def test_decontamination_leaves_isolated_translucency_alone() -> None:
    image = Image.new("RGBA", (4, 1), (100, 30, 185, 127))
    image.putpixel((1, 0), (255, 150, 0, 127))
    assert repair.OPS["alpha_decontaminate"](image).tobytes() == image.tobytes()


def test_color_regions_separate_local_modes_without_global_palette() -> None:
    pixels = np.full((3, 15, 3), (201, 50, 20), dtype=np.uint8)
    pixels[:, 3] = (209, 50, 20)
    pixels[:, 7:11] = (25, 50, 202)
    pixels[:, 11:] = (210, 50, 20)
    out = np.asarray(repair.OPS["color_regions"](Image.fromarray(pixels), radius=2))
    assert 201 < out[1, 3, 0] < 209
    assert np.array_equal(out[:, 7:], pixels[:, 7:])


@pytest.mark.parametrize("name", repair.OPS)
def test_repairs_preserve_alpha_and_ignore_invisible_rgb(name: str) -> None:
    pixels = np.full((6, 7, 4), (160, 110, 60, 255), dtype=np.uint8)
    pixels[:, :3] = (60, 80, 115, 96)
    pixels[:, 3] = (255, 0, 0, 0)
    altered = pixels.copy()
    altered[:, 3, :3] = (0, 255, 0)
    op = repair.OPS[name]

    def render(frame):
        source = np.concatenate((frame, frame), axis=1) if name == "hdr_pair" else frame
        return np.asarray(op(Image.fromarray(source)))

    out = render(pixels)
    other = render(altered)
    assert np.array_equal(out[..., 3], pixels[..., 3])
    assert np.array_equal(out[:, 3], pixels[:, 3])
    visible = pixels[..., 3] > 0
    assert np.array_equal(out[visible], other[visible])


@pytest.mark.parametrize(
    "name, key, value",
    [
        ("rl_deblur", "sigma", 0),
        ("rl_deblur", "iterations", True),
        ("rl_deblur", "regularization", -0.1),
        ("soft_shadow", "radius", 129),
        ("soft_shadow", "strength", float("nan")),
        ("alpha_decontaminate", "radius", 1.5),
        ("alpha_decontaminate", "strength", 1.1),
        ("color_regions", "radius", 0),
        ("color_regions", "threshold", 0),
        ("color_regions", "iterations", 9),
    ],
)
def test_invalid_parameters(name: str, key: str, value: float) -> None:
    with pytest.raises(ValueError, match=key):
        repair.OPS[name](Image.new("RGBA", (1, 1)), **{key: value})
