"""Supervisor-facing calendar tool.

The model sees two simple creation choices: ``schedule`` pushes a message when
due; ``wake`` lets the supervisor reassess current context.  Editing and
cancelling stay natural-language operations: the supervisor sees compact S-ids
for today's pending items and mentions one in ``query``.  When it forgets the
reference, the request is matched deterministically against future schedules;
an ambiguous or empty match asks the user instead of creating a new entry.

Classification lives in :mod:`schedule_intent` so the execution guardrail and
this tool never disagree about whether a request is a create.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from server.app.core_tool.core.schedule_intent import (
    INTENT_CANCEL,
    INTENT_UPDATE,
    KIND_SCHEDULE,
    KIND_WAKE,
    ScheduleRequest,
    candidate_summary,
    classify_schedule_request,
    find_mutation_candidates,
    infer_kind,
)


def looks_like_timed_task(query_text: str) -> bool:
    """Compatibility predicate used by route guardrails."""
    from server.app.core_tool.core.main_manager.schedule_service import _has_time_signal

    text = str(query_text or "").strip()
    return bool(text and _has_time_signal(text) and infer_kind("", text) == KIND_WAKE)


def _stamp(result: Any, kind: str) -> Dict[str, Any]:
    if isinstance(result, dict):
        result.setdefault("kind", kind)
        return result
    return {"success": bool(result), "kind": kind, "result": result}


def _candidate_lines(rows: List[dict]) -> str:
    """Compact enough to survive the supervisor's 160-char step summary."""
    lines = []
    for row in rows[:3]:
        stamp = str(row.get("date") or "")
        if len(stamp) >= 16:
            stamp = stamp[5:16]
        affair = " ".join(str(row.get("affairs") or "").split())[:14]
        lines.append(f"{row['display_id']} {stamp} {affair}".strip())
    return "\n".join(lines)


def _resolve_existing(request: ScheduleRequest):
    """Resolve the target schedule, or return a user-facing clarification.

    Never falls back to "create": a mutation request that cannot be resolved
    must ask, because creating a reminder whose text is "取消……" is always
    wrong.
    """
    from server.app.core_tool.core.main_manager.schedule_manager import schedule_manager

    if request.reference:
        existing = schedule_manager.resolve_reference(request.reference)
        if existing is not None:
            return existing, None
        return None, {
            "success": False,
            "error": "schedule_reference_not_found",
            "message": "没有找到要调整的日程，请引用提示中显示的 S-编号。",
            "candidates": [],
        }

    matches = find_mutation_candidates(request)
    if len(matches) == 1:
        return matches[0], None
    if not matches:
        return None, {
            "success": False,
            "error": "schedule_not_found",
            "message": (
                "没有找到匹配的日程。请说明具体时间或事项（例如“取消明天下午三点的取快递”），"
                "也可以直接引用 S-编号。"
            ),
            "candidates": [],
        }
    rows = [candidate_summary(row) for row in matches]
    extra = len(rows) - 3
    message = f"匹配到 {len(rows)} 条，请确认要操作哪一条：\n{_candidate_lines(rows)}"
    if extra > 0:
        message += f"\n（另有 {extra} 条未列出）"
    message += "\n回复时间或 S-编号即可。"
    return None, {
        "success": False,
        "error": "schedule_ambiguous",
        "message": message,
        "candidates": rows,
    }


