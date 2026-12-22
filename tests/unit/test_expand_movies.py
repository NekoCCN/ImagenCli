import shutil
import subprocess
from pathlib import Path

import pytest
from jsonschema import ValidationError

from imagen_cli.application.video_export import export_video
from imagen_cli.cli.entrypoint import _parse
from tests.unit import test_video_export as media

clip = media.clip


def test_temporal_flags_require_explicit_interpolation_rate() -> None:
    argv = ["video", "export", "--file", "in.mp4", "--to", "out.gif", "--interpolate"]
    with pytest.raises(ValidationError, match="'fps' is a required property"):
        _parse(argv)
    _, args, _ = _parse([*argv, "--fps", "29.97", "--temporal-denoise", "--deflicker"])
    assert isinstance(args, dict)
    assert args["temporal_denoise"] is args["deflicker"] is args["interpolate"] is True
    assert args["fps"] == 29.97


@pytest.mark.parametrize(
    "option",
    [{"interpolate": True}, {"interpolate": 1}, {"temporal_denoise": "null"}, {"deflicker": 0}],
)
def test_invalid_options_rejected_before_probe(
    tmp_path: Path, option: dict[str, str | int]
) -> None:
    target = tmp_path / "new" / "video.mp4"
    with pytest.raises(ValueError, match="fps|interpolate|temporal_denoise|deflicker"):
        export_video({"file": "missing.mp4", "to": str(target), **option})
    assert not target.parent.exists()


def _luma(path: Path) -> bytes:
    return subprocess.check_output(
        ["ffmpeg", "-v", "error", "-i", str(path), "-vf", "extractplanes=y", "-f", "rawvideo", "-"],
        timeout=15,
    )


@pytest.mark.parametrize(("option", "jump"), [("temporal_denoise", 4), ("deflicker", 60)])
def test_reduces_temporal_luma_variation(tmp_path: Path, option: str, jump: int) -> None:
    if not all(shutil.which(name) for name in ("ffmpeg", "ffprobe")):
        pytest.skip("FFmpeg tools required")
    source = tmp_path / "pulses.mp4"
    target = tmp_path / "stable.mp4"
    pattern = f"color=s=64x64:r=10:d=2,geq=lum='100+{jump}*mod(N,2)':cb=128:cr=128"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            pattern,
            "-c:v",
            "libx264",
            "-crf",
            "0",
            str(source),
        ],
        check=True,
        timeout=15,
    )
    export_video({"file": str(source), "to": str(target), option: True, "crf": 0})
    samples = _luma(target)[:: 64 * 64]
    assert len(samples) == 20
    assert max(samples[5:15]) - min(samples[5:15]) < jump / 2
    assert sum(samples) / len(samples) == pytest.approx(100 + jump / 2, abs=2)


def test_motion_adds_distinct_frames_and_preserves_audio(clip: Path, tmp_path: Path) -> None:
    target = tmp_path / "smooth.mp4"
    export_video(
        {
            "file": str(clip),
            "to": str(target),
            "interpolate": True,
            "fps": 40,
            "start": 1,
            "width": 80,
            "crf": 0,
        }
    )
    video, audio = media.probe(target)["streams"]
    assert audio["codec_type"] == "audio"
    assert float(audio["duration"]) == pytest.approx(1, abs=0.05)
    assert (video["nb_frames"], video["avg_frame_rate"]) == ("40", "40/1")
    luma = _luma(target)
    size = 80 * 48
    frames = {luma[i : i + size] for i in range(0, len(luma), size)}
    assert len(frames) > 20


def test_combined_filters_trim_silent_gif(clip: Path, tmp_path: Path) -> None:
    target = tmp_path / "clean.gif"
    export_video(
        {
            "file": str(clip),
            "to": str(target),
            "temporal_denoise": True,
            "deflicker": True,
            "interpolate": True,
            "fps": 25,
            "start": 0.5,
            "duration": 1,
        }
    )
    (stream,) = media.probe(target)["streams"]
    assert (stream["codec_name"], stream["nb_frames"]) == ("gif", "25")
