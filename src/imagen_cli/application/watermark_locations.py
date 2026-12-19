"""Local watermark inputs and output routing, independent of the worker."""

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from imagen_cli.application.transfer_service import (
    default_output_path,
    destination_session,
    write_new_file,
)
from imagen_cli.domain.primitive import new_id
from imagen_cli.storage import queries
from imagen_cli.storage.artifacts import (
    MAX_BYTES,
    MAX_VIDEO_BYTES,
    ArtifactStore,
    inspect_media,
    looks_like_video,
)
from imagen_cli.storage.repositories import Repositories


@dataclass(frozen=True)
class Source:
    path: Path
    artifact: str | None
    data: bytes
    digest: str
    media_type: str
    size: tuple[int, int]


def load_source(
    repositories: Repositories, store: ArtifactStore, artifact: str | None, file: str | None
) -> Source:
    if (artifact is None) == (file is None):
        raise ValueError("choose exactly one of --file or --artifact")
    if artifact is not None:
        row = repositories.get("artifacts", artifact)
        path = store.get(artifact)
        if row is None or path is None or row["save_state"] != "published":
            raise ValueError("watermark source must be a published artifact")
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != row["sha256"]:
            raise ValueError("source artifact bytes changed")
    else:
        assert file is not None
        path = Path(file).expanduser()
        if not path.is_file():
            raise FileNotFoundError(str(path))
        with path.open("rb") as stream:
            limit = MAX_VIDEO_BYTES if looks_like_video(stream.read(12)) else MAX_BYTES
            if path.stat().st_size > limit:
                raise ValueError("media byte limit exceeded")
            stream.seek(0)
            data = stream.read(limit + 1)
        row = inspect_media(data)
    return Source(
        path,
        artifact,
        data,
        row["sha256"],
        row["media_type"],
        (int(row["width"]), int(row["height"])),
    )


def resolve_session(
    repositories: Repositories,
    artifact: str | None,
    session: str | None,
    to: str | None,
    store_result: bool,
    *,
    read_only: bool = False,
) -> str | None:
    if read_only:
        if session is not None or to is not None or store_result:
            raise ValueError("read-only watermark commands take no destination")
        return None
    if to is not None:
        if store_result or session is not None:
            raise ValueError("--to cannot be combined with --store or --session")
        target = Path(to).expanduser()
        if target.exists() or target.is_symlink():
            raise FileExistsError(str(target))
        return None
    if artifact is None and not store_result:
        if session is not None:
            raise ValueError("--file with --session requires --store")
        return None
    if store_result or session is not None:
        try:
            return destination_session(repositories, session)
        except KeyError:
            raise ValueError("destination session was not found") from None
    assert artifact is not None
    return artifact_session(repositories, artifact, None)


def artifact_session(repositories: Repositories, artifact: str, session: str | None) -> str:
    if session is not None:
        if repositories.get("sessions", session) is None:
            raise ValueError("destination session was not found")
        return session
    holders = queries.live_sessions(repositories)
    shared = queries.reference_sessions(repositories).get(artifact, set()) & holders
    if len(shared) != 1:
        raise ValueError("source artifact has no single live session; pass --session")
    return next(iter(shared))


def publish(
    repositories: Repositories,
    store: ArtifactStore,
    source: Source,
    session_id: str | None,
    to: str | None,
    data: bytes,
    manifest: dict[str, Any],
) -> dict[str, Any]:
    if session_id is None:
        inspect_media(data)
        target = Path(to).expanduser() if to is not None else default_output_path(source.path, data)
        return {
            **write_new_file(target, data),
            "stored": False,
            "source": source.artifact or str(source.path),
        }
    identity = new_id("art")
    store.stage(
        identity,
        data,
        origin_manifest={
            "kind": "watermark",
            "source": source.artifact,
            "source_sha256": source.digest,
            **manifest,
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
    return {
        "artifact": repositories.get("artifacts", identity),
        "source": source.artifact or str(source.path),
        "stored": True,
    }
