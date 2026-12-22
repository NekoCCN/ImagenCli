"""Model contracts at the local catalog and ONNX session boundaries."""

import hashlib
import sys
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from imagen_cli.application import matting, superres


@pytest.mark.parametrize(
    ("family", "model", "license_id", "task", "scale"),
    [
        (superres, "apisr-rrdb-x2", "GPL-3.0", "upscale", 2),
        (superres, "apisr-grl-x4", "GPL-3.0", "upscale", 4),
        (superres, "overexposure-compact", "CC-BY-4.0", "exposure", 1),
        (superres, "underexposure-compact", "CC-BY-4.0", "exposure", 1),
        (superres, "skin-contrast", "CC0-1.0", "skin-contrast", 1),
        (matting, "birefnet-hr-matting", "MIT", "matting", 1),
    ],
)
def test_pinned_models_require_consent(
    family, model, license_id, task, scale, tmp_path, monkeypatch
):
    monkeypatch.setenv("IMAGEN_MODEL_DIR", str(tmp_path))
    rows = {row["model"]: row for row in family.catalog()["models"]}
    row = rows[model]
    assert (row["license"], row["task"], row["scale"]) == (license_id, task, scale)
    assert row["downloadable"] and row["state"] == "missing"
    assert len(bytes.fromhex(row["sha256"])) == 32
    with pytest.raises(ValueError, match="accept=true"):
        family.ensure_weights(model)
    assert not list(tmp_path.iterdir())


def _fake_session(family, model, run, tmp_path, monkeypatch):
    monkeypatch.setenv("IMAGEN_MODEL_DIR", str(tmp_path))
    family.weights_path(model).write_bytes(b"test")
    monkeypatch.setitem(family.MANIFEST[model], "sha256", hashlib.sha256(b"test").hexdigest())
    monkeypatch.setattr(superres, "_preflight_onnx", lambda data: None)
    session = SimpleNamespace(
        get_inputs=lambda: [SimpleNamespace(name="image", shape=[1, 3, "h", "w"])],
        get_providers=lambda: ["CPUExecutionProvider"],
        run=run,
    )
    runtime = SimpleNamespace(
        get_available_providers=session.get_providers,
        InferenceSession=lambda *args, **kwargs: session,
    )
    monkeypatch.setitem(sys.modules, "onnxruntime", runtime)


@pytest.mark.parametrize(
    ("model", "scale", "multiple"), [("apisr-rrdb-x2", 2, 4), ("apisr-grl-x4", 4, 8)]
)
def test_apisr_pads_and_crops_even_one_pixel_edge_tiles(
    model, scale, multiple, tmp_path, monkeypatch
):
    def run(outputs, feeds):
        x = feeds["image"]
        assert all(side >= multiple and side % multiple == 0 for side in x.shape[2:])
        return [x.repeat(scale, axis=2).repeat(scale, axis=3)]

    _fake_session(superres, model, run, tmp_path, monkeypatch)
    source = Image.new("RGBA", (9, 3), (255, 0, 0, 127))
    result, _ = superres.upscale(source, model=model, backend="cpu", tile=8, overlap=0)
    assert result.size == (9 * scale, 3 * scale)
    assert result.getpixel((result.width - 1, 0)) == (255, 0, 0, 127)


@pytest.mark.parametrize(
    ("model", "side"), [("birefnet-lite", 1024), ("birefnet-hr-matting", 2048)]
)
def test_matting_only_applies_sigmoid_to_logits(model, side, tmp_path, monkeypatch):
    def run(outputs, feeds):
        assert feeds["image"].shape == (1, 3, side, side)
        return [np.array([[[[0.0, 0.5, 1.0]]]], dtype=np.float32)]

    _fake_session(matting, model, run, tmp_path, monkeypatch)
    runner, _ = matting._make_runner(model, backend="cpu", accept=False)
    alpha = runner(Image.new("RGB", (3, 1)))
    expected = [0.5, 0.62245933, 0.73105858] if model == "birefnet-lite" else [0, 0.5, 1]
    np.testing.assert_allclose(alpha, [expected], atol=1e-6)
