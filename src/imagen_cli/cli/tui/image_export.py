"""Local media export, using the command schema's choices and defaults."""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

from rich.filesize import decimal
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Button, Input, Select, Static

from imagen_cli.application.image_export import ANIMATION_FORMATS, FORMATS, LOSSY
from imagen_cli.cli.registry import discover
from imagen_cli.cli.renderers import data_error, error_message
from imagen_cli.i18n import t

from .forms import ChoiceForm


def export_title(status: str, command: str) -> str:
    if command == "video export":
        if status == "succeeded":
            return t("Video export complete", "视频导出完成")
        return t("Video export failed", "视频导出失败")
    if status == "succeeded":
        return t("Image export complete", "图片导出完成")
    if status == "partial_success":
        return t("Some images failed to export", "部分图片导出失败")
    return t("Image export failed", "图片导出失败")


def _size_change(item: dict[str, Any]) -> str:
    saved = item["saved_percent"]
    label = t("Saved ", "节省 ") if saved >= 0 else t("Larger by ", "增大 ")
    return f"{label}{abs(saved):.2f}%"


def export_lines(status: str, data: dict[str, Any]) -> list[str]:
    if data.get("mode") == "directory":
        ok, failed = data["succeeded"], data["failed"]
        lines = [
            t(f"Exported: {ok} · Failed: {failed}", f"成功：{ok} · 失败：{failed}"),
            str(data["path"]),
        ]
        for item in data["items"]:
            if not item["ok"]:
                lines.append(f"{item['source']}: {item['error']}")
            elif "saved_percent" in item:
                lines.append(f"{item['path']} · {_size_change(item)}")
        return lines
    if status == "succeeded":
        size = decimal(data["bytes"])
        if data.get("input_bytes"):
            size = f"{decimal(data['input_bytes'])} → {size}"
        details = [
            str(data["format"]).upper(),
            f"{data['width']}×{data['height']}",
            size,
        ]
        if data.get("quality") is not None:
            details.append(t("Quality ", "质量 ") + str(data["quality"]))
        lines = [" · ".join(details)]
        if "saved_percent" in data:
            lines.append(_size_change(data))
        if data.get("stored"):
            artifact = data.get("artifact") or {}
            identity = artifact.get("id") if isinstance(artifact, dict) else artifact
            return [*lines, t("Library · ", "库 · ") + str(identity or data.get("artifact_id", ""))]
        return [*lines, str(data["path"])]
    if status == "not_found":
        return [t("Session image not found.", "找不到会话产物。")]
    detail = data_error(data)
    message = error_message(detail) or data.get("message")
    if not message and isinstance(detail, dict):
        message = detail.get("message")
    return [str(message or t("Check the source and destination.", "请检查来源和输出路径。"))]


