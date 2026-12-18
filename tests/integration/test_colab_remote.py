from pathlib import Path

import pytest

from imagen_cli.application import colab_transport
from imagen_cli.application import remote_service as remote
from imagen_cli.application.container import Container
from imagen_cli.application.session_service import SessionService


@pytest.mark.parametrize("failure", [False, True])
def test_colab_approval_and_replay(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, png_bytes: bytes, failure: bool
) -> None:
    config = tmp_path / "config.json"
    monkeypatch.setattr(remote.i18n, "config_path", lambda: config)
    calls = []

    def probe(session):
        return {"state_mode": "colab", "worker_digest": "worker-1", "gpu": "T4"}

    def submit(session, request, data):
        calls.append((session, request["operation"], data))
        if failure:
            raise remote.RemoteError("unknown", "lost contact")
        return {"status": "succeeded", "output_bytes": data}

    monkeypatch.setattr(colab_transport, "probe", probe)
    monkeypatch.setattr(colab_transport, "submit", submit)
    with Container(workspace=str(tmp_path / "ws")) as container:
        sessions = SessionService(container.repositories, container.artifact_store)
        turn = sessions.create_turn(
            sessions.create_session("demo").id,
            instruction="demo",
            operation="generate",
            resolved_profile_snapshot={},
            model="fixture",
            parameters={},
        )
        image = sessions.save_artifact(turn.id, png_bytes, origin_manifest={"kind": "fixture"})
        status, _ = container.execute("remote colab", {"name": "cloud", "session": "gpu-a"})
        assert status == "succeeded"
        assert remote.status("cloud")["endpoint"] == "colab://gpu-a"
        assert "credential" not in config.read_text()
        args = (
            container.repositories,
            container.artifact_store,
            image.id,
            "cloud",
            "watermark.visible",
        )
        status, preview = remote.run_operation(*args)
        assert status == "approval_required"
        remote.add_colab("cloud", "gpu-b")
        status, updated = remote.run_operation(*args, accept_remote=preview["job_digest"])
        assert status == "approval_required" and not calls
        digest = updated["job_digest"]
        if failure:
            with pytest.raises(remote.RemoteError, match="lost contact"):
                remote.run_operation(*args, accept_remote=digest)
        else:
            assert remote.run_operation(*args, accept_remote=digest)[0] == "succeeded"
        status, replay = remote.run_operation(*args, accept_remote=digest)
        assert status == ("unknown" if failure else "succeeded")
        assert replay["replayed"]
        assert calls == [("gpu-b", "watermark.visible", png_bytes)]


@pytest.mark.parametrize(
    "operation,key", [("watermark.resample", "resample"), ("watermark.video.all", "video_all")]
)
def test_capability_refusal_precedes_upload(monkeypatch, operation, key):
    monkeypatch.setattr(remote, "get", lambda _: {"capabilities": {key: False}})
    with pytest.raises(ValueError, match="does not support"):
        remote.run_operation(None, None, "unread", "cloud", operation)
