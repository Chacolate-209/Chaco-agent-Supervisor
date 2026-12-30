from __future__ import annotations

"""Project-scoped read-only consultation and multi-CLI capability bidding.

Each supervisor project owns exactly one durable consultation thread per CLI.
Execution threads remain separate, so advice history never leaks into work.
"""

import copy
import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextvars import copy_context
import shutil
import threading
import uuid
from pathlib import Path
from typing import Any, Dict, List

from .agent_threads import MAX_CONCURRENT_CLI_PER_PROVIDER, conversation_agent_store
from .cli_events import cli_run_event_store
from .cli_install import detect_cli_installs
from .external import DEFAULT_PROVIDER_ORDER, normalize_provider_name, run_local_external
from .providers import LOCAL_CLI_PROVIDERS
from .local_provider_session import resolve_provider_session_strategy
from .native_session import provider_session_creation_guard
from .provider_skills import build_provider_skill_profiles
from .token_usage import token_usage_manager
from server.app.core_tool.core.chaco_workspace import system_root, system_skills_root


CONSULTATION_PROVIDERS = tuple(LOCAL_CLI_PROVIDERS)
COMPLEXITY_SIGNALS = {
    "cross_module",
    "architecture_tradeoff",
    "security_or_data_risk",
    "migration",
    "performance_tradeoff",
    "uncertain_executor",
}
CONSULT_KINDS = {"advice", "capability_map", "capability", "bid"}
AFTER_CONSULT_ACTIONS = {"answer_only", "prepare_execution"}

CONSULTANT_SKILL_ID = "chaco-capability-consultant"
MAX_CONSULTATION_OUTPUT_CHARS = 1600
MAX_BID_OUTPUT_CHARS = 1600
MAX_BID_TOTAL_CHARS = 6500
_CONSULTATION_LOCKS: Dict[str, threading.Lock] = {}
_CONSULTATION_LOCKS_GUARD = threading.Lock()


def _consultation_lock(provider: str) -> threading.Lock:
    key = str(provider or "").strip().lower() or "default"
    with _CONSULTATION_LOCKS_GUARD:
        lock = _CONSULTATION_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _CONSULTATION_LOCKS[key] = lock
        return lock


def _text_list(value: Any, *, limit: int = 12) -> List[str]:
    if isinstance(value, str):
        value = [part.strip() for part in value.replace("，", ",").split(",")]
    if not isinstance(value, (list, tuple, set)):
        return []
    rows: List[str] = []
    seen: set[str] = set()
    for item in value:
        text = str(item or "").strip()
        key = text.lower()
        if not text or key in seen:
            continue
        seen.add(key)
        rows.append(text)
        if len(rows) >= limit:
            break
    return rows


def _consultation_config(
    provider: str,
    raw_config: Dict[str, Any],
    *,
    ephemeral: bool = False,
) -> Dict[str, Any]:
    config = copy.deepcopy(raw_config if isinstance(raw_config, dict) else {})
    config["enabled"] = True
    try:
        timeout_sec = int(config.get("timeoutSec") or 300)
    except (TypeError, ValueError):
        timeout_sec = 300
    config["timeoutSec"] = min(max(60, timeout_sec), 600)
    config["unattendedMode"] = "safe"
    config["consultationMode"] = True
    # Project consultation is durable by default. Audit also passes False
    # explicitly because it owns a separate fixed read-only session.
    config["ephemeralSession"] = bool(ephemeral)
    if ephemeral:
        config["sessionStrategy"] = "stateless"
    if provider == "codex":
        ephemeral_flag = "--ephemeral " if ephemeral else ""
        config["commandTemplate"] = (
            f"codex exec --skip-git-repo-check {ephemeral_flag}--json --sandbox read-only "
            "--add-dir {WORKSPACE_DIR} --add-dir {THREAD_DIR} {PROMPT_STDIN}"
        )
        if not ephemeral:
            # Resumed turns must stay read-only and must not require the
            # isolated assets directory to be a git repository.  The provider
            # default resume template carries neither flag.
            config["resumeCommandTemplate"] = (
                "codex exec --skip-git-repo-check --json --sandbox read-only "
                "resume {SESSION_ID} - {PROMPT_STDIN}"
            )
    elif provider == "claude":
        ephemeral_flag = "--no-session-persistence " if ephemeral else ""
        config["commandTemplate"] = (
            f"claude -p {{PROMPT_STDIN}} {ephemeral_flag}--output-format stream-json --verbose "
            "--permission-mode plan --permission-prompts none --restricted "
            "--add-dir {WORKSPACE_DIR} --add-dir {THREAD_DIR}"
        )
        config["resumeCommandTemplate"] = (
            "claude -r {SESSION_ID} -p {PROMPT_STDIN} --output-format stream-json --verbose "
            "--permission-mode plan --permission-prompts none --restricted "
            "--add-dir {WORKSPACE_DIR} --add-dir {THREAD_DIR}"
        )
        config["restrictedMode"] = True
        config["unattendedAllowedTools"] = ["Read", "Glob", "Grep"]
    elif provider == "deepseek_harness":
        config["permissionMode"] = "read-only"
    elif provider == "antigravity":
        config["allowFullAutoPermissions"] = False
    return config


