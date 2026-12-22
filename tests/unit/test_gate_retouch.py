from importlib import import_module

import pytest
from PIL import Image

np = pytest.importorskip("numpy")

OPS = import_module("imagen_cli.application.filters_retouch").OPS


def test_reflection_reduces_white_veil_without_darkening_step():
    clean = np.full((31, 41, 3), [40, 80, 120], dtype=np.uint8)
    clean[:, 27:] = 230
    veiled = clean.copy()
    veiled[10:21, 10:15] = 128 + clean[10:21, 10:15] // 2
    out = np.asarray(OPS["dereflect"](Image.fromarray(veiled)))
    assert np.abs(out.astype(float) - clean).sum() < np.abs(veiled.astype(float) - clean).sum()
    assert np.array_equal(out[:, 26:], clean[:, 26:])


def test_faded_ramp_recovers_contrast():
    clean = np.arange(256, dtype=np.uint8)[None, :, None].repeat(3, axis=2)
    faded = clean // 2 + 60
    out = np.asarray(OPS["defade"](Image.fromarray(faded)))
    assert np.abs(out.astype(float) - clean).mean() < 10


@pytest.mark.parametrize("value", [0, 255])
def test_scratch_preserves_crossing_step(value):
    clean = np.full((21, 21, 3), 70, dtype=np.uint8)
    clean[11:] = 180
    damaged = clean.copy()
    damaged[:, 10] = value
    assert np.array_equal(OPS["scratch_repair"](Image.fromarray(damaged)), clean)


def test_inpaint_interpolates_ramp_only_inside_box():
    ramp = np.arange(21, dtype=np.uint8) * 10
    clean = np.broadcast_to(ramp[None, :, None], (21, 21, 3)).copy()
    damaged = clean.copy()
    damaged[8:13, 8:13] = 255
    out = OPS["inpaint"](Image.fromarray(damaged), width=0.25, height=0.25)
    assert np.array_equal(out, clean)


def test_colorize_preserves_luma_and_changes_hue():
    gray = np.arange(256, dtype=np.uint8)[None, :, None].repeat(3, axis=2)
    out = np.asarray(OPS["colorize"](Image.fromarray(gray)))
    assert np.allclose(out @ [0.2126, 0.7152, 0.0722], gray[..., 0], atol=0.51)
    assert out[0, 50, 2] > out[0, 50, 0]
    assert out[0, 160, 0] > out[0, 160, 2]


def test_portrait_smooths_only_selected_area_and_respects_edges():
    skin = np.full((41, 41, 3), [190, 140, 120], dtype=np.uint8)
    skin[:, 12:] = 20
    skin[20, [10, 35]] += 14
    out = np.asarray(OPS["portrait_retouch"](Image.fromarray(skin), x=0.25))
    assert 190 <= out[20, 10, 0] < 204
    assert np.array_equal(out[:, 12:], skin[:, 12:])


@pytest.mark.parametrize("op", OPS.values())
def test_alpha_hidden_colors_identity_and_validation(op):
    data = np.full((17, 17, 4), [120, 90, 75, 128], dtype=np.uint8)
    data[:, 6, 3] = 0
    image = Image.fromarray(data)
    first = np.asarray(op(image))
    assert np.array_equal(first[..., 3], data[..., 3])
    assert np.array_equal(first[:, 6], data[:, 6])
    data[:, 6, :3] = 255
    second = np.asarray(op(Image.fromarray(data)))
    visible = data[..., 3] > 0
    assert np.array_equal(first[visible], second[visible])
    assert op(image, strength=0).tobytes() == image.tobytes()
    assert op(Image.new("RGBA", (1, 1))).tobytes() == bytes(4)
    with pytest.raises(ValueError, match="strength"):
        op(image, strength=float("nan"))
