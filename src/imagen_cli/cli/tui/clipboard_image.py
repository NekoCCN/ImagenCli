"""Read pixels only on an explicit paste, never follow clipboard filenames."""

from io import BytesIO

from PIL import Image, ImageGrab

from imagen_cli.storage.artifacts import MAX_BYTES, MAX_PIXELS


def clipboard_png() -> bytes | None:
    try:
        source = ImageGrab.grabclipboard()
        if not isinstance(source, Image.Image):
            return None
        with source:
            if source.width * source.height > MAX_PIXELS:
                return None
            with source.convert("RGBA") as pixels, BytesIO() as stream:
                pixels.info.clear()
                pixels.save(stream, format="PNG")
                return stream.getvalue() if stream.tell() <= MAX_BYTES else None
    except (OSError, ValueError, NotImplementedError, Image.DecompressionBombError):
        return None
