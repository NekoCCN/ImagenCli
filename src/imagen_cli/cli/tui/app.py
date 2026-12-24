"""Terminal UI: browsing, confirmed writes and a local transform panel."""

from __future__ import annotations

import asyncio
import copy
import json
import math
import mimetypes
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from threading import Event
from typing import Any, cast

from PIL import Image
from rich.cells import cell_len
from rich.filesize import decimal
from rich.text import Text
from textual import events, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.theme import Theme
from textual.widgets import Button, DataTable, Input, ProgressBar, Select, SelectionList, Static

from imagen_cli.application import cache_service, matting, media_ops, superres
from imagen_cli.application.operator_catalog import PRESET_PIPELINES as PRESETS
from imagen_cli.cli.human import render as human_render
from imagen_cli.cli.options import (
    COMMAND_CONTROLS,
    LOCAL_TIMEOUT_COMMANDS,
    SharedOptions,
)
from imagen_cli.cli.registry import COMMANDS, command_summary, discover
from imagen_cli.cli.renderers import data_error, error_message
from imagen_cli.i18n import is_chinese, language, reset_language, set_language, t
from imagen_cli.providers import vocabulary
from imagen_cli.storage import queries
from imagen_cli.storage.artifacts import ArtifactStore
from imagen_cli.storage.private_state import PrivateStateStore
from imagen_cli.storage.repositories import Repositories

from . import preview
from .edit_inputs import creation_operation
from .forms import ChoiceForm, CreationForm, ModelUseForm, ProviderForm, SheetForm
from .gpu_form import GPUForm
from .guidance import browse_generative, guide_label
from .image_export import ImageExportForm, VideoExportForm, export_lines, export_title
from .modal import Modal
from .model_process import ModelProcessScreen
from .pipeline import (
    EXTENSIONS,
    MODEL_OPS,
    check_generative,
    components,
    generative_mode,
    preview_size,
)


