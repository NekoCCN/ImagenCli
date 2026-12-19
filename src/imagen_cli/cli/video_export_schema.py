"""Localized video export arguments and successful result data."""

from typing import Any

from imagen_cli.application.video_export import INTEGER_FIELDS, LIMITS, MUXERS
from imagen_cli.i18n import t


def input_schema() -> dict[str, Any]:
    descriptions = {
        "width": t("Fit within this width (px).", "限制宽度（像素）。"),
        "height": t("Fit within this height (px).", "限制高度（像素）。"),
        "max_edge": t("Limit longest edge (px).", "限制最长边（像素）。"),
        "percent": t("Scale by percentage.", "按百分比缩放。"),
        "crf": t("Lower means higher quality; not for GIF.", "越低画质越高，GIF 不适用。"),
        "fps": t("Output frames per second.", "输出帧率。"),
        "start": t("Start offset in seconds.", "起始位置（秒）。"),
        "duration": t("Clip length in seconds.", "截取时长（秒）。"),
    }
    properties: dict[str, Any] = {
        "file": {"type": "string", "minLength": 1, "description": t("Local video.", "本地视频。")},
        "to": {
            "type": "string",
            "minLength": 1,
            "description": t("New output path.", "新文件路径。"),
        },
        "format": {
            "type": "string",
            "enum": list(MUXERS),
            "description": t("Defaults to output extension.", "默认按输出扩展名推断。"),
        },
        "mute": {"type": "boolean", "description": t("Remove audio.", "移除音频。")},
        "enlarge": {"type": "boolean", "description": t("Allow upscaling.", "允许放大。")},
    }
    for name, (low, high) in LIMITS.items():
        properties[name] = {
            "type": "integer" if name in INTEGER_FIELDS else "number",
            "minimum": low,
            "maximum": high,
            "description": descriptions[name],
        }
    return {
        "type": "object",
        "properties": properties,
        "required": ["file", "to"],
        "additionalProperties": False,
    }


def output_schema() -> dict[str, Any]:
    properties = {
        "mode": {"type": "string", "const": "file"},
        "provider": {"type": "string", "const": "local"},
        "stored": {"type": "boolean", "const": False},
        "source": {"type": "string", "description": t("Source path.", "源路径。")},
        "path": {"type": "string", "description": t("Output path.", "输出路径。")},
        "bytes": {"type": "integer", "minimum": 1},
        "sha256": {"type": "string", "pattern": "^[a-f0-9]{64}$"},
        "format": {"type": "string", "enum": list(MUXERS)},
        "width": {"type": "integer", "minimum": 2},
        "height": {"type": "integer", "minimum": 2},
    }
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }
