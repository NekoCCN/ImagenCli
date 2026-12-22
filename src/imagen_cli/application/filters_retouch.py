"""Deterministic RGB repairs and toning, without face detection or trained priors."""

from collections.abc import Callable

import numpy as np
from PIL import Image

from .filters_advanced import _input, _joint_bilateral, _number, _output
from .filters_restoration import _LUMA, _gamut_luma


def _ridge(
    image: Image.Image, radius: int, threshold: float, strength: float, *, glare: bool
) -> Image.Image:
    _number("threshold", threshold, 0.01, 1)
    _number("strength", strength, 0, 1)
    rgb, alpha = _input(image)
    luma = rgb @ _LUMA
    result = rgb.copy()
    best = np.full_like(alpha, np.inf)
    # Use the most consistent pair across a ridge. Never reflect a missing
    # donor back across the image edge: that would erase one-sided steps.
    for dy, dx in ((0, radius), (radius, 0), (radius, radius), (radius, -radius)):
        if image.height <= 2 * dy or image.width <= 2 * abs(dx):
            continue

        def offset(sign: int, dy: int = dy, dx: int = dx) -> tuple[slice, slice]:
            y, x = dy + sign * dy, abs(dx) + sign * dx
            return slice(y, y + image.height - 2 * dy), slice(x, x + image.width - 2 * abs(dx))

        left, mid, right = offset(-1), offset(0), offset(1)
        gap = np.abs(luma[left] - luma[right])
        peak = luma[mid] - np.maximum(luma[left], luma[right])
        if not glare:
            peak = np.maximum(peak, np.minimum(luma[left], luma[right]) - luma[mid])
        # At a crossing, a diagonal may sample both the scratch and the
        # other side of the step. Require agreement independent of peak size.
        use = (peak >= threshold) & (gap < best[mid]) & (gap < threshold)
        use &= (alpha[left] > 0) & (alpha[right] > 0) & (alpha[mid] > 0)
        if not use.any():
            continue
        best[mid][use] = gap[use]
        a, b = alpha[left][use, None], alpha[right][use, None]
        base = (rgb[left][use] * a + rgb[right][use] * b) / (a + b)
        source = rgb[mid][use]
        if glare:
            # Invert a neutral white overlay, limited by the darkest channel.
            veil = np.min((source - base) / np.maximum(1 - base, 1e-6), axis=1)
            veil = np.clip(veil, 0, 0.9)[:, None]
            base = (source - veil) / (1 - veil)
        result[mid][use] = source + strength * (base - source)
    return _output(result, image, alpha)


def dereflect(
    image: Image.Image, *, radius: int = 8, threshold: float = 0.1, strength: float = 0.7
) -> Image.Image:
    """Suppress localized neutral glare brighter than both flanks."""
    _number("radius", radius, 1, 128, integer=True)
    return _ridge(image, radius, threshold, strength, glare=True)


def defade(image: Image.Image, *, strength: float = 0.85) -> Image.Image:
    """Stretch each channel between its coverage-weighted 1st and 99th percentiles."""
    _number("strength", strength, 0, 1)
    rgb, alpha = _input(image)
    for channel in rgb.transpose(2, 0, 1):
        hist = np.histogram(channel, bins=256, range=(0, 1), weights=alpha)[0].cumsum()
        low, high = np.searchsorted(hist, hist[-1] * np.array([0.01, 0.99]))
        if high - low >= 32:  # Avoid expanding noise in almost flat channels.
            restored = np.clip((channel * 255 - low) / (high - low), 0, 1)
            channel += strength * (restored - channel)
    return _output(rgb, image, alpha)


def scratch_repair(
    image: Image.Image, *, radius: int = 2, threshold: float = 0.18, strength: float = 1.0
) -> Image.Image:
    """Replace thin bright or dark outliers from opposing samples."""
    _number("radius", radius, 1, 12, integer=True)
    return _ridge(image, radius, threshold, strength, glare=False)


