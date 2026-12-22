import hashlib
import json
import os
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from imagen_cli.application import postprocess_worker, processing_batch


def _image(path: Path, red: int = 12) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (3, 2), (red, 42, 77)).save(path)


def test_recursive_batch_resumes_by_content_and_effective_parameters(tmp_path: Path) -> None:
    source, out = tmp_path / "in", tmp_path / "out"
    _image(source / "a.PNG")
    _image(source / "nested" / "b.png")
    (source / "notes.txt").write_text("ignore", encoding="utf-8")
    (source / "broken.jpg").write_bytes(b"broken")
    pipeline = [{"op": "invert"}]
    report = processing_batch.run(str(source), str(out), pipeline, recursive=True)
    json.dumps(report, allow_nan=False)
    assert [report[k] for k in ("total", "succeeded", "skipped", "failed")] == [3, 1, 1, 1]
    first, broken, duplicate = report["items"]
    assert broken["status"] == "failed" and broken["error"]
    assert duplicate["reason"] == "duplicate" and first["path"] == duplicate["path"]
    target = Path(first["path"])
    with Image.open(target) as image:
        assert image.getpixel((0, 0)) == (243, 213, 178)
    original = target.read_bytes()
    assert first["sha256"] == hashlib.sha256(original).hexdigest()

    (source / "broken.jpg").unlink()
    (source / "a.PNG").rename(source / "renamed.png")
    rerun = processing_batch.run(source, out, [{"op": "invert", "params": {}}])
    assert rerun["total"] == 1 and rerun["items"][0]["reason"] == "resumed"
    assert rerun["items"][0]["path"] == str(target)
    _image(source / "renamed.png", 55)
    changed = processing_batch.run(source, out, pipeline)["items"][0]
    assert changed["status"] == "succeeded" and changed["path"] != str(target)
    assert changed["source_sha256"] != first["source_sha256"]
    assert target.read_bytes() == original


def test_encode_params_change_output_and_missing_output_is_rebuilt(tmp_path: Path) -> None:
    source, out = tmp_path / "in", tmp_path / "out"
    _image(source / "a.png")

    def encode(quality: int) -> dict[str, Any]:
        steps = [{"op": "encode", "params": {"quality": quality, "format": "jpeg"}}]
        return processing_batch.run(source, out, steps)["items"][0]

    first = encode(80)
    second = encode(90)
    assert first["path"] != second["path"]
    target = Path(first["path"])
    assert target.suffix == ".jpg"
    target.unlink()
    assert encode(80)["status"] == "succeeded"
    assert hashlib.sha256(target.read_bytes()).hexdigest() == first["sha256"]
    target.write_bytes(b"edited by user")
    assert encode(80)["status"] == "failed"
    assert target.read_bytes() == b"edited by user"


def test_interrupt_during_publication_recovers_without_rerunning_finished_items(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, out = tmp_path / "in", tmp_path / "out"
    _image(source / "a.png")
    _image(source / "b.png", 77)
    link = os.link
    pipeline = [{"op": "invert"}]

    def interrupt(staged: Path, target: Path) -> None:
        if target.suffix == ".png" and list(out.glob("*.png")):
            raise KeyboardInterrupt
        link(staged, target)

    with monkeypatch.context() as patch:
        patch.setattr(os, "link", interrupt)
        with pytest.raises(KeyboardInterrupt):
            processing_batch.run(source, out, pipeline)
    assert len(list(out.glob("*.png"))) == 1
    rerun = processing_batch.run(source, out, pipeline)
    assert [item["status"] for item in rerun["items"]] == ["skipped", "succeeded"]
    assert len(list(out.glob("*.png"))) == 2


def test_state_cannot_redirect_reads_or_writes(tmp_path: Path) -> None:
    source, out = tmp_path / "in", tmp_path / "out"
    _image(source / "a.png")
    pipeline = [{"op": "invert"}]
    item = processing_batch.run(source, out, pipeline)["items"][0]
    target = Path(item["path"])
    outside = tmp_path / "outside.png"
    target.rename(outside)
    state = next(out.rglob("*.json"))
    document = json.loads(state.read_bytes())
    document["path"] = str(outside)
    state.write_text(json.dumps(document), encoding="utf-8")
    assert processing_batch.run(source, out, pipeline)["failed"] == 1
    assert not target.exists()
    assert hashlib.sha256(outside.read_bytes()).hexdigest() == item["sha256"]


def test_output_race_never_overwrites_foreign_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, out = tmp_path / "in", tmp_path / "out"
    _image(source / "a.png")
    link = os.link

    def race(staged: Path, target: Path) -> None:
        if target.suffix == ".png":
            target.write_bytes(b"foreign")
        link(staged, target)

    monkeypatch.setattr(os, "link", race)
    result = processing_batch.run(source, out, [{"op": "invert"}])
    assert result["failed"] == 1
    assert next(out.glob("*.png")).read_bytes() == b"foreign"


def test_source_changed_while_worker_ran_is_not_published(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, out = tmp_path / "in", tmp_path / "out"
    _image(source / "a.png")
    execute = postprocess_worker.execute

    def edit(path: Path, *args: Any, **kwargs: Any) -> tuple[bytes, dict[str, Any]]:
        result = execute(path, *args, **kwargs)
        _image(path, 111)
        return result

    monkeypatch.setattr(postprocess_worker, "execute", edit)
    report = processing_batch.run(source, out, [{"op": "invert"}])
    assert report["failed"] == 1 and not list(out.glob("*.png"))


def test_refuse_overlapping_directories_and_invalid_pipeline(tmp_path: Path) -> None:
    source = tmp_path / "in"
    _image(source / "a.png")
    for destination in (source, source / "out", tmp_path):
        with pytest.raises(ValueError):
            processing_batch.run(source, destination, [{"op": "invert"}])
    with pytest.raises(ValueError):
        processing_batch.run(source, tmp_path / "out", [])
    assert not (tmp_path / "out").exists()