def _configured_binary_available(config: Dict[str, Any]) -> bool:
    candidate = str(config.get("binaryPath") or "").strip()
    if not candidate:
        return False
    try:
        return Path(candidate).expanduser().is_file()
    except OSError:
        return False


def _select_consultant_provider(
    *,
    task: str = "",
    request: Dict[str, Any],
    context: Dict[str, Any],
    providers: Dict[str, Any],
    installs: Dict[str, Any],
) -> str:
    configured = normalize_provider_name(
        request.get("consultant_provider")
        or context.get("consultant_provider")
        or ""
    )
    ranked: List[str] = []
    if not configured:
        # No explicit pick: use the same capability ranking the scheduler uses
        # for auto dispatch instead of always taking the first provider.
        try:
            from server.app.core_tool.capability_registry import capability_registry_service

            from .local_selection import resolve_local_provider_order

            brief = capability_registry_service.selection_brief(
                kinds=["cli_agent"],
                include_draft=False,
                max_items=20,
            )
            items = brief.get("items") if isinstance(brief, dict) else []
            order, _meta = resolve_local_provider_order(
                task_text=str(task or ""),
                providers=providers,
                brief_items=items,
            )
            ranked = [normalize_provider_name(name) for name in order]
        except Exception:
            ranked = []
    candidates = [configured, *ranked, *DEFAULT_PROVIDER_ORDER, *providers.keys()]
    seen: set[str] = set()
    for provider in candidates:
        provider = normalize_provider_name(provider)
        if not provider or provider in seen or provider not in CONSULTATION_PROVIDERS:
            continue
        if provider not in providers:
            continue
        seen.add(provider)
        cfg = providers.get(provider) if isinstance(providers.get(provider), dict) else {}
        install = installs.get(provider) if isinstance(installs.get(provider), dict) else {}
        if cfg.get("enabled") is False:
            continue
        if bool(install.get("binary_available")) or _configured_binary_available(cfg):
            return provider
    return ""