class ExportForm(ChoiceForm):
    """Shared file, format and resize controls. Submit only applicable CLI fields."""

    command: str
    formats: dict[str, str]
    hint: str

    def __init__(
        self, *args: Any, routed: bool = False, library: bool = False, **kwargs: Any
    ) -> None:
        super().__init__(*args, **kwargs)
        self.routed = routed
        self.library = library

    def compose(self) -> ComposeResult:
        self.specs = discover(self.command)["input_schema"]["properties"]
        self.defaults = {key: value for key, _, value in self.fields}
        self.defaults.setdefault("to", "")
        self.defaults.setdefault("artifact", "")
        self.choices["resize"] = [
            (t("Original size", "原始尺寸"), "original"),
            (t("Percentage", "按百分比"), "percent"),
            (t("Width and/or height", "按宽度或高度，或同时指定"), "dimensions"),
            (t("Limit longest edge", "限制最长边"), "max_edge"),
        ]
        self.defaults["resize"] = "original"
        self.choices["format"] = [
            (t("From output extension", "按输出扩展名推断"), "auto"),
            *((value.upper(), value) for _, value in self.choices["format"]),
        ]
        self.defaults["format"] = self.defaults["format"] or "auto"
        for key, spec in self.specs.items():
            if spec.get("type") == "boolean" and key in self.defaults:
                self.choices[key] = [(t("No", "否"), "false"), (t("Yes", "是"), "true")]
                self.defaults[key] = self.defaults[key] or "false"
        self.hints = {
            "width": t("Auto if height set", "仅填高度时自动计算"),
            "height": t("Auto if width set", "仅填宽度时自动计算"),
        }
        self.labels = self.media_fields()
        if self.library:
            self.labels.pop("to")
            self.hint = t(
                "Only the result is added to the current session.",
                "只将结果存入当前会话，原件不变。",
            )
            self.choices["format"] = [
                pair for pair in self.choices["format"] if pair[1] not in {"pdf", "qoi"}
            ]
            self.choices["format"][0] = (t("Choose a format", "请选择格式"), "auto")
        if self.routed:
            location = t("Library", "库") if self.library else t("Local", "本机")
            self.heading += "  →  " + location
            if self.defaults["artifact"]:
                self.labels = {"artifact": t("Library", "库"), **self.labels}
                self.labels.pop("file")
                self.labels.pop("source", None)
            else:
                self.labels.pop("artifact", None)
                if "source" in self.labels:
                    self.choices["source"] = self.choices["source"][: 1 if self.library else 2]
        self.labels.update(
            {
                "resize": t("Resize", "调整尺寸"),
                "percent": t("Scale (%)", "比例 (%)"),
                "max_edge": t("Long edge (px)", "最长边 (px)"),
                "width": t("Width (px)", "宽 (px)"),
                "height": t("Height (px)", "高 (px)"),
                "enlarge": t("Allow upscale", "允许放大"),
            }
        )
        if "fit" in self.specs:
            self.labels.update(fit=t("Fit", "适配方式"), resample=t("Resampling", "重采样"))
        with Vertical(classes="panel", id=self.command.replace(" ", "-")):
            yield Static(self.heading, classes="panel-title")
            with VerticalScroll(id="export-fields"):
                for key, label in self.labels.items():
                    with Horizontal(classes="field", id="row-" + key):
                        yield Static(label, classes="field-label", id="label-" + key)
                        default = self.defaults[key]
                        if key in self.choices:
                            manual = key == "artifact" and key in self.custom
                            options = list(self.choices[key])
                            if manual:
                                options.append((t("Manual ID", "手动输入标识"), "custom"))
                            yield Select[str](
                                options,
                                value=default or "custom",
                                allow_blank=False,
                                id="artifact-choice" if manual else key,
                            )
                        if key not in self.choices or key in self.custom:
                            yield Input(value=default, placeholder=self.hints.get(key, ""), id=key)
                            yield from self.guide_button(key)
            yield Static(self.hint, id="form-status", classes="panel-hint")
            with Horizontal(classes="dialog-actions"):
                yield Button(t("Export", "导出"), id="submit", variant="primary")
                yield Button(t("Cancel", "取消"), id="cancel")

    def media_fields(self) -> dict[str, str]:
        raise NotImplementedError

    def media_active(self, extension: str) -> set[str]:
        raise NotImplementedError

    def on_mount(self) -> None:
        self._sync_fields()
        self.call_after_refresh(self._focus_first_field)

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id in {"to", "width", "height"}:
            self._sync_fields()

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.select.id == "source":
            selector = self.query_one("#format", Select)
            value = selector.value
            options = self.choices["format"]
            if event.value == "directory":
                options = [(t("Choose a format", "请选择格式"), "auto"), *options[1:]]
            selector.set_options(options)
            selector.value = value
        self._sync_fields()

    def _sync_fields(self) -> None:
        resize = self.field_value("resize")
        extension = self.field_value("format")
        if extension == "auto" and self._source() != "directory" and not self.library:
            extension = Path(self.field_value("to").strip()).suffix[1:].lower()
        active = {self._source(), "to", "format", "resize"} | self.media_active(extension)
        if resize != "original":
            if "resample" in self.specs:
                active.add("resample")
            if resize != "max_edge":
                active.add("enlarge")
            if resize == "dimensions":
                active.update(("width", "height"))
                if (
                    "fit" in self.specs
                    and self.field_value("width").strip()
                    and self.field_value("height").strip()
                ):
                    active.add("fit")
            else:
                active.add(resize)
        for key in self.labels:
            self.query_one("#row-" + key).display = key in active
        self.active_fields = active

    def _source(self) -> str:
        if self.routed and self.defaults["artifact"]:
            return "artifact"
        return self.field_value("source") if "source" in self.labels else "file"

    def values(self) -> dict[str, str]:
        self._sync_fields()
        values = {key: self.field_value(key).strip() for key in self.labels if key in self.specs}
        if values["format"] == "auto":
            values.pop("format")
        return {key: value for key, value in values.items() if key in self.active_fields and value}

    def submit(self) -> None:
        values = self.values()
        source, resize = self._source(), self.field_value("resize")
        required = self.required_fields(values)
        if resize == "dimensions" and not ("width" in values or "height" in values):
            self._invalid("width", t("Enter width or height.", "请输入宽度或高度。"))
            return
        if resize in {"percent", "max_edge"}:
            required.append(resize)
        for key in required:
            if key not in values:
                self._invalid(key, t("Required: ", "必填：") + self.labels[key])
                return
        if source != "directory" and "to" in values:
            suffix = Path(values["to"]).suffix[1:].lower()
            if not (suffix or "format" in values):
                self._invalid("format", t("Choose an output format.", "请选择输出格式。"))
                return
            if suffix and (
                suffix not in self.formats
                or self.formats[suffix] != self.formats[values.get("format", suffix)]
            ):
                self._invalid(
                    "to",
                    t("Check the output extension and format.", "请检查输出扩展名与格式是否匹配。"),
                )
                return
        for key, raw in values.items():
            spec = self.specs[key]
            if spec.get("type") in {"integer", "number"}:
                try:
                    number = int(raw) if spec["type"] == "integer" else float(raw)
                except ValueError:
                    number = math.nan
                if not (
                    number > spec.get("exclusiveMinimum", -math.inf)
                    and spec.get("minimum", 0) <= number <= spec.get("maximum", math.inf)
                    and number != math.inf
                ):
                    self._invalid(key, t("Invalid value: ", "数值无效：") + self.labels[key])
                    return
        if self.media_valid(values):
            super().submit()

    def required_fields(self, values: dict[str, str]) -> list[str]:
        return [name for name, _, _ in self.fields if name not in self.optional]

    def media_valid(self, values: dict[str, str]) -> bool:
        raise NotImplementedError

    def _invalid(self, key: str, message: str) -> None:
        self.query_one("#form-status", Static).update(message)
        self.query_one("#" + key).focus()


