"""Build an ordered draft from local operations and expandable recipes."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, DataTable, Select, Static

from imagen_cli.application import media_ops, operator_catalog, postprocess_service
from imagen_cli.application.postprocess_service import MAX_STEPS, validate
from imagen_cli.application.processing_labels import method_label
from imagen_cli.i18n import t

from .modal import Modal

type Steps = list[dict[str, Any]]
MODEL_OPS = ("superres", "matte", "instructir", "generative")
EXTENSIONS = ("left", "right", "top", "bottom")


def generative_mode(mode: str) -> str:
    return {
        "redraw": t("Redraw", "重绘"),
        "inpaint": t("Inpaint", "局部重绘"),
        "remove": t("Remove", "消除"),
        "outpaint": t("Outpaint", "扩图"),
        "restore": t("Restore", "修复"),
        "upscale": t("Upscale ×2", "放大 ×2"),
    }.get(mode, mode)


def check_generative(steps: Steps) -> None:
    for step in steps:
        if step["op"] not in {"generative", "instructir"}:
            continue
        params = step.get("params", {})
        mode = params.get("mode", "redraw")
        if not params.get("model_dir", "").strip():
            raise ValueError(t("Choose a model folder (P)", "请选择模型目录（P 调参）"))
        mask = params.get("mask", "").strip()
        if mode in {"inpaint", "remove"} and not mask:
            raise ValueError(t("Choose a mask (white = edit)", "请选择蒙版（白色为编辑区域）"))
        if mask and mode not in {"inpaint", "remove", "restore"}:
            raise ValueError(t("This mode cannot use a mask", "此模式不支持蒙版"))
        if mode == "outpaint" and not any(params.get(k, 0) > 0 for k in EXTENSIONS):
            raise ValueError(t("Extend at least one edge", "请至少向一侧扩展像素"))
        if not 0 < params.get("strength", 0.35) <= 1:
            raise ValueError(t("Strength must be in (0, 1]", "强度须大于 0 且不超过 1"))


def preview_size(size: tuple[int, int], steps: Steps) -> tuple[int, int]:
    """Predict the composer's geometry without allocating output pixels or running models."""
    return postprocess_service.check_budget(size, steps, allow_large=True)


def step_summary(step: dict[str, Any]) -> str:
    op, params = step["op"], step.get("params", {})
    if op in {"generative", "instructir"}:
        mode = params.get("task") or generative_mode(params.get("mode", "redraw"))
        model = "InstructIR" if op == "instructir" else "SD 1.5"
        return f"{model} · {mode}" + (
            "" if params.get("model_dir") else t(" · P folder", " · P 选目录")
        )
    if op in MODEL_OPS:
        return f"{params.get('model', '')} · {params.get('backend', 'auto')}"
    item = operator_catalog.get_operator_item(op)
    labels = (
        {p.name: p.label for p in operator_catalog.localized_operator(item).parameters}
        if item
        else {}
    )
    values = [f"{labels[k]} {v}" if k in labels else str(v) for k, v in params.items()]
    return " · ".join(values[:3]) + (" …" if len(values) > 3 else "")


