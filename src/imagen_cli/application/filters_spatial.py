"""Seeded object masks and calibrated rectified stereo maps, in source geometry."""

from collections.abc import Callable

import numpy as np
from PIL import Image

from .filters_advanced import _box, _number


def _check(image: Image.Image) -> None:
    if not 0 < image.width * image.height <= 12_000_000:
        raise ValueError("spatial filters require 1 to 12000000 pixels")
    if image.mode not in {"RGB", "RGBA"}:
        raise ValueError("expected RGB or RGBA")


def _paint(pixels: np.ndarray, values: np.ndarray) -> Image.Image:
    result = pixels.copy()
    visible = pixels[..., 3] > 0 if pixels.shape[2] == 4 else True
    np.copyto(result[..., :3], values[..., None], where=np.expand_dims(visible, -1))
    return Image.fromarray(result)


def object_segment(
    image: Image.Image, *, seed_x: float = 0.5, seed_y: float = 0.5, threshold: float = 0.2
) -> Image.Image:
    """Select the seed's four-connected component within a fixed RGB distance."""
    pixels, eligible, x, y = _candidates(image, seed_x, seed_y, threshold)
    mask = np.zeros(eligible.shape, dtype=np.uint8)
    stack = np.empty(eligible.size, dtype=np.int32)
    _fill(eligible, mask, stack, x, y, 255)
    return _paint(pixels, mask)


def _candidates(
    image: Image.Image, seed_x: float, seed_y: float, threshold: float
) -> tuple[np.ndarray, np.ndarray, int, int]:
    _number("seed_x", seed_x, 0, 1)
    _number("seed_y", seed_y, 0, 1)
    _number("threshold", threshold, 0, 1)
    _check(image)
    x, y = round(seed_x * (image.width - 1)), round(seed_y * (image.height - 1))
    pixels = np.asarray(image)
    if image.mode == "RGBA" and not pixels[y, x, 3]:
        raise ValueError("seed must be visible")
    distance = np.zeros(pixels.shape[:2], dtype=np.int32)
    for channel in range(3):
        delta = pixels[..., channel].astype(np.int32) - int(pixels[y, x, channel])
        distance += delta * delta
    eligible = distance <= 3 * (255 * threshold) ** 2
    if image.mode == "RGBA":
        eligible &= pixels[..., 3] > 0
    return pixels, eligible, x, y


def _fill(
    eligible: np.ndarray, mask: np.ndarray, stack: np.ndarray, x: int, y: int, label: int
) -> None:
    height, width = eligible.shape
    stack[0] = y * width + x
    count = 1
    eligible[y, x] = False
    while count:
        count -= 1
        y, x = divmod(int(stack[count]), width)
        start, stop = x, x + 1
        while start and eligible[y, start - 1]:
            start -= 1
        while stop < width and eligible[y, stop]:
            stop += 1
        mask[y, start:stop] = label
        eligible[y, start:stop] = False
        for row in (y - 1, y + 1):
            if 0 <= row < height:
                span = eligible[row, start:stop]
                # Push one seed for each run in the adjacent row.
                seeds = np.flatnonzero(span & ~np.r_[False, span[:-1]]) + start
                eligible[row, seeds] = False
                stack[count : count + len(seeds)] = row * width + seeds
                count += len(seeds)


def instance_labels(
    image: Image.Image,
    *,
    seed_x: float = 0.5,
    seed_y: float = 0.5,
    threshold: float = 0.2,
    min_area: int = 4,
) -> Image.Image:
    _number("min_area", min_area, 1, 12000000, integer=True)
    pixels, eligible, _, _ = _candidates(image, seed_x, seed_y, threshold)
    labels = np.zeros(eligible.shape, dtype=np.int32)
    stack = np.empty(eligible.size, dtype=np.int32)
    count = 0
    for y, row in enumerate(eligible):
        for x in np.flatnonzero(row & ~np.r_[False, row[:-1]]):
            if row[x]:
                count += 1
                _fill(eligible, labels, stack, int(x), y, count)
    keep = np.bincount(labels.ravel(), minlength=count + 1) >= min_area
    keep[0] = False
    if keep.sum() > 255:
        raise ValueError("more than 255 instances; increase min_area or lower threshold")
    mapping = np.where(keep, keep.cumsum(), 0).astype(np.uint8)
    return _paint(pixels, mapping[labels])


