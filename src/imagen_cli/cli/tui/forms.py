"""Labelled forms with explicit choices and ordinary text fallbacks."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any, cast

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, VerticalScroll
from textual.widgets import Button, Input, Select, SelectionList, Static
from textual.widgets.selection_list import Selection

from imagen_cli.i18n import t
from imagen_cli.providers.vocabulary import specs

from .edit_inputs import EditInputs, ImagePrompt, creation_operation
from .guidance import Suggestions, browse, guide_label, path_mode
from .modal import Modal

GEOMETRY = ("aspect_ratio", "image_size")


class ChoiceForm(Modal[dict[str, str] | None]):
    command = ""
    prompt_type: type[Input] = Input
    DEFAULT_CSS = """
    ChoiceForm { align: center middle; }
    ChoiceForm #choice-form { width: 90%; max-width: 100; height: 90%; padding: 1 2;
                              background: $surface; border: round $primary; }
    ChoiceForm Static { height: auto; }
    ChoiceForm Input, ChoiceForm Select { margin-bottom: 1; }
    """
    BINDINGS = [
        Binding("f4", "guide", "Browse / presets"),
        Binding("escape", "cancel", "Cancel"),
        Binding("ctrl+enter", "submit", "Save"),
    ]

    def __init__(
        self,
        title: str,
        fields: list[tuple[str, str, str]],
        *,
        choices: dict[str, list[tuple[str, str]]] | None = None,
        multiple: dict[str, list[str]] | None = None,
        custom: set[str] | None = None,
        optional: set[str] | None = None,
        secrets: set[str] | None = None,
        validate_values: Callable[[dict[str, str]], None] | None = None,
        submit_label: str | None = None,
        command: str = "",
    ) -> None:
        super().__init__()
        if command:
            self.command = command
        self.validate_values = validate_values
        self.submit_label = submit_label or t("Save", "保存")
        self.heading = title
        self.fields = fields
        self.choices = choices or {}
        self.multiple = multiple or {}
        self.custom = custom or set()
        self.optional = optional or set()
        self.secrets = secrets or set()

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="choice-form"):
            yield Static(self.heading, id="form-status")
            for name, placeholder, default in self.fields:
                yield from self.field_choices(name, default)
                label = name
                if self.command in {"image batch", "watermark synthid", "remote inspect"}:
                    label = {
                        "directory": t("Input folder", "输入目录"),
                        "to": t("Output folder", "输出目录"),
                        "recursive": t("Include subfolders", "包含子目录"),
                        "op": t("Operation", "单项操作"),
                        "pipeline": t("Pipeline JSON file", "流水线 JSON 文件"),
                        "preset": t("Preset", "预设"),
                        "observation": t("Manual observation", "人工核验结果"),
                        "file": t("Media file", "媒体文件"),
                        "artifact": t("Library", "库"),
                        "name": t("Registered endpoint", "已登记端点"),
                    }.get(name, name)
                yield Static(label, id=f"label-{name}")
                if name in self.multiple:
                    ticked = set(self.multiple[name])
                    # Textual draws the same toggle glyph on every row, so the tick lives in
                    # the label: colour alone is not a state signal.
                    yield SelectionList[str](
                        *(
                            Selection(
                                Text(f"[{'x' if value in ticked else ' '}] {label}"),
                                value,
                                value in ticked,
                            )
                            for label, value in self.choices[name]
                        ),
                        id=name,
                    )
                elif name in self.custom:
                    # The list is what the workspace knows; the text input stays because the
                    # CLI also takes identities this workspace has never seen.
                    yield Select[str](
                        [
                            *self.choices[name],
                            (t("Custom / manual input", "自定义 / 手动输入"), "custom"),
                        ],
                        value=default if default else "custom",
                        id=f"{name}-choice",
                        allow_blank=False,
                    )
                    yield Input(value=default, placeholder=placeholder, id=name)
                elif name in self.choices:
                    options = list(self.choices[name])
                    if default and default not in {value for _, value in options}:
                        options.append((default, default))
                    if name in {"remote", "delivery"}:
                        yield Select[str](options, value=default, allow_blank=False, id=name)
                    else:
                        yield Select[str](options, value=default or Select.NULL, id=name)
                else:
                    input_type = self.prompt_type if name == "prompt" else Input
                    field = input_type(
                        value=default,
                        placeholder=placeholder,
                        id=name,
                        password=name in self.secrets,
                    )
                    if name not in self.secrets and guide_label(self.command, name):
                        with Horizontal(classes="field guided"):
                            yield field
                            yield from self.guide_button(name)
                    else:
                        yield field
            yield from self.extra_fields()
            yield Button(self.submit_label, id="submit", variant="primary")
            yield Button(t("Cancel", "取消"), id="cancel")

    def guide_button(self, name: str) -> ComposeResult:
        label = guide_label(self.command, name)
        if label:
            yield Button(f"{label} F4", id=f"guide-{name}", classes="guide")

    def action_guide(self) -> None:
        widget = self.focused
        if isinstance(widget, Input) and self.query(f"#guide-{widget.id}"):
            self._guide(str(widget.id))
        elif isinstance(widget, Button) and widget.has_class("guide"):
            self._guide(str(widget.id).removeprefix("guide-"))

    def _guide(self, key: str) -> None:
        field = self.query_one("#" + key, Input)
        mode = path_mode(self.command, key)
        if mode:
            browse(self, field, mode)
            return

        def picked(value: str | None) -> None:
            if value is not None and field.is_mounted:
                field.value = value
                field.focus()

        label = self.query_one("#label-" + key, Static)
        self.app.push_screen(Suggestions(str(label.render()), key), picked)

    def field_choices(self, name: str, default: str) -> ComposeResult:
        yield from ()

    def custom_input(self, name: str, visible: bool) -> None:
        self.query_one("#" + name).display = visible
        self.query_one("#label-" + name, Static).display = visible

    def extra_fields(self) -> ComposeResult:
        yield from ()

    def on_mount(self) -> None:
        for name in self.custom:
            selector = self.query_one(f"#{name}-choice", Select)
            self.custom_input(name, selector.value == "custom")
        # Subclasses finish hiding and disabling their fields after super().on_mount().
        self.call_after_refresh(self._focus_first_field)

    def _focus_first_field(self) -> None:
        self.set_focus(None)
        self.focus_next("Input, Select, SelectionList, Button")

    def field_value(self, name: str) -> str:
        """The field's value carrier, whichever widget currently holds it."""
        widget = self.query_one("#" + name)
        return str(widget.value or "") if isinstance(widget, (Input, Select)) else ""

    def on_select_changed(self, event: Select.Changed) -> None:
        # Replacing the choices briefly selects the first option before restoring Custom.
        if event.value != event.select.value:
            return
        selector_id = str(event.select.id or "")
        name = selector_id.removesuffix("-choice")
        if name not in self.custom or not isinstance(event.value, str):
            return
        self.custom_input(name, event.value == "custom")
        if event.value != "custom":
            self.query_one("#" + name, Input).value = event.value

    def on_selection_list_selected_changed(self, event: SelectionList.SelectedChanged[str]) -> None:
        """Keep the written tick honest: Textual draws one glyph for both states."""
        lister = event.selection_list
        ticked = set(lister.selected)
        for index, option in enumerate(lister.options):
            label = str(option.prompt)
            label = label[4:] if label[:3] in {"[x]", "[ ]"} else label
            value = cast("Selection[str]", option).value
            lister.replace_option_prompt_at_index(
                index, Text(f"[{'x' if value in ticked else ' '}] {label}")
            )

    def values(self) -> dict[str, str]:
        result = {}
        for name, _, _ in self.fields:
            widget = self.query_one("#" + name)
            if isinstance(widget, SelectionList):
                value: Any = ",".join(str(item) for item in widget.selected)
            elif isinstance(widget, (Input, Select)):
                value = widget.value
            else:
                value = ""
            result[name] = value.strip() if isinstance(value, str) else ""
        return result

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.has_class("guide"):
            self._guide(str(event.button.id).removeprefix("guide-"))
        elif event.button.id == "submit":
            self.submit()
        elif event.button.id == "cancel":
            self.action_cancel()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        # Enter advances to the next field. Tab can still reach the inline action.
        next_widget = self.focus_next()
        if isinstance(next_widget, Button) and next_widget.has_class("guide"):
            self.focus_next()

    def action_submit(self) -> None:
        self.submit()

    def submit(self) -> None:
        values = self.values()
        missing = [
            name for name, value in values.items() if not value and name not in self.optional
        ]
        if missing:
            self.query_one("#form-status", Static).update(
                t("Required: ", "必填：") + ", ".join(missing)
            )
            return
        values = {name: value for name, value in values.items() if value}
        if self.validate_values is not None:
            try:
                self.validate_values(values)
            except (ValueError, TypeError) as error:
                self.query_one("#form-status", Static).update(str(error))
                return
        self.dismiss(values)

    def action_cancel(self) -> None:
        self.dismiss(None)


