"""Local single-file video conversion using optional FFmpeg tools."""

import hashlib
import json
import math
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from imagen_cli.application import superres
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
SR_MODELS = {k: int(v["scale"]) for k, v in superres.MANIFEST.items() if v["scale"] > 1}
SR_TILE = (32, 512)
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


def _probe(path: Path) -> tuple[int, int, float, str]:
    raw = _run(
        "ffprobe",
        path,
        [
            "-select_streams",
            "V:0",
            "-show_entries",
            "stream=width,height,duration,avg_frame_rate:stream_side_data=rotation:format=duration",
            "-of",
            "json",
            *INPUT,
        ],
    )
    metadata = json.loads(raw)
    streams = metadata.get("streams")
    if not streams:
        raise ValueError(t("No video stream.", "未找到视频流。"))
    video = streams[0]
    w, h = int(video.get("width", 0)), int(video.get("height", 0))
    if min(w, h) < 2 or max(w, h) > 8192 or w * h > MAX_PIXELS:
        raise ValueError(t("Invalid video dimensions.", "视频尺寸超出范围。"))
    if any(item.get("rotation", 0) % 180 == 90 for item in video.get("side_data_list", [])):
        w, h = h, w
    duration = video.get("duration", metadata.get("format", {}).get("duration", 0))
    return w, h, float(duration), video.get("avg_frame_rate", "0/0")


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
    if "superres" in args:
        if args.get("accept") is not True:
            raise ValueError(t("Model license requires --accept.", "模型许可需要 --accept。"))
        if not isinstance(args["superres"], str) or args["superres"] not in SR_MODELS:
            raise ValueError(t("Unknown SR model.", "未知超分模型。"))
        if "backend" in args and args["backend"] not in superres.PROVIDERS:
            raise ValueError(t("Unknown SR backend.", "未知超分后端。"))
        tile = args.get("tile", 256)
        if type(tile) is not int or not SR_TILE[0] <= tile <= SR_TILE[1]:
            raise ValueError(t("Invalid SR tile.", "超分分块尺寸无效。"))
    elif {"accept", "tile", "backend", "temporal_sr"} & args.keys():
        raise ValueError(t("Model options require --superres.", "模型参数需要 --superres。"))
    for key in ("temporal_denoise", "deflicker", "interpolate", "temporal_sr"):
        if key in args and not isinstance(args[key], bool):
            raise ValueError(t(f"Invalid {key}.", f"{key} 参数无效。"))
    if args.get("interpolate") and "fps" not in args:
        raise ValueError(t("--interpolate requires --fps.", "--interpolate 需要指定 --fps。"))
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
    width, height, duration, rate = _probe(source)
    scale = SR_MODELS[args["superres"]] if "superres" in args else 1
    if width * height * scale**2 > MAX_PIXELS or max(width, height) * scale > 8192:
        raise ValueError(t("SR frame too large.", "超分帧尺寸过大。"))
    w, h = _resize((width * scale, height * scale), args)
    opts = ["-nostdin", "-n", "-xerror", "-abort_on", "empty_output_stream"]
    if "start" in args:
        opts += ["-ss", str(args["start"])]
    inputs = [*opts, *INPUT]
    opts = [*inputs, "-map", "0:V:0", "-map_metadata", "-1", "-map_chapters", "-1"]
    if "duration" in args:
        opts += ["-t", str(args["duration"])]
    filters = []
    if args.get("deflicker"):
        filters.append("deflicker=size=2:mode=am")
    if args.get("temporal_denoise"):
        filters.append("atadenoise=s=9")
    if args.get("interpolate"):
        if min(width, height) < 16:
            raise ValueError(
                t("Interpolation needs at least 16x16.", "补帧需要至少 16×16 的输入。")
            )
        # Flush minterpolate's two-frame lookahead without extending the video track.
        filters.extend(
            [
                "tpad=stop=2:stop_mode=clone",
                f"minterpolate=fps={args['fps']}:mi_mode=mci:mb_size=8",
            ]
        )
        remaining = duration - args.get("start", 0)
        if remaining > 0:
            filters.append(f"trim=duration={remaining:.6f}")
    elif "fps" in args or fmt == "gif":
        filters.append(f"fps={args.get('fps', 12)}")
    encode = ["-vf", f"scale={w}:{h}:flags=lanczos"]
    if fmt == "gif":
        encode += ["-an", "-loop", "0"]
    else:
        webm = fmt == "webm"
        encode += ["-pix_fmt", "yuv420p", "-crf", str(args.get("crf", 32 if webm else 23))]
        encode += ["-c:v", "libvpx-vp9", "-b:v", "0"] if webm else ["-c:v", "libx264"]
    audio = []
    if fmt != "gif" and not args.get("mute"):
        audio = ["-map", "0:a:0?", "-c:a", "libopus" if fmt == "webm" else "aac"]
    if scale > 1:
        from imagen_cli.application.video_superres import stream_frames

        rate = str(args.get("fps", 12 if fmt == "gif" else rate))
        if "fps" not in args and fmt != "gif":
            filters.append(f"fps={rate}")
        filters.append(f"scale={width}:{height}")
        silent = output.with_stem("silent") if audio else output
        stream_frames(
            source,
            [*opts, "-vf", ",".join(filters)],
            [*encode, "-f", MUXERS[fmt], str(silent)],
            args,
            width,
            height,
            scale,
            rate,
        )
        if audio:
            # Only the freshly encoded private file is opened by path.
            mux = [
                *inputs,
                "-protocol_whitelist",
                "file",
                "-i",
                str(silent),
                "-map",
                "1:v:0",
                "-c:v",
                "copy",
                "-map_metadata",
                "-1",
                "-map_chapters",
                "-1",
            ]
            if "duration" in args:
                mux += ["-t", str(args["duration"])]
            _run("ffmpeg", source, [*mux, *audio, "-f", MUXERS[fmt], str(output)])
    else:
        encode[1] = ",".join([*filters, encode[1]])
        _run("ffmpeg", source, [*opts, *encode, *audio, "-f", MUXERS[fmt], str(output)])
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
