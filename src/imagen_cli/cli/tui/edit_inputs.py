import asyncio
import shlex
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from rich.text import Text
from textual import events, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, DataTable, Input, Static

from imagen_cli.i18n import t
from imagen_cli.providers.routes import edit_input_limit

from .modal import Modal


def creation_operation(operation: str, has_inputs: bool) -> str:
    return "edit" if has_inputs else operation


def _image_paths(text: str) -> list[Path]:
    from .app import _IMAGE_SUFFIXES

    def image(value: str) -> Path | None:
        if value.startswith("file://"):
            uri = urlsplit(value)
            if uri.netloc not in {"", "localhost"}:
                return None
            value = unquote(uri.path)
        path = Path(value)
        if path.suffix.casefold() not in _IMAGE_SUFFIXES:
            return None
        path = path.expanduser().absolute()
        return path if path.is_file() else None

    # Try each line verbatim first: a single unquoted filename may contain spaces.
    paths = []
    try:
        for line in text.strip().splitlines():
            if not line.strip():
                continue
            direct = image(line.strip())
            if direct is not None:
                paths.append(direct)
                continue
            for token in shlex.split(line):
                path = image(token)
                if path is None:
                    return []
                paths.append(path)
    except (OSError, RuntimeError, ValueError):
        return []
    return paths


class ImagePrompt(Input):
    def attach(self, text: str) -> bool:
        if not self.screen.query(EditInputs):
            return False
        paths = _image_paths(text)
        if not paths:
            return False
        self.screen.query_one(EditInputs).add_files(paths)
        return True

    def on_paste(self, event: events.Paste) -> None:
        if self.attach(event.text):
            event.prevent_default()
            event.stop()

    def action_paste(self) -> None:
        if not self.attach(self.app.clipboard):
            super().action_paste()


class LibraryPicker(Modal[str | None]):
    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, artifacts: list[tuple[str, str]]) -> None:
        super().__init__()
        self.artifacts = artifacts
        self.table: DataTable[Any] = DataTable(id="edit-artifacts", cursor_type="row")

    def compose(self) -> ComposeResult:
        with Vertical(id="picker", classes="panel"):
            yield Static(t("Current session", "当前会话"), classes="panel-title")
            yield self.table
            with Horizontal(classes="dialog-actions"):
                yield Button(t("Add", "添加"), id="edit-add", variant="primary")
                yield Button(t("Cancel", "取消"), id="edit-cancel")

    def on_mount(self) -> None:
        self.table.add_column(t("Library image", "库中图片"))
        for label, identity in self.artifacts:
            self.table.add_row(Text(label), key=identity)
        self.table.focus()

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        event.stop()
        self.dismiss(str(event.row_key.value))

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.dismiss(
            self.artifacts[self.table.cursor_row][1] if event.button.id == "edit-add" else None
        )

    def action_cancel(self) -> None:
        self.dismiss(None)


