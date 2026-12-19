"""Bring an external image into a session and copy an artifact out to a chosen path."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path, PurePath
from typing import Any

from imagen_cli.domain.primitive import new_id
from imagen_cli.storage.artifacts import (
    MAX_BYTES,
    MAX_VIDEO_BYTES,
    ArtifactStore,
    looks_like_video,
)
from imagen_cli.storage.repositories import Repositories
from imagen_cli.storage.safety import fsync_directory


def parent_of(path: PurePath) -> PurePath | None:
    """The parent directory, or None at a filesystem root (including Windows drives)."""
    parent = path.parent
    return None if parent == path else parent


def import_image(
    repositories: Repositories,
    store: ArtifactStore,
    session_id: str,
    source: str | Path,
) -> dict[str, Any]:
    """Publish one external image into a session without touching the source file."""
    session = repositories.get("sessions", session_id)
    if session is None or session.get("deleted_at") is not None:
        raise KeyError(session_id)
    path = Path(source)
    if not path.is_file():
        raise FileNotFoundError(str(path))
    with path.open("rb") as stream:
        head = stream.read(16)
    limit = MAX_VIDEO_BYTES if looks_like_video(head) else MAX_BYTES
    if path.stat().st_size > limit:
        raise ValueError("image byte limit exceeded")
    return import_bytes(repositories, store, session_id, path.read_bytes())


def import_bytes(
    repositories: Repositories,
    store: ArtifactStore,
    session_id: str,
    data: bytes,
) -> dict[str, Any]:
    session = repositories.get("sessions", session_id)
    if session is None or session.get("deleted_at") is not None:
        raise KeyError(session_id)
    identity = new_id("art")
    store.stage(identity, data, origin_manifest={"kind": "imported"})
    store.publish(identity)
    artifact = repositories.get("artifacts", identity)
    with repositories.transaction():
        repositories.insert(
            "artifact_links",
            {
                "session_id": session_id,
                "artifact_id": identity,
                "role": "output",
                "created_at": artifact["created_at"],
            },
        )
    return {
        "session": session_id,
        "artifact": dict(artifact),
        "path": str(store.get(identity)),
    }


def destination_session(repositories: Repositories, session: str | None) -> str:
    if not session:
        raise ValueError("--store requires --session ID")
    row = repositories.get("sessions", session)
    if row is None:
        active = [s for s in repositories.list("sessions", name=session) if not s.get("deleted_at")]
        row = active[0] if len(active) == 1 else None
    if row is None or row.get("deleted_at"):
        raise KeyError(session)
    return str(row["id"])


def save_processed(
    repositories: Repositories | None,
    store: ArtifactStore | None,
    session: str | None,
    source: Path,
    to: str | Path | None,
    data: bytes,
) -> dict[str, Any]:
    if session is None:
        destination = to if to is not None else default_output_path(source, data)
        return {**write_new_file(destination, data), "stored": False}
    if repositories is None or store is None:
        raise ValueError("--store requires a workspace")
    written = write_new_file(to, data) if to is not None else {}
    imported = import_bytes(repositories, store, session, data)
    return {
        **imported,
        "stored": True,
        "bytes": len(data),
        "sha256": imported["artifact"]["sha256"],
        **written,
    }


def default_output_path(source: str | Path, data: bytes | None = None) -> Path:
    """Sibling of ``source`` named ``<stem>.imagen<ext>``; never the source itself."""
    path = Path(source)
    extension = path.suffix or ".png"
    if data:
        try:
            import io

            from PIL import Image

            with Image.open(io.BytesIO(data)) as opened:
                formats = {"PNG": ".png", "JPEG": ".jpg", "WEBP": ".webp", "AVIF": ".avif"}
                extension = formats.get(opened.format or "", extension)
        except Exception:
            pass
    return path.with_name(f"{path.stem}.imagen{extension}")


def write_new_file(destination: str | Path, data: bytes) -> dict[str, Any]:
    """Write ``data`` to a brand-new file, creating parent directories.

    Refuses to replace anything: an existing destination is a conflict the
    caller reports, never a silent overwrite.
    """
    target = Path(destination)
    if not target.name or target.is_dir() or "\x00" in str(target):
        raise ValueError("destination must name a new file")
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        raise FileExistsError(str(target))
    fd = os.open(
        target,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
        0o600,
    )
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    fsync_directory(target.parent)
    return {
        "path": str(target.absolute()),
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }


def save_artifact_copy(
    repositories: Repositories,
    store: ArtifactStore,
    artifact_id: str,
    destination: str | Path,
) -> dict[str, Any]:
    """Write a verified copy to a new path; an existing file is never replaced."""
    row = repositories.get("artifacts", artifact_id)
    if row is None:
        raise KeyError(artifact_id)
    if row.get("save_state") != "published":
        raise ValueError("artifact is not published")
    source = store.get(artifact_id)
    if source is None:
        raise ValueError("artifact file is unavailable")
    data = source.read_bytes()
    if hashlib.sha256(data).hexdigest() != row["sha256"]:
        raise ValueError("artifact bytes do not match its record")
    target = Path(destination)
    if not target.name or target.is_dir() or "\x00" in str(target) or not target.parent.is_dir():
        raise ValueError("destination must name a file inside an existing directory")
    fd = os.open(
        target,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
        0o600,
    )
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    return {
        "artifact": artifact_id,
        "path": str(target.absolute()),
        "bytes": len(data),
        "sha256": row["sha256"],
    }
