from __future__ import annotations

import re
from typing import Any

GPU_CHOICES = {
    "modal": ("T4", "L4", "A10", "L40S", "A100", "A100-40GB", "A100-80GB",
              "RTX-PRO-6000", "H100", "H200", "B200", "B300"),
    "salad": ("RTX-3090", "RTX-3090-TI", "RTX-4090"),
    "colab": ("T4", "L4", "G4", "H100", "A100"),
}


def gpu_vendor(record: dict[str, Any]) -> str | None:
    if record.get("colab_session"):
        return "colab"
    vendor = record.get("gpu_vendor")
    return vendor if isinstance(vendor, str) and vendor in GPU_CHOICES else None


def gpu_choices(record: dict[str, Any]) -> tuple[str, ...]:
    return GPU_CHOICES.get(gpu_vendor(record) or "", ())


def matches(choice: str, name: object) -> bool:
    if not isinstance(name, str):
        return False
    model = re.sub(r"^(?:NVIDIA )?(?:TESLA |GEFORCE )?", "", name.strip().upper())
    model = re.sub(r"\s*\(\d+\s*GI?B\)$", "", model)
    model = re.sub(r"[ -]+", "-", model)
    if choice == "RTX-3090-TI":
        return model in {"RTX-3090-TI", "RTX-3090TI"}
    if choice in ("G4", "RTX-PRO-6000"):
        return model in {"RTX-PRO-6000-BLACKWELL-SERVER-EDITION", "RTX-PRO-6000"}
    if choice.startswith("A100"):
        match = re.fullmatch(r"A100(?:-(?:SXM4|PCIE))?(?:-(40GB|80GB))?", model)
        return bool(match and (choice == "A100" or match[1] == choice[5:]))
    if choice in ("H100", "H200", "B200", "B300"):
        return bool(re.fullmatch(choice + r"(?:-(?:PCIE|NVL|SXM\d?|\d+GB|HBM\dE?))*", model))
    return model == choice


def verify_gpu(required: str, vendor: str | None, name: object) -> None:
    expected, _, choice = required.partition(":")
    if expected != vendor or choice not in GPU_CHOICES.get(expected, ()):
        raise ValueError(f"Unsupported GPU {required} for {vendor or 'unknown provider'}")
    if not matches(choice, name):
        raise ValueError(f"GPU {required} required; detected {name or 'unknown'}. "
                         "Check remote status or select a matching registered endpoint.")


def qwen_warning(pipeline: str | None, gpu_vram_mb: int | None, *, pixels: int = 0,
                 tile: bool = False, cpu_offload: bool = False) -> str | None:
    if pipeline not in ("qwen-zimage", "qwen21-zimage"):
        return None
    from imagen_cli import i18n
    from imagen_cli.application.watermark_service import estimate_bytes

    risks = []
    estimate = estimate_bytes(pipeline, pixels, tile=tile, cpu_offload=cpu_offload)
    if type(gpu_vram_mb) is int and 0 < gpu_vram_mb * 1024**2 < estimate:
        need = f"{estimate / 1024**3:.2f} GiB"
        total = f"{gpu_vram_mb / 1024:.2f} GiB"
        risks.append(i18n.t(
            f"Estimated working memory {need} exceeds total GPU VRAM {total}.",
            f"预估工作内存 {need} 超过 GPU 总显存（VRAM）{total}。",
        ))
    if cpu_offload:
        risks.append(i18n.t(
            "CPU offload moves Qwen weights to host RAM, which may also run out.",
            "CPU 卸载会将 Qwen 权重移到主机内存（RAM），主机也可能内存不足。",
        ))
    return f"{pipeline}: {' '.join(risks)}" if risks else None
