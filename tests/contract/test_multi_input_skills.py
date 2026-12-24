import hashlib
import json
import re
import shlex
import socket
from pathlib import Path

import pytest
from PIL import Image

from imagen_cli.cli.entrypoint import main

BUNDLED = Path(__file__).resolve().parents[2] / "src" / "imagen_cli" / "bundled_skills"


def test_edit_examples_freeze_subject_before_background_for_one_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(socket, "socket", lambda *a, **kw: pytest.fail("network forbidden"))
    workspace = ["--workspace", str(tmp_path / "work"), "--agent"]
    profile = shlex.split(
        "profile set studio --provider openai --family images "
        "--base-url https://gateway.example/v1 "
        "--model-default gpt-image-2 --credential-ref env:TEST_KEY"
    )
    assert main(profile + workspace) == 0
    assert main(["session", "create", "poster", *workspace]) == 0
    capsys.readouterr()
    hashes = []
    for name, color in [("first image.png", "red"), ("background.png", "blue")]:
        Image.new("RGB", (32, 32), color).save(name)
        hashes.append(hashlib.sha256(Path(name).read_bytes()).hexdigest())

    skill = (BUNDLED / "imagen/SKILL.md").read_text(encoding="utf-8")
    guide = (BUNDLED / "imagen/references/workflows.md").read_text(encoding="utf-8")
    requests = [json.loads(block) for block in re.findall(r"```json\n(.*?)```", guide, re.S)]
    edits = [request for request in requests if request.get("operation") == "edit"]
    assert edits, "missing edit JSON example"
    Path("edit.json").write_text(json.dumps(edits[0]), encoding="utf-8")
    Path("prompt.txt").write_text(edits[0]["prompt"], encoding="utf-8")
    commands = [
        shlex.split(line)[1:]
        for text in (skill, guide)
        for line in text.replace("\\\n", " ").splitlines()
        if line.startswith(("imagen edit ", "imagen generate "))
        and ("--input " in line or "--input-json edit.json" in line)
    ]
    assert {
        (args[0], option)
        for args in commands
        for option in args
        if option in {"--prompt", "--prompt-file", "--input-json"}
    } == {
        ("edit", "--prompt"),
        ("generate", "--prompt"),
        ("edit", "--prompt-file"),
        ("edit", "--input-json"),
    }
    for args in commands:
        assert "--dry-run" in args and "--async" not in args
        assert main([*args, "--workspace", str(tmp_path / "work")]) == 0
        result = json.loads(capsys.readouterr().out)
        assert result["ok"] and result["status"] == "planned" and result["error"] is None
        plan = result["data"]["plan"]
        assert plan["operation"] == "edit"
        assert plan["target_snapshot"]["profile_identity"] == "studio"
        assert plan["model"] == "gpt-image-2"
        assert plan["input_hashes"] == hashes
        assert plan["normalized_parameters"]["count"] == 1