@dataclass
class Deps:
    repositories: Repositories
    store: ArtifactStore
    audit: Callable[..., list[cache_service.Entry]] = cache_service.audit
    purge: Callable[..., dict[str, Any]] = cache_service.purge
    delete_session: Callable[[Repositories, str], dict[str, Any]] | None = None
    fork: Callable[..., tuple[str, dict[str, Any]]] | None = None
    export: Callable[..., tuple[str, dict[str, Any]]] | None = None
    transform: Callable[..., dict[str, Any]] | None = None
    profile_set: Callable[[dict[str, Any]], tuple[str, dict[str, Any]]] | None = None
    models_refresh: Callable[[str], tuple[str, dict[str, Any]]] | None = None
    models_add: Callable[[str, str], tuple[str, dict[str, Any]]] | None = None
    models_use: Callable[[str, str], tuple[str, dict[str, Any]]] | None = None
    open_artifact: Callable[[str, bool], tuple[str, dict[str, Any]]] | None = None
    skills_list: Callable[..., tuple[str, dict[str, Any]]] | None = None
    skills_install: Callable[..., tuple[str, dict[str, Any]]] | None = None
    skills_update: Callable[..., tuple[str, dict[str, Any]]] | None = None
    skills_uninstall: Callable[..., tuple[str, dict[str, Any]]] | None = None
    import_image: Callable[[str, str], tuple[str, dict[str, Any]]] | None = None
    save_artifact: Callable[[str, str], tuple[str, dict[str, Any]]] | None = None
    create_session: Callable[..., dict[str, Any]] | None = None
    execute: Callable[[str, dict[str, Any]], tuple[str, dict[str, Any]]] | None = None
    secret_ref: Callable[[str, str], str] | None = None
    private_store: PrivateStateStore | None = None
    workspace_root: Path | None = None
    options: SharedOptions | None = None

    def __post_init__(self) -> None:
        if self.delete_session is None:
            from imagen_cli.application.cleanup_service import delete_session

            self.delete_session = delete_session
        if self.fork is None:
            self.fork = self._fork
        if self.export is None:
            self.export = self._export
        if self.transform is None:
            self.transform = self._transform
        if self.profile_set is None:
            self.profile_set = self._profile_set
        if self.models_refresh is None:
            self.models_refresh = self._models_refresh
        if self.models_add is None:
            self.models_add = self._models_add
        if self.models_use is None:
            self.models_use = self._models_use
        if self.open_artifact is None:
            self.open_artifact = self._open_artifact
        if self.skills_list is None:
            self.skills_list = self._skills_list
        if self.skills_install is None:
            self.skills_install = self._skills_install
        if self.skills_update is None:
            self.skills_update = self._skills_update
        if self.skills_uninstall is None:
            self.skills_uninstall = self._skills_uninstall
        if self.import_image is None:
            self.import_image = self._import_image
        if self.save_artifact is None:
            self.save_artifact = self._save_artifact
        if self.create_session is None:
            self.create_session = self._create_session
        if self.secret_ref is None:
            self.secret_ref = self._secret_ref

    def _fork(
        self,
        session_id: str,
        *,
        turn_id: str,
        name: str,
        artifact_ids: tuple[str, ...],
    ) -> tuple[str, dict[str, Any]]:
        from imagen_cli.cli.commands import history

        return history.fork_(
            self.repositories,
            session_id,
            turn_id=turn_id,
            name=name,
            artifact_ids=artifact_ids,
        )

    def _export(self, session_id: str, destination: str) -> tuple[str, dict[str, Any]]:
        from imagen_cli.cli.commands import history

        return history.export_(self.repositories, self.store, session_id, destination)

    def _import_image(self, session: str, path: str) -> tuple[str, dict[str, Any]]:
        from imagen_cli.cli.commands.history import import_image_

        return import_image_(self.repositories, self.store, session, path)

    def _save_artifact(self, artifact: str, destination: str) -> tuple[str, dict[str, Any]]:
        from imagen_cli.cli.commands.asset import save_

        return save_(self.repositories, self.store, artifact, destination)

    def _transform(
        self,
        artifact: str,
        pipeline: list[dict[str, Any]],
        session: str,
    ) -> dict[str, Any]:
        from imagen_cli.application import postprocess_service

        return postprocess_service.apply(
            self.repositories,
            self.store,
            artifact,
            pipeline,
            session_id=session,
        )

    def _profile_set(self, parameters: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        from imagen_cli.cli.commands import profile as profile_command

        data = profile_command.build_set(parameters)
        return profile_command.execute(
            self.repositories,
            "profile set",
            profile=parameters["profile"],
            data=data,
        )

    def _models_refresh(self, profile: str) -> tuple[str, dict[str, Any]]:
        from functools import partial

        from imagen_cli.cli.commands import models
        from imagen_cli.execution.configured import resolve_credential

        return models.refresh_(
            self.repositories,
            profile,
            send_credential=True,
            resolve_credential=partial(resolve_credential, private_store=self.private_store),
        )

    def _models_add(self, profile: str, model: str) -> tuple[str, dict[str, Any]]:
        from imagen_cli.cli.commands import models

        return models.add_(self.repositories, profile, model)

    def _models_use(self, profile: str, model: str) -> tuple[str, dict[str, Any]]:
        from imagen_cli.cli.commands import models

        return models.use_(self.repositories, profile, model)

    def _skills_list(self, **kwargs: Any) -> tuple[str, dict[str, Any]]:
        from imagen_cli.application import skills_service

        return skills_service.list_(**kwargs)

    def _skills_install(self, names: Any, **kwargs: Any) -> tuple[str, dict[str, Any]]:
        from imagen_cli.application import skills_service

        return skills_service.install_(names, **kwargs)

    def _skills_update(self, names: Any, **kwargs: Any) -> tuple[str, dict[str, Any]]:
        from imagen_cli.application import skills_service

        return skills_service.update_(names, **kwargs)

    def _skills_uninstall(self, names: Any, **kwargs: Any) -> tuple[str, dict[str, Any]]:
        from imagen_cli.application import skills_service

        return skills_service.uninstall_(names, **kwargs)

    def _open_artifact(self, artifact: str, folder: bool) -> tuple[str, dict[str, Any]]:
        from imagen_cli.application.opener import open_path

        path = self.store.get(artifact)
        if path is None:
            return "not_found", {}
        open_path(path, folder=folder)
        return "succeeded", {
            "artifact": artifact,
            "path": str(path.parent if folder else path),
            "opened": "folder" if folder else "image",
        }

    def _secret_ref(self, profile: str, key: str) -> str:
        if self.private_store is None:
            raise ValueError("private credential storage is unavailable")
        return self.private_store.write_credential(profile, key)

    def _create_session(
        self,
        name: str,
        intent: str = "",
        profile: str | None = None,
        model: str | None = None,
    ) -> dict[str, Any]:
        from imagen_cli.application.session_service import SessionService

        row = SessionService(self.repositories, self.store).create_session(
            name,
            intent=intent,
            default_profile_id=profile,
            default_model=model,
        )
        return row.model_dump(mode="json")


def _sanitize(value: object) -> str:
    return "".join(char for char in str(value) if char.isprintable())


def _executor(
    deps: Deps, options: SharedOptions | None = None, progress: Any = None
) -> Callable[[str, dict[str, Any]], tuple[str, dict[str, Any]]]:
    """Workers get their own connection; the app's connection stays on the UI thread."""
    assert deps.execute is not None
    if deps.workspace_root is None:
        return deps.execute
    root = str(deps.workspace_root)
    options = options or deps.options or SharedOptions()

    def run(command: str, arguments: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        from imagen_cli.application.container import Container

        with Container(workspace=root, options=options, progress=progress) as container:
            return container.execute(command, arguments)

    return run


_TONES = {
    "muted": "#b0b7c2",
    "info": "#f2c879",
    "ok": "#81c995",
    "error": "#ed8b8b",
}

# Schema field names stay the machine contract; only the visible label is translated.
_FIELD_LABELS = {
    "prompt": ("Prompt", "提示词"),
    "profile": ("Profile", "配置"),
    "model": ("Model", "模型"),
    "count": ("Count", "数量"),
    "size": ("Size", "尺寸"),
    "name": ("Name", "名称"),
    "intent": ("Intent", "意图"),
    "session": ("Session", "会话"),
    "operation": ("Operation", "操作"),
    "artifact": ("Artifact", "产物"),
    "artifact_id": ("Artifact", "产物"),
    "plan_id": ("Plan", "计划"),
    "destination": ("Destination path", "目标路径"),
    "provider": ("Provider", "供应商"),
    "family": ("Endpoint type", "端点类型"),
    "base_url": ("Endpoint", "端点"),
    "model_default": ("Default model", "默认模型"),
    "credential_ref": ("Credential reference", "凭证引用"),
    "api_key": ("API key", "API key"),
    "revision": ("Revision", "修订"),
    "limit": ("Limit", "条数"),
    "cursor": ("Cursor", "游标"),
    "digest": ("Digest", "摘要"),
    "pipeline": ("Pipeline", "流水线"),
    "op": ("Operation", "操作"),
    "archive": ("Archive path", "归档路径"),
    "dry_run": ("Dry run", "仅演示"),
    "yes": ("Confirm", "确认"),
    "folder": ("Folder", "目录"),
    "send_credential": ("Send credential", "发送凭证"),
    "timeout": ("Timeout", "超时"),
    "wait": ("Wait for completion", "等待完成"),
    "async": ("Async", "异步"),
    "async_": ("Async", "异步"),
    "concurrency": ("Concurrency", "并发"),
    "skill": ("Skill", "技能"),
    "scope": ("Scope", "范围"),
    "force": ("Overwrite", "覆盖"),
}


def _label(name: str) -> str:
    labels = _FIELD_LABELS.get(name)
    return t(*labels) if labels else name


_KEYBAR_KEYS: list[tuple[str, tuple[str, str]]] = [
    ("g", ("Generate", "生成")),
    ("m", ("Edit", "编辑")),
    ("t", ("Process", "后处理")),
    ("o", ("Open", "打开")),
    ("d", ("Delete", "删图")),
    ("x", ("Delete session", "删除会话")),
    ("[ ]", ("Artifacts", "产物")),
    ("v", ("Providers", "端点")),
    ("s", ("Local models", "本地模型")),
    ("n", ("New", "新建")),
    ("e", ("Export", "导出")),
    ("u", ("Model processing", "模型处理")),
    ("c", ("Cache", "缓存")),
    ("f", ("Fork", "分支")),
    ("r", ("Refresh", "刷新")),
    ("l", ("Language", "语言")),
    ("i", ("Import", "导入")),
    ("S", ("Save as", "另存")),
    ("q", ("Quit", "退出")),
]
_KEYBAR_TAIL = [(":", ("Commands", "命令")), ("?", ("Help", "帮助"))]
_KEYBAR_EMPTY_WORKSPACE = {"i", "t", "u", "n", "v", "s", "c", "l", "q"}


def _ellipsize(value: str, width: int) -> str:
    """Cut a cell to its column so a clipped name reads as clipped, not as a typo."""
    if cell_len(value) <= width:
        return value
    kept = value
    while kept and cell_len(kept) + 1 > width:
        kept = kept[:-1]
    return kept + "…"


def _keybar_width(key: str, label: str) -> int:
    """Cells one legend entry takes, key badge included."""
    return cell_len(f" {key} ") + cell_len(f" {label}")


def _keybar(entries: list[tuple[str, str]], width: int) -> Text:
    """Fit the legend to the terminal: commands and help stay, the rest is cut from the end."""
    text = Text()
    if not entries:
        return text
    # One separator between entries, and the tail always keeps its slot.
    tail_width = sum(_keybar_width(key, label) + 1 for key, label in entries[-2:])
    budget = max(0, width - tail_width)
    shown: list[tuple[str, str]] = []
    used = 0
    for key, label in entries[:-2]:
        cost = _keybar_width(key, label) + 1
        if used + cost > budget:
            break
        used += cost
        shown.append((key, label))
    for key, label in shown + entries[-2:]:
        if text:
            text.append(" ")
        text.append(f" {key} ", style="bold #24131b on #e98cab")
        text.append(f" {label}", style="#9aa2af")
    return text


class ConfirmScreen(Modal[bool]):
    """Yes/No dialog with No selected first; Enter confirms the highlighted choice."""

    BINDINGS = [
        Binding("left", "select_no", "", show=False),
        Binding("right", "select_yes", "", show=False),
        Binding("h", "select_no", "", show=False),
        Binding("l", "select_yes", "", show=False),
        Binding("enter", "confirm", t("Confirm", "确认")),
        Binding("n", "answer_no", t("No", "否")),
        Binding("y", "answer_yes", t("Yes", "是")),
        Binding("escape", "cancel", t("Cancel", "取消")),
    ]

    def __init__(self, prompt: str, *, markup: bool = True) -> None:
        super().__init__()
        self.prompt = prompt
        self.markup = markup

    def compose(self) -> ComposeResult:
        yield Vertical(
            Static(self.prompt, classes="panel-title", markup=self.markup),
            Horizontal(
                Button(t("No", "否"), id="confirm-no"),
                Button(t("Yes", "是"), id="confirm-yes", variant="error"),
                classes="dialog-actions",
            ),
            Static(
                t(
                    "←/→ or Tab choose · Enter confirm · Esc cancel",
                    "←/→ 或 Tab 选择 · Enter 确认 · Esc 取消",
                ),
                classes="panel-hint",
            ),
            classes="panel",
            id="confirm",
        )

    def on_mount(self) -> None:
        self.action_select_no()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.dismiss(event.button.id == "confirm-yes")

    def action_select_no(self) -> None:
        self.query_one("#confirm-no", Button).focus()

    def action_select_yes(self) -> None:
        self.query_one("#confirm-yes", Button).focus()

    def action_confirm(self) -> None:
        self.dismiss(self.focused is self.query_one("#confirm-yes", Button))

    def action_answer_no(self) -> None:
        self.dismiss(False)

    def action_answer_yes(self) -> None:
        self.dismiss(True)

    def action_cancel(self) -> None:
        self.dismiss(False)


class LocationScreen(Modal[bool | None]):
    """False means local, True means current library, None cancels."""

    BINDINGS = [
        Binding("escape", "cancel", "", show=False),
        Binding("left", "local", "", show=False),
        Binding("right", "library", "", show=False),
        Binding("1", "choose_local", "", show=False),
        Binding("2", "choose_library", "", show=False),
    ]

    def __init__(
        self, heading: str, *, output: bool, unavailable: str = "", importing: bool = False
    ) -> None:
        super().__init__()
        self.heading = heading
        self.output = output
        self.unavailable = unavailable
        self.importing = importing

    def compose(self) -> ComposeResult:
        with Vertical(classes="panel", id="location"):
            yield Static(Text(self.heading), classes="panel-title")
            with Horizontal(id="location-options"):
                yield Button(t("1   Local", "1   本机"), id="location-local")
                yield Button(
                    t("2   Library", "2   库"),
                    id="location-library",
                    disabled=bool(self.unavailable),
                )
            with Horizontal(id="location-notes"):
                yield Static(
                    t("Save a new file", "另存为新文件")
                    if self.output
                    else t("Process without importing", "直接处理，不入库")
                    if self.importing
                    else t("Use a local file", "读取本地文件")
                )
                yield Static(
                    self.unavailable
                    or (
                        t("Add to current session", "存入当前会话")
                        if self.output or self.importing
                        else t("From current session", "读取当前会话产物")
                    )
                )
            yield Static(
                t(
                    "← →  Choose    Enter  Confirm    Esc  Cancel",
                    "← →  选择    Enter  确认    Esc  取消",
                ),
                classes="panel-hint",
            )

    def on_mount(self) -> None:
        self.action_local()

    def action_local(self) -> None:
        self.query_one("#location-local", Button).focus()

    def action_library(self) -> None:
        if not self.unavailable:
            self.query_one("#location-library", Button).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.dismiss(event.button.id == "location-library")

    def action_choose_local(self) -> None:
        self.dismiss(False)

    def action_choose_library(self) -> None:
        if not self.unavailable:
            self.dismiss(True)

    def action_cancel(self) -> None:
        self.dismiss(None)


class FormScreen(Modal[dict[str, str] | None]):
    """Small labelled form; Enter submits, Escape cancels."""

    BINDINGS = [
        Binding("escape", "cancel", t("Cancel", "取消")),
        Binding("ctrl+enter", "submit", t("Submit", "提交")),
    ]

    def __init__(
        self,
        title: str,
        fields: list[tuple[str, str, str]],
        optional: set[str] | None = None,
        secrets: set[str] | None = None,
    ) -> None:
        super().__init__()
        self.heading = title
        self.fields = fields
        self.optional = optional or set()
        self.secrets = secrets or set()
        self.inputs = [
            Input(value=default, placeholder=placeholder, id=name, password=name in self.secrets)
            for name, placeholder, default in fields
        ]

    def compose(self) -> ComposeResult:
        yield Vertical(
            Static(self.heading, classes="panel-title"),
            *(
                Horizontal(Static(_label(name), classes="field-label"), field, classes="field")
                for (name, _, _), field in zip(self.fields, self.inputs, strict=True)
            ),
            Static(
                t(
                    "Tab next · Ctrl+Enter submit · Esc cancel",
                    "Tab 下一项 · Ctrl+Enter 提交 · Esc 取消",
                ),
                classes="panel-hint",
            ),
            Horizontal(
                Button(t("Submit", "提交"), id="form-submit", variant="primary"),
                Button(t("Cancel", "取消"), id="form-cancel"),
                classes="dialog-actions",
            ),
            classes="panel",
            id="form",
        )

    def on_mount(self) -> None:
        if self.inputs:
            self.inputs[0].focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self.focus_next()

    def action_submit(self) -> None:
        self._submit()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "form-submit":
            self._submit()
        elif event.button.id == "form-cancel":
            self.action_cancel()

    def _submit(self) -> None:
        values = {str(field.id): field.value.strip() for field in self.inputs}
        missing = [
            name for name, value in values.items() if not value and name not in self.optional
        ]
        if missing:
            self.query_one(Static).update(
                self.heading
                + t(" · required: ", " · 必填：")
                + t(", ", "、").join(_label(name) for name in missing)
            )
            return
        self.dismiss({name: value for name, value in values.items() if value})

    def action_cancel(self) -> None:
        self.dismiss(None)


_IMAGE_SUFFIXES = frozenset(
    {
        ".png",
        ".jpg",
        ".jpeg",
        ".webp",
        ".gif",
        ".bmp",
        ".tif",
        ".tiff",
        ".avif",
        ".apng",
        ".tga",
        ".qoi",
        ".jp2",
        ".ppm",
        ".pcx",
        ".ico",
    }
)
_VIDEO_SUFFIXES = frozenset(
    {
        ".mp4",
        ".m4v",
        ".mov",
        ".mkv",
        ".webm",
        ".avi",
        ".mpeg",
        ".mpg",
        ".ts",
        ".3gp",
    }
)


class FilePickerScreen(Modal[Path | None]):
    """Browse folders and images here; no native dialog, so every platform behaves the same."""

    BINDINGS = [
        Binding("escape", "cancel", t("Cancel", "取消")),
        Binding("backspace", "parent", t("Up one level", "上一级")),
    ]

    def __init__(
        self,
        *,
        start: Path,
        mode: str = "open",
        filename: str = "",
        title: str | None = None,
        suffixes: frozenset[str] = _IMAGE_SUFFIXES | _VIDEO_SUFFIXES,
    ) -> None:
        super().__init__()
        self.mode = mode
        self.suffixes = suffixes
        self.heading = title or (
            t("Import image or video", "导入图片或视频")
            if mode == "open"
            else t("Save image as", "图片另存为")
        )
        self.directory = Path(start).expanduser()
        self.listing: list[Path] = []
        self.search = Input(placeholder=t("Filter by name", "按名称筛选"), id="picker-search")
        self.items: list[Path] = []
        self.table: DataTable[Any] = DataTable(id="picker-list")
        self.table.add_column(t("name", "名称"), key="name")
        self.path_input = Input(value=str(self.directory), id="picker-path")
        self.name_input = (
            Input(value=filename, placeholder=t("file name", "文件名"), id="picker-name")
            if mode == "save"
            else None
        )
        self.status = Static("", id="picker-status", markup=False)

    def compose(self) -> ComposeResult:
        rows = [
            Horizontal(
                Static(t("folder", "目录"), classes="field-label"),
                self.path_input,
                classes="field",
            )
        ]
        if self.name_input is not None:
            rows.append(
                Horizontal(
                    Static(t("name", "文件名"), classes="field-label"),
                    self.name_input,
                    classes="field",
                )
            )
        yield Vertical(
            Static(self.heading, classes="panel-title"),
            *rows,
            Horizontal(
                Static(t("filter", "筛选"), classes="field-label"), self.search, classes="field"
            ),
            self.table,
            self.status,
            Static(
                t(
                    "enter open · backspace up · esc cancel",
                    "enter 打开 · backspace 上一级 · esc 取消",
                )
                if self.mode != "save"
                else t(
                    "enter save · backspace up · esc cancel",
                    "enter 保存 · backspace 上一级 · esc 取消",
                ),
                classes="panel-hint",
            ),
            Horizontal(
                Button(t("Home", "主目录"), id="picker-home"),
                Button(t("Cwd", "工作目录"), id="picker-cwd"),
                Button(t("Up", "上一级"), id="picker-up"),
                Button(
                    {
                        "open": t("Open", "打开"),
                        "save": t("Save", "保存"),
                        "directory": t("Use folder", "选当前目录"),
                    }[self.mode],
                    id="picker-confirm",
                    variant="primary",
                ),
                Button(t("Cancel", "取消"), id="picker-cancel"),
                classes="dialog-actions",
            ),
            classes="panel",
            id="picker",
        )

    def on_mount(self) -> None:
        self.table.cursor_type = "row"
        self._load(self.directory)
        self.table.focus()

    def entries(self) -> list[Path]:
        return list(self.items)

    def _load(self, path: Path) -> None:
        try:
            resolved = path.expanduser().resolve()
            children = list(resolved.iterdir())
            folders = sorted(
                (child for child in children if self._is_dir(child)),
                key=lambda child: child.name.casefold(),
            )
            images = sorted(
                (
                    child
                    for child in children
                    if self.mode != "directory"
                    and child.suffix.casefold() in self.suffixes
                    and child.is_file()
                ),
                key=lambda child: child.name.casefold(),
            )
        except (OSError, RuntimeError, ValueError) as error:
            self.status.update(t(f"Cannot open {path}: {error}", f"无法打开 {path}：{error}"))
            return
        self.directory = resolved
        self.path_input.value = str(resolved)
        self.listing = [*folders, *images]
        self.search.value = ""
        self._filter()

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input is self.search:
            self._filter()

    def _filter(self) -> None:
        query = self.search.value.casefold()
        self.items = [p for p in self.listing if query in p.name.casefold()]
        self.table.clear()
        folders = 0
        for item in self.items:
            folder = self._is_dir(item)
            folders += int(folder)
            self.table.add_row(Text(item.name + ("/" if folder else "")), key=str(item))
        files = len(self.items) - folders
        self.status.update(
            t(
                f"{files} files · {folders} folders",
                f"{files} 个文件 · {folders} 个目录",
            )
        )
        if self.table.row_count:
            self.table.move_cursor(row=0)

    @staticmethod
    def _is_dir(path: Path) -> bool:
        try:
            return path.is_dir()
        except OSError:
            return False

    def _selected(self) -> Path | None:
        if not 0 <= self.table.cursor_row < len(self.items):
            return None
        return self.items[self.table.cursor_row]

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        self._activate(Path(str(event.row_key.value)))

    def _activate(self, path: Path) -> None:
        if self._is_dir(path):
            self._load(path)
        elif self.name_input is not None:
            self.name_input.value = path.name
            self.name_input.focus()
        else:
            self.dismiss(path)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        if event.input.id == "picker-path":
            self._load(Path(event.value))
        elif event.input is self.search:
            selected = self._selected()
            if selected is not None:
                self._activate(selected)
        else:
            self.action_confirm()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "picker-up":
            self.action_parent()
        elif event.button.id == "picker-home":
            self._load(Path.home())
        elif event.button.id == "picker-cwd":
            self._load(Path.cwd())
        elif event.button.id == "picker-confirm":
            self.action_confirm()
        elif event.button.id == "picker-cancel":
            self.action_cancel()

    def action_parent(self) -> None:
        from imagen_cli.application.transfer_service import parent_of

        parent = parent_of(self.directory)
        if parent is not None:
            self._load(Path(parent))

    def action_confirm(self) -> None:
        if self.path_input.value != str(self.directory):
            self._load(Path(self.path_input.value))
            return
        if self.mode == "directory":
            self.dismiss(self.directory)
            return
        if self.name_input is not None:
            name = self.name_input.value.strip()
            if not name:
                self.status.update(t("Enter a file name", "请输入文件名"))
                return
            self.dismiss(self.directory / name)
            return
        selected = self._selected()
        if selected is None:
            return
        self._activate(selected)

    def action_cancel(self) -> None:
        self.dismiss(None)


class CacheScreen(Modal[bool]):
    BINDINGS = [
        Binding("p", "purge", t("Purge", "清理")),
        Binding("r", "refresh", t("Refresh", "刷新")),
        Binding("escape", "dismiss_screen", t("Close", "关闭")),
    ]

    def __init__(self, deps: Deps) -> None:
        super().__init__()
        self.deps = deps
        self.entries: list[cache_service.Entry] = []
        self.table: DataTable[Any] = DataTable()
        self.status = Static("", markup=False)
        self.confirming = False
        self.cleaned = False

    def compose(self) -> ComposeResult:
        yield Vertical(
            Static(t("Reclaimable space", "可回收空间"), classes="panel-title"),
            self.table,
            self.status,
            Horizontal(
                Button(t("Refresh", "刷新"), id="cache-refresh"),
                Button(t("Purge", "清理"), id="cache-purge", variant="error"),
                Button(t("Close", "关闭"), id="cache-close"),
                classes="dialog-actions",
            ),
            classes="panel",
            id="cache",
        )

    def on_mount(self) -> None:
        self.table.cursor_type = "row"
        self.table.add_columns(t("Kind", "类型"), t("Entry", "条目"), t("Size", "大小"))
        self.action_refresh()
        self.table.focus()

    def action_refresh(self) -> None:
        extra = (
            {} if self.deps.private_store is None else {"private_store": self.deps.private_store}
        )
        try:
            self.entries = self.deps.audit(self.deps.repositories, self.deps.store, **extra)
        except (OSError, ValueError) as error:
            self.query_one("#cache-purge", Button).disabled = True
            self.status.update(t("Cannot inspect cache: ", "无法检查缓存：") + _sanitize(error))
            return
        self.table.clear()
        kinds = {
            "unreferenced_artifact": t("Unused image", "未引用图片"),
            "staging_artifact": t("Old staging file", "旧暂存文件"),
            "deleted_session_artifact": t("Deleted session image", "已删除会话图片"),
            "expired_plan": t("Expired plan", "过期计划"),
            "expired_approval": t("Expired approval", "过期批准"),
            "expired_native_context": t("Expired context", "过期上下文"),
            "orphan_job_payload": t("Unused job data", "未引用任务数据"),
        }
        for entry in self.entries:
            self.table.add_row(
                kinds.get(entry.kind, _sanitize(entry.kind)),
                _sanitize(entry.identity),
                decimal(entry.bytes),
            )
        self.query_one("#cache-purge", Button).disabled = self.confirming or not self.entries
        total = decimal(sum(entry.bytes for entry in self.entries))
        self.status.update(
            t(
                f"{len(self.entries)} items · {total}",
                f"{len(self.entries)} 项 · {total}",
            )
        )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "cache-refresh":
            self.action_refresh()
        elif event.button.id == "cache-purge":
            self.action_purge()
        elif event.button.id == "cache-close":
            self.action_dismiss_screen()

    def action_purge(self) -> None:
        if self.confirming or not self.entries:
            return
        digest = cache_service.digest(self.entries)
        origin = self.focused
        count, total = len(self.entries), decimal(sum(entry.bytes for entry in self.entries))
        self.confirming = True
        self.query_one("#cache-purge", Button).disabled = True

        def confirmed(answer: bool | None) -> None:
            self.confirming = False
            if not self.app.is_running or not self.status.is_attached:
                return
            if not answer:
                self.query_one("#cache-purge", Button).disabled = not self.entries
                if origin is not None and origin.is_attached and not origin.disabled:
                    origin.focus()
                return
            extra = (
                {}
                if self.deps.private_store is None
                else {
                    "private_store": self.deps.private_store,
                }
            )
            try:
                result = self.deps.purge(self.deps.repositories, self.deps.store, digest, **extra)
            except ValueError:
                self.action_refresh()
                self.status.update(
                    t(
                        "Cleanup list changed or is no longer valid. Review it and confirm again.",
                        "清理清单已变化或不再有效，请查看更新后的清单并重新确认。",
                    )
                )
                return
            except OSError as error:
                self.action_refresh()
                self.status.update(t("Cleanup failed: ", "清理失败：") + _sanitize(error))
                return
            self.cleaned = True
            self.action_refresh()
            remaining = result.get("remaining", 0)
            freed = decimal(result["deleted_bytes"])
            message = t(f"Freed {freed}", f"已释放 {freed}")
            if remaining:
                message += t(f" · {remaining} items failed", f" · {remaining} 项失败")
            self.status.update(message)

        self.app.push_screen(
            ConfirmScreen(
                t(
                    f"Purge the listed {count} items ({total})?\nThis cannot be undone.",
                    f"清理列出的 {count} 项（{total}）？\n此操作不可撤销。",
                )
            ),
            confirmed,
        )

    def action_dismiss_screen(self) -> None:
        self.dismiss(self.cleaned)


class ParamEditScreen(Modal[list[dict[str, Any]] | None]):
    """Adjust parameters for the current transform pipeline."""

    BINDINGS = [
        Binding("f4", "guide", t("Browse", "浏览")),
        Binding("ctrl+up", "adjust(1)", "+", priority=True),
        Binding("ctrl+down", "adjust(-1)", "-", priority=True),
        Binding("ctrl+enter", "confirm", t("Confirm", "确认"), priority=True),
        Binding("m", "toggle_mode", t("Switch mode", "切换模式")),
        Binding("escape", "cancel", "取消"),
    ]

    def __init__(self, preset_name: str, pipeline: list[dict[str, Any]]) -> None:
        super().__init__()
        from imagen_cli.application.operator_catalog import (
            Parameter,
            get_operator_item,
            localized_operator,
        )

        self.preset_name = preset_name
        self.pipeline = copy.deepcopy(pipeline)
        self.mode: str = "basic"
        self.fields_info: list[tuple[str, str, str, str, int, str, bool]] = []
        self.inputs: list[Input | Select[Any]] = []
        self.initial_values: list[Any] = []
        self.parameters: dict[str, Parameter] = {}

        for step_idx, step in enumerate(self.pipeline):
            op = step.get("op", "")
            params = step.get("params", {})
            catalog_item = get_operator_item(op)
            if catalog_item is not None:
                catalog_item = localized_operator(catalog_item)
            catalog_params = {p.name: p for p in catalog_item.parameters} if catalog_item else {}
            if op in {"superres", "matte"}:
                catalog_params["backend"] = Parameter(
                    "backend",
                    t("Backend", "推理后端"),
                    "choice",
                    "auto",
                    choices=["auto", *superres.PROVIDERS],
                )

            if op in {"generative", "instructir"}:
                params.pop("accept", None)
            all_param_names = list(
                catalog_params if op == "generative" else params | catalog_params
            )

            for k in all_param_names:
                p_meta = catalog_params.get(k)
                v = params.get(k, p_meta.default if p_meta else None)
                field_id = f"f_{step_idx}_{k}"
                if p_meta:
                    self.parameters[field_id] = p_meta
                is_adv = p_meta.is_advanced if p_meta else False

                if p_meta:
                    label = p_meta.label
                    placeholder = t(
                        f"default {p_meta.default} · {p_meta.description}",
                        f"默认 {p_meta.default} · {p_meta.description}",
                    )
                    if op == "generative" and p_meta.default == "":
                        placeholder = p_meta.description
                        if k == "model_dir":
                            placeholder = "SD 1.5 Inpainting · Diffusers safetensors"
                    expected_type = p_meta.param_type
                    if expected_type == "choice" and type(p_meta.default) is int:
                        expected_type = "int"
                else:
                    label = {
                        "factor": t("Factor", "倍率"),
                        "strength": t("Strength", "强度"),
                        "degrees": t("Degrees", "角度"),
                        "radius": t("Radius", "半径"),
                        "axis": t("Axis", "方向"),
                        "levels": t("Levels", "色阶"),
                        "boost": t("Boost", "增益"),
                        "cutoff": t("Cutoff", "阈值"),
                    }.get(k, k)
                    placeholder = t(f"current value: {v}", f"当前值: {v}")
                    expected_type = type(v).__name__

                self.fields_info.append(
                    (field_id, label, placeholder, expected_type, step_idx, k, is_adv)
                )
                if expected_type in ("bool", "boolean"):
                    options: list[Any] = [True, False]
                else:
                    options = list(p_meta.choices or []) if p_meta else []
                if options:
                    # Keep invalid existing values visible so confirmation can report them.
                    if not any(type(v) is type(o) and v == o for o in options):
                        options.append(v)
                    choices = [(str(option), option) for option in options]
                    if op == "generative" and k == "mode":
                        choices = [(generative_mode(option), option) for option in options]
                    widget: Input | Select[Any] = Select(
                        choices,
                        value=v,
                        allow_blank=False,
                        id=field_id,
                    )
                else:
                    widget = Input(
                        value=str(v) if v is not None else "",
                        placeholder=placeholder,
                        id=field_id,
                    )
                self.inputs.append(widget)
                # Select sets its reactive value on mount, once its label exists.
                self.initial_values.append(v if options else widget.value)

    def compose(self) -> ComposeResult:
        with Vertical(classes="panel", id="param-form"):
            yield Static(
                t(f"Edit · {self.preset_name}", f"调参 · {self.preset_name}"),
                classes="panel-title",
            )
            yield Static("", id="param-mode-indicator")
            for (field_id, label, _, kind, step_idx, key, _), inp in zip(
                self.fields_info, self.inputs, strict=True
            ):
                with Horizontal(classes="field", id=f"c_{field_id}"):
                    yield Static(label, classes="field-label")
                    yield inp
                    if isinstance(inp, Input) and kind in {"int", "integer", "float", "number"}:
                        yield Button("−", id=f"minus-{field_id}", name=field_id, classes="nudge")
                        yield Button("+", id=f"plus-{field_id}", name=field_id, classes="nudge")
                    if self.pipeline[step_idx]["op"] in {"generative", "instructir"}:
                        guide = guide_label("generative", key)
                        if guide:
                            yield Button(
                                f"{guide} F4", id=f"guide-{field_id}", name=key, classes="guide"
                            )
            yield Static("", id="param-error", markup=False)
            yield Horizontal(
                Button(t("Save", "保存"), id="param-save", variant="primary"),
                Button(t("Basic / advanced", "基础 / 高级"), id="param-mode"),
                Button(t("Cancel", "取消"), id="param-cancel"),
                classes="dialog-actions",
            )
            yield Static(
                t(
                    "Ctrl+↑↓ adjust · Tab next · Ctrl+Enter save · Esc cancel",
                    "Ctrl+↑↓ 微调 · Tab 下一项 · Ctrl+Enter 保存 · Esc 取消",
                ),
                classes="panel-hint",
            )

    def on_mount(self) -> None:
        for button in self.query(".nudge"):
            button.can_focus = False
        advanced = any(field[-1] for field in self.fields_info)
        self.query_one("#param-mode").display = advanced
        self.query_one("#param-mode-indicator").display = advanced
        self._update_mode_view()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "param-save":
            self.action_confirm()
        elif event.button.id == "param-mode":
            self.action_toggle_mode()
        elif event.button.id == "param-cancel":
            self.action_cancel()
        elif event.button.has_class("guide"):
            self._browse(event.button)
        elif event.button.has_class("nudge"):
            field = self.query_one(f"#{event.button.name}", Input)
            self._adjust(field, 1 if str(event.button.id).startswith("plus-") else -1)

    def action_adjust(self, delta: int) -> None:
        if isinstance(self.focused, Input):
            self._adjust(self.focused, delta)

    def _adjust(self, field: Input, delta: int) -> None:
        kind = self.fields_info[self.inputs.index(field)][3]
        if kind not in {"int", "integer", "float", "number"}:
            return
        from decimal import Decimal, InvalidOperation

        integer = kind in {"int", "integer"}
        meta = self.parameters.get(str(field.id))
        try:
            value = Decimal(field.value)
            if not value.is_finite() or (integer and value != value.to_integral_value()):
                return
            step = Decimal(1) if integer else Decimal("0.1")
            if meta and meta.min_value is not None and meta.max_value is not None and not integer:
                step = min(step, Decimal(str(meta.max_value - meta.min_value)) / 20)
            value += delta * step
            if meta and meta.min_value is not None:
                value = max(value, Decimal(str(meta.min_value)))
            if meta and meta.max_value is not None:
                value = min(value, Decimal(str(meta.max_value)))
            field.value = str(int(value)) if integer else str(value.normalize())
        except (InvalidOperation, ValueError):
            return
        field.focus()

    def action_guide(self) -> None:
        widget = self.focused
        if isinstance(widget, Input) and self.query(f"#guide-{widget.id}"):
            self._browse(self.query_one(f"#guide-{widget.id}", Button))
        elif isinstance(widget, Button) and widget.has_class("guide"):
            self._browse(widget)

    def _browse(self, button: Button) -> None:
        field = self.query_one("#" + str(button.id).removeprefix("guide-"), Input)
        browse_generative(field, str(button.name))

    def on_select_changed(self, event: Select.Changed) -> None:
        if str(event.select.id).endswith("_mode"):
            self._update_mode_view(refocus=False)

    def _update_mode_view(self, *, refocus: bool = True) -> None:
        indicator_text = t("Basic", "基础") if self.mode == "basic" else t("Advanced", "高级")
        self.query_one("#param-mode-indicator", Static).update(indicator_text)

        first_visible: Input | Select[Any] | None = None
        for (field_id, _, _, _, step_idx, key, is_adv), inp in zip(
            self.fields_info, self.inputs, strict=True
        ):
            container = self.query_one(f"#c_{field_id}", Horizontal)
            is_visible = not is_adv if self.mode == "basic" else True
            if self.pipeline[step_idx]["op"] == "generative":
                mode = self.query_one(f"#f_{step_idx}_mode", Select).value
                if key == "mask":
                    is_visible = mode in {"inpaint", "remove", "restore"}
                    if isinstance(inp, Input):
                        inp.placeholder = (
                            t("Optional face mask", "可选人脸蒙版")
                            if mode == "restore"
                            else t("L mask · white = edit", "灰度蒙版 · 编辑白色区域")
                        )
                elif key in EXTENSIONS:
                    is_visible = mode == "outpaint"
            container.display = is_visible
            if is_visible and first_visible is None:
                first_visible = inp

        if refocus and first_visible:
            first_visible.focus()

    def action_toggle_mode(self) -> None:
        self.mode = "advanced" if self.mode == "basic" else "basic"
        self._update_mode_view()

    def _save_inputs_to_pipeline(self) -> list[dict[str, Any]]:
        new_pipeline = copy.deepcopy(self.pipeline)
        for (field_id, label, _, type_str, step_idx, k, _), inp, initial in zip(
            self.fields_info, self.inputs, self.initial_values, strict=True
        ):
            step = new_pipeline[step_idx]
            if step["op"] == "generative" and (k == "mask" or k in EXTENSIONS):
                if not self.query_one(f"#c_{field_id}").display:
                    step.get("params", {}).pop(k, None)
                    continue
            try:
                if isinstance(inp, Select):
                    val: Any = inp.value
                    if val is Select.NULL and not inp.is_mounted:
                        continue
                    if type_str in ("bool", "boolean") and type(val) is not bool:
                        raise ValueError(t("choose true or false", "请选择 true 或 false"))
                else:
                    raw = inp.value
                    if new_pipeline[step_idx]["op"] == "color_balance":
                        val = [
                            float(part)
                            for part in raw.strip().removeprefix("[").removesuffix("]").split(",")
                        ]
                        if len(val) != 3 or not all(-1 <= channel <= 1 for channel in val):
                            raise ValueError(
                                t("Enter R,G,B between -1 and 1", "请输入 -1 到 1 的 R,G,B")
                            )
                    elif type_str in ("int", "integer"):
                        val = int(raw)
                    elif type_str in ("float", "number"):
                        val = float(raw)
                        if not math.isfinite(val):
                            raise ValueError(t("must be finite", "必须是有限数值"))
                    else:
                        val = raw
                meta = self.parameters.get(field_id)
                if meta:
                    if meta.choices and not any(
                        type(val) is type(option) and val == option for option in meta.choices
                    ):
                        raise ValueError(t("choose a valid value", "请选择有效值"))
                    if (
                        isinstance(val, (int, float))
                        and not isinstance(val, bool)
                        and meta.min_value is not None
                        and val < meta.min_value
                    ):
                        raise ValueError(f">= {meta.min_value}")
                    if (
                        isinstance(val, (int, float))
                        and not isinstance(val, bool)
                        and meta.max_value is not None
                        and val > meta.max_value
                    ):
                        raise ValueError(f"<= {meta.max_value}")
                if inp.value != initial:
                    params = new_pipeline[step_idx].setdefault("params", {})
                    if k == "backend" and val == "auto":
                        params.pop(k, None)
                    else:
                        params[k] = val
            except (ValueError, TypeError) as exc:
                raise ValueError(f"{label} ({k}): {exc}") from exc
        check_generative(new_pipeline)
        return new_pipeline

    def action_confirm(self) -> None:
        try:
            new_pipeline = self._save_inputs_to_pipeline()
        except ValueError as exc:
            self.query_one("#param-error", Static).update(str(exc))
            return
        self.dismiss(new_pipeline)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        following = self.inputs[self.inputs.index(event.input) + 1 :]
        for field in following:
            if self.query_one(f"#c_{field.id}").display:
                field.focus()
                return
        self.query_one("#param-save", Button).focus()

    def action_cancel(self) -> None:
        self.dismiss(None)


class TransformScreen(Modal[bool]):
    AUTO_FOCUS = ""
    CUSTOM = "__pipeline__"
    BINDINGS = [
        Binding("l,L", "pipeline", t("Pipeline", "流水线")),
        Binding("a,A", "append_step", t("Append", "加入")),
        Binding("m,M", "models", t("Models", "模型")),
        Binding("up", "cursor_up", t("Previous", "上一个"), show=False),
        Binding("down", "cursor_down", t("Next", "下一个"), show=False),
        Binding("c", "toggle_category", t("Switch category", "切换分类")),
        Binding("tab", "toggle_category", t("Switch category", "切换分类"), show=False),
        Binding("p,P", "edit_params", t("Adjust parameters", "参数调节")),
        Binding("enter", "apply", t("Apply", "应用")),
        Binding("escape", "cancel", "取消"),
    ]

    def __init__(
        self,
        deps: Deps,
        artifact: str | None,
        session: str | None,
        path: Path,
        *,
        destination: Path | None = None,
    ) -> None:
        super().__init__()
        self.deps = deps
        self.artifact = artifact
        self.session = session
        self.path = path
        self.destination = destination
        self.running = False
        self.cancelled = Event()
        from imagen_cli.application.operator_catalog import browse_entries

        self.tools = components()
        self.categories = [t("All", "全部"), t("Models", "模型"), t("Basic", "基础")]
        self.current_category_idx = 0
        self.pipelines: dict[str, list[dict[str, Any]]] = {}
        self.entries: dict[str, dict[str, str]] = {}
        self.intros: dict[str, str] = {}
        for entry in browse_entries(include_aliases=True):
            steps = PRESETS[entry["key"]]
            if len(steps) != 1:
                continue
            op = steps[0]["op"]
            if op in MODEL_OPS or op not in self.tools or op in self.entries:
                continue
            group = {
                "风格光学": "风格",
                "线条与色块": "线稿",
                "实用工具": "工具",
                "抠图与透明": "透明",
                "颜色明暗": "调色",
                "平滑与缺陷": "修复",
                "尺寸几何": "尺寸",
                "Smoothing and artifacts": "Repair",
                "Lines and color areas": "Lines",
                "Style and optics": "Style",
                "Size and geometry": "Geometry",
                "Color and tone": "Color",
            }.get(entry["group"], entry["group"])
            if group not in self.categories:
                self.categories.append(group)
            self.entries[op] = {"name": entry["name"], "group": group}
            self.pipelines[op] = copy.deepcopy(steps)
            self.intros[op] = entry["key"]
        for key, (label, steps) in self.tools.items():
            if len(steps) != 1 or key in self.entries:
                continue
            group = self.categories[1 if key in MODEL_OPS else 2]
            if key == "aces_tonemap" and is_chinese():
                label = "色调映射"
            self.entries[key] = {"name": label, "group": group}
            self.pipelines[key] = copy.deepcopy(steps)
        self.all_names = list(self.entries)
        self.filtered_names = list(self.all_names)
        self.names = self.filtered_names
        self.category_table: DataTable[Any] = DataTable(id="transform-categories")
        self.table: DataTable[Any] = DataTable(id="transform-presets")
        self.status = Static("", id="transform-status", markup=False)
        self.view = Static("")
        self.intro_view = Static("", id="transform-intro-view")
        self.params_view = Static("", id="transform-params-view", markup=False)
        self.header_title = Static(
            t("Postprocess  [dim]experimental[/]", "后处理  [dim]experimental[/]"),
            classes="panel-title",
        )

    def compose(self) -> ComposeResult:
        with Vertical(classes="panel", id="transform"):
            yield self.header_title
            with Horizontal(id="transform-modes"):
                yield Button(t("Single", "单步"), id="transform-single", variant="primary")
                yield Button(t("Pipeline L", "流水线 L"), id="transform-pipeline")
                yield Button(t("Models", "模型"), id="transform-models")
                yield Button(t("Append A", "加入流水线 A"), id="transform-add")
            with Horizontal(id="transform-content"):
                with Vertical(id="transform-cat-col"):
                    yield self.category_table
                with Vertical(id="transform-preset-col"):
                    yield self.table
                with Vertical(id="transform-preview-col"):
                    yield self.view
                    yield self.intro_view
                    yield self.params_view
                    yield self.status
                    yield ProgressBar(total=None, show_eta=False, id="processing-progress")
            yield Horizontal(
                Button(t("Edit P", "调参 P"), id="transform-params"),
                Button(t("Apply", "应用"), id="transform-apply", variant="primary"),
                Button(t("Cancel", "取消"), id="transform-cancel"),
                classes="dialog-actions",
            )
            yield Static(
                t(
                    "↑↓ select · Tab category · M add model · Enter apply · Esc close",
                    "↑↓ 选择 · Tab 分类 · M 添加模型 · Enter 应用 · Esc 返回",
                ),
                classes="panel-hint",
            )

    def on_mount(self) -> None:
        self.query_one("#processing-progress", ProgressBar).display = False
        self.category_table.cursor_type = "row"
        self.category_table.add_columns(t("Category", "分类"))
        for cat in self.categories:
            self.category_table.add_row(cat)
        self.category_table.can_focus = False
        self.category_table.move_cursor(row=0)

        self.table.cursor_type = "row"
        self.table.add_columns(t("Tool", "处理"))
        self._populate_table()
        self.table.can_focus = False
        self.table.move_cursor(row=0)
        self.set_focus(None)
        self.call_after_refresh(self.render_preview)

    def on_resize(self, event: events.Resize) -> None:
        self.set_class(event.size.width < 110, "compact")
        if not self.running:
            self.call_after_refresh(self.render_preview)

    def _populate_table(self) -> None:
        self.table.clear()
        for name in self.filtered_names:
            self.table.add_row(self.entries[name]["name"])

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "transform-pipeline":
            self.action_pipeline()
        elif event.button.id == "transform-single":
            self.set_focus(None)
            self._select_category(0)
            if self.names and self.names[0] == self.CUSTOM:
                self._move(1)
        elif event.button.id == "transform-add":
            self.action_append_step()
        elif event.button.id == "transform-models":
            self.set_focus(None)
            self._select_category(1)
        elif event.button.id == "transform-params":
            self.action_edit_params()
        elif event.button.id == "transform-apply":
            self.action_apply()
        elif event.button.id == "transform-cancel":
            self.action_cancel()

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        event.stop()
        if self.running:
            return
        if event.data_table is self.category_table:
            index = self.category_table.cursor_row
            if index != self.current_category_idx:
                self._select_category(index)
        elif event.data_table is self.table:
            self.render_preview()

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        event.stop()
        if self.running:
            return
        if event.data_table is self.category_table:
            self._select_category(event.cursor_row)
        elif event.data_table is self.table:
            self.render_preview()

    def action_toggle_category(self) -> None:
        self._select_category((self.current_category_idx + 1) % len(self.categories))

    def _select_category(self, index: int) -> None:
        if self.running:
            return
        self.current_category_idx = index
        self.category_table.move_cursor(row=self.current_category_idx)
        cat_filter = self.categories[self.current_category_idx]
        self.filtered_names = [
            n for n in self.all_names if index == 0 or self.entries[n]["group"] == cat_filter
        ]
        self.names = self.filtered_names
        self._populate_table()
        if self.names:
            self.table.move_cursor(row=0)
            self.render_preview()
        else:
            self.view.update("")
            self.intro_view.update(
                t("[dim]No presets in this category[/]", "[dim]该分类下无匹配预设[/]")
            )
            self.params_view.update("")

    def action_cursor_up(self) -> None:
        self._move(-1)

    def action_cursor_down(self) -> None:
        self._move(1)

    def _move(self, delta: int) -> None:
        if self.running or not self.names:
            return
        row = min(len(self.names) - 1, max(0, self.table.cursor_row + delta))
        self.table.move_cursor(row=row)
        self.render_preview()

    def _pipeline(self, name: str) -> list[dict[str, Any]]:
        """Edited parameters win; PRESETS is the catalogue default. Never index it eagerly."""
        return self.pipelines[name] if name in self.pipelines else PRESETS[name]

    def _describe_pipeline(self, pipeline: list[dict[str, Any]]) -> str:
        from .pipeline import step_summary

        if len(pipeline) == 1:
            return step_summary(pipeline[0])
        return "\n".join(
            f"{i:02}  {self.tools[step['op']][0]}  {step_summary(step)}"
            for i, step in enumerate(pipeline, 1)
        )

    def render_preview(self) -> None:
        row = self.table.cursor_row
        if not 0 <= row < len(self.names):
            return
        name = self.names[row]
        display = self.entries[name]["name"]
        pipeline = self._pipeline(name)
        from imagen_cli.application import operator_catalog

        custom = name == self.CUSTOM
        self.query_one("#transform-add", Button).disabled = custom
        for key, selected in (("single", not custom), ("pipeline", custom)):
            self.query_one("#transform-" + key, Button).variant = (
                "primary" if selected else "default"
            )
        if custom:
            self.intro_view.update(Text(" → ".join(self.tools[s["op"]][0] for s in pipeline)))
        elif name in self.intros:
            self.intro_view.update(
                Text.from_markup(operator_catalog.get_intro_text(self.intros[name]))
            )
        else:
            self.intro_view.update(
                Text(
                    {
                        "superres": t(
                            "Upscale or restore · P choose model", "超分与修复 · P 选模型"
                        ),
                        "matte": t("Cutout · P choose model", "抠图 · P 选模型"),
                        "generative": "SD 1.5 Inpainting · " + t("P configure", "P 设置"),
                        "instructir": "InstructIR · " + t("P configure", "P 设置"),
                    }.get(name, display)
                )
            )
        try:
            with Image.open(self.path) as opened:
                source_size = opened.size
                opened.load()
                thumbnail = opened.convert("RGBA" if "A" in opened.getbands() else "RGB")
                thumbnail.thumbnail((48, 24))
                # 若算子需要 alpha 通道而当前图像无透明层，为缩略图自适应透明边缘以支持预览
                needs_alpha = any(
                    s.get("op") in ("sticker_outline", "background_blur") for s in pipeline
                )
                needs_alpha = needs_alpha or any(s.get("op") == "matte" for s in pipeline)
                if needs_alpha and "A" not in thumbnail.getbands():
                    from PIL import ImageDraw

                    mask = Image.new("L", thumbnail.size, 0)
                    draw = ImageDraw.Draw(mask)
                    draw.rectangle(
                        [2, 1, max(3, thumbnail.width - 3), max(2, thumbnail.height - 2)], fill=255
                    )
                    thumbnail = thumbnail.convert("RGBA")
                    thumbnail.putalpha(mask)
                for step in pipeline:
                    op_name = step.get("op", "")
                    if op_name == "hdr_pair" and thumbnail.width % 2:
                        thumbnail = thumbnail.resize((thumbnail.width + 1, thumbnail.height))
                    if op_name in {"generative", "instructir", "stereo_depth"}:
                        # Thumbnail resampling changes the disparity and calibrated focal length.
                        continue
                    if op_name == "matte":
                        # A real matte needs the model and a runtime; the preview keeps the
                        # resolved alpha shape instead of failing the whole panel.
                        if "A" in thumbnail.getbands():
                            continue
                        from PIL import ImageDraw

                        mask = Image.new("L", thumbnail.size, 0)
                        draw = ImageDraw.Draw(mask)
                        draw.ellipse(
                            [1, 0, max(2, thumbnail.width - 2), max(1, thumbnail.height - 1)],
                            fill=255,
                        )
                        thumbnail = thumbnail.convert("RGBA")
                        thumbnail.putalpha(mask)
                        continue
                    if op_name == "superres":
                        model_name = str(step.get("params", {}).get("model", ""))
                        scale = int(superres.MANIFEST[model_name]["scale"])
                        target_w = min(48, max(thumbnail.width, thumbnail.width * scale))
                        target_h = min(24, max(thumbnail.height, thumbnail.height * scale))
                        thumbnail = thumbnail.resize((target_w, target_h), Image.Resampling.LANCZOS)
                        continue
                    if op_name == "linear_resize" and step.get("params", {}).get("scale", 1) > 1:
                        # A thumbnail must not grow exponentially across resize steps.
                        continue
                    if op_name in media_ops.OPS:
                        thumbnail = media_ops.OPS[op_name](thumbnail, **step.get("params", {}))
            preview_cols = max(1, min(96, self.view.content_size.width))
            preview_rows = max(1, min(28, self.view.content_size.height))
            self.view.update(
                Text.from_ansi(preview.ansi_image(thumbnail, cols=preview_cols, rows=preview_rows))
            )
            self.params_view.update(self._describe_pipeline(pipeline))
            if any(step["op"] == "stereo_depth" for step in pipeline):
                self.status.update(
                    t(
                        "Source preview · rectified stereo pair required · enter to process",
                        "原图预览 · 需校正的左右并排图 · enter 计算深度",
                    )
                )
                return
            if any(step["op"] in {"generative", "instructir"} for step in pipeline):
                if any(
                    s["op"] in {"generative", "instructir"} and not s["params"].get("model_dir")
                    for s in pipeline
                ):
                    self.status.update(t("enter: choose folder", "enter 选择模型目录"))
                    return
                width, height = preview_size(source_size, pipeline)
                self.status.update(
                    t(
                        f"{width}×{height} · enter review",
                        f"预计 {width}×{height} · enter 确认",
                    )
                )
                return
            self.status.update(
                t("Preview only · enter review", "仅示意 · enter 确认模型")
                if _pipeline_model_family(pipeline)
                else t(
                    f"{source_size[0]}×{source_size[1]} · enter apply",
                    f"原图 {source_size[0]}×{source_size[1]} · enter 应用",
                )
            )
        except (ValueError, KeyError, OSError, RuntimeError, ArithmeticError, TypeError) as error:
            self.view.update(t("Preview unavailable", "预览不可用"))
            self.params_view.update(self._describe_pipeline(pipeline))
            self.status.update(_sanitize(error))

    def action_models(self) -> None:
        self.action_pipeline(models=True)

    def action_append_step(self) -> None:
        row = self.table.cursor_row
        if 0 <= row < len(self.names) and self.names[row] != self.CUSTOM:
            self.action_pipeline(append=self._pipeline(self.names[row]))

    def action_pipeline(
        self, *, models: bool = False, append: list[dict[str, Any]] | None = None
    ) -> None:
        if self.running:
            return
        from imagen_cli.application.postprocess_service import MAX_STEPS

        from .pipeline import PipelineScreen

        draft = self.pipelines.get(self.CUSTOM, []) + (append or [])
        if len(draft) > MAX_STEPS:
            self.status.update(t(f"Limit: {MAX_STEPS}", f"最多 {MAX_STEPS} 步"))
            return

        def preview_draft(steps: list[dict[str, Any]] | None) -> None:
            if not self.is_mounted or self.running:
                return
            # Restore the studio's Enter binding rather than reactivating the launcher.
            self.set_focus(None)
            if not steps:
                return
            self.pipelines[self.CUSTOM] = steps
            self.entries[self.CUSTOM] = {
                "name": t(f"Pipeline · {len(steps)}", f"流水线 · {len(steps)} 步"),
                "group": "",
            }
            if self.CUSTOM not in self.all_names:
                self.all_names.insert(0, self.CUSTOM)
            self._select_category(0)

        self.app.push_screen(PipelineScreen(draft, models=models), preview_draft)

    def action_edit_params(self) -> None:
        if self.running:
            return
        row = self.table.cursor_row
        if not 0 <= row < len(self.names):
            return
        name = self.names[row]
        if name == self.CUSTOM:
            self.action_pipeline()
            return
        display = self.entries[name]["name"]
        pipeline = self._pipeline(name)
        from imagen_cli.application.operator_catalog import get_operator_item

        def _step_has_params(step: dict[str, Any]) -> bool:
            if step.get("params"):
                return True
            item = get_operator_item(step.get("op", ""))
            return bool(item.parameters) if item is not None else False

        has_params = any(_step_has_params(s) for s in pipeline)
        if not has_params:
            self.status.update(t(f"{name} has no configurable parameters", f"{name} 无可配置参数"))
            return

        def on_saved(updated_pipeline: list[dict[str, Any]] | None) -> None:
            self.set_focus(None)
            if updated_pipeline is not None:
                self.pipelines[name] = updated_pipeline
                self.render_preview()
                self.status.update(t("Updated · enter apply", "已更新 · enter 应用"))

        self.app.push_screen(ParamEditScreen(display, pipeline), on_saved)

    def action_apply(self) -> None:
        if self.running:
            return
        row = self.table.cursor_row
        if not 0 <= row < len(self.names):
            return
        name = self.names[row]
        pipeline = self._pipeline(name)
        try:
            check_generative(pipeline)
        except ValueError as error:
            self.status.update(Text(str(error)))
            self.action_edit_params()
            return
        self._review_steps(copy.deepcopy(pipeline), 0)

    def _review_steps(self, pipeline: list[dict[str, Any]], start: int) -> None:
        """Confirm each occurrence on a private run copy before starting any processing."""
        for index in range(start, len(pipeline)):
            step = pipeline[index]
            if step["op"] in MODEL_OPS:
                break
        else:
            self._run_pipeline(pipeline)
            return
        if step["op"] in {"generative", "instructir"}:
            params = step["params"]
            mode = params.get("task") or generative_mode(params.get("mode", "redraw"))
            model = "InstructIR · MIT" if step["op"] == "instructir" else "SD 1.5 Inpainting"
            folder = _sanitize(params["model_dir"])
            prompt = f"{index + 1}/{len(pipeline)} · {mode} · {model}\n{folder}\n\n" + t(
                "Accept this local model’s license for this run only?",
                "是否接受此本机模型的许可，仅用于本次运行？",
            )

            def confirmed(answer: bool | None) -> None:
                if answer and self.is_mounted and not self.running:
                    step["params"] = {**params, "accept": True}
                    self._review_steps(pipeline, index + 1)

            self.app.push_screen(ConfirmScreen(prompt, markup=False), confirmed)
            return
        family = "superres" if step["op"] == "superres" else "matting"
        current = str(step.get("params", {}).get("model") or "")

        def chosen(model: str | None) -> None:
            if model is None or self.running or not self.is_mounted:
                return
            if model.startswith("api:"):
                if len(pipeline) == 1 and family == "matting":
                    self._run_api_matting(model.removeprefix("api:"))
                return
            # Downloads are separately confirmed in the picker. Never authorize a
            # second download if a file disappears before the worker starts.
            step["params"] = {**step.get("params", {}), "model": model, "accept": False}
            self._review_steps(pipeline, index + 1)

        fetch = (
            (
                lambda model: _executor(self.deps)(
                    f"{family} fetch", {"model": model, "accept": True}
                )
            )
            if self.deps.execute is not None
            else None
        )
        self.app.push_screen(
            LocalModelScreen(
                current, family=family, fetch=fetch, position=(index + 1, len(pipeline))
            ),
            chosen,
        )

    def _run_api_matting(self, model: str, approval: str | None = None) -> None:

        if self.deps.execute is None:
            self.status.update(t("CLI execution is unavailable", "CLI 执行器不可用"))
            return
        args: dict[str, Any] = {"model": model}
        if self.artifact is None:
            args["file"] = str(self.path)
        else:
            args["artifact"] = self.artifact
        if self.destination:
            args["to"] = str(self.destination)
        elif self.session:
            args.update(store=True, session=self.session)
        if approval:
            args["accept_api"] = approval

        self._run_api_matting_worker(model, args)

    @work(exclusive=True, group="hosted-matting")
    async def _run_api_matting_worker(self, model: str, args: dict[str, Any]) -> None:
        from .app import ConfirmScreen, _executor

        self.running = True
        self.status.update(t("Checking API request approval…", "正在检查 API 请求授权…"))
        try:
            execute = _executor(self.deps)
            status, result = await asyncio.to_thread(execute, "matting run", args)
        finally:
            self.running = False
        if status == "approval_required":
            detail = result.get("error", {}).get("detail", "")
            digest = result.get("api_digest")
            if not digest:
                self.status.update(error_message(data_error(result)) or status)
                return

            def decided(answer: bool | None) -> None:
                if answer and self.is_mounted:
                    self._run_api_matting(model, str(digest))

            self.app.push_screen(ConfirmScreen(str(detail)), decided)
            return
        if status == "succeeded":
            self.dismiss(self.destination is None)
            if self.destination:
                self.app.push_screen(ResultScreen("matting run", status, result))
        else:
            self.status.update(error_message(data_error(result)) or status)

    def _run_pipeline(
        self,
        pipeline: list[dict[str, Any]],
        budget_approval: str | None = None,
    ) -> None:
        from imagen_cli.application.postprocess_service import (
            BudgetApprovalRequired,
            budget_preflight,
        )

        try:
            budget_preflight(self.path, pipeline, budget_approval)
        except BudgetApprovalRequired as error:
            digest = error.report["digest"]
            frozen = [{**step, "params": dict(step.get("params", {}))} for step in pipeline]

            def decided(answer: bool | None) -> None:
                if answer and self.is_mounted and not self.running:
                    self._run_pipeline(frozen, digest)

            self.app.push_screen(ConfirmScreen(str(error)), decided)
            return
        except (ValueError, OSError) as error:
            self.status.update(_sanitize(error))
            return
        assert self.deps.transform is not None
        if self.deps.transform == self.deps._transform or self.destination or not self.artifact:
            self.running = True
            self.cancelled.clear()
            self.status.update(
                t("Processing · Esc cancels · saving locally", "处理中 · Esc 取消 · 保存到本机")
                if self.destination
                else t(
                    "Processing · Esc cancels; a new artifact is saved on success",
                    "处理中 · Esc 取消，成功后保存新产物",
                )
            )
            self.run_worker(self._apply_isolated(pipeline, budget_approval), exclusive=True)
            return
        try:
            result = self.deps.transform(self.artifact, pipeline, self.session)
        except (ValueError, KeyError, OSError, RuntimeError) as error:
            self.status.update(_sanitize(error))
            return
        self.dismiss(bool(result))

    def _processing_progress(self, value: dict[str, Any]) -> None:
        from imagen_cli.cli.progress import label

        if not self.app.is_running or not self.status.is_attached:
            return
        bar = self.query_one("#processing-progress", ProgressBar)
        bar.display = True
        bar.update(total=value.get("total"), progress=value.get("completed", 0))
        self.status.update(label(value))

    async def _apply_isolated(
        self,
        pipeline: list[dict[str, Any]],
        budget_approval: str | None = None,
    ) -> None:
        from imagen_cli.application import postprocess_service
        from imagen_cli.application.postprocess_worker import execute

        try:
            # Only file computation leaves the UI thread; SQLite publication stays here.
            steps = postprocess_service.validate(pipeline)
            loop = asyncio.get_running_loop()
            if self.deps.workspace_root is not None and self.artifact and not self.destination:
                from imagen_cli.application import local_processing

                job = local_processing.submit(
                    self.deps.repositories,
                    self.deps.store,
                    self.artifact,
                    steps,
                    session_id=self.session,
                    budget_approval=budget_approval,
                )
                root = str(self.deps.workspace_root)

                def progress(value: dict[str, Any]) -> None:
                    loop.call_soon_threadsafe(self._processing_progress, value)

                def process() -> tuple[str, dict[str, Any]]:
                    from imagen_cli.application.container import Container

                    with Container(workspace=root) as container:
                        return local_processing.run(
                            container.repositories,
                            container.artifact_store,
                            job["id"],
                            cancelled=self.cancelled,
                            progress=progress,
                        )

                status, result = await asyncio.to_thread(process)
                if status == "succeeded":
                    self.dismiss(True)
                elif status == "canceled":
                    self.status.update(t("Processing canceled", "处理已取消"))
                else:
                    self.status.update(error_message(data_error(result)) or status)
                return
            execution_options: dict[str, Any] = {
                "cancelled": self.cancelled,
                "progress": lambda value: loop.call_soon_threadsafe(
                    self._processing_progress,
                    value,
                ),
            }
            if budget_approval:
                execution_options["budget_approval"] = budget_approval
            data, metadata = await asyncio.to_thread(
                execute,
                self.path,
                steps,
                **execution_options,
            )
            if self.cancelled.is_set():
                self.status.update(
                    t("Processing canceled; no artifact saved", "处理已取消，未保存产物")
                )
                return
            if self.destination is not None:
                from imagen_cli.application.transfer_service import write_new_file

                written = await asyncio.to_thread(write_new_file, self.destination, data)
                self.dismiss(False)
                self.app.push_screen(
                    ResultScreen(
                        "transform",
                        "succeeded",
                        {
                            **written,
                            "mode": "file",
                            "stored": False,
                        },
                    )
                )
                return
            if self.artifact is None:
                from imagen_cli.application.transfer_service import import_bytes

                if not self.session:
                    raise ValueError(t("Open a session first", "请先打开会话"))
                import_bytes(self.deps.repositories, self.deps.store, self.session, data)
                self.dismiss(True)
                return
            result = postprocess_service.publish_result(
                self.deps.repositories,
                self.deps.store,
                self.artifact,
                steps,
                data,
                metadata,
                session_id=self.session,
            )
        except (ValueError, KeyError, OSError, RuntimeError) as error:
            self.status.update(_sanitize(error))
        else:
            self.dismiss(bool(result))
        finally:
            self.running = False

    def on_unmount(self) -> None:
        self.cancelled.set()

    def action_cancel(self) -> None:
        if self.running:
            self.cancelled.set()
            self.status.update(t("Canceling processing…", "正在取消处理…"))
            return
        self.dismiss(False)


class ModelPickerScreen(Modal[str | None]):
    """Pick the default model from the declared catalog, with a text filter."""

    BINDINGS = [Binding("escape", "cancel", t("Close", "关闭"))]

    def __init__(self, models: list[dict[str, Any]], current: str) -> None:
        super().__init__()
        self.models = sorted(models, key=lambda row: str(row["model_id"]))
        self.current = current
        self.filter: Input = Input(
            placeholder=t("filter model id", "过滤 model id"), id="model-filter"
        )
        self.table: DataTable[Any] = DataTable(id="model-table")

    def compose(self) -> ComposeResult:
        yield Vertical(
            Static(t("Choose the default model", "选择默认模型"), classes="panel-title"),
            self.filter,
            self.table,
            Static(
                t(
                    "Type to filter · enter selects · esc cancels",
                    "输入过滤 · enter 选定 · esc 取消",
                ),
                classes="panel-hint",
            ),
            classes="panel",
            id="model-picker",
        )

    def on_mount(self) -> None:
        self.table.cursor_type = "row"
        self.table.add_column("model")
        self._populate()
        self.filter.focus()

    def _populate(self) -> None:
        needle = self.filter.value.strip().lower()
        self.table.clear()
        for row in self.models:
            model = str(row["model_id"])
            if needle and needle not in model.lower():
                continue
            self.table.add_row(("● " if model == self.current else "  ") + model, key=model)

    def on_input_changed(self, _: Input.Changed) -> None:
        self._populate()

    def on_input_submitted(self, _: Input.Submitted) -> None:
        if self.table.row_count:
            key = self.table.coordinate_to_cell_key(self.table.cursor_coordinate).row_key
            self.dismiss(str(key.value) if key.value else None)

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        self.dismiss(str(event.row_key.value) if event.row_key.value else None)

    def action_cancel(self) -> None:
        self.dismiss(None)


def _family_cell(family: str) -> str:
    return t("Matting", "抠图") if family == "matting" else t("Upscaling", "超分")


def _pipeline_model_family(pipeline: list[dict[str, Any]]) -> str | None:
    """Which local model family a pipeline needs before it can run, if any.

    Naming this once keeps the picker and the transform step in agreement; a
    matte has to ask for matting weights, not for the upscaling catalog.
    """
    for step in pipeline:
        if step.get("op") == "generative":
            return "generative"
        if step.get("op") == "superres":
            return "superres"
        if step.get("op") == "matte":
            return "matting"
    return None


def _weights_cells(row: dict[str, Any]) -> tuple[str, str, str, str]:
    """Model, scale, licence, state: the columns both local-weight panels show."""
    megabytes = int(row["bytes"] or 0) / 1048576
    state = (
        t(f"Downloaded {megabytes:.0f} MB", f"已下载 {megabytes:.0f} MB")
        if row["downloaded"]
        else t("Not downloaded", "未下载")
    )
    return (
        _sanitize(row["model"]),
        f"{row['scale']}x",
        _ellipsize(_sanitize(row["license"]), 16),
        state,
    )


class SuperresScreen(Modal[bool]):
    """Local upscaling models: the CLI's own catalog, and no download without consent."""

    BINDINGS = [
        Binding("f", "fetch", t("Download", "下载")),
        Binding("i", "install", t("Install runtime", "安装运行时")),
        Binding("escape", "dismiss_screen", t("Close", "关闭")),
    ]

    def __init__(self, deps: Deps, run: Callable[[str, dict[str, Any]], None]) -> None:
        super().__init__()
        self.deps = deps
        self.run = run
        self.rows: list[tuple[dict[str, Any], str]] = []
        self.table: DataTable[Any] = DataTable(id="superres-table")
        self.status = Static("")

    def compose(self) -> ComposeResult:
        yield Vertical(
            Static(t("Local models", "本地模型"), classes="panel-title"),
            Static(
                t(
                    "Weights stay on this machine and are never fetched on their own. "
                    "f downloads the selected model, i installs the inference runtime.",
                    "权重只保存在本机，不会自行下载。f 下载选中模型，i 安装推理运行时。",
                ),
                classes="panel-hint",
            ),
            self.table,
            self.status,
            Horizontal(
                Button(t("Download", "下载"), id="superres-fetch", variant="primary"),
                Button(t("Install runtime", "安装运行时"), id="superres-install"),
                Button(t("Close", "关闭"), id="superres-close"),
                classes="dialog-actions",
            ),
            classes="panel",
            id="superres",
        )

    def on_mount(self) -> None:
        self.table.cursor_type = "row"
        # A long licence would push the state column off an 80-column panel; the consent
        # dialog carries the full text.
        # State stays last: this table is also read by scripts and tests by position.
        self.table.add_columns(
            t("Model", "模型"),
            t("Scale", "倍率"),
            t("License", "许可"),
            t("Family", "类别"),
            t("State", "状态"),
        )
        self.refresh_rows()

    def on_screen_resume(self) -> None:
        self.refresh_rows()  # a finished download shows up once the result panel closes

    def refresh_rows(self) -> None:
        report = superres.catalog()
        matting_report = matting.catalog(include_api=False)
        self.rows = [
            *((row, "superres") for row in report["models"]),
            *((row, "matting") for row in matting_report["models"]),
        ]
        self.table.clear()
        for row, family in self.rows:
            cells = _weights_cells(row)
            self.table.add_row(
                cells[0],
                cells[1],
                cells[2],
                _family_cell(family),
                cells[3],
                key=_sanitize(f"{family}:{row['model']}"),
            )
        runtime = (
            t("runtime ready", "运行时可用")
            if report["onnxruntime"]
            else t("runtime missing", "缺少运行时")
        )
        self.status.update(
            f"{runtime} · {_sanitize(report['model_dir'])}" if self.rows else runtime
        )

    def _selected(self) -> tuple[dict[str, Any], str] | None:
        if not self.rows:
            return None
        return self.rows[self.table.cursor_coordinate.row]

    def action_fetch(self) -> None:
        selected = self._selected()
        if selected is None:
            return
        row, family = selected
        name = str(row["model"])
        if not row["downloadable"]:
            self.status.update(t(f"{name} has no published download", f"{name} 没有可下载的来源"))
            return

        def done(confirmed: bool | None) -> None:
            if confirmed:
                self.run(f"{family} fetch", {"model": name, "accept": True})

        self.app.push_screen(
            ConfirmScreen(
                t(
                    f"Download {name} from {row['source']}? License: {row['license']}",
                    f"从 {row['source']} 下载 {name}？许可：{row['license']}",
                )
            ),
            done,
        )

    def action_install(self) -> None:
        def done(confirmed: bool | None) -> None:
            if confirmed:
                self.run("superres install", {"accept": True})

        self.app.push_screen(
            ConfirmScreen(
                t(
                    "Install the inference runtime? This downloads packages from PyPI.",
                    "安装推理运行时？这会从 PyPI 下载安装包。",
                )
            ),
            done,
        )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        actions = {
            "superres-fetch": self.action_fetch,
            "superres-install": self.action_install,
            "superres-close": self.action_dismiss_screen,
        }
        action = actions.get(str(event.button.id))
        if action is not None:
            action()

    def action_dismiss_screen(self) -> None:
        self.dismiss(False)


class LocalModelScreen(Modal[str | None]):
    """Pick one model for a transform run; local downloads and hosted uploads are gated."""

    BINDINGS = [Binding("escape", "cancel", t("Cancel", "取消"))]

    def __init__(
        self,
        current: str = "",
        *,
        family: str = "superres",
        fetch: Callable[[str], tuple[str, dict[str, Any]]] | None = None,
        position: tuple[int, int] | None = None,
    ) -> None:
        super().__init__()
        self.current = current
        self.family = family
        self.fetch = fetch
        self.position = position
        self.downloading = False
        self.rows: list[dict[str, Any]] = []
        self.table: DataTable[Any] = DataTable(id="local-model-table")
        self.status = Static("", id="local-model-status")

    def compose(self) -> ComposeResult:
        title = t("Choose a model", "选择模型")
        if self.position:
            title = f"{self.position[0]}/{self.position[1]} · {_family_cell(self.family)} · {title}"
        yield Vertical(
            Static(title, classes="panel-title"),
            Static(
                t(
                    "Review the license for this step. Runs on this device.",
                    "请核对本步模型和许可。流水线在本机运行。",
                )
                if self.position and self.position[1] > 1
                else t(
                    "Local weights run here. Hosted API models upload only after you review "
                    "the destination and confirm the request.",
                    "本地权重在此设备推理。托管 API 模型会先显示上传目标，确认请求后才上传。",
                ),
                classes="panel-hint",
            ),
            self.table,
            self.status,
            Horizontal(
                Button(t("Apply", "应用"), id="local-model-apply", variant="primary"),
                Button(t("Cancel", "取消"), id="local-model-cancel"),
                classes="dialog-actions",
            ),
            classes="panel",
            id="local-model",
        )

    def on_mount(self) -> None:
        self.table.cursor_type = "row"
        third = t("Scale", "倍率") if self._keeps_scale else t("Model", "模型类型")
        self.table.add_columns(t("Model", "模型"), third, t("License", "许可"), t("State", "状态"))
        self._populate(self.current)

    def on_data_table_row_highlighted(self, _: DataTable.RowHighlighted) -> None:
        self._describe()

    def _family_catalog(self) -> list[dict[str, Any]]:
        module = matting if self.family == "matting" else superres
        rows = list(module.catalog()["models"])
        if self.position and self.position[1] > 1:
            return [row for row in rows if not str(row.get("backend", "")).startswith("api:")]
        return rows

    @property
    def _keeps_scale(self) -> bool:
        """Only upscaling changes the pixel size; a matte keeps the source size."""
        return self.family == "superres"

    def _populate(self, select: str = "") -> None:
        self.rows = self._family_catalog()
        self.table.clear()
        for row in self.rows:
            if row.get("backend") == "api:replicate":
                state = (
                    t("Not implemented", "未实现")
                    if not row.get("implemented", True)
                    else (
                        t("Token ready", "令牌已配置")
                        if row.get("available")
                        else t("No token", "缺少令牌")
                    )
                )
                cells = (
                    _sanitize(row["model"]),
                    "API",
                    _ellipsize(_sanitize(row["license"]), 16),
                    state,
                )
                key = f"api:{row['model']}"
            else:
                weights = _weights_cells(row)
                middle = weights[1] if self._keeps_scale else _family_cell(self.family)
                cells = (weights[0], middle, weights[2], weights[3])
                key = str(row["model"])
            self.table.add_row(*cells, key=_sanitize(key))
        names = [str(row["model"]) for row in self.rows]
        if names:
            self.table.move_cursor(row=names.index(select) if select in names else 0)
            self._describe()

    def _current(self) -> dict[str, Any] | None:
        if not self.rows or self.table.row_count == 0:
            return None
        return self.rows[self.table.cursor_coordinate.row]

    def _describe(self) -> None:
        row = self._current()
        if row is None:
            return
        if row.get("backend") == "api:replicate":
            if not row.get("implemented", True):
                state = t("not implemented", "尚未实现")
            elif row.get("available"):
                state = t("Replicate token ready", "Replicate 令牌已配置")
            else:
                state = t("set REPLICATE_API_TOKEN", "请设置 REPLICATE_API_TOKEN")
            self.status.update(
                f"{_sanitize(row['model'])} · api.replicate.com · "
                f"{_sanitize(row.get('cost_note', ''))} · {state}"
            )
            return
        tail = (
            t("Enter confirms this step", "Enter 确认本步")
            if row["downloaded"]
            else t("enter asks to download it first", "enter 会先问是否下载")
        )
        self.status.update(f"{_sanitize(row['model'])} · {_weights_cells(row)[3]} · {tail}")

    def _choose(self) -> None:
        row = self._current()
        if row is None or self.downloading:
            return
        model = str(row["model"])
        if row.get("backend") == "api:replicate":
            if not row.get("implemented", True):
                self.status.update(t("This API model is not implemented", "此 API 模型尚未实现"))
                return
            self.dismiss(f"api:{model}")
            return
        if row["downloaded"]:
            self.dismiss(model)
            return
        if self.fetch is None:
            self.status.update(t(f"{model} is not on disk yet", f"{model} 尚未下载"))
            return

        def confirmed(answer: bool | None) -> None:
            if answer:
                self._start_download(model)

        self.app.push_screen(
            ConfirmScreen(
                t(
                    f"Download {model} from {row['source']}? License: {row['license']}",
                    f"从 {row['source']} 下载 {model}？许可：{row['license']}",
                )
            ),
            confirmed,
        )

    def _start_download(self, model: str) -> None:
        self.downloading = True
        self.status.update(t(f"Downloading {model}…", f"正在下载 {model}…"))
        self._download(model)

    @work(thread=True, group="local-model-download")
    def _download(self, model: str) -> None:
        try:
            status, _ = self.fetch(model) if self.fetch else ("failed", {})
            message = t(f"{model}: {status} · enter runs it", f"{model}：{status} · enter 应用")
        except Exception as error:  # noqa: BLE001 - reported in the panel
            message = _sanitize(error)
        self.app.call_from_thread(self._downloaded, message)

    def _downloaded(self, message: str) -> None:
        if not self.is_mounted:
            return
        self.downloading = False
        row = self._current()
        self._populate(str(row["model"]) if row else "")
        self.status.update(message)

    def on_data_table_row_selected(self, _: DataTable.RowSelected) -> None:
        self._choose()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "local-model-apply":
            self._choose()
        elif event.button.id == "local-model-cancel":
            self.action_cancel()

    def action_cancel(self) -> None:
        self.dismiss(None)


class ProvidersScreen(Modal[bool]):
    BINDINGS = [
        Binding("a", "add", t("Add", "新增")),
        Binding("u", "update", t("Update", "更新")),
        Binding("m", "refresh_models", t("Refresh models", "刷新模型")),
        Binding("n", "add_model", t("Add model", "添加模型")),
        Binding("escape", "dismiss_screen", t("Close", "关闭")),
    ]
    FIELDS = (
        ("profile", "profile id", ""),
        ("provider", "openai / gemini", "openai"),
        ("family", "images / generate_content", "images"),
        ("base_url", "https://…", ""),
        ("models_path", "/v1/models", "/v1/models"),
        ("model_default", "model id", ""),
        (
            "credential_ref",
            t(
                "env:NAME / keyring:SERVICE / private:NAME (may be empty)",
                "env:NAME / keyring:SERVICE / private:NAME（可留空）",
            ),
            "env:IMAGEN_KEY",
        ),
        (
            "api_key",
            t(
                "Enter an API key directly (stored privately, never echoed)",
                "直接填 API key（写入私有存储，不回显）",
            ),
            "",
        ),
        ("revision", "1", "1"),
    )
    OPTIONAL = {"credential_ref", "api_key"}
    SECRETS = {"api_key"}

    def __init__(self, deps: Deps) -> None:
        super().__init__()
        self.deps = deps
        self.table: DataTable[Any] = DataTable()
        self.status = Static("")

    def compose(self) -> ComposeResult:
        yield Vertical(
            Static(t("Providers", "端点"), classes="panel-title"),
            Static(
                t(
                    "a add · u update · m refresh models · n enter model · enter selects "
                    "the default model\n"
                    "Add or update can take an API key directly, stored in workspace private "
                    "storage; credential_ref may stay empty",
                    "a 新增 · u 更新 · m 刷新模型 · n 手输模型 · enter 选择默认模型\n"
                    "新增/更新时可直接填 API key，写入 workspace 私有存储；credential_ref 可留空",
                ),
                classes="panel-hint",
            ),
            self.table,
            self.status,
            Horizontal(
                Button(t("Add", "新增"), id="providers-add", variant="primary"),
                Button(t("Update", "更新"), id="providers-update"),
                Button(t("Models", "刷新模型"), id="providers-models"),
                Button(t("Enter model", "手输模型"), id="providers-manual"),
                Button(t("Close", "关闭"), id="providers-close"),
                classes="dialog-actions",
            ),
            classes="panel",
            id="providers",
        )

    def on_mount(self) -> None:
        self.table.cursor_type = "row"
        self.table.add_columns("id", "provider", "family", "model", "revision")
        self.refresh_rows()

    def refresh_rows(self) -> None:
        self.table.clear()
        for row in queries.iter_all(self.deps.repositories, "profiles"):
            self.table.add_row(
                _sanitize(row["id"]),
                _sanitize(row["provider"]),
                _sanitize(row["family"]),
                _sanitize(row["model_default"]),
                str(row["revision"]),
                key=row["id"],
            )

    def _selected(self) -> dict[str, Any] | None:
        if self.table.row_count == 0:
            return None
        key = self.table.coordinate_to_cell_key(self.table.cursor_coordinate).row_key
        if key.value is None:
            return None
        return cast(
            dict[str, Any] | None,
            self.deps.repositories.get("profiles", str(key.value), include_private=True),
        )

    def _with_secret(self, values: dict[str, str]) -> dict[str, Any]:
        parameters: dict[str, Any] = {
            key: value for key, value in values.items() if key != "api_key"
        }
        auth_mode = parameters.pop("auth_mode", "bearer")
        reference_transport = parameters.pop("reference_transport", "encoded")
        vibe_encoding_transport = parameters.pop("vibe_encoding_transport", "json")
        if parameters.get("provider") == "novelai":
            parameters["novelai_options"] = {
                "auth_mode": auth_mode,
                "reference_transport": reference_transport,
                "vibe_encoding_transport": vibe_encoding_transport,
            }
            parameters["models_path"] = parameters.get("models_path") or None
        secret = values.get("api_key", "")
        if secret:
            if self.deps.secret_ref is None:
                raise ValueError("private credential storage is unavailable")
            parameters["credential_ref"] = self.deps.secret_ref(str(values["profile"]), secret)
        elif not parameters.get("credential_ref"):
            raise ValueError(
                t(
                    "Enter an API key or provide an env:/keyring:/private: reference",
                    "填写 API key，或提供 env:/keyring:/private: 引用",
                )
            )
        return parameters

    def _fetch_draft_models(self, values: dict[str, str]) -> list[str]:
        from imagen_cli.application.model_catalog_service import fetch
        from imagen_cli.execution.configured import resolve_credential

        def credential(reference: str) -> str:
            return values.get("api_key") or resolve_credential(
                reference,
                private_store=self.deps.private_store,
            )

        draft = {**values, "credential_ref": values.get("credential_ref") or "private:draft"}
        if values.get("provider") == "novelai":
            draft["novelai_options"] = {  # type: ignore[assignment]
                "auth_mode": values.get("auth_mode", "bearer"),
                "reference_transport": values.get("reference_transport", "encoded"),
                "vibe_encoding_transport": values.get("vibe_encoding_transport", "json"),
            }
        catalog = fetch(
            draft,
            send_credential=True,
            resolve_credential=credential,
        )
        return [str(row["model_id"]) for row in catalog["models"]]

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        actions = {
            "providers-add": self.action_add,
            "providers-update": self.action_update,
            "providers-models": self.action_refresh_models,
            "providers-manual": self.action_add_model,
            "providers-close": self.action_dismiss_screen,
        }
        action = actions.get(str(event.button.id))
        if action is not None:
            action()

    def _save_profile(
        self,
        values: dict[str, str] | None,
        original: dict[str, Any] | None = None,
    ) -> None:
        if not values or self.deps.profile_set is None:
            return
        try:
            identity = values["profile"]
            revision = int(values["revision"])
            # Hold the write lock across the check and upsert, before storing any key.
            with self.deps.repositories.transaction():
                current = self.deps.repositories.get("profiles", identity)
                if original is None:
                    if current is not None or revision != 1:
                        raise ValueError("conflict")
                elif (
                    identity != original["id"]
                    or revision != original["revision"]
                    or not current
                    or current["revision"] != revision
                ):
                    raise ValueError("conflict")
                parameters = self._with_secret(values)
                status, data = self.deps.profile_set({**parameters, "revision": revision})
        except (ValueError, OSError) as error:
            self.status.update(_sanitize(error))
            return
        saved = data.get("profile", {})
        detail = (
            _sanitize(saved.get("id", ""))
            if original is None
            else (f"revision {saved.get('revision', '')}")
        )
        self.status.update(f"{status}: {detail}")
        self.refresh_rows()

    def action_add(self) -> None:
        self.app.push_screen(
            ProviderForm(
                t("Add profile", "新增 profile"),
                [
                    (name, hint, "" if name == "credential_ref" else value)
                    for name, hint, value in self.FIELDS
                ],
                fetch_models=self._fetch_draft_models,
            ),
            self._save_profile,
        )

    def action_update(self) -> None:
        profile = self._selected()
        if profile is None:
            self.status.update(t("No profile selected", "没有选中 profile"))
            return
        from urllib.parse import urlsplit

        profile = dict(profile)
        if profile.get("models_path") is None and profile.get("provider") != "novelai":
            profile["models_path"] = urlsplit(str(profile["base_url"])).path.rstrip("/") + "/models"
        if profile.get("provider") == "novelai" and profile.get("models_path") is None:
            profile["models_path"] = ""
        if profile.get("novelai_options"):
            profile.update(profile["novelai_options"])
        defaults = [
            (
                name,
                placeholder,
                _sanitize(profile["id"] if name == "profile" else profile.get(name, value)),
            )
            for name, placeholder, value in [
                *self.FIELDS,
                ("auth_mode", "", "bearer"),
                ("reference_transport", "", "encoded"),
                ("vibe_encoding_transport", "", "json"),
            ]
        ]

        self.app.push_screen(
            ProviderForm(
                t("Update profile", "更新 profile"),
                defaults,
                fetch_models=self._fetch_draft_models,
            ),
            lambda values: self._save_profile(values, profile),
        )

    def action_refresh_models(self) -> None:
        profile = self._selected()
        if profile is None or self.deps.models_refresh is None:
            self.status.update(t("No profile selected", "没有选中 profile"))
            return
        try:
            status, data = self.deps.models_refresh(str(profile["id"]))
        except (ValueError, OSError) as error:
            self.status.update(_sanitize(error))
            return
        self.status.update(
            t(
                f"{status}: {len(data.get('models', []))} models",
                f"{status}: {len(data.get('models', []))} 个模型",
            )
        )

    def action_add_model(self) -> None:
        profile = self._selected()
        if profile is None or self.deps.models_add is None:
            self.status.update(t("No profile selected", "没有选中 profile"))
            return

        def done(values: dict[str, str] | None) -> None:
            if not values or self.deps.models_add is None:
                return
            try:
                status, _ = self.deps.models_add(str(profile["id"]), values["model"])
            except (ValueError, OSError) as error:
                self.status.update(_sanitize(error))
                return
            self.status.update(f"{status}: {values['model']}")

        self.app.push_screen(
            FormScreen(t("Add model", "添加模型"), [("model", "model id", "")]), done
        )

    def on_data_table_row_selected(self, _: DataTable.RowSelected) -> None:
        self.action_choose_model()

    def action_choose_model(self) -> None:
        profile = self._selected()
        if profile is None:
            self.status.update(t("No profile selected", "没有选中 profile"))
            return
        rows = queries.iter_all(
            self.deps.repositories, "provider_models", profile_id=str(profile["id"])
        )
        if not rows:
            self.status.update(
                t(
                    "No models declared; press m to refresh or n to enter a model id",
                    "尚未声明模型；按 m 刷新，或按 n 手输 model id",
                )
            )
            return

        def done(model: str | None) -> None:
            if not model or self.deps.models_use is None:
                return
            try:
                status, _ = self.deps.models_use(str(profile["id"]), model)
            except (ValueError, OSError) as error:
                self.status.update(_sanitize(error))
                return
            self.status.update(f"{status}: default {_sanitize(model)}")
            self.refresh_rows()

        self.app.push_screen(ModelPickerScreen(rows, str(profile.get("model_default") or "")), done)

    def action_dismiss_screen(self) -> None:
        self.dismiss(False)


class PlanScreen(Modal[str]):
    """Show a frozen plan; approval and execution are separate keys."""

    AUTO_FOCUS = ""

    BINDINGS = [
        Binding("a", "approve", t("Approve", "批准")),
        Binding("enter", "execute", t("Execute", "执行")),
        Binding("r", "retry", t("Retry", "重试")),
        Binding("escape", "cancel", "取消"),
    ]

    def __init__(self, deps: Deps, plan: dict[str, Any], timeout: int | None = None) -> None:
        super().__init__()
        self.deps = deps
        self.plan = plan
        self.timeout = timeout
        self.approved = False
        self.running = False
        self.status = Static("")

    def _images(self) -> str:
        context = self.plan.get("portable_context") or {}
        inputs = context.get("input_artifact_ids") or []
        references = context.get("references") or []
        count = (self.plan.get("normalized_parameters") or {}).get("count", 1)
        lines = [
            t(
                f"Inputs {len(inputs)} · References {len(references)} · Outputs {count}",
                f"输入 {len(inputs)} · 参考 {len(references)} · 输出 {count}",
            )
        ]
        for index, identity in enumerate(inputs, 1):
            lines.append(f"{index:02}  {identity}")
        for index, ref in enumerate(references, 1):
            lines.append(f"{ref['kind']} {index:02}  {ref['artifact_id']}")
        return "\n".join(lines)

    def compose(self) -> ComposeResult:
        target = self.plan.get("target_snapshot") or {}
        yield Vertical(
            Static(t("Execution plan", "执行计划"), classes="panel-title"),
            Static(
                t(
                    f"Plan {self.plan.get('id')}\n"
                    f"Operation {self.plan.get('operation')} · Model {self.plan.get('model')}",
                    f"计划 {self.plan.get('id')}\n"
                    f"操作 {self.plan.get('operation')} · 模型 {self.plan.get('model')}",
                ),
                markup=False,
            ),
            Static(str(target.get("endpoint_origin", "")), markup=False),
            VerticalScroll(
                Static(self._images(), id="plan-images", markup=False), id="plan-review"
            ),
            Static(
                t(f"Digest {self.plan.get('plan_digest')}", f"摘要 {self.plan.get('plan_digest')}"),
                classes="panel-hint",
            ),
            self.status,
            ProgressBar(total=None, show_eta=False, id="plan-progress"),
            Horizontal(
                Button(t("Approve", "批准"), id="plan-approve"),
                Button(t("Execute", "执行"), id="plan-execute", variant="primary", disabled=True),
                Button(t("Retry", "重试"), id="plan-retry"),
                Button(t("Cancel", "取消"), id="plan-cancel"),
                classes="dialog-actions",
            ),
            Static(
                t(
                    "a approve · enter execute · r retry · esc cancel",
                    "a 批准 · enter 执行 · r 重试 · esc 取消",
                ),
                classes="panel-hint",
            ),
            classes="panel",
            id="plan",
        )

    def on_mount(self) -> None:
        self.query_one("#plan-progress", ProgressBar).display = False
        self._say(t("Not approved yet", "尚未批准"), "muted")

    def _plan_progress(self, value: dict[str, Any]) -> None:
        from imagen_cli.cli.progress import label

        if self.is_mounted:
            bar = self.query_one("#plan-progress", ProgressBar)
            bar.display = True
            bar.update(total=value.get("total"), progress=value.get("completed", 0))
            self._say(label(value), "info")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        actions = {
            "plan-approve": self.action_approve,
            "plan-execute": self.action_execute,
            "plan-retry": self.action_retry,
            "plan-cancel": self.action_cancel,
        }
        action = actions.get(str(event.button.id))
        if action is not None:
            action()

    def _say(self, message: str, tone: str = "muted") -> None:
        self.status.update(Text(message, style=_TONES[tone]))
        self.query_one("#plan-execute", Button).disabled = not self.approved or self.running
        for identity in ("approve", "retry", "cancel"):
            self.query_one(f"#plan-{identity}", Button).disabled = self.running

    def _approval_state(self) -> str | None:
        rows = self.deps.repositories.list("approvals", plan_id=self.plan["id"])
        return str(rows[0]["state"]) if rows else None

    def action_approve(self) -> None:
        if self.running:
            return
        if self.deps.execute is None:
            self._say(t("Executor unavailable", "执行器不可用"), "error")
            return
        state = self._approval_state()
        if state == "consumed":
            # The plan already dispatched once; Enter shows the recorded outcome.
            self.approved = True
            self._say(
                t(
                    "This plan already ran · enter shows the result",
                    "该计划已执行 · enter 查看结果",
                ),
                "info",
            )
            return
        if state == "expired":
            self._say(
                t(
                    "This plan expired · close with esc and create a new one",
                    "该计划已过期 · esc 关闭后重新生成",
                ),
                "error",
            )
            return
        try:
            status, _ = self.deps.execute(
                "plan approve",
                {"plan_id": self.plan["id"], "digest": self.plan["plan_digest"]},
            )
        except (ValueError, OSError) as error:
            self._say(t("Approval failed: ", "批准失败：") + _sanitize(error), "error")
            return
        if status in {"approved", "succeeded"}:
            self.approved = True
            self._say(t("Approved · enter executes", "已批准 · enter 执行"), "ok")
        else:
            self._say(t(f"Approval failed: {status}", f"批准失败：{status}"), "error")

    def action_execute(self) -> None:
        if self.running:
            return
        if not self.approved:
            self._say(t("Press a to approve first", "先按 a 批准"), "info")
            return
        if self.deps.execute is None:
            self._say(t("Executor unavailable", "执行器不可用"), "error")
            return
        self.running = True
        self.query_one("#plan-progress", ProgressBar).display = True
        self._say(
            t(
                "Executing… the first request may take 20–60 seconds; returns automatically",
                "执行中… 首次请求可能 20–60 秒，完成后自动返回",
            ),
            "info",
        )
        # Owned by the app: dismissing this screen must not cancel the paid request.
        self.app.run_worker(self._execute_job, thread=True, group="plan-execute", exclusive=True)

    def _execute_job(self) -> None:
        try:

            def progress(value: dict[str, Any]) -> None:
                self.app.call_from_thread(self._plan_progress, value)

            options = SharedOptions(timeout=self.timeout) if self.timeout is not None else None
            status, data = _executor(self.deps, options, progress)(
                "plan execute",
                {"plan_id": self.plan["id"]},
            )
        except Exception as error:  # noqa: BLE001 - surfaced in the panel
            self.app.call_from_thread(self._finish, None, _sanitize(error))
            return
        self.app.call_from_thread(self._finish, (status, data), None)

    def _finish(self, result: tuple[str, dict[str, Any]] | None, error: str | None) -> None:
        self.running = False
        if error is not None:
            self._say(t("Execution failed: ", "执行失败：") + error, "error")
            return
        assert result is not None
        status, data = result
        job = data.get("job") or {}
        if status in {"succeeded", "accepted", "partial_success"}:
            self._say(
                t(
                    f"Execution finished: {job.get('state')} · {job.get('id')}",
                    f"执行完成：{job.get('state')} · {job.get('id')}",
                ),
                "info" if status == "partial_success" else "ok",
            )
            self.dismiss(status)
        else:
            reason = error_message(job.get("error") or data.get("error"))
            identity = job.get("id")
            self._say(
                t(f"Execution result: {status}", f"执行结果：{status}")
                + (f" · {reason}" if reason else "")
                + (f" · {identity}" if identity else ""),
                "error",
            )

    def action_retry(self) -> None:
        if self.running:
            return
        if self.deps.execute is None:
            self._say(t("Executor unavailable", "执行器不可用"), "error")
            return
        try:
            status, data = self.deps.execute("plan retry", {"plan_id": self.plan["id"]})
        except (ValueError, OSError) as error:
            self._say(t("Retry failed: ", "重试失败：") + _sanitize(error), "error")
            return
        plan = data.get("plan") or {}
        if plan.get("id"):
            self.app.push_screen(PlanScreen(self.deps, plan, self.timeout))
        else:
            self._say(t(f"Retry result: {status}", f"重试结果：{status}"), "error")

    def action_cancel(self) -> None:
        if self.running:
            self._say(t("Executing, please wait…", "执行中，请稍候…"), "info")
            return
        self.dismiss(None)


def _boolean(raw: str) -> bool:
    value = raw.strip().lower()
    if value in {"1", "true", "yes", "on"}:
        return True
    if value in {"0", "false", "no", "off"}:
        return False
    raise ValueError(t("Choose true or false", "请选择 true 或 false"))


def _convert_arguments(command: str, values: dict[str, str]) -> dict[str, Any]:
    schema = discover(command)["input_schema"]
    properties = schema.get("properties") or {}
    arguments: dict[str, Any] = {}
    for name, raw in values.items():
        spec = properties.get(name) or {}
        kind = spec.get("type")
        if kind is None and "anyOf" in spec:
            kind = next((item.get("type") for item in spec["anyOf"] if item.get("type")), None)
        if kind is None and isinstance(spec.get("const"), bool):
            # `--yes` is declared as const true; without this it stays a string.
            kind = "boolean"
        if not raw:
            continue
        if kind == "integer":
            arguments[name] = int(raw)
        elif kind == "number":
            arguments[name] = float(raw)
        elif kind == "boolean":
            arguments[name] = _boolean(raw)
        elif kind == "array":
            if raw.lstrip().startswith("["):
                import json

                arguments[name] = json.loads(raw)
            elif "," in (((spec.get("items") or {}).get("pattern")) or ""):
                # Items are themselves comma-separated (x,y,w,h regions).
                arguments[name] = [
                    item.strip() for item in raw.replace("\n", ";").split(";") if item.strip()
                ]
            else:
                arguments[name] = [item.strip() for item in raw.split(",") if item.strip()]
        elif kind == "object":
            import json

            arguments[name] = json.loads(raw)
        else:
            arguments[name] = raw
    return arguments


class SkillsScreen(Modal[bool]):
    """Manage bundled agent skills: status table plus install/update/uninstall.

    The table reads `skills_service.list_` for the current scope; every action
    goes through one Deps callable (the same service the CLI uses), never a
    second implementation. Force (discarding local edits) always needs its own
    confirmation, and uninstall always needs one.
    """

    BINDINGS = [
        Binding("i", "install", t("Install", "安装")),
        Binding("u", "update", t("Update", "更新")),
        Binding("d", "uninstall", t("Uninstall", "卸载")),
        Binding("r", "refresh", t("Refresh", "刷新")),
        Binding("escape", "dismiss_screen", t("Close", "关闭")),
    ]

    def __init__(self, deps: Deps) -> None:
        super().__init__()
        self.deps = deps
        self.scope = "project"
        self.agents: list[str] = []
        self.rows: list[dict[str, Any]] = []
        self.table: DataTable[Any] = DataTable(id="skills-table")
        self.status = Static("", id="skills-status")
        self.busy = False
        self._last_message = ""

    def compose(self) -> ComposeResult:
        yield Vertical(
            Static(t("Agent skills", "Agent 技能"), classes="panel-title"),
            Static(
                t(
                    "i install · u update · d uninstall · r refresh\n"
                    "Space toggles agents. Enter installs the highlighted skill.",
                    "i 安装 · u 更新 · d 卸载 · r 刷新\n"
                    "空格勾选 agent，在技能行按 Enter 为勾选的目标安装。",
                ),
                classes="panel-hint",
            ),
            Horizontal(
                Static(t("Scope", "范围"), id="skills-scope-label"),
                Select(
                    [("project", "project"), ("global", "global")],
                    value="project",
                    id="skills-scope",
                    allow_blank=False,
                ),
                id="skills-scope-row",
            ),
            Static(
                t(
                    "Agents (tick targets; All = every agent this scope supports)",
                    "Agent（勾选目标；All = 该范围支持的全部 agent）",
                ),
                id="skills-agents-label",
            ),
            SelectionList(id="skills-agents"),
            self.table,
            self.status,
            Horizontal(
                Button(t("Install", "安装"), id="skills-install", variant="primary"),
                Button(t("Update", "更新"), id="skills-update"),
                Button(t("Uninstall", "卸载"), id="skills-uninstall", variant="error"),
                Button(t("Refresh", "刷新"), id="skills-refresh"),
                Button(t("Close", "关闭"), id="skills-close"),
                classes="dialog-actions",
            ),
            classes="panel",
            id="skills",
        )

    def on_mount(self) -> None:
        self.table.cursor_type = "row"
        self.table.zebra_stripes = True
        self.table.add_columns(
            t("Skill", "技能"),
            t("Bundled", "随包版本"),
            t("Installed", "已装版本"),
            t("State", "状态"),
            t("Targets", "目标"),
        )
        from imagen_cli.application.skill_targets import prompt_order

        _, self.agents = prompt_order(self.scope)
        self._rebuild_agents()
        self.action_refresh()
        self.table.focus()

    def _rebuild_agents(self) -> None:
        """Fill the agent picker for the current scope.

        Options: `all` (collapse to every agent supporting this scope) plus one
        row per target with its destination. Ticks survive a scope switch only
        when the agent still supports the new scope.
        """
        from imagen_cli.application.skill_targets import prompt_order, root_for

        labels, _ = prompt_order(self.scope)
        current = set(self.agents)
        self.agents = [name for name in labels if name in current]
        picker = self.query_one("#skills-agents", SelectionList)
        picker.clear_options()
        options: list[Any] = []
        from rich.text import Text as _Text
        from textual.widgets.selection_list import Selection as _Selection

        all_on = bool(labels) and set(self.agents) == set(labels)
        if labels:
            marker = "x" if all_on else " "
            options.append(
                _Selection(
                    _Text(
                        f"[{marker}] all → "
                        + t(
                            f"{len(labels)} agents in {self.scope}",
                            f"{self.scope} 范围内的 {len(labels)} 个 agent",
                        )
                    ),
                    "all",
                    all_on,
                )
            )
        for name in labels:
            tick = "x" if name in self.agents else " "
            options.append(
                _Selection(
                    _Text(f"[{tick}] {name} \u2192 {root_for(name, self.scope)}"),
                    name,
                    name in self.agents,
                )
            )
        picker.add_options(options)

    def _agent_kwargs(self) -> list[str]:
        """The `agents` argument for the service: explicit ticks, or all."""
        labels = self._targets()
        if self.agents and set(self.agents) == set(labels):
            return ["all"]
        return list(self.agents)

    # -- state ---------------------------------------------------------
    def _targets(self) -> list[str]:
        from imagen_cli.application.skill_targets import prompt_order

        labels, _ = prompt_order(self.scope)
        return labels

    def _summarize(self, data: dict[str, Any]) -> str:
        bits = []
        for key in ("installed", "updated", "removed"):
            rows = data.get(key)
            if isinstance(rows, list) and rows:
                names = []
                for row in rows:
                    if isinstance(row, dict):
                        names.append(str(row.get("name") or row.get("skill") or "?"))
                    else:
                        names.append(str(row))
                bits.append(f"{key}: {', '.join(names)}")
        for key in ("existing", "conflicts"):
            rows = data.get(key)
            if isinstance(rows, list) and rows:
                labels = ", ".join(
                    _sanitize(row.get("name") if isinstance(row, dict) else row) for row in rows
                )
                bits.append(f"{key}: {labels}")
        current = data.get("current")
        if isinstance(current, list) and current:
            bits.append("current: " + ", ".join(str(item) for item in current))
        failed = data.get("failed")
        if isinstance(failed, list) and failed:
            bits.append(f"failed: {len(failed)}")
        return " · ".join(bits)

    def _state_cell(self, row: dict[str, Any]) -> str:
        installed = row.get("installed") or {}
        present = installed.get(self.scope) if isinstance(installed, dict) else installed
        updates = row.get("update_available") or {}
        outdated = updates.get(self.scope) if isinstance(updates, dict) else updates
        if isinstance(outdated, dict):
            outdated = any(outdated.values())
        if isinstance(present, dict):
            if any(present.values()) and not all(present.values()) and not outdated:
                return t("Partial", "部分安装")
            present = any(present.values())
        if present and outdated:
            return t("Update available", "有更新")
        if present:
            return t("Installed", "已安装")
        return t("Not installed", "未安装")

    def _installed_version(self, row: dict[str, Any]) -> str:
        versions = row.get("installed_version") or {}
        value = versions.get(self.scope) if isinstance(versions, dict) else versions
        if isinstance(value, dict):
            value = ", ".join(sorted({_sanitize(v) for v in value.values() if v}))
        return _sanitize(value) if value else "—"

    def _targets_cell(self, row: dict[str, Any]) -> str:
        installed = row.get("installed") or {}
        per_scope = installed.get(self.scope) if isinstance(installed, dict) else None
        if isinstance(per_scope, dict):
            return ", ".join(name for name, on in per_scope.items() if on) or "—"
        return "—"

    def action_refresh(self) -> None:
        if self.busy:
            return
        selected = self._selected_names()
        self.rows = []
        self.table.clear()
        self._set_busy(False)
        if not self.agents:
            self.status.update(t("Select at least one agent.", "请至少勾选一个 agent。"))
            return
        list_fn = self.deps.skills_list
        assert list_fn is not None
        try:
            targets = self._agent_kwargs()
            status, data = list_fn(agents=targets, scope=self.scope)
        except Exception as error:  # noqa: BLE001 - shown in the panel
            self.status.update(t("Cannot list skills: ", "无法列出技能：") + _sanitize(error))
            return
        if status != "succeeded":
            self.status.update(t("Cannot list skills: ", "无法列出技能：") + _sanitize(status))
            return
        self.rows = list(data.get("skills") or [])
        for row in self.rows:
            self.table.add_row(
                _sanitize(row.get("name", "?")),
                _sanitize(row.get("version", "—")),
                self._installed_version(row),
                self._state_cell(row),
                _ellipsize(self._targets_cell(row), 28),
                key=str(row.get("name", "?")),
            )
        if selected:
            for index, row in enumerate(self.rows):
                if row["name"] == selected[0]:
                    self.table.move_cursor(row=index)
                    break
        self._set_busy(False)
        if self._last_message:
            self.status.update(self._last_message)
        else:
            shown = "all" if targets == ["all"] else ", ".join(targets)
            self.status.update(
                t(
                    f"{len(self.rows)} skills · scope {self.scope} · agents: {shown}",
                    f"{len(self.rows)} 个技能 · 范围 {self.scope} · agent：{shown}",
                )
            )

    # -- selection ------------------------------------------------------
    def _selected_names(self) -> list[str]:
        if self.busy or not self.agents or not self.rows or self.table.row_count == 0:
            return []
        key = self.table.coordinate_to_cell_key(self.table.cursor_coordinate).row_key
        if key.value is None:
            return []
        return [str(key.value)]

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        for identity in ("skills-install", "skills-update", "skills-uninstall"):
            self.query_one(f"#{identity}", Button).disabled = busy or not self.rows
        self.query_one("#skills-refresh", Button).disabled = busy
        self.query_one("#skills-agents", SelectionList).disabled = busy
        self.query_one("#skills-scope", Select).disabled = busy

    # -- actions --------------------------------------------------------
    def _run(self, verb: str, names: list[str], *, force: bool = False) -> None:
        if self.busy or not self.agents:
            return
        self._set_busy(True)
        self.status.update(t(f"Running skills {verb}…", f"正在执行 skills {verb}…"))
        kwargs: dict[str, Any] = {
            "scope": self.scope,
            "agents": self._agent_kwargs(),
        }
        if verb in {"install", "update"}:
            kwargs["force"] = force
        elif verb == "uninstall":
            kwargs.update({"force": force, "yes": force})
        self._execute(verb, list(names), kwargs)

    @work(thread=True, group="skills", exclusive=True)
    def _execute(self, verb: str, names: list[str], kwargs: dict[str, Any]) -> None:
        try:
            fn = {
                "install": self.deps.skills_install,
                "update": self.deps.skills_update,
                "uninstall": self.deps.skills_uninstall,
            }[verb]
            assert fn is not None
            status, data = fn(names, **kwargs)
        except Exception as error:  # noqa: BLE001 - shown in the panel
            self.app.call_from_thread(self._failed, verb, _sanitize(error))
            return
        self.app.call_from_thread(self._done, verb, status, data, names, kwargs)

    def _failed(self, verb: str, message: str) -> None:
        self._set_busy(False)
        if self.is_mounted:
            self.status.update(t(f"skills {verb} failed: ", f"skills {verb} 失败：") + message)

    def _done(
        self,
        verb: str,
        status: str,
        data: dict[str, Any],
        names: list[str],
        kwargs: dict[str, Any],
    ) -> None:
        self._set_busy(False)
        if not self.is_mounted:
            return
        parts = [f"skills {verb} · {status}"]
        summary = self._summarize(data)
        if summary:
            parts.append(summary)
        reason = error_message(data_error(data))
        if reason:
            parts.append(reason)
        message = " · ".join(parts)
        self.status.update(message)
        self._last_message = message
        self.action_refresh()
        # Only preflight conflicts are safe to retry. A later conflict can
        # accompany writes to other targets.
        conflicts = data.get("existing") or data.get("conflicts") or []
        if (
            status == "conflict"
            and not kwargs["force"]
            and conflicts
            and kwargs["scope"] == self.scope
            and kwargs["agents"] == self._agent_kwargs()
            and not data.get("installed")
            and not data.get("failed")
            and all(row.get("reason") in {"exists", "modified"} for row in conflicts)
        ):
            self._confirm_then(
                t(
                    f"Discard local edits to {names[0]} and {verb}?",
                    f"丢弃 {names[0]} 的本地修改并执行 {verb}？",
                ),
                verb,
                names,
                force=True,
            )

    def _confirm_then(self, prompt: str, verb: str, names: list[str], *, force: bool) -> None:
        scope, agents = self.scope, self._agent_kwargs()
        targets = ", ".join(agents)

        def confirmed(answer: bool | None) -> None:
            if answer is True and scope == self.scope and agents == self._agent_kwargs():
                self._run(verb, names, force=force)

        self.app.push_screen(ConfirmScreen(f"{scope} · {targets}\n{prompt}"), confirmed)

    def action_install(self) -> None:
        names = self._selected_names()
        if names:
            self._run("install", names)

    def action_update(self) -> None:
        names = self._selected_names()
        if names:
            self._run("update", names)

    def action_uninstall(self) -> None:
        names = self._selected_names()
        if not names:
            return
        self._confirm_then(
            t(
                f"Remove the managed copies of {', '.join(names)}?",
                f"删除 {', '.join(names)} 的受管副本？",
            ),
            "uninstall",
            names,
            force=False,
        )

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.select.id == "skills-scope":
            self._last_message = ""
            self.scope = str(event.value)
            self._rebuild_agents()
            self.action_refresh()

    def on_selection_list_selection_toggled(
        self, event: SelectionList.SelectionToggled[str]
    ) -> None:
        event.stop()
        if event.selection_list.id != "skills-agents":
            return
        picker = self.query_one("#skills-agents", SelectionList)
        labels = self._targets()
        toggled = str(event.selection.value)
        if toggled == "all":
            # `all` is a shortcut, not an agent: on ticks every label, off
            # clears. Read the toggle from the row state after the event.
            self.agents = list(labels) if "all" in picker.selected else []
        else:
            chosen = {str(value) for value in picker.selected} - {"all"}
            self.agents = [name for name in labels if name in chosen]
        self._last_message = ""
        self._rebuild_agents()
        self.action_refresh()

    def on_data_table_row_selected(self, _: DataTable.RowSelected) -> None:
        self.action_install()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        actions = {
            "skills-install": self.action_install,
            "skills-update": self.action_update,
            "skills-uninstall": self.action_uninstall,
            "skills-refresh": self.action_refresh,
            "skills-close": self.action_dismiss_screen,
        }
        action = actions.get(str(event.button.id))
        if action is not None:
            action()

    def action_dismiss_screen(self) -> None:
        if not self.busy:
            self.dismiss(False)


_MEDIA_EXPORTS = {ImageExportForm.command, VideoExportForm.command}


class ResultScreen(Modal[None]):
    BINDINGS = [Binding("escape", "close", t("Close", "关闭"))]

    def __init__(self, command: str, status: str, data: dict[str, Any]) -> None:
        super().__init__()
        self.command = command
        self.status = status
        self.data = data
        self.body = Static("")

    def compose(self) -> ComposeResult:
        title = (
            export_title(self.status, self.command)
            if self.command in _MEDIA_EXPORTS
            else f"{self.command} · {self.status}"
        )
        yield Vertical(
            Static(title, classes="panel-title"),
            self.body,
            Button(t("Close", "关闭"), classes="dialog-close"),
            classes="panel",
            id="result",
        )

    def on_mount(self) -> None:
        if self.command in _MEDIA_EXPORTS:
            lines = export_lines(self.status, self.data)
            self.body.update(Text("\n".join(_sanitize(line) for line in lines)))
            return
        ok = self.status in {"succeeded", "accepted", "approved", "planned"}
        path = self.data.get("path")
        if ok and self.data.get("mode") == "file" and isinstance(path, str):
            stored = (
                t("Stored in the session", "已存入会话")
                if self.data.get("stored") is True
                else t("Not stored", "未入库")
            )
            self.body.update(Text(t("File: ", "文件：") + _sanitize(path) + "\n" + stored))
            return
        message = error_message(data_error(self.data)) or str(
            self.data.get("message") or self.status
        )
        value = {
            "ok": ok,
            "status": self.status,
            "data": self.data,
            "error": None if ok else {"message": message},
        }
        self.body.update(Text(human_render(value, color=False)))

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.action_close()

    def action_close(self) -> None:
        self.dismiss(None)


class CommandPaletteScreen(Modal[str | None]):
    """Every registered CLI command; the form is generated from its schema."""

    BINDINGS = [
        Binding("up", "cursor_up", t("Previous", "上一个"), show=False),
        Binding("down", "cursor_down", t("Next", "下一个"), show=False),
        Binding("enter", "select", t("Open", "打开")),
        Binding("escape", "close", t("Close", "关闭")),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.names = sorted(
            name
            for name, command in COMMANDS.items()
            if command.available and name not in {"tui", "help", "schema"}
        )
        self.matches = list(self.names)
        self.table: DataTable[Any] = DataTable()
        self.filter: Input = Input(
            placeholder=t("filter commands or descriptions", "过滤命令或说明"), id="palette-filter"
        )
        self.status = Static("")

    def compose(self) -> ComposeResult:
        yield Vertical(
            Static(t("All commands", "全部命令"), classes="panel-title"),
            self.filter,
            self.table,
            self.status,
            Static(
                t(
                    "Type to filter · ↑↓ select · enter opens · esc closes",
                    "输入过滤 · ↑↓ 选择 · enter 打开 · esc 关闭",
                ),
                classes="panel-hint",
            ),
            classes="panel",
            id="palette",
        )

    def on_mount(self) -> None:
        self.table.cursor_type = "row"
        self.table.add_columns(t("Command", "命令"), t("Description", "说明"))
        self.table.can_focus = False
        self._populate()
        self.filter.focus()

    def _populate(self) -> None:
        needle = self.filter.value.strip().lower()
        self.matches = [
            name
            for name in self.names
            if (not needle or needle in name.lower() or needle in command_summary(name).lower())
        ]
        self.table.clear()
        for name in self.matches:
            self.table.add_row(_sanitize(name), _sanitize(command_summary(name)))
        if self.matches:
            self.table.move_cursor(row=0)
        self.status.update(t(f"{len(self.matches)} commands", f"{len(self.matches)} 个命令"))

    def on_input_changed(self, _: Input.Changed) -> None:
        self._populate()

    def on_input_submitted(self, _: Input.Submitted) -> None:
        self.action_select()

    def _move(self, delta: int) -> None:
        if not self.matches:
            return
        row = min(len(self.matches) - 1, max(0, self.table.cursor_row + delta))
        self.table.move_cursor(row=row)

    def action_cursor_up(self) -> None:
        self._move(-1)

    def action_cursor_down(self) -> None:
        self._move(1)

    def action_select(self) -> None:
        row = self.table.cursor_row
        if 0 <= row < len(self.matches):
            self.dismiss(self.matches[row])

    def action_close(self) -> None:
        self.dismiss(None)


def command_fields(command: str) -> tuple[list[tuple[str, str, str]], set[str]]:
    schema = discover(command)["input_schema"]
    properties = schema.get("properties") or {}
    required = set(schema.get("required") or [])
    fields = []
    for name in sorted(properties):
        spec = properties[name] if isinstance(properties[name], dict) else {}
        kind = spec.get("type")
        if kind is None and "anyOf" in spec:
            kind = next((item.get("type") for item in spec["anyOf"] if item.get("type")), None)
        default = spec.get("default", "")
        if default in {"", None} and spec.get("const") is not None:
            default = spec["const"]
        if isinstance(default, bool):
            default = "true" if default else "false"
        placeholder = str(kind or "value")
        if kind == "array":
            placeholder = t("Comma-separated values or JSON array", "逗号分隔的值或 JSON 数组")
            if "," in ((spec.get("items") or {}).get("pattern") or ""):
                placeholder = t(
                    "Semicolon-separated regions or JSON array", "分号分隔的区域或 JSON 数组"
                )
        if "enum" in spec:
            placeholder = " | ".join(str(item) for item in spec["enum"])
        fields.append((name, placeholder, str(default) if default != "" else ""))
    return fields, set(properties) - required


# Shared options the TUI can pass as run options, keyed by form field name.
_CONTROL_ATTRS = {
    "async": "async_",
    "dry_run": "dry_run",
    "wait": "wait",
    "timeout": "timeout",
}


# Commands whose `profile` field must name a profile that already exists.
_EXISTING_PROFILE_COMMANDS = {
    "providers",
    "models list",
    "models refresh",
    "models add",
    "models use",
    "profile show",
    "profile update",
    "profile set",
    "profile secret",
    "session create",
    "generate",
    "edit",
}


def _control_fields(command: str) -> list[tuple[str, str, str]]:
    """Run options this command accepts as shared options, not arguments."""
    allowed = COMMAND_CONTROLS.get(command, set())
    taken = {field[0] for field in command_fields(command)[0]}
    fields = []
    for name, attribute in _CONTROL_ATTRS.items():
        if attribute not in allowed:
            continue
        # `asset gc` reads dry_run as an argument; the schema field already asks for it.
        if name in taken and name != "timeout":
            continue
        if name == "timeout" and command in LOCAL_TIMEOUT_COMMANDS:
            continue
        fields.append((name, "seconds" if name == "timeout" else "true | false", ""))
    return fields


def _convert_controls(values: dict[str, str]) -> dict[str, Any]:
    converted: dict[str, Any] = {}
    for name, attribute in _CONTROL_ATTRS.items():
        raw = values.get(name, "").strip()
        if not raw:
            continue
        if name == "timeout":
            converted[attribute] = int(raw)
        else:
            converted[attribute] = _boolean(raw)
    return converted


def _control_options(base: SharedOptions | None, overrides: dict[str, Any]) -> SharedOptions | None:
    if not overrides:
        return base
    values = (base or SharedOptions()).model_dump()
    values.update(overrides)
    # Rebuild rather than model_copy: the CLI's shared-option rules must apply.
    return SharedOptions(**values)


def _creation_arguments(values: dict[str, str], operation: str, session: str) -> dict[str, Any]:
    """Creation arguments from a form; empty geometry fields stay unsent."""
    operation = creation_operation(
        operation, bool(values.get("inputs") or values.get("nai_primary"))
    )
    arguments: dict[str, Any] = {
        "schema_version": 1,
        "operation": operation,
        "session": session,
        "prompt": values["prompt"],
        "count": int(values.get("count", "1")),
    }
    if "inputs" in values:
        if values.get("nai_primary"):
            raise ValueError(t("Conflicting edit inputs", "编辑输入图冲突"))
        arguments["inputs"] = json.loads(values["inputs"])
    if any(key.startswith("nai_") for key in values):
        from .novelai_forms import parameters, reference

        if values.get("nai_primary"):
            arguments["inputs"] = ["artifact:" + values["nai_primary"]]
        arguments["provider_params"] = parameters(
            values, operation=operation, model=values.get("model", "")
        )
        references, options = reference(values)
        arguments["references"] = references
        arguments["reference_options"] = options
    for name in ("size", "aspect_ratio", "image_size"):
        if values.get(name):
            arguments[name] = values[name]
    if values.get("profile"):
        arguments["profile"] = values["profile"]
    if values.get("model"):
        arguments["model"] = values["model"]
    return arguments


def _needs_form(command: str) -> bool:
    """Any field at all means the user may want to fill it, even if none is required.

    Paging-only commands keep running straight away; their fields are noise."""
    fields = [field for field in command_fields(command)[0] if field[0] not in {"limit", "cursor"}]
    return bool(fields or _control_fields(command))


# Runtime lookup so the help panel follows IMAGEN_LANG even when the module was
# imported before the fixture or command selected a language.
_BINDING_TEXT = {
    "quit": ("Quit", "退出"),
    "cache": ("Cache", "缓存"),
    "providers": ("Providers", "端点"),
    "superres": ("Local models", "本地模型"),
    "model_process": ("Model processing", "模型处理"),
    "import_image": ("Import media", "导入媒体"),
    "save_artifact": ("Save image as", "图片另存为"),
    "new_session": ("New session", "新建会话"),
    "generate": ("Generate", "生成"),
    "edit": ("Edit", "编辑"),
    "delete": ("Delete session", "删除会话"),
    "delete_artifact": ("Delete image", "删除图片"),
    "fork": ("Fork session", "分支会话"),
    "export": ("Export session", "导出会话"),
    "transform": ("Process", "后处理"),
    "open_image": ("Open image", "打开图片"),
    "open_folder": ("Open folder", "打开目录"),
    "previous_artifact": ("Previous artifact", "上一张产物"),
    "next_artifact": ("Next artifact", "下一张产物"),
    "refresh": ("Refresh", "刷新"),
    "commands": ("All commands", "全部命令"),
    "more": ("More actions", "更多操作"),
    "help": ("Help", "帮助"),
    "toggle_language": ("Switch language", "切换语言"),
}


def _help_lines(rows: list[tuple[str, str]]) -> list[str]:
    """Two legend columns once the list outgrows the panel, so no key scrolls out of sight."""
    if len(rows) <= 10:
        return [f"{key}  {description}" for key, description in rows]
    half = (len(rows) + 1) // 2
    left, right = rows[:half], rows[half:]
    key_width = max(cell_len(key) for key, _ in rows)

    def entry(row: tuple[str, str]) -> str:
        key, description = row
        return f"{key:<{key_width}}  {description}"

    gutter = max(cell_len(entry(row)) for row in left) + 3
    lines = []
    for index, row in enumerate(left):
        line = entry(row)
        if index < len(right):
            line += " " * (gutter - cell_len(line)) + entry(right[index])
        lines.append(line.rstrip())
    return lines


class HelpScreen(Modal[None]):
    """Every shown binding in one panel; keeps the key bar short."""

    BINDINGS = [Binding("escape", "close", t("Close", "关闭"))]

    def __init__(self, rows: list[tuple[str, str]]) -> None:
        super().__init__()
        self.rows = rows

    def compose(self) -> ComposeResult:
        yield Vertical(
            Static(t("Keyboard shortcuts", "快捷键"), classes="panel-title"),
            *(Static(line) for line in _help_lines(self.rows)),
            Static(
                t(": opens all commands · esc closes", ": 打开全部命令 · esc 关闭"),
                classes="panel-hint",
            ),
            Button(t("Close", "关闭"), classes="dialog-close"),
            classes="panel",
            id="help",
        )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.action_close()

    def action_close(self) -> None:
        self.dismiss(None)


class ActionsScreen(Modal[str | None]):
    """The same workbench actions, reachable by mouse, Tab or arrow keys."""

    BINDINGS = [
        Binding("escape", "close", t("Close", "关闭")),
        Binding("up", "previous", "", show=False, priority=True),
        Binding("down", "next", "", show=False, priority=True),
    ]

    def __init__(self, choices: list[tuple[str, str, bool]], *, heading: str = "") -> None:
        super().__init__()
        self.choices = choices
        self.heading = heading

    def compose(self) -> ComposeResult:
        with Vertical(classes="panel file-actions" if self.heading else "panel", id="more"):
            yield Static(Text(self.heading or t("More actions", "更多操作")), classes="panel-title")
            with VerticalScroll(id="more-actions"):
                for action, label, disabled in self.choices:
                    yield Button(label, id=f"more-{action}", disabled=disabled)
            yield Button(t("Close", "关闭"), id="more-close")

    def on_mount(self) -> None:
        self.focus_next("Button")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        identity = str(event.button.id)
        self.dismiss(None if identity == "more-close" else identity.removeprefix("more-"))

    def action_previous(self) -> None:
        self.focus_previous("Button")

    def action_next(self) -> None:
        self.focus_next("Button")

    def action_close(self) -> None:
        self.dismiss(None)


class WorkbenchApp(App[None]):
    CSS = """
    $canvas: #090b10;
    $surface: #11151d;
    $surface-raised: #181e28;
    $surface-active: #222a36;
    $line: #303948;
    $ink: #f4f1ef;
    $ink-soft: #b0b7c2;
    $ink-muted: #7f8998;
    $accent: #e98cab;
    $accent-ink: #24131b;
    $success: #81c995;
    $warning: #f2c879;
    $danger: #ed8b8b;

    Screen { background: $canvas; color: $ink; }
    * {
        scrollbar-color: $line; scrollbar-background: $surface;
        scrollbar-color-hover: $accent; scrollbar-color-active: $accent;
    }
    #topbar { height: 2; background: $surface; padding: 0 2; border-bottom: solid $line; }
    #brand { width: auto; color: $accent; text-style: bold; content-align: left middle; }
    #workspace { width: 1fr; color: $ink-muted; content-align: right middle; }
    #body { height: 1fr; }
    #sidebar {
        width: 32; min-width: 24; background: $surface;
        border-right: solid $line; padding: 1 1 0 1;
    }
    #sessions { height: 1fr; background: $surface; }
    DataTable {
        background: transparent; color: $ink-soft;
        scrollbar-size-vertical: 1; scrollbar-size-horizontal: 1;
    }
    DataTable > .datatable--header {
        background: $surface-raised; color: $ink-muted; text-style: bold;
    }
    DataTable > .datatable--cursor { background: $accent; color: $accent-ink; text-style: bold; }
    DataTable > .datatable--hover { background: $surface-active; }
    #detail-pane { width: 1fr; padding: 1 2 0 2; }
    #detail { color: $ink; text-style: bold; height: 1; overflow: hidden; }
    #meta { color: $ink-muted; height: 1; overflow: hidden; }
    #preview-frame {
        height: 1fr; margin-top: 1; background: $canvas;
        border: solid $line; align: center middle; padding: 1;
    }
    #preview { width: auto; height: auto; color: $ink-soft; text-align: center; }
    #film { height: 1; overflow: hidden; color: $ink-soft; }
    # Controls stay one line tall: terminal rows belong to images, not chrome.
    # shortcut: single-line controls carry no border, so focus shows as fill
    # rather than an outline; revisit if a theme needs bordered buttons back.
    #action-bar { height: 1; margin-top: 1; }
    #action-gap { width: 1fr; height: 1; }
    #action-bar Button {
        height: 1; width: auto; min-width: 6; margin-right: 1; padding: 0 1;
        background: $surface-raised; color: $ink-soft; border: none;
    }
    #action-bar Button:hover { background: $surface-active; color: $ink; }
    #action-bar Button:focus { background: $accent; color: $accent-ink; text-style: bold; }
    #action-bar Button.-primary { background: $accent; color: $accent-ink; }
    #action-bar Button.-primary:focus { text-style: bold underline; }
    #action-bar Button:disabled { background: $surface; color: $ink-muted; }
    #action-bar #action-prev, #action-bar #action-next {
        width: 3; min-width: 3; margin-right: 0; padding: 0;
    }
    .narrow-actions #action-edit, .narrow-actions #action-model-process,
    .narrow-actions #action-transform, .narrow-actions #action-open { display: none; }
    #more, #cache { height: 85%; }
    #more { max-width: 64; }
    #more.file-actions { height: auto; max-width: 52; }
    #more.file-actions #more-actions { height: auto; margin-bottom: 1; }
    #more-actions, #cache DataTable { height: 1fr; }
    #image-export, #video-export { height: 90%; max-height: 26; }
    #export-fields { height: 1fr; }
    #export-fields Input, #export-fields Select { margin-bottom: 0; }
    #more-actions Button { width: 100%; content-align: left middle; text-align: left; }
    #cache > Static { height: auto; }
    #status { height: 1; overflow: hidden; color: $ink-muted; }
    #keybar { height: 2; background: $surface; padding: 0 1; border-top: solid $line; }
    ModalScreen { align: center middle; background: $canvas 85%; }
    .panel {
        background: $surface; border: solid $line; padding: 1 2;
        width: 80%; max-width: 96; height: auto; max-height: 94%; overflow-y: auto;
    }
    .panel-title { color: $ink; text-style: bold; padding-bottom: 1; }
    #location { max-width: 62; }
    #location-options, #location-notes { height: auto; }
    #location-options Button, #location-notes Static { width: 1fr; margin: 0 1; }
    #location-options Button { content-align: center middle; }
    #location-notes Static { text-align: center; color: $ink-soft; }
    #location .panel-hint { margin-top: 1; text-align: center; }
    #skills { width: 94%; height: 94%; max-height: 31; padding: 0 1; }
    #skills > .panel-title { height: 1; padding: 0; }
    #skills-scope-row { height: 1; }
    #skills-scope-label { width: 10; }
    #skills-scope { width: 1fr; }
    #skills-agents { height: 1fr; min-height: 2; }
    #skills-table { height: 5; }
    #skills-status { height: auto; max-height: 2; overflow-y: auto; }
    #picker { height: 78%; }
    #picker #picker-list { height: 1fr; }
    #suggestions { width: 42; height: auto; }
    #suggestions Button { width: 1fr; margin: 0; }
    #suggestions #preset-cancel { margin-top: 1; }
    .field .guide { width: auto; margin: 0 0 0 1; color: $accent; }
    .field .guide:focus { color: $accent-ink; }
    .compact #picker { height: 88%; }
    .panel-hint { color: $ink-muted; }
    .field { height: auto; }
    .field-label { width: 16; color: $ink-soft; content-align: left middle; }
    Input, Select { background: $surface-raised; color: $ink; }
    Input.-invalid, Select.-invalid { background: $danger; color: $canvas; }
    #providers, #palette, #model-picker, #superres, #local-model {
        height: 90%; overflow: hidden;
    }
    #providers DataTable, #palette DataTable, #model-picker DataTable,
    #superres DataTable, #local-model DataTable { height: 1fr; width: 1fr; }
    #model-process { width: 94%; max-width: 160; }
    #model-process > .panel-title { height: 1; padding: 0; }
    #model-process #model-list { min-width: 44; }
    .compact #model-process #model-list { min-width: 0; }
    #transform { width: 96%; max-width: 152; height: 94%; padding: 0 1; overflow: hidden; }
    #transform-modes { height: 1; margin-bottom: 1; }
    #transform-modes Button { width: auto; min-width: 9; margin-right: 1; }
    #transform-modes #transform-add { dock: right; margin: 0; }
    #transform-status { height: 1; color: $ink-soft; overflow: hidden; }
    #pipe-panel { width: 96%; max-width: 120; height: 90%; padding: 1; }
    #pipe-panel #pipe-kind { width: 16; }
    #pipe-panel #pipe-source { width: 1fr; margin: 0 1; }
    #pipe-panel #pipe-steps { height: 1fr; margin: 1 0; }
    #pipe-panel #pipe-status { height: 1; color: $ink-soft; }
    #pipe-panel Button { min-width: 6; width: auto; }
    #transform-cat-col { width: 20; height: 1fr; border-right: solid $line; }
    #transform-preset-col { width: 30; height: 1fr; margin-left: 1; }
    #transform-categories, #transform-presets { height: 1fr; width: 1fr; }
    #transform-preview-col { width: 1fr; margin-left: 2; height: 1fr; }
    #transform-intro-view {
        height: auto; max-height: 5; overflow-y: auto; color: $ink-soft;
        margin: 1 0; padding: 0 1; background: $canvas; border-left: solid $accent;
    }
    #transform-params-view { height: 4; overflow-y: auto; color: $ink-muted; margin-top: 1; }
    #param-form { max-width: 82; max-height: 88%; overflow-y: auto; }
    #param-form .field-label { width: 24; }
    #param-form .nudge { width: 4; min-width: 4; margin-left: 1; padding: 0; }
    #param-form .panel-hint { margin-top: 1; }
    #palette-filter { margin-bottom: 1; width: 1fr; }
    ChoiceForm #choice-form { background: $surface; border: solid $line; }
    EditInputs { height: auto; margin-bottom: 1; }
    EditInputs Button { width: auto; min-width: 6; margin-right: 1; }
    .compact EditInputs Button { padding: 0; }
    #edit-limit { color: $ink-soft; }
    #edit-limit.over-limit { color: $warning; }
    #edit-inputs { height: 5; }
    #edit-artifacts { height: 1fr; }
    #plan-review { height: auto; max-height: 5; color: $ink-soft; }
    #form-status { color: $ink; text-style: bold; }
    SelectCurrent, Select > SelectCurrent {
        background: transparent; color: $ink; border: none; height: 1; padding: 0 1;
    }
    SelectOverlay { background: $surface-raised; border: solid $line; color: $ink-soft; }
    SelectOverlay > .option-list--option-highlighted {
        background: $accent; color: $accent-ink; text-style: bold;
    }
    # A checklist is the multi-value twin of Select: one row per option, same palette.
    SelectionList {
        height: auto; max-height: 12; background: $surface-raised; color: $ink-soft;
        border: none; padding: 0;
        & > .option-list--option-highlighted {
            background: $accent; color: $accent-ink; text-style: bold;
        }
        # Textual draws the same glyph in both states and only recolours it, so the box is
        # filled when ticked and invisible when not; the [x]/[ ] in the label is the words.
        & > .selection-list--button {
            color: $surface-raised; background: $surface-raised;
        }
        & > .selection-list--button-selected {
            color: $accent; background: $surface-raised;
        }
        & > .selection-list--button-highlighted,
        & > .selection-list--button-selected-highlighted {
            color: $accent-ink; background: $accent;
        }
    }
    Button {
        background: $surface-raised; color: $ink-soft; border: none; height: 1;
        padding: 0 1; min-width: 8;
    }
    Button:hover { background: $surface-active; color: $ink; }
    Button:focus { background: $accent; color: $accent-ink; text-style: bold; }
    Button.-primary { background: $accent; color: $accent-ink; }
    Button.-primary:focus { text-style: bold underline; }
    Button.-error { background: $surface-raised; color: $danger; }
    Button.-error:focus { background: $danger; color: $canvas; text-style: bold; }
    Button:disabled { color: $ink-muted; background: $surface; text-style: none; }
    .field Input, .field Select { width: 1fr; }
    # Padding on Select itself swallows the click that opens its overlay; indent inside instead.
    Input, Select { height: 1; border: none; padding: 0 1; overflow: hidden; scrollbar-size: 0 0; }
    Select { padding: 0; }
    Input:focus, Select:focus { background: $surface-active; }
    .dialog-actions { height: auto; margin-top: 1; }
    .dialog-actions Button { margin-right: 1; }
    .sidebar-actions { height: 1; }
    .sidebar-actions Button { min-width: 8; width: 1fr; }
    #action-delete { width: 1fr; }
    .compact #sidebar { width: 26; min-width: 20; }
    .compact #detail-pane { padding: 1 1 0 1; }
    .compact #action-bar Button { min-width: 6; margin-right: 0; }
    .compact .panel { width: 96%; padding: 1; }
    #transform-content { height: 1fr; }
    #transform-preview-col > Static:first-child { height: 1fr; }
    .compact #transform-preview-col { width: 1fr; margin-left: 1; }
    .compact #transform-intro-view { height: 2; max-height: 2; margin: 0; }
    .compact #transform-params-view { height: 1; margin: 0; }
    .compact #transform-preview-col > Static:last-child { height: 1; overflow: hidden; }
    .compact #transform-cat-col { width: 14; }
    .compact #transform-preset-col { width: 21; }
    .compact .sidebar-actions Button { padding: 0; }
    .compact .sidebar-actions #action-providers { width: 13; }
    """
    BINDINGS = [
        Binding("q", "quit", t("Quit", "退出")),
        Binding("c", "cache", t("Cache", "缓存")),
        Binding("v", "providers", "Providers"),
        Binding("p", "providers", "Providers", show=False),
        Binding("s", "superres", t("Local models", "本地模型")),
        Binding("n", "new_session", t("New session", "新建会话")),
        Binding("g", "generate", t("Generate", "生成")),
        Binding("m", "edit", t("Edit", "编辑")),
        Binding("x", "delete", t("Delete session", "删除会话")),
        Binding("d", "delete_artifact", t("Delete image", "删除图片")),
        Binding("delete", "delete_artifact", t("Delete image", "删除图片"), show=False),
        Binding("f", "fork", t("Fork session", "分支会话")),
        Binding("e", "export", t("Export session", "导出会话")),
        Binding("u", "model_process", t("Model processing", "模型处理")),
        Binding("i", "import_image", t("Import media", "导入媒体")),
        Binding("S", "save_artifact", t("Save image as", "图片另存为")),
        Binding("t", "transform", t("Process", "后处理")),
        Binding("o", "open_image", t("Open image", "打开图片")),
        Binding("O", "open_folder", t("Open folder", "打开目录")),
        Binding("[", "previous_artifact", t("Previous artifact", "上一张产物")),
        Binding("]", "next_artifact", t("Next artifact", "下一张产物")),
        Binding("r", "refresh", t("Refresh", "刷新")),
        Binding("colon", "commands", t("All commands", "全部命令")),
        Binding("f10", "more", t("More actions", "更多操作")),
        Binding("?", "help", t("Help", "帮助")),
        Binding("l", "toggle_language", t("Switch language", "切换语言")),
    ]

    def __init__(self, deps: Deps, *, workspace_label: str = "") -> None:
        super().__init__()
        self.deps = deps
        self.workspace_label = workspace_label
        self.register_theme(
            Theme(
                name="imagen-darkroom",
                primary="#e98cab",
                secondary="#b0b7c2",
                accent="#e98cab",
                foreground="#f4f1ef",
                background="#090b10",
                surface="#11151d",
                panel="#181e28",
                success="#81c995",
                warning="#f2c879",
                error="#ed8b8b",
                dark=True,
                variables={
                    "footer-key-foreground": "#e98cab",
                    "input-cursor-background": "#e98cab",
                },
            )
        )
        self.theme = "imagen-darkroom"
        self.sessions: DataTable[Any] = DataTable(id="sessions")
        self.detail = Static(id="detail")
        self.meta = Static(id="meta")
        self.preview = Static(id="preview")
        self.film = Static(id="film")
        self.status = Static(id="status")
        self.job_progress = ProgressBar(total=None, show_eta=False, id="job-progress")
        self._job_signature: Any = None
        self.current: str | None = None
        self.film_items: list[dict[str, Any]] = []
        self.film_index = -1
        self.planning = False
        self._clipboard_images: TemporaryDirectory[str] | None = None
        self._name_width = 12
        self.meta_base = ""
        self._preview_cache: dict[tuple[str, int, int, float], str] = {}
        self._preview_request_id: int = 0

    def save_clipboard_image(self, png: bytes) -> Path:
        if self._clipboard_images is None:
            self._clipboard_images = TemporaryDirectory(prefix="imagen-paste-")
        with NamedTemporaryFile(
            dir=self._clipboard_images.name, prefix="paste-", suffix=".png", delete=False
        ) as image:
            image.write(png)
            return Path(image.name)

    def on_unmount(self) -> None:
        if self._clipboard_images is not None:
            self._clipboard_images.cleanup()
            self._clipboard_images = None

    def compose(self) -> ComposeResult:
        yield Horizontal(
            Static("IMAGEN", id="brand"),
            Static(self.workspace_label, id="workspace"),
            id="topbar",
        )
        with Horizontal(id="body"):
            with Vertical(id="sidebar"):
                yield Horizontal(
                    Button(t("New", "新建"), id="action-new"),
                    Button(t("Providers", "端点"), id="action-providers"),
                    classes="sidebar-actions",
                )
                yield self.sessions
                yield Button(t("Delete session", "删除会话"), id="action-delete", variant="error")
            with Vertical(id="detail-pane"):
                yield self.detail
                yield self.meta
                with Vertical(id="preview-frame"):
                    yield self.preview
                yield Horizontal(
                    Button(t("Generate", "生成"), id="action-generate", classes="-primary"),
                    Button(t("Edit", "编辑"), id="action-edit"),
                    Button(t("Models", "模型"), id="action-model-process"),
                    Button(t("Process", "后处理"), id="action-transform"),
                    Button(t("Open", "打开"), id="action-open"),
                    Button(t("Import", "导入"), id="action-import"),
                    Button(t("Save as", "另存"), id="action-save"),
                    Button(t("More", "更多"), id="action-more"),
                    Static(id="action-gap"),
                    Button(t("‹", "‹"), id="action-prev", tooltip=t("Previous image", "上一张")),
                    Button(t("›", "›"), id="action-next", tooltip=t("Next image", "下一张")),
                    id="action-bar",
                )
                yield self.film
                yield self.job_progress
                yield self.status
        yield Static(id="keybar")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        actions = {
            "action-new": self.action_new_session,
            "action-providers": self.action_providers,
            "action-delete": self.action_delete,
            "action-generate": self.action_generate,
            "action-edit": self.action_edit,
            "action-model-process": self.action_model_process,
            "action-transform": self.action_transform,
            "action-open": self.action_open_image,
            "action-import": self.action_import_image,
            "action-save": self.action_save_artifact,
            "action-more": self.action_more,
            "action-prev": self.action_previous_artifact,
            "action-next": self.action_next_artifact,
        }
        action = actions.get(str(event.button.id))
        if action is not None:
            action()

    def _keybar_entries(self) -> list[tuple[str, str]]:
        keys = _KEYBAR_KEYS
        if self.current is None:
            keys = [entry for entry in keys if entry[0] in _KEYBAR_EMPTY_WORKSPACE]
            keys.sort(key=lambda entry: {"i": 0, "t": 1, "u": 2}.get(entry[0], 3))
        return [(key, t(*labels)) for key, labels in [*keys, *_KEYBAR_TAIL]]

    def _render_keybar(self) -> None:
        """Re-fit the legend after a resize or a selection change."""
        width = (self.size.width or 80) - 2  # keybar padding
        self.query_one("#keybar", Static).update(_keybar(self._keybar_entries(), width))

    def action_toggle_language(self) -> None:
        from imagen_cli import i18n

        target = "en" if i18n.is_chinese() else "zh-CN"
        i18n.set_language(target)
        try:
            i18n.save_language(target)
        except OSError:
            pass
        self._add_session_columns()
        self.refresh_rows()
        self._render_keybar()
        labels = {
            "new": t("New", "新建"),
            "providers": t("Providers", "端点"),
            "delete": t("Delete session", "删除会话"),
            "generate": t("Generate", "生成"),
            "edit": t("Edit", "编辑"),
            "model-process": t("Models", "模型"),
            "transform": t("Process", "后处理"),
            "open": t("Open", "打开"),
            "import": t("Import", "导入"),
            "save": t("Save as", "另存"),
            "more": t("More", "更多"),
        }
        for identity, label in labels.items():
            self.query_one(f"#action-{identity}", Button).label = label
        self._say(t("Language: English", "语言：中文"), "info")

    def on_mount(self) -> None:
        self.title = "Imagen"
        self.sessions.focus()
        self.sessions.cursor_type = "row"
        self._add_session_columns()
        self.refresh_rows()
        self._render_keybar()
        self.job_progress.display = False
        self.set_interval(0.5, self._poll_jobs)

    def _job_progress(self, value: dict[str, Any]) -> None:
        from imagen_cli.cli.progress import label

        self.job_progress.display = value.get("stage") != "completed"
        self.job_progress.update(total=value.get("total"), progress=value.get("completed", 0))
        self._say(label(value), "info")

    def _poll_jobs(self) -> None:
        if not self.is_running or self.current is None or not self.sessions.is_attached:
            return
        turns = queries.iter_all(self.deps.repositories, "turns", session_id=self.current)
        jobs = [self.deps.repositories.get("jobs", turn["job_id"]) for turn in turns]
        jobs = [job for job in jobs if job is not None]
        signature = [(job["id"], job["state"], job.get("progress")) for job in jobs]
        outputs = queries.session_outputs(self.deps.repositories, self.current)
        fingerprints = []
        from imagen_cli.storage.safety import safe_path

        for output in outputs:
            path = safe_path(self.deps.store.root, output["managed_relpath"])
            try:
                stat = path.stat()
                fingerprint = (stat.st_size, stat.st_mtime_ns)
            except OSError:
                fingerprint = None
            fingerprints.append((output["id"], output.get("sha256"), fingerprint))
        changed = (self.current, fingerprints)
        if changed != getattr(self, "_artifact_signature", None):
            self._artifact_signature = changed
            self.show_detail()
        if signature != self._job_signature:
            self._job_signature = signature
            running = next(
                (job for job in reversed(jobs) if job["state"] in {"queued", "running"}), None
            )
            if running:
                self._job_progress(running.get("progress") or {"stage": running["state"]})
            else:
                self.job_progress.display = False

    def _add_session_columns(self) -> None:
        """Narrow fixed columns: the last header stays visible and long names truncate.

        Compact drops the turn count, which costs the most and tells the least; the table
        width is the sidebar minus its padding and scrollbar, cells pad by one per side.
        """
        compact = self.has_class("compact")
        version = max(5, cell_len(t("Version", "版本")))
        turns = max(5, cell_len(t("Turns", "轮次")))
        cells = (22 if compact else 28) - 2 * (2 if compact else 3)
        self._name_width = cells - version if compact else cells - turns - version
        self.sessions.clear(columns=True)
        if compact:
            self.sessions.add_column(t("Session", "会话"), key="name", width=self._name_width)
            self.sessions.add_column(t("Version", "版本"), key="version", width=version)
        else:
            self.sessions.add_column(t("Session", "会话"), key="name", width=self._name_width)
            self.sessions.add_column(t("Turns", "轮次"), key="turns", width=turns)
            self.sessions.add_column(t("Version", "版本"), key="version", width=version)

    def _say(self, message: str, tone: str = "muted") -> None:
        self.status.update(Text(message, style=_TONES[tone]))

    def refresh_rows(self) -> None:
        self.sessions.clear()
        sessions = self._session_rows()
        compact = self.has_class("compact")
        for row in sessions:
            turns = len(queries.iter_all(self.deps.repositories, "turns", session_id=row["id"]))
            self.sessions.add_row(
                _ellipsize(_sanitize(row["name"]), self._name_width),
                *([str(row["version"])] if compact else [str(turns), str(row["version"])]),
                key=row["id"],
            )
        identities = [str(row["id"]) for row in sessions]
        if self.current not in identities:
            self.current = identities[0] if identities else None
        if not identities:
            self._preview_request_id += 1
            self._sync_actions()
            self.detail.update(t("No sessions yet", "尚无会话"))
            self.meta.update("")
            self.film_items = []
            self.film_index = -1
            self.film.update("")
            # One instruction, in the panel that has room for it; the status line stays for results.
            self.preview.update(
                Text(
                    t(
                        "i  Process a file\n\nn  New session  ·  v  Providers",
                        "i  直接处理本机文件\n\nn  新建会话  ·  v  选择端点与模型",
                    ),
                    justify="center",
                )
            )
            self._say("")
            self._render_keybar()
            return
        self.sessions.move_cursor(row=identities.index(str(self.current)))
        self.show_detail()
        self._render_keybar()

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        # Repopulating the table queues highlights for old positions; only the live cursor counts.
        if (
            self.sessions.row_count == 0
            or event.row_key
            != self.sessions.coordinate_to_cell_key(self.sessions.cursor_coordinate).row_key
        ):
            return
        identity = str(event.row_key.value)
        if identity != self.current:
            self.current = identity
            self._say("")
        self.show_detail()

    def on_resize(self, event: events.Resize) -> None:
        self.set_class(event.size.width < 140, "narrow-actions")
        compact = event.size.width < 110
        if compact != self.has_class("compact"):
            # The column set changes with the sidebar width, so the rows are rebuilt too.
            self.set_class(compact, "compact")
            self._add_session_columns()
            self.refresh_rows()
        for screen in self.screen_stack:
            screen.set_class(compact, "compact")
        self._render_keybar()
        self.show_detail()

    def _sync_actions(self) -> None:
        self.query_one("#action-edit", Button).disabled = (
            self.current is None or self.deps.execute is None
        )
        for identity in ("open", "save"):
            self.query_one(f"#action-{identity}", Button).disabled = not self.film_items
        self.query_one("#action-model-process", Button).disabled = (
            not self.film_items and self.deps.execute is None
        )
        # Import stays available with no session: the default opens in place.
        self.query_one("#action-import", Button).disabled = False
        self.query_one("#action-prev", Button).disabled = self.film_index <= 0
        self.query_one("#action-next", Button).disabled = (
            self.film_index < 0 or self.film_index >= len(self.film_items) - 1
        )
        self.query_one("#action-delete", Button).disabled = self.current is None

    def _artifact_item(
        self,
        identity: str,
        turn: dict[str, Any] | None,
    ) -> dict[str, Any] | None:
        artifact = self.deps.repositories.get("artifacts", identity)
        path = self.deps.store.get(identity)
        if artifact is None or path is None:
            return None
        source = turn or {}
        return {
            "id": identity,
            "path": path,
            "state": str(source.get("creation_state") or ""),
            "operation": str(source.get("operation") or ""),
            "width": artifact.get("width"),
            "height": artifact.get("height"),
        }

    def _load_artifacts(self, session: str | None = None) -> list[dict[str, Any]]:
        """One entry per available output, including historical local processing."""
        session_id = session or self.current
        if session_id is None:
            return []
        items = []
        for artifact in queries.session_outputs(self.deps.repositories, session_id):
            try:
                path = self.deps.store.get(artifact["id"])
            except (OSError, ValueError):
                continue
            if path is not None:
                items.append({**artifact, "path": path})
        return items

    def _current_artifact(self) -> tuple[str, Path] | None:
        items = self.film_items or self._load_artifacts()
        if not items:
            return None
        index = self.film_index if 0 <= self.film_index < len(items) else len(items) - 1
        return str(items[index]["id"]), cast(Path, items[index]["path"])

    def _select_artifact(self, index: int) -> None:
        if not self.film_items:
            return
        self.film_index = max(0, min(len(self.film_items) - 1, index))
        self._render_film()
        self._render_preview()

    def action_previous_artifact(self) -> None:
        self._select_artifact(
            (self.film_index if self.film_index >= 0 else len(self.film_items)) - 1
        )

    def action_next_artifact(self) -> None:
        self._select_artifact(
            (self.film_index if self.film_index >= 0 else len(self.film_items) - 1) + 1
        )

    def _render_film(self) -> None:
        self._sync_actions()
        if not self.film_items:
            self.film.update("")
            return
        # Keep a window around the selection so a long session stays one line.
        width = self.film.size.width or 0
        limit = max(3, min(9, (width - 14) // 5)) if width else 9
        start = max(0, min(len(self.film_items) - limit, self.film_index - limit // 2))
        window = self.film_items[start : start + limit]
        text = Text()
        text.append(t("Artifacts ", "产物 "), style="#b0b7c2")
        text.append(f"{self.film_index + 1}/{len(self.film_items)}  ", style="#b0b7c2")
        if start:
            text.append("… ", style="#7f8998")
        for offset, item in enumerate(window):
            index = start + offset
            if index == self.film_index:
                style = "bold #24131b on #e98cab"
            elif item["state"] == "failed":
                style = "#ed8b8b"
            elif item["state"] in {"queued", "dispatching", "running"}:
                style = "#f2c879"
            else:
                style = "#b0b7c2"
            if offset:
                text.append(" ")
            text.append(f" {index + 1:02d} ", style=style)
        if start + limit < len(self.film_items):
            text.append(" …", style="#7f8998")
        self.film.update(text)

    def _render_preview(self) -> None:
        self._preview_request_id += 1
        if not self.film_items or not 0 <= self.film_index < len(self.film_items):
            self.preview.update(
                Text(
                    t(
                        "No artifacts yet\n\ng  Generate  ·  m  Edit a file",
                        "尚无产物\n\ng  生成  ·  m  编辑本机图片",
                    ),
                    justify="center",
                )
            )
            return
        item = self.film_items[self.film_index]
        path = cast(Path, item["path"])
        artifact = self.deps.repositories.get("artifacts", str(item["id"]))
        if artifact is None:
            self.preview.update(Text(t("Artifact unavailable", "产物不可用"), justify="center"))
            return
        width, height = artifact.get("width"), artifact.get("height")
        size = f"{width}×{height}" if width and height else ""
        self.meta.update(" · ".join(part for part in (self.meta_base, size) if part))
        if str(artifact.get("media_type") or "").startswith("video/"):
            self.preview.update(
                Text(
                    t(
                        "Video artifact\n\nPress o to open it with the system player",
                        "视频产物\n\n按 o 用系统播放器打开",
                    ),
                    justify="center",
                )
            )
            return
        if not preview.supported():
            self.preview.update(preview.describe(artifact, path))
            return

        frame = self.query_one("#preview-frame")
        cols = max(1, frame.content_size.width)
        rows = max(1, frame.content_size.height)
        try:
            mtime = path.stat().st_mtime
        except OSError:
            mtime = 0.0

        cache_key = (str(path), cols, rows, mtime)
        if cache_key in self._preview_cache:
            self.preview.update(Text.from_ansi(self._preview_cache[cache_key]))
            return

        req_id = self._preview_request_id
        # 轻量占位符，UI 立即响应
        self.preview.update(
            Text(
                t(f"\n\nLoading image preview…\n{size}", f"\n\n正在加载图像预览…\n{size}"),
                justify="center",
            )
        )
        self._load_preview_async(req_id, path, cols, rows, mtime)

    @work(thread=True, group="preview_render", exclusive=True)
    def _load_preview_async(
        self, req_id: int, path: Path, cols: int, rows: int, mtime: float
    ) -> None:
        try:
            ansi_str = preview.ansi_blocks(path, cols=cols, rows=rows)
        except Exception:
            self.call_from_thread(self._on_preview_failed, req_id, str(path))
            return
        self.call_from_thread(self._on_preview_loaded, req_id, ansi_str, path, cols, rows, mtime)

    def _on_preview_failed(self, req_id: int, path: str) -> None:
        if req_id == self._preview_request_id:
            self.preview.update(Text(t("Preview unavailable", "预览不可用") + "\n" + path))

    def _on_preview_loaded(
        self, req_id: int, ansi_str: str, path: Path, cols: int, rows: int, mtime: float
    ) -> None:
        if req_id != self._preview_request_id:
            return
        cache_key = (str(path), cols, rows, mtime)
        if len(self._preview_cache) > 128:
            self._preview_cache.clear()
        self._preview_cache[cache_key] = ansi_str
        self.preview.update(Text.from_ansi(ansi_str))

    def show_detail(self) -> None:
        if self.current is None:
            return
        row = self.deps.repositories.get("sessions", self.current)
        if row is None:
            return
        self.detail.update(
            t(
                f"{_sanitize(row['name'])} · version {row['version']}",
                f"{_sanitize(row['name'])} · 版本 {row['version']}",
            )
        )
        profile, model = self._creation_defaults(row)
        model = model.rsplit("/", 1)[-1]
        # The endpoint reads as a name; its id is 36 cells of noise on a one-line summary.
        stored = self.deps.repositories.get("profiles", profile) if profile else None
        self.meta_base = " · ".join(
            part for part in (str((stored or {}).get("name") or profile), model) if part
        ) or t("No endpoint or model selected yet", "尚未选择端点与模型")
        self.meta.update(self.meta_base)
        previous = (
            str(self.film_items[self.film_index]["id"])
            if 0 <= self.film_index < len(self.film_items)
            else None
        )
        items = self._load_artifacts()
        identities = [str(item["id"]) for item in items]
        self.film_items = items
        if not items:
            self.film_index = -1
        elif previous in identities:
            self.film_index = identities.index(previous)
        else:
            self.film_index = len(items) - 1
        self._render_film()
        self._render_preview()

    def _push_plan(
        self,
        status: str,
        data: dict[str, Any],
        label: str | None = None,
        timeout: int | None = None,
    ) -> None:
        label = label or t("Generate", "生成")
        plan = data.get("plan") or {}
        if status not in {"approval_required", "planned"} or not plan.get("id"):
            tone = "ok" if status in {"succeeded", "accepted"} else "error"
            reason = error_message(data_error(data))
            self._say(
                t(f"{label} result: {status}", f"{label}结果：{status}")
                + (f" · {reason}" if reason else ""),
                tone,
            )
            return

        def finished(outcome: str | None) -> None:
            if outcome:
                self.refresh_rows()
                self.show_detail()
                self._select_artifact(len(self.film_items) - 1)
                if outcome == "partial_success":
                    self._say(
                        t(
                            "partial_success · some outputs failed",
                            "partial_success · 部分产物失败",
                        ),
                        "info",
                    )
                    return
                self._say(
                    t("Execution finished · latest artifacts loaded", "执行完成 · 已载入最新产物"),
                    "ok",
                )

        self._say(
            t("Preview ready", "预览完成")
            if status == "planned"
            else t("Plan ready", "计划已生成"),
            "info",
        )
        self.push_screen(PlanScreen(self.deps, plan, timeout), finished)

    def action_more(self) -> None:
        no_image = self._current_artifact() is None
        no_session = self.current is None
        rows = [
            ("edit", t("Edit image", "编辑图片"), "m", no_session or self.deps.execute is None),
            (
                "model_process",
                t("Model processing", "模型处理"),
                "u",
                no_image and self.deps.execute is None,
            ),
            (
                "model_process_file",
                t("Process external file", "处理外部文件"),
                "",
                self.deps.execute is None,
            ),
            ("transform", t("Process", "后处理"), "t", False),
            (
                "image_export",
                t("Export image / batch", "导出图片 / 批量"),
                "",
                self.deps.execute is None,
            ),
            (
                "video_export",
                t("Export video / GIF", "导出视频 / GIF"),
                "",
                self.deps.execute is None,
            ),
            ("open_image", t("Open image", "打开图片"), "o", no_image),
            ("image_batch", t("Batch processing", "批量后处理"), "", self.deps.execute is None),
            ("synthid", t("SynthID report", "SynthID 核验报告"), "", self.deps.execute is None),
            ("open_folder", t("Open folder", "打开目录"), "O", no_image),
            ("delete_artifact", t("Delete image", "删除图片"), "d", no_image),
            ("fork", t("Fork session", "分支会话"), "f", no_image),
            ("export", t("Export session", "导出会话"), "e", no_session),
            ("cache", t("Reclaim space", "清理缓存"), "c", False),
            ("providers", t("Providers", "端点"), "v", False),
            ("superres", t("Local models", "本地模型"), "s", False),
            ("skills", t("Agent skills", "Agent 技能"), "", False),
            ("commands", t("All commands", "全部命令"), ":", False),
            ("help", t("Keyboard shortcuts", "快捷键"), "?", False),
            ("toggle_language", t("Switch language", "切换语言"), "l", False),
            ("refresh", t("Refresh", "刷新"), "r", False),
            ("quit", t("Quit", "退出"), "q", False),
        ]
        choices = [
            (action, f"{label}  ·  {key}" if key else label, disabled)
            for action, label, key, disabled in rows
        ]

        def selected(action: str | None) -> None:
            if action is not None and any(row[0] == action and not row[2] for row in choices):
                getattr(self, f"action_{action}")()

        self.push_screen(ActionsScreen(choices), selected)

    def action_skills(self) -> None:
        self.push_screen(SkillsScreen(self.deps), lambda _done: None)

    def action_image_batch(self) -> None:
        self._open_command_form("image batch")

    def action_synthid(self) -> None:
        self._choose_input("watermark synthid")

    def action_image_export(self) -> None:
        self._choose_input("image export")

    def action_video_export(self) -> None:
        self._choose_input("video export")

    def _choose_input(self, command: str) -> None:
        session = self.current
        video = command == "video export" or command.startswith("watermark video ")
        items = [
            item
            for item in self._load_artifacts(session)
            if command == "watermark synthid"
            or str(item.get("media_type", "")).startswith("video/") == video
        ]
        current = self._current_artifact()
        selected = next((item for item in items if current and item["id"] == current[0]), None)

        def chosen(library: bool | None) -> None:
            if library is None:
                return
            source = {"artifact": str((selected or items[-1])["id"])} if library else {"file": ""}
            if command == "compare":
                self._open_command_form(command, source, routed=True)
                return
            if command in {"watermark metadata", "watermark video metadata"}:

                def metadata(action: str | None) -> None:
                    if action == "inspect":
                        self._open_command_form(command, {**source, "remove": "false"}, routed=True)
                    elif action == "remove":
                        self._choose_output(command, {**source, "remove": "true"}, session)

                self.push_screen(
                    ActionsScreen(
                        [
                            ("inspect", t("Inspect only", "只读检查"), False),
                            ("remove", t("Remove from a copy", "从副本移除"), False),
                        ],
                        heading=t("Metadata", "元数据"),
                    ),
                    metadata,
                )
                return
            if command in {
                "watermark identify",
                "watermark classify",
                "watermark video identify",
                "watermark synthid",
            }:
                self._open_command_form(command, source, routed=True)
                return
            self._choose_output(command, source, session)

        self.push_screen(
            LocationScreen(
                t("Choose input", "选择输入来源"),
                output=False,
                unavailable="" if items else t("No matching media", "暂无匹配的产物"),
            ),
            chosen,
        )

    def _choose_output(self, command: str, source: dict[str, str], session: str | None) -> None:
        def chosen(library: bool | None) -> None:
            if library is None:
                return
            initial = dict(source)
            if library and session:
                initial.update(store="true", session=session)
            self._open_command_form(command, initial, routed=True)

        self.push_screen(
            LocationScreen(
                t("Save result to", "选择输出位置"),
                output=True,
                unavailable="" if session else t("Open a session first", "请先打开会话"),
            ),
            chosen,
        )

    def action_commands(self) -> None:
        def chosen(command: str | None) -> None:
            if (
                command
                and command.startswith("watermark ")
                and "artifact" in discover(command)["input_schema"]["properties"]
            ):
                self._choose_input(command)
            elif command in {
                "image export",
                "video export",
                "transform",
                "superres run",
                "matting run",
                "sheet",
                "compare",
            }:
                self._choose_input(command)
            elif command is not None:
                self._open_command(command)

        self.push_screen(CommandPaletteScreen(), chosen)

    def _open_command(self, command: str) -> None:
        if command in {"generate", "edit"}:
            self._compose_image(command)
            return
        if command == "skills" or command.startswith("skills "):
            self.action_skills()
            return
        if self.deps.execute is None:
            self._say(t("Executor unavailable", "执行器不可用"), "error")
            return
        if command == "worker start":

            def confirmed(answer: bool | None) -> None:
                if answer is True:
                    self._open_command_form(command)

            self.push_screen(
                ConfirmScreen(
                    t(
                        "Start the worker? It consumes queued async jobs and can spend money.",
                        "启动 worker？它会消费已排队的异步任务，可能产生费用。",
                    )
                ),
                confirmed,
            )
            return
        self._open_command_form(command)

    def _open_command_form(
        self, command: str, initial: dict[str, str] | None = None, *, routed: bool = False
    ) -> None:
        fields, optional = command_fields(command)
        if command in _MEDIA_EXPORTS:
            fields = [field for field in fields if field[0] not in {"session", "store"}]
        fixed: dict[str, str] = {}
        if routed and initial:
            if initial.get("store"):
                fixed = {"store": "true", "session": initial["session"]}
            omit = {"store", "session"}
            if "remove" in initial:
                omit.add("remove")
                if initial["remove"] == "true":
                    fixed["remove"] = "true"
                else:
                    omit.add("to")
            if "store" in fixed:
                omit.add("to")
            if command not in _MEDIA_EXPORTS:
                omit.add("artifact" if "file" in initial else "file")
                optional.discard("file" if "file" in initial else "artifact")
                if "file" in initial or (
                    "store" not in fixed
                    and "to" not in omit
                    and any(k == "to" for k, _, _ in fields)
                ):
                    omit.update({"remote", "remote_gpu", "accept_remote", "max_seconds"})
                if command == "compare":
                    omit.update(
                        ("first", "second") if "file" in initial else ("file", "second_file")
                    )
                    optional.difference_update({"first", "second", "file", "second_file"})
                if command == "sheet":
                    omit.add("artifacts" if "file" in initial else "files")
                    optional.discard("files" if "file" in initial else "artifacts")
                if "store" not in fixed:
                    optional.discard("to")
            fields = [field for field in fields if field[0] not in omit]
        if initial:
            fields = [(key, hint, initial.get(key, value)) for key, hint, value in fields]
        controls = _control_fields(command)
        control_names = {name for name, _, _ in controls}
        fields = [field for field in fields if field[0] not in control_names] + controls
        optional |= control_names
        if not _needs_form(command):
            self._run_command(command, {})
            return

        def done(values: dict[str, str] | None) -> None:
            if values is None:
                return
            values = {**values, **fixed}
            if values.get("remote") and "artifact" in values:
                # Remote jobs publish to the selected session, never a local file.
                values.pop("store", None)
            try:
                arguments = _convert_arguments(
                    command,
                    {key: value for key, value in values.items() if key not in control_names},
                )
                options = _control_options(
                    self.deps.options,
                    _convert_controls(
                        {key: value for key, value in values.items() if key in control_names}
                    ),
                )
            except (ValueError, TypeError) as error:
                self._say(t("Parameter error: ", "参数错误：") + _sanitize(error), "error")
                return
            if command == "batch submit":
                count = len(arguments["requests"])
                requests = f"{count} request" if count == 1 else f"{count} requests"

                def confirmed(answer: bool | None) -> None:
                    if answer is True:
                        self._run_command(
                            command, arguments, _control_options(options, {"yes": True})
                        )

                self.push_screen(
                    ConfirmScreen(
                        t(
                            f"Submit batch of {requests}?\n"
                            "This dispatches requests and may incur provider charges.",
                            f"提交包含 {count} 个请求的批次？\n这会派发请求，供应商可能收费。",
                        )
                    ),
                    confirmed,
                )
                return
            if arguments.get("remote") and arguments.get("pipeline"):
                from imagen_cli.application import remote_service
                from imagen_cli.application.gpu import qwen_warning

                endpoint = remote_service.remotes().get(arguments["remote"], {})
                artifact = self.deps.repositories.get("artifacts", arguments["artifact"]) or {}
                warning = qwen_warning(
                    arguments["pipeline"],
                    endpoint.get("gpu_vram_mb"),
                    pixels=(artifact.get("width") or 0) * (artifact.get("height") or 0),
                    tile=arguments.get("tile") is True,
                    cpu_offload=arguments.get("cpu_offload") is True,
                )
                if warning:
                    self.notify(warning, title=t("Memory advisory", "内存提示"), severity="warning")
                    self.call_after_refresh(self._run_command, command, arguments, options)
                    return
            self._run_command(command, arguments, options)

        choices: dict[str, list[tuple[str, str]]] = {}
        for name, spec in discover(command)["input_schema"].get("properties", {}).items():
            if "enum" in spec:
                choices[name] = [(str(value), str(value)) for value in spec["enum"]]
            elif spec.get("type") == "boolean" or isinstance(spec.get("const"), bool):
                choices[name] = [("true", "true"), ("false", "false")]
        for name in control_names - {"timeout"}:
            choices[name] = [("true", "true"), ("false", "false")]
        names = {name for name, _, _ in fields}
        choices, multiple, custom = self._command_choices(command, choices, names)
        if command == "watermark synthid":
            title_hint = t("Manual observation", "人工记录")
            choices["observation"] = [
                (t("Not checked", "未核验"), "unchecked"),
                (t("Detected", "检出"), "detected"),
                (t("Not detected", "未检出"), "not_detected"),
                (t("Inconclusive", "不确定"), "inconclusive"),
            ]
        if routed and "artifact" in names:
            video = command == "video export" or command.startswith("watermark video ")
            allowed = {
                item["id"]
                for item in self._load_artifacts()
                if command == "watermark synthid"
                or str(item.get("media_type", "")).startswith("video/") == video
            }
            choices["artifact"] = [
                pair for pair in choices.get("artifact", []) if pair[1] in allowed
            ]
            custom.discard("artifact")
        title = t(f"Command {command}", f"命令 {command}")
        if command == "image batch":
            title = t(
                "Batch · choose one operation, preset or JSON file",
                "批量后处理 · 操作、预设、流水线三选一",
            )
            order = ["directory", "to", "recursive", "preset", "op", "pipeline"]
            fields.sort(key=lambda f: order.index(f[0]))
        if command == "watermark synthid":
            title = f"SynthID · {title_hint} · " + t("No upload", "不上传")
        if routed and ("store" in fixed or "to" in names):
            title += "  →  " + (t("Library", "库") if "store" in fixed else t("Local", "本机"))
        if routed and ("artifacts" in names or command == "compare" and "first" in names):
            images = {
                row["id"]
                for row in self._load_artifacts()
                if not str(row.get("media_type", "")).startswith("video/")
            }
            pairs = [pair for pair in self._artifact_choices() if pair[1] in images]
            if command == "compare":
                choices["first"] = choices["second"] = pairs
            else:
                choices["artifacts"] = pairs
                multiple["artifacts"] = [pair[1] for pair in pairs]
        if command == "sheet" and not routed:
            self.push_screen(
                SheetForm(
                    title,
                    fields,
                    choices=choices,
                    multiple=multiple,
                    custom=custom,
                    artifacts_for=self._sheet_artifacts,
                    optional=optional,
                ),
                done,
            )
            return
        if command == "models use":
            # A model id belongs to one profile, so the list follows the profile field.
            choices["id"] = []
            custom.add("id")
            self.push_screen(
                ModelUseForm(
                    title,
                    fields,
                    choices=choices,
                    custom=custom,
                    models=self._declared_models(),
                    optional=optional,
                ),
                done,
            )
            return

        def validate_values(values: dict[str, str]) -> None:
            from jsonschema import ValidationError, validate

            from imagen_cli.cli.usage import describe_validation

            arguments = _convert_arguments(
                command,
                {
                    key: value
                    for key, value in {**values, **fixed}.items()
                    if key not in control_names
                },
            )
            from imagen_cli.cli.usage import describe_pydantic

            if arguments.get("remote") and "artifact" in arguments:
                arguments.pop("store", None)

            try:
                converted = _convert_controls(
                    {key: value for key, value in values.items() if key in control_names}
                )
                _control_options(self.deps.options, converted)
                if converted.get("timeout") == 0 and command not in LOCAL_TIMEOUT_COMMANDS:
                    raise ValueError(t("timeout must be positive", "timeout 必须为正数"))
            except ValueError as error:
                described = describe_pydantic(error)
                raise ValueError(str(described or error)) from error
            try:
                validate(arguments, discover(command)["input_schema"])
            except ValidationError as error:
                raise ValueError(describe_validation(error)) from error

        if command in _MEDIA_EXPORTS:
            video = command == "video export"
            if video and not routed:
                custom.discard("artifact")
                choices.pop("artifact", None)
            current = None if video or routed else self._current_artifact()
            if current and current[0] in {key for _, key in choices.get("artifact", [])}:
                fields = [
                    (key, hint, current[0] if key == "artifact" else value)
                    for key, hint, value in fields
                ]
            export_form = VideoExportForm if video else ImageExportForm
            self.push_screen(
                export_form(
                    t("Export video / GIF", "导出视频 / GIF")
                    if video
                    else t("Export image / batch", "导出图片 / 批量"),
                    fields,
                    routed=routed,
                    library="store" in fixed,
                    choices=choices,
                    custom=custom,
                    optional=optional,
                    validate_values=validate_values,
                ),
                done,
            )
            return
        if "remote_gpu" in names or command == "deploy update":
            self.push_screen(
                GPUForm(
                    title,
                    fields,
                    command=command,
                    choices=choices,
                    custom=custom,
                    optional=optional,
                    validate_values=validate_values,
                ),
                done,
            )
            return
        self.push_screen(
            ChoiceForm(
                title,
                fields,
                command=command,
                choices=choices,
                multiple=multiple,
                custom=custom,
                optional=optional,
                validate_values=validate_values,
                submit_label=t("Run", "执行"),
            ),
            done,
        )

    def _declared_models(self) -> dict[str, list[str]]:
        """Declared ids per profile: one source for the endpoint panel and the palette."""
        return {
            str(row["id"]): [
                str(model["model_id"])
                for model in queries.iter_all(
                    self.deps.repositories, "provider_models", profile_id=str(row["id"])
                )
            ]
            for row in queries.iter_all(self.deps.repositories, "profiles")
        }

    def _sheet_artifacts(self, session: str) -> list[tuple[str, str]]:
        """One session's outputs; the current session stands in while the field is empty."""
        return self._artifact_choices(session or None)

    def _session_rows(self) -> list[dict[str, Any]]:
        return [
            row
            for row in queries.iter_all(self.deps.repositories, "sessions")
            if row.get("deleted_at") is None
        ]

    def _session_choices(self) -> list[tuple[str, str]]:
        """Names the user recognises, ids the CLI resolves."""
        return [
            (f"{_sanitize(row['name'])} ({row['id']})", str(row["id"]))
            for row in self._session_rows()
        ]

    def _artifact_choices(
        self, session: str | None = None, *, images_only: bool = False
    ) -> list[tuple[str, str]]:
        """One session's outputs, numbered the way the film strip numbers them."""
        choices = []
        for index, item in enumerate(self._load_artifacts(session)):
            if images_only and str(item.get("media_type", "")).startswith("video/"):
                continue
            width, height = item["width"], item["height"]
            label = " ".join(
                part
                for part in (
                    f"{index + 1:02d}.",
                    _sanitize(item["id"]),
                    f"{width}×{height}" if width and height else "",
                    _sanitize(item["operation"]),
                )
                if part
            )
            choices.append((label, str(item["id"])))
        return choices

    def _command_choices(
        self,
        command: str,
        choices: dict[str, list[tuple[str, str]]],
        names: set[str],
    ) -> tuple[dict[str, list[tuple[str, str]]], dict[str, list[str]], set[str]]:
        """Candidates the CLI offers for this command, so both ends pick from one list.

        Commands that create an id (`profile add`) keep a free text field: nothing to pick.
        """
        multiple: dict[str, list[str]] = {}
        custom: set[str] = set()
        for name, candidates in (
            ("session", self._session_choices),
            ("artifact", self._artifact_choices),
        ):
            if name in names and command != "remote colab":
                known = candidates()
                if known:  # an empty list would leave nothing to pick and nothing to type
                    choices[name] = known
                    custom.add(name)
        if command in {"superres fetch", "superres benchmark", "superres run"}:
            choices["model"] = superres.fetch_choices()
        if command in {"matting fetch", "matting run"}:
            choices["model"] = matting.fetch_choices()
            if command == "matting run":
                custom.add("model")
        if command in {"remote status", "remote inspect", "remote remove"}:
            from imagen_cli.application import remote_service

            endpoints = remote_service.remotes()
            if endpoints:
                choices["name"] = [(name, name) for name in sorted(endpoints)]
                custom.add("name")
        if command in {"transform", "image batch"}:
            # Same two lists `imagen ops` prints; parameters are appended by hand.
            from imagen_cli.application.operator_catalog import browse_entries

            choices["op"] = [(name, name) for name in sorted(media_ops.OPS)]
            choices["preset"] = [
                (entry["name"], entry["key"].split(" (", 1)[0]) for entry in browse_entries()
            ]
            custom |= {"op", "preset"}
        if command == "sheet":
            # SheetForm fills this list from the session, even when initially empty.
            choices["artifacts"] = []
            multiple["artifacts"] = []
        if command in _EXISTING_PROFILE_COMMANDS:
            if command == "profile set":
                custom.add("profile")
            choices["profile"] = [
                (
                    f"{row.get('name') or row['id']} · {row.get('provider', '')} ({row['id']})",
                    str(row["id"]),
                )
                for row in queries.iter_all(self.deps.repositories, "profiles")
            ]
        return choices, multiple, custom

    def _run_command(
        self,
        command: str,
        arguments: dict[str, Any],
        options: SharedOptions | None = None,
    ) -> None:
        if self.deps.execute is None:
            self._say(t("Executor unavailable", "执行器不可用"), "error")
            return
        self._say(t(f"Running {command}…", f"执行 {command}…"), "info")
        self._run_command_worker(command, arguments, options, language())

    @work(thread=True, group="command", exclusive=True)
    def _run_command_worker(
        self,
        command: str,
        arguments: dict[str, Any],
        options: SharedOptions | None = None,
        locale: str | None = None,
    ) -> None:
        # The thread pool doesn't inherit the language selected by the workbench.
        token = set_language(locale) if locale else None
        try:

            def progress(value: dict[str, Any]) -> None:
                self.call_from_thread(self._job_progress, value)

            try:
                status, data = _executor(self.deps, options, progress)(command, arguments)
            except Exception as error:  # noqa: BLE001 - surfaced in the panel
                self.call_from_thread(self._command_failed, command, _sanitize(error))
                return
            self.call_from_thread(
                self._command_done, command, status, data, options.timeout if options else None
            )
        finally:
            if token is not None:
                reset_language(token)

    def _command_failed(self, command: str, message: str) -> None:
        if command in _MEDIA_EXPORTS:
            self._say(export_title("failed", command), "error")
        self.push_screen(ResultScreen(command, "failed", {"message": message}))

    def _command_done(
        self,
        command: str,
        status: str,
        data: dict[str, Any],
        timeout: int | None = None,
    ) -> None:
        plan = data.get("plan") or {}
        if plan.get("id") and status in {"approval_required", "planned"}:
            self._push_plan(status, data, t("Command", "命令"), timeout)
            return
        if status == "approval_required" and plan:
            self._say(
                t(
                    "Review the plan, then rerun with accept=true to execute.",
                    "查看计划后，将 accept 设为 true 重新运行以执行。",
                ),
                "info",
            )
        reason = error_message(data_error(data))
        tone = "ok" if status in {"succeeded", "accepted", "approved", "planned"} else "error"
        if status == "partial_success":
            tone = "info"
        title = (
            export_title(status, command) if command in _MEDIA_EXPORTS else f"{command} · {status}"
        )
        self._say(title + (f" · {reason}" if reason else ""), tone)
        self.push_screen(ResultScreen(command, status, data))
        if (
            data.get("stored")
            or command.startswith(("session ", "profile ", "plan "))
            or command
            in {
                "transform",
                "superres run",
                "sheet",
                "job wait",
                "job get",
                "job reconcile",
            }
        ):
            self.refresh_rows()
            self.show_detail()

    def _creation_form(
        self,
        title: str,
        fields: list[tuple[str, str, str]],
        *,
        optional: set[str],
        operation: str = "generate",
    ) -> CreationForm:
        profiles = queries.iter_all(self.deps.repositories, "profiles")
        models = self._declared_models()
        artifacts = self._artifact_choices(images_only=True)
        inputs: list[str] | None = [] if any(name == "prompt" for name, _, _ in fields) else None
        if operation == "edit":
            selected = self._current_artifact()
            inputs = (
                ["artifact:" + selected[0]]
                if selected and any(value == selected[0] for _, value in artifacts)
                else []
            )

        def fetch_models(identity: str) -> list[str]:
            from functools import partial

            from imagen_cli.application.model_catalog_service import fetch
            from imagen_cli.execution.configured import resolve_credential

            profile = next(row for row in profiles if row["id"] == identity)
            catalog = fetch(
                profile,
                send_credential=True,
                resolve_credential=partial(
                    resolve_credential,
                    private_store=self.deps.private_store,
                ),
            )
            return [str(row["model_id"]) for row in catalog["models"]]

        # Resolve private references on the UI thread; the worker only performs HTTP.
        profiles = [
            self.deps.repositories.get("profiles", row["id"], include_private=True) or row
            for row in profiles
        ]
        return CreationForm(
            title,
            fields,
            profiles=profiles,
            operation=operation,
            models=models,
            optional=optional,
            fetch_models=fetch_models,
            add_profile=self.action_providers,
            artifacts=artifacts,
            edit_inputs=inputs,
            vibe_action=lambda action: self._open_command("vibe " + action),
        )

    def action_new_session(self) -> None:
        if self.deps.create_session is None:
            return

        def done(values: dict[str, str] | None) -> None:
            if not values or self.deps.create_session is None:
                return
            try:
                row = self.deps.create_session(
                    values["name"],
                    values.get("intent", ""),
                    values.get("profile"),
                    values.get("model"),
                )
            except sqlite3.IntegrityError:
                self._say(
                    t(
                        f"Session name already exists: {values['name']}",
                        f"会话名已存在：{values['name']}",
                    ),
                    "error",
                )
                return
            except Exception as error:  # noqa: BLE001 - surfaced in the panel
                self._say(t("Create failed: ", "新建失败：") + _sanitize(error), "error")
                return
            self.current = str(row["id"])
            self.refresh_rows()
            self.show_detail()

        self.push_screen(
            self._creation_form(
                t("New session", "新建会话"),
                [
                    ("name", t("session name", "会话名"), ""),
                    ("intent", t("intent (optional)", "意图（可留空）"), ""),
                    ("profile", t("profile (optional)", "配置（可留空）"), ""),
                    ("model", t("model (optional)", "模型（可留空）"), ""),
                ],
                optional={"intent", "profile", "model"},
            ),
            done,
        )

    def _pixel_default(self, identity: str, model: str) -> str:
        """Prefill a pixel size only where the route actually has that field."""
        row = self.deps.repositories.get("profiles", identity) if identity else None
        if row and row.get("provider") == "novelai":
            return ""
        table = (
            vocabulary.specs(
                str((row or {}).get("provider", "")),
                str((row or {}).get("family", "")),
                model or str((row or {}).get("model_default", "")),
            )
            or ()
        )
        return "1024x1024" if any(spec.name == "size" for spec in table) else ""

    def _creation_defaults(self, session: dict[str, Any]) -> tuple[str, str]:
        """Session defaults first; a single profile stands in when the session has none."""
        identity = str(session.get("default_profile_id") or "")
        if not identity:
            profiles = queries.iter_all(self.deps.repositories, "profiles")
            if len(profiles) == 1:
                identity = str(profiles[0]["id"])
        row = self.deps.repositories.get("profiles", identity) if identity else None
        model = str(session.get("default_model") or (row or {}).get("model_default") or "")
        return identity, model

    def _run_creation(
        self,
        operation: str,
        arguments: dict[str, Any],
        label: str,
        options: SharedOptions | None = None,
    ) -> None:
        if self.deps.execute is None:
            self._say(t("Executor unavailable", "执行器不可用"), "error")
            return
        if self.planning:
            self._say(
                t("The previous item is still running; please wait", "上一项仍在处理，请稍候"),
                "info",
            )
            return
        self.planning = True
        self._say(t(f"Running {operation}…", f"正在{label}…"), "info")
        self._plan_creation(operation, arguments, label, options, language())

    @work(thread=True, group="creation", exclusive=True)
    def _plan_creation(
        self,
        operation: str,
        arguments: dict[str, Any],
        label: str,
        options: SharedOptions | None,
        locale: str,
    ) -> None:
        token = set_language(locale)
        try:
            try:
                status, data = _executor(self.deps, options)(operation, arguments)
            except Exception as error:  # noqa: BLE001 - surfaced in the panel
                self.call_from_thread(self._plan_failed, label, _sanitize(error))
                return
            self.call_from_thread(
                self._plan_ready, status, data, label, options.timeout if options else None
            )
        finally:
            reset_language(token)

    def _plan_failed(self, label: str, message: str) -> None:
        self.planning = False
        self._say(t(f"{label} failed: {message}", f"{label}失败：{message}"), "error")

    def _plan_ready(
        self, status: str, data: dict[str, Any], label: str, timeout: int | None = None
    ) -> None:
        self.planning = False
        if data.get("job"):
            active = self.current
            self.refresh_rows()
            self.show_detail()
            if data.get("artifacts") and self.current == active:
                target = data["artifacts"][-1]["id"]
                for index, item in enumerate(self.film_items):
                    if item["id"] == target:
                        self._select_artifact(index)
                        break
            if status != "succeeded":
                self.push_screen(ResultScreen(label, status, data))
        self._push_plan(status, data, label, timeout)

    def action_generate(self) -> None:
        self._compose_image("generate")

    def action_edit(self) -> None:
        self._compose_image("edit")

    def _compose_image(self, operation: str) -> None:
        if self.current is None:
            self._say(t("Open a session first", "请先打开会话"), "info")
            return
        session = self.deps.repositories.get("sessions", self.current)
        if session is None:
            return
        if self.deps.execute is None:
            self._say(t("Executor unavailable", "执行器不可用"), "error")
            return

        def done(values: dict[str, str] | None) -> None:
            if not values or self.deps.execute is None:
                return
            arguments = _creation_arguments(values, operation, session["id"])
            delivery = values.get("delivery", "run")
            controls = _convert_controls(values)
            if delivery != "run":
                controls["async_" if delivery == "async" else delivery] = True
            options = _control_options(self.deps.options, controls)
            label = t("Edit", "编辑") if arguments["operation"] == "edit" else t("Generate", "生成")
            self._run_creation(arguments["operation"], arguments, label, options)

        profile_default, model_default = self._creation_defaults(session)
        self.push_screen(
            self._creation_form(
                t("Edit images", "编辑图片")
                if operation == "edit"
                else t("Generate image", "生成图片"),
                [
                    (
                        "prompt",
                        t(
                            "Describe the image or paste an image path",
                            "输入提示词，或粘贴图片路径",
                        ),
                        "",
                    ),
                    ("profile", t("Profile", "端点"), profile_default),
                    ("delivery", "", "run"),
                    ("model", t("model (optional)", "模型（可留空）"), model_default),
                    ("count", t("count", "数量"), "1"),
                    (
                        "size",
                        t("pixels, e.g. 1536x864 or auto", "像素，如 1536x864 或 auto"),
                        self._pixel_default(profile_default, model_default),
                    ),
                    ("aspect_ratio", t("ratio, e.g. 16:9", "宽高比，如 16:9"), ""),
                    ("image_size", t("tier, e.g. 2K", "档位，如 2K"), ""),
                ],
                optional={"profile", "model", "size", "aspect_ratio", "image_size"},
                operation=operation,
            ),
            done,
        )

    def action_cache(self) -> None:
        self.push_screen(CacheScreen(self.deps))

    def action_providers(self) -> None:
        self.push_screen(ProvidersScreen(self.deps))

    def action_superres(self) -> None:
        self.push_screen(SuperresScreen(self.deps, self._run_command))

    def action_refresh(self) -> None:
        self.refresh_rows()
        self.show_detail()

    def _open_current(self, folder: bool) -> None:
        found = self._current_artifact()
        if found is None or self.deps.open_artifact is None:
            self._say(t("This session has no artifact to open", "当前会话没有可打开的产物"), "info")
            return
        identity, path = found
        try:
            status, data = self.deps.open_artifact(identity, folder)
        except (ValueError, OSError) as error:
            self._say(t("Open failed: ", "打开失败：") + _sanitize(error), "error")
            return
        if status == "succeeded":
            self._say(
                t(f"Opened: {data.get('path', path)}", f"已打开：{data.get('path', path)}"), "ok"
            )
        else:
            self._say(t(f"Open result: {status}", f"打开结果：{status}"), "error")

    def action_open_image(self) -> None:
        self._open_current(False)

    def action_open_folder(self) -> None:
        self._open_current(True)

    def action_import_image(self) -> None:
        session = self.current
        self.push_screen(
            FilePickerScreen(start=Path.home(), mode="open"),
            lambda chosen: self._import_destination(chosen, session),
        )

    def _import_destination(self, chosen: Path | None, session: str | None = None) -> None:
        """Keep the original external unless explicitly imported."""
        if chosen is None:
            return
        if session is None or self.deps.import_image is None:
            self._open_external_file(chosen, session)
            return
        self.push_screen(
            LocationScreen(
                t("Open locally or import a copy?", "本机处理或将原件加入库？"),
                output=False,
                importing=True,
            ),
            lambda store: self._import_confirmed(chosen, session, store),
        )

    def _import_confirmed(
        self, chosen: Path | None, session: str | None, store: bool | None
    ) -> None:
        if chosen is None or store is None:
            return
        if not store:
            self._open_external_file(chosen, session)
            return
        self._import_chosen(chosen, session)

    def _import_chosen(self, chosen: Path | None, session: str | None = None) -> None:
        session = session or self.current
        if chosen is None or session is None or self.deps.import_image is None:
            return
        try:
            status, data = self.deps.import_image(session, str(chosen))
        except (OSError, ValueError) as error:
            self._say(t("Import failed: ", "导入失败：") + _sanitize(error), "error")
            return
        if status != "succeeded":
            self._say(t(f"Import result: {status}", f"导入结果：{status}"), "error")
            return
        if self.current == session and self.is_running:
            self.refresh_rows()
        self._say(
            t(
                f"Imported {data['artifact']['id']} from {chosen.name}",
                f"已导入 {data['artifact']['id']}：{chosen.name}",
            ),
            "ok",
        )

    def action_save_artifact(self) -> None:
        found = self._current_artifact()
        if found is None or self.deps.save_artifact is None:
            self._say(t("No image to save", "没有可另存的图片"), "info")
            return
        identity, path = found
        session = self.current

        def chosen(library: bool | None) -> None:
            if library and session:
                import hashlib

                from imagen_cli.application.transfer_service import import_bytes

                try:
                    data = path.read_bytes()
                    row = self.deps.repositories.get("artifacts", identity)
                    if not row or hashlib.sha256(data).hexdigest() != row["sha256"]:
                        raise ValueError(t("Source changed", "原件已发生变化"))
                    import_bytes(self.deps.repositories, self.deps.store, session, data)
                except (OSError, KeyError, ValueError) as error:
                    self._say(_sanitize(error), "error")
                    return
                if session == self.current:
                    self.show_detail()
                    self._select_artifact(len(self.film_items) - 1)
                self._say(t("Copy saved in Library", "副本已保存到库"), "ok")
            elif library is False:
                self._save_local_copy(identity)

        self.push_screen(
            LocationScreen(
                t("Save a copy", "另存副本"),
                output=True,
                unavailable="" if session else t("Open a session first", "请先打开会话"),
            ),
            chosen,
        )

    def _save_local_copy(self, identity: str) -> None:
        row = self.deps.repositories.get("artifacts", identity) or {}
        extension = mimetypes.guess_extension(str(row.get("media_type") or "")) or ".png"
        root = self.deps.workspace_root or self.deps.store.root.parent
        directory = root / "exports"
        if not directory.is_dir():
            directory = Path.home()
        self.push_screen(
            FilePickerScreen(
                start=directory,
                mode="save",
                filename=f"{identity}{extension}",
            ),
            lambda destination: self._save_chosen(destination, identity),
        )

    def _save_chosen(self, destination: Path | None, identity: str | None = None) -> None:
        if identity is None:
            found = self._current_artifact()
            identity = found[0] if found else None
        if destination is None or identity is None or self.deps.save_artifact is None:
            return
        try:
            status, data = self.deps.save_artifact(identity, str(destination))
        except (OSError, ValueError) as error:
            self._say(t("Save failed: ", "另存失败：") + _sanitize(error), "error")
            return
        if status != "succeeded":
            self._say(
                t(
                    f"Save failed: {data.get('path', status)} already exists",
                    f"另存失败：{data.get('path', status)} 已存在",
                ),
                "error",
            )
            return
        self._say(t(f"Saved {data['path']}", f"已另存：{data['path']}"), "ok")

    def action_help(self) -> None:
        self.push_screen(
            HelpScreen(
                [
                    (
                        {"colon": ":"}.get(binding.key, binding.key),
                        t(
                            *_BINDING_TEXT.get(
                                binding.action,
                                (str(binding.description), str(binding.description)),
                            )
                        ),
                    )
                    for binding in self.BINDINGS
                    if isinstance(binding, Binding) and binding.show
                ]
            )
        )

    def action_delete(self) -> None:
        if self.current is None or self.deps.delete_session is None:
            self._say(t("No session to delete", "没有可删除的会话"), "info")
            return
        row = self.deps.repositories.get("sessions", self.current)
        if row is None:
            self._say(t("Session does not exist", "会话不存在"), "error")
            return
        session = self.current
        name = _sanitize(row["name"])

        def finished(confirmed: bool | None) -> None:
            if not confirmed or self.deps.delete_session is None:
                return
            try:
                self.deps.delete_session(self.deps.repositories, session)
            except Exception as error:
                self._say(t("Delete failed: ", "删除失败：") + _sanitize(error), "error")
                return
            self.refresh_rows()
            self._say(t(f"Session deleted: {name}", f"已删除会话：{name}"), "ok")

        self.push_screen(
            ConfirmScreen(t(f"Delete session {name}?", f"删除会话 {name}？")),
            finished,
        )

    def action_delete_artifact(self) -> None:
        target = self._current_artifact()
        if target is None or self.current is None:
            self._say(
                t("The current session has no selected image", "当前会话没有选中的图片"), "info"
            )
            return
        art_id, _ = target
        session = self.current
        num = self.film_index + 1
        total = len(self.film_items)

        def finished(confirmed: bool | None) -> None:
            if not confirmed:
                return
            try:
                from imagen_cli.application.cleanup_service import remove_session_artifact

                remove_session_artifact(
                    self.deps.repositories, self.deps.store, session, art_id, purge=True
                )
            except Exception as error:
                self._say(
                    t("Image deletion failed: ", "删除图片失败：") + _sanitize(error), "error"
                )
                return
            self.refresh_rows()
            self.show_detail()
            self._say(
                t(f"Removed image {art_id} from the session", f"已从会话中移除图片 {art_id}"), "ok"
            )

        self.push_screen(
            ConfirmScreen(
                t(
                    f"Remove image {num}/{total} from this session?",
                    f"从当前会话中移除第 {num}/{total} 张图片？",
                )
            ),
            finished,
        )

    def action_fork(self) -> None:
        if self.current is None or self.deps.fork is None:
            return
        session = self.deps.repositories.get("sessions", self.current)
        if session is None:
            return
        turns = [
            row
            for row in queries.iter_all(self.deps.repositories, "turns", session_id=self.current)
            if row.get("creation_state") == "succeeded"
        ]
        if not turns:
            self._say(t("No turns to fork", "没有可分支的轮次"), "info")
            return
        turn = sorted(turns, key=lambda row: (row.get("created_at", ""), row["id"]))[-1]
        artifacts = tuple(
            row["artifact_id"]
            for row in queries.iter_all(
                self.deps.repositories, "artifact_references", turn_id=turn["id"]
            )
            if row.get("role") == "output"
        )
        name = f"{session['name']}-fork"
        counter = 2
        existing = {row["name"] for row in queries.iter_all(self.deps.repositories, "sessions")}
        while name in existing:
            name = f"{session['name']}-fork-{counter}"
            counter += 1
        status, _ = self.deps.fork(
            self.current, turn_id=turn["id"], name=name, artifact_ids=artifacts
        )
        self._say(
            t(f"Fork {status}: {_sanitize(name)}", f"分支 {status}: {_sanitize(name)}"),
            "ok" if status == "succeeded" else "error",
        )
        self.refresh_rows()

    def action_export(self) -> None:
        if self.current is None or self.deps.export is None:
            return
        session = self.deps.repositories.get("sessions", self.current)
        if session is None:
            return
        root = self.deps.workspace_root or self.deps.store.root.parent
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        default = str(root / "exports" / f"{session['name']}-{stamp}.zip")

        def done(values: dict[str, str] | None) -> None:
            if not values or self.deps.export is None:
                return
            destination = Path(values["destination"]).expanduser()
            destination.parent.mkdir(parents=True, exist_ok=True)
            status, data = self.deps.export(session["id"], str(destination))
            self._say(
                t(
                    f"Export {status}: {_sanitize(data.get('artifacts', 0))} artifacts",
                    f"导出 {status}: {_sanitize(data.get('artifacts', 0))} 个产物",
                ),
                "ok" if status == "succeeded" else "error",
            )

        self.push_screen(
            FormScreen(
                t("Export session", "导出会话"),
                [("destination", t("zip path", "zip 路径"), default)],
            ),
            done,
        )

    def action_model_process(self) -> None:
        self._studio_input(model=True)

    def action_model_process_file(self) -> None:
        if self.deps.execute is None:
            self._say(t("Executor unavailable", "执行器不可用"), "error")
            return
        session = self.current

        self.push_screen(
            FilePickerScreen(start=Path.home()),
            lambda path: self._open_external_file(path, session),
        )

    def _open_external_file(self, path: Path | None, session: str | None) -> None:
        if path is None:
            return
        if path.suffix.casefold() in _VIDEO_SUFFIXES:
            self._choose_output("video export", {"file": str(path)}, session)
            return
        choices = [
            ("convert", t("Convert / compress / resize", "转换格式 · 压缩 · 缩放"), False),
            ("transform", t("Process / filters / models", "后处理 · 滤镜与模型"), False),
            ("model", t("Upscale with a model", "模型超分"), False),
            ("matte", t("Remove background", "智能抠图"), False),
        ]
        if path.suffix.casefold() == ".gif":
            choices.append(("video", t("Video / GIF", "视频 · GIF"), False))

        def selected(action: str | None) -> None:
            if action is None:
                return
            if action in {"model", "transform"}:
                self._studio_output(path, None, session, model=action == "model")
                return
            commands = {
                "convert": "image export",
                "matte": "matting run",
                "video": "video export",
            }
            self._choose_output(commands[action], {"file": str(path)}, session)

        self.push_screen(ActionsScreen(choices, heading=path.name), selected)

    def action_transform(self) -> None:
        self._studio_input(model=False)

    def _studio_input(self, *, model: bool) -> None:
        session = self.current
        current = self._current_artifact()
        if current:
            row = self.deps.repositories.get("artifacts", current[0]) or {}
            if str(row.get("media_type", "")).startswith("video/"):
                current = None

        def chosen(library: bool | None) -> None:
            if library and current:
                self._studio_output(current[1], current[0], session, model=model)
            elif library is False:
                self.push_screen(
                    FilePickerScreen(
                        start=Path.home(),
                        suffixes=_IMAGE_SUFFIXES,
                        title=t("Choose an image", "选择图片"),
                    ),
                    lambda path: self._studio_output(path, None, session, model=model),
                )

        self.push_screen(
            LocationScreen(
                t("Choose input", "选择输入来源"),
                output=False,
                unavailable="" if current else t("No selected image", "未选中会话图片"),
            ),
            chosen,
        )

    def _studio_output(
        self, path: Path | None, artifact: str | None, session: str | None, *, model: bool
    ) -> None:
        if path is None:
            return

        def finished(stored: bool | None) -> None:
            if stored and self.current == session:
                self.show_detail()
                self._select_artifact(len(self.film_items) - 1)

        def open_studio(library: bool, destination: Path | None = None) -> None:
            if not library and not destination and (not model or artifact):
                return
            if destination and destination.suffix.lower() != ".png":
                self._say(t("Choose a new .png file", "请选择新的 .png 文件"), "error")
                return
            try:
                if model:
                    screen = ModelProcessScreen(self.deps, artifact, session, path)
                    screen.local_target = destination
                    if library and not artifact:
                        screen.destination.value = "store"
                    self.push_screen(screen, finished)
                else:
                    self.push_screen(
                        TransformScreen(
                            self.deps, artifact, session, path, destination=destination
                        ),
                        finished,
                    )
            except (OSError, ValueError, Image.DecompressionBombError) as error:
                self._say(t("Cannot open image: ", "无法打开图片：") + _sanitize(error), "error")

        def chosen(library: bool | None) -> None:
            if library is None:
                return
            if library or (model and not artifact):
                open_studio(library)
                return
            self.push_screen(
                FilePickerScreen(
                    start=Path.home() if artifact else path.parent,
                    mode="save",
                    filename=f"{path.stem}.imagen.png",
                    title=t("Save PNG as", "另存 PNG"),
                ),
                lambda destination: open_studio(False, destination),
            )

        self.push_screen(
            LocationScreen(
                t("Save result to", "选择输出位置"),
                output=True,
                unavailable="" if session else t("Open a session first", "请先打开会话"),
            ),
            chosen,
        )