def components() -> dict[str, tuple[str, Steps]]:
    # The older Pillow operations have no parameter catalogue. Supply editable
    # starting values only; the existing implementations still own validation.
    basics = {
        "brightness": (t("Brightness", "亮度"), {"factor": 1.1}),
        "contrast": (t("Contrast", "对比度"), {"factor": 1.1}),
        "saturation": (t("Saturation", "饱和度"), {"factor": 1.1}),
        "grayscale": (t("Grayscale", "灰度"), {}),
        "invert": (t("Invert", "反色"), {}),
        "autocontrast": (t("Auto contrast", "自动对比度"), {"cutoff": 0}),
        "sepia": (t("Sepia", "棕褐色"), {"strength": 0.7}),
        "rotate": (t("Rotate clockwise", "顺时针旋转"), {"degrees": 90}),
        "flip": (t("Flip", "翻转"), {"axis": "horizontal"}),
        "blur": (t("Blur", "模糊"), {"radius": 2.0}),
        "posterize": (t("Posterize", "色阶简化"), {"levels": 4}),
        "highpass": (t("High pass", "高通"), {"radius": 2.0, "boost": 2.0}),
    }
    items: dict[str, tuple[str, Steps]] = {
        op: (label, [{"op": op, "params": params}]) for op, (label, params) in basics.items()
    }
    for op, item in operator_catalog.OPERATORS_BY_OP.items():
        if op not in media_ops.OPS or op == "chroma_transfer":
            continue
        # A local folder is required at execution, not while browsing the catalog.
        steps: Steps = (
            [{"op": op, "params": dict(item.default_params)}]
            if op in {"generative", "instructir"}
            else item.build_pipeline()
        )
        items[op] = (operator_catalog.localized_operator(item).name, steps)
    items["background_blur"] = (
        t("Background blur", "背景虚化"),
        [{"op": "background_blur", "params": {"radius": 12.0}}],
    )
    for entry in operator_catalog.browse_entries(include_aliases=True):
        steps = operator_catalog.PRESET_PIPELINES[entry["key"]]
        if any(s["op"] not in media_ops.OPS for s in steps):
            continue
        if len(steps) == 1:
            items.setdefault(steps[0]["op"], (entry["name"], steps))
        else:
            items[entry["key"]] = (entry["name"], steps)
    return {
        key: (method_label(key, name.split(" (", 1)[0]), steps)
        for key, (name, steps) in items.items()
    }


