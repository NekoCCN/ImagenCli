"""Configured foreground waits reach HTTP without adding create retries."""

import base64
import json
from pathlib import Path
from unittest.mock import Mock

import httpx
import pytest

from imagen_cli.application.container import Container
from imagen_cli.cli.commands import postprocess
from imagen_cli.cli.entrypoint import _parse
from imagen_cli.cli.usage import UsageError
from imagen_cli.execution.configured import ConfiguredAdapter
from tests.integration.test_approved_execution import execute, service, setup
from tests.integration.test_local_cli import invoke


def test_plan_execute_accepts_explicit_timeout():
    _, _, options = _parse(["plan", "execute", "pln_" + "1" * 32, "--timeout", "240"])
    assert options.timeout == 240


@pytest.mark.parametrize("args", [
    ("transform", "--op", "invert"),
    ("superres", "run", "--model", "realesrgan-x2plus"),
    ("matting", "run"),
])
@pytest.mark.parametrize(("flags", "expected"), [
    (("--timeout", "0.25"), 0.25),
    (("--timeout=1.5",), 1.5),
    (("--timeout=0",), 0),
    ((), None),
])
def test_cli_local_timeout_is_forwarded_to_processing(tmp_path, monkeypatch, args, flags, expected):
    from io import StringIO

    from imagen_cli.cli.entrypoint import main

    process = Mock(return_value=("succeeded", {}))
    monkeypatch.setattr(postprocess, "transform_", process)
    out = StringIO()
    code = main([
        "--workspace", str(tmp_path / "ws"), "--output", "json", "--no-interactive",
        *flags, *args, "--file", str(tmp_path / "input.png"),
    ], stdout=out, stderr=StringIO())
    assert code == 0, out.getvalue()
    process.assert_called_once()
    assert process.call_args.kwargs["timeout"] == expected


@pytest.mark.parametrize("value", ["-0.25", "nan", "inf", "86400.01"])
def test_cli_rejects_invalid_local_timeout_before_workspace_init(tmp_path, value):
    workspace = tmp_path / "unused"
    code, data = invoke(workspace, "transform", "--file", "input.png", "--op", "invert",
                        f"--timeout={value}")
    assert code == 2
    assert data["status"] == "validation_error"
    assert not workspace.exists()


@pytest.mark.parametrize("args", [
    ("job", "wait", "job_" + "1" * 32),
    ("batch", "wait", "bat_" + "1" * 32),
    ("plan", "execute", "pln_" + "1" * 32),
])
@pytest.mark.parametrize("flags", [("--timeout", "1.5"), ("--timeout=0",)])
def test_shared_timeout_remains_a_positive_integer(args, flags):
    with pytest.raises(UsageError, match="--timeout"):
        _parse([*args, *flags])


def test_configured_timeout_reaches_single_http_dispatch(tmp_path, png_bytes, monkeypatch):
    sent = []

    def respond(request):
        sent.append(request)
        assert request.extensions["timeout"] == {
            "connect": 10.0, "read": 240.0, "write": 60.0, "pool": 60.0,
        }
        return httpx.Response(200, json={"data": [
            {"b64_json": base64.b64encode(png_bytes).decode()},
        ]})

    monkeypatch.setenv("IMAGEN_TEST_KEY", "fixture-secret")
    monkeypatch.setattr(httpx, "HTTPTransport", lambda **kwargs: httpx.MockTransport(respond))
    with Container(workspace=str(tmp_path)) as container:
        plan, _, validator, executor, _, ids = setup(container, png_bytes)
        container.repositories.update("profiles", "offline", {
            "credential_ref": "env:IMAGEN_TEST_KEY", "model_default": "image-model",
        })
        executor.adapter = ConfiguredAdapter(container.repositories, timeout=240)
        result = execute(service(container, validator, executor), plan, ids)
        assert result["status"] == "succeeded"
        assert execute(service(container, validator, executor), plan, ids) == result
        assert len(sent) == 1
        assert json.loads(sent[0].content)["model"] == "image-model"


def test_cli_execution_returns_usable_artifact_paths(tmp_path, png_bytes, monkeypatch):
    from tests.integration.test_approved_execution import OfflineAdapter
    from tests.support import capability

    with Container(workspace=str(tmp_path)) as container:
        plan, _, _, _, _, _ = setup(container, png_bytes)
        container.repositories.insert("capabilities", capability(
            parameter_schema={"type": "object", "properties": {"count": {"const": 1}},
                              "additionalProperties": False},
            continuation_strategy="none",
        ))
        adapter = OfflineAdapter(png_bytes)
        monkeypatch.setattr(
            ConfiguredAdapter, "create", lambda self, request: adapter.create(request),
        )
        status, data = container.execute("plan execute", {"plan_id": plan.id})
        assert status == "succeeded"

        assert Path(data["artifacts"][0]["path"]).read_bytes() == png_bytes
        assert container.execute("plan execute", {"plan_id": plan.id}) == (status, data)
        assert len(adapter.requests) == 1
