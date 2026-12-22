"""Local SD 1.5 restoration. Preview never imports the inference stack."""

from __future__ import annotations

import hashlib
import io
import json
from importlib import import_module
from pathlib import Path
from typing import Any, cast

from PIL import Image, ImageChops, ImageFilter

from imagen_cli.storage.artifacts import MAX_BYTES

_GUIDES = {
    "redraw": "faithful detailed rendition, original composition and colors",
    "restore": "photo restoration, preserve identity and expression, natural skin, fine texture",
    "upscale": "high resolution, restore fine details, faithful textures, sharp focus",
    "remove": "empty background, seamless continuation of surrounding texture and lighting",
    "inpaint": "natural repair, seamless matching texture, perspective and lighting",
    "outpaint": "extend the scene, continuous background, matching perspective and lighting",
}
_EDGES = ("left", "right", "top", "bottom")
_LIMITS = {
    "steps": (1, 100),
    "seed": (0, 2147483647),
    "feather": (0, 64),
    **dict.fromkeys(_EDGES, (0, 1024)),
}


def validate_params(params: dict[str, Any]) -> None:
    text = {"mode", "device", "model_dir", "mask", "prompt", "negative_prompt"}
    if params.keys() - text - _LIMITS.keys() - {"strength", "accept"}:
        raise ValueError("unknown generative parameter")
    for key in text:
        if not isinstance(params.get(key, ""), str) or "\0" in params.get(key, ""):
            raise ValueError(f"invalid {key}")
    for key, (low, high) in _LIMITS.items():
        value = params.get(key, low)
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f"invalid {key}")
    strength = params.get("strength", 0.35)
    if type(strength) not in (int, float) or not 0 < strength <= 1:
        raise ValueError("invalid strength")
    if type(params.get("accept", False)) is not bool:
        raise ValueError("invalid accept")
    if params.get("device", "auto") not in ("auto", "cuda", "cpu"):
        raise ValueError("invalid device")
    mode = params.get("mode", "redraw")
    if mode not in _GUIDES:
        raise ValueError("invalid mode")
    if any(params.get(k, 0) for k in _EDGES) != (mode == "outpaint"):
        raise ValueError("only outpaint requires positive extension")
    mask = params.get("mask", "")
    if mode != "restore" and bool(mask) != (mode in ("remove", "inpaint")):
        raise ValueError("invalid mask for mode")
    if mask and not Path(mask).expanduser().is_file():
        raise ValueError("mask must be a local file")
    directory = params.get("model_dir", "")
    if not directory.strip() or not Path(directory).expanduser().is_dir():
        raise ValueError("model_dir must be a local directory")


def _mask(path: str, size: tuple[int, int]) -> Image.Image:
    try:
        with Path(path).expanduser().open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError("mask byte limit exceeded")
        with Image.open(io.BytesIO(raw)) as im:
            if im.mode != "L" or im.size != size or getattr(im, "n_frames", 1) != 1:
                raise ValueError("mask must be one L image matching input size")
            if not im.getbbox():
                raise ValueError("mask is empty")
            result = im.copy()
            result.info["mask_sha256"] = hashlib.sha256(raw).hexdigest()
            return result
    except (OSError, Image.DecompressionBombError) as exc:
        raise ValueError("invalid mask file") from exc


def _geometry(
    size: tuple[int, int], params: dict[str, Any]
) -> tuple[tuple[int, int], Image.Image | None]:
    validate_params(params)
    w, h = size
    factor = 2 if params.get("mode") == "upscale" else 1
    target = (
        w * factor + params.get("left", 0) + params.get("right", 0),
        h * factor + params.get("top", 0) + params.get("bottom", 0),
    )
    if min(size) < 1 or max(target) > 32768 or target[0] * target[1] > 16_777_216:
        raise ValueError("generative image exceeds size limits")
    return target, _mask(params["mask"], size) if params.get("mask") else None


def output_size(size: tuple[int, int], params: dict[str, Any]) -> tuple[int, int]:
    return _geometry(size, params)[0]


