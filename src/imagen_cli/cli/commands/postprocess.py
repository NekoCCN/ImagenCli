"""`imagen transform`: deterministic local pipelines over one artifact."""

from __future__ import annotations

import difflib
import json
import re
from pathlib import Path
from typing import Any, cast

from imagen_cli import i18n
from imagen_cli.storage.artifacts import ArtifactStore, inspect_media
from imagen_cli.storage.repositories import Repositories


def _value(text: str) -> Any:
    if text in {"true", "false"}:
        return text == "true"
    try:
        return int(text)
    except ValueError:
        pass
    try:
        return float(text)
    except ValueError:
        return text


def parse_op(specification: str) -> dict[str, Any]:
    name, separator, rest = specification.partition(":")
    params: dict[str, Any] = {}
    if separator:
        remaining = rest
        while remaining:
            match = re.match(r"([A-Za-z_][A-Za-z_0-9]*)=", remaining)
            if match is None:
                raise ValueError("op parameters must be key=value")
            key = match[1]
            if key in params:
                raise ValueError(f"duplicate op parameter: {key}")
            remaining = remaining[match.end() :]
            if remaining.startswith('"'):
                try:
                    value, end = json.JSONDecoder().raw_decode(remaining)
                except ValueError as error:
                    raise ValueError("invalid quoted op parameter") from error
                remaining = remaining[end:]
                if remaining and not remaining.startswith(","):
                    raise ValueError("expected comma after quoted op parameter")
            else:
                boundary = re.search(r",(?=[A-Za-z_][A-Za-z_0-9]*=)", remaining)
                end = boundary.start() if boundary else len(remaining)
                raw, remaining = remaining[:end], remaining[end:]
                if "," in raw:
                    if key not in {"frequencies", "color", "quad"}:
                        raise ValueError("quote op values containing commas")
                    try:
                        for part in raw.replace(";", ",").split(","):
                            float(part)
                    except ValueError as error:
                        raise ValueError("invalid coordinate or color value") from error
                value = _value(raw)
            params[key] = value
            if remaining:
                remaining = remaining[1:]
                if not remaining:
                    raise ValueError("trailing comma in op parameters")
        if not rest:
            raise ValueError("op parameters must be key=value")
    return {"op": name, "params": params}


