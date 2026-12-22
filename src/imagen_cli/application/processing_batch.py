"""Resumable file-only transforms. No sessions, saved paths or implicit overwrites."""

from __future__ import annotations

import hashlib
import json
import os
import stat
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Final

from PIL import Image

from imagen_cli.application import media_ops, postprocess_worker
from imagen_cli.application.postprocess_service import resolve_steps
from imagen_cli.storage.artifacts import MAX_BYTES
from imagen_cli.storage.safety import fsync_directory

_IMAGES: Final = frozenset(
    {
        ".png",
        ".jpg",
        ".jpeg",
        ".webp",
        ".avif",
        ".tif",
        ".tiff",
        ".bmp",
        ".gif",
        ".apng",
    }
)


def _sources(directory: Path, recursive: bool) -> list[Path]:
    files: list[Path] = []
    for entry in directory.iterdir():
        if entry.is_symlink() or entry.is_junction():
            continue
        if recursive and entry.is_dir():
            files.extend(_sources(entry, recursive))
        elif entry.suffix.lower() in _IMAGES and entry.is_file():
            files.append(entry)
    return sorted(files)


def _digest(path: Path, *, limit: int | None = None) -> str:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f"expected a regular file: {path}")
    if limit is not None and info.st_size > limit:
        raise ValueError("media byte limit exceeded")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _parameters(resolved: list[dict[str, Any]]) -> tuple[str, str, dict[int, str]]:
    last = resolved[-1]
    fmt = last["effective_params"]["format"] if last["op"] == "encode" else "png"
    if not isinstance(fmt, str) or fmt.lower() not in media_ops.FORMATS:
        raise ValueError("unknown output format")
    suffix = ".jpg" if media_ops.FORMATS[fmt.lower()] == "JPEG" else f".{fmt.lower()}"
    references: dict[int, str] = {}
    for index, step in enumerate(resolved):
        params = step["effective_params"]
        if step["op"] == "instructir":
            from .instructir import FILES, _verified

            if params["accept"] is not True or not params["model_dir"]:
                raise ValueError("InstructIR batch requires model_dir and accept=true")
            for name in FILES:
                _verified(Path(params["model_dir"]).expanduser(), name)
            step["model_files"] = FILES
        if step["op"] == "generative":
            if params["accept"] is not True:
                raise ValueError("generative batch requires explicit license consent: accept=true")
            folder = Path(params["model_dir"]).expanduser().resolve(strict=True)
            if not (folder / "model_index.json").is_file():
                raise ValueError("expected a local diffusion model directory")
            files = [*folder.glob("*"), *folder.glob("*/*")]
            step["model_files"] = {
                path.relative_to(folder).as_posix(): _digest(path.resolve(strict=True))
                for path in files
                if path.is_file() and path.suffix in {".json", ".safetensors", ".txt"}
            }
            if params["mask"]:
                references[index] = _digest(Path(params["mask"]).expanduser(), limit=MAX_BYTES)
                step["mask_sha256"] = references[index]
        if step["op"] == "chroma_transfer":
            references[index] = _digest(Path(params["reference"]), limit=MAX_BYTES)
            step["reference_sha256"] = references[index]
        if step["op"] in {"superres", "matte"}:
            if params["accept"]:
                raise ValueError("install model weights separately before local batch processing")
            from imagen_cli.application import matting, superres

            models = matting if step["op"] == "matte" else superres
            step["model_sha256"] = _digest(models.weights_path(params["model"]))
    encoded = json.dumps(resolved, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return suffix, hashlib.sha256(encoded.encode()).hexdigest(), references


def _publish(target: Path, data: bytes) -> None:
    """Link a complete, flushed file into place only if the name is still free."""
    with TemporaryDirectory(dir=target.parent, prefix=".imagen-stage-") as scratch:
        staged = Path(scratch) / "data"
        with staged.open("xb") as stream:
            staged.chmod(0o600)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(staged, target)
        fsync_directory(target.parent)


def _expected(receipt: Path, target: Path) -> str | None:
    try:
        info = receipt.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_size > 512:
        raise ValueError("invalid batch receipt")
    match json.loads(receipt.read_bytes()):
        case {"key": key, "sha256": str(digest)} as record if (
            len(record) == 2
            and key == target.stem
            and len(digest) == 64
            and all(c in "0123456789abcdef" for c in digest)
        ):
            return digest
        case _:
            raise ValueError("invalid batch receipt")


def _transform(
    source: Path,
    digest: str,
    pipeline: list[dict[str, Any]],
    target: Path,
    receipt: Path,
    references: dict[int, str],
) -> dict[str, Any]:
    for index, expected_reference in references.items():
        step = pipeline[index]
        key = "mask" if step["op"] == "generative" else "reference"
        path = Path(step["params"][key])
        if (
            _digest(path.expanduser() if key == "mask" else path, limit=MAX_BYTES)
            != expected_reference
        ):
            raise ValueError("reference changed during processing")
    expected = _expected(receipt, target)
    if target.exists() or target.is_symlink():
        if expected is None or _digest(target) != expected:
            raise ValueError(f"output changed or not owned by this batch: {target}")
        return {"status": "skipped", "reason": "resumed", "sha256": expected}

    data, metadata = postprocess_worker.execute(source, pipeline, source_sha256=digest)
    if _digest(source, limit=MAX_BYTES) != digest:
        raise ValueError("source changed during processing")
    if {ref["step"]: ref["sha256"] for ref in metadata.get("references", [])} != references:
        raise ValueError("reference changed during processing")
    checksum = hashlib.sha256(data).hexdigest()
    if expected is not None and checksum != expected:
        raise ValueError("regenerated result differs from the batch receipt")
    # Write ahead: after an interrupt, a receipt without a file is retryable;
    # no published output is trusted until its bytes match this receipt.
    if expected is None:
        record = json.dumps({"key": target.stem, "sha256": checksum}).encode()
        _publish(receipt, record)
    _publish(target, data)
    return {"status": "succeeded", "sha256": checksum}


def run(
    directory: str | Path,
    to: str | Path,
    pipeline: list[dict[str, Any]],
    *,
    recursive: bool = False,
) -> dict[str, Any]:
    """Render each distinct input once. Re-run with the same output directory to resume."""
    root, output = Path(directory).resolve(), Path(to).resolve()
    if not root.is_dir():
        raise ValueError(f"not an input directory: {root}")
    if root.is_relative_to(output) or output.is_relative_to(root):
        raise ValueError("input and output directories must not overlap")
    resolved = resolve_steps(pipeline)
    suffix, fingerprint, references = _parameters(resolved)
    sources = _sources(root, recursive)
    output.mkdir(parents=True, exist_ok=True)
    receipts = output / ".imagen-batch"
    receipts.mkdir(mode=0o700, exist_ok=True)
    if receipts.is_symlink() or receipts.is_junction():
        raise ValueError("batch state must be a real directory")

    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    counts = {"succeeded": 0, "skipped": 0, "failed": 0}
    for source in sources:
        item: dict[str, Any] = {"source": str(source)}
        try:
            digest = _digest(source, limit=MAX_BYTES)
            key = hashlib.sha256(f"{digest}:{fingerprint}".encode()).hexdigest()
            target = output / f"{key}{suffix}"
            receipt = receipts / f"{key}.json"
            item.update(source_sha256=digest, path=str(target))
            result = _transform(source, digest, pipeline, target, receipt, references)
            if result["status"] == "skipped" and key in seen:
                result["reason"] = "duplicate"
            seen.add(key)
            item.update(result)
        except (OSError, ValueError, Image.DecompressionBombError) as error:
            item.update(status="failed", error=str(error))
        counts[item["status"]] += 1
        items.append(item)
    return {
        "directory": str(root),
        "to": str(output),
        "recursive": recursive,
        "pipeline_sha256": fingerprint,
        "total": len(items),
        **counts,
        "items": items,
    }
