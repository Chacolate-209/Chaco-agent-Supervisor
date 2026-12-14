"""Bridge reminder schedules ↔ life timeline planned markers.

A created schedule becomes a timeline reservation (kind=planned). Filling text
on the phone completes the lived event for memory promotion. Cancelling means
the event will not happen. Leaving it unfilled is not abandonment — dates keep
a badge until the user writes content or cancels.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from server.app.core_tool.core.main_manager.schedule_manager import schedule_manager
from server.app.core_tool.services.life_events import store
from server.app.core_tool.services.life_events.service import (
    _event_to_timeline_node,
    _hm_str,
    _normalize_event_date,
)

logger = logging.getLogger(__name__)

KIND_PLANNED = "planned"
STATUS_PLANNED = "planned"
STATUS_FILLED = "filled"
STATUS_CANCELLED = "cancelled"


def _parse_schedule_datetime(schedule: Dict[str, Any]) -> Optional[datetime]:
    raw = str(schedule.get("date") or "").strip()
    if not raw:
        return None
    slices = (
        ("%Y-%m-%d %H:%M:%S", 19),
        ("%Y-%m-%d %H:%M", 16),
        ("%Y-%m-%d", 10),
    )
    for fmt, width in slices:
        try:
            return datetime.strptime(raw[:width], fmt)
        except Exception:
            continue
    try:
        return datetime.fromisoformat(raw.replace("Z", ""))
    except Exception:
        return None


def _find_by_schedule_id(schedule_id: str, *, hint_day: str = "") -> Optional[Tuple[str, Dict[str, Any]]]:
    sid = str(schedule_id or "").strip()
    if not sid:
        return None
    days: List[str] = []
    if hint_day:
        days.append(hint_day[:10])
    for day in store.list_event_days():
        if day not in days:
            days.append(day)
    for day in days:
        for event in store.load_day_events(day):
            if str(event.get("schedule_id") or "") == sid:
                return day, event
    return None


def upsert_planned_marker(schedule: Dict[str, Any]) -> Dict[str, Any]:
    """Create or refresh a timeline reservation for a reminder schedule."""
    if not isinstance(schedule, dict):
        return {"ok": False, "error": "invalid schedule"}
    sid = str(schedule.get("id") or "").strip()
    if not sid:
        return {"ok": False, "error": "missing schedule id"}
    action = str(schedule.get("action") or "reminder").strip().lower()
    if action == "agent":
        return {"ok": True, "skipped": True, "reason": "agent_schedule_has_no_timeline_marker"}
    status = str(schedule.get("status") or "").strip().lower()
    if status == schedule_manager.STATUS_CANCELLED:
        return mark_planned_marker_cancelled(sid)
    if status in {schedule_manager.STATUS_COMPLETED, schedule_manager.STATUS_EXPIRED}:
        return {"ok": True, "skipped": True, "reason": status}

    parsed = _parse_schedule_datetime(schedule)
    if parsed is None:
        return {"ok": False, "error": "invalid schedule date"}
    day = parsed.date().isoformat()
    start_min = parsed.hour * 60 + parsed.minute
    end_min = min(24 * 60, start_min + 30)
    if end_min <= start_min:
        end_min = min(24 * 60, start_min + 15)
    affairs = str(schedule.get("affairs") or "").strip() or "日程"
    found = _find_by_schedule_id(sid, hint_day=day)
    now = datetime.now().isoformat(timespec="seconds")

    if found is not None:
        existing_day, existing = found
        if str(existing.get("schedule_status") or "") in {STATUS_FILLED, STATUS_CANCELLED}:
            return {
                "ok": True,
                "event_date": existing_day,
                "node": _event_to_timeline_node(existing, event_day=existing_day),
                "unchanged": True,
            }
        patch = {
            "affairs": affairs,
            "time_start": _hm_str(start_min),
            "time_end": _hm_str(end_min),
            "kind": KIND_PLANNED,
            "schedule_id": sid,
            "schedule_status": STATUS_PLANNED,
        }
        if existing_day != day:
            store.update_event(existing_day, str(existing.get("id") or ""), {"schedule_status": STATUS_CANCELLED})
            return _create_marker(day, sid, affairs, start_min, end_min, now)
        updated = store.update_event(existing_day, str(existing.get("id") or ""), patch)
        node = _event_to_timeline_node(updated or existing, event_day=existing_day)
        return {"ok": True, "event_date": existing_day, "node": node, "updated": True}

    return _create_marker(day, sid, affairs, start_min, end_min, now)


def mark_planned_marker_completed(schedule_id: str) -> Dict[str, Any]:
    """Turn the reminder projection into a filled timeline record on completion."""
    sid = str(schedule_id or "").strip()
    found = _find_by_schedule_id(sid)
    if found is None:
        return {"ok": True, "schedule_id": sid, "missing_marker": True}
    day, event = found
    if str(event.get("schedule_status") or "") == STATUS_FILLED:
        return {
            "ok": True,
            "event_date": day,
            "node": _event_to_timeline_node(event, event_day=day),
            "unchanged": True,
        }
    updated = store.update_event(
        day,
        str(event.get("id") or ""),
        {
            "schedule_status": STATUS_FILLED,
            "struct_status": "done",
            "struct_meta": {"reason": "schedule_completed"},
        },
    )
    return {
        "ok": True,
        "event_date": day,
        "node": _event_to_timeline_node(updated or event, event_day=day),
        "completed": True,
    }


def mark_planned_marker_cancelled(schedule_id: str) -> Dict[str, Any]:
    """Cancel a reminder projection while retaining its timeline history."""
    sid = str(schedule_id or "").strip()
    found = _find_by_schedule_id(sid)
    if found is None:
        return {"ok": True, "schedule_id": sid, "missing_marker": True}
    day, event = found
    if str(event.get("schedule_status") or "") == STATUS_FILLED:
        # A user-completed life record must not be rewritten by a later
        # schedule cleanup action.
        return {
            "ok": True,
            "event_date": day,
            "node": _event_to_timeline_node(event, event_day=day),
            "unchanged": True,
        }
    updated = store.update_event(
        day,
        str(event.get("id") or ""),
        {
            "schedule_status": STATUS_CANCELLED,
            "struct_status": "skip",
            "struct_meta": {"reason": "cancelled_schedule"},
        },
    )
    return {
        "ok": True,
        "event_date": day,
        "node": _event_to_timeline_node(updated or event, event_day=day),
        "cancelled": True,
    }


def _create_marker(
    day: str,
    schedule_id: str,
    affairs: str,
    start_min: int,
    end_min: int,
    now: str,
) -> Dict[str, Any]:
    store.ensure_dirs()
    item_id = store.new_item_id()
    event = {
        "id": item_id,
        "kind": KIND_PLANNED,
        "source": "schedule_marker",
        "filename": "",
        "media_path": "",
        "media": [],
        "uploaded_at": now,
        "event_date": day,
        "time_start": _hm_str(start_min),
        "time_end": _hm_str(end_min),
        "color_index": 1,
        "client_batch_id": store.new_item_id(),
        "mime": "text/plain",
        "byte_size": 0,
        "ocr_status": "done",
        "ocr_attempts": 0,
        "ocr_text": "",
        "char_count": 0,
        "struct_status": "skip",
        "struct_meta": {"reason": "unfilled_planned"},
        "text": "",
        "affairs": affairs,
        "schedule_id": schedule_id,
        "schedule_status": STATUS_PLANNED,
    }
    store.append_event(day, event)
    return {
        "ok": True,
        "event_date": day,
        "node": _event_to_timeline_node(event, event_day=day),
        "created": True,
    }


def mark_planned_filled(event: Dict[str, Any], *, body: str) -> Dict[str, Any]:
    patch = {
        "text": body,
        "ocr_text": body,
        "char_count": len(body),
        "schedule_status": STATUS_FILLED,
        "struct_status": "pending",
        "struct_meta": {},
        "kind": KIND_PLANNED,
    }
    return patch


def cancel_planned_from_node(item_id: str, *, event_date: Optional[str] = None) -> Dict[str, Any]:
    day, err = _normalize_event_date(event_date)
    if err:
        day = ""
    iid = str(item_id or "").strip()
    if not iid:
        return {"ok": False, "error": "item_id required"}

    found_day = ""
    found: Optional[Dict[str, Any]] = None
    search_days = [day] if day else []
    search_days.extend(d for d in store.list_event_days() if d not in search_days)
    for d in search_days:
        if not d:
            continue
        for event in store.load_day_events(d):
            if str(event.get("id") or "") == iid:
                found_day, found = d, event
                break
        if found is not None:
            break
    if found is None:
        return {"ok": False, "error": "node not found"}

    sid = str(found.get("schedule_id") or "").strip()
    cancelled_schedule = None
    if sid:
        try:
            cancelled_schedule = schedule_manager.mark_cancelled(sid)
        except Exception as exc:
            logger.warning("cancel schedule %s failed: %s", sid, exc)
    updated = store.update_event(
        found_day,
        iid,
        {
            "schedule_status": STATUS_CANCELLED,
            "struct_status": "skip",
            "struct_meta": {"reason": "cancelled_planned"},
        },
    )
    return {
        "ok": True,
        "event_date": found_day,
        "node": _event_to_timeline_node(updated or found, event_day=found_day),
        "schedule": cancelled_schedule,
        "cancelled": True,
    }


def backfill_pending_schedule_markers(*, limit: int = 80) -> int:
    count = 0
    try:
        pending = schedule_manager.list_all()[: max(1, int(limit))]
    except Exception:
        return 0
    for row in pending:
        try:
            result = upsert_planned_marker(row)
            if result.get("ok") and (result.get("created") or result.get("updated")):
                count += 1
        except Exception:
            continue
    return count


def list_unprocessed_badge_days(
    *,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    backfill: bool = True,
) -> Dict[str, Any]:
    start, err_s = _normalize_event_date(start_date)
    if err_s:
        return {"ok": False, "error": err_s}
    end, err_e = _normalize_event_date(end_date or start_date)
    if err_e:
        return {"ok": False, "error": err_e}
    if end < start:
        start, end = end, start
    try:
        d0 = datetime.strptime(start, "%Y-%m-%d").date()
        d1 = datetime.strptime(end, "%Y-%m-%d").date()
    except Exception:
        return {"ok": False, "error": "invalid date range"}
    if (d1 - d0).days > 62:
        return {"ok": False, "error": "date range too large (max 62 days)"}

    if backfill:
        backfill_pending_schedule_markers()
    badges: Dict[str, int] = {}
    cur = d0
    while cur <= d1:
        day = cur.isoformat()
        n = 0
        for event in store.load_day_events(day):
            if str(event.get("kind") or "") != KIND_PLANNED:
                continue
            if str(event.get("schedule_status") or STATUS_PLANNED) == STATUS_PLANNED:
                n += 1
        if n:
            badges[day] = n
        cur += timedelta(days=1)
    return {"ok": True, "start_date": start, "end_date": end, "badges": badges, "count": sum(badges.values())}


def is_unfilled_planned(item: Dict[str, Any]) -> bool:
    if str(item.get("kind") or "") != KIND_PLANNED:
        return False
    status = str(item.get("schedule_status") or STATUS_PLANNED)
    return status == STATUS_PLANNED


def is_cancelled_planned(item: Dict[str, Any]) -> bool:
    return str(item.get("kind") or "") == KIND_PLANNED and str(item.get("schedule_status") or "") == STATUS_CANCELLED