def _atomic_json(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def _prepare_consultant_assets(
    *,
    workspace: Path,
    providers: Dict[str, Any],
    installs: Dict[str, Any],
    allowed_workers: List[str],
    source_conversation_id: str,
    task_text: str = "",
) -> tuple[Path, Path]:
    source = Path(__file__).resolve().parent / "skills" / CONSULTANT_SKILL_ID / "SKILL.md"
    if not source.is_file():
        raise FileNotFoundError(f"consultant skill is missing: {source}")
    skill_path = system_skills_root(workspace, create=True) / CONSULTANT_SKILL_ID / "SKILL.md"
    skill_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, skill_path)

    rows: List[Dict[str, Any]] = []
    try:
        from server.app.core_tool.capability_registry import capability_registry_service
    except Exception:
        capability_registry_service = None
    active_rows = conversation_agent_store.list_scheduled_agents(
        source_conversation_id,
        include_internal=True,
    )
    for provider in CONSULTATION_PROVIDERS:
        if provider not in providers:
            continue
        cfg = providers.get(provider) if isinstance(providers.get(provider), dict) else {}
        install = installs.get(provider) if isinstance(installs.get(provider), dict) else {}
        try:
            profile = (
                capability_registry_service.get_entry(f"cli.{provider}.local")
                if capability_registry_service is not None
                else None
            ) or {}
        except Exception:
            profile = {}
        running_count = sum(
            1
            for item in active_rows
            if str(item.get("kind") or "").strip().lower() == "cli"
            and str(item.get("provider_name") or "").strip().lower() == provider
            and str(item.get("status") or "").strip().lower() == "running"
        )
        rows.append(
            {
                "provider": provider,
                "enabled": cfg.get("enabled") is not False,
                "installed": bool(install.get("detected")),
                "binary_available": bool(install.get("binary_available") or _configured_binary_available(cfg)),
                "model": str(cfg.get("model") or cfg.get("modelName") or ""),
                "role_tags": _text_list(cfg.get("roleTags"), limit=6),
                "suitable_for": str(profile.get("suitable_for") or "").strip()[:500],
                "not_suitable_for": str(profile.get("not_suitable_for") or "").strip()[:300],
                "profile_status": str(profile.get("draft_status") or "missing"),
                "capabilities": [
                    {
                        "name": str(item.get("name") or item.get("id") or "").strip()[:120],
                        "description": str(item.get("description") or "").strip()[:200],
                    }
                    for item in (profile.get("capabilities") or [])
                    if isinstance(item, dict)
                    and item.get("enabled") is not False
                    and str(item.get("description") or "").strip()
                ][:8],
                "session_strategy": str(cfg.get("sessionStrategy") or ""),
                "running_in_source_conversation": running_count,
                "concurrency_available": max(
                    0,
                    MAX_CONCURRENT_CLI_PER_PROVIDER - running_count,
                ),
                "skills": build_provider_skill_profiles(provider, cfg),
                "recent_special_abilities": _recent_special_abilities(provider, task_text),
            }
        )
    catalog_path = system_root(workspace, create=True) / "CAPABILITIES.json"
    _atomic_json(
        catalog_path,
        {
            "schema_version": 1,
            "purpose": "Dynamic local CLI and Skill capability catalog for the shared consultant",
            "allowed_worker_scope": allowed_workers,
            "max_concurrent_per_provider_per_conversation": MAX_CONCURRENT_CLI_PER_PROVIDER,
            "providers": rows,
        },
    )
    return skill_path, catalog_path


def _recent_special_abilities(provider: str, task_text: str = "") -> List[str]:
    try:
        from .special_ability_cache import short_labels

        return short_labels(provider, task_text, limit=8)
    except Exception:
        return []


def _capability_instruction() -> str:
    return (
        "在简短答复后另起一行，只写本任务相关的专用"
        "插件/工具能力（例如电脑控制、图像生成、3D 绘制）；没有就写 []。\n"
        "不要写读写文件、运行命令、网页搜索这类所有 CLI 都有的通用能力。\n"
        "每条用「工具名：不超过 30 字的说明」，最多 5 条。最后一行必须是可解析的 JSON：\n"
        'SPECIAL_ABILITIES: ["电脑控制：操作桌面应用", "图像生成：生成配图"]'
    )


