from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any, List, Optional

from .schedule_manager import schedule_manager
from .schedule_time_parser import (
    extract_clock_time,
    has_explicit_clock_time,
    parse_schedule_datetime,
    schedule_now,
)

VALID_ACTIONS = {"reminder", "agent"}
VALID_REPEAT_TYPES = {"none", "daily", "weekly", "weekdays", "weekends"}
VALID_PRIORITIES = {"high", "normal", "low"}
WEEKDAY_TOKEN_MAP = {
    "一": 0,
    "二": 1,
    "三": 2,
    "四": 3,
    "五": 4,
    "六": 5,
    "日": 6,
    "天": 6,
}
TIME_SIGNAL_RE = re.compile(
    r"(今天|明天|后天|大后天|下周|下下周|上周|本周|"
    r"每周|每星期|周末|工作日|每天|每日|"
    r"(周|星期|礼拜)[一二三四五六日天]|"
    r"\d{4}[/-]\d{1,2}[/-]\d{1,2}|"
    r"\d{1,2}月\d{1,2}(日|号)?|"
    r"\d+\s*(分钟|小时|天|周)[后後]?|"
    r"[\d零一二三四五六七八九十两]+\s*点|"
    r"[:：]\d{1,2}|"
    r"早上|早晨|凌晨|上午|中午|午饭|下午|傍晚|晚上|夜里|深夜)"
)


def _clean_text(value: Any) -> str:
    return str(value or "").strip()


