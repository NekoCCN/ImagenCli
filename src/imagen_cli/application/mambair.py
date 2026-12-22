"""CPU inference for the two pinned MambaIR v1 restoration state dictionaries.

Architecture: Guo et al., MambaIR (ECCV 2024), https://github.com/csguoh/MambaIR.
The scan keeps one recurrent state per direction, not one per image pixel.
"""

import io
from typing import TYPE_CHECKING, Any

import torch
import torch.nn.functional as F

if TYPE_CHECKING:
    from imagen_cli.application.superres import Runner


def runner(data: bytes, *, jpeg: bool) -> "Runner":
    weights = torch.load(io.BytesIO(data), map_location="cpu", weights_only=True)["params"]

    def run(tile: Any) -> Any:
        threads = torch.get_num_threads()
        try:
            torch.set_num_threads(min(threads, 4))
            return restore(tile, weights, jpeg=jpeg)
        finally:
            torch.set_num_threads(threads)

    return run


def _scan(x: Any, weights: dict[str, Any], prefix: str) -> Any:
    channels, height, width = x.shape
    pair = torch.stack((x.flatten(1), x.transpose(1, 2).flatten(1)))
    paths = torch.cat((pair, pair.flip(-1)))
    projection = weights[prefix + "x_proj_weight"] @ paths
    delta, b, c = projection.split((12, 16, 16), dim=1)
    steps = F.softplus(
        weights[prefix + "dt_projs_weight"] @ delta + weights[prefix + "dt_projs_bias"][..., None]
    )
    rates = -weights[prefix + "A_logs"].exp().reshape(4, channels, 16)
    state = torch.zeros_like(rates)
    response = paths * weights[prefix + "Ds"].reshape(4, channels, 1)
    # Keep each time slice contiguous for the CPU inner loop.
    dt, drive, readout = (v.permute(2, 0, 1).contiguous() for v in (steps, steps * paths, c))
    inputs = b.permute(2, 0, 1).contiguous()
    for t in range(width * height):
        state.mul_((rates * dt[t, :, :, None]).exp_())
        state.addcmul_(drive[t, :, :, None], inputs[t, :, None, :])
        response[:, :, t].add_((state * readout[t, :, None, :]).sum(-1))
    merged = response[:2] + response[2:].flip(-1)
    return merged[0].reshape_as(x) + merged[1].reshape(channels, width, height).transpose(1, 2)


def restore(rgb: Any, weights: dict[str, Any], *, jpeg: bool) -> Any:
    """Map a single HWC tile in byte units to corrected float RGB in byte units."""

    def conv(x: Any, p: str, groups: int = 1) -> Any:
        kernel = weights[p + ".weight"]
        return F.conv2d(
            x, kernel, weights[p + ".bias"], padding=kernel.size(-1) // 2, groups=groups
        )

    def norm(x: Any, p: str) -> Any:
        return F.layer_norm(x, (x.size(-1),), weights[p + ".weight"], weights[p + ".bias"])

    with torch.inference_mode():
        image = torch.tensor(rgb, dtype=torch.float32) / 255
        if jpeg:
            source = (image @ torch.tensor([0.299, 0.587, 0.114])).unsqueeze(-1)
        else:
            source = image - torch.tensor([0.4488, 0.4371, 0.4040])
        first = conv(source.movedim(-1, 0), "conv_first")
        x = norm(first.movedim(0, -1), "patch_embed.norm")
        for group in range(6):
            layer = f"layers.{group}."
            residual = x
            for block in range(6):
                base = f"{layer}residual_group.blocks.{block}."
                attn = base + "self_attention."
                projected = F.linear(norm(x, base + "ln_1"), weights[attn + "in_proj.weight"])
                features, gate = projected.chunk(2, -1)
                local = conv(features.movedim(-1, 0), attn + "conv2d", features.size(-1))
                scanned = _scan(F.silu(local), weights, attn).movedim(0, -1)
                gated = norm(scanned, attn + "out_norm") * F.silu(gate)
                x = x * weights[base + "skip_scale"] + F.linear(
                    gated, weights[attn + "out_proj.weight"]
                )
                cab = base + "conv_blk.cab."
                y = norm(x, base + "ln_2").movedim(-1, 0)
                y = conv(F.gelu(conv(y, cab + "0")), cab + "2")
                pooled = y.mean((1, 2), keepdim=True)
                squeeze = F.relu(conv(pooled, cab + "3.attention.1"))
                gain = conv(squeeze, cab + "3.attention.3").sigmoid()
                x = x * weights[base + "skip_scale2"] + (y * gain).movedim(0, -1)
            x = residual + conv(x.movedim(-1, 0), layer + "conv").movedim(0, -1)
        body = conv(norm(x, "norm").movedim(-1, 0), "conv_after_body")
        correction = conv(first + body, "conv_last").movedim(0, -1)
        return ((image + correction).clamp(0, 1) * 255).round().numpy()
