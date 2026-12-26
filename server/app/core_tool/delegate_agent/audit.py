"""Read-only audit node: checks a package's artifacts against known requirements.

The audit CLI is chosen globally by the user (``policy.auditProvider``); the
supervisor only sees the "audit" operation, never a model name.
"""

from __future__ import annotations

import json
import re
import threading
import uuid
from pathlib import Path
from typing import Any, Dict, List

from .agent_threads import conversation_agent_store
from .cli_events import cli_run_event_store
from .cli_install import detect_cli_installs
from .consultation import (
    _configured_binary_available,
    _consultation_config,
    _invalid_session_reason,
    _normalize_opinion,
)
from .external import DEFAULT_PROVIDER_ORDER, normalize_provider_name, run_local_external
from .providers import LOCAL_CLI_PROVIDERS
from .local_provider_session import resolve_provider_session_strategy
from .native_session import provider_session_creation_guard
from .token_usage import token_usage_manager

AUDITOR_SLOT = "auditor.primary"


def audit_conversation_id(conversation_id: str) -> str:
    """One audit session for the whole system, bound to the configured provider."""
    return "__auditor__:primary"
_AUDIT_LOCK = threading.Lock()

_AUDIT_STATUSES = {"pass", "needs_fix", "blocked"}


def _select_auditor_provider(
    *,
    context: Dict[str, Any],
    providers: Dict[str, Any],
    installs: Dict[str, Any],
) -> str:
    configured = normalize_provider_name(
        context.get("auditor_provider") or "codex"
    )
    if not configured or configured not in LOCAL_CLI_PROVIDERS:
        return ""
    cfg = providers.get(configured) if isinstance(providers.get(configured), dict) else {}
    install = installs.get(configured) if isinstance(installs.get(configured), dict) else {}
    if cfg.get("enabled") is False:
        return ""
    if bool(install.get("binary_available")) or _configured_binary_available(cfg):
        return configured
    return ""


def _audit_prompt(*, task: str, target: Dict[str, Any]) -> str:
    def _list_text(value: Any) -> str:
        rows = [str(item).strip() for item in (value or []) if str(item).strip()] if isinstance(value, list) else []
        return "；".join(rows) if rows else "（未提供）"

    task_dir = str(target.get("task_dir") or "").strip()
    return "\n".join(
        [
            "你是 Chaco 的审计节点（只读）。核对任务包产物是否满足要求，不修改任何文件。",
            f"任务包：{str(target.get('title') or '').strip() or '未命名'}｜{str(target.get('functional_scope') or '').strip()}",
            f"用户目标：{str(target.get('user_goal') or '').strip() or '（未提供）'}",
            f"用户明确要求：{_list_text(target.get('requirements'))}",
            f"验收标准：{_list_text(target.get('success_criteria'))}",
            f"约束：{_list_text(target.get('constraints'))}",
            f"模块工作区（只读）：{str(target.get('module_workspace') or '').strip() or task_dir}",
            f"产物目录（可直接读取）：{task_dir}",
            f"产物文件：{_list_text(target.get('artifacts'))}",
            f"最近执行结果：{str(target.get('latest_result') or '').strip() or '（未提供）'}",
            f"本次审计重点：{str(task or '').strip() or '核对上述要求'}",
            "",
            "核对顺序：用户明确要求 > 记忆/已知标准 > 通用质量常识；只核对已知要求，不新增需求。",
            "只输出一个 JSON 对象，不要代码围栏或额外文字：",
            '{"status":"pass|needs_fix|blocked",'
            '"summary":"一句话结论",'
            '"checklist":[{"criterion":"...","result":"pass|fail","evidence":"文件:行/片段"}],'
            '"issues":[{"severity":"high|medium|low","path":"...","problem":"...","evidence":"...","fix":"...","verification":"..."}]}',
        ]
    ).strip()


def _parse_audit(message: str) -> Dict[str, Any]:
    text = str(message or "").strip()
    if not text:
        return {}
    match = re.search(r"\{.*\}", text, re.S)
    if not match:
        return {}
    try:
        payload = json.loads(match.group(0))
    except Exception:
        return {}
    if not isinstance(payload, dict):
        return {}
    status = str(payload.get("status") or "").strip().lower()
    if status not in _AUDIT_STATUSES:
        return {}
    payload["status"] = status
    return payload


