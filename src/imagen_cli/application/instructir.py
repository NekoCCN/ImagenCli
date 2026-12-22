"""InstructIR 7D with five fixed English instructions and BGE Micro v2."""

import hashlib
import io
import json
from importlib import import_module
from pathlib import Path
from typing import Any

from PIL import Image

FILES = {
    "im_instructir-7d.pt": "f28d8f0f66ff57449ebe2be52241dfdd53a3dfab1003d63e65493f96ea152fd0",
    "lm_instructir-7d.pt": "b239e5d5dbc811813a90e709f9647dead0e35a96a294a7d6c5263da549016fe6",
    "model.safetensors": "792472b64c3ca1c725e55f6a9d2a58143d4ce6b3ffde05bf55bc8427cb3733c8",
}
# TaylorAI/bge-micro-v2 WordPiece IDs: remove <degradation> from this image.
TASKS = {
    "denoise": [6366, 5005],
    "derain": [6366, 4542],
    "dehaze": [6366, 16332],
    "deblur": [6366, 14819],
    "lowlight": [4408, 2368],
}


def _verified(folder: Path, name: str) -> bytes:
    path = folder / name
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 64000000:
        raise ValueError(f"missing or invalid pinned weight: {name}")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != FILES[name]:
        raise ValueError(f"InstructIR weight digest mismatch: {name}")
    return data


