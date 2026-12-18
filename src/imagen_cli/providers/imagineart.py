"""ImagineArt asynchronous image generations: submit once, poll, fetch, no invented cancel.

The API is asynchronous by design (https://platform.imagine.art/docs):
``POST /image/generate`` answers ``202`` with a generation id, and the result
is read back from ``GET /generations/{id}/status`` until it completes. That
maps onto the same submit/poll/fetch contract as the BFL adapter instead of
holding one HTTP request open for the whole generation. The published
endpoint list documents no cancellation route, so cancel stays unsupported.

Only the text-to-image models are declared here. The edit model takes public
image URLs rather than inline bytes, so wiring it needs the asset-upload flow
first; until then an edit request is refused instead of being degraded.
"""

import json
from collections.abc import Callable, Mapping
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

from imagen_cli.domain.models import ProviderProfile

from .base import (
    ArtifactDescriptor,
    CancelObservation,
    ImmediateResult,
    ProviderFailure,
    RemoteHandle,
    RemoteObservation,
    ValidatedRequest,
)
from .common import (
    check_inputs,
    check_parameters,
    client,
    failure_for_status,
    fetch_public_image,
    require_authorized,
    require_profile,
    send,
)

__all__ = ["ImagineArtAdapter"]

_MAX_PROMPT_CHARS = 2000
_STYLES = {
    "grain", "silver", "golden", "arctic", "vivid", "monochrome", "midnight",
    "symmetry", "sunbaked", "dust", "polished", "dread", "bleached", "graphic",
    "neon", "honey", "shadow", "crystal", "kodak", "mist",
}
# Model id -> (aspect ratios it accepts, whether it takes a style).
_MODELS: dict[str, tuple[set[str], bool]] = {
    "imagineart-2.0": (
        {"1:1", "9:16", "16:9", "4:3", "3:4", "2:3", "3:2", "21:9", "4:5", "5:4"},
        False,
    ),
    "imagineart-1.5-pro": (
        {"1:1", "9:16", "16:9", "4:3", "3:4", "1:3", "3:1", "2:3", "3:2"},
        True,
    ),
    "imagineart-1.5": (
        {"1:1", "9:16", "16:9", "4:3", "3:4", "1:3", "3:1", "2:3", "3:2"},
        True,
    ),
}
_STATES = {
    "pending": "running",
    "processing": "running",
    "completed": "succeeded",
    "failed": "failed",
}


