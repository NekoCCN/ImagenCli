"""Injectable creation handlers; production approval/planning is not provided here."""

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from imagen_cli.application.profile_service import ProfileService
from imagen_cli.application.session_service import SessionService
from imagen_cli.cli.input_readers import read_prompt
from imagen_cli.domain.contracts import CreationInput
from imagen_cli.domain.models import ProviderProfile
from imagen_cli.providers.base import ReferenceInput, ValidatedRequest
from imagen_cli.providers.routes import validate_primary_inputs
from imagen_cli.providers.vocabulary import check


@dataclass(frozen=True)
class CreationSnapshot:
    digest: str
    profile_identity: str
    prompt: str = field(repr=False)
    input_hashes: tuple[str, ...]
    disclosure: str = field(repr=False)
    inputs: tuple[bytes, ...] = field(repr=False)
    references: tuple[ReferenceInput, ...] = field(default=(), repr=False)


@dataclass(frozen=True)
class AuthorizedPlan:
    plan_id: str
    digest: str


class Executor(Protocol):
    def execute(
        self, request: ValidatedRequest, requested_count: int | None = None
    ) -> dict[str, Any]: ...


class CreateHandler:
    def __init__(
        self,
        sessions: SessionService,
        profiles: ProfileService,
        executor: Executor,
        *,
        planning_gate: Callable[[CreationSnapshot], AuthorizedPlan | None] | None = None,
    ) -> None:
        self.sessions = sessions
        self.profiles = profiles
        self.executor = executor
        self.planning_gate = planning_gate

    def handle(
        self,
        creation: CreationInput,
        *,
        profile: ProviderProfile,
        model_revision: str,
        asynchronous: bool = False,
    ) -> tuple[str, dict[str, Any]]:
        if asynchronous:
            return "unsupported_capability", {}
        try:
            creation = CreationInput.model_validate(creation.model_dump(exclude_none=True))
            profile = self.profiles.load(profile.model_dump())
            prompt = read_prompt(prompt=creation.prompt)
            if creation.profile is not None and creation.profile != profile.id:
                return "validation_error", {}
            model = creation.model or profile.model_default
            parameters = dict(creation.provider_params)
            if "count" in parameters or "size" in parameters:
                return "validation_error", {}
            parameters["count"] = creation.count
            for name in ("size", "aspect_ratio", "image_size"):
                value = getattr(creation, name)
                if value is not None:
                    parameters[name] = value
            try:
                validate_primary_inputs(
                    profile.provider,
                    profile.family,
                    model,
                    operation=creation.operation,
                    primary_count=len(creation.inputs),
                    mask=creation.mask,
                )
            except ValueError as error:
                return "validation_error", {
                    "error": {"type": "validation_error", "detail": str(error)}
                }
            if check(profile.provider, profile.family, model, creation.operation, parameters):
                return "validation_error", {}
            digest = hashlib.sha256(json.dumps({
                "provider": profile.provider, "family": profile.family,
                "model": model, "revision": model_revision,
                "operation": creation.operation, "parameters": parameters,
            }, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
            if creation.retry_of_job_id or (creation.references and profile.provider != "novelai"):
                return "unsupported_capability", {}
            session = self.sessions.resume(creation.session)["session"]
            contents: list[bytes] = []
            references: dict[str, list[str]] = {}
            sources = [("input", item) for item in creation.inputs]
            if creation.mask is not None:
                sources.append(("mask", creation.mask))
            sources.extend(("reference", item) for item in creation.references)
            manifest = []
            primary = []
            reference_inputs: list[ReferenceInput] = []
            mask = None
            for role, source in sources:
                if source.startswith("artifact:"):
                    identity = source.removeprefix("artifact:")
                    path = self.sessions.artifact_store.get(identity)
                    if path is None:
                        raise ValueError("selected artifact unavailable")
                    references.setdefault(role, []).append(identity)
                else:
                    path = Path(source.removeprefix("file:"))
                with path.open("rb") as stream:
                    content = stream.read(64 * 1024 * 1024 + 1)
                if not content or len(content) > 64 * 1024 * 1024:
                    raise ValueError("input byte limit exceeded")
                contents.append(content)
                item: dict[str, Any] = {
                    "role": role, "source": source,
                    "sha256": hashlib.sha256(content).hexdigest(),
                }
                if role == "input":
                    primary.append(content)
                elif role == "mask":
                    mask = content
                else:
                    option = creation.reference_options[len(reference_inputs)]
                    item.update(option.model_dump(mode="json"))
                    reference_inputs.append(ReferenceInput(content, option.kind, option.settings))
                manifest.append(item)
            if sum(map(len, contents)) > 256 * 1024 * 1024:
                raise ValueError("total input byte limit exceeded")
            if reference_inputs:
                from imagen_cli.providers.novelai_references import (
                    bind_precise_reference,
                    map_references,
                )

                map_references(tuple(reference_inputs), model=model,
                               mode=(profile.novelai_options.reference_transport
                                     if profile.novelai_options else "encoded"))
                reference_inputs = [bind_precise_reference(reference)
                                    for reference in reference_inputs]
                entries = [item for item in manifest if item["role"] == "reference"]
                for entry, reference in zip(entries, reference_inputs, strict=True):
                    transform = dict(reference.transformation)
                    if transform:
                        entry["transformation"] = transform
            hashes = tuple(hashlib.sha256(item).hexdigest() for item in contents)
            disclosure = json.dumps(
                {
                    "session": session.id,
                    "version": session.version,
                    "parent": session.current_turn_id,
                    "profile": profile.model_dump(mode="json"),
                    "model": model,
                    "revision": model_revision,
                    "operation": creation.operation,
                    "prompt": prompt,
                    "parameters": parameters,
                    "input_hashes": hashes,
                    "input_sources": [source for _, source in sources],
                    "input_manifest": manifest,
                    "capability": digest,
                },
                sort_keys=True,
                ensure_ascii=False,
                allow_nan=False,
            )
            snapshot = CreationSnapshot(
                hashlib.sha256(disclosure.encode()).hexdigest(),
                profile.id,
                prompt,
                hashes,
                disclosure,
                tuple(primary),
                tuple(reference_inputs),
            )
            if self.planning_gate is None:
                return "approval_required", {}
            approved = self.planning_gate(snapshot)
            if not isinstance(approved, AuthorizedPlan) or approved.digest != snapshot.digest:
                return "approval_required", {}
            current_profile = self.sessions.repositories.get("profiles", profile.id)
            if current_profile is not None and (
                self.profiles.load(current_profile).model_dump(mode="json")
                != profile.model_dump(mode="json")
            ):
                return "approval_required", {}
            # shortcut: approval persistence is injected, integrate T059/T060 before CLI wiring.
            with self.sessions.repositories.transaction():
                current = self.sessions.resume(session.id)["session"]
                if (
                    current.version != session.version
                    or current.current_turn_id != session.current_turn_id
                ):
                    return "conflict", {}
                turn = self.sessions.create_turn(
                    session.id,
                    instruction=prompt,
                    operation=creation.operation,
                    resolved_profile_snapshot=profile.model_dump(mode="json"),
                    model=model,
                    parameters=parameters,
                    requested_count=creation.count,
                    parent_turn_id=session.current_turn_id,
                    references=references,
                    reference_options=[
                        option.model_dump(mode="json") for source, option in
                        zip(creation.references, creation.reference_options, strict=True)
                        if source.startswith("artifact:")
                    ],
                )
            inputs = tuple(primary)
            request = ValidatedRequest(
                approved.plan_id,
                turn.job_id,
                profile.id,
                profile.revision,
                creation.operation,
                model,
                model_revision,
                prompt,
                parameters,
                digest,
                authorized=True,
                dispatch_intent_recorded=False,
                inputs=inputs,
                mask=mask,
                references=tuple(reference_inputs),
            )
        except (ValueError, KeyError, OSError):
            return "validation_error", {}
        result = self.executor.execute(request, requested_count=creation.count)
        return result["status"], {**result, "job_id": turn.job_id, "turn_id": turn.id}
