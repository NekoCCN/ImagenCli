"""Human summaries: rich panels on terminals, structured text elsewhere."""

from __future__ import annotations

import io
import json
import textwrap
from typing import Any

from imagen_cli.i18n import is_chinese, t

__all__ = ["render", "write"]

_STATE_STYLE = {
    "succeeded": "green",
    "failed": "red",
    "unknown": "yellow",
    "partial_success": "yellow",
    "save_failed": "red",
    "conflict": "magenta",
    "running": "cyan",
    "queued": "blue",
}
_MAX_ROWS = 50


def _columns(columns: int | None) -> int:
    return max(20, columns or 100)


def _rows(data: dict[str, Any], key: str) -> list[dict[str, Any]]:
    value = data.get(key)
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def _turn_artifacts(data: dict[str, Any]) -> dict[str, list[str]]:
    """Artifact ids each turn produced, keyed by turn id."""
    produced: dict[str, list[str]] = {}
    for reference in _rows(data, "references"):
        artifact = reference.get("artifact_id")
        if reference.get("role") == "output" and isinstance(artifact, str):
            produced.setdefault(str(reference.get("turn_id")), []).append(artifact)
    return produced


def _unknown_line(turn: dict[str, Any]) -> str:
    job = turn.get("job_id")
    return t(
        f"    outcome unknown — run: imagen job get {job}",
        f"    结果未知 — 运行：imagen job get {job}",
    )


def _conflict_reason(code: object) -> str:
    if code == "unmanaged":
        return t(
            "not managed by Imagen; inspect and back up this folder before moving it aside",
            "不是 Imagen 管理的；检查并备份该目录后再将其移走",
        )
    if code == "unsafe":
        return t("symlinked path; inspect the destination", "符号链接路径；请检查目标目录")
    if code == "exists":
        return t(
            "already installed; use imagen skills update with the same target and scope",
            "已安装；使用相同目标和范围运行 imagen skills update",
        )
    if code == "modified":
        return t("edited after install", "安装后被修改过")
    return str(code or t("not managed by Imagen", "不是 Imagen 安装的"))


def _detail_result_lines(data: dict[str, Any]) -> list[str]:
    """Single-resource results: artifacts, providers, models, GC, workers, exports."""
    lines: list[str] = []
    artifact = data.get("artifact")
    if isinstance(artifact, dict) and artifact.get("id"):
        size = ""
        if artifact.get("width") and artifact.get("height"):
            size = f" · {artifact['width']}×{artifact['height']}"
        lines.append(t(f"Artifact {artifact['id']}", f"产物 {artifact['id']}") + size)
        if artifact.get("byte_size"):
            lines.append(f"{artifact['byte_size']} bytes")
        if data.get("path"):
            lines.append(t("File: ", "文件：") + str(data["path"]))
        if data.get("available") is False:
            lines.append(t("Not available on disk", "磁盘上不可用"))
        for row in _rows(data, "owners")[:_MAX_ROWS]:
            lines.append(
                f"  {row.get('role') or ''} · {row.get('session_id') or ''}"
                f" · {row.get('source') or ''}"
            )
    model = data.get("model")
    if isinstance(model, dict) and model.get("id"):
        evidence = model.get("evidence") or "manual"
        lines.append(t(f"Model {model['id']} ({evidence})", f"模型 {model['id']}（{evidence}）"))
    for row in _rows(data, "items")[:_MAX_ROWS]:
        lines.append(f"{row.get('profile')} · {row.get('provider')}/{row.get('family')}")
    if isinstance(data.get("plan"), str) and "candidates" in data:
        plan = data["plan"]
        lines.append(t(f"GC plan {plan}", f"GC 清单 {plan}"))
        for row in _rows(data, "candidates")[:_MAX_ROWS]:
            lines.append(f"  {row.get('id')} · {row.get('path')}")
        if data.get("dry_run"):
            lines.append(
                t(
                    f"To delete: imagen asset gc --plan {plan} --yes",
                    f"确认删除：imagen asset gc --plan {plan} --yes",
                )
            )
        else:
            deleted = data.get("deleted") or []
            lines.append(t(f"Deleted {len(deleted)} artifacts", f"已删除 {len(deleted)} 个产物"))
    if "workers" in data:
        workers = _rows(data, "workers")
        if not workers:
            lines.append(t("No worker is running", "没有正在运行的 worker"))
        for row in workers[:_MAX_ROWS]:
            lines.append(f"{row.get('id')} · {row.get('state')} · {row.get('pid') or ''}")
    if "recovered" in data:
        recovered = data.get("recovered") or []
        lines.append(
            t(f"Recovered {len(recovered)} leases", f"接管 {len(recovered)} 个租约")
            if recovered
            else t("No expired lease", "没有过期租约")
        )
    worker = data.get("worker")
    if isinstance(worker, dict) and worker.get("id"):
        lines.append(f"worker {worker.get('id')} · {worker.get('state') or ''}")
    if isinstance(data.get("archive"), str):
        lines.append(t(f"Exported to {data['archive']}", f"已导出到 {data['archive']}"))
        if data.get("turns") is not None:
            lines.append(f"{data.get('turns')} turns · {data.get('artifacts')} artifacts")
    batch = data.get("batch")
    if isinstance(batch, dict) and batch.get("id"):
        summary = data.get("summary") or {}
        state = summary.get("state") or batch.get("state") or ""
        lines.append(t(f"Batch {batch['id']} · {state}", f"批次 {batch['id']} · {state}"))
        if summary.get("child_count") is not None:
            lines.append(
                t(
                    f"  {summary.get('complete_success_count')}/{summary.get('child_count')}"
                    f" complete · {summary.get('saved_artifact_count')} saved",
                    f"  {summary.get('complete_success_count')}/{summary.get('child_count')}"
                    f" 完成 · 已保存 {summary.get('saved_artifact_count')}",
                )
            )
        for row in _rows(data, "children")[:_MAX_ROWS]:
            child = row.get("job_id") or row.get("id") or ""
            lines.append(f"  {child} · {row.get('state') or row.get('remote_state') or ''}")
    approval = data.get("approval")
    preparation = data.get("preparation")
    if isinstance(preparation, dict):
        lines.append(f"Vibe {preparation['id']} · {preparation['state']}")
        lines.append(str(preparation["charge_disclosure"]))
        lines.append("digest: " + str(preparation["digest"]))
        lines.append(json.dumps(preparation.get("plan", {}), ensure_ascii=False))
        if preparation["state"] == "planned":
            lines.append(
                f"imagen vibe execute {preparation['id']} --digest {preparation['digest']}"
            )
        elif preparation["state"] == "unknown":
            lines.append(
                t("Outcome unknown; do not resubmit automatically.", "结果未知；不要自动重发。")
            )
    if isinstance(approval, dict) and approval.get("plan_id"):
        lines.append(f"plan {approval.get('plan_id')} · {approval.get('state') or ''}")
    if isinstance(data.get("model"), str) and data.get("sha256"):
        lines.append(
            t(
                f"Downloaded {data['model']} → {data.get('path')} ({data.get('bytes')} bytes)",
                f"已下载 {data['model']} → {data.get('path')}（{data.get('bytes')} 字节）",
            )
        )
    if "runtime_installed" in data and isinstance(data.get("models"), list):
        runtime_state = (
            t("available", "可用") if data["runtime_installed"] else t("missing", "缺失")
        )
        lines.append(t(f"ONNX runtime: {runtime_state}", f"ONNX 运行时：{runtime_state}"))
        for row in data["models"][:_MAX_ROWS]:
            scale = f" · x{row['scale']}" if row.get("scale") else ""
            if row.get("backend") == "api:replicate":
                # A hosted model has no file to download; readiness means a key is set.
                ready = (
                    t("key present", "已配置令牌")
                    if row.get("available")
                    else t("no token", "缺少令牌")
                )
                pending = (
                    "" if row.get("implemented", True) else t(" · not implemented", " · 未实现")
                )
                lines.append(
                    f"{row.get('model')}{scale} · api:replicate"
                    f" · {row.get('license', '')} · {ready}{pending}"
                )
                continue
            state = (
                t("downloaded", "已下载")
                if row.get("downloaded")
                else t("not downloaded", "未下载")
            )
            lines.append(
                f"{row.get('model')}{scale} · {row.get('task', 'upscale')}"
                f" · {row.get('license', '')} · {state}"
            )
        if data.get("hint"):
            lines.append(str(data["hint"]))
    return lines


