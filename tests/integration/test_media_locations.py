from pathlib import Path

import pytest
from jsonschema import validate
from PIL import Image

from imagen_cli.cli.registry import discover
from tests.integration.test_file_first_mode import _counts
from tests.integration.test_local_cli import invoke
from tests.unit.test_video_export import clip as clip


@pytest.fixture
def library(tmp_path):
    workspace = tmp_path / "work"
    code, created = invoke(workspace, "session", "create", "library")
    assert code == 0, created
    return workspace, created["data"]["session"]["id"]


def check_exports(library, source, kind, fmt):
    workspace, session = library
    command = (kind, "export")
    identity = None
    for index in range(2):
        origin = ("--file", str(source)) if not index else ("--artifact", identity)
        target = workspace.parent / f"out{index}.gif"
        before = _counts(workspace)
        code, result = invoke(workspace, *command, *origin, "--to", str(target))
        assert code == 0, result
        assert target.read_bytes().startswith(b"GIF") and not result["data"]["stored"]
        assert _counts(workspace) == before
        validate(result, discover(" ".join(command))["output_schema"])
        code, result = invoke(
            workspace,
            *command,
            *origin,
            "--store",
            "--session",
            session,
            "--format",
            fmt if not index else "gif",
        )
        assert code == 0, result
        validate(result, discover(" ".join(command))["output_schema"])
        data = result["data"]
        identity = data["artifact"]["id"]
        assert data["stored"] and data["session"] == session
        assert data["sha256"] == data["artifact"]["sha256"]
        assert Path(data["path"]).stat().st_size == data["bytes"]
        assert data["width"] == data["artifact"]["width"]
        assert _counts(workspace)["artifact_links"] == index + 1
        assert not list(workspace.parent.rglob("*.imagen.*"))


def test_image_locations(library, tmp_path):
    source = tmp_path / "source.png"
    Image.new("RGB", (16, 16)).save(source)
    check_exports(library, source, "image", "png")


def test_video_locations(library, clip):
    check_exports(library, clip, "video", "mp4")


def test_sheet_locations(library, tmp_path):
    workspace, session = library
    source = tmp_path / "sheet-source.png"
    Image.new("RGB", (16, 16), "red").save(source)
    code, result = invoke(
        workspace, "sheet", "--files", str(source), "--store", "--session", session
    )
    assert code == 0 and result["data"]["stored"], result
    assert not (tmp_path / "sheet-source.imagen.png").exists()
    artifact = result["data"]["artifact"]["id"]
    before = _counts(workspace)
    target = tmp_path / "sheet.png"
    code, result = invoke(workspace, "sheet", "--artifacts", artifact, "--to", str(target))
    assert code == 0 and not result["data"]["stored"] and target.is_file(), result
    assert _counts(workspace) == before


def test_transform_locations(library, tmp_path):
    workspace, session = library
    source = tmp_path / "source.png"
    Image.new("RGB", (16, 16), "red").save(source)
    args = ("transform", "--op", "invert")
    origin = ("--file", str(source))
    for i in range(2):
        before = _counts(workspace)
        target = tmp_path / f"result{i}.png"
        code, result = invoke(workspace, *args, *origin, "--to", str(target))
        assert code == 0 and target.is_file(), result
        assert not result["data"]["stored"] and _counts(workspace) == before
        code, result = invoke(workspace, *args, *origin, "--store", "--session", session)
        assert code == 0 and result["data"]["stored"], result
        assert not (tmp_path / "source.imagen.png").exists()
        assert _counts(workspace)["artifacts"] == i + 1
        origin = ("--artifact", result["data"]["artifact"]["id"])


@pytest.mark.parametrize(
    "command, options", [("matting run", {}), ("superres run", {"model": "realesrgan-x4plus"})]
)
def test_model_locations(library, tmp_path, monkeypatch, command, options):
    from imagen_cli.application import postprocess_worker
    from imagen_cli.application.container import Container

    workspace, session = library
    source = tmp_path / "src.png"
    Image.new("RGB", (16, 16)).save(source)
    monkeypatch.setattr(
        postprocess_worker, "execute", lambda path, *a, **kw: (path.read_bytes(), {})
    )
    with Container(workspace=str(workspace)) as container:
        origin = {"file": str(source)}
        for i in range(2):
            before = _counts(workspace)
            target = tmp_path / f"out{i}.png"
            status, data = container.execute(command, {**origin, **options, "to": str(target)})
            assert status == "succeeded" and target.exists(), data
            assert _counts(workspace) == before
            status, data = container.execute(
                command, {**origin, **options, "store": True, "session": session}
            )
            assert status == "succeeded" and data["stored"], data
            assert not (tmp_path / "src.imagen.png").exists()
            origin = {"artifact": data["artifact"]["id"]}


def test_invalid_library_export(library, tmp_path):
    workspace, session = library
    source = tmp_path / "source.png"
    Image.new("RGB", (16, 16)).save(source)
    for args in [
        ("--session", session),
        ("--format", "png"),
        ("--session", session, "--format", "pdf"),
        ("--session", session, "--format", "png", "--to", str(tmp_path / "x.png")),
    ]:
        code, result = invoke(workspace, "image", "export", "--file", str(source), "--store", *args)
        assert code and not result["ok"], result
    assert _counts(workspace)["artifacts"] == 0
    assert not (tmp_path / "x.png").exists()
