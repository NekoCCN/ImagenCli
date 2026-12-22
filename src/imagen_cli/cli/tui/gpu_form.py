"""Endpoint requirements and deployment choices share the command form's controls."""

from __future__ import annotations

from collections.abc import Callable

from textual.widgets import Input, Select

from imagen_cli.application import remote_service
from imagen_cli.application.gpu import GPU_CHOICES, gpu_choices
from imagen_cli.i18n import t

from .forms import ChoiceForm


class GPUForm(ChoiceForm):
    def __init__(
        self,
        title: str,
        fields: list[tuple[str, str, str]],
        *,
        choices: dict[str, list[tuple[str, str]]],
        custom: set[str],
        optional: set[str],
        validate_values: Callable[[dict[str, str]], None],
        command: str = "",
    ) -> None:
        self.deployment = "remote_gpu" not in choices
        self.target = "vendor" if self.deployment else "remote"
        self.previous: str | None = None
        if self.deployment:
            # Keep the open-ended Modal CLI option alongside the suggested models.
            choices["modal_gpu"] = [
                *((gpu, gpu) for gpu in GPU_CHOICES["modal"]),
                (t("Custom / manual input", "自定义 / 手动输入"), "custom"),
            ]
            fields = [*fields, ("modal_gpu_custom", t("GPU specification", "GPU 规格"), "")]
            order = ["vendor", "modal_gpu", "modal_gpu_custom", "salad_gpu"]
            fields.sort(
                key=lambda field: order.index(field[0]) if field[0] in order else len(order)
            )
            optional = optional | {"modal_gpu_custom"}
        else:
            self.endpoints = {n: gpu_choices(r) for n, r in remote_service.remotes().items()}
            choices["remote"] = [
                (t("Local", "本机"), ""),
                *((n, n) for n in sorted(self.endpoints)),
            ]
            choices["remote_gpu"] = []
        super().__init__(
            title,
            fields,
            choices=choices,
            custom=custom,
            optional=optional,
            validate_values=validate_values,
            submit_label=t("Run", "执行"),
            command=command,
        )

    def on_mount(self) -> None:
        super().on_mount()
        self._sync_target()

    def _sync_target(self) -> None:
        target = self.field_value(self.target)
        if target == self.previous:
            return
        if self.deployment:
            for vendor in ("modal", "salad"):
                name = vendor + "_gpu"
                selector = self.query_one("#" + name, Select)
                selector.prompt = t("Provider default", "使用供应商默认配置")
                if target != vendor:
                    selector.clear()
                self.custom_input(name, target == vendor)
            self._sync_custom()
        else:
            models = self.endpoints.get(target, ())
            selector = self.query_one("#remote_gpu", Select)
            selector.prompt = t("Any GPU (no requirement)", "不限 GPU 型号")
            selector.set_options((gpu, gpu) for gpu in models)
            selector.display = bool(models)
            self.query_one("#label-remote_gpu").display = bool(models)
            if self.previous:
                self.query_one("#accept_remote", Input).value = ""
        self.previous = target

    def _sync_custom(self) -> None:
        manual = self.field_value("modal_gpu") == "custom"
        self.custom_input("modal_gpu_custom", manual)
        if not manual:
            self.query_one("#modal_gpu_custom", Input).value = ""

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.value != event.select.value:
            return
        if event.select.id == self.target:
            self._sync_target()
        elif event.select.id == "modal_gpu":
            self._sync_custom()
        else:
            super().on_select_changed(event)

    def values(self) -> dict[str, str]:
        self._sync_target()
        values = super().values()
        if self.deployment:
            custom = values.pop("modal_gpu_custom")
            if values["modal_gpu"] == "custom":
                values["modal_gpu"] = custom
        return values