def _skill_locations(installed: dict[str, Any]) -> str:
    locations: list[str] = []
    for scope, value in installed.items():
        if isinstance(value, dict):
            locations.extend(f"{scope}/{agent}" for agent, present in value.items() if present)
        elif value is True:
            locations.append(scope)
    return ", ".join(locations) or t("not installed", "未安装")


def _skill_result_lines(data: dict[str, Any]) -> list[str]:
    """What `skills install`, `update` and `uninstall` did, one line each."""
    lines: list[str] = []
    for row in _rows(data, "installed")[:_MAX_ROWS]:
        lines.append(
            t(
                f"Installed {row.get('name')} → {row.get('path')}",
                f"已安装 {row.get('name')} → {row.get('path')}",
            )
        )
    for row in _rows(data, "removed")[:_MAX_ROWS]:
        lines.append(
            t(
                f"Removed {row.get('name')} ({row.get('path')})",
                f"已卸载 {row.get('name')}（{row.get('path')}）",
            )
        )
    for row in _rows(data, "missing")[:_MAX_ROWS]:
        lines.append(
            t(
                f"Not installed: {row.get('path')}. Install with imagen skills install "
                f"{row.get('name')} --target {row.get('agent')} --scope {data.get('scope')}",
                f"尚未安装：{row.get('path')}。运行 imagen skills install "
                f"{row.get('name')} --target {row.get('agent')} --scope {data.get('scope')}",
            )
        )
    updated = data.get("updated")
    if isinstance(updated, list) and updated:
        names = ", ".join(str(name) for name in updated)
        lines.append(t(f"Updated: {names}", f"已更新：{names}"))
    current = data.get("current")
    if isinstance(current, list) and current:
        names = ", ".join(str(name) for name in current)
        lines.append(t(f"Already current: {names}", f"已是最新：{names}"))
    for row in _rows(data, "existing")[:_MAX_ROWS]:
        lines.append(
            t(
                f"Skipped {row.get('name')}: {row.get('path')} — "
                f"{_conflict_reason(row.get('reason'))}",
                f"跳过 {row.get('name')}：{row.get('path')} — "
                f"{_conflict_reason(row.get('reason'))}",
            )
        )
    for row in _rows(data, "conflicts")[:_MAX_ROWS]:
        reason = _conflict_reason(row.get("reason"))
        lines.append(
            t(
                f"Conflict {row.get('name')}: {reason} ({row.get('path')})",
                f"冲突 {row.get('name')}：{reason}（{row.get('path')}）",
            )
        )
    for row in _rows(data, "failed")[:_MAX_ROWS]:
        lines.append(
            t(
                f"Failed {row.get('name')} ({row.get('path')})",
                f"失败 {row.get('name')}（{row.get('path')}）",
            )
        )
    return lines


