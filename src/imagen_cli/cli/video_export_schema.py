"""Localized video export arguments and successful result data."""

from typing import Any

from imagen_cli.application.superres import PROVIDERS
from imagen_cli.application.video_export import INTEGER_FIELDS, LIMITS, MUXERS, SR_MODELS, SR_TILE
from imagen_cli.i18n import t


def library_options() -> dict[str, Any]:
    return {
        "artifact": {
            "type": "string",
            "pattern": "^art_[0-9a-f]{32}$",
            "description": t("Published artifact instead of --file.", "库内产物，与 --file 互斥。"),
        },
        "session": {
            "type": "string",
            "minLength": 1,
            "description": t("Destination session ID.", "目标会话 ID。"),
        },
        "store": {
            "type": "boolean",
            "description": t(
                "Use --store --session ID --format FMT instead of --to.",
                "入库用 --store --session ID --format 格式，与 --to 互斥。",
            ),
        },
    }


def destinations(image: bool = False) -> list[dict[str, Any]]:
    local: list[dict[str, Any]] = [{"required": ["to"]}]
    if image:
        local.append({"required": ["file", "format"]})
    return [
        {
            "required": ["store", "session", "format"],
            "properties": {"store": {"const": True}},
            "not": {"required": ["to"]},
        },
        {
            "properties": {"store": {"const": False}},
            "not": {"required": ["session"]},
            "anyOf": local,
        },
    ]


def input_schema() -> dict[str, Any]:
    descriptions = {
        "width": t("Fit within this width (px).", "限制宽度（像素）。"),
        "height": t("Fit within this height (px).", "限制高度（像素）。"),
        "max_edge": t("Limit longest edge (px).", "限制最长边（像素）。"),
        "percent": t("Scale by percentage.", "按百分比缩放。"),
        "crf": t("Lower means higher quality; not for GIF.", "越低画质越高，GIF 不适用。"),
        "fps": t(
            "Output frames per second. Drops or repeats frames unless --interpolate is set.",
            "输出帧率。默认丢帧或重复帧，配合 --interpolate 可运动补帧。",
        ),
        "start": t("Start offset in seconds.", "起始位置（秒）。"),
        "duration": t("Clip length in seconds.", "截取时长（秒）。"),
    }
    properties: dict[str, Any] = {
        **library_options(),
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
        "superres": {
            "type": "string",
            "enum": list(SR_MODELS),
            "description": t(
                "Installed SR model before resize. Constant fps (source average by default).",
                "缩放前逐帧超分，使用已安装模型，按固定帧率输出（默认源平均帧率）。",
            ),
        },
        "accept": {
            "type": "boolean",
            "description": t("Accept the model license for this run.", "本次接受模型许可。"),
        },
        "backend": {
            "type": "string",
            "enum": list(PROVIDERS),
            "description": t("SR backend (default: automatic).", "超分后端（默认自动）。"),
        },
        "tile": {
            "type": "integer",
            "minimum": SR_TILE[0],
            "maximum": SR_TILE[1],
            "description": t(
                "SR tile (default 256; fixed models override).",
                "超分分块，默认 256，固定尺寸模型优先。",
            ),
        },
        "enlarge": {"type": "boolean", "description": t("Allow upscaling.", "允许放大。")},
        "temporal_sr": {
            "type": "boolean",
            "description": t(
                "Blend stable detail across upscaled frames.", "跨帧融合超分后静止区域的细节。"
            ),
        },
        "temporal_denoise": {
            "type": "boolean",
            "description": t(
                "Reduce noise with adaptive temporal averaging (atadenoise, 9 frames).",
                "时域降噪，使用 9 帧自适应平均（atadenoise）。",
            ),
        },
        "deflicker": {
            "type": "boolean",
            "description": t(
                "Smooth luminance flicker between adjacent frames (deflicker).",
                "去闪烁，按相邻两帧平均亮度平滑明暗变化（deflicker）。",
            ),
        },
        "interpolate": {
            "type": "boolean",
            "description": t(
                "Motion interpolation (minterpolate); requires --fps and input of at least 16x16.",
                "运动补帧（minterpolate），需指定 --fps，输入至少 16×16。",
            ),
        },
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
        "oneOf": [{"required": ["file"]}, {"required": ["artifact"]}],
        "anyOf": destinations(),
        "if": {"required": ["interpolate"], "properties": {"interpolate": {"const": True}}},
        "then": {"required": ["fps"]},
        "allOf": [
            {
                "if": {"required": ["superres"]},
                "then": {"required": ["accept"], "properties": {"accept": {"const": True}}},
                "else": {
                    "not": {
                        "anyOf": [
                            {"required": [k]} for k in ("accept", "backend", "tile", "temporal_sr")
                        ]
                    }
                },
            }
        ],
        "additionalProperties": False,
    }


def output_schema() -> dict[str, Any]:
    properties = {
        "mode": {"type": "string", "const": "file"},
        "provider": {"type": "string", "const": "local"},
        "stored": {"type": "boolean"},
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
        "properties": {**properties, "artifact": {"type": "object"}, "session": {"type": "string"}},
        "required": list(properties),
        "if": {"properties": {"stored": {"const": True}}},
        "then": {"required": ["session", "artifact"]},
        "additionalProperties": False,
    }
