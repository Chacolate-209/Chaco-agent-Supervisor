"""Run agent_toolkit as the unified scheduler's local executor."""

from __future__ import annotations

from typing import Any, Dict, Optional

from server.app.core_tool.core.task_io import normalize_allowed_tool_keys


def build_toolkit_runtime_context(
    *,
    base_context: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Build runtime context for steward toolkit runs.

    Tool keys are deliberately restricted to the bounded resident file-utility set.
    Core tools are not re-listed here — entry_gate / task_io owns that.

    Skill and MCP configuration is not part of the local file utility.
    """
    context = dict(base_context or {})
    blocked_keys = (
        "team_id",
        "member_id",
        "skill_ids",
        "tool_ids",
        "tool_bindings",
        "allowed_mcp_tools",
        "allowed_mcp_servers",
        "skills",
        "mcp_config",
        "selected_skill_ids",
        "skill_bindings",
    )
    for key in blocked_keys:
        context.pop(key, None)

    # Never inherit broad or wildcard permissions.  Empty normalizes to the
    # exact resident file-utility list from task_io (including simple workspace
    # mutations, but never shell or professional generators).
    profile = str(context.get("caller_profile") or "scheduler_toolkit")
    merged_tool_keys = normalize_allowed_tool_keys(caller_profile=profile)

    context["allowed_tool_keys"] = merged_tool_keys
    context["enforce_non_core_tool_permissions"] = True
    context.setdefault("caller_profile", "scheduler_toolkit")
    context.setdefault("mode", "scheduler_file_utility")
    return context


def run_toolkit_executor(
    *,
    task: str,
    task_input: Any,
    context: Optional[Dict[str, Any]] = None,
    data_manager: Any = None,
    selection_meta: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Invoke agent_toolkit and attach scheduler selection metadata."""
    from server.app.core_tool.agent_toolkit.service import agent_toolkit_service

    runtime = dict(context or {})
    result = agent_toolkit_service.run_sync(
        task=task,
        task_input=task_input,
        context=runtime,
        data_manager=data_manager,
    )
    if not isinstance(result, dict):
        result = {
            "success": False,
            "message": "toolkit executor returned non-dict",
            "source": "agent_toolkit",
            "result": {},
        }
    out = dict(result)
    payload = out.get("result") if isinstance(out.get("result"), dict) else {}
    payload = dict(payload)
    if selection_meta:
        payload["selection_meta"] = dict(selection_meta)
        payload["executor"] = "toolkit"
        payload["resolved_target"] = "toolkit"
        out["selection_meta"] = dict(selection_meta)
    out["result"] = payload
    if not out.get("source"):
        out["source"] = "agent_toolkit"
    return out
