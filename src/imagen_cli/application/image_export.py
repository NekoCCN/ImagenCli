"""Local, file-only image export. Never publish or mutate workspace artifacts."""

from collections import Counter
from io import BytesIO
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps

from imagen_cli.i18n import t

from .postprocess_service import MAX_INPUT_PIXELS, MAX_OUTPUT_PIXELS
from .transfer_service import write_new_file

FORMATS = {
    "jpg": "JPEG",
    "jpeg": "JPEG",
    "png": "PNG",
    "webp": "WEBP",
    "avif": "AVIF",
    "bmp": "BMP",
    "gif": "GIF",
    "tif": "TIFF",
    "tiff": "TIFF",
    "tga": "TGA",
    "qoi": "QOI",
    "jp2": "JPEG2000",
    "ppm": "PPM",
    "pcx": "PCX",
    "ico": "ICO",
    "pdf": "PDF",
    "apng": "PNG",
}
LOSSY = {"JPEG", "WEBP", "AVIF"}
CHANNELS = {"red": "R", "green": "G", "blue": "B"}
ANIMATION_FORMATS = {"GIF", "PNG", "WEBP"}
MAX_FRAMES = 300
MAX_ANIMATION_PIXELS = 32_000_000


def _alpha(image: Image.Image, args: dict[str, Any], mask: Image.Image | None) -> Image.Image:
    mode = args.get("alpha", "keep")
    if mode == "extract":
        image = image.getchannel("A").convert("RGBA")
    elif mode == "invert":
        image.putalpha(ImageOps.invert(image.getchannel("A")))
    elif mode == "remove":
        image.putalpha(255)
    elif mode in CHANNELS:
        image.putalpha(image.getchannel(CHANNELS[mode]))
    elif mode == "luma":
        image.putalpha(image.convert("L"))
    elif mask is not None:
        if mask.size != image.size:
            raise ValueError(
                t("Mask size must match oriented input.", "蒙版尺寸须匹配校正后的输入。")
            )
        image.putalpha(mask)
    opacity = args.get("opacity", 100)
    if opacity != 100:
        image.putalpha(image.getchannel("A").point([round(i * opacity / 100) for i in range(256)]))
    return image


def _check_canvas(source: Image.Image) -> None:
    if source.width * source.height > MAX_INPUT_PIXELS or max(source.size) > 65535:
        raise ValueError(t("Input image too large.", "输入图片过大。"))


def _pixels(source: Image.Image) -> Image.Image:
    _check_canvas(source)
    pixels = ImageOps.exif_transpose(source).convert("RGBA")
    pixels.info.clear()
    return pixels


def _read(path: Path, frame: int | None = None) -> Image.Image:
    if not path.is_file():
        raise ValueError(t("Expected a regular image file.", "请输入普通图片文件。"))
    with Image.open(path) as source:
        _check_canvas(source)
        if frame is not None:
            if (frame + 1) * source.width * source.height > MAX_ANIMATION_PIXELS:
                raise ValueError(t("Frame pixel limit exceeded.", "抽帧像素数超限。"))
            source.seek(frame + int(bool(source.info.get("default_image"))))
        elif getattr(source, "is_animated", False) or (
            source.format not in ANIMATION_FORMATS and getattr(source, "n_frames", 1) != 1
        ):
            raise ValueError(
                t("Animated or multi-page input is unsupported.", "不支持动画或多页图片。")
            )
        return _pixels(source)


def _prepare(image: Image.Image, fmt: str, args: dict[str, Any]) -> Image.Image:
    if fmt == "ICO" and max(image.size) > 256:
        raise ValueError(t("ICO dimensions must be ≤256.", "ICO 宽高不能超过 256。"))
    if fmt == "PCX" and image.width > 65534:
        raise ValueError(t("PCX width must be ≤65534.", "PCX 宽度不能超过 65534。"))
    if fmt in {"JPEG", "BMP", "PPM", "PCX", "PDF"} or "background" in args:
        matte = Image.new("RGB", image.size, args.get("background", "#ffffff"))
        matte.paste(image, mask=image.getchannel("A"))
        if fmt != "GIF":
            return matte
        image = matte.convert("RGBA")
    if fmt == "GIF":
        # Reserve one palette entry for transparent pixels; GIF has binary alpha.
        palette = image.convert("RGB").quantize(colors=255)
        transparent = image.getchannel("A").point([255] * 128 + [0] * 128)
        if transparent.getbbox() or args.get("animated"):
            palette.paste(255, mask=transparent)
            palette.info["transparency"] = 255
        return palette
    return image