def run_audit(
    *,
    task: str,
    request: Dict[str, Any],
    context: Dict[str, Any],
    providers: Dict[str, Any],
    audit_target: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    target = dict(audit_target or {})
    task_dir = Path(str(target.get("task_dir") or "")).expanduser()
    if not task_dir.is_dir():
        return {
            "success": False,
            "message": "审计未启动：找不到任务包产物目录。",
            "steps": [],
            "source": "delegate_agent.audit",
            "result": {"operation": "audit", "error": "audit_target_missing"},
        }

    installs = detect_cli_installs()
    provider = _select_auditor_provider(context=context, providers=providers, installs=installs)
    if not provider:
        return {
            "success": False,
            "message": "审计未启动：没有可用的审计 CLI。",
            "steps": [],
            "source": "delegate_agent.audit",
            "result": {"operation": "audit", "error": "audit_unavailable"},
        }

    audit_id = f"audit-{uuid.uuid4().hex[:12]}"
    prompt = _audit_prompt(task=task, target=target)
    conversation_id = str(context.get("conversation_id") or "").strip() or "default"
    audit_conversation = audit_conversation_id(conversation_id)
    # The single system-wide audit session reads the package being reviewed;
    # project scope is carried by this request, not by another native session.
    module_workspace = Path(str(target.get("module_workspace") or task_dir)).expanduser()
    if not module_workspace.is_dir():
        module_workspace = task_dir
    with _AUDIT_LOCK:
        thread, _created = conversation_agent_store.get_or_create_thread(
            conversation_id=audit_conversation,
            agent_slot_id=AUDITOR_SLOT,
            kind="cli",
            provider_name=provider,
            display_name="审计",
        )
        existing_provider = str(thread.get("provider_name") or "").strip().lower()
        if existing_provider and existing_provider != provider and str(thread.get("native_session_id") or "").strip():
            return {
                "success": False,
                "message": f"审计节点已绑定 {existing_provider}，请先重置后再切换到 {provider}。",
                "steps": [],
                "source": "delegate_agent.audit",
                "result": {"operation": "audit", "error": "audit_provider_bound"},
            }
        conversation_agent_store.update_thread_metadata(
            audit_conversation,
            AUDITOR_SLOT,
            visibility="internal",
            instance_scope="global_audit",
            logical_role="auditor",
            provider_name=provider,
        )
        # Point the read-only auditor at the package directory so it can read
        # every artifact produced by the executor.
        conversation_agent_store.update_workspace_dir(
            audit_conversation,
            AUDITOR_SLOT,
            str(module_workspace),
        )
        thread = conversation_agent_store.get_or_create_thread(
            conversation_id=audit_conversation,
            agent_slot_id=AUDITOR_SLOT,
            kind="cli",
            provider_name=provider,
            display_name="审计",
        )[0]
        thread_dir = conversation_agent_store.agent_dir(audit_conversation, AUDITOR_SLOT)
        config = _consultation_config(provider, dict(providers.get(provider) or {}), ephemeral=False)
        template_vars = config.get("templateVars") if isinstance(config.get("templateVars"), dict) else {}
        config["templateVars"] = {
            **template_vars,
            "THREAD_DIR": str(thread_dir),
            "WORKSPACE_DIR": str(module_workspace),
            "NATIVE_SESSION_FILE": str(thread_dir / "native_session.json"),
        }
        strategy = resolve_provider_session_strategy(provider, config)
        native_session_id = str(thread.get("native_session_id") or "").strip()
        session_state = {
            "workspace_dir": str(module_workspace),
            "thread_dir": str(thread_dir),
            "native_session_id": native_session_id if strategy == "native_resume" else "",
            "thread_id": str(thread.get("thread_id") or ""),
            "conversation_id": audit_conversation,
            "agent_slot_id": AUDITOR_SLOT,
            "strategy": strategy,
            "provider_workdir": str(module_workspace) if provider == "deepseek_harness" else "",
        }
        # The shared auditor's native session stays internal. Give this
        # conversation its own pointer to the output of this audit only.
        desktop_slot = f"desktop-audit.{provider}"
        conversation_agent_store.get_or_create_thread(
            conversation_id=conversation_id, agent_slot_id=desktop_slot,
            kind="audit_transcript", provider_name=provider, display_name="审计",
        )
        conversation_agent_store.update_thread_metadata(conversation_id, desktop_slot, visibility="internal")
        cli_run_event_store.start(
            audit_id, scope="intact_audit", provider=provider,
            metadata={"conversation_id": conversation_id, "agent_slot_id": desktop_slot},
        )
        conversation_agent_store.update_cli_run_id(conversation_id, desktop_slot, audit_id)
        conversation_agent_store.update_thread_status(conversation_id, desktop_slot, "running")
        try:
            with provider_session_creation_guard(provider, native_session_id=session_state["native_session_id"]):
                resolved, raw = run_local_external(
                    target=provider,
                    prompt=prompt,
                    providers={provider: config},
                    session_state=session_state,
                    on_output=cli_run_event_store.sink(audit_id),
                )
        except Exception as exc:
            conversation_agent_store.update_thread_status(conversation_id, desktop_slot, "failed")
            cli_run_event_store.lifecycle(audit_id, "error", text="审计调用失败", status="failed")
            return {
                "success": False,
                "message": f"审计调用失败：{exc}",
                "steps": [],
                "source": "delegate_agent.audit",
                "result": {"operation": "audit", "error": str(exc)[:300]},
            }
        raw = dict(raw or {})
        opinion = _normalize_opinion(resolved or provider, raw)
        parsed = _parse_audit(str(opinion.get("content") or ""))
        status = str(parsed.get("status") or "unknown").strip().lower()
        message = str(parsed.get("summary") or opinion.get("content") or raw.get("message") or "").strip()
        success = bool(opinion.get("success")) and status in _AUDIT_STATUSES
        conversation_agent_store.update_thread_status(
            conversation_id, desktop_slot, "completed" if success else "failed",
        )
        cli_run_event_store.lifecycle(
            audit_id, "final" if success else "error", text=message or "审计已结束",
            status="completed" if success else "failed",
        )

    if _invalid_session_reason(raw):
        conversation_agent_store.invalidate_native_session(
            audit_conversation,
            AUDITOR_SLOT,
            reason="audit session invalid",
        )
    token_usage_manager.record_result(
        result=raw,
        run_id=audit_id,
        source="global_audit",
        provider=resolved or provider,
        model=str(config.get("model") or config.get("modelName") or ""),
        agent_id=AUDITOR_SLOT,
        conversation_id=str(context.get("conversation_id") or ""),
    )
    return {
        "success": success,
        "message": message[:8000],
        "steps": [],
        "source": "delegate_agent.audit",
        "result": {
            "operation": "audit",
            "audit_id": audit_id,
            "provider": resolved or provider,
            "status": status,
            "audit": parsed,
            "checklist": parsed.get("checklist") or [],
            "issues": parsed.get("issues") or [],
            "summary": str(parsed.get("summary") or ""),
        },
    }