class ProviderForm(ChoiceForm):
    ENDPOINTS = {
        "novelai": ("generate_image", "https://image.novelai.net"),
        "openai": ("images", "https://api.openai.com/v1"),
        "gemini": ("generate_content", "https://generativelanguage.googleapis.com/v1beta"),
    }

    def __init__(
        self,
        title: str,
        fields: list[tuple[str, str, str]],
        *,
        fetch_models: Callable[[dict[str, str]], list[str]],
    ) -> None:
        defaults = {name: value for name, _, value in fields}
        self.fetch_models = fetch_models
        self.original_profile = defaults.get("profile", "")
        self.revision = defaults.get("revision", "1") if self.original_profile else "1"
        self.previous_provider = defaults.get("provider", "openai")
        self.original_reference = defaults.get("credential_ref", "")
        family, endpoint = self.ENDPOINTS.get(self.previous_provider, self.ENDPOINTS["openai"])
        modes = [
            (t("Direct API key (private storage)", "直接填写 key（私有存储）"), "key"),
            (t("Environment variable name", "环境变量名称"), "env"),
            (t("Existing private/keyring reference", "已有 private/keyring 引用"), "reference"),
        ]
        if self.original_reference:
            modes.insert(0, (t("Keep existing credential", "保留现有凭据"), "keep"))
        entries = [
            ("profile", "profile id", defaults.get("profile", "")),
            ("provider", "", self.previous_provider),
            ("family", "", defaults.get("family", family)),
            ("base_url", "https://…", defaults.get("base_url") or endpoint),
            (
                "models_path",
                t("Optional explicit catalog path", "可选显式目录路径"),
                defaults.get("models_path", "/v1/models"),
            ),
            ("auth_mode", "", defaults.get("auth_mode", "bearer")),
            ("reference_transport", "", defaults.get("reference_transport", "encoded")),
            ("vibe_encoding_transport", "", defaults.get("vibe_encoding_transport", "json")),
            ("credential_mode", "", "keep" if self.original_reference else "key"),
            ("api_key", t("API key", "API key"), ""),
            ("credential_ref", t("Variable name or reference", "变量名或引用"), ""),
            (
                "model_default",
                t("Choose below or type model ID", "下方选择或手输模型 ID"),
                defaults.get("model_default", ""),
            ),
            ("revision", "1", self.revision),
        ]
        super().__init__(
            title,
            entries,
            optional={"api_key", "credential_ref", "models_path"},
            secrets={"api_key"},
            choices={
                "provider": [
                    ("OpenAI-compatible", "openai"),
                    ("Gemini native", "gemini"),
                    (t("NovelAI-compatible (tested)", "NovelAI 兼容接口（已测试）"), "novelai"),
                ],
                "family": [(family, family)],
                "auth_mode": [("Bearer", "bearer"), ("X-API-Key", "x-api-key")],
                "vibe_encoding_transport": [
                    ("Official JSON", "json"),
                    ("Gateway multipart / 网关", "multipart"),
                ],
                "reference_transport": [
                    ("Encoded Vibe (separate approval / 单独批准)", "encoded"),
                    ("Raw compatible service / 原始兼容模式", "raw"),
                ],
                "credential_mode": modes,
            },
        )
        self.request_version = 0

    def field_choices(self, name: str, default: str) -> ComposeResult:
        custom = (t("Custom / manual input", "自定义 / 手动输入"), "custom")
        if name in {"base_url", "models_path", "model_default"}:
            yield Static(
                {
                    "base_url": t("Generation endpoint", "生成端点"),
                    "models_path": t("Model catalog path", "模型目录路径"),
                    "model_default": t("Default model", "默认模型"),
                }[name]
            )
        if name == "base_url":
            endpoint = self.ENDPOINTS.get(self.previous_provider, self.ENDPOINTS["openai"])[1]
            yield Select[str](
                [(t("Official endpoint", "官方端点"), endpoint), custom],
                value=endpoint if default == endpoint else "custom",
                id="endpoint-choice",
                allow_blank=False,
            )
        elif name == "models_path":
            paths = ["/v1/models", "/v1beta/models"]
            yield Select[str](
                [(path, path) for path in paths] + [custom],
                value=default if default in paths else "custom",
                id="models-path-choice",
                allow_blank=False,
            )
        elif name == "model_default":
            yield Select[str](
                ([(default, default)] if default else []) + [custom],
                value=default or "custom",
                id="model-choice",
                allow_blank=False,
            )

    def extra_fields(self) -> ComposeResult:
        yield Static(
            t(
                "Direct key: stored privately; config contains only its reference. Environment: "
                "enter the variable NAME, not its value. Existing reference: private:NAME or "
                "keyring:SERVICE. Fetch sends this credential to the displayed endpoint.",
                "直接 key：写入私有存储，配置仅保存引用。环境变量：填变量名称，不是 key。"
                "已有引用：private:NAME 或 keyring:SERVICE。获取列表会向上方地址发送所选凭据。",
            )
        )
        yield Button(t("Fetch models", "获取模型列表"), id="fetch-models")

    def on_mount(self) -> None:
        super().on_mount()
        self._credential_visibility()
        self._novelai_visibility()
        self.query_one("#family", Select).disabled = True
        self.query_one("#revision", Input).disabled = True
        self.query_one("#profile", Input).disabled = bool(self.original_profile)
        for name, selector in (
            ("base_url", "endpoint-choice"),
            ("models_path", "models-path-choice"),
            ("model_default", "model-choice"),
        ):
            self.custom_input(name, self.query_one("#" + selector, Select).value == "custom")

    def _novelai_visibility(self) -> None:
        enabled = self.previous_provider == "novelai"
        for name in ("auth_mode", "reference_transport", "vibe_encoding_transport"):
            self.query_one("#" + name).display = enabled
            self.query_one("#label-" + name).display = enabled

    def _credential_visibility(self) -> None:
        mode = self.query_one("#credential_mode", Select).value
        self.query_one("#api_key", Input).display = mode == "key"
        self.query_one("#credential_ref", Input).display = mode in {"env", "reference"}

    def values(self) -> dict[str, str]:
        values = super().values()
        mode = values.pop("credential_mode", "")
        if mode != "key":
            values.pop("api_key", None)
        if mode == "keep":
            values["credential_ref"] = self.original_reference
        elif mode == "env":
            values["credential_ref"] = "env:" + values["credential_ref"].removeprefix("env:")
        elif mode == "key":
            values.pop("credential_ref", None)
        return values

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.value != event.select.value:
            return
        if event.select.id == "provider" and isinstance(event.value, str):
            if event.value != self.previous_provider:
                old_endpoint = self.ENDPOINTS.get(self.previous_provider, ("", ""))[1]
                family, endpoint = self.ENDPOINTS[event.value]
                self.previous_provider = event.value
                self.request_version += 1
                self._novelai_visibility()
                self.query_one("#auth_mode", Select).value = "bearer"
                self.query_one("#reference_transport", Select).value = "encoded"
                self.query_one("#vibe_encoding_transport", Select).value = "json"
                if event.value == "novelai":
                    self.query_one("#models_path", Input).value = ""
                    self.query_one("#models-path-choice", Select).value = "custom"
                selector = self.query_one("#family", Select)
                selector.set_options([(family, family)])
                selector.value = family
                endpoint_choice = self.query_one("#endpoint-choice", Select)
                use_official = endpoint_choice.value != "custom"
                endpoint_choice.set_options(
                    [
                        (t("Official endpoint", "官方端点"), endpoint),
                        (t("Custom / manual input", "自定义 / 手动输入"), "custom"),
                    ]
                )
                endpoint_choice.value = endpoint if use_official else "custom"
                url = self.query_one("#base_url", Input)
                if use_official and (not url.value or url.value == old_endpoint):
                    url.value = endpoint
                self.query_one("#model_default", Input).value = ""
                self._model_options([])
        elif event.select.id in {"endpoint-choice", "models-path-choice", "model-choice"}:
            name = {
                "endpoint-choice": "base_url",
                "models-path-choice": "models_path",
                "model-choice": "model_default",
            }[str(event.select.id)]
            self.custom_input(name, event.value == "custom")
            if isinstance(event.value, str) and event.value != "custom":
                self.query_one("#" + name, Input).value = event.value
        elif event.select.id == "credential_mode":
            self._credential_visibility()

    def _model_options(self, models: list[str]) -> None:
        current = self.query_one("#model_default", Input).value
        options = list(dict.fromkeys([current, *models]))
        selector = self.query_one("#model-choice", Select)
        selector.set_options(
            [(m, m) for m in options if m]
            + [
                (t("Custom / manual input", "自定义 / 手动输入"), "custom"),
            ]
        )
        selector.value = current if current else "custom"

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "fetch-models":
            self.request_version += 1
            self._fetch(self.values(), self.request_version)
        else:
            super().on_button_pressed(event)

    @work(thread=True, exclusive=True)
    def _fetch(self, values: dict[str, str], version: int) -> None:
        try:
            models = self.fetch_models(values)
            message = t(
                f"{len(models)} models; manual input remains available",
                f"{len(models)} 个模型；仍可手动输入",
            )
        except Exception:
            models = []
            message = t(
                "Could not fetch models; check endpoint/credential or enter an ID",
                "无法获取模型；请检查地址/凭据，或手动填写模型 ID",
            )
        self.app.call_from_thread(self._fetched, values, version, models, message)

    def _fetched(
        self, values: dict[str, str], version: int, models: list[str], message: str
    ) -> None:
        if not self.is_mounted or version != self.request_version or values != self.values():
            return
        self._model_options(models)
        self.query_one("#form-status", Static).update(message)

    def submit(self) -> None:
        values = self.values()
        try:
            from imagen_cli.application.profile_service import ProfileService

            if values["revision"] != self.revision or (
                self.original_profile and values["profile"] != self.original_profile
            ):
                raise ValueError("profile identity or revision changed")
            ProfileService().build(
                identity=values["profile"],
                provider=values["provider"],
                family=values["family"],
                base_url=values["base_url"],
                models_path=values["models_path"] or None,
                model_default=values["model_default"],
                credential_ref=values.get("credential_ref") or "private:draft",
                revision=int(values["revision"]),
                novelai_options={
                    key: values[key]
                    for key in ("auth_mode", "reference_transport", "vibe_encoding_transport")
                }
                if values["provider"] == "novelai"
                else None,
            )
            if not values.get("api_key") and not values.get("credential_ref"):
                raise ValueError("credential required")
        except (ValueError, KeyError):
            self.query_one("#form-status", Static).update(
                t(
                    "Check required fields, credential and positive revision",
                    "请检查必填字段、凭据与正整数 revision",
                )
            )
            return
        self.dismiss({k: v for k, v in values.items() if v})


