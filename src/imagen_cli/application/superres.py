"""Tiled restoration with pinned ONNX models or MambaIR CPU state dictionaries."""

from __future__ import annotations

import hashlib
import importlib.util
import io
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

from PIL import Image

from imagen_cli.application.model_weights import (
    MAX_WEIGHT_BYTES,
    download,
    ensure_weight,
    entry_row,
    record_digest,
    recorded_digest,
    weight_path,
    weight_state,
    weights_directory,
)
from imagen_cli.application.model_weights import (
    digest_path as shared_digest_path,
)

# Every downloadable entry is pinned to a SHA-256. Community ONNX conversions
# are labelled as such; entries without a URL require the user to place weights.
_MAMBA_URL = (
    "https://huggingface.co/cguoh/MambaIR/resolve/"
    "08119352234515c536cba32eb0f8531cab856970/MambaIRv1_ckpt/"
)
MANIFEST: dict[str, dict[str, Any]] = {
    "mambair-denoise-25": {
        "url": _MAMBA_URL + "ColorDN_MambaIR_level25.pth",
        "sha256": "a8c742bd2b57a375d81f13c13122bdee8e99dfe4459d97c6ce88dc40d3feee1d",
        "scale": 1,
        "task": "denoise",
        "license": "Apache-2.0",
        "category": "restoration",
        "usage": "Color Gaussian denoising, sigma 25 (PyTorch CPU)",
        "source": "https://huggingface.co/cguoh/MambaIR",
        "note": "MambaIR v1, CPU only; requires ai-torch. Use small images.",
        "suffix": ".pt",
    },
    "mambair-jpeg-30": {
        "url": _MAMBA_URL + "MambaIR_CAR_q30.pth",
        "sha256": "25be29d0087afc7ea560922a75d25b2dc1c30e7bbdbafff3b60982101bfc5b67",
        "scale": 1,
        "task": "dejpeg",
        "license": "Apache-2.0",
        "category": "restoration",
        "usage": "JPEG Q30 luminance restoration (PyTorch CPU)",
        "source": "https://huggingface.co/cguoh/MambaIR",
        "note": "MambaIR v1, CPU only; requires ai-torch. Use small images.",
        "suffix": ".pt",
    },
    "film-degrainer": {
        "url": "https://huggingface.co/notaneimu/onnx-image-models/resolve/main/1x-Film-Degrainer-1-000.onnx",
        "sha256": "8dae380741328caf5bf3abe29636732dc2db9b7e7a9a812d7314279cc7e682fa",
        "scale": 1,
        "task": "denoise",
        "license": "CC0-1.0",
        "category": "restoration",
        "usage": "Film and cel stills with visible grain or sensor noise",
        "source": "https://openmodeldb.info/models/1x-Film-Degrainer-1-000",
        "note": "Film-Degrainer by tika; community ONNX conversion by notaneimu",
    },
    "dejpg-srformer-light": {
        "url": "https://huggingface.co/notaneimu/onnx-image-models/resolve/main/1xDeJPG_SRFormer_light_fp32_64.onnx",
        "sha256": "63e85f102025f024aa92eb2d9a73851b5c3a342e6aedebd02f2bff985ef3bd3b",
        "scale": 1,
        "task": "dejpeg",
        "multiple": 8,
        "fixed_input": 64,
        "license": "CC-BY-4.0",
        "category": "restoration",
        "usage": "Compressed anime stills and screenshots with JPEG blocking",
        "source": "https://openmodeldb.info/models/1x-DeJPG-SRFormer-light",
        "note": "DeJPG_SRFormer_light by Helaman; ONNX conversion by notaneimu; "
        "attribution and indication of changes required",
    },
    "realesrgan-x4plus": {
        "url": "https://huggingface.co/SceneWorks/real-esrgan-onnx/resolve/main/real_esrgan_x4.onnx",
        "sha256": "5c586662929cbc686c1a5c38d9c060dbdb4ea5863a1f7672b8c0761e6b89c033",
        "scale": 4,
        "license": "BSD-3-Clause",
        "category": "general",
        "usage": "Photos and mixed content",
        "source": "https://huggingface.co/SceneWorks/real-esrgan-onnx",
    },
    "realesrgan-x2plus": {
        "url": "https://huggingface.co/SceneWorks/real-esrgan-onnx/resolve/main/real_esrgan_x2.onnx",
        "sha256": "7115ba92e8a1bfa63d68558ef006ef3d91273a068d321b1439f8bb1c9179002c",
        "scale": 2,
        "license": "BSD-3-Clause",
        "multiple": 2,
        "category": "general",
        "usage": "Photos and mixed content at 2x",
        "source": "https://huggingface.co/SceneWorks/real-esrgan-onnx",
    },
    "realesrgan-x4plus-anime": {
        "url": "https://huggingface.co/xiongjie/lightweight-real-ESRGAN-anime/resolve/main/RealESRGAN_x4plus_anime_4B32F.onnx",
        "sha256": "2208c7ae8db793330abf1248fbce15585ad317e921c456265572836b92926c9a",
        "scale": 4,
        "license": "BSD-3-Clause (upstream weights)",
        "category": "acg",
        "usage": "Anime illustrations and cel-shaded art at 4x",
        "source": "https://huggingface.co/xiongjie/lightweight-real-ESRGAN-anime",
        "note": "community ONNX export of RealESRGAN_x4plus_anime_6B",
    },
    "realesr-animevideov3": {
        "url": "https://huggingface.co/skillsafe-ai/realesr-animevideov3/resolve/main/model.onnx",
        "sha256": "78baa685a1a92cac6e14ab2af2a8ad0ef56fa48629563b1414e3a7acc54d86e2",
        "scale": 4,
        "license": "BSD-3-Clause",
        "category": "acg",
        "usage": "Cel animation frames and anime stills with flat color areas",
        "source": "https://huggingface.co/skillsafe-ai/realesr-animevideov3",
        "note": "AnimeVideo-v3 by Xintao Wang; reproducible ONNX conversion with pinned "
        "upstream digest and reference tensors",
    },
    "swinir-s-x2": {
        "url": "https://huggingface.co/notaneimu/onnx-image-models/resolve/main/002_lightweightSR_DIV2K_s64w8_SwinIR-S_x2.onnx",
        "sha256": "33706e22f983dfe2a16d10482392a957b22e342d106adf1a7886ef161903540a",
        "scale": 2,
        "license": "Apache-2.0 (upstream); export repo tagged other",
        "source": "https://huggingface.co/notaneimu/onnx-image-models",
        "multiple": 8,
        "fixed_input": 64,
    },
    "swinir-s-x4": {
        "url": "https://huggingface.co/notaneimu/onnx-image-models/resolve/main/002_lightweightSR_DIV2K_s64w8_SwinIR-S_x4.onnx",
        "sha256": "052d17a1ba08fa625f64305c9bf7e9ea5cf738e8fcd3a4e0b8160bce1c4ee7c2",
        "scale": 4,
        "license": "Apache-2.0 (upstream); export repo tagged other",
        "source": "https://huggingface.co/notaneimu/onnx-image-models",
        "multiple": 8,
        "fixed_input": 64,
    },
    "apisr-rrdb-x2": {
        "url": (
            "https://huggingface.co/Xenova/2x_APISR_RRDB_GAN_generator-onnx/resolve/"
            "6361f81701564a71fe9aed63b1f1a150e0340e8f/onnx/model.onnx"
        ),
        "sha256": "c0c1bd343db0da03de28c5eb82c1cadfd5c77f909c9351fffda047dd116a3a24",
        "scale": 2,
        "multiple": 4,
        "license": "GPL-3.0",
        "category": "acg",
        "usage": "Restore compressed anime frames and line art at 2x",
        "source": "https://huggingface.co/Xenova/2x_APISR_RRDB_GAN_generator-onnx",
        "note": "APISR RRDB GAN by Kiteretsu77; ONNX export by Xenova",
    },
    "apisr-grl-x4": {
        "url": (
            "https://huggingface.co/Xenova/4x_APISR_GRL_GAN_generator-onnx/resolve/"
            "5e55535f4fce1f4b3e4ab1c24835b86f08e7ba8f/onnx/model.onnx"
        ),
        "sha256": "fcd4116ebbfadc958e443d07a87b97494a06b2e0f6db1c3811335ba7b21edcfb",
        "scale": 4,
        # The GRL graph's reflect pad fails on four-pixel edge tiles.
        "multiple": 8,
        "license": "GPL-3.0",
        "category": "acg",
        "usage": "Recover fine outlines and textures in low-resolution anime stills at 4x",
        "source": "https://huggingface.co/Xenova/4x_APISR_GRL_GAN_generator-onnx",
        "note": "APISR GRL GAN by Kiteretsu77; ONNX export by Xenova",
    },
    "overexposure-compact": {
        "url": (
            "https://huggingface.co/notaneimu/onnx-image-models/resolve/"
            "f7bf1c91e94ef516900f68456528fa781e2e7174/1xOverExposureCorrection_compact.onnx"
        ),
        "sha256": "cbbe5762ad848bb9a0ae64bbc8cd9bda4f6b3803838dde816091d6359857e9e2",
        "scale": 1,
        "task": "exposure",
        "license": "CC-BY-4.0",
        "category": "restoration",
        "usage": "Tone down overexposed photos at original size",
        "source": "https://openmodeldb.info/models/1x-OverExposureCorrection-compact",
        "note": "OverExposureCorrection compact by Helaman; ONNX conversion by notaneimu; "
        "attribution and indication of changes required",
    },
    "underexposure-compact": {
        "url": (
            "https://huggingface.co/notaneimu/onnx-image-models/resolve/"
            "f7bf1c91e94ef516900f68456528fa781e2e7174/1xUnderExposureCorrection_compact.onnx"
        ),
        "sha256": "89cb9c0a5a6ca9796bf5c57aaddcfc75e815ce24a819cc3cd9c4dbe3df1bbe01",
        "scale": 1,
        "task": "exposure",
        "license": "CC-BY-4.0",
        "category": "restoration",
        "usage": "Brighten underexposed photos at original size",
        "source": "https://openmodeldb.info/models/1x-UnderExposureCorrection-compact",
        "note": "UnderExposureCorrection compact by Helaman; ONNX conversion by notaneimu; "
        "attribution and indication of changes required",
    },
    "skin-contrast": {
        "url": (
            "https://huggingface.co/notaneimu/onnx-image-models/resolve/"
            "f7bf1c91e94ef516900f68456528fa781e2e7174/1xSkinContrast-SuperUltraCompact.onnx"
        ),
        "sha256": "7852cfd13d951c97754f7593a5c440b0f3a44504fbf9bfd3bec439b50823bde5",
        "scale": 1,
        "task": "skin-contrast",
        "license": "CC0-1.0",
        "category": "restoration",
        "usage": "Enhance skin contrast in portraits; may also affect the background",
        "source": "https://openmodeldb.info/models/1x-SkinContrast-SuperUltraCompact",
        "note": "SkinContrast SuperUltraCompact by brigadeiro; ONNX conversion by notaneimu",
    },
}

