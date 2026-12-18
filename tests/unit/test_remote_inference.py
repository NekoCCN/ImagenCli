import hashlib
import io
from unittest.mock import Mock

import pytest
from PIL import Image

from imagen_cli.application import remote_service
from imagen_cli.application.container import Container
from imagen_cli.application.session_service import SessionService
from imagen_cli.storage import artifacts

MODEL = "realesrgan-x2plus"
VIDEO = b"\x00\x00\x00\x18ftypisomfixture"


@pytest.fixture
def remote(tmp_path, monkeypatch):
    monkeypatch.setattr(remote_service, "get", lambda name: {"endpoint": "https://test.invalid"})
    submit = Mock()
    monkeypatch.setattr(remote_service, "_submit", submit)
    with Container(workspace=str(tmp_path)) as container:
        yield container, submit


def publish(container, data=None):
    if data is None:
        buffer = io.BytesIO()
        Image.new("RGB", (16, 16)).save(buffer, format="PNG")
        data = buffer.getvalue()
    service = SessionService(container.repositories, container.artifact_store)
    turn = service.create_turn(
        service.create_session("remote").id, instruction="fixture", operation="generate",
        resolved_profile_snapshot={}, model="fixture", parameters={},
    )
    return service.save_artifact(turn.id, data, origin_manifest={"kind": "fixture"}).id


@pytest.mark.parametrize(("command", "operation", "params"), [
    ("superres run", "superres", {"model": MODEL, "tile": 256, "overlap": 8}),
    ("watermark resample", "watermark.resample", {"factor": 0.5, "tile": 128}),
    ("matting run", "matte", {"feather": 2}),
    ("watermark metadata", "watermark.metadata", {}),
])
def test_remote_image_consent(remote, command, operation, params):
    container, submit = remote
    source = publish(container)
    args = {"artifact": source, "remote": "gpu", **params}
    if command == "watermark metadata":
        args["remove"] = True
    status, preview = container.execute(command, args)
    assert status == "approval_required"
    submit.assert_not_called()
    request = preview["request"]
    assert request["operation"] == operation
    if operation == "watermark.resample":
        assert request["normalized_params"]["factor"] == "0.5"
    if operation in {"superres", "watermark.resample"}:
        assert MODEL in request["license"]
    submit.return_value = {"status": "succeeded", "output_bytes":
                           container.artifact_store.get(source).read_bytes()}
    status, result = container.execute(command, {**args, "accept_remote": preview["job_digest"]})
    assert status == "succeeded"
    assert result["artifact"]["id"] != source
    submit.assert_called_once()
    assert params.items() <= submit.call_args.args[2].items()


@pytest.mark.parametrize(("action", "params", "expected"), [
    ("identify", {}, "identify"),
    ("metadata", {}, "identify"),
    ("metadata", {"remove": True}, "metadata"),
    ("visible", {"backend": "auto"}, "visible"),
    ("all", {"include_invisible": True, "seed": 0}, "all"),
    ("invisible", {"fps": 24, "batch_size": 2, "noise_std": 0.1}, "invisible"),
])
def test_remote_video(remote, monkeypatch, action, params, expected):
    container, submit = remote
    probe = Mock(side_effect=lambda data: {
        "width": 64, "height": 32, "media_type": "video/mp4", "byte_size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    })
    monkeypatch.setattr(artifacts, "_video_metadata", probe)
    source = publish(container, VIDEO)
    probe.reset_mock()
    command = "watermark video " + action
    args = {"artifact": source, "remote": "gpu", **params}
    status, preview = container.execute(command, args)
    assert status == "approval_required"
    probe.assert_called_once_with(VIDEO)
    submit.assert_not_called()
    request = preview["request"]
    assert request["operation"] == "watermark.video." + expected
    submit.return_value = {"status": "succeeded", "report": {"ok": True}}
    if expected != "identify":
        submit.return_value["output_bytes"] = VIDEO + b"output"
    status, result = container.execute(command, {**args, "accept_remote": preview["job_digest"]})
    assert status == "succeeded"
    assert submit.call_args.args[2] == (
        {"check_visible": True} if expected == "identify" else
        {} if expected == "metadata" else params
    )
    if expected == "identify":
        assert result["report"] == {"ok": True} and "artifact" not in result
    else:
        assert result["artifact"]["media_type"] == "video/mp4"
        probe.assert_called_with(VIDEO + b"output")


def test_remote_rejects_unsupported_destinations_and_async(remote):
    container, submit = remote
    source = publish(container)
    args = {"model": MODEL, "remote": "gpu"}
    for extra in ({"file": "local.png"}, {"artifact": source, "to": "result.png"}):
        status, result = container.execute("superres run", {**args, **extra})
        assert status == "validation_error" and "--remote" in result["error"]["detail"]
    container.options = container.options.model_copy(update={"async_": True})
    status, result = container.execute("matting run", {"artifact": source, "remote": "gpu"})
    assert status == "validation_error" and "--async" in result["error"]["detail"]
    submit.assert_not_called()


REMOTE_COMMANDS = {
    "superres run": ["--model", MODEL], "matting run": [],
    "watermark identify": [], "watermark metadata": [], "watermark visible": [],
    "watermark erase": ["--region", "0,0,2,2"], "watermark classify": [],
    "watermark all": ["--accept-license"], "watermark invisible": ["--accept-license"],
    "watermark resample": [], "watermark video identify": [], "watermark video metadata": [],
    "watermark video visible": [], "watermark video all": [], "watermark video invisible": [],
}


def test_gpu_surface_matches_remote_commands():
    from imagen_cli.cli.registry import COMMANDS, discover

    for command in COMMANDS:
        properties = discover(command)["input_schema"]["properties"]
        expected = command in REMOTE_COMMANDS
        assert ("remote_gpu" in properties) == ("remote" in properties) == expected


@pytest.mark.parametrize("command", REMOTE_COMMANDS)
def test_gpu_probe_only_after_digest_match(remote, monkeypatch, command):
    from imagen_cli.cli.entrypoint import _parse

    container, submit = remote
    monkeypatch.setattr(remote_service.settings, "memory_limit", lambda: None)
    monkeypatch.setattr(artifacts, "_video_metadata", lambda data: {
        "width": 64, "height": 32, "media_type": "video/mp4", "byte_size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    })
    source = publish(container, VIDEO if " video " in command else None)
    record = {"endpoint": "https://test.invalid", "gpu_vendor": "modal", "gpu_name": "NVIDIA L4"}
    monkeypatch.setattr(remote_service, "get", lambda name: record)
    events = []

    def probe(*args):
        assert not container.repositories.list("remote_jobs")
        events.append("probe")
        return record

    def upload(*args, **kwargs):
        events.append("upload")
        assert kwargs["required_gpu"] == "modal:L4"
        return {"status": "unknown"}

    submit.side_effect = upload
    monkeypatch.setattr(remote_service, "_meta", probe)
    argv = [*command.split(), source, *REMOTE_COMMANDS[command], "--remote", "gpu",
            "--remote-gpu", "L4"]
    parsed, args, _ = _parse(argv)
    assert parsed == command and args["remote_gpu"] == "L4"
    status, plan = container.execute(command, args)
    assert status == "approval_required" and plan["request"]["gpu"] == "modal:L4"
    assert container.execute(command, {**args, "accept_remote": "0" * 64})[0] == "approval_required"
    assert not events and not container.repositories.list("remote_jobs")
    container.execute(command, _parse([*argv, "--accept-remote", plan["job_digest"]])[1])
    assert events == ["probe", "upload"]
