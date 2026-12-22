import numpy as np
import pytest
from PIL import Image

from imagen_cli.application.filters_spatial import OPS


def test_instance_labels_separate_same_color_objects_and_ignore_noise():
    image = Image.new("RGBA", (32, 24), "black")
    image.paste("red", (2, 3, 10, 11))
    image.paste("red", (10, 11, 20, 21))
    image.putpixel((25, 5), (255, 0, 0, 255))
    labels = OPS["instance_labels"](image, seed_x=0.5, seed_y=0.5, min_area=4)
    assert labels.getpixel((3, 4)) == (1, 1, 1, 255)
    assert labels.getpixel((13, 15)) == (2, 2, 2, 255)
    assert labels.getpixel((25, 5)) == (0, 0, 0, 255)


def test_metric_depth_in_both_views_and_occlusions() -> None:
    left = np.random.default_rng(12).integers(0, 256, (32, 64, 4), dtype=np.uint8)
    left[..., 3] = 255
    left[8, 24, 3] = 120
    right = np.zeros_like(left)
    right[:16, :-4] = left[:16, 4:]
    right[16:, :-8] = left[16:, 8:]
    right[:, -4:] = (24, 31, 53, 255)
    right[6:12, 35:40, 3] = 0
    pair = np.concatenate((left, right), axis=1)
    # 100 px * 100 mm / (4 or 8 px) = 2500 or 1250 mm.
    output = OPS["stereo_depth"](
        Image.fromarray(pair),
        focal_px=100,
        baseline_mm=100,
        max_depth_mm=5000,
        max_disparity=12,
    )
    result = np.asarray(output)
    np.testing.assert_array_equal(result[..., 3], pair[..., 3])
    np.testing.assert_array_equal(result[pair[..., 3] == 0], pair[pair[..., 3] == 0])
    for start in (0, 64):
        assert (result[4:12, start + 14 : start + 28, :3] == 128).all()
        assert (result[20:28, start + 14 : start + 28, :3] == 64).all()
    assert not result[8, 41, :3].any()
    assert not result[8, :4, :3].any()
    assert not result[8, -4:, :3].any()


def test_no_depth_for_flat_or_zero_disparity() -> None:
    view = np.random.default_rng(22).integers(0, 256, (16, 48, 3), dtype=np.uint8)
    view[:8] = 90
    result = OPS["stereo_depth"](Image.fromarray(np.tile(view, (1, 2, 1))))
    assert result.mode == "RGB" and result.getbbox() is None


@pytest.mark.parametrize(
    "name,params",
    [
        ("object_segment", {"threshold": float("nan")}),
        ("object_segment", {"seed_y": 1.1}),
        ("stereo_depth", {"baseline_mm": 0}),
        ("stereo_depth", {"focal_px": float("inf")}),
        ("stereo_depth", {"max_depth_mm": -1}),
        ("stereo_depth", {"radius": True}),
        ("stereo_depth", {"max_disparity": 2.5}),
    ],
)
def test_bad_parameters(name, params):
    with pytest.raises(ValueError, match=next(iter(params))):
        OPS[name](Image.new("RGB", (128, 16)), **params)


def test_bad_geometry_and_bounds() -> None:
    for size in ((33, 16), (64, 2), (4, 16)):
        with pytest.raises(ValueError):
            OPS["stereo_depth"](Image.new("RGB", size))
    for op in OPS.values():
        with pytest.raises(ValueError, match="pixel"):
            op(Image.new("L", (4096, 4096)))


def test_segment_selects_only_seed_component_and_preserves_coverage() -> None:
    pixels = np.zeros((15, 21, 4), dtype=np.uint8)
    pixels[..., 3] = 255
    pixels[3:12, 2:18, :3] = (200, 20, 30)
    pixels[5, 10] = (205, 20, 30, 127)
    pixels[:, 7] = (200, 20, 30, 0)
    result = np.asarray(OPS["object_segment"](Image.fromarray(pixels)))
    expected = pixels.copy()
    expected[:, :7, :3] = 0
    expected[3:12, 8:18, :3] = 255
    np.testing.assert_array_equal(result, expected)
    other = OPS["object_segment"](Image.fromarray(pixels), seed_x=0.2)
    assert other.getpixel((4, 7)) == (255, 255, 255, 255)
    assert other.getpixel((10, 7)) == (0, 0, 0, 255)
    with pytest.raises(ValueError, match="seed"):
        OPS["object_segment"](Image.fromarray(pixels), seed_x=0.35)