def _checkpoint(root: Path) -> tuple[int, str | None]:
    # Only fixed built-in component classes are instantiated. Never dispatch on model_index.
    variant = None if (root / "unet/diffusion_pytorch_model.safetensors").is_file() else "fp16"
    suffix = ".fp16" if variant else ""
    required = (
        "model_index.json",
        "scheduler/scheduler_config.json",
        "tokenizer/vocab.json",
        "tokenizer/merges.txt",
        "text_encoder/config.json",
        f"text_encoder/model{suffix}.safetensors",
        "feature_extractor/preprocessor_config.json",
        "safety_checker/config.json",
        f"safety_checker/model{suffix}.safetensors",
        "vae/config.json",
        f"vae/diffusion_pytorch_model{suffix}.safetensors",
        "unet/config.json",
        f"unet/diffusion_pytorch_model{suffix}.safetensors",
    )
    for name in required:
        if not (root / name).is_file():
            raise ValueError(f"missing local model file: {name}")
    for folder in (
        "text_encoder",
        "vae",
        "unet",
        "tokenizer",
        "scheduler",
        "feature_extractor",
        "safety_checker",
    ):
        for file in (root / folder).iterdir():
            # Official snapshots may contain parallel .bin files. Never load them.
            if file.suffix.lower() == ".py" or file.name == "adapter_config.json":
                raise ValueError(f"unsafe model file: {file.name}")
    config = json.loads((root / "unet/config.json").read_text("utf-8"))
    channels = config.get("in_channels")
    if channels not in (4, 9) or config.get("cross_attention_dim") != 768:
        raise ValueError("expected SD 1.5 UNet with 4 or 9 channels")
    return int(channels), variant


def _infer(image: Image.Image, mask: Image.Image | None, params: dict[str, Any]) -> Image.Image:
    root = Path(params["model_dir"]).expanduser().resolve(strict=True)
    channels, variant = _checkpoint(root)
    try:
        torch = import_module("torch")
        diff = import_module("diffusers")
        clip = import_module("transformers")
        safety = import_module("diffusers.pipelines.stable_diffusion.safety_checker")
    except ImportError as exc:
        raise ValueError(
            "generative requires torch, diffusers, transformers and safetensors"
        ) from exc
    device = params["device"]
    if device == "auto":
        device = "cuda" if torch.cuda.is_available() else "cpu"
    if device == "cuda" and not torch.cuda.is_available():
        raise ValueError("CUDA unavailable")
    dtype = torch.float16 if device == "cuda" else torch.float32
    opts = dict(local_files_only=True, use_safetensors=True, torch_dtype=dtype, variant=variant)
    unet = diff.UNet2DConditionModel.from_pretrained(root / "unet", **opts)
    cls = diff.StableDiffusionInpaintPipeline if mask else diff.StableDiffusionImg2ImgPipeline
    pipe = cls(
        unet=unet,
        vae=diff.AutoencoderKL.from_pretrained(root / "vae", **opts),
        text_encoder=clip.CLIPTextModel.from_pretrained(
            root / "text_encoder", trust_remote_code=False, **opts
        ),
        tokenizer=clip.CLIPTokenizer(
            vocab_file=str(root / "tokenizer/vocab.json"),
            merges_file=str(root / "tokenizer/merges.txt"),
            model_max_length=77,
        ),
        scheduler=diff.DDIMScheduler.from_pretrained(root / "scheduler", local_files_only=True),
        safety_checker=safety.StableDiffusionSafetyChecker.from_pretrained(
            root / "safety_checker", trust_remote_code=False, **opts
        ),
        feature_extractor=clip.CLIPImageProcessor.from_pretrained(
            root / "feature_extractor", local_files_only=True, trust_remote_code=False
        ),
        requires_safety_checker=True,
    ).to(device)
    pipe.set_progress_bar_config(disable=True)
    pipe.enable_attention_slicing()
    extra: dict[str, Any] = {}
    with torch.inference_mode():
        if mask is not None:
            extra.update(mask_image=mask, width=image.width, height=image.height)
        elif channels == 9:
            # Img2img denoises four channels. Supply the inpaint UNet's five auxiliary
            # channels at its first convolution only: no holes, full clean source latent.
            pixels = pipe.image_processor.preprocess(image).to(device=device, dtype=dtype)
            clean = pipe.vae.encode(pixels).latent_dist.mode() * pipe.vae.config.scaling_factor

            def condition(module: Any, args: tuple[Any, ...]) -> tuple[Any, ...]:
                sample = args[0]
                source = clean.expand(sample.shape[0], -1, -1, -1)
                return (torch.cat((sample, torch.zeros_like(sample[:, :1]), source), dim=1),)

            unet.conv_in.register_forward_pre_hook(condition)
        steps = params["steps"]
        # Both pipelines truncate steps * strength. Keep at least one denoising step.
        result = pipe(
            image=image,
            prompt=params["prompt"].strip() or _GUIDES[params["mode"]],
            negative_prompt=params["negative_prompt"].strip()
            or "blur, noise, artifacts, distorted features, oversharpening",
            generator=torch.Generator(device=device).manual_seed(params["seed"]),
            strength=max(params["strength"], 1.000001 / steps if steps > 1 else 1.0),
            num_inference_steps=steps,
            guidance_scale=6.0,
            **extra,
        )
        if result.nsfw_content_detected and result.nsfw_content_detected[0] is True:
            raise ValueError("generated image rejected by the model safety checker")
        return cast(Image.Image, result.images[0])


