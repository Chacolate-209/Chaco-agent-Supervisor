"""Toolkit entry gate: normalize TaskIn handoff before agent_toolkit runs.

Contract lives in ``task_io``; this module is the single choke-point used by
``run_task_sync`` so every caller (workbench, scheduler, CLI) gets the same
shape: TaskIn + package + core tool keys + workspace paths.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from server.app.core_tool.core.task_io import (
    apply_toolkit_handoff_normalize,
    build_task_in,
    ensure_task_in,
    normalize_allowed_tool_keys,
    resolve_caller_profile,
    task_in_runtime_context,
)


def _merge_loose_context_into_packet(
    packet: Any,
    ctx: Dict[str, Any],
) -> Any:
    """Fill packet fields from loose context when callers only pass context=."""
    # Capability keys from loose context if packet empty
    if not packet.capability.allowed_tool_keys:
        loose_keys = ctx.get("allowed_tool_keys")
        if loose_keys:
            packet.capability.allowed_tool_keys = normalize_allowed_tool_keys()

    # Constraints / paths from loose context
    if not packet.constraints.work_dir and ctx.get("work_dir"):
        packet.constraints.work_dir = str(ctx.get("work_dir") or "").strip()
    if not packet.constraints.file_system_read_paths and ctx.get("file_system_read_paths"):
        packet.constraints.file_system_read_paths = [
            str(x).strip() for x in (ctx.get("file_system_read_paths") or []) if str(x).strip()
        ]
    if not packet.constraints.file_system_write_paths and ctx.get("file_system_write_paths"):
        packet.constraints.file_system_write_paths = [
            str(x).strip() for x in (ctx.get("file_system_write_paths") or []) if str(x).strip()
        ]
    if not packet.constraints.file_system_fixed_paths and ctx.get("file_system_fixed_paths"):
        packet.constraints.file_system_fixed_paths = [
            str(x).strip() for x in (ctx.get("file_system_fixed_paths") or []) if str(x).strip()
        ]
    if (
        packet.constraints.file_system_normalize_workspace_prefix is None
        and "file_system_normalize_workspace_prefix" in ctx
    ):
        packet.constraints.file_system_normalize_workspace_prefix = bool(
            ctx.get("file_system_normalize_workspace_prefix")
        )

    # Runtime: keep system_prompt and caller tags
    packet.runtime_context = dict(packet.runtime_context or {})
    for key in (
        "system_prompt",
        "mode",
        "caller_profile",
        "agent_id",
        "agent_name",
        "conversation_id",
        "task_state_dir",
        "workbench_kb_result",
        "workbench_core_goal",
        "workbench_task_goal",
        "workbench_task_goals",
        "workbench_task_goal_ids",
        "workbench_source_context",
        "workbench_run_time_suffix",
        "workbench_execution_mode",
        "workbench_delegate_policy",
        "agent_workspace_root",
        "agent_materials_dir",
        "agent_process_dir",
        "agent_results_dir",
        "network_enabled",
        "read_only",
        "max_steps",
        "file_names",
        "source_block_ids",
        "team_id",
        "member_id",
        "role",
        "confirmed_task_package",
    ):
        if key in ctx and key not in packet.runtime_context:
            packet.runtime_context[key] = ctx[key]
        elif key in ctx and packet.runtime_context.get(key) in (None, "", [], {}):
            packet.runtime_context[key] = ctx[key]

    # Package from loose context
    if isinstance(ctx.get("confirmed_task_package"), dict) and ctx.get("confirmed_task_package"):
        packet.meta = dict(packet.meta or {})
        packet.meta.setdefault("confirmed_task_package", dict(ctx["confirmed_task_package"]))

    return packet


def gate_toolkit_invocation(
    *,
    task: str = "",
    task_input: Any = None,
    context: Optional[Dict[str, Any]] = None,
    data_manager: Any = None,
) -> Dict[str, Any]:
    """Normalize inbound handoff into a ready TaskIn + flat runtime ctx.

    Returns:
        {
          "packet": TaskIn,
          "ctx": dict,           # merged runtime context for the rest of api.run_task_sync
          "caller_profile": str,
        }
    """
    ctx = dict(context or {})
    packet_raw = task_input if task_input is not None else ctx.get("task_input")

    if packet_raw is not None:
        packet = ensure_task_in(packet_raw)
        if not str(packet.query or "").strip():
            packet.query = str(task or ctx.get("query") or "").strip()
    else:
        route = str(ctx.get("route") or ctx.get("mode") or "scheduler_toolkit").strip() or "scheduler_toolkit"
        # Map workbench modes to a stable route name
        if "workbench" in route.lower() or str(ctx.get("mode") or "").lower() == "workbench_act":
            route = "agent_workbench_act"
        packet = build_task_in(
            route=route,
            query=str(task or ctx.get("query") or "").strip(),
            goal=str(ctx.get("goal") or ctx.get("workbench_core_goal") or "").strip(),
            data_manager=data_manager,
            source_block_ids=ctx.get("source_block_ids") or [],
            block_consumption=str(ctx.get("block_consumption") or "none"),
            file_names=ctx.get("file_names"),
            capability={
                "allowed_tool_keys": ctx.get("allowed_tool_keys"),
            },
            constraints={
                "work_dir": ctx.get("work_dir"),
                "network_enabled": ctx.get("network_enabled"),
                "read_only": ctx.get("read_only"),
                "max_steps": ctx.get("max_steps"),
                "file_system_read_paths": ctx.get("file_system_read_paths"),
                "file_system_write_paths": ctx.get("file_system_write_paths"),
                "file_system_fixed_paths": ctx.get("file_system_fixed_paths"),
                "file_system_normalize_workspace_prefix": ctx.get(
                    "file_system_normalize_workspace_prefix"
                ),
            },
            runtime_context=dict(ctx),
            meta={
                "route": route,
                "confirmed_task_package": ctx.get("confirmed_task_package"),
            },
        )

    packet = _merge_loose_context_into_packet(packet, ctx)

    # Ensure caller_profile before contract normalize
    profile = resolve_caller_profile(
        caller_profile=str(packet.runtime_context.get("caller_profile") or ""),
        runtime_context=packet.runtime_context,
    )
    packet.runtime_context["caller_profile"] = profile

    # Contract normalize: keys + workspace + package
    packet = apply_toolkit_handoff_normalize(packet)

    # Flat ctx for rest of toolkit
    runtime = task_in_runtime_context(packet)
    merged = dict(ctx)
    merged.update(runtime)
    # Gate defaults that callers often omit
    if "enforce_non_core_tool_permissions" not in merged:
        merged["enforce_non_core_tool_permissions"] = True
    merged["allowed_tool_keys"] = list(packet.capability.allowed_tool_keys)
    merged["caller_profile"] = profile
    merged["file_system_read_paths"] = list(packet.constraints.file_system_read_paths)
    merged["file_system_write_paths"] = list(packet.constraints.file_system_write_paths)
    if packet.constraints.file_system_fixed_paths:
        merged["file_system_fixed_paths"] = list(packet.constraints.file_system_fixed_paths)
    if packet.constraints.file_system_normalize_workspace_prefix is not None:
        merged["file_system_normalize_workspace_prefix"] = bool(
            packet.constraints.file_system_normalize_workspace_prefix
        )
    if isinstance(packet.meta.get("confirmed_task_package"), dict):
        merged["confirmed_task_package"] = dict(packet.meta["confirmed_task_package"])

    return {
        "packet": packet,
        "ctx": merged,
        "caller_profile": profile,
    }
