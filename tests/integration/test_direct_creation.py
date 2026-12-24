import base64
import io
import json
from pathlib import Path

import httpx
import pytest
from jsonschema import validate
from PIL import Image

from imagen_cli.application.container import Container
from imagen_cli.cli.entrypoint import main
from imagen_cli.cli.registry import discover
from tests.contract.test_parameter_alignment import OPENAI, seed
from tests.integration.test_local_cli import invoke


@pytest.mark.parametrize("command", ["generate", "edit"])
def test_direct_single_request_dispatches_once(tmp_path, monkeypatch, png_bytes, command):
    workspace, _ = seed(tmp_path, OPENAI)
    sent = []

    def respond(request):
        sent.append(request)
        return httpx.Response(
            200, json={"data": [{"b64_json": base64.b64encode(png_bytes).decode()}]}
        )

    monkeypatch.setenv("IMAGEN_KEY", "offline-only")
    monkeypatch.setattr(httpx, "HTTPTransport", lambda **kw: httpx.MockTransport(respond))
    args = [
        command,
        "--session",
        "poster",
        "--prompt",
        "poster",
        "--workspace",
        str(workspace),
        "--agent",
    ]
    if command == "edit":
        first, second = tmp_path / "1.jpg", tmp_path / "2.png"
        Image.new("RGB", (3, 3), "red").save(first)
        second.write_bytes(png_bytes)
        args.extend(["--input", str(first), "--input", str(second)])
    out = io.StringIO()
    code = main(args, stdout=out, stderr=io.StringIO())
    result = json.loads(out.getvalue())
    assert code == 0 and result["status"] == "succeeded", result
    validate(result, discover(command)["output_schema"])
    assert Path(result["data"]["artifacts"][0]["path"]).read_bytes() == png_bytes
    assert len(sent) == 1
    if command == "edit":
        assert sent[0].content.index(first.read_bytes()) < sent[0].content.index(png_bytes)
    with Container(workspace=str(workspace)) as container:
        (approval,) = container.repositories.list("approvals")
        assert approval["state"] == "consumed"
        status, _ = container.execute("plan execute", {"plan_id": approval["plan_id"]})
        assert status == "succeeded" and len(sent) == 1


def test_batch_requires_yes_before_dispatch(tmp_path, monkeypatch, png_bytes):
    workspace, _ = seed(tmp_path, OPENAI)
    batch = tmp_path / "batch.json"
    batch.write_text(
        json.dumps(
            {
                "requests": [
                    {
                        "schema_version": 1,
                        "operation": "generate",
                        "session": "poster",
                        "prompt": "test",
                    }
                ]
            }
        )
    )
    code, result = invoke(workspace, "batch", "submit", "--input-json", str(batch))
    assert code == 6 and result["status"] == "approval_required"
    assert "--yes" in result["error"]["message"]
    with Container(workspace=str(workspace)) as container:
        assert not container.repositories.list("jobs")
        assert not container.repositories.list("plans")

    sent = []

    def respond(request):
        sent.append(request)
        return httpx.Response(
            200, json={"data": [{"b64_json": base64.b64encode(png_bytes).decode()}]}
        )

    monkeypatch.setenv("IMAGEN_KEY", "offline-only")
    monkeypatch.setattr(httpx, "HTTPTransport", lambda **kw: httpx.MockTransport(respond))
    out = io.StringIO()
    code = main(
        [
            "batch",
            "submit",
            "--input-json",
            str(batch),
            "--yes",
            "--agent",
            "--workspace",
            str(workspace),
        ],
        stdout=out,
        stderr=io.StringIO(),
    )
    assert code == 0, out.getvalue()
    assert len(json.loads(out.getvalue())["data"]["children"]) == len(sent) == 1


def test_no_selected_provider_requests_profile(tmp_path):
    workspace = tmp_path / "work"
    assert invoke(workspace, "session", "create", "blank")[0] == 0
    code, result = invoke(workspace, "generate", "--session", "blank", "--prompt", "image")
    assert code and "--profile" in result["error"]["message"]
    with Container(workspace=str(workspace)) as container:
        assert not container.repositories.list("jobs")


def test_switching_profile_does_not_send_the_previous_model(tmp_path):
    workspace, _ = seed(tmp_path, OPENAI)
    code, _ = invoke(
        workspace,
        "profile",
        "set",
        "other",
        "--provider",
        "gemini",
        "--family",
        "generate_content",
        "--base-url",
        "https://example.test/v1beta",
        "--credential-ref",
        "env:OFFLINE_ONLY",
        "--model-default",
        "gemini-3-pro-image",
    )
    assert code == 0
    code, result = invoke(
        workspace,
        "generate",
        "--session",
        "poster",
        "--profile",
        "other",
        "--prompt",
        "poster",
        "--dry-run",
    )
    assert code == 0 and result["data"]["plan"]["model"] == "gemini-3-pro-image"
