"""Optional field suggestions. Only the original input participates in submission."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.widgets import Button, Input, Static

from imagen_cli.i18n import t

from .modal import Modal

if TYPE_CHECKING:
    from .forms import ChoiceForm


def suggestions(key: str) -> list[tuple[str, str]]:
    if key == "background":
        return [
            (t("White", "白色"), "#ffffff"),
            (t("Black", "黑色"), "#000000"),
            (t("Gray", "灰色"), "#808080"),
            (t("Green", "绿幕"), "#00ff00"),
        ]
    if key == "max_bytes":
        return [(f"{n} KiB", str(n * 1024)) for n in (100, 256, 512, 1024, 2048)]
    if key == "quality":
        return [
            (t("Smaller", "体积优先"), "60"),
            (t("Balanced", "均衡"), "85"),
            (t("High quality", "高画质"), "95"),
            (t("Highest", "最高画质"), "100"),
        ]
    if key == "crf":
        return [
            (t("High quality", "高画质"), "18"),
            (t("Balanced", "均衡"), "23"),
            (t("Smaller", "体积优先"), "28"),
        ]
    values = {
        "percent": (25, 50, 75, 100, 150, 200),
        "max_percent": (10, 25, 50, 75),
        "width": (512, 720, 1080, 1280, 1920, 3840),
        "height": (480, 512, 720, 1080, 2160),
        "max_edge": (512, 1024, 1280, 1920, 2048, 4096),
        "opacity": (0, 25, 50, 75, 100),
        "fps": (10, 15, 24, 25, 30, 60),
        "duration_ms": (40, 80, 100, 200, 500, 1000),
        "duration": (1, 3, 5, 10, 15, 30),
        "start": (0, 1, 5, 10, 30, 60),
        "png_compression": (0, 3, 6, 9),
        "columns": (2, 3, 4, 5, 6),
        "cell": (128, 256, 512, 1024),
    }
    return [(str(n), str(n)) for n in values.get(key, ())]


class Suggestions(Modal[str | None]):
    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, label: str, key: str) -> None:
        super().__init__()
        self.label = label
        self.options = suggestions(key)

    def compose(self) -> ComposeResult:
        with Vertical(classes="panel", id="suggestions"):
            yield Static(self.label, classes="panel-title")
            for label, value in self.options:
                text = value if label == value else f"{label}   {value}"
                yield Button(text, id="preset-" + value.removeprefix("#"), name=value)
            yield Button(t("Cancel", "取消"), id="preset-cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.dismiss(event.button.name)

    def action_cancel(self) -> None:
        self.dismiss(None)


def path_mode(command: str, key: str) -> str:
    if command == "generative":
        return {"model_dir": "directory", "mask": "open"}.get(key, "")
    if key == "pipeline" and command in {"transform", "image batch"}:
        return "open"
    if key == "directory" or key == "to" and command.endswith(" batch"):
        return "directory"
    if key in {"file", "files", "second_file", "alpha_mask", "text_manifest"}:
        return "open"
    if key == "path" and command == "session import-image":
        return "open"
    if key == "path" and command == "asset save":
        return "save"
    if key == "to" and command != "watermark update":
        return "save"
    return ""


def guide_label(command: str, key: str) -> str:
    if path_mode(command, key):
        return t("Add file", "添加文件") if key == "files" else t("Browse", "浏览")
    if command in {"image export", "video export", "sheet"} and suggestions(key):
        return t("Presets", "常用值")
    return ""


def browse_generative(field: Input, key: str) -> None:
    from .app import _IMAGE_SUFFIXES, FilePickerScreen

    mode = path_mode("generative", key)
    try:
        path = Path(field.value.strip()).expanduser().absolute()
        start = path if path.is_dir() else path.parent
        if not start.is_dir():
            start = Path.cwd()
    except (OSError, RuntimeError, ValueError):
        field.notify(t("Check the path", "请检查路径"), severity="error")
        return

    def picked(result: Path | None) -> None:
        if result is not None and field.is_mounted:
            field.value = str(result)
            field.focus()

    title = (
        t("Local model folder", "本机模型目录")
        if mode == "directory"
        else t("Grayscale mask · white = edit", "灰度蒙版 · 白色为编辑区域")
    )
    field.app.push_screen(
        FilePickerScreen(start=start, mode=mode, title=title, suffixes=_IMAGE_SUFFIXES), picked
    )


def browse(form: ChoiceForm, field: Input, mode: str) -> None:
    from .app import _IMAGE_SUFFIXES, _VIDEO_SUFFIXES, FilePickerScreen

    key = str(field.id)
    command = form.command
    video = command == "video export" or command.startswith("watermark video ")
    suffixes = _VIDEO_SUFFIXES | {".gif"} if video else _IMAGE_SUFFIXES
    if command == "watermark synthid":
        suffixes = _IMAGE_SUFFIXES | _VIDEO_SUFFIXES | {".mp3", ".wav", ".m4a", ".flac", ".ogg"}
    if key == "text_manifest":
        suffixes = frozenset({".json", ".jsonl", ".txt"})
    if key == "pipeline":
        suffixes = frozenset({".json"})
    if command == "session export":
        suffixes = frozenset({".zip"})
    if key == "to" and form.query("#source") and form.field_value("source") == "directory":
        mode = "directory"

    previous = field.value.strip()
    files: list[str] = []
    if key == "files" and previous:
        try:
            files = (
                json.loads(previous)
                if previous.startswith("[")
                else [s.strip() for s in previous.split(",") if s.strip()]
            )
            if not isinstance(files, list) or not all(isinstance(s, str) for s in files):
                raise ValueError
        except ValueError:
            form.notify(t("Check the file list first", "请先检查文件列表"), severity="error")
            return
        previous = files[-1] if files else ""
    source = form.field_value("file") if form.query("#file") else ""
    try:
        start = Path.cwd()
        filename = ""
        if previous or source:
            path = Path(previous or source).expanduser().absolute()
            start = path if path.is_dir() else path.parent
            if mode == "save" and not path.is_dir():
                ext = form.field_value("format") if form.query("#format") else "auto"
                suffix = path.suffix if ext == "auto" else "." + ext
                if command in {"transform", "superres run", "matting run"}:
                    suffix = ".png"
                filename = path.name if previous else f"{path.stem}.imagen{suffix}"
        if not start.is_dir():
            start = Path.cwd()
    except (OSError, RuntimeError, ValueError):
        form.notify(t("Check the path", "请检查路径"), severity="error")
        return

    def picked(result: Path | None) -> None:
        if result is not None and field.is_mounted:
            field.value = (
                json.dumps([*files, str(result)], ensure_ascii=False)
                if key == "files"
                else str(result)
            )
            field.focus()

    title = {
        "open": t("Choose file", "选择文件"),
        "save": t("Save as", "另存为"),
        "directory": t("Choose folder", "选择目录"),
    }[mode]
    form.app.push_screen(
        FilePickerScreen(start=start, mode=mode, title=title, filename=filename, suffixes=suffixes),
        picked,
    )
