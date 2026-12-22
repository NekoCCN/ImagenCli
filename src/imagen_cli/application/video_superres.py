"""Stream one decoded RGB frame at a time through a single local SR session."""

import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from fractions import Fraction
from pathlib import Path
from threading import Timer
from typing import IO, Any

from PIL import Image, ImageChops, ImageFilter

from imagen_cli.application import superres
from imagen_cli.i18n import t


@contextmanager
def _pipe(options: list[str], source: IO[bytes] | None = None) -> Iterator[IO[bytes]]:
    try:
        process = subprocess.Popen(
            ["ffmpeg", "-v", "error", *options],
            stdin=source if source is not None else subprocess.PIPE,
            stdout=subprocess.PIPE if source is not None else subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except FileNotFoundError as exc:
        raise ValueError(t("ffmpeg is required.", "需要安装 ffmpeg。")) from exc
    # Cover blocked pipe reads/writes as well as the final flush.
    deadline = Timer(600, process.kill)
    deadline.start()
    try:
        pipe = process.stdout if source is not None else process.stdin
        assert pipe is not None
        yield pipe
        pipe.close()
        if process.wait():
            raise ValueError(t("FFmpeg failed or timed out.", "FFmpeg 失败或超时。"))
    except BrokenPipeError as exc:
        raise ValueError(t("FFmpeg pipe closed.", "FFmpeg 管道已关闭。")) from exc
    finally:
        deadline.cancel()
        process.kill()
        process.wait()
        if pipe is not None and not pipe.closed:
            try:
                pipe.close()
            except BrokenPipeError:
                pass  # Keep the original inference error.


def stabilize(current: Image.Image, previous: Image.Image) -> Image.Image:
    """Blend stable SR detail only; dilate motion boundaries to avoid trails."""
    red, green, blue = ImageChops.difference(current, previous).split()
    delta = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    confidence = delta.filter(ImageFilter.MaxFilter(3)).point(lambda v: max(0, 96 - 4 * v))
    return Image.composite(previous, current, confidence)


def stream_frames(
    source: Path,
    decode: list[str],
    encode: list[str],
    args: dict[str, Any],
    width: int,
    height: int,
    scale: int,
    rate: str,
) -> None:
    try:
        fps = Fraction(rate)
    except (ValueError, ZeroDivisionError):
        fps = Fraction(0)
    if not Fraction(1, 10) <= fps <= 120:
        raise ValueError(t("Specify --fps for this video.", "请为该视频指定 --fps。"))
    model = args["superres"]
    # Consent covers inference only. Never fetch missing weights during an export.
    runner, _ = superres._make_runner(model, backend=args.get("backend"), device=None, accept=False)
    read = [
        *decode,
        "-an",
        "-fps_mode",
        "passthrough",
        "-pix_fmt",
        "rgb24",
        "-f",
        "rawvideo",
        "pipe:1",
    ]
    write = [
        "-nostdin",
        "-n",
        "-xerror",
        "-abort_on",
        "empty_output_stream",
        "-f",
        "rawvideo",
        "-pixel_format",
        "rgb24",
        "-video_size",
        f"{width * scale}x{height * scale}",
        "-framerate",
        str(fps),
        "-i",
        "pipe:0",
        *encode,
    ]
    frame_bytes = width * height * 3
    previous = None
    with source.open("rb") as stream, _pipe(read, stream) as frames, _pipe(write) as output:
        while raw := frames.read(frame_bytes):
            if len(raw) != frame_bytes:
                raise ValueError(t("Truncated frame.", "视频帧不完整。"))
            frame = Image.frombytes("RGB", (width, height), raw)
            enlarged, _ = superres.upscale(
                frame, model=model, runner=runner, tile=args.get("tile", 256)
            )
            if enlarged.size != (width * scale, height * scale):
                raise ValueError(t("Invalid SR frame size.", "超分帧尺寸不匹配。"))
            if args.get("temporal_sr"):
                if previous is not None:
                    enlarged = stabilize(enlarged, previous)
                previous = enlarged
            output.write(enlarged.tobytes())