class ImageExportForm(ExportForm):
    command = "image export"
    formats = FORMATS

    def media_fields(self) -> dict[str, str]:
        self.hint = t(
            "Auto-orient · strip metadata · new files only",
            "自动校正方向 · 清除元数据 · 仅新建文件",
        )
        self.choices["source"] = [
            (t("Local file", "本机文件"), "file"),
            (t("Batch · directory", "批量 · 目录"), "directory"),
            (t("Session image", "会话产物"), "artifact"),
        ]
        self.defaults["source"] = "artifact" if self.defaults["artifact"] else "file"
        self.choices["animated"] = [
            (t("Still image", "静态图片"), "false"),
            (t("All frames · GIF, PNG, WebP", "保留动画 · GIF、PNG、WebP"), "true"),
            (t("Extract one frame", "提取单帧"), "frame"),
        ]
        fits = {
            "contain": t("Fit inside", "等比缩放"),
            "cover": t("Fill and crop", "居中裁切"),
            "pad": t("Fit and pad", "补边"),
            "stretch": t("Stretch", "拉伸"),
        }
        self.choices["fit"] = [(f"{fits[key]} · {key}", key) for _, key in self.choices["fit"]]
        alpha = {
            "keep": t("Keep transparency", "保留透明度"),
            "extract": t("Export alpha as grayscale", "透明通道转灰度图"),
            "invert": t("Invert transparency", "反转透明度"),
            "remove": t("Make opaque", "移除透明度"),
            "red": t("Use red channel", "使用红色通道"),
            "green": t("Use green channel", "使用绿色通道"),
            "blue": t("Use blue channel", "使用蓝色通道"),
            "luma": t("Use luminance", "使用亮度"),
            "mask": t("Use a mask file", "使用蒙版文件"),
        }
        self.choices["alpha"] = [(alpha[key], key) for _, key in self.choices["alpha"]]
        self.hints.update(
            artifact="art_…",
            file=t("Image or animation path", "图片或动画路径"),
            directory=t("Folder of images", "图片所在目录"),
            background=t("#RRGGBB · flatten onto color", "#RRGGBB · 合成到纯色背景"),
            max_bytes=t("Optional · or set % below", "选填 · 与下方比例二选一"),
            max_percent=t("% of input bytes · up to 100", "占原文件大小的比例 · 最大 100"),
            alpha_mask=t("Mask path · match oriented size", "蒙版路径 · 匹配方向校正后尺寸"),
            opacity=t("0–100 · default 100", "0–100 · 默认 100"),
            frame=t("0 = first frame", "从 0 开始"),
            loop=t("0 = forever · blank keeps source", "0 无限循环 · 留空沿用原值"),
            duration_ms=t("Blank keeps original timing", "留空保留原始帧时长"),
        )
        return {
            "source": t("Source", "来源"),
            "file": t("Input file", "输入文件"),
            "directory": t("Input directory", "输入目录"),
            "recursive": t("Subdirectories", "包含子目录"),
            "artifact": t("Session image", "会话产物"),
            "to": t("Output", "输出"),
            "format": t("Format", "格式"),
            "animated": t("Animation", "动画模式"),
            "loop": t("Loop count", "循环次数"),
            "duration_ms": t("Frame time (ms)", "每帧时长 (ms)"),
            "frame": t("Frame index", "帧索引"),
            "lossless": t("Lossless WebP", "无损 WebP"),
            "quality": t("Quality 1–100", "质量 1–100"),
            "max_bytes": t("Max bytes", "字节上限"),
            "max_percent": t("Max size (%)", "文件上限 (%)"),
            "png_compression": t("PNG level 0–9", "PNG 压缩 0–9"),
            "alpha": t("Alpha channel", "透明通道"),
            "alpha_mask": t("Mask file", "蒙版文件"),
            "opacity": t("Opacity (%)", "不透明度 (%)"),
            "background": t("Background", "背景色"),
        }

    def media_active(self, extension: str) -> set[str]:
        source = self._source()
        placeholder = (
            t("Separate output directory", "独立输出目录")
            if source == "directory"
            else t("New file · blank: NAME.imagen.EXT", "新文件 · 留空：原名.imagen.扩展名")
            if source == "file"
            else t("New output file", "新建输出文件")
        )
        if not self.library:
            self.query_one("#to", Input).placeholder = placeholder
        active = {"source", "background", "alpha", "opacity", "animated"}
        if source == "directory":
            active.add("recursive")
        if "artifact" in self.custom:
            self.query_one("#artifact").display = self.field_value("artifact-choice") == "custom"
        if self.field_value("alpha") == "mask":
            active.add("alpha_mask")
        mode = self.field_value("animated")
        if mode == "true":
            active.update(("loop", "duration_ms"))
        elif mode == "frame":
            active.add("frame")
        fmt = FORMATS.get(extension)
        if fmt == "PNG":
            active.add("png_compression")
        if fmt == "WEBP":
            active.add("lossless")
        if fmt in LOSSY and not (fmt == "WEBP" and self.field_value("lossless") == "true"):
            active.update(("quality", "max_bytes", "max_percent"))
        return active

    def values(self) -> dict[str, str]:
        values = super().values()
        if self._source() == "artifact" and "artifact" in self.custom:
            choice = self.field_value("artifact-choice")
            if choice != "custom":
                values["artifact"] = choice
        if values["animated"] == "frame":
            values.pop("animated")
        return values

    def required_fields(self, values: dict[str, str]) -> list[str]:
        source = self._source()
        required = [source]
        if source != "file" and not self.library:
            required.append("to")
        if source == "directory" or "to" not in values:
            required.append("format")
        if values.get("alpha") == "mask":
            required.append("alpha_mask")
        if "frame" in self.active_fields:
            required.append("frame")
        return required

    def media_valid(self, values: dict[str, str]) -> bool:
        if "background" in values and not re.fullmatch(
            self.specs["background"]["pattern"], values["background"]
        ):
            self._invalid("background", t("Use #RRGGBB for background.", "背景色请使用 #RRGGBB。"))
            return False
        if "max_bytes" in values and "max_percent" in values:
            self._invalid("max_bytes", t("Choose bytes or %, not both.", "字节与比例只能选一个。"))
            return False
        if values.get("animated") == "true":
            extension = values.get("format") or Path(values["to"]).suffix[1:].lower()
            if FORMATS.get(extension) not in ANIMATION_FORMATS:
                self._invalid(
                    "format",
                    t("Animation needs GIF, PNG or WebP.", "动画请选择 GIF、PNG 或 WebP。"),
                )
                return False
        return True


