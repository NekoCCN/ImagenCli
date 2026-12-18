import asyncio
from unittest.mock import Mock

import pytest
from jsonschema import ValidationError, validate

from imagen_cli.cli.entrypoint import _parse
from imagen_cli.cli.registry import discover

ART = "art_" + "a" * 32


def test_colab_registration_uses_named_session_without_credentials() -> None:
    args = ["remote", "colab", "gpu", "--session", "existing-1"]
    assert _parse(args)[1] == {"name": "gpu", "session": "existing-1"}
    assert discover("remote colab")["data_schema"] == discover("remote add")["data_schema"]
    for invalid in (args[:3], args[:2] + args[3:], args[:-1] + ["Bad"],
                    args[:2] + ["Bad"] + args[3:], args + ["--credential-ref", "env:KEY"]):
        with pytest.raises(ValidationError):
            _parse(invalid)


@pytest.mark.parametrize("operation", [
    "superres run --model realesrgan-x2plus", "watermark resample --tile 256",
    "watermark video identify", "watermark video metadata --remove",
    "watermark video visible --backend cv2", "watermark video all --include-invisible",
    "watermark video invisible --seed 0",
])
def test_remote_inference_options_and_result(operation: str) -> None:
    args = [*operation.split(), ART, "--remote", "gpu", "--max-seconds", "60"]
    command, params, _ = _parse(args)
    assert params["remote"] == "gpu" and params["max_seconds"] == 60
    assert _parse([*args, "--remote-gpu", "T4"])[1]["remote_gpu"] == "T4"
    assert "accept_remote" not in params
    digest = "b" * 64
    assert _parse([*args, "--accept-remote", digest])[1]["accept_remote"] == digest
    result = {"remote": {}, "remote_job": "rmt_" + "a" * 32, "job_digest": digest, "report": {}}
    if not command.endswith("identify"):
        result["artifact"] = {}
        result["status"] = "succeeded"
        validate({"artifact": {}, "remote_job": result["remote_job"], "job_digest": digest,
                  "replayed": True}, discover(command)["data_schema"])
    validate(result, discover(command)["data_schema"])


@pytest.mark.parametrize("command", ["watermark batch", "watermark video batch"])
def test_batch_directory_is_local(command: str) -> None:
    with pytest.raises(ValidationError):
        _parse([*command.split(), "directory", "--remote", "gpu"])


def test_remote_model_form_is_not_dispatch(tmp_path, monkeypatch):
    pytest.importorskip("textual")
    from PIL import Image
    from textual.widgets import Input, Select

    from imagen_cli.application import remote_service
    from imagen_cli.application.container import Container
    from imagen_cli.cli.tui.app import Deps, WorkbenchApp
    from imagen_cli.cli.tui.model_process import ModelProcessScreen

    monkeypatch.setattr(remote_service, "remotes", lambda: {"gpu": {}})
    path = tmp_path / "source.png"
    Image.new("RGB", (16, 16)).save(path)
    execute = Mock()

    async def run():
        with Container(workspace=str(tmp_path)) as container:
            deps = Deps(container.repositories, container.artifact_store, execute=execute)
            app = WorkbenchApp(deps)
            async with app.run_test() as pilot:
                app._session_choices = Mock(side_effect=AssertionError("local session lookup"))
                app._open_command("remote colab")
                await pilot.pause()
                assert app.screen.query_one("#session", Input).value == ""
                await pilot.press("escape")
                del app._session_choices
                model = ModelProcessScreen(deps, ART, None, path)
                app.push_screen(model)
                await pilot.pause()
                assert model.mode.value == "foreground"
                model.mode.value = "remote:gpu"
                await pilot.pause()
                model.action_apply()
                await pilot.pause()
                assert app.screen.query_one("#remote", Select).value == "gpu"
                assert app.screen.values()["artifact"] == ART
                assert app.screen.values()["accept_remote"] == ""
                execute.assert_not_called()

    asyncio.run(run())
