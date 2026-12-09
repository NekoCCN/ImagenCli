"""Replicate-hosted matting: the model catalog, the approval digest, and the run.

Two rules shape this module:

* Nothing leaves the machine until ``--accept-api`` carries the digest of the
  exact request the user reviewed.
* A returned image that does not decode, or whose size disagrees with the
  source, is a failure — never a published artifact.
"""

from __future__ import annotations

import hashlib
import io
import json
import time
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from PIL import Image

import imagen_cli.providers.replicate as replicate
from imagen_cli.domain.primitive import new_id

__all__ = [
    "DEFAULT_MODEL",
    "MODELS",
    "REPLICATE_API_HOST",
    "describe",
    "digest",
    "run",
    "translate_parameters",
]

REPLICATE_API_HOST = "api.replicate.com"

DEFAULT_MODEL = "sprited/birefnet-toonout"

#: Editable per model: what the vendor exposes, what it costs, who licensed it.
MODELS: dict[str, dict[str, Any]] = {
    "sprited/birefnet-toonout": {
        "task": "matting",
        "category": "anime and line art",
        "license": "MIT",
        "source": "https://replicate.com/sprited/birefnet-toonout",
        "note": "ToonOut — a BiRefNet fine-tune for anime and cartoon cutouts",
        "implemented": True,
        "version": "35f7c78ef6338bf4cb94b41a83407ab44e2de7b436b8feafba547235d366a2bb",
        "parameter_style": "mask",
        "parameters": {
            "resolution": {"type": "integer", "minimum": 512, "maximum": 2048,
                           "default": 1024},
            "mask_blur": {"type": "integer", "minimum": 0, "maximum": 128,
                          "default": 0},
            "mask_offset": {"type": "integer", "minimum": -64, "maximum": 64,
                            "default": 0},
            "refine_fg": {"type": "boolean", "default": False},
        },
        "billing": "per-run",
        "cost_note": "vendor-priced per run; a 1 MP cutout typically costs "
                     "a few tenths of a cent",
    },
    "sprited/birefnet": {
        "task": "matting",
        "category": "general, ten BiRefNet variants",
        "license": "MIT",
        "source": "https://replicate.com/sprited/birefnet",
        "note": "Official variant set; this command always uses variant=general, "
                "precision=fp32, output_format=cutout",
        "implemented": True,
        "version": "21f2c4a9159af128ab9b9126401eebe7f8c5310841ed628b74a4c462df00da67",
        "parameter_style": "mask",
        "parameters": {
            "resolution": {"type": "integer", "minimum": 512, "maximum": 2048,
                           "default": 1024},
            "mask_blur": {"type": "integer", "minimum": 0, "maximum": 128,
                          "default": 0},
            "mask_offset": {"type": "integer", "minimum": -64, "maximum": 64,
                            "default": 0},
            "refine_fg": {"type": "boolean", "default": False},
        },
        "billing": "per-run",
        "cost_note": "vendor-priced per run; higher resolutions cost more",
    },
    "men1scus/birefnet": {
        "task": "matting",
        "category": "general",
        "license": "MIT",
        "source": "https://replicate.com/men1scus/birefnet",
        "note": "The most-used BiRefNet packaging; takes 'WIDTHxHEIGHT' resolution",
        "implemented": True,
        "version": "f74986db0355b58403ed20963af156525e2891ea3c2d499bfbfb2a28cd87c5d7",
        "parameter_style": "resolution_label",
        "parameters": {
            "resolution": {"type": "integer", "minimum": 512, "maximum": 2048,
                           "default": 1024},
        },
        "billing": "per-run",
        "cost_note": "vendor-priced per run",
    },
    "m-kunz/birefnet_portrait": {
        "task": "matting",
        "category": "portraits",
        "license": "MIT",
        "source": "https://replicate.com/m-kunz/birefnet_portrait",
        "note": "Portrait-tuned BiRefNet; only the image is sent, the model's own "
                "defaults decide masks and sizing",
        "implemented": True,
        "version": "67e9d8d9e625ad68308740f5a0ed2b7dd1b5a94daa6c46eca1d08ea9313f4486",
        "parameter_style": "none",
        "parameters": {},
        "billing": "per-run",
        "cost_note": "vendor-priced per run",
    },
    "sprited/birefnet-video": {
        "task": "matting",
        "category": "video",
        "license": "MIT",
        "source": "https://replicate.com/sprited/birefnet-video",
        "note": "Video cutouts are out of scope; listed so the gap is visible",
        "implemented": False,
        "version": None,
        "parameter_style": "mask",
        "parameters": {},
        "billing": "per-second",
        "cost_note": "vendor-priced per second of video",
    },
}