def _consultation_prompt(
    *,
    task: str,
    package: Dict[str, Any],
    consult_kind: str,
    source_conversation_id: str,
    skill_path: Path,
    catalog_path: Path,
    current_context_guardrails: List[str] | None = None,
) -> str:
    title = str(package.get("title") or package.get("user_goal") or "").strip()
    kind_text = (
        "针对本任务说明你能做什么、有哪些特殊能力"
        if consult_kind == "capability"
        else "为当前任务做能力与分工判断"
        if consult_kind == "capability_map"
        else "给出只读咨询建议"
    )
    capability_block = [_capability_instruction()] if consult_kind == "capability" else []
    context_lines: List[str] = []
    for label, key in (
        ("成果目标", "user_goal"),
        ("任务范围", "functional_scope"),
        ("背景", "background"),
        ("要求", "requirements"),
        ("材料", "materials"),
        ("预期结果", "deliverables"),
        ("验收方式", "success_criteria"),
        ("约束", "constraints"),
        ("尚未明确", "open_questions"),
    ):
        value = package.get(key)
        if isinstance(value, list):
            values = []
            for item in value:
                if isinstance(item, dict):
                    text = " / ".join(
                        str(item.get(field) or "").strip()
                        for field in ("path", "summary")
                        if str(item.get(field) or "").strip()
                    )
                else:
                    text = str(item or "").strip()
                if text:
                    values.append(text)
            if values:
                context_lines.append(f"- {label}：" + "；".join(values[:8]))
        elif isinstance(value, str) and value.strip():
            context_lines.append(f"- {label}：{value.strip()}")
    if consult_kind == "bid":
        return "\n".join(
            [
                "你是 Chaco 多 CLI 咨询中的参与 CLI，不是执行器，也不是最终决策者。",
                f"必须遵循咨询 Skill：{skill_path}",
                f"读取最新能力目录：{catalog_path}",
                f"本次类型：方案/分工咨询",
                f"任务摘要：{title}" if title else "任务摘要：未提供额外任务包",
                *(["当前任务简报：", *context_lines] if context_lines else []),
                "",
                "本次可能是方案比较（大家一起出主意），也可能是主管在确认你是否能接这个任务"
                "（例如某个 CLI 配了对应插件/Skill）。两种情况都重点写：你会怎么做、"
                "适合承担哪部分、需要什么输入。",
                "直接说明建议、能接哪部分和缺什么，最多约 600 字。",
                *capability_block,
                "如果任务信息不足，只列出会改变方案的关键问题，不要自行补全。",
                "",
                "本次任务：",
                str(task or "").strip(),
            ]
        ).strip()
    return "\n".join(
        [
            "你是 Chaco 当前项目的能力咨询智能体。",
            f"必须遵循咨询 Skill：{skill_path}",
            f"读取最新能力目录：{catalog_path}",
            f"当前项目会话：{source_conversation_id}",
            f"本次类型：{kind_text}",
            f"任务摘要：{title}" if title else "任务摘要：未提供额外任务包",
            *(["当前任务简报：", *context_lines] if context_lines else []),
            *(
                [
                    "当前项目已确认的约束与护栏（仅用于本项目建议，低于本轮明确要求）：",
                    *[f"- {item[:500]}" for item in (current_context_guardrails or [])[:8]],
                ]
                if current_context_guardrails
                else []
            ),
            "",
            "本次问题：",
            str(task or "").strip(),
            "",
            "直接回答问题，只补充会影响决策的依据或输入，最多约 600 字。",
            *capability_block,
        ]
    ).strip()


def _normalize_opinion(provider: str, raw: Dict[str, Any]) -> Dict[str, Any]:
    result = raw.get("result") if isinstance(raw.get("result"), dict) else {}
    content = str(raw.get("message") or "").strip()
    if not content:
        parsed = result.get("parsed_json") if isinstance(result.get("parsed_json"), dict) else {}
        content = str(parsed.get("text") or parsed.get("message") or "").strip()
    return {
        "provider": provider,
        "success": bool(raw.get("success")),
        "content": content[:MAX_CONSULTATION_OUTPUT_CHARS],
    }


def _normalize_ability_item(value: Any) -> str:
    if isinstance(value, dict):
        name = str(value.get("name") or value.get("ability") or "").strip()
        note = str(value.get("note") or value.get("description") or "").strip()
        if name and note:
            return f"{name}：{note}"
        return name or note
    return str(value or "").strip()


