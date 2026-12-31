"""AI API (aiapi.network) Images API: one synchronous call per request, inline results.

AI API (https://docs.aiapi.network/api-reference/images) serves image models
from several labs behind one OpenAI-style Images API. ``POST
/v1/images/generations`` and ``POST /v1/images/edits`` answer in the same
reply, so this follows the synchronous shape of the OpenRouter adapter rather
than a submit/poll route. ``response_format: b64_json`` is always sent so the
picture arrives inside the answer. Edits take their source pictures as
``data:`` URIs in a JSON body and always make one picture. The API takes no
masks and documents no idempotency key for images, so a mask is refused and
the contract declares no idempotency.
"""

import json
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from PIL import UnidentifiedImageError

from imagen_cli.domain.models import ProviderProfile

from .base import (
    ArtifactDescriptor,
    CancelObservation,
    ImmediateResult,
    ProviderFailure,
    RemoteObservation,
    ValidatedRequest,
)
from .common import (
    check_inputs,
    check_parameters,
    client,
    data_url,
    decode_image,
    failure_for_status,
    require_authorized,
    require_profile,
    send,
    validate_image_bytes,
)

__all__ = ["AIAPINetworkAdapter"]

_HOST = "api.aiapi.network"
_MAX_EDIT_INPUTS = 8
# A JSON body over 10 MB is refused (413 file_too_large); base64 adds a third.
_MAX_INLINE_BYTES = 7 * 1024 * 1024
_BANANA_RATIOS = {
    "1:1", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4", "9:16", "16:9", "21:9",
}
_BANANA_SIZES = {"1K", "2K", "4K"}
# Model id -> (operation, parameter -> accepted values). ``count`` maps to ``n``:
# 1-10 for generation, always 1 for edits.
_MODELS: dict[str, tuple[str, dict[str, set[str]]]] = {
    "nano-banana-pro": (
        "generate", {"aspect_ratio": _BANANA_RATIOS, "resolution": _BANANA_SIZES},
    ),
    "nano-banana-pro-edit": (
        "edit", {"aspect_ratio": _BANANA_RATIOS, "resolution": _BANANA_SIZES},
    ),
    "z-image-turbo": ("generate", {"size": {"1024x1024"}}),
}


