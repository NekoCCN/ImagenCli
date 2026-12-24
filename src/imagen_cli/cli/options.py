"""Invocation controls, independent of creation semantics."""

from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class SharedOptions(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    workspace: str | None = None
    output: Literal["human", "json", "jsonl"] | None = None
    no_interactive: bool = False
    dry_run: bool = False
    plan_only: bool = False
    timeout: int = Field(default=300, ge=0, le=86400)
    wait: bool = False
    async_: bool = False
    yes: bool = False
    limit: int = Field(default=100, ge=1, le=1000)
    cursor: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,2048}$")

    @model_validator(mode="after")
    def exclusive_wait(self) -> Self:
        if self.plan_only and (self.async_ or self.dry_run):
            raise ValueError("--plan-only cannot be combined with --async or --dry-run")
        if self.wait and self.async_:
            raise ValueError("wait and async are mutually exclusive")
        return self


OPTION_METADATA: dict[str, dict[str, Any]] = {
    "version": {"type": "boolean", "default": False},
    "workspace": {"type": "string", "default": None},
    "output": {"enum": ["human", "json", "jsonl"], "default": "human"},
    "agent": {"type": "boolean", "default": False},
    "lang": {"enum": ["en", "zh-CN"], "default": "en"},
    "zh": {"type": "boolean", "default": False},
    "en": {"type": "boolean", "default": False},
    "no-interactive": {"type": "boolean", "default": False},
    "dry-run": {"type": "boolean", "default": False},
    "plan-only": {"type": "boolean", "default": False},
    "prompt": {"type": "string"},
    "prompt-file": {"type": "string"},
    "prompt-stdin": {"type": "boolean", "default": False},
    "input": {"type": "string", "repeatable": True},
    "input-json": {"type": "string"},
    "timeout": {"type": "integer", "default": 300, "minimum": 0, "maximum": 86400},
    "wait": {"type": "boolean", "default": False},
    "async": {"type": "boolean", "default": False},
    "yes": {"type": "boolean", "default": False},
    "limit": {"type": "integer", "default": 100, "minimum": 1, "maximum": 1000},
    "cursor": {"type": "string", "pattern": "^[A-Za-z0-9_-]{1,2048}$"},
}

# Local processing is the only place `--timeout 0` means "no deadline", and the
# CLI and the TUI must agree on that set: the schema already carries `timeout`
# for these commands, so the TUI hides the shared control instead of duplicating it.
LOCAL_TIMEOUT_COMMANDS = frozenset({"transform", "superres run", "matting run"})

# Which shared options each command accepts; shared with the TUI's run forms.
COMMAND_CONTROLS: dict[str, set[str]] = {
    "deploy update": {"yes"},
    "deploy remove": {"yes"},
    "providers": {"limit", "cursor"},
    "models": {"limit", "cursor"},
    "profile list": {"limit", "cursor"},
    "session list": {"limit", "cursor"},
    "job wait": {"timeout"},
    "batch wait": {"timeout"},
    "batch submit": {"yes"},
    "plan execute": {"timeout"},
    "session delete": {"yes"},
    "session remove-artifact": {"purge"},
    "session remove-image": {"purge"},
    "asset gc": {"dry_run", "yes"},
    "cache purge": {"plan", "yes"},
    "skills uninstall": {"yes"},
    "watermark identify": {"timeout"},
    "watermark metadata": {"timeout"},
    "watermark classify": {"timeout"},
    "watermark visible": {"timeout"},
    "watermark erase": {"timeout"},
    "transform": {"pipeline", "op", "preset", "session", "timeout", "async_", "wait",
                  "file", "to", "store"},
    "superres run": {"timeout", "async_", "wait", "file", "to", "store"},
    "matting run": {"timeout", "async_", "wait", "file", "to", "store", "provider"},
    "compare": {"file", "second_file"},
    "sheet": {"files"},
    "ops": {"op", "preset", "verbose"},
    "models refresh": {"profile", "send_credential"},
    "models add": {"profile", "id"},
    "models list": {"profile"},
    "profile set": {
        "provider",
        "family",
        "base_url",
        "models_path",
        "model_default",
        "credential_ref",
        "revision",
    },
    "generate": {"dry_run", "plan_only", "timeout", "wait", "async_"},
    "edit": {"dry_run", "plan_only", "timeout", "wait", "async_"},
}