def _extract_special_abilities(content: str) -> List[str]:
    """Read the optional capability-consult key, falling back to a section."""
    text = str(content or "")
    marker_at = text.upper().find("SPECIAL_ABILITIES")
    if marker_at >= 0:
        array_at = text.find("[", marker_at)
        if array_at >= 0:
            try:
                value, _ = json.JSONDecoder().raw_decode(text[array_at:])
            except (TypeError, ValueError):
                value = None
            if isinstance(value, list):
                abilities = [
                    _normalize_ability_item(item)
                    for item in value
                ]
                return _dedupe_abilities(abilities)

    section = re.search(
        r"#{1,6}\s*特殊能力[^\n]*\n(.*?)(?=\n#{1,6}\s|\Z)",
        text,
        re.DOTALL,
    )
    if section:
        rows = []
        for line in section.group(1).splitlines():
            cleaned = line.strip().lstrip("-*•").strip()
            if cleaned and cleaned not in {"无", "没有"}:
                rows.append(cleaned)
        return _dedupe_abilities(rows)
    return []


def _dedupe_abilities(values: List[Any]) -> List[str]:
    result: List[str] = []
    seen: set[str] = set()
    for value in values:
        text = _normalize_ability_item(value).strip()
        if not text or text in {"无", "没有"}:
            continue
        key = text.split("：", 1)[0].split(":", 1)[0].strip().lower()
        if not key or key in seen:
            continue
        seen.add(key)
        result.append(text[:160])
        if len(result) >= 6:
            break
    return result


def _invalid_session_reason(raw: Dict[str, Any]) -> str:
    payload = raw.get("result") if isinstance(raw.get("result"), dict) else {}
    text = "\n".join(
        str(value or "")
        for value in (raw.get("message"), payload.get("stdout"), payload.get("stderr"))
    ).lower()
    for marker in (
        "session not found",
        "session does not exist",
        "unknown session",
        "invalid session id",
        "conversation not found",
        "no conversation found",
    ):
        if marker in text:
            return marker
    return ""


def _select_bid_candidates(
    *,
    request: Dict[str, Any],
    providers: Dict[str, Any],
    installs: Dict[str, Any],
) -> List[str]:
    candidates: List[str] = []
    # The global scheduler allow-list is already represented by ``providers``.
    # Do not accept a second participant list in the model protocol.
    for raw in [*DEFAULT_PROVIDER_ORDER, *providers.keys()]:
        provider = normalize_provider_name(raw)
        if not provider or provider in candidates or provider not in CONSULTATION_PROVIDERS:
            continue
        if provider not in providers:
            continue
        cfg = providers.get(provider) if isinstance(providers.get(provider), dict) else {}
        install = installs.get(provider) if isinstance(installs.get(provider), dict) else {}
        if cfg.get("enabled") is False:
            continue
        if not (bool(install.get("binary_available")) or _configured_binary_available(cfg)):
            continue
        candidates.append(provider)
        if len(candidates) >= 4:
            break
    return candidates


def _parse_bid(provider: str, raw: Dict[str, Any]) -> Dict[str, Any]:
    """Keep the CLI's short structured text as-is.

    The consultation contract is plain text on purpose.  Guessing JSON out of a
    prose answer produced empty fields and made the two protocols disagree, so
    the answer is passed through verbatim (only length-bounded).
    """
    opinion = _normalize_opinion(provider, raw)
    content = str(opinion.get("content") or "").strip()
    return {
        "provider": provider,
        "success": bool(opinion.get("success")),
        "approach": content[:MAX_BID_OUTPUT_CHARS],
        "content": content[:MAX_BID_OUTPUT_CHARS],
        "special_abilities": _extract_special_abilities(content),
    }


