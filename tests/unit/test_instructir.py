import pytest
from PIL import Image

from imagen_cli.application import media_ops, operator_catalog


def test_instructir_local_only_and_pinned(tmp_path):
    op = media_ops.OPS["instructir"]
    image = Image.new("RGB", (32, 32))
    with pytest.raises(ValueError, match="accept"):
        op(image, model_dir=str(tmp_path))
    with pytest.raises(ValueError, match="task"):
        op(image, task="unknown", accept=True, model_dir=str(tmp_path))
    (tmp_path / "im_instructir-7d.pt").write_bytes(b"untrusted")
    with pytest.raises(ValueError, match="digest"):
        op(image, accept=True, model_dir=str(tmp_path))
    item = operator_catalog.get_operator_item("instructir")
    assert set(next(p.choices for p in item.parameters if p.name == "task")) == {
        "denoise",
        "derain",
        "dehaze",
        "deblur",
        "lowlight",
    }
