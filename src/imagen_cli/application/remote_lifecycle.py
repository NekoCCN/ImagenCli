"""Local endpoint registrations are references, not ownership of cloud resources."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from typing import Any
from urllib.parse import urlparse

from imagen_cli import i18n
from imagen_cli.contract import JobStatus
from imagen_cli.storage.queries import iter_all
from imagen_cli.storage.repositories import Repositories


@contextmanager
def registry_lock() -> Iterator[None]:
    """Serialize config read/modify/replace across processes, including on Windows."""
    path = i18n.config_path().with_suffix(".remotes.lock")
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with closing(sqlite3.connect(path, timeout=35, isolation_level=None)) as lock:
        try:
            lock.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as error:
            raise ValueError("remote registry is busy or unavailable") from error
        yield


def endpoint_key(endpoint: str) -> tuple[str, str | None, int | None, str]:
    parsed = urlparse(endpoint)
    port = parsed.port
    if (parsed.scheme, port) in {("https", 443), ("http", 80)}:
        port = None
    return parsed.scheme, parsed.hostname, port, parsed.path.rstrip("/")


def existing_registration(
    records: dict[str, dict[str, Any]],
    name: str,
    candidate: dict[str, Any],
) -> dict[str, Any] | None:
    key = endpoint_key(candidate["endpoint"])
    for owner, record in records.items():
        if owner != name and endpoint_key(record["endpoint"]) == key:
            raise ValueError(f"endpoint is already registered as '{owner}'; reuse that name")
    existing = records.get(name)
    if existing is None:
        return None
    # Colab explicitly allows switching notebooks. The session name is part of
    # the approval digest, so the old consent cannot authorize the new target.
    if existing.get("colab_session") and candidate.get("colab_session"):
        return existing if existing["colab_session"] == candidate["colab_session"] else None
    if endpoint_key(existing["endpoint"]) != key or any(
        existing.get(field) != candidate.get(field)
        for field in ("credential_ref", "gateway_credential_ref")
    ):
        raise ValueError(f"remote '{name}' already exists; close it before replacing it")
    return existing


def register(
    name: str,
    record: dict[str, Any],
    private_store: Any = None,
    *,
    repositories: Repositories | None = None,
) -> dict[str, Any]:
    """Reuse the cached public probe or register a new endpoint after a successful probe."""
    from imagen_cli.application import remote_service as service

    with registry_lock():
        records = service.remotes()
        previous = existing_registration(records, name, record)
        if previous is not None:
            cached_meta = {
                key: previous[key]
                for key in (
                    "state_mode",
                    "gpu",
                    "gpu_vendor",
                    "gpu_name",
                    "gpu_vram_mb",
                    "worker_digest",
                    "raiw_version",
                    "imagen_cli_version",
                    "max_attempts",
                    "sync_max_seconds",
                    "capabilities",
                )
                if key in previous
            }
            return {**service.describe(previous, name), "meta": cached_meta, "reused": True}
        switching = name in records
        if switching and repositories is not None:
            _require_idle(repositories, name)
        meta = service._meta(record, private_store)
        service._apply_meta(record, meta)
        if switching and repositories is not None:
            # A job may have been claimed while the new notebook was probed.
            with repositories.transaction():
                _require_idle(repositories, name)
                service._store_record(name, record)
        else:
            service._store_record(name, record)
        return {**service.describe(record, name), "meta": meta, "reused": False}


def replay(
    repositories: Repositories,
    row: dict[str, Any],
) -> tuple[str, dict[str, Any]] | None:
    """Only a confirmed refusal allows another automatic attempt with the same intent."""
    from imagen_cli.application import remote_service as service

    service._remote_record(row)
    result = {"remote_job": row["id"], "job_digest": row["job_digest"], "replayed": True}
    if row.get("artifact_id"):
        return "succeeded", {
            **result,
            "artifact": repositories.get("artifacts", row["artifact_id"]),
        }
    payload = row.get("payload", {})
    if row["status"] == JobStatus.SUCCEEDED and "report" in payload:
        return "succeeded", {**result, "report": payload["report"]}
    if row["status"] == JobStatus.QUEUED and payload.get("refused") and not row["provider_job_id"]:
        return None
    if row["status"] == JobStatus.UNKNOWN or not row["provider_job_id"]:
        return "unknown", {
            **result,
            "job": row,
            "error": {
                "type": "unknown",
                "detail": f"Check remote job {row['id']} before retrying",
            },
        }
    return "accepted", {**result, "job": row}


def claim(repositories: Repositories, intent: dict[str, Any]) -> tuple[str | None, dict[str, Any]]:
    """Return (None, claimed job) or a replay result. Commit before any upload."""
    from imagen_cli.application import remote_service as service

    with repositories.transaction():
        if service.get(intent["provider"])["endpoint"] != intent["payload"]["endpoint"]:
            raise ValueError("remote registration changed; review a new plan")
        previous = repositories.list("remote_jobs", job_digest=intent["job_digest"])
        if not previous:
            return None, service._insert_job(repositories, **intent)
        result = replay(repositories, previous[0])
        if result:
            return result
        return None, service._update_job(repositories, previous[0]["id"], payload=intent["payload"])


def active_jobs(repositories: Repositories, name: str) -> list[dict[str, Any]]:
    """Return all unresolved jobs in this workspace without probing a worker."""
    return [
        row
        for row in iter_all(repositories, "remote_jobs", provider=name)
        if row["status"]
        not in {JobStatus.CANCELED, JobStatus.FAILED, JobStatus.INTERRUPTED, JobStatus.SUCCEEDED}
        and not row.get("payload", {}).get("refused")
    ]


def inspect_endpoint(repositories: Repositories, name: str) -> dict[str, Any]:
    """Expose only public local metadata, never the worker or gateway credentials."""
    from imagen_cli.application import remote_service

    record = remote_service.get(name)
    jobs = active_jobs(repositories, name)
    return {
        **remote_service.describe(record, name),
        "active_jobs": [row["id"] for row in jobs],
        "can_close": not jobs,
    }


def _require_idle(repositories: Repositories, name: str) -> None:
    active = active_jobs(repositories, name)
    if active:
        ids = ", ".join(row["id"] for row in active)
        raise ValueError(f"remote '{name}' has active or unknown jobs: {ids}")


def unregister(name: str, repositories: Repositories | None) -> None:
    """Serialize local removal with registrations and workspace job claims."""
    from imagen_cli.application import remote_service as service

    def forget() -> None:
        payload = service._config()
        records = payload.get("remotes", {})
        if name not in records:
            raise ValueError(f"remote endpoint '{name}' is not registered")
        records.pop(name)
        service._save(payload)

    with registry_lock():
        if repositories is None:
            forget()
            return
        with repositories.transaction():
            _require_idle(repositories, name)
            forget()


def close(repositories: Repositories, name: str, *, confirm: bool = False) -> dict[str, Any]:
    """Forget a registration only. A worker URL or notebook name grants no cloud ownership."""
    if confirm is not True:
        raise ValueError("confirm local endpoint close explicitly; cloud resources remain running")
    unregister(name, repositories)
    return {"closed": name, "scope": "local", "ownership": "external", "resource_deleted": False}