def transform_(
    repositories: Repositories | None = None,
    store: ArtifactStore | None = None,
    artifact: str | None = None,
    *,
    pipeline: str | None = None,
    op: str | None = None,
    preset: str | None = None,
    session: str | None = None,
    timeout: float | None = None,
    budget_approval: str | None = None,
    model_params: dict[str, Any] | None = None,
    op_name: str = "superres",
    asynchronous: bool = False,
    progress: Any = None,
    file: str | Path | None = None,
    to: str | Path | None = None,
    store_result: bool = False,
) -> tuple[str, dict[str, Any]]:
    steps: list[dict[str, Any]]
    if model_params is not None:
        steps = [{"op": op_name, "params": model_params}]
    elif pipeline is not None:
        from imagen_cli.cli.input_readers import read_json

        payload = read_json(pipeline, allow_array=True)
        if isinstance(payload, dict):
            from imagen_cli.application.postprocess_service import replay_pipeline

            steps = replay_pipeline(payload)
        else:
            steps = cast(list[dict[str, Any]], payload)
    elif op is not None:
        steps = [parse_op(op)]
    elif preset is not None:
        from imagen_cli.application.operator_catalog import PRESET_PIPELINES

        match = None
        if preset in PRESET_PIPELINES:
            match = PRESET_PIPELINES[preset]
        else:
            for k, v in PRESET_PIPELINES.items():
                if preset.lower() in k.lower():
                    match = v
                    break
        if match is None:
            matches = difflib.get_close_matches(preset, list(PRESET_PIPELINES), n=3)
            suggestion = ""
            if matches:
                suggestion = i18n.t(
                    f" Did you mean {', '.join(matches)}?", f"是不是 {'、'.join(matches)}？"
                )
            raise ValueError(
                i18n.t(
                    f"Unknown preset '{preset}'.{suggestion} Run `imagen ops` to list them.",
                    f"未知预设 '{preset}'。{suggestion}运行 `imagen ops` 查看列表。",
                )
            )
        steps = match
    else:
        raise ValueError("pipeline, op or preset is required")
    if file is not None or to is not None:
        if artifact is not None and (file is not None or store_result):
            raise ValueError(
                i18n.t(
                    "Give either an artifact id or --file, not both.",
                    "只能给产物标识或 --file，其一即可。",
                )
            )
        if asynchronous:
            raise ValueError(
                i18n.t(
                    "--async needs a stored job; file mode runs in the foreground.",
                    "--async 需要入库存档任务；文件模式在前台运行。",
                )
            )
        from imagen_cli.application.postprocess_service import (
            BudgetApprovalRequired as _BudgetApprovalRequired,
        )
        from imagen_cli.application.postprocess_worker import execute as _execute_file
        from imagen_cli.application.transfer_service import destination_session, save_processed

        target_session = None
        if store_result:
            if repositories is None or store is None:
                raise ValueError("--store requires a workspace")
            target_session = destination_session(repositories, session)
        if file is not None:
            source = Path(file)
            if not source.is_file():
                raise FileNotFoundError(str(source))
            digest = inspect_media(source.read_bytes())["sha256"]
        else:
            if store is None or repositories is None or artifact is None:
                raise ValueError("--to requires --file or --artifact")
            path = store.get(artifact)
            if path is None:
                return "not_found", {}
            source = path
            digest = repositories.get("artifacts", artifact)["sha256"]
        if to is not None and Path(to).resolve() == source.resolve():
            raise ValueError(
                i18n.t(
                    "--to must differ from the source file; the source is never overwritten.",
                    "--to 不能与源文件相同；源文件永不覆盖。",
                )
            )
        try:
            data, metadata = _execute_file(
                source,
                steps,
                timeout=timeout,
                budget_approval=budget_approval,
                progress=progress,
                source_sha256=digest,
            )
        except _BudgetApprovalRequired as error:
            return "approval_required", {
                "budget": error.report,
                "error": {"type": "approval_required", "detail": str(error)},
            }
        try:
            written = save_processed(repositories, store, target_session, source, to, data)
        except FileExistsError as exc:
            destination = str(exc)
            raise ValueError(
                i18n.t(
                    f"Destination already exists: {destination}. "
                    "Choose a new --to path; existing files are never overwritten.",
                    f"目标已存在：{destination}。请换一个 --to 路径；已有文件永不覆盖。",
                )
            ) from None
        result: dict[str, Any] = {
            "mode": "file",
            "provider": "local",
            "source": artifact or str(source.absolute()),
            "source_sha256": digest,
            **written,
        }
        return "succeeded", result
    if artifact is None:
        raise ValueError(
            i18n.t(
                "transform needs an artifact id or --file PATH.",
                "transform 需要产物标识或 --file 路径。",
            )
        )
    if repositories is None or store is None:
        raise ValueError(
            i18n.t(
                "an artifact source needs a workspace database.",
                "产物来源需要工作区数据库。",
            )
        )
    if store_result and not session:
        raise ValueError("--store requires --session ID")
    from imagen_cli.application.local_processing import run, submit
    from imagen_cli.application.postprocess_service import BudgetApprovalRequired

    if asynchronous:
        from imagen_cli.execution.worker import status

        if not any(row["alive"] for row in status(repositories)[1]["workers"]):
            return "conflict", {
                "next_actions": [
                    {"command": "worker start", "creates_paid_request": False},
                ],
                "error": {
                    "type": "conflict",
                    "detail": i18n.t(
                        "Start a worker before using --async: imagen worker start",
                        "使用 --async 前请先启动 worker：imagen worker start",
                    ),
                },
            }
    try:
        job = submit(
            repositories,
            store,
            artifact,
            steps,
            session_id=session,
            timeout=timeout,
            budget_approval=budget_approval,
            asynchronous=asynchronous,
        )
    except BudgetApprovalRequired as error:
        return "approval_required", {
            "budget": error.report,
            "error": {"type": "approval_required", "detail": str(error)},
        }
    if asynchronous:
        return "accepted", {
            "job": job,
            "source": artifact,
            "next_actions": [
                {"command": "job wait " + job["id"], "creates_paid_request": False},
            ],
        }
    state, output = run(repositories, store, job["id"], progress=progress)
    if state == "succeeded":
        output["stored"] = True
    return state, output
