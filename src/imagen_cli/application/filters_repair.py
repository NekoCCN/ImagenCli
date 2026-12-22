"""Local RGB repairs with coverage-aware sampling and unchanged alpha."""

from collections.abc import Callable

import numpy as np
from PIL import Image

from .filters_advanced import _average, _gaussian, _input, _joint_bilateral, _number, _output
from .filters_restoration import _LUMA, _gamut_luma


def rl_deblur(
    image: Image.Image, *, sigma: float = 1.2, iterations: int = 6, regularization: float = 0.08
) -> Image.Image:
    """Gaussian Richardson-Lucy on luma, with a quadratic prior on the observed image."""
    _number("sigma", sigma, 0.5, 4)
    _number("iterations", iterations, 1, 20, integer=True)
    _number("regularization", regularization, 0, 1)
    rgb, alpha = _input(image)
    observed = rgb @ _LUMA
    estimate = observed.copy()
    coverage = np.maximum(_gaussian(alpha, sigma), 1e-12)
    for _ in range(iterations):
        prediction = _gaussian(estimate * alpha, sigma) / coverage
        ratio = observed / np.maximum(prediction, 1e-8)
        estimate *= _gaussian(ratio * alpha, sigma) / coverage
        # Proximal step toward the input after every update limits noise growth.
        estimate += regularization * (observed - estimate)
        np.clip(estimate, 0, 1, out=estimate)
    return _output(_gamut_luma(rgb, estimate), image, alpha)


