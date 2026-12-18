"""Exercise the asset guide's previews through dispatch, without installing or building."""

import json
from pathlib import Path

import pytest
from jsonschema import validate

from imagen_cli.cli.entrypoint import main
from imagen_cli.cli.registry import discover


def test_worker_build_preserves_runtime(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    args = ["deploy", "build", "--tag", "0.1.20", "--image", "img:gpu", "--matting-runtime", "gpu"]
    assert main([*args, "--agent", "--workspace", str(tmp_path)]) == 6
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "approval_required"
    assert result["data"]["plan"]["matting_runtime"] == "gpu"
    validate(result, discover("deploy build")["output_schema"])


def test_video_dependency_preview(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    extras = "visible,video,diffusion"
    args = ["watermark", "setup", "--extras", extras, "--agent", "--workspace", str(tmp_path)]
    assert main(args) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["data"]["installed"] is False
    assert any(f"[{extras}]" in package for package in result["data"]["packages"])
