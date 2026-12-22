"""Remote GPU endpoints: registration, approval digest, submit and fetch."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import tempfile
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlparse

import httpx

from imagen_cli import i18n, settings
from imagen_cli.application import remote_lifecycle, watermark_service
from imagen_cli.application.gpu import gpu_vendor, qwen_warning, verify_gpu
from imagen_cli.contract import RESUMABLE, JobStatus, job_digest
from imagen_cli.domain.primitive import new_id
from imagen_cli.execution.configured import resolve_credential
from imagen_cli.storage.artifacts import ArtifactStore
from imagen_cli.storage.repositories import Repositories

REMOTE_NAME = re.compile(r"^[a-z][a-z0-9-]{0,31}$")
POLL_SECONDS = 1.0
TERMINAL = {status.value for status in JobStatus} - {
    JobStatus.QUEUED.value,
    JobStatus.RUNNING.value,
}
TRANSPORT: httpx.BaseTransport | None = None


# Operations that answer with a report and never write an output file.
READ_ONLY_OPERATIONS = {"watermark.identify", "watermark.classify", "watermark.video.identify"}


class RemoteError(watermark_service.WatermarkError):
    pass


def _config() -> dict[str, Any]:
    try:
        payload = json.loads(i18n.config_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _save(payload: dict[str, Any]) -> None:
    path = i18n.config_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".config-", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, indent=2)
            stream.write("\n")
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def remotes() -> dict[str, dict[str, Any]]:
    payload = _config().get("remotes")
    return payload if isinstance(payload, dict) else {}


def get(name: str) -> dict[str, Any]:
    record = remotes().get(name)
    if record is None:
        raise ValueError(f"remote endpoint '{name}' is not registered")
    return record


def _store_record(name: str, record: dict[str, Any]) -> None:
    payload = _config()
    payload["remotes"] = {**remotes(), name: record}
    _save(payload)


def _endpoint(value: str) -> str:
    parsed = urlparse(value)
    if parsed.scheme not in {"https", "http"} or not parsed.hostname:
        raise ValueError("endpoint must be an http(s) URL")
    if parsed.username is not None or parsed.query or parsed.fragment or parsed.params:
        raise ValueError("endpoint must not include credentials, query, fragment or parameters")
    if parsed.scheme == "http" and parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("a remote endpoint must use https unless it is localhost")
    return value.rstrip("/")


def _credential(reference: str, private_store: Any = None) -> str:
    try:
        return resolve_credential(reference, private_store=private_store)
    except (OSError, ValueError) as error:
        if reference.startswith("env:"):
            raise ValueError(f"credential {reference} is not set in this shell") from error
        raise ValueError(f"credential {reference} is unavailable") from error


def _client(
    record: dict[str, Any], *, timeout: float = 30.0, private_store: Any = None
) -> httpx.Client:
    headers = {
        "Authorization": "Bearer " + _credential(str(record["credential_ref"]), private_store),
    }
    gateway = record.get("gateway_credential_ref")
    if gateway:
        headers["Salad-Api-Key"] = _credential(str(gateway), private_store)
    return httpx.Client(
        base_url=str(record["endpoint"]),
        headers=headers,
        timeout=timeout,
        transport=TRANSPORT,
        follow_redirects=False,
    )


def describe(record: dict[str, Any], name: str | None = None) -> dict[str, Any]:
    return {
        "name": name,
        "ownership": "external",
        "endpoint": record.get("endpoint"),
        "state_mode": record.get("state_mode"),
        "gpu": record.get("gpu"),
        "gpu_vendor": gpu_vendor(record),
        "gpu_name": record.get("gpu_name"),
        "gpu_vram_mb": record.get("gpu_vram_mb"),
        "worker_digest": record.get("worker_digest"),
        "raiw_version": record.get("raiw_version"),
        "imagen_cli_version": record.get("imagen_cli_version"),
    }


def _meta(record: dict[str, Any], private_store: Any = None) -> dict[str, Any]:
    if session := record.get("colab_session"):
        from imagen_cli.application import colab_transport

        return colab_transport.probe(session)
    try:
        with _client(record, private_store=private_store) as client:
            response = client.get("/v1/meta")
    except httpx.HTTPError as error:
        raise RemoteError(
            "failed", f"the remote connection failed: {type(error).__name__}"
        ) from error
    if response.status_code == 401:
        raise RemoteError("authentication_error", "the worker rejected the bearer token")
    if response.status_code != 200:
        raise RemoteError("failed", f"worker meta returned HTTP {response.status_code}")
    return cast(dict[str, Any], response.json())


def _apply_meta(record: dict[str, Any], meta: dict[str, Any]) -> None:
    name = meta.get("gpu_name")
    vendor = meta.get("gpu_vendor")
    mb = meta.get("gpu_vram_mb")
    record.update(
        state_mode=meta.get("state_mode"),
        gpu=meta.get("gpu"),
        gpu_vendor="colab"
        if record.get("colab_session")
        else (vendor if vendor in ("modal", "salad") else None),
        gpu_name=name
        if isinstance(name, str) and len(name) <= 128 and name.isprintable()
        else None,
        gpu_vram_mb=mb if type(mb) is int and mb > 0 else None,
        worker_digest=meta.get("worker_digest"),
        raiw_version=meta.get("raiw_version"),
        imagen_cli_version=meta.get("imagen_cli_version"),
        max_attempts=meta.get("max_attempts"),
        sync_max_seconds=meta.get("sync_max_seconds"),
        capabilities=meta.get("capabilities"),
    )


def status(name: str, *, private_store: Any = None) -> dict[str, Any]:
    record = dict(get(name))
    meta = _meta(record, private_store)
    with remote_lifecycle.registry_lock():
        if get(name) != record:
            raise ValueError("remote registration changed during probe")
        _apply_meta(record, meta)
        _store_record(name, record)
    return {**describe(record, name), "meta": meta}


def add_colab(
    name: str, session: str, *, repositories: Repositories | None = None
) -> dict[str, Any]:
    if not REMOTE_NAME.fullmatch(name) or not REMOTE_NAME.fullmatch(session):
        raise ValueError("invalid remote or Colab session name")
    record: dict[str, Any] = {
        "endpoint": f"colab://{session}",
        "colab_session": session,
        "added_at": _now(),
    }
    return remote_lifecycle.register(name, record, repositories=repositories)


def add(
    name: str,
    endpoint: str,
    credential_ref: str,
    *,
    gateway_credential_ref: str | None = None,
    private_store: Any = None,
) -> dict[str, Any]:
    if not REMOTE_NAME.fullmatch(name):
        raise ValueError("remote names use lowercase letters, digits and hyphens")
    record = {
        "endpoint": _endpoint(endpoint),
        "credential_ref": credential_ref,
        "gateway_credential_ref": gateway_credential_ref,
        "added_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
    }
    return remote_lifecycle.register(name, record, private_store)


def remove(name: str, *, repositories: Repositories | None = None) -> None:
    remote_lifecycle.unregister(name, repositories)


def list_() -> list[dict[str, Any]]:
    return [describe(record, name) for name, record in sorted(remotes().items())]


def _now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _insert_job(repositories: Repositories, **fields: Any) -> dict[str, Any]:
    job_id = new_id("rmt")
    now = _now()
    repositories.insert(
        "remote_jobs",
        {
            "id": job_id,
            "created_at": now,
            "updated_at": now,
            **fields,
        },
    )
    return cast(dict[str, Any], repositories.get("remote_jobs", job_id))


def _update_job(repositories: Repositories, job_id: str, **changes: Any) -> dict[str, Any]:
    changes["updated_at"] = _now()
    repositories.update("remote_jobs", job_id, changes)
    return cast(dict[str, Any], repositories.get("remote_jobs", job_id))


def jobs_list(repositories: Repositories, provider: str | None = None) -> list[dict[str, Any]]:
    rows = (
        repositories.list("remote_jobs", provider=provider)
        if provider
        else repositories.list("remote_jobs")
    )
    return sorted(rows, key=lambda row: str(row.get("created_at")), reverse=True)


def _remote_record(row: dict[str, Any]) -> dict[str, Any]:
    record = dict(get(str(row["provider"])))
    target = row.get("payload", {}).get("endpoint")
    if (target and target != record["endpoint"]) or (
        row.get("endpoint_host") != urlparse(record["endpoint"]).hostname
    ):
        raise ValueError("remote job belongs to a different endpoint")
    return record


def _job_status(
    row: dict[str, Any], provider_job_id: str, private_store: Any = None
) -> dict[str, Any]:
    with _client(_remote_record(row), private_store=private_store) as client:
        response = client.get(f"/v1/jobs/{provider_job_id}")
    if response.status_code == 404:
        return {"status": JobStatus.UNKNOWN.value, "reason": "state_not_found"}
    if response.status_code != 200:
        raise RemoteError("unknown", f"job status returned HTTP {response.status_code}")
    return cast(dict[str, Any], response.json())


def _artifact_fields(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "provider": row["provider"],
        "endpoint_host": row["endpoint_host"],
        "gpu": row.get("gpu") or "unknown",
        "worker_image_digest": row.get("worker_image_digest") or "unknown",
        "input_sha256": row["input_sha256"],
    }


def job_get(repositories: Repositories, job_id: str, private_store: Any = None) -> dict[str, Any]:
    row = repositories.get("remote_jobs", job_id)
    if row is None:
        raise ValueError("remote job was not found")
    live: dict[str, Any] | None = None
    if row.get("provider_job_id"):
        try:
            live = _job_status(row, str(row["provider_job_id"]), private_store)
        except RemoteError as error:
            live = {"status": error.status, "error": str(error)}
        if live.get("status") and live["status"] != row.get("status"):
            row = _update_job(repositories, job_id, status=live["status"])
    return {"job": row, "live": live}


def _publish_remote_output(
    repositories: Repositories,
    store: ArtifactStore,
    row: dict[str, Any],
    produced: bytes,
    response: dict[str, Any],
) -> dict[str, Any]:
    artifact = _publish(
        repositories,
        store,
        str(row["input_artifact_id"]),
        produced,
        str(row["operation"]),
        str(row["provider"]),
        _artifact_fields(row),
        response,
        None,
    )
    _update_job(repositories, str(row["id"]), artifact_id=artifact["id"], status="succeeded")
    return artifact


def _fetch_output(
    repositories: Repositories,
    store: ArtifactStore,
    row: dict[str, Any],
    private_store: Any = None,
) -> dict[str, Any] | None:
    provider_job_id = row.get("provider_job_id")
    if not provider_job_id:
        return None
    with _client(_remote_record(row), private_store=private_store) as client:
        response = client.get(f"/v1/jobs/{provider_job_id}/output")
    if response.status_code != 200:
        return None
    return _publish_remote_output(repositories, store, row, response.content, row)


def job_resume(
    repositories: Repositories, store: ArtifactStore, job_id: str, private_store: Any = None
) -> tuple[str, dict[str, Any]]:
    row = repositories.get("remote_jobs", job_id)
    if row is None:
        raise ValueError("remote job was not found")
    if row.get("status") not in {status.value for status in RESUMABLE} and not (
        row.get("status") == JobStatus.UNKNOWN.value and row.get("provider_job_id")
    ):
        raise ValueError("only queued, running or succeeded jobs can resume")
    if row.get("artifact_id"):
        return "succeeded", {"job": row}
    live = (
        _job_status(row, str(row["provider_job_id"]), private_store)
        if row.get("provider_job_id")
        else {}
    )
    if live.get("status") == JobStatus.SUCCEEDED.value:
        if row.get("operation") in READ_ONLY_OPERATIONS:
            row = _update_job(
                repositories,
                job_id,
                status=JobStatus.SUCCEEDED.value,
                payload={**row["payload"], "report": live.get("report", {})},
            )
            return "succeeded", {"job": row, "report": live.get("report", {})}
        artifact = _fetch_output(repositories, store, row, private_store)
        if artifact is None:
            return "unknown", {
                "job": row,
                "error": {
                    "type": "unknown",
                    "detail": "the result is finished but the output is unavailable",
                },
            }
        row = repositories.get("remote_jobs", job_id)
        return "succeeded", {"job": row, "artifact": artifact}
    status = live.get("status", row.get("status"))
    row = _update_job(repositories, job_id, status=status)
    if status in {JobStatus.QUEUED.value, JobStatus.RUNNING.value}:
        return "accepted", {"job": row, "live": live}
    return str(status), {"job": row, "live": live}


def _verify_before_upload(record: dict[str, Any], required_gpu: str, private_store: Any) -> None:
    live = dict(record)
    _apply_meta(live, _meta(record, private_store))
    verify_gpu(required_gpu, gpu_vendor(live), live.get("gpu_name"))
    if any(
        live.get(key) != record.get(key)
        for key in (
            "worker_digest",
            "state_mode",
            "sync_max_seconds",
            "capabilities",
        )
    ):
        raise ValueError("Worker changed; refresh remote status and review a new plan")
    record.update(live)


def job_retry_interrupted(
    repositories: Repositories,
    store: ArtifactStore,
    job_id: str,
    private_store: Any = None,
) -> tuple[str, dict[str, Any]]:
    row = repositories.get("remote_jobs", job_id)
    if row is None:
        raise ValueError("remote job was not found")
    if row.get("status") != JobStatus.INTERRUPTED.value:
        raise ValueError("only interrupted remote jobs can be retried")
    path = store.get(str(row["input_artifact_id"]))
    if path is None:
        raise ValueError("the source artifact is no longer available")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != row["input_sha256"]:
        raise ValueError("the source artifact bytes changed; the retry is refused")
    request = json.loads(str(row["request_canonical"]))
    record = _remote_record(row)
    if record.get("colab_session"):
        raise ValueError("Colab requires a fresh remote plan, not an HTTP job retry")
    if "required_gpu" in request:
        if (record.get("worker_digest") or "unknown") != row["worker_image_digest"]:
            raise ValueError("Worker changed; review a new plan instead of retrying")
        _verify_before_upload(record, request["required_gpu"], private_store)
    with repositories.transaction():
        if repositories.get("remote_jobs", job_id) != row or _remote_record(row) != record:
            raise ValueError("remote job or registration changed; check its status")
        _update_job(repositories, job_id, status="queued", provider_job_id=None)

    def accepted(worker_id: str) -> None:
        _update_job(repositories, job_id, provider_job_id=worker_id, status="running")

    try:
        response = _post(record, request, data, private_store, accepted=accepted)
    except RemoteError as error:
        if error.data.get("refused"):
            _update_job(
                repositories,
                job_id,
                status="interrupted",
                provider_job_id=row.get("provider_job_id"),
            )
        else:
            _update_job(repositories, job_id, status="unknown")
        raise
    job_id_new = response.get("job_id")
    status = response.get("status", JobStatus.QUEUED.value)
    row = _update_job(
        repositories,
        job_id,
        provider_job_id=str(job_id_new) if job_id_new else row.get("provider_job_id"),
        status=_contract_status(status),
        payload={**row["payload"], "retried": True},
    )
    return "accepted", {"job": row, "live": response}


def job_cancel(
    repositories: Repositories, job_id: str, private_store: Any = None
) -> tuple[str, dict[str, Any]]:
    row = repositories.get("remote_jobs", job_id)
    if row is None:
        raise ValueError("remote job was not found")
    if row.get("payload", {}).get("transport") == "colab":
        raise ValueError("Colab jobs cannot be canceled through the HTTP worker API")
    if not row.get("provider_job_id"):
        if row["status"] in {"queued", "running", "unknown"} and not row["payload"].get("refused"):
            raise ValueError("cannot cancel an unconfirmed remote job without a worker ID")
        row = _update_job(repositories, job_id, status=JobStatus.CANCELED.value)
        return "succeeded", {"job": row}
    with _client(_remote_record(row), private_store=private_store) as client:
        response = client.delete(f"/v1/jobs/{row['provider_job_id']}")
    if response.status_code == 404:
        row = _update_job(repositories, job_id, status=JobStatus.UNKNOWN.value)
        return "unknown", {"job": row}
    reported = response.json().get("status", JobStatus.UNKNOWN.value)
    status = reported if reported in {s.value for s in JobStatus} else JobStatus.UNKNOWN.value
    row = _update_job(repositories, job_id, status=status)
    return ("succeeded" if status == JobStatus.CANCELED.value else str(status)), {"job": row}


def _job_fields(
    record: dict[str, Any],
    name: str,
    operation: str,
    pipeline: str,
    params: dict[str, Any],
    source_sha: str,
    upload_bytes: int,
    max_seconds: int,
) -> dict[str, Any]:
    if operation == "matte":
        from imagen_cli.application import matting

        model = str((params or {}).get("model") or "birefnet-lite")
        license_label = (
            "matting:"
            + model
            + ":"
            + str(matting.MANIFEST.get(model, {}).get("license", "unknown"))
        )
    else:
        license_label = "raiw:" + (pipeline or "metadata")
    return {
        "schema_version": 1,
        "provider": name,
        "endpoint_host": str(urlparse(str(record["endpoint"])).hostname or ""),
        "gpu": str(record.get("gpu") or "unknown"),
        "operation": operation,
        "pipeline": pipeline,
        "normalized_params": params,
        "input_sha256": source_sha,
        "upload_bytes": upload_bytes,
        "max_seconds": max_seconds,
        "worker_image_digest": str(record.get("worker_digest") or "unknown"),
        "license": license_label,
    }


def _publish(
    repositories: Repositories,
    store: ArtifactStore,
    source: str,
    produced: bytes,
    operation: str,
    remote: str,
    fields: dict[str, Any],
    response: dict[str, Any],
    session: str | None = None,
) -> dict[str, Any]:
    from imagen_cli.storage.artifacts import looks_like_video

    if looks_like_video(produced) != operation.startswith("watermark.video."):
        raise ValueError(f"worker returned the wrong media type for {operation}")
    # Resolve the destination first: a published but unlinked artifact would be unreachable.
    session_id = watermark_service._session(repositories, source, session)
    identity = new_id("art")
    store.stage(
        identity,
        produced,
        origin_manifest={
            "kind": "remote",
            "operation": operation,
            "source": source,
            "source_sha256": fields["input_sha256"],
            "remote": remote,
            "remote_status": response.get("status"),
            "engine": {
                "kind": "remote",
                "provider": fields["provider"],
                "endpoint_host": fields["endpoint_host"],
                "gpu": fields["gpu"],
                "worker_digest": fields["worker_image_digest"],
                "attempts": response.get("attempts", 1),
            },
        },
    )
    store.publish(identity)
    repositories.insert(
        "artifact_links",
        {
            "session_id": session_id,
            "artifact_id": identity,
            "role": "output",
            "created_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        },
    )
    return cast(dict[str, Any], repositories.get("artifacts", identity))


def run_operation(
    repositories: Repositories,
    store: ArtifactStore,
    artifact: str,
    remote_name: str,
    operation: str,
    *,
    accept_remote: str | None = None,
    remote_gpu: str | None = None,
    session: str | None = None,
    pipeline: str | None = None,
    params: dict[str, Any] | None = None,
    max_seconds: int | None = None,
    accept_license: bool = False,
    memory_mb: int | None = None,
    budget_approval: str | None = None,
    private_store: Any = None,
) -> tuple[str, dict[str, Any]]:
    record = dict(get(remote_name))
    required_gpu = None
    if remote_gpu is not None:
        required_gpu = f"{gpu_vendor(record) or 'unknown'}:{remote_gpu}"
        verify_gpu(required_gpu, gpu_vendor(record), record.get("gpu_name"))
    model_license = None
    if operation in {"superres", "watermark.resample"}:
        from imagen_cli.application import superres, watermark_resample

        model = str((params or {}).get("model") or watermark_resample.DEFAULT_MODEL)
        if model not in superres.MANIFEST:
            raise ValueError(f"unknown super-resolution model: {model}")
        if superres.MANIFEST[model].get("suffix") == ".pt":
            if operation != "superres" or (params or {}).get("backend") not in (
                None,
                "auto",
                "cpu",
            ):
                raise ValueError("MambaIR requires superres with the CPU backend")
            if (record.get("capabilities") or {}).get(f"superres:{model}") is not True:
                raise ValueError(
                    f"remote {remote_name} has no verified MambaIR runtime for {model}"
                )
        params = {**(params or {}), "model": model}
        model_license = f"superres:{model}:{superres.MANIFEST[model]['license']}"
    capabilities = record.get("capabilities")
    if operation in {"matte", "superres", "watermark.resample"} and isinstance(capabilities, dict):
        family = "matte" if operation == "matte" else "superres"
        selected = str((params or {}).get("model") or "birefnet-lite")
        if any(k.startswith(family + ":") for k in capabilities) and not capabilities.get(
            f"{family}:{selected}"
        ):
            raise ValueError(f"remote {remote_name} has no ready weights for {selected}")
    capability = operation.removeprefix("watermark.").replace(".", "_")
    if (
        operation != "matte"
        and isinstance(capabilities, dict)
        and capabilities.get(operation, capabilities.get(capability)) is False
    ):
        raise ValueError(f"remote {remote_name} does not support {operation}")
    if (
        operation.startswith("watermark.video.")
        and record.get("state_mode") == "single-replica-sync"
    ):
        raise ValueError("video requires an asynchronous worker or a Colab session")
    if max_seconds is not None and (type(max_seconds) is not int or max_seconds < 1):
        raise ValueError("remote timeout must be a positive whole number of seconds")
    from imagen_cli.remote.worker_cli import validate_inference_params

    validate_inference_params(operation, params or {})
    if (params or {}).get("text_manifest") is not None:
        raise ValueError("remote workers do not accept local text manifests")
    if operation == "matte":
        from imagen_cli.application import matting

        model = str((params or {}).get("model") or "birefnet-lite")
        if model not in matting.MANIFEST:
            raise ValueError(f"unknown matting model: {model}")
        params = {**(params or {}), "model": model}
        # Refuse before touching the source or uploading: an image without the
        # runtime or the pinned weights accepts the route and then fails the
        # job, which costs a round trip and leaves a failed row behind.
        if isinstance(capabilities, dict) and capabilities.get("matte") is False:
            raise ValueError(
                f"remote {remote_name} reports capabilities.matte = false; rebuild its "
                "image with IMAGEN_MATTING=1 instead of uploading the job"
            )
    row = repositories.get("artifacts", artifact)
    path = store.get(artifact)
    if row is None or path is None or row["save_state"] != "published":
        raise ValueError("remote source must be a published artifact")
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if digest != row["sha256"]:
        raise ValueError("source artifact bytes changed")
    # store.get already verified the dimensions and media type with inspect_media.
    video = str(row["media_type"]).startswith("video/")
    if video != operation.startswith("watermark.video."):
        raise ValueError(
            "video artifacts need watermark video commands"
            if video
            else "that command only accepts video artifacts"
        )
    size = (int(row["width"]), int(row["height"]))
    # Resolve the destination before the upload; a published orphan would be unreachable.
    session_id = (
        None
        if operation in READ_ONLY_OPERATIONS
        else watermark_service._session(repositories, artifact, session)
    )
    if operation in {"watermark.invisible", "watermark.all"}:
        pipeline = pipeline or "sdxl-zimage"
        params = {**(params or {}), "pipeline": pipeline}
        if not accept_license:
            raise watermark_service.WatermarkError(
                "approval_required",
                f"pipeline {pipeline} uses "
                f"{watermark_service.PIPELINE_LICENSES[pipeline]}; "
                "rerun with --accept-license after reviewing it",
                {
                    "license": {
                        "pipeline": pipeline,
                        "license": watermark_service.PIPELINE_LICENSES[pipeline],
                    }
                },
            )
        # The estimate describes the worker's memory; local RAM only applies when configured.
        if memory_mb is not None or settings.memory_limit() is not None:
            watermark_service.budget_preflight(
                digest,
                size,
                pipeline,
                approval=budget_approval,
                memory_mb=memory_mb,
                cpu_offload=bool((params or {}).get("cpu_offload")),
            )
    if max_seconds is None:
        # A sync endpoint answers inline and bounds the request itself.
        max_seconds = 900
        if record.get("state_mode") == "single-replica-sync":
            max_seconds = int(record.get("sync_max_seconds") or 90)
    # The digest contract forbids floats. Keep numeric values on the worker wire.
    normalized = json.loads(json.dumps(params or {}, allow_nan=False), parse_float=str)
    fields = _job_fields(
        record, remote_name, operation, pipeline or "", normalized, digest, len(data), max_seconds
    )
    if required_gpu:
        fields["gpu"] = required_gpu

    def memory_warning() -> str | None:
        return qwen_warning(
            pipeline,
            record.get("gpu_vram_mb"),
            pixels=size[0] * size[1],
            tile=(params or {}).get("tile") is True,
            cpu_offload=(params or {}).get("cpu_offload") is True,
        )

    if model_license:
        fields["license"] = model_license
    requested = job_digest(fields)
    if accept_remote != requested:
        warning = memory_warning()
        return "approval_required", {
            **({"warnings": [warning]} if warning else {}),
            "remote": describe(record, remote_name),
            "job_digest": requested,
            "request": fields,
            "error": {
                "type": "approval_required",
                "detail": (warning + " " if warning else "")
                + i18n.t(
                    "Remote work uploads the media to this endpoint. Review the request, "
                    "then rerun with --accept-remote " + requested,
                    "远程任务会把媒体文件上传到该端点。确认请求后，重跑并加上 --accept-remote "
                    + requested,
                ),
            },
        }
    if required_gpu:
        previous = repositories.list("remote_jobs", job_digest=requested)
        if previous and (result := remote_lifecycle.replay(repositories, previous[0])):
            return result
        _verify_before_upload(record, required_gpu, private_store)
    submission = {
        **({"required_gpu": required_gpu} if required_gpu else {}),
        "schema_version": 1,
        "operation": operation,
        "job_digest": requested,
        "max_seconds": max_seconds,
        "params": params or {},
        "input_sha256": digest,
    }
    intent: dict[str, Any] = dict(
        provider=remote_name,
        provider_job_id=None,
        queue_id=None,
        endpoint_host=fields["endpoint_host"],
        operation=operation,
        input_artifact_id=artifact,
        input_sha256=digest,
        request_canonical=json.dumps(submission, sort_keys=True, separators=(",", ":")),
        job_digest=requested,
        pipeline=pipeline or "",
        gpu=fields["gpu"],
        max_seconds=max_seconds,
        license=fields["license"],
        worker_image_digest=fields["worker_image_digest"],
        status=JobStatus.QUEUED.value,
        artifact_id=None,
        payload={
            "remote": remote_name,
            "endpoint": record["endpoint"],
            **({"transport": "colab"} if record.get("colab_session") else {}),
        },
    )
    replay_status, job_row = remote_lifecycle.claim(repositories, intent)
    if replay_status is not None:
        return replay_status, job_row

    def accepted(worker_id: str) -> None:
        _update_job(repositories, job_row["id"], provider_job_id=worker_id, status="running")

    try:
        response = _submit(
            record,
            operation,
            params or {},
            data,
            digest,
            requested,
            max_seconds,
            private_store,
            required_gpu=required_gpu,
            accepted=accepted,
        )
    except RemoteError as error:
        if error.data.get("refused"):
            _update_job(
                repositories, job_row["id"], payload={**job_row["payload"], "refused": True}
            )
        else:
            _update_job(repositories, job_row["id"], status="unknown")
        raise
    updates: dict[str, Any] = {"status": _contract_status(response.get("status"))}
    if operation in READ_ONLY_OPERATIONS and updates["status"] == "succeeded":
        updates["payload"] = {**job_row["payload"], "report": response.get("report", {})}
    if response.get("job_id"):
        updates["provider_job_id"] = str(response["job_id"])
    _update_job(repositories, str(job_row["id"]), **updates)
    if operation in READ_ONLY_OPERATIONS:
        reported = _contract_status(response.get("status"))
        if reported != JobStatus.SUCCEEDED.value:
            _update_job(repositories, str(job_row["id"]), status=reported)
            return reported, {
                "remote": describe(record, remote_name),
                "remote_job": job_row["id"],
                "error": response.get("error")
                or {
                    "type": reported,
                    "detail": "the worker returned no report for this operation",
                },
            }
        return "succeeded", {
            "remote": describe(record, remote_name),
            "report": response.get("report", {}),
            "job_digest": requested,
            "remote_job": job_row["id"],
        }
    if response.get("status") == JobStatus.UNKNOWN.value:
        return "unknown", {
            "remote": describe(record, remote_name),
            "request": fields,
            "remote_job": job_row["id"],
            "error": {"type": "unknown", "detail": "the remote result is not determined"},
        }
    produced = response.get("output_bytes")
    if not produced:
        _update_job(repositories, str(job_row["id"]), status=JobStatus.FAILED.value)
        return "failed", {
            "remote": describe(record, remote_name),
            "remote_job": job_row["id"],
            "error": {"type": "failed", "detail": "worker returned no output"},
        }
    artifact_row = _publish(
        repositories,
        store,
        artifact,
        produced,
        operation,
        remote_name,
        fields,
        response,
        session_id,
    )
    _update_job(
        repositories,
        str(job_row["id"]),
        artifact_id=artifact_row["id"],
        status=JobStatus.SUCCEEDED.value,
    )
    warning = memory_warning()
    return "succeeded", {
        **({"warnings": [warning]} if warning else {}),
        "artifact": artifact_row,
        "remote": describe(record, remote_name),
        "job_digest": requested,
        "remote_job": job_row["id"],
        "status": response.get("status"),
        "report": response.get("report", {}),
    }


def _contract_status(value: Any) -> str:
    if value in {"succeeded", "cleaned", "partial", "unvalidated", "no_watermark"}:
        return JobStatus.SUCCEEDED.value
    return (
        str(value)
        if str(value) in {status.value for status in JobStatus}
        else JobStatus.UNKNOWN.value
    )


def _submit(
    record: dict[str, Any],
    operation: str,
    params: dict[str, Any],
    data: bytes,
    input_sha256: str,
    request_digest: str,
    max_seconds: int,
    private_store: Any = None,
    required_gpu: str | None = None,
    accepted: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    submission = {
        **({"required_gpu": required_gpu} if required_gpu else {}),
        "schema_version": 1,
        "operation": operation,
        "job_digest": request_digest,
        "max_seconds": max_seconds,
        "params": params,
        "input_sha256": input_sha256,
    }
    return _post(record, submission, data, private_store, accepted=accepted)


def _post(
    record: dict[str, Any],
    submission: dict[str, Any],
    data: bytes,
    private_store: Any = None,
    *,
    accepted: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    if session := record.get("colab_session"):
        from imagen_cli.application import colab_transport

        return colab_transport.submit(session, submission, data)
    max_seconds = int(submission["max_seconds"])
    sync_mode = record.get("state_mode") == "single-replica-sync"
    timeout = max_seconds + 30 if sync_mode else 60
    try:
        with _client(record, timeout=timeout, private_store=private_store) as client:
            try:
                response = client.post(
                    "/v1/jobs",
                    data={"job": json.dumps(submission)},
                    files={"input": ("input.bin", data, "application/octet-stream")},
                )
            except httpx.ConnectError:
                raise RemoteError(
                    "failed",
                    "the request was not submitted; the same command may be retried",
                    {"refused": True},
                ) from None
            except httpx.TimeoutException:
                raise RemoteError(
                    "unknown", "the request may have been submitted; do not retry blindly"
                ) from None
            if response.status_code == 401:
                raise RemoteError(
                    "authentication_error",
                    "the worker rejected the bearer token",
                    {"refused": True},
                )
            if response.status_code == 429:
                raise RemoteError(
                    "conflict", "the endpoint is busy with another job", {"refused": True}
                )
            if response.status_code in {413, 422}:
                raise RemoteError(
                    "validation_error",
                    str(response.json().get("detail", "request rejected")),
                    {"refused": True},
                )
            if response.status_code not in {200, 202}:
                raise RemoteError(
                    "failed",
                    f"worker returned HTTP {response.status_code}",
                    {"refused": response.status_code == 503},
                )
            payload = cast(dict[str, Any], response.json())
            if response.status_code == 200:
                if payload.get("output", {}).get("base64"):
                    payload["output_bytes"] = base64.b64decode(payload["output"]["base64"])
                return payload
            job_id = payload["job_id"]
            if accepted:
                accepted(job_id)
            return {**_poll(client, job_id, max_seconds), "job_id": job_id}
    except RemoteError:
        raise
    except httpx.HTTPError as error:
        raise RemoteError(
            "unknown", f"the remote connection failed: {type(error).__name__}"
        ) from error


def _poll(client: httpx.Client, job_id: str, max_seconds: int) -> dict[str, Any]:
    deadline = time.monotonic() + max_seconds + 60
    while time.monotonic() < deadline:
        response = client.get(f"/v1/jobs/{job_id}")
        if response.status_code == 401:
            raise RemoteError("authentication_error", "the worker rejected the bearer token")
        if response.status_code == 404:
            raise RemoteError("unknown", "state_not_found")
        if response.status_code != 200:
            raise RemoteError("unknown", f"job status returned HTTP {response.status_code}")
        payload = cast(dict[str, Any], response.json())
        if payload.get("status") in TERMINAL:
            if payload.get("status") == JobStatus.SUCCEEDED.value:
                output = client.get(f"/v1/jobs/{job_id}/output")
                if output.status_code == 200:
                    payload["output_bytes"] = output.content
            return payload
        time.sleep(POLL_SECONDS)
    # The id is kept so a timed-out job can still be resumed instead of lost.
    return {"status": JobStatus.UNKNOWN.value, "reason": "poll_timeout", "job_id": job_id}
