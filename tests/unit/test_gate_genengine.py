from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from PIL import Image

from imagen_cli.application import generative as gen


@pytest.fixture
def model(tmp_path: Path) -> str:
    return str(tmp_path)


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    seen = []

    def infer(image: Image.Image, mask: Image.Image | None, params: dict[str, Any]) -> Image.Image:
        seen.append((image, mask, params))
        return Image.new("RGB", image.size, "red")

    monkeypatch.setattr(gen, "_infer", infer)
    return seen


@pytest.mark.parametrize(
    "bad",
    [
        {"strength": 0},
        {"strength": float("nan")},
        {"steps": True},
        {"steps": 101},
        {"seed": -1},
        {"device": "mps"},
        {"mode": "other"},
        {"mode": "inpaint"},
        {"mode": "remove"},
        {"mode": "outpaint"},
        {"mask": "x"},
        {"left": 1},
        {"feather": 65},
        {"accept": 1},
        {"mode": "outpaint", "right": 1025},
    ],
)
def test_invalid(model: str, bad: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        gen.output_size((10, 10), dict(model_dir=model, **bad))


def test_preview_without_consent(model: str, calls: list[Any]) -> None:
    assert gen.output_size((3, 5), dict(model_dir=model, mode="upscale")) == (6, 10)
    with pytest.raises(ValueError, match="accept"):
        gen.op(Image.new("RGB", (3, 5)), model_dir=model)
    assert not calls


@pytest.mark.parametrize("mode", ["inpaint", "remove", "restore"])
def test_skin_mask(mode: str, model: str, calls: list[Any]) -> None:
    image = Image.new("RGBA", (25, 25), (10, 25, 200, 111))
    image.putpixel((10, 10), (200, 100, 55, 0))
    mask = Image.new("L", image.size)
    mask.paste(255, (4, 4, 21, 21))
    path = Path(model) / "mask.png"
    mask.save(path)
    out = gen.op(image, model_dir=model, mode=mode, mask=str(path), feather=3, accept=True)
    assert out.getpixel((3, 10)) == image.getpixel((3, 10))
    assert out.getpixel((10, 10)) == image.getpixel((10, 10))
    assert out.getpixel((13, 13)) == (255, 0, 0, 111)
    assert 10 < out.getpixel((4, 10))[0] < 255
    assert calls[0][1] is not None


@pytest.mark.parametrize(
    "mask", [Image.new("RGB", (8, 8), "white"), Image.new("L", (8, 8)), Image.new("L", (7, 8), 255)]
)
def test_bad_masks(model: str, mask: Image.Image, calls: list[Any]) -> None:
    path = Path(model) / "mask.png"
    mask.save(path)
    with pytest.raises(ValueError, match="mask"):
        gen.op(
            Image.new("RGB", (8, 8)), model_dir=model, mode="remove", mask=str(path), accept=True
        )
    assert not calls


def test_center(model: str, calls: list[Any]) -> None:
    image = Image.new("RGBA", (17, 9), (22, 44, 66, 0))
    out = gen.op(image, mode="outpaint", left=3, bottom=8, model_dir=model, accept=True)
    assert out.size == (20, 17)
    assert out.crop((3, 0, 20, 9)).tobytes() == image.tobytes()
    assert out.getpixel((0, 0)) == (255, 0, 0, 255)


@pytest.mark.parametrize("mode", ["restore", "upscale", "redraw"])
def test_conditioning(model: str, mode: str, calls: list[Any]) -> None:
    image = Image.new("RGBA", (1025, 180), (1, 2, 3, 255))
    image.paste((255, 0, 255, 0), (0, 0, 512, 180))
    out = gen.op(image, mode=mode, model_dir=model, strength=0.01, seed=456, accept=True)
    source, mask, params = calls[0]
    assert mask is None and params["seed"] == 456
    assert max(source.size) <= 768 and all(n % 8 == 0 for n in source.size)
    assert source.getpixel((0, 0)) != (255, 0, 255)
    assert source.getpixel((source.width - 1, 0)) == (1, 2, 3)
    assert out.size == ((2050, 360) if mode == "upscale" else image.size)
    assert out.getpixel((0, 0)) == (255, 0, 255, 0)


@pytest.mark.parametrize("device,variant", [("cpu", "fp16"), ("cuda", "fp16"), ("cpu", None)])
def test_safe_pipeline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, device: str, variant: str | None
) -> None:
    suffix = ".fp16" if variant else ""
    for name in (
        "model_index.json",
        "scheduler/scheduler_config.json",
        "tokenizer/vocab.json",
        "tokenizer/merges.txt",
        "feature_extractor/preprocessor_config.json",
        "text_encoder/config.json",
        "vae/config.json",
        "unet/config.json",
        "safety_checker/config.json",
        f"text_encoder/model{suffix}.safetensors",
        f"safety_checker/model{suffix}.safetensors",
        f"unet/diffusion_pytorch_model{suffix}.safetensors",
        f"vae/diffusion_pytorch_model{suffix}.safetensors",
    ):
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(
            '{"in_channels":9,"cross_attention_dim":768}' if name == "unet/config.json" else "{}"
        )
    torch, diff, clip, safety = (MagicMock() for _ in range(4))
    modules = {
        "torch": torch,
        "diffusers": diff,
        "transformers": clip,
        "diffusers.pipelines.stable_diffusion.safety_checker": safety,
    }
    monkeypatch.setattr(gen, "import_module", modules.__getitem__)
    image = Image.new("RGB", (64, 64))
    params = dict(
        model_dir=str(tmp_path),
        mode="remove",
        device=device,
        strength=0.35,
        steps=25,
        seed=123,
        prompt="",
        negative_prompt="",
    )
    gen._infer(image, image.convert("L"), params)
    checker = safety.StableDiffusionSafetyChecker.from_pretrained
    for loader in (
        diff.UNet2DConditionModel.from_pretrained,
        diff.AutoencoderKL.from_pretrained,
        clip.CLIPTextModel.from_pretrained,
        checker,
    ):
        kwargs = loader.call_args.kwargs
        assert kwargs.get("variant") == variant
        assert kwargs["torch_dtype"] is (torch.float32 if device == "cpu" else torch.float16)
        assert kwargs["use_safetensors"] and kwargs["local_files_only"]
    pipeline = diff.StableDiffusionInpaintPipeline.call_args.kwargs
    assert pipeline["safety_checker"] is checker.return_value
    assert pipeline["feature_extractor"] is clip.CLIPImageProcessor.from_pretrained.return_value
    assert pipeline.get("requires_safety_checker", True)
    (tmp_path / f"safety_checker/model{suffix}.safetensors").rename(tmp_path / "unused")
    with pytest.raises(ValueError, match="safety_checker"):
        gen._infer(image, None, params)