class VideoExportForm(ExportForm):
    command = "video export"

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.select.id == "superres":
            self.query_one("#accept", Select).value = "false"
        super().on_select_changed(event)

    def values(self) -> dict[str, str]:
        values = super().values()
        if values.get("superres") == "off":
            values.pop("superres")
        if values.get("backend") == "auto":
            values.pop("backend")
        return values

    def required_fields(self, values: dict[str, str]) -> list[str]:
        return [self._source(), "format" if self.library else "to"]

    def media_fields(self) -> dict[str, str]:
        from imagen_cli.application.superres import MANIFEST, PROVIDERS
        from imagen_cli.application.video_export import SR_MODELS

        self.defaults.update(superres="off", backend="auto", accept="false")
        self.choices["superres"] = [
            (t("Off", "关闭"), "off"),
            *(
                (f"{model} ×{scale} · {MANIFEST[model]['license']}", model)
                for model, scale in SR_MODELS.items()
            ),
        ]
        self.choices["backend"] = [(t("Auto", "自动"), "auto"), *((k, k) for k in PROVIDERS)]
        self.hints["tile"] = t("32 to 512, default 256", "32 至 512，默认 256")
        self.formats = {key: key for key in self.specs["format"]["enum"]}
        self.hint = t(
            "Local FFmpeg · preserve aspect ratio · new files only",
            "本机 FFmpeg · 保持宽高比 · 仅新建文件",
        )
        self.hints.update(
            file=t("Local video path", "本机视频路径"),
            to=t("New file, e.g. clip.mp4", "新文件，例如 clip.mp4"),
            crf=t("0–51 · lower is higher quality", "0–51 · 越低画质越高"),
            fps=t("0.1–120 · blank keeps source rate", "0.1–120 · 留空沿用原帧率"),
            start=t("Seconds from the beginning", "距开头的秒数"),
            duration=t("Blank until end of video", "留空截取到视频末尾"),
        )
        return {
            "file": t("Input video", "输入视频"),
            "to": t("Output", "输出"),
            "format": t("Format", "格式"),
            "crf": t("Quality (CRF)", "画质 (CRF)"),
            "mute": t("Remove audio", "移除音频"),
            "fps": t("Frame rate", "帧率 (fps)"),
            "interpolate": t("Motion interpolation", "运动补帧"),
            "temporal_denoise": t("Temporal denoise", "时序降噪"),
            "deflicker": t("Deflicker", "去闪烁"),
            "superres": t("Local SR", "本机超分"),
            "temporal_sr": t("Stabilize SR", "超分稳帧"),
            "backend": t("SR backend", "超分后端"),
            "tile": t("SR tile", "超分分块"),
            "accept": t("Accept license", "本次接受许可"),
            "start": t("Start (s)", "开始 (秒)"),
            "duration": t("Duration (s)", "时长 (秒)"),
        }

    def media_active(self, extension: str) -> set[str]:
        active = {"fps", "start", "duration", "interpolate", "temporal_denoise", "deflicker"}
        active.add("superres")
        model = self.field_value("superres")
        if model != "off":
            from imagen_cli.application.superres import MANIFEST

            active.update(("backend", "accept", "temporal_sr"))
            if not MANIFEST[model].get("fixed_input"):
                active.add("tile")
        gif = extension == "gif"
        self.query_one("#fps", Input).placeholder = (
            t("0.1–120 · GIF default 12", "0.1–120 · GIF 默认 12") if gif else self.hints["fps"]
        )
        if not gif:
            active.update(("crf", "mute"))
        return active

    def media_valid(self, values: dict[str, str]) -> bool:
        if "superres" in values and values.get("accept") != "true":
            self._invalid("accept", t("Accept the model license first.", "请先确认模型许可。"))
            return False
        if values.get("interpolate") == "true" and not values.get("fps"):
            self._invalid("fps", t("Choose a target frame rate.", "补帧需要指定目标帧率。"))
            return False
        for key in ("file", "to"):
            path = values.get(key, "")
            if path.startswith(("//", "\\\\")) or "://" in path:
                self._invalid(key, t("Enter a local file path.", "请输入本机文件路径。"))
                return False
        return True
