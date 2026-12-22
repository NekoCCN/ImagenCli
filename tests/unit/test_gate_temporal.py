import asyncio
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from imagen_cli.application import superres
from imagen_cli.application.video_export import export_video
from imagen_cli.cli.entrypoint import _parse

MODEL = "realesrgan-x2plus"


def test_temporal_sr_merges_static_detail_but_discards_moving_regions():
    from PIL import Image

    from imagen_cli.application.video_superres import stabilize

    last = Image.new("RGB", (16, 8), (100, 100, 100))
    current = Image.new("RGB", last.size, (108, 108, 108))
    current.paste((210, 25, 120), (8, 0, 16, 8))
    out = stabilize(current, last)
    assert 100 < out.getpixel((1, 1))[0] < 108
    assert out.crop((8, 0, 16, 8)).tobytes() == current.crop((8, 0, 16, 8)).tobytes()
    cut = Image.new("RGB", last.size, "white")
    assert stabilize(cut, out).tobytes() == cut.tobytes()


def test_video_form_resets_model_consent(tmp_path: Path) -> None:
    pytest.importorskip("textual")
    from textual.widgets import Select

    from imagen_cli.application.container import Container
    from imagen_cli.cli.tui.app import Deps, WorkbenchApp
    from tests.smoke.test_tui import until
    from tests.smoke.test_tui_image_export import choose_local

    async def run() -> None:
        with Container(workspace=str(tmp_path / "work")) as container:
            app = WorkbenchApp(
                Deps(
                    container.repositories,
                    container.artifact_store,
                    execute=container.execute,
                    workspace_root=container.resolved_workspace.root,
                )
            )
            async with app.run_test(size=(80, 24)) as pilot:
                app.action_video_export()
                await choose_local(app, pilot)
                form = app.screen
                model = form.query_one("#superres", Select)
                accept = form.query_one("#accept", Select)
                assert "superres" not in form.values() and "accept" not in form.values()
                model.value = MODEL
                await until(pilot, lambda: form.query_one("#row-accept").display)
                assert not form.media_valid(form.values())
                accept.value = "true"
                assert form.media_valid(form.values()) and form.values()["superres"] == MODEL
                model.value = "swinir-s-x2"
                await until(pilot, lambda: accept.value == "false")
                assert "tile" not in form.values()

    asyncio.run(run())


@pytest.fixture
def clip(tmp_path: Path) -> Path:
    if not all(shutil.which(name) for name in ("ffmpeg", "ffprobe")):
        pytest.skip("FFmpeg required")
    path = tmp_path / "source.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=48x32:r=8:d=1",
            "-f",
            "lavfi",
            "-i",
            "sine=d=1",
            "-c:v",
            "mpeg4",
            "-c:a",
            "aac",
            str(path),
        ],
        check=True,
        timeout=15,
    )
    return path


def test_model_requires_explicit_consent(tmp_path: Path) -> None:
    args = {"file": "absent.mp4", "to": str(tmp_path / "out.mp4"), "superres": MODEL}
    for consent in (False, 1, "true", None):
        with pytest.raises(ValueError, match="accept"):
            export_video({**args, "accept": consent})
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("trim", [False, True])
def test_stream_with_mock_runner(clip: Path, monkeypatch: pytest.MonkeyPatch, trim: bool) -> None:
    pytest.importorskip("numpy")
    output = clip.with_name("result.mp4")
    calls = []

    def load(model: str, **kwargs: Any) -> Any:
        assert model == MODEL and kwargs["backend"] == "cpu"
        calls.append("load")

        def run(tile: Any) -> Any:
            calls.append("frame")
            return tile.repeat(2, axis=0).repeat(2, axis=1)

        return run, {}

    monkeypatch.setattr(superres, "_make_runner", load)
    argv = [
        "video",
        "export",
        "--file",
        str(clip),
        "--to",
        str(output),
        "--superres",
        MODEL,
        "--temporal-sr",
        "--accept",
        "--backend",
        "cpu",
        "--tile",
        "64",
    ]
    if trim:
        argv.extend(["--start", "0.25", "--duration", "0.5", "--fps", "4", "--mute"])
    _, args, _ = _parse(argv)
    assert isinstance(args, dict)
    status, result = export_video(args)
    assert status == "succeeded" and (result["width"], result["height"]) == (96, 64)
    streams = json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_streams",
                "-count_frames",
                "-of",
                "json",
                str(output),
            ],
            timeout=10,
        )
    )["streams"]
    video = streams[0]
    assert (video["width"], video["height"]) == (96, 64)
    assert int(video["nb_read_frames"]) == (2 if trim else 8)
    assert float(video["duration"]) == pytest.approx(0.5 if trim else 1)
    assert calls == ["load"] + ["frame"] * (2 if trim else 8)
    assert [s["codec_type"] for s in streams[1:]] == ([] if trim else ["audio"])
    assert export_video(args)[0] == "conflict"


def test_inference_failure_cleans_up(clip: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("numpy")

    def fail(tile: Any) -> Any:
        raise ValueError("failed inference")

    monkeypatch.setattr(superres, "_make_runner", lambda *a, **kw: (fail, {}))
    with pytest.raises(ValueError, match="failed inference"):
        export_video(
            {
                "file": str(clip),
                "to": str(clip.with_name("out.mp4")),
                "superres": MODEL,
                "accept": True,
            }
        )
    assert list(clip.parent.iterdir()) == [clip]