def _match(pair: np.ndarray, radius: int, limit: int) -> np.ndarray:
    """Stream weighted block SAD, sharing each cost between the two directions."""
    h, full_width, channels = pair.shape
    w = full_width // 2
    colors = pair[..., :3].astype(np.float32)
    alpha = pair[..., 3].astype(np.float32) / 255 if channels == 4 else np.ones((h, full_width))
    best = np.full((h, full_width), np.inf)
    second = best.copy()
    disparity = np.zeros(best.shape, dtype=np.int16)
    for d in range(limit + 1):
        left = slice(d, w)
        right = slice(w, full_width - d)
        weights = alpha[:, left] * alpha[:, right]
        support = _box(weights, radius)
        error = np.abs(colors[:, left] - colors[:, right]).mean(axis=2)
        cost = _box(error * weights, radius) / np.maximum(support, 1e-12)
        cost[(weights == 0) | (support < 0.25 * (2 * radius + 1) ** 2)] = np.inf
        for view in (left, right):
            old = best[:, view]
            better = cost < old
            second[:, view] = np.where(better, old, np.minimum(second[:, view], cost))
            disparity[:, view][better] = d
            np.minimum(old, cost, out=old)

    # Zero disparity competes but has no finite depth. Reject poor and ambiguous matches.
    disparity[(best > 30) | (second <= best * 1.1 + 1) | ~np.isfinite(second)] = 0
    dl = disparity[:, :w]
    dr = disparity[:, w:]
    columns = np.arange(w)
    consistent = np.empty_like(disparity)
    consistent[:, :w] = dl * (dl == np.take_along_axis(dr, columns - dl, axis=1))
    consistent[:, w:] = dr * (dr == np.take_along_axis(dl, columns + dr, axis=1))
    return consistent


def stereo_depth(
    image: Image.Image,
    *,
    focal_px: float = 800,
    baseline_mm: float = 60,
    max_depth_mm: float = 10000,
    max_disparity: int = 32,
    radius: int = 2,
) -> Image.Image:
    """Rectified left|right pair. Gray = round(255 * Z / max_depth_mm), 0 invalid."""
    _number("focal_px", focal_px, 1, 100000)
    _number("baseline_mm", baseline_mm, 0.01, 10000)
    _number("max_depth_mm", max_depth_mm, 1, 10000000)
    _number("max_disparity", max_disparity, 1, 256, integer=True)
    _number("radius", radius, 1, 8, integer=True)
    _check(image)
    width = image.width // 2
    if image.width % 2 or min(width - 1, image.height) < 2 * radius + 1:
        raise ValueError("expected equal side-by-side views large enough for the matching window")
    limit = min(max_disparity, width - (2 * radius + 1))
    if image.width > 16384 or image.height * width * (limit + 1) > 300_000_000:
        raise ValueError("stereo width or disparity search exceeds resource limit")
    pixels = np.asarray(image)
    values = np.zeros(pixels.shape[:2], dtype=np.uint8)
    scale = 255.0 * focal_px * baseline_mm / max_depth_mm
    # Include a window halo so stripe boundaries never act as image borders.
    rows = max(1, 262144 // image.width)
    for start in range(0, image.height, rows):
        stop = min(start + rows, image.height)
        top = max(0, start - radius)
        block = _match(pixels[top : stop + radius], radius, limit)
        d = block[start - top : stop - top]
        gray = np.clip(np.rint(scale / np.maximum(d, 1)), 1, 255)
        values[start:stop] = np.where(d > 0, gray, 0)
    return _paint(pixels, values)


OPS: dict[str, Callable[..., Image.Image]] = {
    "instance_labels": instance_labels,
    "object_segment": object_segment,
    "stereo_depth": stereo_depth,
}
