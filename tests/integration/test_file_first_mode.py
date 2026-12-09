"""File-first mode: local processing without the database by default.

These tests drive the real CLI in a subprocess (network disabled by the
harness) against a temporary workspace, and assert the store boundary:
processing a --file writes a sibling file and leaves every table empty,
while --store --session is the explicit opt-in that files a copy.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from PIL import Image

from tests.integration.test_local_cli import invoke


def _seed(tmp_path: Path) -> tuple[Path, Path, Path]:
    source = tmp_path / "photo.png"
    other = tmp_path / "photo2.png"
    Image.new("RGB", (8, 8), "red").save(source)
    Image.new("RGB", (8, 8), "blue").save(other)
    return tmp_path / "work", source, other


def _counts(workspace: Path) -> dict[str, int]:
    database = workspace / "state.sqlite3"
    if not database.is_file():
        return {}
    connection = sqlite3.connect(database)
    try:
        return {
            table: connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
            for table in ("artifacts", "turns", "jobs", "sessions", "artifact_links")
        }
    finally:
        connection.close()


def test_transform_file_default_writes_sibling_and_stores_nothing(tmp_path):
    workspace, source, _ = _seed(tmp_path)
    code, result = invoke(workspace, "transform", "--file", str(source), "--op", "invert")
    assert code == 0, result
    data = result["data"]
    assert data["mode"] == "file"
    assert data["provider"] == "local"
    assert data["stored"] is False
    output = Path(data["path"])
    assert output.is_file()
    assert output.name == "photo.imagen.png"
    assert output.read_bytes() != source.read_bytes()
    # The database boundary: the workspace may exist, but nothing was filed.
    counts = _counts(workspace)
    assert counts.get("artifacts", 0) == 0
    assert counts.get("turns", 0) == 0
    assert counts.get("jobs", 0) == 0
    assert counts.get("artifact_links", 0) == 0


def test_transform_file_store_requires_a_session(tmp_path):
    workspace, source, _ = _seed(tmp_path)
    out = tmp_path / "kept.png"
    code, result = invoke(
        workspace, "transform", "--file", str(source), "--op", "invert",
        "--to", str(out), "--store",
    )
    assert code != 0
    assert "session" in result["error"]["message"]


def test_transform_file_store_files_the_result_in_the_session(tmp_path):
    workspace, source, _ = _seed(tmp_path)
    code, created = invoke(workspace, "session", "create", "file-first")
    assert code == 0, created
    out = tmp_path / "kept.png"
    code, result = invoke(
        workspace, "transform", "--file", str(source), "--op", "invert",
        "--to", str(out), "--store", "--session", "file-first",
    )
    assert code == 0, result
    data = result["data"]
    assert data["stored"] is True
    assert data["artifact"]["save_state"] == "published"
    assert out.is_file()
    counts = _counts(workspace)
    assert counts["artifacts"] == 1
    assert counts["artifact_links"] == 1
    # File mode never creates turns or jobs, even when storing.
    assert counts["turns"] == 0
    assert counts["jobs"] == 0


def test_transform_file_refuses_to_overwrite(tmp_path):
    workspace, source, _ = _seed(tmp_path)
    out = tmp_path / "taken.png"
    out.write_bytes(b"keep me")
    code, result = invoke(
        workspace, "transform", "--file", str(source), "--op", "invert",
        "--to", str(out),
    )
    assert code != 0
    assert out.read_bytes() == b"keep me"


def test_compare_and_sheet_accept_files_without_storing(tmp_path):
    workspace, source, other = _seed(tmp_path)
    code, compared = invoke(
        workspace, "compare", "--file", str(source), "--second-file", str(other),
    )
    assert code == 0, compared
    assert compared["data"]["files"] == [str(source), str(other)]
    sheet_out = tmp_path / "sheet.png"
    code, sheet = invoke(
        workspace, "sheet", "--files", str(source), "--files", str(other),
        "--to", str(sheet_out),
    )
    assert code == 0, sheet
    assert sheet["data"]["stored"] is False
    assert sheet_out.is_file()
    counts = _counts(workspace)
    assert counts.get("artifacts", 0) == 0


def test_matting_file_local_provider_writes_file(tmp_path, monkeypatch):
    """Local matting on a --file goes through the shared transform pipeline."""
    from imagen_cli.application.container import Container
    from imagen_cli.cli.commands import postprocess

    workspace, source, _ = _seed(tmp_path)
    captured: dict = {}

    def fake(repositories, store, artifact=None, **kwargs):
        captured.update(kwargs, artifact=artifact)
        return "succeeded", {"mode": "file", "stored": False}

    monkeypatch.setattr(postprocess, "transform_", fake)
    with Container(workspace=str(workspace)) as container:
        status, _ = container.execute("matting run", {
            "file": str(source), "provider": "local",
        })
    assert status == "succeeded"
    assert captured["file"] == str(source)
    assert captured["op_name"] == "matte"


def test_matting_remote_provider_rejects_file_mode(tmp_path):
    from imagen_cli.application.container import Container

    workspace, source, _ = _seed(tmp_path)
    with Container(workspace=str(workspace)) as container:
        status, data = container.execute("matting run", {
            "file": str(source), "provider": "remote", "remote": "salad",
        })
    assert status == "validation_error"
    assert "remote" in data["error"]["detail"]