def _schema_rows(data: dict[str, Any]) -> list[tuple[str, str, str]]:
    schema = data.get("input_schema") or {}
    properties = schema.get("properties") or {}
    required = set(schema.get("required") or [])
    rows = []
    for name in sorted(properties):
        spec = properties[name] if isinstance(properties[name], dict) else {}
        kind = str(spec.get("type") or ("enum" if "enum" in spec else "any"))
        if "enum" in spec:
            kind = " | ".join(str(item) for item in spec["enum"])
        detail = t("required", "必填") if name in required else t("optional", "可选")
        if "default" in spec:
            detail += t(f" · default {spec['default']}", f" · 默认 {spec['default']}")
        if spec.get("description"):
            detail += " · " + str(spec["description"])
        rows.append((name, kind, detail))
    return rows


def _cost_line(cost: dict[str, Any]) -> str:
    amount = cost.get("actual") if cost.get("actual") is not None else cost.get("estimate")
    if amount is None:
        return t("Cost: unknown (not treated as free)", "费用：未知（不视为免费）")
    return t(
        f"Cost: {amount} {cost.get('currency') or ''}".rstrip(),
        f"费用：{amount} {cost.get('currency') or ''}".rstrip(),
    )


def _detail_lines(key: str, entry: dict[str, Any]) -> list[str]:
    """One catalog entry: what it does, what it costs, and how to tune it."""
    nested = entry.get("intro")
    intro: dict[str, Any] = nested if isinstance(nested, dict) else entry
    from imagen_cli.application.operator_catalog import display_preset_name

    title = display_preset_name(key) if "pipeline" in entry else intro.get("title", key)
    lines = [f"  ✦ {title}"]
    if intro.get("summary"):
        lines.append(t(f"    Operation: {intro['summary']}", f"    操作：{intro['summary']}"))
    if intro.get("benefit"):
        lines.append(
            t(
                f"    Possible advantages: {intro['benefit']}",
                f"    可能的优势：{intro['benefit']}",
            )
        )
    if intro.get("loss"):
        lines.append(
            t(
                f"    Possible drawbacks: {intro['loss']}",
                f"    可能的缺点：{intro['loss']}",
            )
        )
    if intro.get("use_case"):
        lines.append(
            t(
                f"    May be useful for: {intro['use_case']}",
                f"    可能用来：{intro['use_case']}",
            )
        )
    if intro.get("principle"):
        lines.append(t(f"    How: {intro['principle']}", f"    原理：{intro['principle']}"))
    if entry.get("presets"):
        used_by = "、".join(display_preset_name(str(key)) for key in entry["presets"])
        lines.append(t(f"    Recipes using it: {used_by}", f"    使用它的配方：{used_by}"))
    if entry.get("variants"):
        lines.append(t("    Preset variants:", "    预设变体："))
        for variant in entry["variants"]:
            pairs = ",".join(f"{name}={_shown(value)}" for name, value in variant["params"].items())
            lines.append(f"      {display_preset_name(variant['preset'])} · {pairs}")
    for step in entry.get("steps") or [entry]:
        lines.extend(_parameter_lines(step))
    if entry.get("example"):
        lines.append(t(f"    Example: {entry['example']}", f"    示例：{entry['example']}"))
    return lines


