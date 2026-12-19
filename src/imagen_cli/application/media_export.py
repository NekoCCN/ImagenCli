"""Route single media exports without exposing a temporary destination to callers."""

from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from imagen_cli.application.transfer_service import import_image
from imagen_cli.i18n import t
from imagen_cli.storage.artifacts import ArtifactStore
from imagen_cli.storage.repositories import Repositories


def export_media(
    repositories: Repositories, store: ArtifactStore, command: str, args: dict[str, Any]
) -> tuple[str, dict[str, Any]]:
    source = None
    if "artifact" in args:
        source = store.get(args["artifact"])
        if source is None:
            return "not_found", {}

    def convert(options: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        if command == "video export":
            from imagen_cli.application.video_export import export_video

            if source is not None:
                options = {**options, "file": str(source)}
            status, result = export_video(options)
            if source is not None and status == "succeeded":
                result["source"] = args["artifact"]
            return status, result
        from imagen_cli.application.image_export import export_images

        return export_images(options, source)

    if not args.get("store"):
        return convert(args)
    session = repositories.get("sessions", args["session"])
    if not session or session.get("deleted_at"):
        return "not_found", {}
    fmt = args["format"]
    if fmt in {"pdf", "qoi"}:
        raise ValueError(t(f"Cannot store {fmt}; use --to.", f"{fmt} 不支持入库，请使用 --to。"))
    with TemporaryDirectory() as scratch:
        target = Path(scratch) / f"export.{fmt}"
        status, result = convert({**args, "to": str(target)})
        if status != "succeeded":
            return status, result
        imported = import_image(repositories, store, args["session"], target)
        return status, {**result, **imported, "stored": True}