class ImagineArtAdapter:
    """Remote generation adapter; outputs are signed URLs, fetched without auth."""

    def __init__(
        self,
        profile: ProviderProfile,
        *,
        resolve_credential: Callable[[str], str],
        transport: httpx.BaseTransport | None = None,
        max_response_bytes: int = 384 * 1024 * 1024,
        read_timeout: float = 60.0,
    ) -> None:
        self.profile = profile
        self.resolve_credential = resolve_credential
        self.transport = transport
        self.max_response_bytes = min(max_response_bytes, 384 * 1024 * 1024)
        self.read_timeout = read_timeout

    def _base(self) -> str:
        # Profiles are written both ways in the wild: the API root and the
        # versioned base. Accept either, refuse anything that would send the
        # key somewhere else or bury the endpoint under a stray path/query.
        parsed = urlsplit(self.profile.base_url)
        if (
            parsed.scheme != "https"
            or parsed.hostname != "api.imagine.art"
            or parsed.port is not None
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path.rstrip("/") not in ("", "/v1")
            or parsed.query
            or parsed.fragment
        ):
            raise ProviderFailure("validation_error")
        return "https://api.imagine.art/v1"

    def validate(self, request: ValidatedRequest) -> None:
        require_authorized(request)
        require_profile(request, self.profile)
        if (
            self.profile.provider != "imagineart"
            or request.operation != "generate"
            or request.model not in _MODELS
            or request.native_context is not None
            or not request.model_revision
            or not request.capability_digest
        ):
            raise ProviderFailure("unsupported_capability")
        if not request.prompt.strip() or len(request.prompt) > _MAX_PROMPT_CHARS:
            raise ProviderFailure("validation_error")
        ratios, takes_style = _MODELS[request.model]
        allowed = {"aspect_ratio", "style"} if takes_style else {"aspect_ratio"}
        check_parameters(request.normalized_parameters, allowed)
        check_inputs(request.inputs, request.mask)
        if request.inputs or request.mask is not None or request.references:
            raise ProviderFailure("validation_error")
        for name, choices in (("aspect_ratio", ratios), ("style", _STYLES)):
            value = request.normalized_parameters.get(name)
            if value is not None and (not isinstance(value, str) or value not in choices):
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

    def _headers(self, token: str) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "Accept-Encoding": "identity",
        }

    @staticmethod
    def _data(payload: Any) -> Mapping[str, Any]:
        # Successful responses wrap the generation in ``data``; the top-level
        # ``status`` describes the HTTP request, not the generation.
        if not isinstance(payload, Mapping):
            raise ValueError("payload is not an object")
        data = payload.get("data", payload)
        if not isinstance(data, Mapping):
            raise ValueError("data is not an object")
        return data

    def create(self, request: ValidatedRequest) -> RemoteHandle:
        self.validate(request)
        body: dict[str, Any] = {
            "model": request.model,
            "input": {"prompt": request.prompt, **request.normalized_parameters},
        }
        token = self._token()
        base = self._base()
        try:
            with client(self.transport, read_timeout=self.read_timeout) as http:
                response = send(
                    http, "POST", f"{base}/image/generate",
                    headers=self._headers(token), json=body,
                    max_bytes=self.max_response_bytes,
                )
        except httpx.HTTPError:
            raise ProviderFailure("outcome_unknown", accepted_maybe=True) from None
        if not 200 <= response.status < 300:
            raise failure_for_status(response.status)
        try:
            payload = json.loads(response.content)
            remote_id = self._data(payload)["id"]
            if not isinstance(remote_id, str) or not remote_id:
                raise ValueError("missing id")
        except (ValueError, KeyError, TypeError, json.JSONDecodeError):
            raise ProviderFailure("provider_error", accepted_maybe=True) from None
        polling_url = f"{base}/generations/{quote(remote_id, safe='')}/status"
        return RemoteHandle(remote_id, polling_url=polling_url, private={"body": payload})

    def poll(self, handle: RemoteHandle) -> RemoteObservation:
        token = self._token()
        url = handle.polling_url or (
            f"{self._base()}/generations/{quote(handle.remote_id, safe='')}/status"
        )
        parsed = urlsplit(url)
        if (
            parsed.scheme != "https"
            or parsed.hostname != "api.imagine.art"
            or parsed.username is not None
            or parsed.password is not None
        ):
            raise ProviderFailure("validation_error")
        try:
            with client(self.transport, read_timeout=self.read_timeout) as http:
                response = send(
                    http, "GET", url, headers=self._headers(token),
                    max_bytes=self.max_response_bytes,
                )
        except httpx.HTTPError:
            raise ProviderFailure("provider_error") from None
        if not 200 <= response.status < 300:
            raise failure_for_status(response.status)
        try:
            payload = json.loads(response.content)
            status = self._data(payload).get("status")
        except (ValueError, TypeError, json.JSONDecodeError):
            raise ProviderFailure("provider_error") from None
        state = _STATES.get(status, "unknown") if isinstance(status, str) else "unknown"
        return RemoteObservation(state, private_response=payload)

    def fetch(self, observation: RemoteObservation) -> ImmediateResult:
        if observation.state != "succeeded":
            raise ProviderFailure("validation_error")
        try:
            images = self._data(dict(observation.private_response))["images"]
            urls = [image["url"] for image in images]
            if not urls or not all(isinstance(url, str) and url for url in urls):
                raise ValueError("missing image url")
        except (ValueError, KeyError, TypeError):
            raise ProviderFailure("provider_error") from None
        artifacts: list[ArtifactDescriptor] = []
        for url in urls:
            # Output links are signed on their own; the API key stays off them.
            content, media_type = fetch_public_image(
                url, self.transport, allowed_hosts=("imagine.art",),
            )
            artifacts.append(ArtifactDescriptor(
                f"art_imagineart_{len(artifacts)}", len(artifacts), content, media_type,
            ))
        return ImmediateResult(
            requested_count=1, actual_count=len(artifacts), artifacts=tuple(artifacts),
            usage={}, private_response=observation.private_response,
        )

    def cancel(self, handle: RemoteHandle) -> CancelObservation:
        # The published endpoint list has submit and status, no cancel route.
        return CancelObservation(
            "unsupported", "ImagineArt documents no generation cancellation endpoint",
        )
