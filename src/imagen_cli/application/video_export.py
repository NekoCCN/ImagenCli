"""Local single-file video conversion using optional FFmpeg tools."""

import hashlib
import json
import math
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from imagen_cli.i18n import t
from imagen_cli.storage.artifacts import MAX_VIDEO_BYTES

MUXERS = {"mp4": "mp4", "m4v": "mp4", "mov": "mov", "mkv": "matroska", "webm": "webm", "gif": "gif"}
LIMITS = {
    "width": (2, 8192),
    "height": (2, 8192),
    "max_edge": (2, 8192),
    "percent": (0.01, 1000),
    "crf": (0, 51),
    "fps": (0.1, 120),
    "start": (0, 86400),
    "duration": (0.001, 86400),
}
INTEGER_FIELDS = {"width", "height", "max_edge", "crf"}
MAX_PIXELS = 8192 * 4320
# Seekable stdin, not pipe: (trailing moov atoms need seeks). Neither file: nor
# network protocols are available to nested inputs, even when probing.
INPUT = [
    "-protocol_whitelist",
    "fd",
    "-format_whitelist",
    "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,avi,gif,mpeg,mpegts",
    "-max_pixels",
    str(MAX_PIXELS),
    "-i",
    "fd:",
]


def _run(tool: str, source: Path, options: list[str]) -> bytes:
    with source.open("rb") as stream:
        try:
            return subprocess.run(
                [tool, "-v", "error", *options],
                stdin=stream,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                check=True,
                timeout=20 if tool == "ffprobe" else 600,
            ).stdout
        except FileNotFoundError as exc:
            raise ValueError(t(f"{tool} is required.", f"需要安装 {tool}。")) from exc
        except subprocess.TimeoutExpired as exc:
            raise ValueError(t(f"{tool} timed out.", f"{tool} 运行超时。")) from exc
        except subprocess.CalledProcessError as exc:
            raise ValueError(
                t(
                    f"{tool} failed. Check media, codecs and fd: support.",
                    f"{tool} 失败，请检查媒体、编解码器和 fd: 协议支持。",
                )
            ) from exc


def _probe(path: Path) -> tuple[int, int]:
    raw = _run(
        "ffprobe",
        path,
        [
            "-select_streams",
            "V:0",
            "-show_entries",
            "stream=width,height:stream_side_data=rotation",
            "-of",
            "json",
            *INPUT,
        ],
    )
    streams = json.loads(raw).get("streams")
    if not streams:
        raise ValueError(t("No video stream.", "未找到视频流。"))
    video = streams[0]
    w, h = int(video.get("width", 0)), int(video.get("height", 0))
    if min(w, h) < 2 or max(w, h) > 8192 or w * h > MAX_PIXELS:
        raise ValueError(t("Invalid video dimensions.", "视频尺寸超出范围。"))
    if any(item.get("rotation", 0) % 180 == 90 for item in video.get("side_data_list", [])):
        return h, w
    return w, h


def _validate(args: dict[str, Any]) -> str:
    for key in ("file", "to"):
        path = args.get(key)
        if (
            not isinstance(path, str)
            or not path.strip()
            or path.startswith(("//", "\\\\"))
            or "://" in path
        ):
            raise ValueError(t("Local file paths required.", "请输入本地文件路径。"))
    suffix = Path(args["to"]).suffix[1:].lower()
    fmt = str(args.get("format", suffix)).lower()
    if fmt not in MUXERS or (suffix and suffix != fmt):
        raise ValueError(t("Invalid or mismatched video format.", "视频格式无效或扩展名不匹配。"))
    if fmt == "gif" and "crf" in args:
        raise ValueError(t("GIF does not support --crf.", "GIF 不支持 --crf。"))
    for key in LIMITS.keys() & args.keys():
        low, high = LIMITS[key]
        value = args[key]
        if (
            type(value) not in (int, float)
            or not low <= value <= high
            or (key in INTEGER_FIELDS and not isinstance(value, int))
        ):
            raise ValueError(t(f"Invalid {key}.", f"{key} 参数无效。"))
    if sum(("percent" in args, "max_edge" in args, "width" in args or "height" in args)) > 1:
        raise ValueError(t("Choose one resize mode.", "请选择一种缩放方式。"))
    return fmt