class AIAPINetworkAdapter:
    """Remote generation adapter; results come back inline in the same answer."""

    def __init__(
        self,
        profile: ProviderProfile,
        *,
        resolve_credential: Callable[[str], str],
        transport: httpx.BaseTransport | None = None,
        max_response_bytes: int = 384 * 1024 * 1024,
        max_image_bytes: int = 64 * 1024 * 1024,
        read_timeout: float = 300.0,
    ) -> None:
        self.profile = profile
        self.resolve_credential = resolve_credential
        self.transport = transport
        self.max_response_bytes = min(max_response_bytes, 384 * 1024 * 1024)
        self.max_image_bytes = min(max_image_bytes, 64 * 1024 * 1024)
        self.read_timeout = read_timeout

    def _base(self) -> str:
        # Accept the API root or the versioned base; refuse anything that would
        # send the key somewhere else or bury the endpoint under a stray path.
        parsed = urlsplit(self.profile.base_url)
        if (
            parsed.scheme != "https"
            or parsed.hostname != _HOST
            or parsed.port is not None
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path.rstrip("/") not in ("", "/v1")
            or parsed.query
            or parsed.fragment
        ):
            raise ProviderFailure("validation_error")
        return f"https://{_HOST}/v1"

    def validate(self, request: ValidatedRequest) -> None:
        require_authorized(request)
        require_profile(request, self.profile)
        declared = _MODELS.get(request.model)
        if (
            self.profile.provider != "aiapi-network"
            or self.profile.family != "images"
            or declared is None
            or request.operation != declared[0]
            or request.native_context is not None
            or not request.model_revision
            or not request.capability_digest
        ):
            raise ProviderFailure("unsupported_capability")
        if not request.prompt.strip():
            raise ProviderFailure("validation_error")
        choices = declared[1]
        params = request.normalized_parameters
        check_parameters(params, {"count", *choices})
        for name, accepted in choices.items():
            value = params.get(name)
            if value is not None and (not isinstance(value, str) or value not in accepted):
                raise ProviderFailure("validation_error")
        count = params.get("count", 1)
        most = 1 if request.operation == "edit" else 10
        if type(count) is not int or not 1 <= count <= most:
            raise ProviderFailure("validation_error")
        check_inputs(request.inputs, request.mask, max_image_bytes=self.max_image_bytes)
        if request.mask is not None or request.references:
            raise ProviderFailure("validation_error")
        if request.operation == "generate" and request.inputs:
            raise ProviderFailure("validation_error")
        if request.operation == "edit" and (
            not 1 <= len(request.inputs) <= _MAX_EDIT_INPUTS
            or sum(map(len, request.inputs)) > _MAX_INLINE_BYTES
        ):
            raise ProviderFailure("validation_error")
        self._base()

    def _token(self) -> str:
        try:
            token = self.resolve_credential(self.profile.credential_ref)
            if not token:
                raise ValueError("empty credential")
        except Exception:
            raise ProviderFailure("authentication_error") from None
        return token

    def _body(self, request: ValidatedRequest) -> dict[str, Any]:
        parameters = dict(request.normalized_parameters)
        count = parameters.pop("count", 1)
        body: dict[str, Any] = {
            "model": request.model, "prompt": request.prompt, "n": count,
            "response_format": "b64_json", **parameters,
        }
        if request.operation == "edit":
            try:
                body["image"] = [data_url(image) for image in request.inputs]
            except (ValueError, UnidentifiedImageError, OSError):
                raise ProviderFailure("validation_error") from None
        return body

    def _download(self, url: str, token: str) -> tuple[bytes, str]:
        # A url answer is an AI API file link, read with the same key; any other
        # host is refused so the key never leaves api.aiapi.network.
        parsed = urlsplit(url)
        if (
            parsed.scheme != "https"
            or parsed.hostname != _HOST
            or parsed.port is not None
            or parsed.username is not None
            or parsed.password is not None
            or not parsed.path.startswith("/v1/")
        ):
            raise ValueError("untrusted result url")
        with client(self.transport, read_timeout=self.read_timeout) as http:
            response = send(
                http, "GET", url,
                headers={"Authorization": f"Bearer {token}", "Accept-Encoding": "identity"},
                max_bytes=self.max_image_bytes,
            )
        if not 200 <= response.status < 300:
            raise ValueError("result download failed")
        return validate_image_bytes(response.content, max_bytes=self.max_image_bytes)

    def create(self, request: ValidatedRequest) -> ImmediateResult:
        self.validate(request)
        body = self._body(request)
        token = self._token()
        route = "generations" if request.operation == "generate" else "edits"
        try:
            with client(self.transport, read_timeout=self.read_timeout) as http:
                response = send(
                    http, "POST", f"{self._base()}/images/{route}",
                    headers={
                        "Authorization": f"Bearer {token}", "Accept": "application/json",
                        "Accept-Encoding": "identity",
                    },
                    json=body, max_bytes=self.max_response_bytes,
                )
        except httpx.HTTPError:
            raise ProviderFailure("outcome_unknown", accepted_maybe=True) from None
        if not 200 <= response.status < 300:
            raise failure_for_status(response.status)
        try:
            payload = json.loads(response.content)
            rows = payload["data"]
            if not isinstance(rows, list) or not rows:
                raise ValueError("no images")
            artifacts: list[ArtifactDescriptor] = []
            for index, row in enumerate(rows):
                if not isinstance(row, dict):
                    raise ValueError("bad row")
                encoded, url = row.get("b64_json"), row.get("url")
                if isinstance(encoded, str) and encoded:
                    content, media_type = decode_image(encoded, max_bytes=self.max_image_bytes)
                elif isinstance(url, str) and url:
                    content, media_type = self._download(url, token)
                else:
                    raise ValueError("missing image")
                artifacts.append(ArtifactDescriptor(
                    f"art_aiapi_network_{uuid4().hex}", index, content, media_type,
                ))
        except (
            ValueError, KeyError, TypeError, json.JSONDecodeError, httpx.HTTPError,
            UnidentifiedImageError, OSError,
        ):
            raise ProviderFailure("provider_error", accepted_maybe=True) from None
        return ImmediateResult(
            requested_count=body["n"], actual_count=len(artifacts),
            artifacts=tuple(artifacts), usage=payload.get("usage", {}),
            private_response=payload,
        )

    def poll(self, handle: object) -> RemoteObservation:
        raise ProviderFailure("unsupported_capability")

    def fetch(self, observation: RemoteObservation) -> ImmediateResult:
        raise ProviderFailure("unsupported_capability")

    def cancel(self, handle: object) -> CancelObservation:
        return CancelObservation("unsupported", "the Images API answers in the same reply")
