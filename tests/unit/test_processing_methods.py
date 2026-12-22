import pytest
from PIL import Image

from imagen_cli.application import media_ops, operator_catalog


def test_featured_is_a_subset_and_methods_are_distinguishable():
    recipes = operator_catalog.browse_entries()
    assert 0 < sum(operator_catalog.featured(e["key"]) for e in recipes) < len(recipes)
    entries = operator_catalog.browse_entries(include_aliases=True)
    labels = {e["key"]: e["name"] for e in entries}
    assert labels["guided_smooth"] != labels["side_window"]
    assert labels["guided_smooth"].split(" | ")[0] == labels["side_window"].split(" | ")[0]


def test_side_window_preserves_step_and_ignores_hidden_color():
    np = pytest.importorskip("numpy")
    pixels = np.full((16, 24, 4), 255, dtype=np.uint8)
    pixels[:, :12, :3] = 30
    pixels[:, 12:, :3] = 215
    pixels[3:6, 4:8, 3] = 0
    pixels[3:6, 4:8, :3] = [255, 0, 0]
    out = media_ops.OPS["side_window"](Image.fromarray(pixels))
    assert np.array_equal(out, pixels)


def test_light_curve_preserves_endpoints_and_channel_ratios():
    pytest.importorskip("numpy")
    im = Image.new("RGBA", (3, 1))
    im.putdata([(0, 0, 0, 0), (32, 64, 128, 71), (255, 255, 255, 255)])
    out = media_ops.OPS["light_curve"](im, amount=0.5, iterations=1)
    assert out.getpixel((1, 0)) == (40, 80, 160, 71)
    for x in (0, 2):
        assert out.getpixel((x, 0)) == im.getpixel((x, 0))


@pytest.mark.parametrize(
    "op,params", [("light_curve", {"iterations": 9}), ("side_window", {"radius": 0})]
)
def test_limits(op, params):
    pytest.importorskip("numpy")
    with pytest.raises(ValueError):
        media_ops.OPS[op](Image.new("RGB", (1, 1)), **params)