def _resize(size: tuple[int, int], args: dict[str, Any]) -> tuple[int, int]:
    w, h = size
    if "percent" in args:
        ratio = args["percent"] / 100
    elif "max_edge" in args:
        ratio = min(1, args["max_edge"] / max(size))
    else:
        ratio = min(args.get("width", math.inf) / w, args.get("height", math.inf) / h)
    if not args.get("enlarge") or math.isinf(ratio):
        ratio = min(1, ratio)
    width, height = 2 * round(w * ratio / 2), 2 * round(h * ratio / 2)
    if "percent" not in args:
        width = min(width, args.get("width", args.get("max_edge", 8192)) // 2 * 2)
        height = min(height, args.get("height", args.get("max_edge", 8192)) // 2 * 2)
    if not args.get("enlarge"):
        width, height = min(width, w // 2 * 2), min(height, h // 2 * 2)
    if min(width, height) < 2 or max(width, height) > 8192 or width * height > MAX_PIXELS:
        raise ValueError(t("Invalid output dimensions.", "输出尺寸超出范围。"))
    return width, height


def _encode(source: Path, output: Path, args: dict[str, Any]) -> tuple[int, int]:
    fmt = output.suffix[1:]
    w, h = _resize(_probe(source), args)
    opts = ["-nostdin", "-n", "-xerror", "-abort_on", "empty_output_stream"]
    if "start" in args:
        opts += ["-ss", str(args["start"])]
    opts += [*INPUT, "-map", "0:V:0", "-map_metadata", "-1", "-map_chapters", "-1"]
    if "duration" in args:
        opts += ["-t", str(args["duration"])]
    filters = [f"scale={w}:{h}:flags=lanczos"]
    if "fps" in args or fmt == "gif":
        filters.insert(0, f"fps={args.get('fps', 12)}")
    opts += ["-vf", ",".join(filters)]
    if fmt == "gif":
        opts += ["-an", "-loop", "0"]
    else:
        webm = fmt == "webm"
        opts += ["-pix_fmt", "yuv420p", "-crf", str(args.get("crf", 32 if webm else 23))]
        opts += ["-c:v", "libvpx-vp9", "-b:v", "0"] if webm else ["-c:v", "libx264"]
        if args.get("mute"):
            opts += ["-an"]
        else:
            opts += ["-map", "0:a:0?", "-c:a", "libopus" if webm else "aac"]
    _run("ffmpeg", source, [*opts, "-f", MUXERS[fmt], str(output)])
    return w, h


def export_video(args: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    fmt = _validate(args)
    source = Path(args["file"]).expanduser().absolute()
    target = Path(args["to"]).expanduser().absolute()
    if not source.is_file() or source.stat().st_size > MAX_VIDEO_BYTES:
        raise ValueError(t("Expected a video file up to 1 GiB.", "请输入不超过 1 GiB 的视频文件。"))
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        if target.exists() or target.is_symlink():
            raise FileExistsError(str(target))
        with TemporaryDirectory(dir=target.parent) as scratch:
            output = Path(scratch) / f"export.{fmt}"
            w, h = _encode(source, output, args)
            output.chmod(0o600)
            size = output.stat().st_size
            with output.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            # Same filesystem: publish the complete file atomically without replacing a racer.
            os.link(output, target)
    except FileExistsError:
        return "conflict", {
            "error": {
                "message": t(
                    "Destination exists. Choose a new --to path.", "目标已存在，请更换 --to 路径。"
                )
            }
        }
    return "succeeded", {
        "mode": "file",
        "provider": "local",
        "stored": False,
        "source": str(source),
        "path": str(target),
        "format": fmt,
        "bytes": size,
        "sha256": digest,
        "width": w,
        "height": h,
    }