def run_bidding(
    *,
    task: str,
    request: Dict[str, Any],
    context: Dict[str, Any],
    providers: Dict[str, Any],
    confirmed_task_package: Dict[str, Any] | None = None,
    current_context_guardrails: List[str] | None = None,
    consult_kind: str = "",
) -> Dict[str, Any]:
    """Send one question to at most four allowed CLIs and collect compact opinions."""
    mode = str(consult_kind or request.get("consult_kind") or "bid").strip().lower()
    if mode not in {"bid", "capability"}:
        mode = "bid"
    installs = detect_cli_installs()
    candidates = _select_bid_candidates(request=request, providers=providers, installs=installs)
    if not candidates:
        return {
            "success": False,
            "message": "群发咨询未启动：调度名单中没有可用的本地 CLI。",
            "steps": [],
            "source": "delegate_agent.bidding",
            "result": {
                "operation": "consult",
                "consult_kind": mode,
                "bids": [],
                "session_policy": "project_provider_persistent_consultation",
            },
        }
    bids: List[Dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=len(candidates), thread_name_prefix="chaco-bid") as pool:
        future_map = {
            pool.submit(
                copy_context().run,
                run_consultation,
                task=str(task or "").strip(),
                request={
                    "operation": "consult",
                    "consult_kind": mode,
                    "consultant_provider": provider,
                },
                context={**dict(context or {}), "consultant_provider": provider},
                providers=providers,
                confirmed_task_package=confirmed_task_package,
                current_context_guardrails=current_context_guardrails,
            ): provider
            for provider in candidates
        }
        for future in as_completed(future_map):
            provider = future_map[future]
            try:
                raw = future.result()
            except Exception as exc:
                raw = {"success": False, "message": f"{provider} 投标失败：{exc}", "result": {}}
            bids.append(_parse_bid(provider, raw))
    bids.sort(key=lambda item: (bool(item.get("success")), item.get("provider") or ""), reverse=True)
    summaries = []
    for bid in bids:
        marker = "成功" if bid.get("success") else "失败"
        answer = str(bid.get("content") or bid.get("approach") or "未返回内容").strip()
        summaries.append(f"【{bid['provider']} · {marker}】\n{answer[:MAX_BID_OUTPUT_CHARS]}")
    message = "多方咨询结果：\n" + ("\n".join(summaries) if summaries else "无有效回复。")
    if len(message) > MAX_BID_TOTAL_CHARS:
        message = message[:MAX_BID_TOTAL_CHARS].rstrip() + "\n……（合并结果超长，已截断）"
    return {
        "success": any(item.get("success") for item in bids),
        "message": message,
        "steps": [],
        "source": "delegate_agent.bidding",
        "result": {
            "operation": "consult",
            "consult_kind": mode,
            "bids": bids,
            "candidates": candidates,
            "session_policy": "project_provider_persistent_consultation",
        },
    }