PROVIDERS: dict[str, tuple[str, list[str]]] = {
    "cuda": ("CUDAExecutionProvider", ["CUDAExecutionProvider", "CPUExecutionProvider"]),
    "coreml": ("CoreMLExecutionProvider", ["CoreMLExecutionProvider", "CPUExecutionProvider"]),
    "dml": ("DmlExecutionProvider", ["DmlExecutionProvider", "CPUExecutionProvider"]),
    "openvino": (
        "OpenVINOExecutionProvider",
        ["OpenVINOExecutionProvider", "CPUExecutionProvider"],
    ),
    "cpu": ("CPUExecutionProvider", ["CPUExecutionProvider"]),
}
AUTO_ORDER = ("cuda", "coreml", "dml", "openvino", "cpu")


class Runner(Protocol):
    def __call__(self, tile: Any) -> Any: ...


_RUNTIME_MISSING = (
    "super-resolution needs the ai-onnx extra or a local runtime; run: "
    "imagen superres install --backend cpu --accept"
)


def _numpy() -> Any:
    try:
        import numpy
    except ImportError as error:
        raise ValueError(_RUNTIME_MISSING) from error
    return numpy


def _preload_providers() -> None:
    """Load pip-installed CUDA/cuDNN libraries before any session exists.

    ``onnxruntime-gpu`` ships no CUDA runtime of its own and does not search the
    ``nvidia-*`` wheels by default, so a session silently degrades to the CPU
    provider even though ``get_available_providers()`` lists CUDA. The helper is
    only defined on builds that can use it, and a system CUDA install still works
    when it fails.
    """
    try:
        import onnxruntime
    except ImportError:  # pragma: no cover - depends on the extra
        return
    preload = getattr(onnxruntime, "preload_dlls", None)
    if preload is None:
        return
    try:
        preload(directory="")
    except (OSError, RuntimeError, AttributeError):  # pragma: no cover - no nvidia wheels
        return


