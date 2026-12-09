"""Read-only signal comparison between two published artifacts."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from PIL import Image

from imagen_cli.storage.artifacts import ArtifactStore
from imagen_cli.storage.repositories import Repositories


def compare(
    repositories: Repositories | None,
    store: ArtifactStore | None,
    first: str | None = None,
    second: str | None = None,
    *,
    first_file: str | Path | None = None,
    second_file: str | Path | None = None,
) -> dict[str, Any]:
    try:
        from imagen_cli.application import filters_numpy
    except ImportError as error:
        raise ValueError("compare requires the postprocess extra") from error

    def _resolve(identity: str | None, path_value: str | Path | None) -> tuple[str, Path]:
        if identity is not None and path_value is not None:
            raise ValueError("give either an artifact id or a file path, not both")
        if path_value is not None:
            path = Path(path_value)
            if not path.is_file():
                raise FileNotFoundError(str(path))
            return str(path.absolute()), path
        if identity is None:
            raise ValueError("compare needs two artifact ids or two files")
        if repositories is None or store is None:
            raise ValueError("an artifact source needs a workspace database")
        row = repositories.get("artifacts", identity)
        if row is None:
            raise KeyError(identity)
        if row["save_state"] != "published":
            raise ValueError("artifact is not published")
        resolved = store.get(identity)
        if resolved is None:
            raise ValueError("artifact bytes are unavailable")
        return identity, resolved

    first_label, first_path = _resolve(first, first_file)
    second_label, second_path = _resolve(second, second_file)
    with Image.open(first_path) as one, Image.open(second_path) as two:
        one.load()
        two.load()
        if one.size != two.size:
            raise ValueError("artifacts have different dimensions")
        score = filters_numpy.psnr(one, two)
        similarity = filters_numpy.ssim(one, two)
        width, height = one.size
    result: dict[str, Any] = {
        "width": width,
        "height": height,
        "identical": math.isinf(score),
        "psnr": None if math.isinf(score) else round(score, 4),
        "ssim": round(similarity, 6),
        "ssim_metric": "local_gaussian_pillow_l_v1",
    }
    if first is not None and second is not None:
        result["first"] = first
        result["second"] = second
    else:
        result["files"] = [first_label, second_label]
    return result
