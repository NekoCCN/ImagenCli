from pathlib import Path

import pytest
from jsonschema import ValidationError, validate
from PIL import Image

from imagen_cli.application import superres, watermark_service
from imagen_cli.application.container import Container
from imagen_cli.application.session_service import SessionService
from imagen_cli.cli.entrypoint import _parse
from imagen_cli.cli.registry import discover
from tests.integration.test_file_first_mode import _counts
from tests.unit.test_video_export import clip as clip


@pytest.fixture
def execute(tmp_path, monkeypatch):
    def worker(request, *, timeout):
        if "output" in request:
            Path(request["output"]).write_bytes(Path(request["input"]).read_bytes())
        else:
            assert request["operation"].endswith(("identify", "classify"))
        return {"status": "succeeded", "report": {"ok": True}}

    monkeypatch.setattr(watermark_service, "run", worker)
    with Container(workspace=str(tmp_path / "ws")) as container:

        def call(*argv):
            command, args, _ = _parse(["watermark", *argv])
            status, result = container.execute(command, args)
            assert status == "succeeded", result
            validate(result, discover(command)["data_schema"])
            return result

        yield call, SessionService(container.repositories, container.artifact_store)


def check_locations(execute, source, *prefix):
    call, sessions = execute
    ws = source.parent / "ws"
    original = source.read_bytes()
    origin = ("--file", str(source))
    for action in ("identify", "metadata"):
        assert call(*prefix, action, *origin)["report"]["ok"]
    write = (*prefix, "metadata", "--remove")
    result = call(*write, *origin)
    sibling = source.with_name("input.imagen" + source.suffix)
    assert Path(result["path"]) == sibling and sibling.read_bytes() == original
    assert not result["stored"] and not any(_counts(ws).values())
    session = sessions.create_session("library")
    stored = call(*write, *origin, "--store", "--session", session.id)
    assert stored["stored"] and "path" not in stored
    identity = stored["artifact"]["id"]
    target = source.with_name("out" + source.suffix)
    call(*write, "--artifact", identity, "--to", str(target))
    assert target.read_bytes() == original == source.read_bytes()
    assert _counts(ws) == {
        "sessions": 1,
        "artifacts": 1,
        "turns": 0,
        "jobs": 0,
        "artifact_links": 1,
    }


def test_watermark_image_locations(tmp_path, execute):
    source = tmp_path / "input.png"
    Image.new("RGB", (16, 16)).save(source)
    check_locations(execute, source)


def test_watermark_video_locations(tmp_path, execute, clip):
    source = tmp_path / "input.mp4"
    source.write_bytes(clip.read_bytes())
    check_locations(execute, source, "video")


def test_watermark_resample_file(tmp_path, execute, monkeypatch):
    call, _ = execute
    source = tmp_path / "input.jpg"
    Image.new("RGB", (16, 16)).save(source)
    monkeypatch.setattr(superres, "weights_path", lambda model: source)
    monkeypatch.setattr(superres, "upscale", lambda image, **kw: (image.resize((16, 16)), {}))
    result = call("resample", "--file", str(source))
    assert Path(result["path"]) == tmp_path / "input.imagen.png"
    assert result["report"]["verified"] is False and not any(_counts(tmp_path / "ws").values())


@pytest.mark.parametrize(
    ("action", "flags"),
    [
        ("identify", ["--to", "out"]),
        ("classify", ["--store"]),
        ("metadata", ["--to", "out"]),
        ("visible", ["--remote", "modal"]),
        ("visible", ["--artifact", "art_" + "a" * 32]),
        ("resample", ["--store"]),
        ("visible", ["--store", "--session", "ses_" + "a" * 32, "--to", "out"]),
    ],
)
def test_watermark_invalid_locations(action, flags):
    with pytest.raises(ValidationError):
        _parse(["watermark", action, "--file", "input.png", *flags])