def _region(
    image: Image.Image, x: float, y: float, width: float, height: float, strength: float
) -> tuple[slice, slice]:
    _number("x", x, 0, 1)
    _number("y", y, 0, 1)
    _number("width", width, 0.001, 1)
    _number("height", height, 0.001, 1)
    _number("strength", strength, 0, 1)

    def span(center: float, size: float, length: int) -> slice:
        count = max(1, round(length * size))
        start = round((length - 1) * center - (count - 1) / 2)
        start = min(length - 1, max(1 - count, start))
        return slice(max(0, start), min(length, start + count))

    return span(y, height, image.height), span(x, width, image.width)


def inpaint(
    image: Image.Image,
    *,
    x: float = 0.5,
    y: float = 0.5,
    width: float = 0.2,
    height: float = 0.2,
    strength: float = 1.0,
) -> Image.Image:
    """Fill a normalized rectangle by interpolating from visible boundary pixels."""
    rows, cols = _region(image, x, y, width, height, strength)
    rgb, alpha = _input(image)
    target = rgb[rows, cols]
    total = np.zeros_like(target)
    weight = np.zeros_like(target[..., :1])
    # Inverse distances give linear interpolation between opposite sides.
    for col in (cols.start - 1, cols.stop):
        if 0 <= col < image.width:
            distance = np.abs(np.arange(cols.start, cols.stop) - col)
            w = alpha[rows, col, None, None] / distance[None, :, None]
            total += w * rgb[rows, col, None, :]
            weight += w
    for row in (rows.start - 1, rows.stop):
        if 0 <= row < image.height:
            distance = np.abs(np.arange(rows.start, rows.stop) - row)
            w = alpha[row, cols, None] / distance[:, None, None]
            total += w * rgb[row, cols]
            weight += w
    fill = np.divide(total, weight, out=target.copy(), where=weight > 0)
    target += strength * (fill - target)
    return _output(rgb, image, alpha)


def colorize(image: Image.Image, *, strength: float = 0.8) -> Image.Image:
    """Map grayscale tones to cool shadows and warm midtones at fixed luma."""
    _number("strength", strength, 0, 1)
    rgb, alpha = _input(image)
    luma = rgb @ _LUMA
    palette = np.array([[0, 0, 0], [0.1, 0.25, 0.42], [0.8, 0.57, 0.4], [1, 1, 1]])
    tint = np.stack([np.interp(luma, [0, 0.25, 0.6, 1], c) for c in palette.T], axis=2)
    return _output(rgb + strength * (_gamut_luma(tint, luma) - rgb), image, alpha)


def portrait_retouch(
    image: Image.Image,
    *,
    x: float = 0.5,
    y: float = 0.5,
    width: float = 0.5,
    height: float = 0.65,
    radius: int = 3,
    strength: float = 0.65,
) -> Image.Image:
    """Feather bilateral smoothing within a user-directed portrait ellipse."""
    _number("radius", radius, 1, 8, integer=True)
    rows, cols = _region(image, x, y, width, height, strength)
    rgb, alpha = _input(image)
    target = rgb[rows, cols]
    dx = (np.arange(cols.start, cols.stop) - x * (image.width - 1)) / (width * image.width)
    dy = (np.arange(rows.start, rows.stop) - y * (image.height - 1)) / (height * image.height)
    mask = np.clip(4 * (1 - 4 * (dx**2 + dy[:, None] ** 2)), 0, 1)
    smooth = _joint_bilateral(target, target, alpha[rows, cols] * mask, radius / 3, 0.15)
    target += strength * mask[..., None] * (smooth - target)
    return _output(rgb, image, alpha)


OPS: dict[str, Callable[..., Image.Image]] = {
    "dereflect": dereflect,
    "defade": defade,
    "scratch_repair": scratch_repair,
    "inpaint": inpaint,
    "colorize": colorize,
    "portrait_retouch": portrait_retouch,
}
