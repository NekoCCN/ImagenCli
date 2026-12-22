"""Deterministic side-window smoothing and bounded exposure curves."""

from collections.abc import Callable

import numpy as np
from PIL import Image

from .filters_restoration import _input, _number, _output


def side_window(image: Image.Image, *, radius: int = 2, strength: float = 1.0) -> Image.Image:
    """Yin et al., CVPR 2019, Algorithm 1: S-BOX with alpha-weighted RGB means."""
    if type(radius) is not int or not 1 <= radius <= 12:
        raise ValueError("radius must be an integer in [1, 12]")
    _number("strength", strength, 0, 1)
    rgb, alpha = _input(image)
    height, width = alpha.shape
    best = rgb.copy()
    distance = np.full(alpha.shape, np.inf)
    # A single summed-area table for premultiplied RGB and coverage. Clip
    # windows at the image boundary instead of sampling the opposite edge.
    integral = np.zeros((height + 1, width + 1, 4))
    integral[1:, 1:, :3] = rgb * alpha[..., None]
    integral[1:, 1:, 3] = alpha
    np.cumsum(integral, axis=0, out=integral)
    np.cumsum(integral, axis=1, out=integral)
    spans = ((-radius, 0), (0, radius), (-radius, radius))
    x = np.arange(width)
    # Limit temporary arrays on large photos; each stripe sees the whole integral.
    for start in range(0, height, 128):
        rows = slice(start, start + 128)
        y = np.arange(start, min(start + 128, height))[:, None]
        for dy in spans:
            for dx in spans:
                if dy == dx == spans[-1]:
                    continue
                left, right = np.maximum(x + dx[0], 0), np.minimum(x + dx[1] + 1, width)
                top, bottom = np.maximum(y + dy[0], 0), np.minimum(y + dy[1] + 1, height)
                total = (
                    integral[bottom, right]
                    - integral[top, right]
                    - integral[bottom, left]
                    + integral[top, left]
                )
                mean = total[..., :3] / np.maximum(total[..., 3:], 1e-10)
                error = np.sum((mean - rgb[rows]) ** 2, axis=2)
                take = (error < distance[rows]) & (alpha[rows] > 0)
                best[rows][take] = mean[take]
                distance[rows][take] = error[take]
    return _output(rgb + strength * (best - rgb), image)


def light_curve(image: Image.Image, *, amount: float = 0.4, iterations: int = 2) -> Image.Image:
    """Zero-DCE's iterative LE curve on max RGB, with a fixed gain, not DCE-Net."""
    _number("amount", amount, -1, 1)
    if type(iterations) is not int or not 1 <= iterations <= 8:
        raise ValueError("iterations must be an integer in [1, 8]")
    rgb, alpha = _input(image)
    result = rgb.copy()
    for _ in range(iterations):
        gain = 1 + amount * (1 - result.max(axis=2))
        result *= np.where(alpha > 0, gain, 1)[..., None]
    return _output(result, image)


OPS: dict[str, Callable[..., Image.Image]] = {
    "side_window": side_window,
    "light_curve": light_curve,
}