def available_providers() -> list[str]:
    try:
        import onnxruntime
    except ImportError:
        return []
    _preload_providers()
    return list(onnxruntime.get_available_providers())


def _backend_provider(backend: str) -> str:
    if backend not in PROVIDERS:
        raise ValueError("unknown backend: " + backend)
    return PROVIDERS[backend][0]


_PROVIDER_PROBE = "import onnxruntime;print('\\n'.join(onnxruntime.get_available_providers()))"


def _subprocess_providers() -> list[str]:
    """A runtime imported before installation keeps a stale provider list."""
    import subprocess
    import sys

    try:
        result = subprocess.run(
            [sys.executable, "-I", "-c", _PROVIDER_PROBE],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    if result.returncode:
        return []
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def _choose_provider(backend: str | None, device: str | None) -> list[str]:
    providers = available_providers()
    if not providers:
        raise ValueError(_RUNTIME_MISSING)
    requested = backend or device
    if requested is not None:
        if requested not in PROVIDERS:
            raise ValueError("unknown backend: " + requested)
        name, chain = PROVIDERS[requested]
        if name not in providers:
            raise ValueError(
                f"backend {requested} is unavailable; available: " + ", ".join(sorted(providers))
            )
        return chain
    for candidate in AUTO_ORDER:
        name, chain = PROVIDERS[candidate]
        if name in providers:
            return chain
    return ["CPUExecutionProvider"]


def weights_path(model: str, suffix: str | None = None) -> Path:
    if model not in MANIFEST:
        raise ValueError("unknown super-resolution model")
    return weight_path(model, suffix or MANIFEST[model].get("suffix", ".onnx"))


def digest_path(model: str, suffix: str = ".onnx") -> Path:
    if model not in MANIFEST:
        raise ValueError("unknown super-resolution model")
    return shared_digest_path(model, suffix)


def _recorded_digest(model: str, suffix: str) -> str | None:
    return recorded_digest(model, suffix)


def _record_digest(model: str, suffix: str, digest: str) -> None:
    record_digest(model, suffix, digest)


def _weight_state(path: Path, expected: str | None, verify: bool) -> str:
    return weight_state(path, expected, verify, max_bytes=MAX_WEIGHT_BYTES)


def _download(url: str, target: Path) -> None:
    download(url, target)


def ensure_weights(
    model: str,
    *,
    accept: bool = False,
    suffix: str | None = None,
    download: Callable[[str, Path], None] | None = None,
) -> Path:
    if model not in MANIFEST:
        raise ValueError("unknown super-resolution model")
    native = MANIFEST[model].get("suffix", ".onnx")
    suffix = native if suffix is None else suffix
    return ensure_weight(
        model,
        MANIFEST[model].get("sha256") if suffix == native else None,
        MANIFEST[model].get("url"),
        suffix=suffix,
        accept=accept,
        # Keep the module-level seam: callers and tests patch `superres._download`.
        download_fn=download or _download,
        label="MambaIR" if native == ".pt" else "ONNX",
        max_bytes=MAX_WEIGHT_BYTES,
    )


def _make_torch_runner(
    model: str, *, device: str | None, accept: bool
) -> tuple[Runner, dict[str, Any]]:
    raise ValueError(
        "unsafe local TorchScript loading is disabled, including with ai-torch; "
        "use a pinned ONNX export; no automatic backend substitution"
    )


def _preflight_onnx(data: bytes) -> None:
    """Reject external files and nonstandard semantics before any ORT session.

    This is format/policy validation, not a sandbox or a resource-exhaustion guard.
    Only the canonical standard ONNX domain ("") is accepted, not ai.onnx.ml.
    No custom-op library is registered. SHA pinning remains a separate prior gate.
    Local functions are rejected to avoid overriding standard operator semantics.
    See https://onnx.ai/onnx/repo-docs/ExternalData.html and
    https://onnx.ai/onnx/api/checker.html for loader/checker behavior.
    """
    try:
        import onnx
    except ImportError as error:  # pragma: no cover - depends on the extra
        raise ValueError("ONNX safety preflight requires the ai-onnx extra") from error
    try:
        model = onnx.load_model(io.BytesIO(data), load_external_data=False)
        pending = [model]
        has_local_functions = False
        while pending:
            message = pending.pop()
            kind = message.DESCRIPTOR.full_name
            if kind == "onnx.TensorProto" and (message.data_location == 1 or message.external_data):
                raise ValueError("ONNX external data is not allowed")
            if kind in {"onnx.NodeProto", "onnx.FunctionProto", "onnx.OperatorSetIdProto"}:
                if message.domain != "":
                    raise ValueError("nonstandard ONNX domain is not allowed")
                if kind == "onnx.FunctionProto":
                    has_local_functions = True
            if kind == "onnx.NodeProto" and not onnx.defs.has(message.op_type, ""):
                raise ValueError("nonstandard ONNX operator/domain is not allowed")
            if kind == "onnx.OperatorSetIdProto" and not (
                1 <= message.version <= onnx.defs.onnx_opset_version()
            ):
                raise ValueError("unsupported ONNX opset")
            # Walk every nested message. upb repeated containers expose only a
            # sequence protocol (no __iter__), and descriptor labels differ
            # across protobuf versions, so detect containers structurally.
            for _field, value in message.ListFields():
                if hasattr(value, "ListFields"):
                    pending.append(value)
                elif not isinstance(value, (str, bytes)) and hasattr(value, "__len__"):
                    pending.extend(item for item in value if hasattr(item, "ListFields"))
        if has_local_functions:
            raise ValueError("local functions cannot redefine standard ONNX domain semantics")
        onnx.checker.check_model(model)
    except Exception as error:  # noqa: BLE001 - parser/checker have native error types
        raise ValueError(f"ONNX safety preflight failed: {error}") from error


class ProviderUnavailable(ValueError):
    """A requested execution provider was listed but did not load in the session."""


def _require_provider(session: Any, backend: str | None) -> None:
    """Refuse to label a run with a backend the session silently fell back from.

    ``get_available_providers()`` lists a provider that can still fail to load at
    session time (a missing libcublasLt is the common case). Reporting the
    requested name then would claim GPU work that ran on the CPU.
    """
    if backend is None or backend not in PROVIDERS:
        return
    expected = PROVIDERS[backend][0]
    used = list(session.get_providers())
    if expected not in used or used[0] != expected:
        raise ProviderUnavailable(
            f"backend {backend} was requested but the session is using "
            + (used[0] if used else "no provider")
            + "; the requested provider failed to load"
        )


_OUT_OF_MEMORY_MARKERS = ("failed to allocate", "out of memory", "available memory")


def is_out_of_memory(error: BaseException) -> bool:
    """True when the provider could not allocate, whatever wording it used.

    The measured message is ``Failed to allocate buffer of size <n>``; older
    paths say ``Failed to allocate memory`` or ``available memory``. Matching the
    allocator wording is the only handler available: runtime exceptions carry no
    structured error code across the pybind boundary.
    """
    if "outofmemory" in type(error).__name__.lower():
        return True
    message = str(error).lower()
    return any(marker in message for marker in _OUT_OF_MEMORY_MARKERS)


def _open_session(factory: Any, data: bytes, *, providers: list[str], backend: str | None) -> Any:
    """Build a session, naming a construction-time allocation failure properly."""
    try:
        return factory(data, providers=providers)
    except Exception as error:  # noqa: BLE001 - ORT raises its own pybind types
        if is_out_of_memory(error):
            raise ValueError(
                f"backend {backend or 'auto'} ran out of memory while loading the model; "
                "lower the tile size, use a smaller model, or choose the cpu backend"
            ) from error
        raise ValueError(
            "the execution provider could not load the model: " + str(error).splitlines()[-1][:200]
        ) from error


def session_run(session: Any, feeds: dict[str, Any], backend: str | None) -> Any:
    """Run one inference, translating runtime-provider failures into our own error.

    ONNX Runtime raises its own exception types from the C++ layer, which would
    otherwise surface as an unclassified CLI failure. The two cases worth naming
    are an out-of-memory GPU provider and any other provider-side abort.
    """
    try:
        return session.run(None, feeds)[0]
    except Exception as error:  # noqa: BLE001 - ORT raises its own pybind types
        message = str(error)
        if is_out_of_memory(error):
            raise ValueError(
                f"backend {backend or 'auto'} ran out of memory while running the model; "
                "lower the tile size, use a smaller model, or choose the cpu backend"
            ) from error
        raise ValueError(
            "inference failed in the execution provider: " + message.splitlines()[-1][:200]
        ) from error


def _make_runner(
    model: str, *, backend: str | None, device: str | None, accept: bool
) -> tuple[Runner, dict[str, Any]]:
    if MANIFEST.get(model, {}).get("suffix") == ".pt":
        if any(v not in (None, "auto", "cpu") for v in (backend, device)):
            raise ValueError("MambaIR requires the CPU backend")
        try:
            from imagen_cli.application import mambair
        except (ImportError, OSError) as error:
            raise ValueError("MambaIR requires the ai-torch extra") from error
        data = ensure_weights(model, accept=accept).read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if digest != MANIFEST[model]["sha256"]:
            raise ValueError("MambaIR weights digest mismatch")
        return mambair.runner(data, jpeg=model == "mambair-jpeg-30"), {
            "backend": "cpu",
            "provider": "PyTorch",
            "device": "cpu",
            "dtype": "fp32",
            "weights_sha256": digest,
        }
    if backend == "torch":
        return _make_torch_runner(model, device=device, accept=accept)
    numpy = _numpy()
    try:
        import onnxruntime
    except ImportError as error:  # pragma: no cover - depends on the extra
        raise ValueError(_RUNTIME_MISSING) from error
    providers = _choose_provider(backend, device)
    path = ensure_weights(model, accept=accept)
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    expected = MANIFEST[model].get("sha256") or _recorded_digest(model, ".onnx")
    if expected is not None and digest != expected:
        raise ValueError("weights digest mismatch")
    _preflight_onnx(data)
    # Use the checked bytes, not a path that could change after preflight.
    session = _open_session(
        onnxruntime.InferenceSession,
        data,
        providers=providers,
        backend=backend or device,
    )
    _require_provider(session, backend or device)
    inputs = session.get_inputs()
    if len(inputs) != 1:
        raise ValueError("super-resolution model must take one input")
    name = inputs[0].name
    shape = list(inputs[0].shape)
    fixed_height = shape[2] if len(shape) == 4 and isinstance(shape[2], int) else None
    fixed_width = shape[3] if len(shape) == 4 and isinstance(shape[3], int) else None
    fixed_input = MANIFEST[model].get("fixed_input")
    fixed_height = fixed_height or fixed_input
    fixed_width = fixed_width or fixed_input
    multiple = int(MANIFEST[model].get("multiple", 1))

    def run(tile: Any) -> Any:
        array = numpy.asarray(tile, dtype=numpy.float32)
        height, width = array.shape[:2]
        target_height = fixed_height or _round_up(height, multiple)
        target_width = fixed_width or _round_up(width, multiple)
        if (target_height, target_width) != (height, width):
            array = numpy.pad(
                array,
                ((0, target_height - height), (0, target_width - width), (0, 0)),
                mode="edge",
            )
        chw = numpy.transpose(array / 255.0, (2, 0, 1))[None]
        output = session_run(session, {name: chw}, backend or device)
        if not numpy.isfinite(output).all():
            raise ValueError("model output must contain only finite values")
        result = numpy.squeeze(output, axis=0)
        result = numpy.transpose(result, (1, 2, 0))
        scale = int(MANIFEST[model]["scale"])
        return numpy.clip(result, 0, 1)[: height * scale, : width * scale] * 255

    engine = {
        "backend": backend or providers[0].replace("ExecutionProvider", "").lower(),
        "provider": session.get_providers()[0],
        "device": device or "auto",
        "dtype": "fp32",
        "weights_sha256": digest,
    }
    return run, engine


def _round_up(value: int, multiple: int) -> int:
    if multiple <= 1:
        return value
    return ((value + multiple - 1) // multiple) * multiple


def tiled_upscale(
    array: Any,
    runner: Runner,
    *,
    scale: int,
    tile: int = 256,
    overlap: int = 16,
    progress: Any = None,
) -> Any:
    """Run overlapping tiles and write their disjoint cores into one output buffer."""
    numpy = _numpy()
    if tile < 4 or not 0 <= overlap < tile:
        raise ValueError("invalid tile geometry")
    height, width = array.shape[:2]
    # uint8 is the exact output range after the clip below, and a quarter of float32.
    output = numpy.empty((height * scale, width * scale, 3), dtype=numpy.uint8)
    from imagen_cli.application.progress import report

    total = ((height + tile - 1) // tile) * ((width + tile - 1) // tile)
    completed = 0
    report(progress, "processing", total=total, unit="tiles", operation="superres")
    for top in range(0, height, tile):
        for left in range(0, width, tile):
            bottom = min(height, top + tile)
            right = min(width, left + tile)
            y0, x0 = max(0, top - overlap), max(0, left - overlap)
            y1, x1 = min(height, bottom + overlap), min(width, right + overlap)
            piece = runner(array[y0:y1, x0:x1])
            expected = ((y1 - y0) * scale, (x1 - x0) * scale, 3)
            if piece.shape != expected:
                raise ValueError("model output shape does not match its scale")
            if not numpy.isfinite(piece).all():
                raise ValueError("model output must contain only finite values")
            area = (
                slice(top * scale - y0 * scale, bottom * scale - y0 * scale),
                slice(left * scale - x0 * scale, right * scale - x0 * scale),
            )
            destination = (
                slice(top * scale, bottom * scale),
                slice(left * scale, right * scale),
            )
            output[destination] = numpy.clip(piece[area], 0, 255).astype(numpy.uint8)
            completed += 1
            report(
                progress,
                "processing",
                completed=completed,
                total=total,
                unit="tiles",
                operation="superres",
            )
    return output


def upscale(
    image: Image.Image,
    *,
    model: str = "realesrgan-x4plus",
    backend: str | None = None,
    device: str | None = None,
    tile: int = 256,
    overlap: int = 16,
    accept: bool = False,
    runner: Runner | None = None,
    progress: Any = None,
) -> tuple[Image.Image, dict[str, Any]]:
    from imagen_cli.application.progress import current_progress, report

    progress = progress if progress is not None else current_progress.get()
    numpy = _numpy()
    if model not in MANIFEST:
        raise ValueError("unknown super-resolution model")
    scale = int(MANIFEST[model]["scale"])
    fixed_input = MANIFEST[model].get("fixed_input")
    if fixed_input:
        # Some exports only accept one square size; overlap would exceed it.
        tile, overlap = int(fixed_input), 0
    engine: dict[str, Any] = {}
    if runner is None:
        report(progress, "loading_model", operation=model)
        runner, engine = _make_runner(model, backend=backend, device=device, accept=accept)
    alpha = image.getchannel("A") if "A" in image.getbands() else None
    array = numpy.asarray(image.convert("RGB"), dtype=numpy.uint8)
    result = tiled_upscale(
        array, runner, scale=scale, tile=tile, overlap=overlap, progress=progress
    )
    converted = Image.fromarray(result, "RGB")
    if alpha is not None:
        converted = converted.convert("RGBA")
        enlarged = alpha.resize(
            (alpha.width * scale, alpha.height * scale), Image.Resampling.LANCZOS
        )
        converted.putalpha(enlarged)
    engine["tile"] = tile
    engine["overlap"] = overlap
    return converted, engine


def op(
    image: Image.Image,
    *,
    model: str = "realesrgan-x4plus",
    backend: str | None = None,
    device: str | None = None,
    tile: int = 256,
    overlap: int = 16,
    accept: bool = False,
) -> Image.Image:
    return upscale(
        image,
        model=model,
        backend=backend,
        device=device,
        tile=tile,
        overlap=overlap,
        accept=accept,
    )[0]


def catalog(*, verify: bool = False) -> dict[str, Any]:
    models = []
    for name, entry in sorted(MANIFEST.items()):
        row = entry_row(name, entry, verify=verify)
        row["task"] = entry.get("task", "upscale")
        row["scale"] = entry["scale"]
        models.append(row)
    return {**backend_report(), "models": models, "verified": verify}


DOCTOR_AUTO_ORDER = ("cuda", "openvino", "cpu")


def _runtime_report() -> dict[str, Any]:
    from importlib import metadata

    for name in ("onnxruntime-gpu", "onnxruntime-openvino", "onnxruntime-directml", "onnxruntime"):
        try:
            return {"package": name, "version": metadata.version(name)}
        except metadata.PackageNotFoundError:
            continue
    return {"package": None, "version": None}


def _doctor_backend(backend: str, providers: list[str]) -> tuple[str | None, bool]:
    if backend == "auto":
        for index, candidate in enumerate(DOCTOR_AUTO_ORDER):
            if _backend_provider(candidate) in providers:
                return candidate, index > 0
        return None, False
    if backend not in PROVIDERS:
        raise ValueError("unknown backend: " + backend)
    return (backend, False) if _backend_provider(backend) in providers else (None, False)


def _doctor_model(model: str | None, backend: str = "auto") -> str | None:
    if model is not None:
        if model not in MANIFEST:
            raise ValueError("unknown super-resolution model")
        return model
    for name in sorted(MANIFEST):
        if backend not in ("auto", "cpu") and MANIFEST[name].get("suffix") == ".pt":
            continue
        if weights_path(name).is_file():
            return name
    return None


def doctor(model: str | None = None, *, backend: str = "auto") -> dict[str, Any]:
    """Prove the requested backend with one tile; never downloads or saves an artifact."""
    providers = available_providers()
    used, fallback = _doctor_backend(backend, providers)
    selected = _doctor_model(model, backend)
    mamba = selected is not None and MANIFEST[selected].get("suffix") == ".pt"
    if mamba:
        if backend not in ("auto", "cpu"):
            raise ValueError("MambaIR requires the CPU backend")
        used = "cpu" if importlib.util.find_spec("torch") else None
        fallback = False
    data: dict[str, Any] = {
        "providers": providers,
        "requested_backend": backend,
        "backend": used,
        "provider_used": _backend_provider(used) if used else None,
        "fallback": fallback,
        "runtime": _runtime_report(),
        "model": None,
        "weights_verified": False,
        "inference": False,
        "latency_ms": None,
        "output_sha256": None,
        "status": "ready" if used else "missing",
        "missing": [],
    }
    if mamba and used:
        from importlib import metadata

        data["runtime"] = {"package": "torch", "version": metadata.version("torch")}
        data["providers"] = ["PyTorch"]
    if used is None:
        if mamba:
            data.update(model=selected, missing=["torch"], hint="MambaIR requires ai-torch")
            return data
        if backend != "auto":
            data["missing"] = [_backend_provider(backend)]
            data["hint"] = (
                "CUDA needs the onnxruntime-gpu build plus CUDA 12.x and cuDNN 9 on the "
                "loader path; run: imagen superres install --backend cuda --accept, then "
                "start a new shell."
                if backend == "cuda"
                else f"run: imagen superres install --backend {backend} --accept"
            )
        else:
            data["hint"] = (
                "no ONNX provider is available; run: imagen superres install --backend cpu --accept"
            )
        return data
    data["model"] = selected
    if selected is None:
        data["hint"] = "no downloaded weights; run: imagen superres install --model NAME --accept"
        return data
    with tempfile.TemporaryDirectory(prefix="imagen-doctor-") as _scratch:
        started = time.monotonic()
        try:
            output, engine = upscale(
                Image.new("RGB", (32, 32), (127, 127, 127)),
                model=selected,
                backend=used,
                tile=32,
                overlap=0,
                accept=False,
            )
        except ValueError as error:
            # A provider can be listed and still fail to load; name the broken
            # layer instead of raising out of a diagnostic command.
            if not isinstance(error, ProviderUnavailable):
                raise
            data["status"] = "missing"
            data["backend"] = None
            data["provider_used"] = None
            data["missing"] = [_backend_provider(used)]
            data["hint"] = str(error)
            return data
        data["latency_ms"] = round((time.monotonic() - started) * 1000, 1)
    data["weights_verified"] = True
    data["inference"] = True
    data["provider_used"] = engine.get("provider", data["provider_used"])
    data["weights_sha256"] = engine.get("weights_sha256")
    data["output_sha256"] = hashlib.sha256(output.tobytes()).hexdigest()
    return data


def fetch_choices() -> list[tuple[str, str]]:
    """Weights catalog as picker rows, shared by the CLI prompt and the TUI form."""
    return [
        (f"{name}: {entry['scale']}x | {entry['license']} | {entry['source']}", name)
        for name, entry in MANIFEST.items()
    ]


def fetch(model: str, *, accept: bool = False) -> dict[str, Any]:
    path = ensure_weights(model, accept=accept)
    return {
        "model": model,
        "path": str(path),
        "bytes": path.stat().st_size,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }


def install(
    models: str | list[str] | None = None,
    *,
    backend: str = "cpu",
    accept: bool = False,
    runtime_install: Callable[..., tuple[str, dict[str, Any]]] | None = None,
    download: Callable[[str, Path], None] | None = None,
    provider_probe: Callable[[], list[str]] | None = None,
) -> dict[str, Any]:
    """Preview or install the inference runtime and requested model weights.

    Without model names only the runtime is handled. Nothing is installed or
    downloaded unless ``accept`` is true. Runtime installation and weight
    download are separate steps so a missing backend never silently falls back
    and weights never arrive by accident.
    """
    names = [] if models is None else ([models] if isinstance(models, str) else list(models))
    if len(set(names)) != len(names):
        raise ValueError("install needs distinct model names")
    for name in names:
        if name not in MANIFEST:
            raise ValueError("unknown super-resolution model")
    torch_models = [name for name in names if MANIFEST[name].get("suffix") == ".pt"]
    if torch_models and (len(torch_models) != len(names) or backend != "cpu"):
        raise ValueError("Install MambaIR separately with the CPU backend")
    provider = _backend_provider(backend)
    runtime_ready = (
        importlib.util.find_spec("torch") is not None
        if torch_models
        else provider in available_providers()
    )
    runtime_data: dict[str, Any] | None = None
    if accept and not runtime_ready:
        if torch_models:
            raise ValueError(
                "MambaIR requires the ai-torch extra; install it before fetching weights"
            )
        if runtime_install is None:
            from imagen_cli.application import runtime_service

            runtime_install = runtime_service.install
        _, runtime_data = runtime_install(backend=backend, accept=True)
        runtime_ready = provider in (provider_probe or _subprocess_providers)()
    rows = []
    for name in names:
        entry = MANIFEST[name]
        path = weights_path(name)
        row: dict[str, Any] = {
            "model": name,
            "task": entry.get("task", "upscale"),
            "category": entry.get("category", "general"),
            "scale": entry["scale"],
            "license": entry["license"],
            "source": entry["source"],
            "target": str(path),
            "downloadable": entry.get("url") is not None,
            "downloaded": path.exists(),
        }
        if accept:
            path = ensure_weights(name, accept=True, download=download)
            row.update(
                downloaded=True,
                path=str(path),
                bytes=path.stat().st_size,
                sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
            )
        rows.append(row)
    installed = runtime_ready and all(row["downloaded"] for row in rows)
    data: dict[str, Any] = {
        "backend": backend,
        "runtime_installed": runtime_ready,
        "models": rows,
        "installed": installed,
    }
    if runtime_data is not None:
        data["runtime"] = runtime_data
    if not accept:
        data["hint"] = (
            "Review each license and source, then rerun with --accept to install "
            "the runtime and download the selected weights."
            if names
            else "No model selected: --accept installs only the runtime. "
            "Add --model NAME (see: imagen superres models) to include weights."
        )
    if torch_models and not runtime_ready:
        data["hint"] = "Install the ai-torch extra before fetching MambaIR weights."
    return data


def benchmark(
    repositories: Any,
    store: Any,
    artifact: str,
    models: list[str],
    *,
    backend: str | None = None,
    tile: int = 256,
    overlap: int = 16,
) -> dict[str, Any]:
    """Self-consistency check: downscale, upscale back, compare with the original."""
    from imagen_cli.application import filters_numpy

    if not 1 <= len(models) <= 8 or len(set(models)) != len(models):
        raise ValueError("benchmark needs one to eight distinct models")
    for model in models:
        if model not in MANIFEST:
            raise ValueError("unknown super-resolution model")
    row = repositories.get("artifacts", artifact)
    if row is None or row["save_state"] != "published":
        raise ValueError("artifact must be published")
    path = store.get(artifact)
    if path is None:
        raise ValueError("artifact bytes are unavailable")
    with Image.open(path) as opened:
        opened.load()
        reference = opened.convert("RGB")
    results = []
    for model in models:
        scale = int(MANIFEST[model]["scale"])
        small = reference.resize(
            (max(1, reference.width // scale), max(1, reference.height // scale)),
            Image.Resampling.LANCZOS,
        )
        started = time.perf_counter()
        output, engine = upscale(
            small,
            model=model,
            backend=backend,
            tile=tile,
            overlap=overlap,
        )
        elapsed = round((time.perf_counter() - started) * 1000)
        measured = output
        if output.size != reference.size:
            measured = output.resize(reference.size, Image.Resampling.LANCZOS)
        results.append(
            {
                "model": model,
                "scale": scale,
                "width": output.width,
                "height": output.height,
                "input": [small.width, small.height],
                "psnr": round(filters_numpy.psnr(reference, measured), 4),
                "ssim": round(filters_numpy.ssim(reference, measured), 6),
                "ssim_metric": "local_gaussian_pillow_l_v1",
                "duration_ms": elapsed,
                "engine": engine,
            }
        )
    return {
        "artifact": artifact,
        "reference": [reference.width, reference.height],
        "results": results,
    }


def backend_report() -> dict[str, Any]:
    providers = available_providers()
    return {
        "onnxruntime": bool(providers),
        "providers": providers,
        "model_names": sorted(MANIFEST),
        "model_dir": str(weights_directory()),
    }


OPS = {"superres": op}