def _first_present(payload: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in payload and payload.get(key) is not None:
            return payload.get(key)
    return None


def _normalize_weekdays(value: Any) -> List[int]:
    return schedule_manager._normalize_weekdays(value)


def infer_action(
    *,
    text: str,
    explicit_action: str | None = None,
    agent_target: str | None = None,
    agent_task: str | None = None,
) -> str:
    """Classify a payload that carries no explicit action.

    This used to be a second keyword list that disagreed with the route
    classifier (``schedule_intent.infer_kind``): "每天 18:00 整理今日工作"
    became a wake here but a reminder on the chat path.  There is now one
    classifier; only an explicit target/task can still force a wake.
    """
    action = _clean_text(explicit_action).lower()
    if action in VALID_ACTIONS:
        return action

    if _clean_text(agent_target) or _clean_text(agent_task):
        return "agent"

    from server.app.core_tool.core.schedule_intent import KIND_WAKE, infer_kind

    return "agent" if infer_kind("", text) == KIND_WAKE else "reminder"


def infer_repeat_type(*, text: str, explicit_repeat_type: str | None = None) -> str:
    repeat_type = _clean_text(explicit_repeat_type).lower()
    if repeat_type in VALID_REPEAT_TYPES:
        return repeat_type

    if "工作日" in text:
        return "weekdays"
    if "周末" in text or "休息日" in text:
        return "weekends"
    if "每周" in text or "每星期" in text:
        return "weekly"
    if "每天" in text or "每日" in text:
        return "daily"
    return "none"


def _parse_datetime_value(value: Any, reference_text: str = "") -> Optional[datetime]:
    raw = _clean_text(value)
    if raw:
        parsed = schedule_manager._parse_datetime(raw)
        if parsed:
            return parsed
        parsed = parse_schedule_datetime(raw)
        if parsed:
            return parsed
    if reference_text:
        return parse_schedule_datetime(reference_text)
    return None


def _has_time_signal(text: str) -> bool:
    raw = _clean_text(text)
    return bool(raw and TIME_SIGNAL_RE.search(raw))


def _extract_weekdays_from_text(text: str) -> List[int]:
    raw = _clean_text(text)
    if not raw:
        return []

    weekdays: List[int] = []
    for chunk in re.findall(r"(?:每)?(?:周|星期|礼拜)([一二三四五六日天]+)", raw):
        for token in chunk:
            weekday = WEEKDAY_TOKEN_MAP.get(token)
            if weekday is not None and weekday not in weekdays:
                weekdays.append(weekday)
    weekdays.sort()
    return weekdays


def _resolve_repeat_weekdays(
    *,
    explicit_weekdays: Any,
    repeat_type: str,
    reference_text: str,
    target_time: Optional[datetime] = None,
) -> List[int]:
    weekdays = _normalize_weekdays(explicit_weekdays)
    if not weekdays and repeat_type == "weekly":
        weekdays = _extract_weekdays_from_text(reference_text)
    if repeat_type == "weekly":
        return weekdays or ([target_time.weekday()] if target_time else [])
    return []


def _extract_time_parts(time_text: str, reference_text: str) -> Optional[tuple[int, int]]:
    # The raw user input is first in reference_text and is authoritative when
    # a planning model happens to paraphrase a relative-time expression.
    return extract_clock_time(reference_text) or extract_clock_time(time_text)


def _find_next_repeat_anchor(
    *,
    repeat_type: str,
    repeat_weekdays: List[int],
    hour: int,
    minute: int,
) -> datetime:
    now = schedule_now().replace(second=0, microsecond=0)
    candidate = now.replace(hour=hour, minute=minute)

    if repeat_type == "daily":
        if candidate < now:
            candidate += timedelta(days=1)
        return candidate

    if repeat_type == "weekdays":
        allowed = {0, 1, 2, 3, 4}
    elif repeat_type == "weekends":
        allowed = {5, 6}
    else:
        allowed = set(repeat_weekdays)

    for offset in range(0, 15):
        current = candidate + timedelta(days=offset)
        if current.weekday() in allowed and current >= now:
            return current

    return candidate


def _resolve_target_time(
    *,
    explicit_value: Any,
    time_text: str,
    reference_text: str,
    repeat_type: str,
    repeat_weekdays: List[int],
) -> Optional[datetime]:
    explicit_raw = _clean_text(explicit_value)
    if explicit_raw:
        if not has_explicit_clock_time(explicit_raw) and parse_schedule_datetime(explicit_raw) is None:
            return None
        return _parse_datetime_value(explicit_raw, reference_text=reference_text)

    combined_text = " ".join(part for part in (reference_text, time_text) if part).strip()
    if not has_explicit_clock_time(combined_text) and parse_schedule_datetime(combined_text) is None:
        return None

    if repeat_type in {"daily", "weekly", "weekdays", "weekends"}:
        clock_time = _extract_time_parts(time_text, reference_text)
        if clock_time is None:
            return None
        if repeat_type == "weekly" and not repeat_weekdays:
            return None
        hour, minute = clock_time
        return _find_next_repeat_anchor(
            repeat_type=repeat_type,
            repeat_weekdays=repeat_weekdays,
            hour=hour,
            minute=minute,
        )

    return _parse_datetime_value(combined_text, reference_text=reference_text)


def _normalize_priority(value: Any) -> str:
    priority = _clean_text(value).lower()
    if priority in VALID_PRIORITIES:
        return priority
    return "normal"


def normalize_schedule_payload(
    payload: dict[str, Any],
    *,
    current_input: str = "",
    default_source: str = "manual",
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("Schedule payload must be a JSON object.")

    affairs = _clean_text(_first_present(payload, "affairs", "content", "task", "text"))
    raw_time_text = _clean_text(payload.get("time_text"))
    reference_text = " ".join(
        value for value in [
            current_input,
            _clean_text(payload.get("text")),
            raw_time_text,
            affairs,
        ] if value
    ).strip()

    if not affairs:
        affairs = current_input.strip()
    if not affairs:
        raise ValueError("Missing affairs.")

    repeat_type = infer_repeat_type(
        text=reference_text,
        explicit_repeat_type=_first_present(payload, "repeat_type", "repeatType"),
    )
    repeat_weekdays = _resolve_repeat_weekdays(
        explicit_weekdays=_first_present(payload, "repeat_weekdays", "repeatWeekdays"),
        repeat_type=repeat_type,
        reference_text=reference_text,
    )

    target_time = _resolve_target_time(
        explicit_value=_first_present(payload, "date", "datetime"),
        time_text=raw_time_text,
        reference_text=reference_text,
        repeat_type=repeat_type,
        repeat_weekdays=repeat_weekdays,
    )
    if target_time is None:
        raise ValueError("请提供明确的日程时刻，例如“明天 14:30”或“每天早上 9 点”。")
    if target_time <= schedule_now().replace(second=0, microsecond=0):
        raise ValueError("日程时间已过去，请提供未来的日期和时刻。")

    repeat_weekdays = _resolve_repeat_weekdays(
        explicit_weekdays=repeat_weekdays,
        repeat_type=repeat_type,
        reference_text=reference_text,
        target_time=target_time,
    )

    agent_target = _clean_text(_first_present(payload, "agent_target", "agentTarget", "target")) or None
    agent_task = _clean_text(_first_present(payload, "agent_task", "agentTask")) or None
    requested_kind = _clean_text(payload.get("kind")).lower()
    explicit_action = _first_present(payload, "action", "schedule_action", "action_type")
    if requested_kind in {"schedule", "reminder"}:
        explicit_action = "reminder"
    elif requested_kind in {"wake", "planned_wake", "task", "agent"}:
        explicit_action = "agent"
    action = infer_action(
        text=reference_text or affairs,
        explicit_action=explicit_action,
        agent_target=agent_target,
        agent_task=agent_task,
    )

    try:
        remind_before_minutes = int(payload.get("remind_before_minutes", 30))
    except (TypeError, ValueError):
        remind_before_minutes = 30

    return {
        "affairs": affairs,
        "date": target_time.strftime("%Y-%m-%d %H:%M:%S"),
        "repeat_type": repeat_type,
        "repeat_weekdays": repeat_weekdays,
        "action": action,
        "agent_target": agent_target,
        "agent_task": agent_task,
        "remind_before_minutes": max(remind_before_minutes, 0),
        "priority": _normalize_priority(payload.get("priority")),
        "tags": payload.get("tags", []) if isinstance(payload.get("tags"), list) else [],
        "source": _clean_text(payload.get("source")) or default_source,
        "origin_conversation_id": _clean_text(
            _first_present(payload, "origin_conversation_id", "conversation_id")
        ) or None,
        "wake_mode": (
            "report"
            if str(_first_present(payload, "wake_mode", "wakeMode", "mode") or "")
            .strip()
            .lower()
            == "report"
            else "execute"
        ),
    }


def create_schedule_from_payload(
    payload: dict[str, Any],
    *,
    current_input: str = "",
    default_source: str = "manual",
) -> dict[str, Any]:
    normalized = normalize_schedule_payload(
        payload,
        current_input=current_input,
        default_source=default_source,
    )
    return schedule_manager.add(**normalized)


def create_schedule_from_text(
    *,
    text: str,
    date: str | None = None,
    repeat_type: str | None = None,
    repeat_weekdays: Any = None,
    action: str | None = None,
    agent_target: str | None = None,
    agent_task: str | None = None,
    remind_before_minutes: int = 30,
    priority: str = "normal",
    source: str = "chat",
    origin_conversation_id: str | None = None,
) -> dict[str, Any]:
    return create_schedule_from_payload(
        {
            "affairs": text,
            "text": text,
            "date": date,
            "repeat_type": repeat_type,
            "repeat_weekdays": repeat_weekdays,
            "action": action,
            "agent_target": agent_target,
            "agent_task": agent_task,
            "remind_before_minutes": remind_before_minutes,
            "priority": priority,
            "source": source,
            "origin_conversation_id": origin_conversation_id,
        },
        current_input=text,
        default_source=source,
    )
