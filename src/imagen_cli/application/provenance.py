"""Read local media facts without contacting a provider or checking watermarks."""

import hashlib
import json
import math
import os
import subprocess
import warnings
from pathlib import Path
from typing import Any, BinaryIO

from PIL import Image, UnidentifiedImageError

from imagen_cli.storage.artifacts import image_limits

OBSERVATIONS = ("unchecked", "detected", "not_detected", "inconclusive")


def _probe_av(stream: BinaryIO) -> dict[str, Any]:
    # Seekable stdin only. Never give a demuxer network or nested file access.
    stream.seek(0)
    try:
        probe = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-protocol_whitelist",
                "fd",
                "-format_whitelist",
                "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,avi,mpeg,mpegts,flv,"
                "wav,mp3,aac,flac,ogg,aiff,amr,asf,ac3,wv,caf",
                "-show_entries",
                "stream=codec_type,width,height,sample_rate:"
                "stream_disposition=attached_pic:format=format_name,duration",
                "-of",
                "json",
                "-i",
                "fd:",
            ],
            stdin=stream,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=20,
            check=True,
        )
    except FileNotFoundError as exc:
        raise ValueError("Audio and video inspection requires ffprobe with fd: support.") from exc
    except subprocess.TimeoutExpired as exc:
        raise ValueError("Media inspection timed out.") from exc
    except subprocess.CalledProcessError as exc:
        raise ValueError("Invalid or unsupported media. Check ffprobe fd: support.") from exc

    data = json.loads(probe.stdout)
    container = data["format"]
    facts: dict[str, Any] = {"format": container["format_name"]}
    if "duration" in container:
        duration = float(container["duration"])
        if math.isfinite(duration) and duration >= 0:
            facts["duration_seconds"] = duration
    for track in data.get("streams", []):
        if track["codec_type"] == "video" and not track["disposition"]["attached_pic"]:
            if track.get("width", 0) > 0 and track.get("height", 0) > 0:
                facts.update(kind="video", width=track["width"], height=track["height"])
                return facts
        elif track["codec_type"] == "audio" and int(track.get("sample_rate", 0)) > 0:
            facts.update(kind="audio", sample_rate=int(track["sample_rate"]))
    if "kind" not in facts:
        raise ValueError("No readable video or audio stream.")
    return facts


def _media_facts(stream: BinaryIO) -> dict[str, Any]:
    try:
        with image_limits(), warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(stream) as image:
                if not image.format or not Image.MIME.get(image.format, "").startswith("image/"):
                    raise ValueError("Unsupported image format.")
                image.verify()
            stream.seek(0)
            with Image.open(stream) as image:
                image.load()
                return {
                    "kind": "image",
                    "format": str(image.format).lower(),
                    "width": image.width,
                    "height": image.height,
                }
    except UnidentifiedImageError:
        return _probe_av(stream)
    except (
        OSError,
        SyntaxError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ) as exc:
        raise ValueError("Invalid or oversized image.") from exc


def _local_facts(path: Path) -> dict[str, Any]:
    if str(path).startswith(("//", "\\\\")) or path.is_symlink() or not path.is_file():
        raise ValueError("A regular local media file is required.")
    # Pillow and ffprobe share this descriptor, so seek must move the OS file offset.
    with path.open("rb", buffering=0) as stream:
        before = os.fstat(stream.fileno())
        if not before.st_size:
            raise ValueError("Empty media file.")
        facts = _media_facts(stream)
        stream.seek(0)
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
        after = os.fstat(stream.fileno())
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise ValueError("File changed during inspection.")
    return {"path": str(path), "bytes": before.st_size, "sha256": digest, **facts}


def report(path: Path, *, observation: str = "unchecked") -> dict[str, Any]:
    """Describe one file and annotate it only with the caller's manual observation."""
    if observation not in OBSERVATIONS:
        raise ValueError(f"Invalid SynthID observation. Choose from: {', '.join(OBSERVATIONS)}.")
    facts = _local_facts(path)
    return {
        **facts,
        "uploaded": False,
        "synthid": {
            "observation": observation,
            "source": "manual" if observation != "unchecked" else None,
            "automated": False,
        },
        "gemini": {
            "source_url": "https://support.google.com/gemini/answer/16722517",
            "steps": [
                "Sign in at https://gemini.google.com/ with a personal or eligible "
                "Workspace account.",
                "Only if you choose to share the file, select Add files > Upload Files.",
                f"Ask: Was this {facts['kind']} created or edited by Google AI?",
                "Record only the SynthID result, separately from Content Credentials. "
                "Use inconclusive for an unclear result and unchecked if no check was made.",
            ],
            "limits": "One file up to 100 MB. Video under 90 seconds; audio under 1 hour.",
            "scope": (
                "Gemini's SynthID check covers Google AI generation or editing, possibly of "
                "only part of the file. A negative result does not prove authenticity: edits "
                "can affect detection and other AI tools may have been used."
            ),
        },
    }
