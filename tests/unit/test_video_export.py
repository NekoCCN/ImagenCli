import hashlib
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from imagen_cli.application.video_export import export_video
from imagen_cli.cli.video_export_schema import input_schema, output_schema


@pytest.fixture(scope="module")
def clip(tmp_path_factory: pytest.TempPathFactory) -> Path:
    if not all(shutil.which(name) for name in ("ffmpeg", "ffprobe")):
        pytest.skip("FFmpeg tools required")
    path = tmp_path_factory.mktemp("media") / "source.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=160x96:r=20:d=2",
            "-f",
            "lavfi",
            "-i",
            "sine=d=2",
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


def probe(path: Path) -> dict[str, Any]:
    data = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
        timeout=10,
    )
    return dict(json.loads(data))


@pytest.mark.parametrize("fmt", ["mp4", "mov", "mkv", "webm", "m4v"])
def test_trim_resize_and_preserve_audio(clip: Path, tmp_path: Path, fmt: str) -> None:
    target = tmp_path / "new" / f"clip.{fmt}"
    args = {
        "file": str(clip),
        "to": str(target),
        "start": 0.5,
        "duration": 1,
        "fps": 10,
        "width": 111,
        "height": 48,
        "crf": 26,
    }
    status, data = export_video(args)
    assert status == "succeeded"
    from jsonschema import Draft202012Validator

    validator = Draft202012Validator(input_schema())
    assert validator.is_valid({"file": str(clip), "to": "out.mp4"})
    assert not validator.is_valid({"file": str(clip)})
    assert not validator.is_valid({"to": "out.mp4"})
    assert set(output_schema()["required"]) <= data.keys() <= output_schema()["properties"].keys()
    assert data["sha256"] == hashlib.sha256(target.read_bytes()).hexdigest()
    media = probe(target)
    video, audio = media["streams"]
    assert audio["codec_type"] == "audio"
    assert (video["width"], video["height"], video["avg_frame_rate"]) == (80, 48, "10/1")
    assert float(media["format"]["duration"]) == pytest.approx(1, abs=0.1)
    assert list(target.parent.iterdir()) == [target]


def test_gif_is_animated_and_silent(clip: Path, tmp_path: Path) -> None:
    target = tmp_path / "animation"
    export_video(
        {"file": str(clip), "to": str(target), "format": "gif", "fps": 5, "percent": 50, "start": 1}
    )
    (stream,) = probe(target)["streams"]
    assert (stream["codec_name"], stream["nb_frames"], stream["width"]) == ("gif", "5", 80)


def test_mute_and_no_implicit_enlargement(clip: Path, tmp_path: Path) -> None:
    target = tmp_path / "silent.mp4"
    export_video({"file": str(clip), "to": str(target), "mute": True, "width": 320})
    (stream,) = probe(target)["streams"]
    assert (stream["width"], stream["height"]) == (160, 96)


def test_existing_target_is_never_replaced(tmp_path: Path) -> None:
    target = tmp_path / "original.mp4"
    target.write_bytes(b"original")
    status, _ = export_video({"file": str(target), "to": str(target)})
    assert status == "conflict"
    assert target.read_bytes() == b"original"


@pytest.mark.parametrize(
    "options",
    [
        {"format": "mov"},
        {"fps": float("nan")},
        {"crf": 52},
        {"width": 8193},
        {"height": 50, "max_edge": 64},
        {"duration": -1},
        {"start": 5},
    ],
)
def test_invalid_requests_leave_no_file(
    clip: Path, tmp_path: Path, options: dict[str, Any]
) -> None:
    with pytest.raises(ValueError):
        export_video({"file": str(clip), "to": str(tmp_path / "bad.mp4"), **options})
    assert not list(tmp_path.iterdir())


def test_rejects_disguised_playlist(clip: Path, tmp_path: Path) -> None:
    playlist = tmp_path / "input.mp4"
    playlist.write_text(f"ffconcat version 1.0\nfile '{clip}'\n")
    with pytest.raises(ValueError):
        export_video({"file": str(playlist), "to": str(tmp_path / "out.mp4")})
    assert list(tmp_path.iterdir()) == [playlist]
