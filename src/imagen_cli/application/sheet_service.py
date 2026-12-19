"""Contact sheet: one new artifact built from several published artifacts."""

from __future__ import annotations

import hashlib
import io
import math
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from PIL import Image

from imagen_cli.domain.primitive import new_id
from imagen_cli.storage import queries
from imagen_cli.storage.artifacts import ArtifactStore
from imagen_cli.storage.repositories import Repositories

BACKGROUND = (24, 24, 24)
GAP = 8


def _session(repositories: Repositories, sources: list[str], session: str | None) -> str:
    holders = queries.live_sessions(repositories)
    if session is not None:
        if repositories.get("sessions", session) is None:
            raise KeyError(session)
        return session
    shared: set[str] | None = None
    ownership = queries.reference_sessions(repositories)
    for identity in sources:
        current = ownership.get(identity, set()) & holders
        shared = current if shared is None else shared & current
    if not shared:
        raise ValueError("source artifacts have no shared session; pass --session")
    if len(shared) > 1:
        raise ValueError("source artifacts belong to several sessions; pass --session")
    return next(iter(shared))


def build(
    repositories: Repositories | None = None,
    store: ArtifactStore | None = None,
    sources: list[str] | None = None,
    *,
    session: str | None = None,
    columns: int = 3,
    cell: int = 256,
    files: list[str | Path] | None = None,
    to: str | Path | None = None,
    store_result: bool = False,
) -> dict[str, Any]:
    if not 1 <= columns <= 10 or not 32 <= cell <= 2048:
        raise ValueError("invalid sheet geometry")
    file_mode = files is not None
    if file_mode and sources:
        raise ValueError("give either artifact ids or --files, not both")
    images: list[Image.Image] = []
    digests: list[dict[str, Any]] = []
    if file_mode:
        assert files is not None
        if not 1 <= len(files) <= 100:
            raise ValueError("a sheet needs between 1 and 100 files")
        paths = [Path(item) for item in files]
        for path in paths:
            if not path.is_file():
                raise FileNotFoundError(str(path))
        if len({str(path.resolve()) for path in paths}) != len(paths):
            raise ValueError("duplicate sheet source")
        for path in paths:
            with Image.open(path) as opened:
                opened.load()
                images.append(opened.convert("RGB"))
            digests.append(
                {
                    "file": str(path.absolute()),
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                }
            )
    else:
        identities = sources or []
        if not 1 <= len(identities) <= 100:
            raise ValueError("a sheet needs between 1 and 100 artifacts")
        if len(set(identities)) != len(identities):
            raise ValueError("duplicate sheet source")
        if repositories is None or store is None:
            raise ValueError("an artifact source needs a workspace database")
        if to is None:
            owner = _session(repositories, identities, session)
        for identity in identities:
            row = repositories.get("artifacts", identity)
            if row is None or row["save_state"] != "published":
                raise ValueError("sheet sources must be published artifacts")
            stored_path = store.get(identity)
            if stored_path is None:
                raise ValueError("sheet source bytes are unavailable")
            with Image.open(stored_path) as opened:
                opened.load()
                images.append(opened.convert("RGB"))
            digests.append({"artifact": identity, "sha256": row["sha256"]})
    rows = math.ceil(len(images) / columns)
    width = columns * cell + (columns + 1) * GAP
    height = rows * cell + (rows + 1) * GAP
    canvas = Image.new("RGB", (width, height), BACKGROUND)
    for index, image in enumerate(images):
        thumbnail = image.copy()
        thumbnail.thumbnail((cell, cell), Image.Resampling.LANCZOS)
        row, column = divmod(index, columns)
        left = GAP + column * (cell + GAP) + (cell - thumbnail.width) // 2
        top = GAP + row * (cell + GAP) + (cell - thumbnail.height) // 2
        canvas.paste(thumbnail, (left, top))
    buffer = io.BytesIO()
    canvas.save(buffer, format="PNG", optimize=True)
    data = buffer.getvalue()
    if file_mode or to is not None:
        from imagen_cli.application.transfer_service import destination_session, save_processed

        target = None
        if store_result:
            if not file_mode or repositories is None:
                raise ValueError("Choose either --to or --store for library inputs")
            target = destination_session(repositories, session)
        if files:
            source = Path(files[0])
        else:
            assert to is not None
            source = Path(to)
        try:
            written = save_processed(repositories, store, target, source, to, data)
        except FileExistsError:
            from imagen_cli import i18n

            raise ValueError(
                i18n.t(
                    f"Destination already exists: {to or source}. "
                    "Choose a new --to path; existing files are never overwritten.",
                    f"目标已存在：{to or source}。请换一个 --to 路径；已有文件永不覆盖。",
                )
            ) from None
        return {
            "mode": "file",
            "provider": "local",
            **written,
            "sources": digests,
        }
    if store_result and not session:
        raise ValueError("--store requires --session ID")
    assert repositories is not None and store is not None
    identity = new_id("art")
    store.stage(
        identity,
        data,
        origin_manifest={
            "kind": "sheet",
            "sources": digests,
            "columns": columns,
            "cell": cell,
            "deterministic": True,
        },
    )
    store.publish(identity)
    repositories.insert(
        "artifact_links",
        {
            "session_id": owner,
            "artifact_id": identity,
            "role": "output",
            "created_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        },
    )
    return {
        "artifact": repositories.get("artifacts", identity),
        "sources": digests,
        "stored": True,
        "session": owner,
    }