def _running_error(existing: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """A run in flight may already have side effects; never mutate it."""
    if str(existing.get("status") or "") != "running":
        return None
    return {
        "success": False,
        "error": "schedule_running",
        "message": "这条日程正在执行，暂时不能取消或改期，请等它结束。",
        "result": {"schedule_id": existing.get("id")},
    }


def _cancel(request: ScheduleRequest, query: str) -> Dict[str, Any]:
    from server.app.core_tool.core.main_manager.schedule_manager import schedule_manager

    existing, error = _resolve_existing(request)
    if error:
        return error
    running_error = _running_error(existing)
    if running_error:
        return running_error
    cancelled = schedule_manager.mark_cancelled(str(existing.get("id") or ""))
    return {
        "success": bool(cancelled),
        "kind": str(existing.get("kind") or KIND_SCHEDULE),
        "message": f"已取消 {schedule_manager.display_id(existing)}：{existing.get('affairs') or '日程'}。",
        "result": cancelled or existing,
    }


def _update(request: ScheduleRequest, query: str) -> Dict[str, Any]:
    from server.app.core_tool.core.main_manager.schedule_manager import schedule_manager
    from server.app.core_tool.core.main_manager.schedule_service import normalize_schedule_payload
    from server.app.core_tool.core.main_manager.schedule_time_parser import (
        has_explicit_clock_time,
        parse_schedule_datetime,
    )

    existing, error = _resolve_existing(request)
    if error:
        return error
    running_error = _running_error(existing)
    if running_error:
        return running_error

    new_time_text = str(request.update_time_text or "").strip() or str(query or "").strip()
    original_time = schedule_manager._parse_datetime(existing.get("date"))
    # A date-only edit ("改到后天") keeps the original time of day; the parser
    # deliberately refuses to invent a clock, so borrow the existing one.
    if (
        original_time is not None
        and not has_explicit_clock_time(new_time_text)
        and new_time_text
    ):
        clock = original_time.strftime("%H:%M")
        if parse_schedule_datetime(f"{new_time_text} {clock}") is not None:
            new_time_text = f"{new_time_text} {clock}"

    try:
        normalized = normalize_schedule_payload(
            {
                "affairs": existing.get("affairs"),
                "time_text": new_time_text,
                "repeat_type": existing.get("repeat_type") or "none",
                "repeat_weekdays": existing.get("repeat_weekdays") or [],
                "kind": existing.get("kind") or KIND_SCHEDULE,
                "agent_target": existing.get("agent_target"),
                "agent_task": existing.get("agent_task"),
                "source": existing.get("source") or "chat",
                "origin_conversation_id": existing.get("origin_conversation_id"),
            },
            current_input=new_time_text,
            default_source="chat",
        )
    except ValueError as exc:
        return {
            "success": False,
            "error": "invalid_schedule",
            "message": f"没有识别出新的触发时间：{exc}",
            "result": {"schedule_id": existing.get("id")},
        }

    new_date = str(normalized.get("date") or "")
    updated = schedule_manager.update(
        str(existing.get("id") or ""),
        {
            "date": new_date,
            "repeat_type": normalized["repeat_type"],
            "repeat_weekdays": normalized["repeat_weekdays"],
        },
    )
    return {
        "success": bool(updated),
        "kind": str(existing.get("kind") or KIND_SCHEDULE),
        "message": (
            f"已调整 {schedule_manager.display_id(existing)}，下次触发时间为 "
            f"{str((updated or normalized).get('date') or '')[:16]}。"
        ),
        "result": updated or existing,
    }


def run_schedule(query: str, params: Dict[str, Any]) -> Dict[str, Any]:
    from server.app.core_tool.core.script_util import schedule

    payload = dict(params or {})
    source_text = payload.get("source_text") or query
    result = schedule(
        payload.get("affairs") or payload.get("text") or query,
        time_text=payload.get("time_text") or payload.get("date") or payload.get("datetime"),
        repeat_type=payload.get("repeat_type") or payload.get("repeatType") or "none",
        repeat_weekdays=payload.get("repeat_weekdays") or payload.get("repeatWeekdays"),
        action="reminder",
        kind=KIND_SCHEDULE,
        origin_conversation_id=payload.get("origin_conversation_id"),
        current_input=source_text,
    )
    return _stamp(result, KIND_SCHEDULE)


def run_wake(query: str, params: Dict[str, Any]) -> Dict[str, Any]:
    from server.app.core_tool.core.script_util import schedule

    payload = dict(params or {})
    source_text = payload.get("source_text") or query
    task_text = payload.get("agent_task") or payload.get("task") or payload.get("message") or query
    result = schedule(
        payload.get("affairs") or payload.get("text") or query,
        time_text=payload.get("time_text") or payload.get("date") or payload.get("datetime"),
        repeat_type=payload.get("repeat_type") or payload.get("repeatType") or "none",
        repeat_weekdays=payload.get("repeat_weekdays") or payload.get("repeatWeekdays"),
        action="agent",
        agent_target="task_processor",
        agent_task=task_text,
        kind=KIND_WAKE,
        origin_conversation_id=payload.get("origin_conversation_id"),
        wake_mode=payload.get("wake_mode") or payload.get("wakeMode") or payload.get("mode"),
        current_input=source_text,
    )
    return _stamp(result, KIND_WAKE)


def run(kind: str, query: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    payload = dict(params or {})
    if payload.get("operation") == "read":
        from server.app.core_tool.core.main_manager.schedule_manager import schedule_manager

        return {
            "success": True,
            "operation": "read",
            "message": schedule_manager.render_pending_today_brief(),
        }
    request = classify_schedule_request(query, kind or payload.get("kind"))
    if request.intent == INTENT_CANCEL:
        return _cancel(request, query)
    if request.intent == INTENT_UPDATE:
        return _update(request, query)
    if request.kind == KIND_WAKE:
        return run_wake(query, payload)
    return run_schedule(query, payload)