def _embedding(torch: Any, raw: bytes, head: Any, task: str) -> Any:
    # The pinned checkpoint stores FP16 despite float32 in the model config.
    offset = 8 + int.from_bytes(raw[:8], "little")
    header = json.loads(raw[8:offset])
    buffer = bytearray(raw[offset:])
    f = torch.nn.functional

    def tensor(name: str) -> Any:
        desc = header[name]
        if desc["dtype"] != "F16":
            raise ValueError("unexpected BGE precision")
        start, end = desc["data_offsets"]
        return (
            torch.frombuffer(buffer, dtype=torch.float16, offset=start, count=(end - start) // 2)
            .reshape(desc["shape"])
            .float()
        )

    def norm(x: Any, key: str) -> Any:
        return f.layer_norm(x, (384,), tensor(key + ".weight"), tensor(key + ".bias"), 1e-12)

    def linear(x: Any, key: str) -> Any:
        return f.linear(x, tensor(key + ".weight"), tensor(key + ".bias"))

    ids = [101, *TASKS[task], *([] if task == "lowlight" else [2013]), 2023, 3746, 1012, 102]
    x = tensor("embeddings.word_embeddings.weight")[ids]
    x += tensor("embeddings.position_embeddings.weight")[: len(ids)]
    x += tensor("embeddings.token_type_embeddings.weight")[0]
    x = norm(x, "embeddings.LayerNorm")
    for i in range(3):
        prefix = f"encoder.layer.{i}."
        q, k, v = (
            linear(x, prefix + "attention.self." + key).reshape(-1, 12, 32).transpose(0, 1)
            for key in ("query", "key", "value")
        )
        context = f.scaled_dot_product_attention(q, k, v).transpose(0, 1).reshape(-1, 384)
        x = norm(
            x + linear(context, prefix + "attention.output.dense"),
            prefix + "attention.output.LayerNorm",
        )
        inner = f.gelu(linear(x, prefix + "intermediate.dense"))
        x = norm(x + linear(inner, prefix + "output.dense"), prefix + "output.LayerNorm")
    pooled = f.normalize(x.mean(0, keepdim=True))
    return f.normalize(f.linear(pooled, head["fc1.weight"], head["fc1.bias"]))


def _restore(torch: Any, weights: Any, embedding: Any, image: Any) -> Any:
    f = torch.nn.functional

    def conv(x: Any, key: str, stride: int = 1) -> Any:
        w = weights[key + ".weight"]
        return f.conv2d(
            x,
            w,
            weights.get(key + ".bias"),
            stride,
            int(w.shape[-1] == 3),
            groups=x.shape[1] // w.shape[1],
        )

    def norm(x: Any, key: str) -> Any:
        y = f.layer_norm(
            x.movedim(1, -1), (x.shape[1],), weights[key + ".weight"], weights[key + ".bias"], 1e-6
        )
        return y.movedim(-1, 1)

    def gate(x: Any) -> Any:
        a, b = x.chunk(2, dim=1)
        return a * b

    def block(x: Any, p: str) -> Any:
        z = gate(conv(conv(norm(x, p + "norm1"), p + "conv1"), p + "conv2"))
        z = z * conv(z.mean((2, 3), keepdim=True), p + "sca.1")
        y = x + weights[p + "beta"] * conv(z, p + "conv3")
        return y + weights[p + "gamma"] * conv(
            gate(conv(norm(y, p + "norm2"), p + "conv4")), p + "conv5"
        )

    def condition(x: Any, p: str) -> Any:
        g = f.linear(embedding, weights[p + "fc.weight"], weights[p + "fc.bias"]).sigmoid()
        return x + block(
            (x * weights[p + "gamma"] + weights[p + "beta"]) * g[:, :, None, None], p + "block."
        )

    h, w = image.shape[-2:]
    padded = f.pad(image, (0, -w % 16, 0, -h % 16))
    x = conv(padded, "intro")
    skips = []
    for i, depth in enumerate((2, 2, 4, 8)):
        for j in range(depth):
            x = block(x, f"encoders.{i}.{j}.")
        x = condition(x, f"enc_cond.{i}.")
        skips.append(x)
        x = conv(x, f"downs.{i}", 2)
    for j in range(4):
        x = block(x, f"middle_blks.{j}.")
    for i, skip in enumerate(reversed(skips)):
        x = f.pixel_shuffle(conv(x, f"ups.{i}.0"), 2) + skip
        for j in range(2):
            x = block(x, f"decoders.{i}.{j}.")
        x = condition(x, f"dec_cond.{i}.")
    return (conv(x, "ending") + padded)[:, :, :h, :w].clamp(0, 1)


def op(
    image: Image.Image, *, model_dir: str = "", task: str = "denoise", accept: bool = False
) -> Image.Image:
    if accept is not True:
        raise ValueError("InstructIR requires accept=true for this run")
    if not isinstance(task, str) or task not in TASKS:
        raise ValueError("unknown InstructIR task")
    if not isinstance(model_dir, str) or not model_dir.strip():
        raise ValueError("model_dir is required")
    folder = Path(model_dir).expanduser()
    data = [_verified(folder, name) for name in FILES]
    try:
        torch = import_module("torch")
        np = import_module("numpy")
    except ImportError as exc:
        raise ValueError("InstructIR requires ai-torch") from exc
    from .superres import tiled_upscale

    weights, head = (
        torch.load(io.BytesIO(raw), weights_only=True, map_location="cpu") for raw in data[:2]
    )
    rgb = image.convert("RGB")
    alpha = image.getchannel("A") if "A" in image.getbands() else None
    if alpha is not None:
        rgb = Image.composite(
            rgb, Image.new("RGB", image.size), alpha.point(lambda v: 255 if v else 0)
        )
    with torch.inference_mode():
        embedding = _embedding(torch, data[2], head, task)

        def run(tile: Any) -> Any:
            x = torch.from_numpy(tile.copy()).permute(2, 0, 1)[None].float() / 255
            out = _restore(torch, weights, embedding, x)
            return (out[0].permute(1, 2, 0) * 255).round().numpy()

        result = Image.fromarray(tiled_upscale(np.asarray(rgb), run, scale=1, tile=320, overlap=32))
    if alpha is not None:
        result.paste(image.convert("RGB"), mask=alpha.point(lambda v: 0 if v else 255))
        result.putalpha(alpha)
    return result