class PipelineScreen(Modal[Steps | None]):
    BINDINGS = [
        Binding("a,A", "add", "Add"),
        Binding("i,I", "insert", "Insert"),
        Binding("d,D", "duplicate", "Duplicate"),
        Binding("p,P", "edit", "Parameters"),
        Binding("ctrl+up", "move(-1)", "Up"),
        Binding("ctrl+down", "move(1)", "Down"),
        Binding("delete", "remove", "Remove"),
        Binding("ctrl+enter", "use", "Preview"),
        Binding("escape", "cancel", "Cancel"),
    ]

    def __init__(self, steps: Steps, *, models: bool = False) -> None:
        super().__init__()
        self.steps = deepcopy(steps)
        self.items = components()
        self.initial_group = "models" if models else "ops"
        self.table: DataTable[Any] = DataTable(id="pipe-steps", cursor_type="row")
        self.status = Static("", id="pipe-status", markup=False)
        self.source = Select[str](
            self.options(self.initial_group), allow_blank=False, id="pipe-source"
        )

    def options(self, group: str) -> list[tuple[str, str]]:
        if group == "models":
            return [(self.items[key][0], key) for key in MODEL_OPS if key in self.items]
        recipes = group != "ops"
        options = [
            (f"{name} · {len(steps)}" if recipes else name, key)
            for key, (name, steps) in self.items.items()
            if key not in MODEL_OPS
            and (len(steps) > 1) == recipes
            and (group != "featured" or operator_catalog.featured(key))
        ]
        return options if recipes else sorted(options, key=lambda pair: pair[0])

    def compose(self) -> ComposeResult:
        with Vertical(classes="panel", id="pipe-panel"):
            yield Static(t("Pipeline", "流水线"), classes="panel-title")
            with Horizontal(classes="field"):
                yield Select[str](
                    [
                        (t("Tools", "基础"), "ops"),
                        (t("Models", "模型"), "models"),
                        (t("Featured", "精选"), "featured"),
                        (t("Presets", "预设"), "recipes"),
                    ],
                    value=self.initial_group,
                    allow_blank=False,
                    id="pipe-kind",
                )
                yield self.source
                yield Button(t("Append A", "追加 A"), id="pipe-add")
                yield Button(t("Insert I", "插入 I"), id="pipe-insert")
            yield self.table
            yield self.status
            with Horizontal(classes="dialog-actions"):
                yield Button(t("Edit P", "调参 P"), id="pipe-edit")
                yield Button(t("Copy D", "复制 D"), id="pipe-copy")
                yield Button("↑", id="pipe-up")
                yield Button("↓", id="pipe-down")
                yield Button(t("Remove", "移除"), id="pipe-remove")
                yield Button(t("Preview", "预览"), id="pipe-use", variant="primary")
                yield Button(t("Cancel", "取消"), id="pipe-cancel")
            yield Static(
                t(
                    "Enter edit · Ctrl+↑↓ move · Del remove · Ctrl+Enter preview",
                    "Enter 调参 · Ctrl+↑↓ 排序 · Del 移除 · Ctrl+Enter 预览",
                ),
                classes="panel-hint",
            )

    def on_mount(self) -> None:
        self.table.add_columns("#", t("Operation", "操作"), t("Parameters", "参数"))
        self.refresh_steps(max(0, len(self.steps) - 1))
        if not self.steps:
            self.source.focus()

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.select.id == "pipe-kind":
            self.source.set_options(self.options(str(event.value)))

    def refresh_steps(self, row: int) -> None:
        self.table.clear()
        for index, step in enumerate(self.steps, 1):
            label = self.items[step["op"]][0].split(" (", 1)[0]
            values = step_summary(step)
            self.table.add_row(f"{index:02}", label, Text(values or t("Default", "默认")))
        count = len(self.steps)
        models = sum(step["op"] in MODEL_OPS for step in self.steps)
        self.status.update(
            t(
                f"{count}/{MAX_STEPS} steps · {models} models",
                f"{count}/{MAX_STEPS} 步 · {models} 个模型",
            )
            if count
            else t("Choose a tool, model or preset above", "从上方添加处理、模型或预设")
        )
        for key in ("edit", "copy", "up", "down", "remove", "use"):
            self.query_one("#pipe-" + key, Button).disabled = not count
        if count:
            self.table.move_cursor(row=min(row, count - 1))
            self.table.focus()
        else:
            self.source.focus()

    def action_add(self) -> None:
        if isinstance(self.source.value, str):
            self._insert(len(self.steps), self.items[self.source.value][1])

    def action_insert(self) -> None:
        if isinstance(self.source.value, str):
            self._insert(
                self.table.cursor_row + 1 if self.steps else 0, self.items[self.source.value][1]
            )

    def action_duplicate(self) -> None:
        if self.steps:
            row = self.table.cursor_row
            self._insert(row + 1, [self.steps[row]])

    def _insert(self, row: int, steps: Steps) -> None:
        if len(self.steps) + len(steps) > MAX_STEPS:
            self.status.update(t(f"At most {MAX_STEPS} steps", f"最多添加 {MAX_STEPS} 步"))
            return
        self.steps[row:row] = deepcopy(steps)
        self.refresh_steps(row + len(steps) - 1)

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        event.stop()
        self.action_edit()

    def action_move(self, delta: int) -> None:
        row = self.table.cursor_row
        if 0 <= row + delta < len(self.steps):
            self.steps.insert(row + delta, self.steps.pop(row))
            self.refresh_steps(row + delta)

    def action_remove(self) -> None:
        if self.steps:
            row = self.table.cursor_row
            self.steps.pop(row)
            self.refresh_steps(row)

    def action_edit(self) -> None:
        from .app import ParamEditScreen

        if not self.steps:
            return
        row = self.table.cursor_row
        step = self.steps[row]
        name, defaults = self.items[step["op"]]
        params = dict(step.get("params", {}))
        if not params and not operator_catalog.get_operator_item(step["op"]):
            params = dict(defaults[0].get("params", {}))
        editor = ParamEditScreen(name, [{**step, "params": params}])
        if not editor.inputs:
            self.status.update(t("No adjustable parameters", "这一步没有可调参数"))
            return

        def saved(result: Steps | None) -> None:
            if result and self.is_mounted:
                self.steps[row] = result[0]
                self.refresh_steps(row)

        self.app.push_screen(editor, saved)

    def action_use(self) -> None:
        if self.steps:
            try:
                check_generative(self.steps)
                validate(self.steps)
            except ValueError as error:
                self.status.update(str(error))
                return
            self.dismiss(self.steps)

    def action_cancel(self) -> None:
        self.dismiss(None)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        actions = {
            "pipe-add": self.action_add,
            "pipe-insert": self.action_insert,
            "pipe-copy": self.action_duplicate,
            "pipe-edit": self.action_edit,
            "pipe-up": lambda: self.action_move(-1),
            "pipe-down": lambda: self.action_move(1),
            "pipe-remove": self.action_remove,
            "pipe-use": self.action_use,
            "pipe-cancel": self.action_cancel,
        }
        actions[str(event.button.id)]()