class ModelUseForm(ChoiceForm):
    """`models use`: the ids on offer are the models declared for the chosen profile."""

    def __init__(
        self,
        title: str,
        fields: list[tuple[str, str, str]],
        *,
        choices: dict[str, list[tuple[str, str]]],
        custom: set[str],
        models: dict[str, list[str]],
        optional: set[str] | None = None,
    ) -> None:
        super().__init__(title, fields, choices=choices, custom=custom, optional=optional)
        self.models = models

    def on_mount(self) -> None:
        super().on_mount()
        self._offer(self.query_one("#profile", Select).value)

    def _offer(self, identity: Any) -> None:
        """One profile's ids at a time; a stale list would name another endpoint's models."""
        known = [str(model) for model in self.models.get(str(identity), [])]
        current = self.query_one("#id", Input).value
        selector = self.query_one("#id-choice", Select)
        selector.set_options(
            [(model, model) for model in known]
            + [
                (t("Custom / manual input", "自定义 / 手动输入"), "custom"),
            ]
        )
        selector.value = current if current in known else "custom"
        self.custom_input("id", selector.value == "custom")

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.select.id == "profile":
            self._offer(event.value)
            return
        super().on_select_changed(event)


class SheetForm(ChoiceForm):
    """File paths take precedence while preserving the session's saved selection."""

    command = "sheet"

    def __init__(
        self,
        title: str,
        fields: list[tuple[str, str, str]],
        *,
        choices: dict[str, list[tuple[str, str]]],
        multiple: dict[str, list[str]],
        custom: set[str],
        artifacts_for: Callable[[str], list[tuple[str, str]]],
        optional: set[str] | None = None,
    ) -> None:
        super().__init__(
            title, fields, choices=choices, multiple=multiple, custom=custom, optional=optional
        )
        self.artifacts_for = artifacts_for

    def on_mount(self) -> None:
        super().on_mount()
        self._refill()
        self.query_one("#label-files", Static).update(
            t(
                "Files (comma-separated paths or JSON array, replaces checked images)",
                "文件（逗号分隔路径或 JSON 数组，填写后不使用勾选的图片）",
            )
        )

    def values(self) -> dict[str, str]:
        values = super().values()
        if values.get("files"):
            values.pop("artifacts", None)
        return values

    def submit(self) -> None:
        values = self.values()
        if not values.get("files") and not values.get("artifacts"):
            self.query_one("#form-status", Static).update(
                t(
                    "Enter file paths or select saved images.",
                    "请填写文件路径或勾选已保存的图片。",
                )
            )
            return
        super().submit()

    def _refill(self) -> None:
        """Everything ticked: a sheet is normally of every output the session has.

        A sheet's sources must belong to one session, so the list is replaced rather than
        merged when the session field names another one.
        """
        lister = self.query_one("#artifacts", SelectionList)
        # set_options keeps the previous ticks, which would name another session's artifacts.
        lister.clear_options()
        lister.add_options(
            [
                Selection(Text(f"[x] {label}"), value, True)
                for label, value in self.artifacts_for(self.field_value("session"))
            ]
        )

    def on_select_changed(self, event: Select.Changed) -> None:
        super().on_select_changed(event)
        if str(event.select.id or "") == "session-choice":
            self._refill()

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "session":
            self._refill()
        elif event.input.id == "files":
            self.query_one("#artifacts", SelectionList).disabled = bool(event.value.strip())