def op(
    image: Image.Image,
    *,
    mode: str = "redraw",
    model_dir: str = "",
    mask: str = "",
    prompt: str = "",
    negative_prompt: str = "",
    strength: float = 0.35,
    steps: int = 25,
    seed: int = 0,
    feather: int = 0,
    left: int = 0,
    right: int = 0,
    top: int = 0,
    bottom: int = 0,
    device: str = "auto",
    accept: bool = False,
) -> Image.Image:
    params = locals().copy()
    del params["image"]
    if accept is not True:
        raise ValueError("generative requires explicit accept=True per run")
    target, region = _geometry(image.size, params)
    mask_digest = region.info["mask_sha256"] if region is not None else None
    base = image.convert("RGBA")
    if mode == "outpaint":
        canvas = Image.new("RGBA", target, (127, 127, 127, 255))
        canvas.paste(base, (left, top))
        base = canvas
        region = Image.new("L", target, 255)
        region.paste(0, (left, top, left + image.width, top + image.height))
    elif mode == "upscale":
        enlarged = base.resize(target, Image.Resampling.LANCZOS)
        hidden = enlarged.getchannel("A").point(lambda x: 255 if not x else 0)
        enlarged.paste(base.convert("RGB").resize(target, Image.Resampling.NEAREST), mask=hidden)
        enlarged.putalpha(base.getchannel("A").resize(target, Image.Resampling.LANCZOS))
        base = enlarged
    scale = min(1.0, 768 / max(target))
    work = (max(64, round(target[0] * scale / 8) * 8), max(64, round(target[1] * scale / 8) * 8))
    alpha = base.getchannel("A")
    source = Image.new("RGB", target, (127, 127, 127))
    source.paste(base, mask=alpha)
    selection = None
    if region is not None:
        selection = region.resize(work, Image.Resampling.BOX).point(lambda x: 255 if x else 0)
        if not selection.getbbox():
            raise ValueError("mask too small for inference resolution")
    generated = _infer(source.resize(work, Image.Resampling.LANCZOS), selection, params)
    visible = alpha.point(lambda x: 255 if x else 0)
    if region is not None:
        if feather:
            # Blurring alone would bleed outside the original selection.
            region = ImageChops.multiply(region, region.filter(ImageFilter.BoxBlur(feather)))
        visible = ImageChops.multiply(visible, region)
    base.paste(generated.convert("RGB").resize(target, Image.Resampling.LANCZOS), mask=visible)
    base.putalpha(alpha)
    output = base.convert("RGB") if image.mode == "RGB" else base
    if mask_digest:
        output.info["generative_mask_sha256"] = mask_digest
    return output
