from io import BytesIO

from PIL import Image, ImageGrab


def test_clipboard_takes_pixels_not_filenames_or_metadata(monkeypatch):
    from imagen_cli.cli.tui.clipboard_image import clipboard_png

    image = Image.new("RGBA", (4, 3), (10, 20, 30, 150))
    image.info["exif"] = b"private"
    monkeypatch.setattr(ImageGrab, "grabclipboard", lambda: image)
    content = clipboard_png()
    with Image.open(BytesIO(content)) as decoded:
        assert decoded.format == "PNG" and decoded.size == (4, 3)
        assert decoded.getpixel((0, 0)) == (10, 20, 30, 150)
        assert "exif" not in decoded.info
    monkeypatch.setattr(ImageGrab, "grabclipboard", lambda: ["private.png"])
    assert clipboard_png() is None


def test_clipboard_without_image_reader(monkeypatch):
    from imagen_cli.cli.tui.clipboard_image import clipboard_png

    def missing_tool():
        raise NotImplementedError("no image reader")

    monkeypatch.setattr(ImageGrab, "grabclipboard", missing_tool)
    assert clipboard_png() is None