class CreationForm(ChoiceForm):
    """Choose a saved endpoint and its model without changing saved defaults."""

    prompt_type = ImagePrompt
    BINDINGS = [Binding("f6", "paste_image", t("Paste image", "粘贴图片"))]

    def action_paste_image(self) -> None:
        if self.images is not None:
            self.images.action_paste_image()

    def __init__(
        self,
        title: str,
        fields: list[tuple[str, str, str]],
        *,
        profiles: list[dict[str, Any]],
        models: dict[str, list[str]],
        optional: set[str] | None = None,
        fetch_models: Callable[[str], list[str]] | None = None,
        add_profile: Callable[[], None] | None = None,
        artifacts: list[tuple[str, str]] | None = None,
        edit_inputs: list[str] | None = None,
        vibe_action: Callable[[str], None] | None = None,
        operation: str = "generate",
    ) -> None:
        self.fetch_models = fetch_models
        self.add_profile = add_profile
        self.artifacts = artifacts or []
        self.images = (
            EditInputs(edit_inputs, self.artifacts, operation) if edit_inputs is not None else None
        )
        self.vibe_action = vibe_action
        self.operation = operation
        self.request_version = 0
        self.profiles = {str(row["id"]): row for row in profiles}
        self.models = models
        self.initial_profile = dict((name, value) for name, _, value in fields).get("profile", "")
        present = {field for field, _, _ in fields}
        self.geometry_fields = [name for name in GEOMETRY if name in present]
        self.geometry = self._geometry_values(self.initial_profile)
        super().__init__(
            title,
            fields,
            optional=optional,
            submit_label=t("Run · Ctrl+Enter", "执行 · Ctrl+Enter")
            if self.images is not None
            else None,
            choices={
                "profile": [
                    (
                        f"{row.get('name') or identity} · {row.get('provider', '')} ({identity})",
                        identity,
                    )
                    for identity, row in self.profiles.items()
                ],
                "delivery": [
                    (t("Run now", "直接执行"), "run"),
                    (t("Offline preview", "仅预览"), "dry_run"),
                    (t("Review before running", "先审批"), "plan_only"),
                    (t("Queue", "入队"), "async"),
                ],
                **{
                    name: [(value, value) for value in values]
                    for name, values in self.geometry.items()
                    if name in self.geometry_fields
                },
            },
            custom=set(self.geometry_fields),
        )

    def field_choices(self, name: str, default: str) -> ComposeResult:
        if name == "profile" and self.images is not None:
            yield self.images
        if name == "model":
            yield Static(t("Model", "模型"))
            yield Select[str](
                [(t("Custom / manual input", "自定义 / 手动输入"), "custom")],
                value="custom",
                id="model-choice",
                allow_blank=False,
            )

    def extra_fields(self) -> ComposeResult:
        from imagen_cli.providers.novelai_parameters import PARAMETER_KINDS

        # The shared table defines every numeric/boolean/structured prompt field.
        if "prompt" in {name for name, _, _ in self.fields}:
            yield Static(
                t(
                    "NovelAI: tested offline. Check model support with your endpoint. "
                    "Vibe preparation requires separate approval and may cost money.",
                    "NovelAI 已通过离线测试。请确认端点支持所选模型。"
                    "Vibe 预处理需单独批准，可能收费。",
                ),
                classes="nai-field",
            )
            for name, kind in PARAMETER_KINDS.items():
                if name in {"size", "count", "n_samples"}:
                    continue
                yield Static(f"{name} ({kind})", classes="nai-field")
                yield Input(placeholder=kind, id="nai_" + name, classes="nai-field")
            for name, options in (
                ("primary", self.artifacts),
                ("reference", self.artifacts),
                (
                    "role",
                    [
                        ("Vibe inspiration / 灵感", "vibe"),
                        ("Precise guidance / 精确参考", "precise"),
                    ],
                ),
                (
                    "ref_mode",
                    [
                        ("Character / 角色", "character"),
                        ("Character and style / 角色与风格", "character&style"),
                    ],
                ),
            ):
                if name == "primary" and self.images is not None:
                    continue
                yield Static(t("Explicit " + name, "显式选择 " + name), classes="nai-field")
                yield Select[str](options, id="nai_" + name, classes="nai-field")
            yield Static(
                t(
                    "Ordered references (advanced): JSON artifact IDs + aligned role/settings. "
                    "Overrides single reference; paths are refused.",
                    "多图有序参考（高级）：JSON 产物 ID 列表及对应角色/设置。覆盖单图；拒绝路径。",
                ),
                classes="nai-field",
            )
            yield Input(placeholder='["art_…", "art_…"]', id="nai_references", classes="nai-field")
            yield Input(
                placeholder='[{"kind":"vibe","settings":{"strength":0.5}}]',
                id="nai_reference_options",
                classes="nai-field",
            )
            for name in ("strength", "information_extracted", "fidelity"):
                yield Static("Reference / 参考 " + name, classes="nai-field")
                yield Input(placeholder="0..1", id="nai_ref_" + name, classes="nai-field")
            yield Static(
                t(
                    "Prepare: review source/model/extraction/destination, then approve digest. "
                    "Exact successful cache is reused without another encoding request; "
                    "status never sends.",
                    "预处理：审阅源图/模型/提取率/目标后单独批准摘要。精确匹配成功缓存直接复用，不再编码；状态查询不会发送。",
                ),
                classes="nai-field",
            )
            for action, label in (
                ("plan", "Prepare / reuse review · 预处理/复用审阅"),
                ("execute", "Approve preparation digest · 批准预处理摘要"),
                ("status", "Preparation status · 预处理状态"),
            ):
                yield Button(label, id="nai-vibe-" + action, classes="nai-field")
        if not self.profiles and self.add_profile:
            yield Button(t("Add a provider first", "先添加 provider"), id="add-profile")
        if self.fetch_models:
            yield Button(
                t("Fetch models for selected profile", "获取所选 profile 的模型"), id="fetch-models"
            )
        yield Static(
            t(
                "Choose a model; select Custom for a manual ID. Changes apply only here.",
                "优先选择模型；选择“自定义”可手输 ID，仅对本次表单生效。",
            )
        )

    def on_mount(self) -> None:
        super().on_mount()
        self._models(self.initial_profile, reset=False)
        self._novelai_fields()
        if self.images is not None:
            self.query_one("#label-prompt", Static).update(t("Prompt", "提示词"))
            self.query_one("#label-profile", Static).update(t("Profile", "端点"))
            if self.query("#label-delivery"):
                self.query_one("#label-delivery", Static).update(t("Submission", "提交方式"))
            if self.query("#label-count"):
                self.query_one("#label-count", Static).update(t("Outputs", "输出张数"))
            self._edit_route()

    def _edit_route(self) -> None:
        if self.images is None:
            return
        row = self.profiles.get(self.field_value("profile"), {})
        self.images.set_route(
            str(row.get("provider", "")),
            str(row.get("family", "")),
            self.field_value("model").strip() or str(row.get("model_default", "")),
        )

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "model":
            self._edit_route()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if isinstance(event.input, ImagePrompt) and event.input.attach(event.value):
            event.input.value = ""
            event.prevent_default()
            event.stop()

    def _novelai_fields(self, *, clear: bool = False) -> None:
        enabled = self.profiles.get(self.initial_profile, {}).get("provider") == "novelai"
        for widget in self.query(".nai-field"):
            widget.display = enabled
            if clear and isinstance(widget, Input):
                widget.value = ""
            elif clear and isinstance(widget, Select):
                widget.value = Select.NULL

    def values(self) -> dict[str, str]:
        values = super().values()
        if self.images is not None and self.images.sources:
            values["inputs"] = json.dumps(self.images.sources)
        if self.profiles.get(self.initial_profile, {}).get("provider") == "novelai":
            for widget in self.query(".nai-field"):
                if isinstance(widget, Input) and widget.value:
                    values[str(widget.id)] = widget.value
                elif isinstance(widget, Select) and isinstance(widget.value, str):
                    values[str(widget.id)] = widget.value
        return values

    def _models(self, identity: str, *, reset: bool) -> None:
        default = str(self.profiles.get(identity, {}).get("model_default") or "")
        current = default if reset else self.query_one("#model", Input).value
        choices = list(dict.fromkeys([default, *self.models.get(identity, [])]))
        selector = self.query_one("#model-choice", Select)
        selector.set_options(
            [(m, m) for m in choices if m]
            + [
                (t("Custom / manual input", "自定义 / 手动输入"), "custom"),
            ]
        )
        if reset:
            self.query_one("#model", Input).value = default
        selector.value = current if current and current in choices else "custom"
        self.custom_input("model", selector.value == "custom")

    def _geometry_values(self, identity: str) -> dict[str, tuple[str, ...]]:
        """Documented values the selected route takes, as Select candidates only."""
        row = self.profiles.get(identity) or {}
        table = (
            specs(
                str(row.get("provider", "")),
                str(row.get("family", "")),
                str(row.get("model_default", "")),
            )
            or ()
        )
        return {
            name: next((spec.values for spec in table if spec.name == name), ())
            for name in (*GEOMETRY, "size")
        }

    def _refresh_geometry(self, identity: str) -> None:
        self.geometry = self._geometry_values(identity)
        for name in self.geometry_fields:
            selector = self.query_one(f"#{name}-choice", Select)
            selector.set_options(
                [
                    *((value, value) for value in self.geometry[name]),
                    (t("Custom / manual input", "自定义 / 手动输入"), "custom"),
                ]
            )
            selector.value = "custom"
        if "size" in {field for field, _, _ in self.fields} and not self.geometry["size"]:
            # A pixel size the new route cannot send would only fail at plan time.
            self.query_one("#size", Input).value = ""

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.select.id == "profile":
            identity = event.value if isinstance(event.value, str) else ""
            if identity != self.initial_profile:
                self.initial_profile = identity
                self._models(identity, reset=True)
                self._refresh_geometry(identity)
                for name in (*GEOMETRY,):
                    if name in {field for field, _, _ in self.fields}:
                        self.query_one("#" + name, Input).value = ""
                self._novelai_fields(clear=True)
                self._edit_route()
        elif event.select.id == "model-choice" and isinstance(event.value, str):
            self.custom_input("model", event.value == "custom")
            if event.value != "custom":
                self.query_one("#model", Input).value = event.value
        else:
            super().on_select_changed(event)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if str(event.button.id).startswith("nai-vibe-") and self.vibe_action:
            event.stop()
            action = str(event.button.id).removeprefix("nai-vibe-")
            self.action_cancel()
            # Open on the app message pump after dismissal, so the result callback
            # belongs to the live app rather than this closing form.
            self.app.call_later(self.vibe_action, action)
        elif event.button.id == "add-profile" and self.add_profile:
            self.action_cancel()
            self.add_profile()
        elif event.button.id == "fetch-models" and self.fetch_models:
            identity = self.values().get("profile", "")
            if identity:
                self.request_version += 1
                self._fetch(identity, self.request_version)
        else:
            super().on_button_pressed(event)

    @work(thread=True, exclusive=True)
    def _fetch(self, identity: str, version: int) -> None:
        try:
            models = self.fetch_models(identity) if self.fetch_models else []
            message = t(f"{len(models)} models", f"{len(models)} 个模型")
        except Exception:
            models = []
            message = t("Fetch failed; manual model ID is available", "获取失败；仍可手输模型 ID")
        self.app.call_from_thread(self._fetched, identity, version, models, message)

    def _fetched(self, identity: str, version: int, models: list[str], message: str) -> None:
        if not self.is_mounted or version != self.request_version:
            return
        if self.values().get("profile") != identity:
            return
        self.models[identity] = models
        self._models(identity, reset=False)
        self.query_one("#form-status", Static).update(message)

    def submit(self) -> None:
        values = self.values()
        if self.images is not None:
            if self.images.pasting:
                return
            if values.get("profile") not in self.profiles:
                self.query_one("#form-status", Static).update(t("Choose a profile", "请选择端点"))
                self.query_one("#add-profile" if self.query("#add-profile") else "#profile").focus()
                return
            self._edit_route()
            if self.operation == "edit" and not self.images.sources:
                self.query_one("#form-status", Static).update(
                    t("Add an input image first", "请先添加输入图")
                )
                self.query_one("#edit-file").focus()
                return
            if len(self.images.sources) > self.images.maximum:
                self.query_one("#profile" if not self.images.maximum else "#edit-inputs").focus()
                return
        try:
            if self.profiles.get(values.get("profile", ""), {}).get("provider") == "novelai":
                from .novelai_forms import parameters, reference

                if values.get("size") and (values.get("nai_width") or values.get("nai_height")):
                    self.query_one("#form-status", Static).update(
                        t("size conflicts with width/height", "size 与 width/height 冲突")
                    )
                    return
                parameters(
                    values,
                    operation=creation_operation(
                        self.operation, bool(values.get("inputs") or values.get("nai_primary"))
                    ),
                    model=values.get("model", ""),
                )
                reference(values)
            if "count" in values and int(values["count"]) < 1:
                raise ValueError("count must be positive")
        except ValueError as error:
            from imagen_cli.providers.novelai_parameters import PARAMETER_KINDS

            field = next(
                (
                    name
                    for name in PARAMETER_KINDS
                    if str(error).startswith(f"Invalid JSON in {name} /")
                ),
                None,
            )
            message = (
                t(f"Invalid JSON in {field}", f"{field} JSON 格式错误")
                if field
                else t(
                    "Check count, typed NovelAI parameters and aligned reference roles/settings",
                    "请检查数量、NovelAI 类型参数及对齐的参考角色/设置",
                )
            )
            self.query_one("#form-status", Static).update(message)
            return
        super().submit()