class EditInputs(Vertical):
    BINDINGS = [
        Binding("ctrl+up", "move(-1)", "Up"),
        Binding("ctrl+down", "move(1)", "Down"),
        Binding("delete", "remove", "Remove"),
    ]

    def __init__(self, inputs: list[str], artifacts: list[tuple[str, str]], operation: str) -> None:
        super().__init__()
        self.operation = operation
        self.sources = list(inputs)
        self.artifacts = artifacts
        self.labels = {identity: label for label, identity in artifacts}
        self.table: DataTable[Any] = DataTable(id="edit-inputs", cursor_type="row")
        self.limit = Static(id="edit-limit", markup=False)
        self.directory = Path.home()
        self.maximum = 0
        self.hint = ""
        self.pasting = False
        self.pasted: set[str] = set()

    def compose(self) -> ComposeResult:
        yield self.limit
        with Horizontal(classes="field"):
            yield Button(t("+ File", "+ 本机"), id="edit-file")
            yield Button(t("+ Library", "+ 库"), id="edit-library", disabled=not self.artifacts)
            yield Button(t("Paste image F6", "粘贴图片 F6"), id="edit-paste")
            yield Button(t("↑ Up", "↑ 上移"), id="edit-up")
            yield Button(t("↓ Down", "↓ 下移"), id="edit-down")
            yield Button(t("Remove", "移除"), id="edit-remove")
        yield self.table

    def on_mount(self) -> None:
        self.table.add_columns(
            "#", t("Source", "来源"), t("Image · Ctrl+↑↓ / Del", "图片 · Ctrl+↑↓ / Del")
        )
        self._rows(0)

    def set_route(self, provider: str, family: str, model: str) -> None:
        self.maximum = edit_input_limit(provider, family, model)
        if not provider:
            self.hint = t("Choose a profile", "请选择端点")
        elif not self.maximum:
            self.hint = t("Edit unavailable", "此端点不支持编辑")
        elif provider == "novelai":
            self.hint = t("One primary · references below", "仅一张主图 · 参考图在下方设置")
        elif provider == "gemini" and model.rsplit("/", 1)[-1] == "gemini-2.5-flash-image":
            self.hint = t("3 or fewer recommended", "建议不超过 3 张")
        else:
            self.hint = t("Sent in order", "按顺序发送")
        self._status()

    def _status(self) -> None:
        count = len(self.sources)
        exceeded = bool(self.maximum and count > self.maximum)
        hint = (
            t("Over limit · remove images", "超出上限，请移除部分图片") if exceeded else self.hint
        )
        total = f"{count}/{self.maximum}" if self.maximum else str(count)
        edit = creation_operation(self.operation, bool(count)) == "edit"
        mode = t("Edit", "编辑") if edit else t("Generate", "生成")
        if not edit and self.maximum:
            hint = t("Add an image to edit", "添加图片后转为编辑")
        self.limit.update(t(f"{mode} · Inputs {total} · {hint}", f"{mode} · 输入 {total} · {hint}"))
        self.limit.set_class(exceeded, "over-limit")

    def _rows(self, row: int) -> None:
        self.table.clear()
        if self.operation == "generate":
            self.screen.query_one("#form-status", Static).update(
                t("Edit images", "编辑图片") if self.sources else t("Generate image", "生成图片")
            )
        for index, source in enumerate(self.sources, 1):
            kind, _, value = source.partition(":")
            local = kind == "file"
            if source in self.pasted:
                origin, label = t("Clipboard", "剪贴板"), Path(value).name
            elif local:
                origin, label = t("File", "本机"), f"{Path(value).name} · {Path(value).parent}"
            else:
                origin, label = t("Library", "库"), self.labels[value]
            self.table.add_row(f"{index:02}", origin, Text(label))
        self.table.display = bool(self.sources)
        if self.sources:
            self.table.move_cursor(row=min(row, len(self.sources) - 1))
        self._buttons()
        self._status()

    def _buttons(self) -> None:
        row = self.table.cursor_row
        self.query_one("#edit-up", Button).disabled = not self.sources or row == 0
        self.query_one("#edit-down", Button).disabled = row >= len(self.sources) - 1
        self.query_one("#edit-remove", Button).disabled = not self.sources

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        event.stop()
        self._buttons()

    def add_files(self, paths: list[Path]) -> None:
        self.directory = paths[-1].parent
        self.sources.extend("file:" + str(path) for path in paths)
        self._rows(len(self.sources) - 1)

    def action_paste_image(self) -> None:
        if not self.pasting:
            self.pasting = True
            self.query_one("#edit-paste", Button).disabled = True
            self.screen.query_one("#submit", Button).disabled = True
            self._paste_image()

    @work(group="paste-image")
    async def _paste_image(self) -> None:
        from .app import WorkbenchApp
        from .clipboard_image import clipboard_png

        app = self.app
        try:
            png = await asyncio.to_thread(clipboard_png)
            if not self.is_attached or not app.is_running:
                return
            if not png or not isinstance(app, WorkbenchApp):
                self.notify(t("No image on the clipboard", "剪贴板中没有图片"), severity="warning")
                return
            source = "file:" + str(app.save_clipboard_image(png))
            self.pasted.add(source)
            self.sources.append(source)
            self._rows(len(self.sources) - 1)
        except (OSError, RuntimeError):
            if self.is_attached and app.is_running:
                self.notify(t("Cannot paste image", "无法粘贴图片"), severity="error")
        finally:
            self.pasting = False
            if self.is_attached and app.is_running:
                self.query_one("#edit-paste", Button).disabled = False
                self.screen.query_one("#submit", Button).disabled = False

    def _file(self) -> None:
        from .app import _IMAGE_SUFFIXES, FilePickerScreen

        def picked(path: Path | None) -> None:
            if path is not None and self.is_mounted:
                self.add_files([path])
                self.table.focus()

        self.app.push_screen(
            FilePickerScreen(
                start=self.directory, title=t("Add image", "添加图片"), suffixes=_IMAGE_SUFFIXES
            ),
            picked,
        )

    def _library(self) -> None:
        def picked(identity: str | None) -> None:
            if identity is not None and self.is_mounted:
                self.sources.append("artifact:" + identity)
                self._rows(len(self.sources) - 1)
                self.table.focus()

        self.app.push_screen(LibraryPicker(self.artifacts), picked)

    def action_move(self, delta: int) -> None:
        row = self.table.cursor_row
        if 0 <= row + delta < len(self.sources):
            self.sources.insert(row + delta, self.sources.pop(row))
            self._rows(row + delta)
            self.table.focus()

    def action_remove(self) -> None:
        if self.sources:
            row = self.table.cursor_row
            self.sources.pop(row)
            self._rows(row)
            (self.table if self.sources else self.query_one("#edit-file")).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        actions = {
            "edit-file": self._file,
            "edit-library": self._library,
            "edit-paste": self.action_paste_image,
            "edit-up": lambda: self.action_move(-1),
            "edit-down": lambda: self.action_move(1),
            "edit-remove": self.action_remove,
        }
        actions[str(event.button.id)]()
