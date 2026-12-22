import hashlib
import shutil
import socket
import subprocess
import webbrowser
from pathlib import Path
from typing import Never

import pytest
from PIL import Image, PngImagePlugin

from imagen_cli.application.provenance import report


def test_image_is_local_and_metadata_is_not_synthid(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def forbidden(*args: object, **kwargs: object) -> Never:
        pytest.fail("unexpected network, browser or external detector")

    path = tmp_path / "renamed.mp4"
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("SynthID", "detected")
    Image.new("RGB", (12, 7)).save(path, format="PNG", pnginfo=metadata)
    original = path.read_bytes()
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(webbrowser, "open", forbidden)
    monkeypatch.setattr(subprocess, "Popen", forbidden)

    result = report(path)

    assert result["kind"] == "image"
    assert (result["format"], result["width"], result["height"]) == ("png", 12, 7)
    assert result["bytes"] == len(original)
    assert result["sha256"] == hashlib.sha256(original).hexdigest()
    assert result["synthid"]["observation"] == "unchecked"
    assert result["uploaded"] is False
    assert result["gemini"]["source_url"] == "https://support.google.com/gemini/answer/16722517"
    assert path.read_bytes() == original


@pytest.mark.parametrize("observation", ["detected", "not_detected", "inconclusive"])
def test_manual_observation_does_not_change_file_facts(tmp_path: Path, observation: str) -> None:
    path = tmp_path / "file.png"
    Image.new("RGB", (2, 3)).save(path)
    baseline = report(path)
    result = report(path, observation=observation)
    manual = result.pop("synthid")
    baseline.pop("synthid")
    assert result == baseline
    assert manual["observation"] == observation
    assert manual["source"] == "manual"
    assert manual["automated"] is False


def test_invalid_observation_is_not_silently_recorded(tmp_path: Path) -> None:
    path = tmp_path / "file.png"
    Image.new("RGB", (2, 3)).save(path)
    with pytest.raises(ValueError, match="observation"):
        report(path, observation="authentic")


@pytest.mark.parametrize("name", ["fake.png", "fake.mp4", "fake.mp3"])
def test_rejects_bogus_media_despite_suffix(tmp_path: Path, name: str) -> None:
    path = tmp_path / name
    path.write_bytes(b"#EXTM3U\n#EXTINF:10,\nhttps://example.invalid/file.ts\n")
    with pytest.raises(ValueError):
        report(path)


def test_requires_regular_local_file(tmp_path: Path) -> None:
    for path in (tmp_path, tmp_path / "missing.wav"):
        with pytest.raises(ValueError):
            report(path)


@pytest.mark.parametrize(("suffix", "kind"), [("m4a", "audio"), ("mp4", "video")])
def test_probe_distinguishes_audio_and_video_in_mp4(
    tmp_path: Path,
    suffix: str,
    kind: str,
) -> None:
    if not all(shutil.which(name) for name in ("ffmpeg", "ffprobe")):
        pytest.skip("FFmpeg tools required")
    path = tmp_path / f"source.{suffix}"
    inputs = ["-f", "lavfi", "-i", "sine=d=0.5"]
    if kind == "video":
        inputs += ["-f", "lavfi", "-i", "testsrc2=s=80x48:r=10:d=0.5", "-c:v", "mpeg4"]
    subprocess.run(
        ["ffmpeg", "-v", "error", *inputs, "-c:a", "aac", str(path)],
        check=True,
        timeout=15,
    )
    path = path.rename(tmp_path / "media.bin")
    result = report(path)
    assert result["kind"] == kind
    assert result["bytes"] == path.stat().st_size
    assert result["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert result["duration_seconds"] == pytest.approx(0.5, abs=0.05)
    assert result["synthid"]["observation"] == "unchecked"
    if kind == "video":
        assert (result["width"], result["height"]) == (80, 48)
    else:
        assert result["sample_rate"] == 44100