def _resize(
    image: Image.Image, args: dict[str, Any], limit: int = MAX_OUTPUT_PIXELS
) -> Image.Image:
    w, h = image.size
    width, height = int(args.get("width", 0)), int(args.get("height", 0))
    fit = args.get("fit", "contain")
    method = Image.Resampling[args.get("resample", "lanczos").upper()]
    enlarge = args.get("enlarge", False)
    if "percent" in args:
        ratio = args["percent"] / 100
    elif "max_edge" in args:
        ratio = min(1.0, args["max_edge"] / max(w, h))
    elif width and height:
        ratio = min(width / w, height / h)
    elif width or height:
        ratio = width / w if width else height / h
    else:
        return image
    if not enlarge:
        ratio = min(1.0, ratio)
    size = max(1, round(w * ratio)), max(1, round(h * ratio))
    output = size if fit == "contain" else (width, height)
    if max(output) > 65535 or output[0] * output[1] > limit:
        raise ValueError(t("Output image too large.", "输出图片过大。"))
    if fit in {"cover", "stretch"}:
        if not enlarge and (width > w or height > h):
            raise ValueError(t("This size requires --enlarge.", "该尺寸需要 --enlarge。"))
        if fit == "cover":
            return ImageOps.fit(image, output, method=method)
        # Bound Pillow's horizontal-first intermediate as well as the final canvas.
        if width * h > MAX_OUTPUT_PIXELS:
            raise ValueError(t("Intermediate image too large.", "中间图片过大。"))
        return image.resize(output, method)
    resized = image.resize(size, method) if size != image.size else image
    if fit == "pad":
        canvas = Image.new("RGBA", output)
        canvas.paste(resized, ((width - size[0]) // 2, (height - size[1]) // 2))
        return canvas
    return resized


def _animation(
    path: Path, fmt: str, args: dict[str, Any], mask: Image.Image | None
) -> tuple[Image.Image, dict[str, Any]]:
    frames: list[Image.Image] = []
    durations: list[int] = []
    with Image.open(path) as source:
        if source.format not in ANIMATION_FORMATS or not getattr(source, "is_animated", False):
            raise ValueError(
                t("Expected animated GIF, WebP or PNG.", "请输入 GIF、WebP 或 PNG 动画。")
            )
        loop = args.get("loop", source.info.get("loop"))
        start = int(bool(source.info.get("default_image")))
        while True:
            try:
                source.seek(start + len(frames))
            except EOFError:
                break
            count = len(frames) + 1
            if count > MAX_FRAMES or count * source.width * source.height > MAX_ANIMATION_PIXELS:
                raise ValueError(
                    t("Animation exceeds decode limits.", "动画帧数或输入像素数超限。")
                )
            pixels = _pixels(source)
            duration = round(args.get("duration_ms", source.info.get("duration", 100)))
            if fmt == "GIF":
                duration = max(10, round(duration / 10) * 10) if duration else 0
            if not 0 <= duration <= {"GIF": 655350, "PNG": 65535, "WEBP": 16777215}[fmt]:
                raise ValueError(t("Frame duration out of range.", "帧时长超出范围。"))
            durations.append(duration)
            resized = _resize(_alpha(pixels, args, mask), args, MAX_ANIMATION_PIXELS // count)
            frames.append(_prepare(resized, fmt, args))
    if not frames or (loop is not None and not 0 <= loop <= 65535):
        raise ValueError(t("Invalid animation or loop count.", "动画或循环次数无效。"))
    options: dict[str, Any] = dict(save_all=True, append_images=frames[1:], duration=durations)
    if loop is not None or fmt != "GIF":
        options["loop"] = 1 if loop is None else loop
    if fmt == "GIF":
        options.update(disposal=2, optimize=False, transparency=255, background=255)
    elif fmt == "WEBP":
        # Delta encoding can omit the alpha flag when only later frames clear pixels.
        options.update(kmin=1, kmax=1)
    return frames[0], options


def _encode(
    image: Image.Image, fmt: str, args: dict[str, Any], options: dict[str, Any]
) -> tuple[bytes, int | None]:
    if fmt == "ICO":
        options["sizes"] = [image.size]
    if fmt == "PNG":
        options["compress_level"] = args.get("png_compression", 6)
    if args.get("lossless"):
        options["lossless"] = True

    def save(quality: int | None) -> bytes:
        if quality is not None:
            options["quality"] = quality
        with BytesIO() as buf:
            image.save(buf, format=fmt, **options)
            return buf.getvalue()

    if fmt not in LOSSY or args.get("lossless"):
        return save(None), None
    high = int(args.get("quality", 85))
    limit = args.get("max_bytes")
    data = save(high)
    if limit is None or len(data) <= limit:
        return data, high
    low, high = 1, high - 1
    best: tuple[bytes, int] | None = None
    while low <= high:
        mid = (low + high) // 2
        data = save(mid)
        if len(data) <= limit:
            best = data, mid
            low = mid + 1
        else:
            high = mid - 1
    if best is None:
        raise ValueError(t("Cannot meet the size budget.", "当前尺寸无法满足文件大小限制。"))
    return best


def _format(args: dict[str, Any]) -> str:
    suffix = Path(args.get("to", "")).suffix[1:].lower() if "directory" not in args else ""
    fmt = FORMATS.get(args.get("format", suffix))
    if not fmt or (suffix and FORMATS.get(suffix) != fmt):
        raise ValueError(
            t(
                "Specify --format or a matching --to extension.",
                "请指定 --format 或匹配的 --to 扩展名。",
            )
        )
    Image.init()
    if args.get("animated"):
        if fmt not in ANIMATION_FORMATS or "frame" in args:
            raise ValueError(
                t(
                    "Use --animated with GIF, PNG or WebP and no --frame.",
                    "--animated 仅支持 GIF、PNG、WebP，且与 --frame 互斥。",
                )
            )
    elif "duration_ms" in args or "loop" in args:
        raise ValueError(t("Timing options require --animated.", "时长和循环参数需要 --animated。"))
    if not 0 <= args.get("frame", 0) < MAX_FRAMES or not 1 <= args.get("duration_ms", 1) <= 65535:
        raise ValueError(t("Frame index or duration out of range.", "帧索引或时长超出范围。"))
    alpha = args.get("alpha", "keep")
    if alpha not in {"keep", "extract", "invert", "remove", "luma", "mask", *CHANNELS}:
        raise ValueError(t("Unknown alpha mode.", "未知透明通道模式。"))
    if (alpha == "mask") != ("alpha_mask" in args):
        raise ValueError(
            t("Pair --alpha mask with --alpha-mask.", "--alpha mask 与 --alpha-mask 须同时指定。")
        )
    if not 0 <= args.get("opacity", 100) <= 100:
        raise ValueError(t("Opacity must be 0–100.", "不透明度须为 0–100。"))
    if fmt not in Image.SAVE:
        raise ValueError(t(f"{fmt} encoder unavailable.", f"{fmt} 编码器不可用。"))
    if args.get("lossless") and fmt != "WEBP":
        raise ValueError(t("--lossless requires WebP.", "--lossless 仅用于 WebP。"))
    if "png_compression" in args and fmt != "PNG":
        raise ValueError(t("--png-compression requires PNG.", "--png-compression 仅用于 PNG。"))
    if "max_percent" in args and ("max_bytes" in args or not 0 < args["max_percent"] <= 100):
        raise ValueError(
            t(
                "Use --max-percent (0,100] alone, without --max-bytes.",
                "--max-percent 应在 (0,100]，且不能与 --max-bytes 同用。",
            )
        )
    if {"quality", "max_bytes", "max_percent"}.intersection(args) and (
        fmt not in LOSSY or args.get("lossless")
    ):
        raise ValueError(
            t(
                "Quality and size budgets require lossy JPEG, WebP or AVIF.",
                "质量与文件大小限制仅用于有损 JPEG、WebP 或 AVIF。",
            )
        )
    return fmt


def _one(source: Path, target: Path, fmt: str, args: dict[str, Any]) -> dict[str, Any]:
    if target.exists() or target.is_symlink():
        raise FileExistsError(str(target))
    if not source.is_file():
        raise ValueError(t("Expected a regular image file.", "请输入普通图片文件。"))
    try:
        input_bytes = source.stat().st_size
        if not input_bytes:
            raise ValueError(t("Empty image file.", "图片文件为空。"))
        if "max_percent" in args:
            args = {**args, "max_bytes": int(input_bytes * args["max_percent"] / 100)}
        mask = None
        if "alpha_mask" in args:
            mask = _read(Path(args["alpha_mask"]).expanduser()).convert("L")
        if args.get("animated"):
            image, options = _animation(source, fmt, args, mask)
        else:
            pixels = _read(source, args.get("frame"))
            image = _prepare(_resize(_alpha(pixels, args, mask), args), fmt, args)
            options = {}
        data, quality = _encode(image, fmt, args, options)
    except (
        OSError,
        Image.DecompressionBombError,
        SyntaxError,
        OverflowError,
        RuntimeError,
        EOFError,
        IndexError,
        KeyError,
    ) as exc:
        raise ValueError(t("Cannot decode or encode this image.", "图片解码或编码失败。")) from exc
    return {
        **write_new_file(target, data),
        "input_bytes": input_bytes,
        "saved_percent": round(100 * (input_bytes - len(data)) / input_bytes, 2),
        "source": args.get("artifact", str(source.absolute())),
        "format": "jp2" if fmt == "JPEG2000" else fmt.lower(),
        "width": image.width,
        "height": image.height,
        "quality": quality,
    }


def _batch(args: dict[str, Any], fmt: str, extension: str) -> tuple[str, dict[str, Any]]:
    root = Path(args["directory"]).expanduser().resolve()
    dest = Path(args["to"]).expanduser()
    if not root.is_dir():
        raise ValueError(t("Input directory not found.", "输入目录不存在。"))
    if dest.is_symlink() or (dest.exists() and not dest.is_dir()):
        raise ValueError(
            t(
                "Expected an output directory, not a file or link.",
                "输出应为目录，不能是文件或链接。",
            )
        )
    dest = dest.resolve()
    if dest.is_relative_to(root) or root.is_relative_to(dest):
        raise ValueError(
            t("Input and output directories must not overlap.", "输入目录和输出目录不能重叠。")
        )
    paths = root.rglob("*") if args.get("recursive") else root.iterdir()
    pairs = [
        (p, dest / p.relative_to(root).with_suffix(extension))
        for p in sorted(paths)
        if p.suffix[1:].lower() in FORMATS.keys() - {"pdf"} and not p.is_symlink() and p.is_file()
    ]
    if not pairs:
        raise ValueError(t("No supported images found.", "没有找到支持的图片。"))
    names = Counter(str(target).casefold() for _, target in pairs)
    items = []
    failed = 0
    for source, target in pairs:
        try:
            if names[str(target).casefold()] > 1:
                raise ValueError(t("Output name collision.", "输出文件名冲突。"))
            if target.parent.resolve() != target.parent or not source.resolve().is_relative_to(
                root
            ):
                raise ValueError(t("Unsafe linked path.", "不安全的链接路径。"))
            items.append({"ok": True, **_one(source, target, fmt, args)})
            continue
        except FileExistsError:
            message = t("Destination exists.", "目标已存在。")
        except ValueError as exc:
            message = str(exc)
        except (OSError, RuntimeError):
            message = t("Cannot access path.", "路径无法访问。")
        failed += 1
        items.append({"ok": False, "source": str(source), "path": str(target), "error": message})
    succeeded = len(items) - failed
    report: dict[str, Any] = {
        "mode": "directory",
        "items": items,
        "failed": failed,
        "succeeded": succeeded,
        "path": str(dest),
    }
    if failed:
        report["error"] = {
            "type": "partial_failure" if succeeded else "save_failed",
            "message": t(f"{failed} image exports failed.", f"{failed} 张图片导出失败。"),
        }
        return ("partial_success" if succeeded else "failed"), report
    return "succeeded", report


def export_images(args: dict[str, Any], artifact: Path | None = None) -> tuple[str, dict[str, Any]]:
    """Export validated CLI arguments; artifact is resolved by the workspace container."""
    fmt = _format(args)
    extension = {"JPEG": ".jpg", "TIFF": ".tiff", "JPEG2000": ".jp2"}.get(fmt, "." + fmt.lower())
    if args.get("format") == "apng":
        extension = ".apng"
    if "directory" in args:
        return _batch(args, fmt, extension)
    source = artifact if artifact is not None else Path(args["file"]).expanduser()
    target = (
        Path(args["to"]).expanduser() if "to" in args else source.with_suffix(".imagen" + extension)
    )
    try:
        result = _one(source, target, fmt, args)
    except FileExistsError:
        return "conflict", {
            "error": {
                "message": t(
                    "Destination exists. Choose a new --to path.", "目标已存在，请更换 --to 路径。"
                )
            }
        }
    return "succeeded", {"mode": "file", "provider": "local", "stored": False, **result}
