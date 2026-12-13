import io
import json

from imagen_cli.cli.entrypoint import main
from tests.integration.test_local_cli import invoke


def test_promptscript_status_preserves_machine_types(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    args = ("--scope", "project", "--target", "promptscript", "--skill", "imagen", "--agent")
    workspace = tmp_path / "work"
    for installed in (False, True):
        if installed:
            assert invoke(workspace, "skills", "install", *args)[0] == 0
        code, result = invoke(workspace, "skills", "list", *args)
        assert code == 0, result
        (row,) = result["data"]["skills"]
        assert row["installed"]["project"]["promptscript"] is installed
        assert row["installed_version"]["project"]["promptscript"] == (
            row["version"] if installed else None
        )
        assert row["update_available"]["project"]["promptscript"] is False


def test_targets_and_uninstall_cli(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    for command in ("install", "uninstall"):
        out = io.StringIO()
        code = main(
            [
                "skills",
                command,
                "--target",
                "codex",
                "--target",
                "cline",
                "--skill",
                "imagen",
                "--agent",
                "--no-interactive",
            ],
            stdout=out,
            stderr=io.StringIO(),
        )
        payload = json.loads(out.getvalue())
        assert code == 0, payload
        assert payload["status"] == "succeeded"
    assert not (tmp_path / ".agents/skills/imagen").exists()