def soft_shadow(image: Image.Image, *, radius: int = 24, strength: float = 0.7) -> Image.Image:
    """Lift local shadows toward brighter surroundings without lowering highlights."""
    _number("radius", radius, 2, 128, integer=True)
    _number("strength", strength, 0, 1)
    rgb, alpha = _input(image)
    peak = rgb.max(axis=2)
    # Separate fine detail from lighting, then favor well-lit samples within reach.
    base = _average(peak, alpha, max(1, radius // 6))
    lit = _average(base, alpha * base**4, radius)
    deficit = np.maximum(lit - np.maximum(base, peak), 0)
    gain = 1 + strength * np.minimum(deficit / np.maximum(base, 0.1), 2)
    gain = np.minimum(gain, 1 / np.maximum(peak, 1e-8))
    return _output(rgb * gain[..., None], image, alpha)


def alpha_decontaminate(
    image: Image.Image, *, radius: int = 3, strength: float = 1.0
) -> Image.Image:
    """Pull fringe RGB toward nearby opaque colors with joint bilateral guidance."""
    _number("radius", radius, 1, 8, integer=True)
    _number("strength", strength, 0, 1)
    rgb, alpha = _input(image)
    donors = alpha >= 0.95
    if strength == 0 or not donors.any() or not ((alpha > 0) & ~donors).any():
        return image.copy()
    foreground = _joint_bilateral(rgb, rgb, alpha * donors, radius / 3, 0.32)
    blend = strength * (1 - alpha) * ~donors
    return _output(rgb + blend[..., None] * (foreground - rgb), image, alpha)


def color_regions(
    image: Image.Image, *, radius: int = 2, threshold: float = 0.15, iterations: int = 3
) -> Image.Image:
    """Fixed-window color mean shift with a hard RGB range, not a global palette."""
    _number("radius", radius, 1, 6, integer=True)
    _number("threshold", threshold, 0.01, 1)
    _number("iterations", iterations, 1, 8, integer=True)
    rgb, alpha = _input(image)
    pads = ((radius, radius), (radius, radius))
    colors = np.pad(rgb, pads + ((0, 0),), mode="reflect")
    coverage = np.pad(alpha, pads, mode="reflect")
    result = rgb.copy()
    # Shift each pixel's range center against fixed input samples, in bounded stripes.
    for start in range(0, image.height, 64):
        center = result[start : start + 64]
        for _ in range(iterations):
            total = np.zeros_like(center)
            weights = np.zeros(center.shape[:2])
            for y in range(2 * radius + 1):
                rows = slice(start + y, start + y + len(center))
                for x in range(2 * radius + 1):
                    cols = slice(x, x + image.width)
                    sample = colors[rows, cols]
                    distance = np.sum((sample - center) ** 2, axis=2)
                    weight = coverage[rows, cols] * (distance <= threshold**2)
                    weights += weight
                    total += sample * weight[..., None]
            np.divide(total, weights[..., None], out=center, where=weights[..., None] > 0)
    return _output(result, image, alpha)


def _weather(
    image: Image.Image, radius: int, threshold: float, strength: float, *, streak: bool
) -> Image.Image:
    _number("radius", radius, 2, 8, integer=True)
    _number("threshold", threshold, 0.01, 1)
    _number("strength", strength, 0, 1)
    rgb, alpha = _input(image)
    luma = rgb @ _LUMA
    padded = np.pad(luma, radius, mode="reflect")
    coverage = np.pad(alpha, radius, mode="reflect")

    def sample(y: int, x: int) -> np.ndarray:
        rows = slice(radius + y, radius + y + image.height)
        cols = slice(radius + x, radius + x + image.width)
        return np.where(coverage[rows, cols] > 0, padded[rows, cols], luma)

    # A step edge is bright on at least one side. Require a local peak instead.
    peak = luma - np.maximum(sample(0, -radius), sample(0, radius)) > threshold
    if streak:
        support = np.zeros_like(luma)
        for y in (-2, -1, 1, 2):
            other = np.maximum.reduce([sample(y, x) for x in (-1, 0, 1)])
            support += other >= luma - threshold
        # Preserve long continuous vertical details such as window frames.
        extent = 3 * radius
        line = np.pad(peak | (alpha == 0), ((extent, extent), (0, 0)), mode="edge")
        continuous = peak.copy()
        for y in range(2 * extent + 1):
            continuous &= line[y : y + image.height]
        mask = peak & (support >= 2) & ~continuous
    else:
        vertical = np.maximum(sample(-radius, 0), sample(radius, 0))
        mask = peak & (luma - vertical > threshold) & (rgb.min(axis=2) > 0.6)
    valid = alpha * ~mask
    background = _average(rgb, valid, radius)
    blend = strength * (mask & (_average(valid, alpha, radius) > 0))
    return _output(rgb + (background - rgb) * blend[..., None], image, alpha)


def derain(
    image: Image.Image, *, radius: int = 3, threshold: float = 0.15, strength: float = 0.85
) -> Image.Image:
    """Suppress narrow bright streaks near vertical, not general haze or water drops."""
    return _weather(image, radius, threshold, strength, streak=True)


def desnow(
    image: Image.Image, *, radius: int = 3, threshold: float = 0.2, strength: float = 0.9
) -> Image.Image:
    """Reconstruct small bright flakes from their unmasked surroundings."""
    return _weather(image, radius, threshold, strength, streak=False)


def hdr_pair(image: Image.Image, *, stops: float = 2, exposure: float = 0) -> Image.Image:
    """Merge registered short|long sRGB exposures and tone-map scene radiance to SDR."""
    _number("stops", stops, 0.1, 12)
    _number("exposure", exposure, -8, 8)
    if image.width % 2:
        raise ValueError("expected matching short and long exposures side by side")
    rgb, alpha = _input(image)
    linear = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
    short, long = np.split(linear, 2, axis=1)
    a, b = np.split(alpha, 2, axis=1)
    # Prefer the long exposure in shadows; roll off before any channel clips.
    blend = np.clip((1 - long.max(axis=2)) / 0.45, 0, 1)
    weight = b * blend
    total = a * (1 - blend) + weight
    fraction = np.divide(weight, total, out=np.zeros_like(total), where=total > 0)
    fraction[a == 0] = 1
    radiance = short * (2**stops) * (1 - fraction[..., None]) + long * fraction[..., None]
    radiance *= 2**exposure
    mapped = radiance / (1 + radiance.max(axis=2, keepdims=True))
    encoded = np.where(mapped <= 0.0031308, 12.92 * mapped, 1.055 * mapped ** (1 / 2.4) - 0.055)
    original = image.crop((0, 0, image.width // 2, image.height))
    result = _output(encoded, original, np.maximum(a, b))
    if image.mode == "RGBA":
        result.putalpha(Image.fromarray(np.rint(np.maximum(a, b) * 255).astype(np.uint8)))
    return result


OPS: dict[str, Callable[..., Image.Image]] = {
    "hdr_pair": hdr_pair,
    "derain": derain,
    "desnow": desnow,
    "rl_deblur": rl_deblur,
    "soft_shadow": soft_shadow,
    "alpha_decontaminate": alpha_decontaminate,
    "color_regions": color_regions,
}
