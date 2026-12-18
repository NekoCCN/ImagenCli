import hashlib
import json
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

import pytest

from imagen_cli.application import colab_transport as transport
from imagen_cli.remote import worker_cli

DATA = b"original"
PARAM = "'); raise Exception('injected') #"
JOB = {
    "schema_version": 1,
    "job_digest": "a" * 64,
    "max_seconds": 20,
    "input_sha256": hashlib.sha256(DATA).hexdigest(),
    "operation": "matte",
    "params": {"label": PARAM},
}


@pytest.fixture
def cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    calls: list[str] = []
    monkeypatch.chdir(tmp_path)
    content = tmp_path / "content"
    content.mkdir()
    sentinel = content / "unrelated"
    sentinel.touch()
    monkeypatch.setenv("IMAGEN_API_KEY", "never-forward")
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/tmp/test-keyring")

    def run(args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        assert args[0] == "colab" and args[2:4] == ["-s", "gpu-1"]
        assert "IMAGEN_API_KEY" not in kwargs["env"]
        assert kwargs["env"]["DBUS_SESSION_BUS_ADDRESS"] == "unix:path=/tmp/test-keyring"
        assert 0 < kwargs["timeout"] <= 60
        assert kwargs["check"] and kwargs["stdin"] == subprocess.DEVNULL
        calls.append(args[1])
        fault = (tmp_path / "fault").read_text() if Path("fault").exists() else ""
        if args[1] == "exec":
            assert args[4] == "-f" and args[6] == "--timeout" and float(args[7]) > 0
            if fault == "timeout":
                raise subprocess.TimeoutExpired(args, 1, output=b"/private/token")
            code = Path(args[5]).read_text()
            assert PARAM not in code and "gpu-1" not in code
            assert "/content/" in code
            exec(code.replace("/content/", f"{content.as_posix()}/"), {})
        elif args[1] == "rm":
            target = Path(args[4]).relative_to("/content")
            assert target.parent == Path(".") and target.name.startswith("imagen-")
            (content / target).unlink(missing_ok=True)
        else:
            assert args[1] in {"upload", "download"}
            upload = args[1] == "upload"
            local = Path(args[4 if upload else 5])
            remote = content / Path(args[5 if upload else 4]).relative_to("/content")
            if upload:
                assert not remote.exists()
                shutil.copyfile(local, remote)
                if fault == "input" and remote.read_bytes() == DATA:
                    remote.write_bytes(b"tampered")
            else:
                shutil.copyfile(remote, local)
                if fault == "output" and local.read_bytes() == b"result":
                    local.write_bytes(b"alter!")
                if fault in {"status", "size"} and local.suffix == ".json":
                    payload = json.loads(local.read_bytes())
                    payload.update({"status": "running"} if fault == "status" else {"size": 1})
                    local.write_text(json.dumps(payload))
        return subprocess.CompletedProcess(args, 0)

    def matte(source: Path, output: Path, params: dict[str, Any]) -> dict[str, Any]:
        assert source.read_bytes() == DATA and params == JOB["params"]
        assert output.parent == source.parent and output.suffix == ".png"
        output.write_bytes(b"result")
        return {"status": "succeeded", "report": {"model": "test", "path": "/private/token"}}

    monkeypatch.setattr(worker_cli, "_matte", matte)
    monkeypatch.setattr(subprocess, "run", run)
    return calls


def test_probe(cli: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        worker_cli,
        "_probe",
        lambda: {
            "status": "succeeded",
            "cuda": True,
            "gpu_name": "Tesla T4",
            "gpu_vram_mb": 15360,
            "capabilities": {"matte": True},
        },
    )
    meta = transport.probe("gpu-1")
    assert meta["state_mode"] == "colab" and meta["gpu"] and meta["worker_digest"]
    assert meta["gpu_name"] == "Tesla T4" and meta["gpu_vram_mb"] == 15360
    assert meta["capabilities"] == {"matte": True}
    assert cli.count("exec") == 1


def test_gpu_checked_in_session(cli: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(worker_cli, "gpu_info", lambda: {"gpu_name": "Tesla T4"})
    job = dict(JOB, required_gpu="colab:L4")
    assert transport.submit("gpu-1", job, DATA)["status"] == "failed"
    job["required_gpu"] = "colab:T4"
    assert transport.submit("gpu-1", job, DATA)["output_bytes"] == b"result"


def test_round_trip(cli: list[str]) -> None:
    for _ in range(2):
        result = transport.submit("gpu-1", JOB, DATA)
        assert result["status"] == "succeeded" and result["output_bytes"] == b"result"
        assert result["report"]["model"] == "test" and "/private" not in repr(result)
        assert "job_id" not in result and "provider_job_id" not in result
        assert list(Path("content").iterdir()) == [Path("content/unrelated")]
    assert cli.count("exec") == 2


def test_report_only(cli: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        worker_cli,
        "_identify",
        lambda source: {
            "status": "succeeded",
            "report": {"marked": False},
        },
    )
    result = transport.submit("gpu-1", dict(JOB, operation="watermark.identify"), DATA)
    assert result["report"] == {"marked": False} and not result.get("output_bytes")


@pytest.mark.parametrize("kind", ["identify", "metadata", "visible", "all", "invisible"])
def test_video(cli: list[str], monkeypatch: pytest.MonkeyPatch, kind: str) -> None:
    def video(source: Path, *args: Any) -> dict[str, Any]:
        assert source.suffix == ".mp4" and source.read_bytes() == DATA
        if kind == "identify":
            assert args == (JOB["params"],)
        else:
            assert args[0].suffix == ".mp4"
            args[0].write_bytes(b"video")
        return {"status": "succeeded", "report": {"kind": kind}}

    monkeypatch.setattr(worker_cli, "_video_" + kind, video)
    result = transport.submit("gpu-1", dict(JOB, operation="watermark.video." + kind), DATA)
    assert result["report"] == {"kind": kind}
    assert result.get("output_bytes") == (None if kind == "identify" else b"video")
    assert list(Path("content").iterdir()) == [Path("content/unrelated")]


@pytest.mark.parametrize("operation", ["superres", "watermark.resample"])
def test_registered_image_operations(
    cli: list[str],
    monkeypatch: pytest.MonkeyPatch,
    operation: str,
) -> None:
    monkeypatch.setattr(worker_cli, "OPERATIONS", worker_cli.OPERATIONS | {operation})
    handle = worker_cli.handle

    def fake(request: dict[str, Any]) -> dict[str, Any]:
        assert request["operation"] == operation
        return handle(dict(request, operation="matte"))

    monkeypatch.setattr(worker_cli, "handle", fake)
    result = transport.submit("gpu-1", dict(JOB, operation=operation), DATA)
    assert result["output_bytes"] == b"result"


def test_probe_failure_is_sanitized(cli: list[str]) -> None:
    Path("fault").write_text("timeout")
    with pytest.raises(ValueError, match="probe failed") as error:
        transport.probe("gpu-1")
    assert "/private" not in str(error.value) and cli.count("exec") == 1


def test_deadline_includes_uploads(cli: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    clock = iter([0, 1, 12])
    monkeypatch.setattr(time, "monotonic", lambda: next(clock, 21))
    assert transport.submit("gpu-1", JOB, DATA)["status"] == "unknown"
    assert cli == ["upload", "upload"]


@pytest.mark.parametrize("fault", ["timeout", "input", "output", "status", "size"])
def test_fail_closed(cli: list[str], fault: str) -> None:
    Path("fault").write_text(fault)
    result = transport.submit("gpu-1", JOB, DATA)
    assert result["status"] in {"failed", "unknown"} and not result.get("output_bytes")
    if fault == "timeout":
        assert result["status"] == "unknown"
    assert cli.count("exec") == 1 and "/private" not in repr(result)
    assert list(Path("content").iterdir()) == [Path("content/unrelated")]


def test_reject_before_upload(cli: list[str]) -> None:
    for session in ("", "-s", "A", "a\n", "a" * 33):
        with pytest.raises(ValueError):
            transport.probe(session)
    for field in (
        {"input": "/etc/passwd"},
        {"operation": "watermark.batch"},
        {"operation": "watermark.video.batch"},
        {"max_seconds": 0},
        {"input_sha256": "b" * 64},
    ):
        with pytest.raises(ValueError):
            transport.submit("gpu-1", {**JOB, **field}, DATA)
    assert not cli
