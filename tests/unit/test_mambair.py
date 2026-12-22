import pytest

from imagen_cli.application import superres


def test_remote_mamba_requires_torch_and_verified_weights(tmp_path, monkeypatch):
    from imagen_cli.remote import worker_cli

    monkeypatch.setenv("IMAGEN_MODEL_DIR", str(tmp_path))
    monkeypatch.setattr(superres, "available_providers", lambda: [])
    monkeypatch.setattr(worker_cli, "_usable", lambda module: module == "torch")
    name = "mambair-denoise-25"
    path = superres.weights_path(name)
    path.write_bytes(b"invalid")
    assert not worker_cli._probe()["capabilities"][f"superres:{name}"]
    monkeypatch.setattr(superres, "ensure_weights", lambda model, **kw: path)
    capabilities = worker_cli._probe()["capabilities"]
    assert capabilities[f"superres:{name}"] and capabilities["superres"]
    assert not capabilities["resample"]


@pytest.mark.parametrize("model", ["mambair-denoise-25", "mambair-jpeg-30"])
def test_mamba_requires_pinned_cpu_weights(model, tmp_path, monkeypatch):
    monkeypatch.setenv("IMAGEN_MODEL_DIR", str(tmp_path))
    path = superres.weights_path(model)
    assert path.suffix == ".pt"
    path.write_bytes(b"not a state dict")
    assert superres._doctor_model(None, "cuda") is None
    with pytest.raises(ValueError, match="digest|checksum|SHA"):
        superres.ensure_weights(model)
    with pytest.raises(ValueError, match="CPU"):
        superres._make_runner(model, backend="cuda", device=None, accept=False)
    assert superres.install(model)["models"][0]["target"] == str(path)
