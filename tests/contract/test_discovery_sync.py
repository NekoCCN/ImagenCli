import io
import json
from pathlib import Path

import pytest
from jsonschema import ValidationError, validate

from imagen_cli.application import matting
from imagen_cli.cli.entrypoint import _parse, main
from imagen_cli.cli.registry import discover
from imagen_cli.cli.usage import UsageError


@pytest.mark.parametrize("command", ["matting models", "matting install", "deploy secret set"])
def test_offline_success_matches_discovery(command: str, tmp_path: Path) -> None:
    args = command.split()
    if command == "deploy secret set":
        key = tmp_path / "key"
        key.write_text("offline-example")
        args.extend(["--name", "example", "--key-file", str(key)])
    args.extend(["--workspace", str(tmp_path), "--output", "json", "--no-interactive"])
    out = io.StringIO()
    assert main(args, stdout=out, stderr=io.StringIO()) == 0
    response = json.loads(out.getvalue())
    assert response["ok"]
    validate(response, discover(command)["output_schema"])
    with pytest.raises(ValidationError):
        validate({**response["data"], "unexpected": True}, discover(command)["data_schema"])


def test_matting_doctor_reports_local_and_hosted_backends(monkeypatch: pytest.MonkeyPatch) -> None:
    from imagen_cli.application.matting_api import MODELS

    monkeypatch.setattr(matting, "available_providers", lambda: [])
    monkeypatch.delenv("REPLICATE_API_TOKEN", raising=False)
    schema = discover("matting doctor")["data_schema"]
    validate(matting.doctor(), schema)
    for model in MODELS:
        validate(matting.doctor(model), schema)


@pytest.mark.parametrize(
    ("command", "data"),
    [
        ("tui", {}),
        ("skills", {"skills": [], "available": []}),
        ("matting fetch", {"model": "a", "path": "b", "bytes": 10, "sha256": "c"}),
        ("matting run", {"artifact": {}, "source": "art_example", "report": {}}),
        ("matting run", {"job": {}, "remote_job": "job", "job_digest": "hash", "replayed": True}),
        (
            "deploy status",
            {"vendor": "modal", "name": "a", "endpoint": "b", "meta": {}, "warnings": []},
        ),
        (
            "deploy update",
            {
                "vendor": "salad",
                "name": "a",
                "image": "b",
                "state": None,
                "renamed": False,
                "readyz": 200,
            },
        ),
        (
            "deploy build",
            {
                "image": "a",
                "tag": "b",
                "target": "worker",
                "pushed": False,
                "manifest_normalized": False,
            },
        ),
        ("deploy remove", {"vendor": "modal", "action": "stop", "app": "a", "stopped": True}),
    ],
)
def test_command_result_shapes(command: str, data: dict[str, object]) -> None:
    schema = discover(command)["data_schema"]
    validate(data, schema)
    with pytest.raises(ValidationError):
        validate({**data, "unexpected": True}, schema)


def test_transform_artifact_flag_matches_positional_and_rejects_duplicates() -> None:
    artifact = "art_" + "a" * 32
    args = ["transform", "--op", "grayscale"]
    assert _parse([*args, "--artifact", artifact]) == _parse([*args, artifact])
    with pytest.raises(UsageError):
        _parse([*args, artifact, "--artifact", artifact])


def test_watermark_timeout_only_for_operations_using_shared_timeout() -> None:
    args = ["art_" + "a" * 32, "--timeout", "10"]
    assert _parse(["watermark", "identify", *args])[2].timeout == 10
    with pytest.raises(UsageError):
        _parse(["watermark", "invisible", *args])