def _shown(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return f"{value:g}"
    return str(value)


def _parameter_lines(item: dict[str, Any]) -> list[str]:
    """One readable line per tuning knob, so no one needs to read the source."""
    parameters = item.get("parameters") or []
    if not parameters:
        return []
    header = t("    Parameters", "    参数")
    label = item.get("op") or item.get("title")
    if label:
        header += f" · {label}"
    lines = [header + t(":", "：")]
    for parameter in parameters:
        parts = [str(parameter.get("name", "")), str(parameter.get("type", ""))]
        if parameter.get("choices"):
            parts.append("/".join(_shown(choice) for choice in parameter["choices"]))
        elif parameter.get("min") is not None or parameter.get("max") is not None:
            low = _shown(parameter["min"]) if parameter.get("min") is not None else ""
            high = _shown(parameter["max"]) if parameter.get("max") is not None else ""
            parts.append(f"{low}–{high}")
        default = _shown(parameter.get("default"))
        parts.append(t(f"default {default}", f"默认 {default}"))
        if parameter.get("required"):
            parts.append(t("required", "必填"))
        if parameter.get("advanced"):
            parts.append(t("advanced", "高级"))
        if parameter.get("description"):
            parts.append(str(parameter["description"]))
        lines.append("      " + " · ".join(part for part in parts if part))
    return lines


def _import_line(data: dict[str, Any]) -> str | None:
    """`session import-image` reports the session id beside the artifact it added."""
    session, imported = data.get("session"), data.get("artifact")
    if isinstance(session, str) and isinstance(imported, dict) and imported.get("id"):
        return t(
            f"✓ Imported {imported.get('id')} into session {session}",
            f"✓ 已导入产物 {imported.get('id')} 到会话 {session}",
        )
    return None


def _reference_lines(plan: dict[str, Any]) -> list[str]:
    context = plan.get("portable_context") or {}
    references = context.get("references", [])
    lines = []
    for index, identity in enumerate(context.get("input_artifact_ids", []), 1):
        lines.append(t(f"Input {index}: {identity}", f"输入图 {index}：{identity}"))
    target = plan.get("target_snapshot") or {}
    options = target.get("novelai_options")
    if isinstance(options, dict):
        lines.append("Endpoint: " + str(target.get("endpoint_origin")))
        lines.append("Authentication: " + str(options.get("auth_mode")))
        lines.append("Reference transport: " + str(options.get("reference_transport")))
    for index, item in enumerate(references):
        lines.append(
            f"Reference {index + 1}: {item.get('kind')} · "
            + json.dumps(item.get("settings", {}), ensure_ascii=False, sort_keys=True)
        )
        if item.get("sha256"):
            lines.append("  SHA256 " + str(item["sha256"]))
        if item.get("encoding"):
            lines.append("  Vibe preparation " + json.dumps(item["encoding"], sort_keys=True))
        if item.get("transformation"):
            lines.append("  " + json.dumps(item["transformation"], sort_keys=True))
    return lines


def _plain_lines(value: dict[str, Any]) -> list[str]:
    data = value.get("data") or {}
    lines: list[str] = []
    language = data.get("language")
    if isinstance(language, str):
        suffix = t(" (saved)", "（已保存）") if data.get("saved") else ""
        lines.append(t(f"Language: {language}", f"语言：{language}") + suffix)
    plan = data.get("plan")
    if not isinstance(plan, dict):
        # `asset gc` / `cache purge` use the same key for the dry-run inventory digest.
        plan = {}
    if plan:
        lines.append(
            t(
                f"Plan {plan.get('id')}: {plan.get('operation')} · {plan.get('model')}",
                f"计划 {plan.get('id')}：{plan.get('operation')} · {plan.get('model')}",
            )
        )
        lines.append(t(f"Digest: {plan.get('plan_digest')}", f"摘要：{plan.get('plan_digest')}"))
        lines.extend(_reference_lines(plan))
        if plan.get("id") and plan.get("plan_digest"):
            lines.append(
                t("Next: ", "下一步：")
                + f"imagen plan approve {plan['id']} --digest {plan['plan_digest']}"
            )
    job = data.get("job") or {}
    if job:
        lines.append(
            t(
                f"Job {job.get('id')}: {job.get('state')}"
                f" (remote {job.get('remote_state')}, local {job.get('local_save_state')})",
                f"任务 {job.get('id')}：{job.get('state')}"
                f"（远端 {job.get('remote_state')}，本地 {job.get('local_save_state')}）",
            )
        )
        lines.append(_cost_line(job.get("cost") or {}))
    profile = data.get("profile") or {}
    if profile and profile.get("id"):
        lines.append(
            f"Profile {profile.get('id')} · {profile.get('provider')}/{profile.get('family')}"
            f" · {profile.get('model_default')} · revision {profile.get('revision')}"
        )
    imported = _import_line(data)
    if imported:
        lines.append(imported)
    session = data.get("session")
    if not isinstance(session, dict):
        session = {}
    if session and session.get("name"):
        lines.append(
            t(
                f"Session {session.get('name')} ({session.get('id')})"
                f" · version {session.get('version')}",
                f"会话 {session.get('name')}（{session.get('id')}）"
                f"· version {session.get('version')}",
            )
        )
        if session.get("intent"):
            lines.append(t(f"Intent: {session.get('intent')}", f"意图：{session.get('intent')}"))
    for row in _rows(data, "sessions")[:_MAX_ROWS]:
        lines.append(
            t(
                f"Session {row.get('name')} · version {row.get('version')} · {row.get('id')}",
                f"会话 {row.get('name')} · version {row.get('version')} · {row.get('id')}",
            )
        )
    for row in _rows(data, "profiles")[:_MAX_ROWS]:
        lines.append(
            f"Provider {row.get('id')} · {row.get('provider')}/{row.get('family')}"
            f" · {row.get('model_default')} · revision {row.get('revision')}"
        )
    models = _rows(data, "models") or _rows(data, "provider_models")
    for row in models[:_MAX_ROWS]:
        ident = row.get("model_id") or row.get("model")
        detail = row.get("evidence") or row.get("license") or ""
        scale = f" · x{row['scale']}" if row.get("scale") else ""
        backend = row.get("backend")
        badge = ""
        if backend == "api:replicate":
            ready = (
                t("key present", "已配置令牌")
                if row.get("available")
                else t("no token", "缺少令牌")
            )
            badge = f" · {backend} · {ready}"
        elif backend == "local" and row.get("state"):
            badge = f" · {backend} · {row['state']}"
        lines.append(
            t(f"Model {ident}", f"模型 {ident}")
            + f"{scale}{badge}{(' · ' + str(detail)) if detail else ''}"
        )
    if len(models) > _MAX_ROWS:
        lines.append(
            t(
                f"…{len(models) - _MAX_ROWS} more models; use --output json to see all",
                f"…还有 {len(models) - _MAX_ROWS} 个模型；--output json 查看全部",
            )
        )
    skills = _rows(data, "skills")
    for row in skills[:_MAX_ROWS]:
        installed = row.get("installed") or {}
        where = _skill_locations(installed)
        stale = row.get("update_available") or {}
        stale_any = any(
            value is True or (isinstance(value, dict) and any(value.values()))
            for value in stale.values()
        )
        note = t(" · update available", " · 可更新") if stale_any else ""
        lines.append(f"{row.get('name')} · {row.get('version')} · {where}{note}")
    lines.extend(_skill_result_lines(data))
    lines.extend(_detail_result_lines(data))
    if data.get("installed") and data.get("latest"):
        state = (
            t("update available", "有可用更新")
            if data.get("update_available")
            else t("up to date", "已是最新")
        )
        lines.append(f"imagen {data['installed']} · latest {data['latest']} · {state}")
        if data.get("upgraded"):
            lines.append(t("upgraded with ", "已通过 ") + str(data.get("method", "")) + " ✓")
    entries = _rows(data, "entries")
    if entries:
        total = data.get("planned_bytes", sum(item.get("bytes", 0) for item in entries))
        lines.append(
            t(
                f"{len(entries)} reclaimable items, {total} bytes in total",
                f"可回收 {len(entries)} 项，共 {total} 字节",
            )
        )
        for entry in entries[:_MAX_ROWS]:
            lines.append(
                t(
                    f"  {entry.get('kind')} · {entry.get('id')} · {entry.get('bytes')} bytes",
                    f"  {entry.get('kind')} · {entry.get('id')} · {entry.get('bytes')} 字节",
                )
            )
    commands = _rows(data, "commands")
    for row in commands:
        state = t("available", "可用") if row.get("available") else t("not delivered", "未交付")
        lines.append(f"{row.get('name')} · {state} · {row.get('summary')}")
    parameters = _schema_rows(data)
    for name, kind, detail in parameters:
        lines.append(
            t(f"  parameter {name} · {kind} · {detail}", f"  参数 {name} · {kind} · {detail}")
        )
    separator = "、" if is_chinese() else ", "
    details = data.get("details")
    # A detail request is about one entry; the full identifier list would bury it.
    if not details:
        operations = data.get("operations")
        if isinstance(operations, list) and operations:
            lines.append(
                t("Operations: ", "操作：") + separator.join(str(item) for item in operations)
            )
        presets = data.get("presets")
        if isinstance(presets, list) and presets:
            from imagen_cli.application.operator_catalog import display_preset_name

            lines.append(
                t("Presets: ", "预设：")
                + separator.join(display_preset_name(str(item)) for item in presets)
            )
    if isinstance(details, dict) and details:
        lines.append(t("Catalog and rationale:", "知识库与原理说明："))
        for key, entry in details.items():
            lines.extend(
                _detail_lines(key, entry) if isinstance(entry, dict) else [f"  ✦ {key}: {entry}"]
            )
    if data.get("removed") and data.get("artifact_id"):
        purged_note = t(" (file reclaimed)", "（已回收文件）") if data.get("purged") else ""
        sess_lbl = data.get("session_id")
        art_lbl = data.get("artifact_id")
        lines.append(
            t(
                f"✓ Removed artifact {art_lbl} from session {sess_lbl}{purged_note}",
                f"✓ 已从会话 {sess_lbl} 移除产物 {art_lbl}{purged_note}",
            )
        )
    manual = data.get("manual")
    if isinstance(manual, str) and manual:
        lines.append(manual)
    turns = _rows(data, "turns")
    if turns:
        produced = _turn_artifacts(data)
        lines.append(t(f"Turns: {len(turns)}", f"轮次 {len(turns)}"))
        for turn in turns[:_MAX_ROWS]:
            line = f"  {turn.get('id')} · {turn.get('operation')} · {turn.get('creation_state')}"
            produced_ids = produced.get(str(turn.get("id")))
            if produced_ids:
                line += f" · {', '.join(produced_ids)}"
            lines.append(line)
            if turn.get("creation_state") == "unknown":
                lines.append(_unknown_line(turn))
    artifacts = _rows(data, "artifacts")
    for artifact in artifacts[:_MAX_ROWS]:
        if artifact.get("path"):
            # Paths are never truncated: terminal soft-wrap keeps them copyable in full.
            lines.append(t("File: ", "文件：") + artifact["path"])
    summary = data.get("summary") or {}
    if summary:
        lines.append(json.dumps(summary, ensure_ascii=False))
    if not lines:
        payload = json.dumps(data, ensure_ascii=False)
        lines.append(payload)
    return lines


def _error_lines(value: dict[str, Any]) -> list[str]:
    error = value.get("error") or {}
    message = error.get("message") or t("The command did not complete.", "命令未成功完成。")
    lines = [t(f"Failed: {message}", f"失败：{message}")]
    for action in error.get("next_actions") or []:
        command = action.get("command") if isinstance(action, dict) else None
        if command:
            lines.append(t(f"Next: {command}", f"下一步：{command}"))
    status = value.get("status", "unknown")
    data = value.get("data")
    if isinstance(data, dict):
        # A conflict still carries what was skipped or refused.
        lines.extend(_skill_result_lines(data))
    return lines + [t(f"status: {status}", f"状态：{status}")]


def _pending_creation(value: dict[str, Any]) -> bool:
    plan = (value.get("data") or {}).get("plan")
    return (
        value.get("status") == "approval_required"
        and isinstance(plan, dict)
        and plan.get("operation") in ("generate", "edit")
        and bool(plan.get("plan_digest"))
    )


def _plain(value: dict[str, Any], width: int) -> list[str]:
    if not value.get("ok") and not _pending_creation(value):
        wrapped: list[str] = []
        for line in _error_lines(value):
            wrapped.extend(
                textwrap.wrap(line, width, break_long_words=False, break_on_hyphens=False)
                or [line[:width]]
            )
        return wrapped
    lines = _plain_lines(value)
    if _pending_creation(value):
        lines.insert(0, t("Pending approval", "待批准"))
    file_prefix = t("File: ", "文件：")
    wrapped = []
    for line in lines:
        if line.startswith(file_prefix) or len(line) <= width:
            wrapped.append(line)
            continue
        for piece in textwrap.wrap(
            line, width, subsequent_indent=" ", break_long_words=False, break_on_hyphens=False
        ):
            # A token wider than the terminal (ids, URLs) still has to fit.
            wrapped.append(piece if len(piece) <= width else piece[: width - 1] + "…")
    return wrapped


def _rich(value: dict[str, Any], console: Any) -> None:
    from rich.panel import Panel
    from rich.table import Table

    if not value.get("ok") and not _pending_creation(value):
        body = "\n".join(
            [
                f"[bold]{line}[/bold]" if index == 0 else f"[cyan]{line}[/cyan]"
                for index, line in enumerate(_error_lines(value)[:-1])
            ]
        )
        console.print(Panel(body, title=t("Failed", "失败"), border_style="red"))
        return
    data = value.get("data") or {}
    language = data.get("language")
    if isinstance(language, str):
        suffix = t(" (saved)", "（已保存）") if data.get("saved") else ""
        console.print(
            t(f"Language: [bold]{language}[/bold]", f"语言：[bold]{language}[/bold]") + suffix
        )
    plan = data.get("plan")
    if not isinstance(plan, dict):
        # `asset gc` / `cache purge` use the same key for the dry-run inventory digest.
        plan = {}
    if plan:
        lines = [
            f"[bold]{plan.get('id')}[/bold]",
            t(
                f"Operation {plan.get('operation')} · Model {plan.get('model')}",
                f"操作 {plan.get('operation')} · 模型 {plan.get('model')}",
            ),
            t(f"Digest {plan.get('plan_digest')}", f"摘要 {plan.get('plan_digest')}"),
        ]
        if plan.get("id") and plan.get("plan_digest"):
            lines.append(
                f"[cyan]imagen plan approve {plan['id']} --digest {plan['plan_digest']}[/cyan]"
            )
        lines.extend(_reference_lines(plan))
        title = t("Pending approval", "待批准") if _pending_creation(value) else t("Plan", "计划")
        console.print(Panel("\n".join(lines), title=title, border_style="blue"))
    job = data.get("job") or {}
    if job:
        style = _STATE_STYLE.get(str(job.get("state")), "white")
        console.print(
            Panel(
                f"[bold]{job.get('id')}[/bold]\n"
                + t("State ", "状态 ")
                + f"[{style}]{job.get('state')}[/{style}] · "
                + t(
                    f"remote {job.get('remote_state')} · local {job.get('local_save_state')}",
                    f"远端 {job.get('remote_state')} · 本地 {job.get('local_save_state')}",
                ),
                title=t("Job", "任务"),
                border_style=style,
            )
        )
        cost = job.get("cost") or {}
        amount = cost.get("actual") if cost.get("actual") is not None else cost.get("estimate")
        unknown_cost = t("Cost: unknown (not treated as free)", "费用：未知（不视为免费）")
        console.print(
            f"[yellow]{unknown_cost}[/yellow]"
            if amount is None
            else t(
                f"Cost: [bold]{amount}[/bold] {cost.get('currency') or ''}",
                f"费用：[bold]{amount}[/bold] {cost.get('currency') or ''}",
            )
        )
    profile = data.get("profile") or {}
    if profile and profile.get("id"):
        console.print(
            Panel(
                f"[bold]{profile.get('id')}[/bold] · "
                f"{profile.get('provider')}/{profile.get('family')}\n"
                f"{profile.get('model_default')} · revision {profile.get('revision')}",
                title="Profile",
                border_style="green",
            )
        )
    imported = _import_line(data)
    if imported:
        console.print(imported)
    session = data.get("session")
    if not isinstance(session, dict):
        session = {}
    if session and session.get("name"):
        intent = ""
        if session.get("intent"):
            intent = f"\n{t('Intent', '意图')}: {session.get('intent')}"
        console.print(
            Panel(
                f"[bold]{session.get('name')}[/bold] · version {session.get('version')}\n"
                f"{session.get('id')}{intent}",
                title=t("Session", "会话"),
                border_style="green",
            )
        )
    sessions = _rows(data, "sessions")
    if sessions:
        table = Table(title=t("Sessions", "会话"), header_style="bold")
        for column in (t("Name", "名称"), t("Version", "版本"), "ID"):
            table.add_column(column, overflow="fold")
        for row in sessions[:_MAX_ROWS]:
            table.add_row(str(row.get("name")), str(row.get("version")), str(row.get("id")))
        console.print(table)
    profiles = _rows(data, "profiles")
    if profiles:
        table = Table(title="Providers", header_style="bold")
        for column in ("ID", "Provider", "Family", t("Model", "模型"), "Revision"):
            table.add_column(column, overflow="fold")
        for row in profiles[:_MAX_ROWS]:
            table.add_row(
                str(row.get("id")),
                str(row.get("provider")),
                str(row.get("family")),
                str(row.get("model_default")),
                str(row.get("revision")),
            )
        console.print(table)
    models = _rows(data, "models") or _rows(data, "provider_models")
    if models:
        table = Table(title=t("Models", "模型"), header_style="bold")
        for column in (t("Model", "模型"), t("Scale", "倍率"), t("Evidence/License", "证据/许可")):
            table.add_column(column, overflow="fold")
        for row in models[:_MAX_ROWS]:
            table.add_row(
                str(row.get("model_id") or row.get("model")),
                f"x{row['scale']}" if row.get("scale") else "-",
                str(row.get("evidence") or row.get("license") or ""),
            )
        console.print(table)
    skills = _rows(data, "skills")
    if skills:
        table = Table(title=t("Agent skills", "Agent skill"), header_style="bold")
        for column in (
            t("Skill", "名称"),
            t("Version", "版本"),
            t("Installed", "已安装"),
            t("Update", "更新"),
        ):
            table.add_column(column, overflow="fold")
        for row in skills[:_MAX_ROWS]:
            installed = row.get("installed") or {}
            where = _skill_locations(installed)
            stale = row.get("update_available") or {}
            stale_any = any(
                value is True or (isinstance(value, dict) and any(value.values()))
                for value in stale.values()
            )
            table.add_row(
                str(row.get("name")),
                str(row.get("version")),
                where,
                t("yes", "是") if stale_any else t("no", "否"),
            )
        console.print(table)
    skill_results = _skill_result_lines(data)
    for line in skill_results:
        console.print(line)
    detail_results = _detail_result_lines(data)
    for line in detail_results:
        console.print(line)
    if data.get("installed") and data.get("latest"):
        state = (
            t("update available", "有可用更新")
            if data.get("update_available")
            else t("up to date", "已是最新")
        )
        console.print(
            f"imagen {data['installed']} · latest {data['latest']} · {state}",
            style="yellow" if data.get("update_available") else "green",
        )
        if data.get("upgraded"):
            console.print(t("upgraded with ", "已通过 ") + str(data.get("method", "")) + " ✓")
    entries = _rows(data, "entries")
    if entries:
        console.print(
            t(
                f"Reclaimable [bold]{len(entries)}[/bold] items, "
                f"[bold]{data.get('planned_bytes', 0)}[/bold] bytes in total",
                f"可回收 [bold]{len(entries)}[/bold] 项，共 "
                f"[bold]{data.get('planned_bytes', 0)}[/bold] 字节",
            )
        )
        table = Table(header_style="bold")
        for column in (t("Kind", "类型"), t("Entry", "条目"), t("Bytes", "字节")):
            table.add_column(column, overflow="fold")
        for entry in entries[:_MAX_ROWS]:
            table.add_row(str(entry.get("kind")), str(entry.get("id")), str(entry.get("bytes")))
        console.print(table)
    parameters = _schema_rows(data)
    if parameters:
        table = Table(title=t("Parameters", "参数"), header_style="bold")
        for column in (t("Name", "名称"), t("Type", "类型"), t("Detail", "说明")):
            table.add_column(column, overflow="fold")
        for name, kind, detail in parameters:
            table.add_row(name, kind, detail)
        console.print(table)
    commands = _rows(data, "commands")
    if commands:
        table = Table(title=t("Commands", "命令"), header_style="bold")
        for column in (t("Command", "命令"), t("State", "状态"), t("Summary", "说明")):
            table.add_column(column, overflow="fold")
        for row in commands:
            table.add_row(
                str(row.get("name")),
                t("available", "可用") if row.get("available") else t("not delivered", "未交付"),
                str(row.get("summary")),
            )
        console.print(table)
    operations = data.get("operations")
    details = data.get("details")
    if isinstance(operations, list) and operations and not details:
        console.print(
            Panel(
                ("、" if is_chinese() else ", ").join(str(item) for item in operations),
                title=t("Operations", "操作"),
            )
        )
    if isinstance(details, dict) and details:
        from rich.text import Text

        detail_body: list[str] = []
        for key, entry in details.items():
            detail_body.extend(
                _detail_lines(key, entry) if isinstance(entry, dict) else [f"  ✦ {key}: {entry}"]
            )
        console.print(
            Panel(Text("\n".join(detail_body)), title=t("Catalog and rationale", "知识库与原理"))
        )
    manual = data.get("manual")
    if isinstance(manual, str) and manual:
        console.print(Panel(manual, title=t("Calling rules", "调用规则")))
    turns = _rows(data, "turns")
    if turns:
        produced = _turn_artifacts(data)
        table = Table(title=t("Turns", "轮次"), header_style="bold")
        for column in ("ID", t("Operation", "操作"), t("State", "状态")):
            table.add_column(column, overflow="fold")
        for turn in turns[:_MAX_ROWS]:
            table.add_row(
                str(turn.get("id")),
                str(turn.get("operation")),
                str(turn.get("creation_state")),
            )
        console.print(table)
        for turn in turns[:_MAX_ROWS]:
            produced_ids = produced.get(str(turn.get("id")))
            if produced_ids:
                console.print(f"{turn.get('id')} → {', '.join(produced_ids)}")
            if turn.get("creation_state") == "unknown":
                console.print(_unknown_line(turn).strip(), style="yellow")
    artifacts = [item for item in _rows(data, "artifacts") if item.get("path")]
    if artifacts:
        table = Table(title=t("Artifacts", "产物"), header_style="bold")
        table.add_column("#" if not is_chinese() else "序号", justify="right")
        table.add_column(t("File", "文件"), overflow="fold")
        for index, artifact in enumerate(artifacts, start=1):
            table.add_row(str(index), str(artifact["path"]))
        console.print(table)
    if not any(
        (
            language,
            plan,
            job,
            profile,
            session,
            sessions,
            profiles,
            models,
            entries,
            commands,
            operations,
            turns,
            artifacts,
            parameters,
            details,
            skills,
            skill_results,
            detail_results,
        )
    ):
        console.print(json.dumps(data, ensure_ascii=False))


def _export_size(item: dict[str, Any]) -> str:
    change = -item["saved_percent"]
    return f"{item['input_bytes']} → {item['bytes']} B ({change:+.2f}%)"


def _text_summary(value: dict[str, Any]) -> str | None:
    """Summaries that are plain text by design; None means use the panel layout."""
    data = value.get("data") or {}
    report = data.get("report")
    if "pipeline_sha256" in data and "items" in data:
        counts = [f"{key}: {data[key]}" for key in ("total", "succeeded", "skipped", "failed")]
        return "\n".join(
            [
                " · ".join(counts),
                str(data["to"]),
                *[
                    f"{item['status']} · {item['source']} · {item.get('error') or item.get('path')}"
                    for item in data["items"]
                ],
            ]
        )
    if isinstance(report, dict) and isinstance(report.get("synthid"), dict) and "gemini" in report:
        observation = report["synthid"].get("observation", "unchecked")
        label = {
            "unchecked": t("Not checked", "未核验"),
            "detected": t("Detected (manual)", "检出（人工记录）"),
            "not_detected": t("Not detected (manual)", "未检出（人工记录）"),
            "inconclusive": t("Inconclusive (manual)", "不确定（人工记录）"),
        }.get(str(observation), t("Unknown", "未知"))
        return "\n".join(
            [
                f"SynthID · {label}",
                f"{report['format']} · {report['bytes']} B",
                f"SHA-256: {report['sha256']}",
                t(
                    "Local file facts only. No upload or automatic detection.",
                    "仅检查本机文件信息，未上传、未自动检测。",
                ),
                t("Verify in Gemini: ", "在 Gemini 中核验：") + report["gemini"]["source_url"],
            ]
        )
    if data.get("mode") == "directory" and "items" in data and "succeeded" in data:
        lines = [
            t(
                f"Exported: {data['succeeded']} · Failed: {data['failed']}",
                f"导出成功：{data['succeeded']} · 失败：{data['failed']}",
            )
        ]
        for row in data["items"]:
            if row["ok"]:
                lines.append(f"{row['source']} → {row['path']} · {_export_size(row)}")
            else:
                lines.append(f"{row['source']}: {row['error']}")
        return "\n".join(lines)
    if data.get("mode") == "file" and {"format", "width", "height", "bytes", "path"} <= data.keys():
        size = _export_size(data) if "saved_percent" in data else f"{data['bytes']} B"
        info = f"{data['format']} · {data['width']}×{data['height']} · {size}"
        if data.get("quality") is not None:
            info += t(" · quality ", " · 质量 ") + str(data["quality"])
        return t("File: ", "文件：") + str(data["path"]) + "\n" + info
    if value.get("ok") and len(data) == 1 and isinstance(data.get("version"), str):
        return f"imagen {data['version']}"
    if value.get("ok") and data.get("presets") and not data.get("details"):
        from imagen_cli.application.operator_catalog import browse_entries

        lines = [
            t(
                "Postprocessing catalog (experimental; call identifiers remain compatible)",
                "后处理目录（实验性 experimental；调用标识保留兼容）",
            )
        ]
        entries = browse_entries()
        from imagen_cli.application.operator_catalog import featured

        for group in dict.fromkeys(entry["group"] for entry in entries):
            lines.append(f"\n{group}" + t(" · Featured", " · 精选"))
            for entry in entries:
                if entry["group"] == group and featured(entry["key"]):
                    lines.append(f'  --preset "{entry["name"]}"')
            other = [e["name"] for e in entries if e["group"] == group and not featured(e["key"])]
            lines.append(t("  More: ", "  更多：") + " · ".join(other))
        lines.append(t("\nOperations (--op):", "\n底层算子（--op）："))
        shown = {entry["key"] for entry in entries}
        from imagen_cli.application.processing_labels import method_label

        for op in data.get("operations", []):
            if op not in shown:
                label = method_label(op, "")
                lines.append(f"  {op}  {label}" if " | " in label else f"  {op}")
        lines.append(
            t(
                "\nInspect one: imagen ops --op NAME"
                "  ·  apply: imagen transform ART --op 'NAME:key=value'",
                "\n查看参数：imagen ops --op 名称"
                "  ·  应用：imagen transform ART --op '名称:参数=值'",
            )
        )
        return "\n".join(lines)
    return None


def render(value: dict[str, Any], *, columns: int | None = None, color: bool = False) -> str:
    summary = _text_summary(value)
    if summary is not None:
        return summary
    width = _columns(columns)
    if not color:
        return "\n".join(_plain(value, width)).rstrip("\n")
    from rich.console import Console

    buffer = io.StringIO()
    _rich(
        value,
        Console(
            file=buffer, width=width, force_terminal=True, color_system="standard", highlight=False
        ),
    )
    return buffer.getvalue().rstrip("\n")


def write(value: dict[str, Any], stream: Any, *, columns: int | None = None) -> None:
    """Emit the human summary to a stream.

    Styling and width come from Rich reading the stream itself, which is what
    Windows consoles need; a pipe, ``NO_COLOR`` or a dumb terminal still gets
    the plain layout.
    """
    summary = _text_summary(value)
    if summary is not None:
        stream.write(summary + "\n")
        stream.flush()
        return
    from rich.console import Console

    console = Console(file=stream, width=columns, highlight=False)
    if console.is_terminal and not console.no_color:
        _rich(value, console)
        return
    stream.write("\n".join(_plain(value, _columns(columns))) + "\n")
    stream.flush()