def run_consultation(
    *,
    task: str,
    request: Dict[str, Any],
    context: Dict[str, Any],
    providers: Dict[str, Any],
    confirmed_task_package: Dict[str, Any] | None = None,
    current_context_guardrails: List[str] | None = None,
) -> Dict[str, Any]:
    """Reuse the one read-only consultation thread for this project and CLI."""
    requested_kind = str(request.get("consult_kind") or "advice").strip().lower()
    consult_kind = requested_kind if requested_kind in CONSULT_KINDS else "advice"

    source_conversation_id = str(
        context.get("conversation_id") or context.get("system_conversation_id") or "default"
    ).strip() or "default"
    installs = detect_cli_installs()
    provider = _select_consultant_provider(
        task=str(task or ""),
        request=request,
        context=context,
        providers=providers,
        installs=installs,
    )
    consultation_id = f"consult-{uuid.uuid4().hex[:12]}"
    consultation_conversation_id = source_conversation_id
    consultation_slot = f"consultant.{provider}"
    if not provider:
        return {
            "success": False,
            "message": "咨询未启动：调度名单中没有可用的本地 CLI。",
            "steps": [],
            "source": "delegate_agent.consultation",
            "result": {"operation": "consult", "session_policy": "project_provider_persistent_consultation"},
        }

    allowed_workers = [
        normalize_provider_name(name)
        for name, item in providers.items()
        if isinstance(item, dict) and item.get("enabled") is not False
    ]

    with _consultation_lock(f"{source_conversation_id}:{provider}"):
        thread, created = conversation_agent_store.get_or_create_thread(
            conversation_id=consultation_conversation_id,
            agent_slot_id=consultation_slot,
            kind="cli",
            provider_name=provider,
            display_name="能力咨询",
        )
        thread = conversation_agent_store.update_thread_metadata(
            consultation_conversation_id,
            consultation_slot,
            visibility="internal",
            instance_scope="project_consultation",
            logical_role="capability_consultant",
            provider_name=provider,
        ) or thread
        thread_dir = conversation_agent_store.agent_dir(
            consultation_conversation_id,
            consultation_slot,
        )
        # The consultation belongs to the project logically, but it never runs
        # in the user project directory. Its isolated assets directory prevents
        # a provider with weak read-only controls from touching execution files.
        conversation_agent_store.ensure_conversation_workspace(source_conversation_id)
        assets_workspace = thread_dir / "consultation_assets"
        assets_workspace.mkdir(parents=True, exist_ok=True)
        conversation_agent_store.update_workspace_dir(
            consultation_conversation_id,
            consultation_slot,
            str(assets_workspace),
        )
        skill_path, catalog_path = _prepare_consultant_assets(
            workspace=assets_workspace,
            providers=providers,
            installs=installs,
            allowed_workers=allowed_workers,
            source_conversation_id=source_conversation_id,
            task_text=str(task or ""),
        )
        prompt = _consultation_prompt(
            task=task,
            package=dict(confirmed_task_package or {}),
            consult_kind=consult_kind,
            source_conversation_id=source_conversation_id,
            skill_path=skill_path,
            catalog_path=catalog_path,
            current_context_guardrails=current_context_guardrails,
        )
        conversation_agent_store.append_message(
            conversation_id=consultation_conversation_id,
            agent_slot_id=consultation_slot,
            role="user",
            text=str(task or "").strip()[:4000],
            turn_id=consultation_id,
            source="consultation",
            metadata={
                "source_conversation_id": source_conversation_id,
                "consult_kind": consult_kind,
            },
        )

        config = _consultation_config(provider, dict(providers.get(provider) or {}), ephemeral=False)
        template_vars = config.get("templateVars") if isinstance(config.get("templateVars"), dict) else {}
        config["templateVars"] = {
            **template_vars,
            "THREAD_DIR": str(thread_dir),
            "WORKSPACE_DIR": str(assets_workspace),
            "NATIVE_SESSION_FILE": str(thread_dir / "native_session.json"),
        }
        strategy = resolve_provider_session_strategy(provider, config)
        native_session_id = str(thread.get("native_session_id") or "").strip()
        use_native_session = bool(native_session_id) and strategy == "native_resume"

        if strategy != "native_resume":
            history_rows = conversation_agent_store.list_messages(
                consultation_conversation_id,
                consultation_slot,
                limit=8,
            )[:-1]
            history_text = "\n".join(
                f"{str(item.get('role') or '')}: {str(item.get('text') or '')[:800]}"
                for item in history_rows
                if isinstance(item, dict) and str(item.get("text") or "").strip()
            )[-5000:]
            if history_text:
                prompt = f"项目内既往咨询摘要：\n{history_text}\n\n{prompt}"

        session_state = {
            "workspace_dir": str(assets_workspace),
            "thread_dir": str(thread_dir),
            "native_session_id": native_session_id if use_native_session else "",
            "thread_id": str(thread.get("thread_id") or ""),
            "conversation_id": consultation_conversation_id,
            "agent_slot_id": consultation_slot,
            "strategy": strategy,
            "provider_workdir": str(assets_workspace) if provider == "deepseek_harness" else "",
        }
        conversation_agent_store.update_thread_status(
            consultation_conversation_id,
            consultation_slot,
            "running",
        )
        cli_run_event_store.start(
            consultation_id, scope="intact_consult", provider=provider,
            metadata={"conversation_id": consultation_conversation_id, "agent_slot_id": consultation_slot},
        )
        conversation_agent_store.update_cli_run_id(
            consultation_conversation_id, consultation_slot, consultation_id,
        )
        on_output = cli_run_event_store.sink(consultation_id)
        try:
            with provider_session_creation_guard(
                provider,
                native_session_id=session_state["native_session_id"],
            ):
                resolved, raw = run_local_external(
                    target=provider,
                    prompt=prompt,
                    providers={provider: config},
                    session_state=session_state,
                    on_output=on_output,
                )
        except Exception as exc:
            conversation_agent_store.update_thread_status(
                consultation_conversation_id,
                consultation_slot,
                "failed",
            )
            cli_run_event_store.lifecycle(consultation_id, "error", text="咨询调用失败", status="failed")
            return {
                "success": False,
                "message": f"当前咨询调用失败：{exc}",
                "steps": [],
                "source": "delegate_agent.consultation",
                "result": {
                    "operation": "consult",
                    "consultation_id": consultation_id,
                    "session_policy": "project_provider_persistent_consultation",
                },
            }

        raw = dict(raw or {})
        invalid_reason = _invalid_session_reason(raw) if use_native_session else ""
        if invalid_reason:
            conversation_agent_store.invalidate_native_session(
                consultation_conversation_id,
                consultation_slot,
                reason=invalid_reason,
            )
            retry_state = dict(session_state)
            retry_state["native_session_id"] = ""
            try:
                with provider_session_creation_guard(provider, native_session_id=""):
                    resolved, raw = run_local_external(
                        target=provider,
                        prompt=prompt,
                        providers={provider: config},
                        session_state=retry_state,
                        on_output=on_output,
                    )
                raw = dict(raw or {})
                invalid_reason = ""
                use_native_session = False
            except Exception as exc:
                raw = {
                    "success": False,
                    "message": f"咨询会话失效，自动重建仍失败：{exc}",
                    "result": {"native_session_reset_reason": invalid_reason},
                }
        result_payload = raw.get("result") if isinstance(raw.get("result"), dict) else {}
        new_native = "" if invalid_reason else str(
            result_payload.get("session_id") or raw.get("session_id") or ""
        ).strip()
        if new_native:
            conversation_agent_store.update_native_session_id(
                consultation_conversation_id,
                consultation_slot,
                new_native,
                source=str(result_payload.get("session_id_source") or "consultation"),
            )

        opinion = _normalize_opinion(resolved or provider, raw)
        token_usage_manager.record_result(
            result=raw,
            run_id=consultation_id,
            source="global_consultation",
            provider=resolved or provider,
            model=str(config.get("model") or config.get("modelName") or ""),
            agent_id=consultation_slot,
            conversation_id=source_conversation_id,
        )
        if opinion.get("content"):
            conversation_agent_store.append_message(
                conversation_id=consultation_conversation_id,
                agent_slot_id=consultation_slot,
                role="assistant",
                text=str(opinion.get("content") or ""),
                turn_id=consultation_id,
                source="consultation",
                metadata={
                    "source_conversation_id": source_conversation_id,
                    "consult_kind": consult_kind,
                },
            )
        attention_status = str(result_payload.get("status") or "").lower()
        consultation_status = "active" if opinion.get("success") else "failed"
        if attention_status == "needs_user_input":
            consultation_status = attention_status
        conversation_agent_store.update_thread_status(
            consultation_conversation_id,
            consultation_slot,
            consultation_status,
        )
        cli_run_event_store.lifecycle(
            consultation_id, "final", text=str(opinion.get("content") or "咨询已结束"),
            status="completed" if opinion.get("success") else "failed",
        )
        special_abilities = _extract_special_abilities(opinion.get("content") or "")
        if consult_kind == "capability" and opinion.get("success") and special_abilities:
            try:
                from .special_ability_cache import record as record_special_abilities

                record_special_abilities(
                    provider,
                    task,
                    special_abilities,
                    consultation_id=consultation_id,
                )
            except Exception:
                pass

        return {
            "success": bool(opinion.get("success")),
            "message": str(opinion.get("content") or raw.get("message") or "咨询未返回内容")[:MAX_CONSULTATION_OUTPUT_CHARS],
            "steps": [],
            "source": "delegate_agent.consultation",
            "result": {
                "operation": "consult",
                "consult_kind": consult_kind,
                "consultation_id": consultation_id,
                "participants": [provider],
                "consultant_provider": provider,
                "synthesis": str(opinion.get("content") or ""),
                "opinions": [opinion],
                "special_abilities": special_abilities,
                "read_only": True,
                "session_policy": "project_provider_persistent_consultation",
                "retained": True,
                "source_conversation_id": source_conversation_id,
                "consultant_thread_id": str(thread.get("thread_id") or ""),
                "consultant_created": created,
                "native_session_reused": use_native_session,
                "serialized": True,
            },
        }
