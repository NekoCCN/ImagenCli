import pytest

from imagen_cli.application import postprocess_service as service
from imagen_cli.application import postprocess_worker as worker
from imagen_cli.application.operator_catalog import get_operator_item


def test_diffusion_catalog_and_execution_contract(tmp_path):
    item = get_operator_item("generative")
    assert item is not None
    params = {p.name: p for p in item.parameters}
    assert set(params["mode"].choices) == {
        "redraw",
        "inpaint",
        "remove",
        "outpaint",
        "restore",
        "upscale",
    }
    steps = item.build_pipeline({"model_dir": str(tmp_path)})
    record = service.resolve_steps(steps)
    assert record[0]["effective_params"]["accept"] is False
    assert worker.default_timeout(steps) == worker.MODEL_TIMEOUT
    assert "generative" in service.NONDETERMINISTIC_OPS


def test_diffusion_batch_requires_consent_even_with_cached_output(tmp_path):
    from imagen_cli.application.processing_batch import run

    source = tmp_path / "input"
    source.mkdir()
    step = {"op": "generative", "params": {"model_dir": str(tmp_path)}}
    with pytest.raises(ValueError, match="accept"):
        run(source, tmp_path / "output", [step])