def describe(model: str) -> dict[str, Any]:
    return MODELS[model]


def _failure(kind: str, detail: str) -> dict[str, Any]:
    return {"error": {"type": kind, "detail": detail}}


def digest(source_sha256: str, model: str, parameters: Mapping[str, Any]) -> str:
    """Bind the exact request: source bytes, model and every non-default parameter."""
    payload = {
        "source_sha256": source_sha256,
        "model": model,
        "parameters": {key: value for key, value in parameters.items()
                       if value is not None},
        "target": REPLICATE_API_HOST,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def translate_parameters(model: str, parameters: Mapping[str, Any]) -> dict[str, Any]:
    """Map our one parameter vocabulary onto what this vendor model accepts."""
    style = describe(model)["parameter_style"]
    given = {key: value for key, value in parameters.items() if value is not None}
    if style == "none":
        return {}
    if style == "resolution_label":
        resolution = given.get("resolution")
        return {} if resolution is None else {"resolution": f"{resolution}x{resolution}"}
    return {key: given[key] for key in
            ("resolution", "mask_blur", "mask_offset", "refine_fg")
            if key in given}


def _png_bytes(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _inside_store(path: Any, store: Any) -> bool:
    """Refuse a path that escapes the store root, whatever produced it."""
    root = getattr(store, "root", None)
    if root is None:
        return True
    try:
        Path(path).resolve().relative_to(Path(root).resolve())
    except (OSError, ValueError):
        return False
    return True


def run(
    repositories: Any = None,
    store: Any = None,
    artifact: str | None = None,
    *,
    model: str = DEFAULT_MODEL,
    session: str | None = None,
    resolution: int | None = None,
    mask_blur: int | None = None,
    mask_offset: int | None = None,
    refine_fg: bool | None = None,
    accept_api: str | None = None,
    key_ref: str = "env:REPLICATE_API_TOKEN",
    timeout: float = 300.0,
    transport: Any = None,
    predictor: Any = None,
    fetch: Any = None,
    file: str | Path | None = None,
    to: str | Path | None = None,
    store_result: bool = False,
) -> tuple[str, dict[str, Any]]:
    """Matte one artifact on Replicate, after an explicit, digest-bound approval."""
    from imagen_cli import i18n
    from imagen_cli.application import watermark_service
    from imagen_cli.execution.configured import resolve_credential

    entry = MODELS.get(model)
    if entry is None:
        return "validation_error", _failure("validation_error", i18n.t(
            f"Unknown matting model {model!r}; API models: "
            f"{', '.join(sorted(MODELS))}",
            f"未知抠图模型 {model!r}；API 模型可选：{', '.join(sorted(MODELS))}",
        ))
    if not entry["implemented"]:
        return "unsupported_capability", _failure("unsupported_capability", i18n.t(
            "Video matting is not implemented; only image cutouts run through the API.",
            "视频抠图尚未实现；API 路径只处理静态图。",
        ))

    file_mode = file is not None
    file_path: Path | None = Path(file) if file is not None else None
    if file_mode and artifact is not None:
        return "validation_error", _failure("validation_error", i18n.t(
            "Give either an artifact id or --file, not both.",
            "只能给产物标识或 --file，其一即可。",
        ))
    if file_mode:
        assert file_path is not None
        source_path = file_path
        if not source_path.is_file():
            return "not_found", _failure("not_found", i18n.t(
                "The source file was not found.",
                "源文件不存在。",
            ))
        data = source_path.read_bytes()
        row = None
    else:
        row = repositories.get("artifacts", artifact)
        stored_path = store.get(artifact) if artifact else None
        if row is None or stored_path is None or row["save_state"] != "published":
            return "validation_error", _failure("validation_error", i18n.t(
                "The source must be a published artifact.",
                "源必须是已发布的产物。",
            ))
        artifact_data = stored_path.read_bytes() if _inside_store(stored_path, store) else None
        if artifact_data is None:
            return "validation_error", _failure("validation_error", i18n.t(
                "The source path is outside the artifact store.",
                "源路径不在产物仓库内。",
            ))
        data = artifact_data
        source_sha256 = hashlib.sha256(data).hexdigest()
        if source_sha256 != row["sha256"]:
            return "validation_error", _failure("validation_error", i18n.t(
                "The source artifact bytes changed.",
                "源产物字节已变化。",
            ))
    source_sha256 = hashlib.sha256(data).hexdigest()

    requested: dict[str, Any] = {
        "resolution": resolution,
        "mask_blur": mask_blur,
        "mask_offset": mask_offset,
        "refine_fg": refine_fg,
    }
    session_id: str | None = None
    if not file_mode:
        assert artifact is not None
        try:
            session_id = watermark_service._session(repositories, artifact, session)
        except ValueError as error:
            return "validation_error", _failure("validation_error", str(error))
    elif store_result:
        if repositories is None or store is None:
            return "validation_error", _failure("validation_error", i18n.t(
                "--store needs a workspace; file mode has no database to store into.",
                "--store 需要工作区；文件模式没有可存入的数据库。",
            ))
        if session is None:
            return "validation_error", _failure("validation_error", i18n.t(
                "--store needs --session to file the result under.",
                "--store 需要 --session 指定归档会话。",
            ))

    wanted = digest(source_sha256, model, requested)
    if accept_api != wanted:
        return "approval_required", {
            "api": {
                "model": model,
                "version": entry["version"],
                "uploads_to": REPLICATE_API_HOST,
                "input_bytes": len(data),
                "parameters": translate_parameters(model, requested),
                "license": entry["license"],
                "billing": entry["billing"],
                "cost_note": entry["cost_note"],
            },
            "api_digest": wanted,
            "error": {
                "type": "approval_required",
                "detail": i18n.t(
                    f"Matting with {model} uploads the image to "
                    f"{REPLICATE_API_HOST} and is billed by Replicate "
                    f"({entry['cost_note']}). Review the request, then rerun with "
                    f"--accept-api {wanted}",
                    f"用 {model} 抠图会把图片上传到 {REPLICATE_API_HOST}，并按 "
                    f"Replicate 计费（{entry['cost_note']}）。确认请求后，重跑并加上 "
                    f"--accept-api {wanted}",
                ),
            },
        }

    try:
        token = resolve_credential(key_ref)
    except (OSError, ValueError) as error:
        return "unsupported_capability", _failure("unsupported_capability", i18n.t(
            f"Replicate credentials are unavailable ({error}); set "
            f"{key_ref.split(':', 1)[-1]} in this shell.",
            f"Replicate 凭据不可用（{error}）；请在本 shell 设置 "
            f"{key_ref.split(':', 1)[-1]}。",
        ))

    try:
        with Image.open(io.BytesIO(data)) as source_image:
            expected = source_image.size
    except (OSError, ValueError) as error:
        return "validation_error", _failure("validation_error", i18n.t(
            f"The source image cannot be decoded: {error}",
            f"源图片无法解码：{error}",
        ))

    inputs = {"image": replicate.data_uri(data), **translate_parameters(model, requested)}
    started = time.monotonic()
    try:
        prediction = (predictor or replicate.predict)(
            model, inputs, token=token, version=entry["version"],
            timeout=timeout, transport=transport,
        )
        payload = (fetch or (lambda url: replicate.download(
            url, token=token, transport=transport)))(prediction.output[0])
    except replicate.ReplicateError as error:
        return "failed", _failure(error.kind, error.detail)
    latency = round(time.monotonic() - started, 3)

    try:
        with Image.open(io.BytesIO(payload)) as opened:
            opened.load()
            produced = opened.convert("RGBA")
    except (OSError, ValueError) as error:
        return "failed", _failure("failed", i18n.t(
            f"Replicate returned an image that cannot be decoded: {error}",
            f"Replicate 返回的图片无法解码：{error}",
        ))

    if produced.size != expected:
        return "failed", _failure("failed", i18n.t(
            f"Replicate returned {produced.size[0]}x{produced.size[1]} but the "
            f"source is {expected[0]}x{expected[1]}; nothing was published.",
            f"Replicate 返回 {produced.size[0]}x{produced.size[1]}，而源为 "
            f"{expected[0]}x{expected[1]}；未发布任何产物。",
        ))

    if file_mode:
        from imagen_cli.application.transfer_service import (
            default_output_path,
            write_new_file,
        )

        assert file_path is not None
        destination = Path(to) if to is not None else default_output_path(
            file_path, _png_bytes(produced),
        )
        try:
            written = write_new_file(destination, _png_bytes(produced))
        except FileExistsError:
            return "conflict", _failure("conflict", i18n.t(
                f"Destination already exists: {destination}. "
                "Choose a new --to path; existing files are never overwritten.",
                f"目标已存在：{destination}。请换一个 --to 路径；已有文件永不覆盖。",
            ))
        result: dict[str, Any] = {
            "mode": "file",
            "provider": "api",
            "source": str(file_path.absolute()),
            "source_sha256": source_sha256,
            "path": written["path"],
            "bytes": written["bytes"],
            "sha256": written["sha256"],
            "stored": False,
            "report": {
                "model": model,
                "api_job": prediction.id,
                "latency_s": latency,
                "engine": {"backend": "api:replicate", "model": model,
                           "version": entry["version"]},
                "uploads_to": REPLICATE_API_HOST,
                "verified": False,
            },
        }
        if store_result:
            assert session is not None
            from imagen_cli.application.transfer_service import import_image

            target_session: str = session
            if repositories.get("sessions", target_session) is None:
                found = [
                    row for row in repositories.list("sessions", name=target_session)
                    if row.get("deleted_at") is None
                ]
                matches: list[str] = [str(row["id"]) for row in found]
                if len(matches) != 1:
                    raise KeyError(target_session)
                target_session = matches[0]
            imported = import_image(repositories, store, target_session, written["path"])
            result["stored"] = True
            result["session"] = target_session
            result["artifact"] = imported["artifact"]
        return "succeeded", result

    identity = new_id("art")
    store.stage(identity, _png_bytes(produced), origin_manifest={
        "kind": "matting",
        "operation": "matting.api",
        "backend": "api:replicate",
        "model": model,
        "version": entry["version"],
        "api_job": prediction.id,
        "source": artifact,
        "source_sha256": source_sha256,
        "parameters": translate_parameters(model, requested),
        "latency_s": latency,
        "verified": False,
    })
    store.publish(identity)
    repositories.insert("artifact_links", {
        "session_id": session_id,
        "artifact_id": identity,
        "role": "output",
        "created_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
    })
    return "succeeded", {
        "artifact": repositories.get("artifacts", identity),
        "source": artifact,
        "report": {
            "model": model,
            "api_job": prediction.id,
            "latency_s": latency,
            "engine": {"backend": "api:replicate", "model": model,
                       "version": entry["version"]},
            "uploads_to": REPLICATE_API_HOST,
            "verified": False,
        },
    }
