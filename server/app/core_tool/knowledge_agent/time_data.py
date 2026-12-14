"""Date-scoped memory queries.

This module deliberately does not use semantic ranking.  It answers "what
happened / what was recorded / what was said on these dates" by reading the
time stores directly.  Long-term fact matching lives in ``memory_search``.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from server.app.core_tool.core.main_manager.history_manager import history_manager
from server.app.core_tool.core.main_manager.memory_identity import get_memory_owner_session_id
from server.app.core_tool.core.report_material_collector import collect_time_event_materials

MAX_DAYS = 31
MAX_RECORDS = 120
VALID_SOURCES = {"structured", "dialogue"}


def _iso_date(value: Any) -> Optional[date]:
    text = str(value or "").strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d"):
        try:
            return datetime.strptime(text[:10], fmt).date()
        except ValueError:
            continue
    return None


def _relative_date(text: str) -> Optional[date]:
    today = date.today()
    normalized = str(text or "").strip().lower()
    if not normalized:
        return None
    if "前天" in normalized or normalized == "day before yesterday":
        return today - timedelta(days=2)
    if "昨天" in normalized or "昨日" in normalized or normalized == "yesterday":
        return today - timedelta(days=1)
    if "今天" in normalized or "今日" in normalized or normalized == "today":
        return today
    return None


def resolve_date_range(
    *,
    date_text: str = "",
    start_date: str = "",
    end_date: str = "",
) -> Tuple[date, date]:
    explicit = _iso_date(date_text) or _relative_date(date_text)
    start = _iso_date(start_date) or _relative_date(start_date)
    end = _iso_date(end_date) or _relative_date(end_date)
    if explicit:
        return explicit, explicit
    if start and end:
        if end < start:
            start, end = end, start
        return start, end
    if start:
        return start, start
    if end:
        return end, end
    return date.today(), date.today()


def _iter_days(start: date, end: date) -> Iterable[date]:
    current = start
    while current <= end:
        yield current
        current += timedelta(days=1)


def _normalize_sources(value: Any) -> List[str]:
    raw = value if isinstance(value, (list, tuple, set)) else [value]
    out: List[str] = []
    for item in raw:
        text = str(item or "").strip().lower()
        if text == "all":
            return ["structured", "dialogue"]
        if text in VALID_SOURCES and text not in out:
            out.append(text)
    return out or ["structured", "dialogue"]


def _query_matches(query: str, text: str) -> bool:
    needle = "".join(str(query or "").lower().split())
    haystack = "".join(str(text or "").lower().split())
    if not needle:
        return True
    return needle in haystack


def _time_text(value: Any, fallback_date: str) -> str:
    text = str(value or "").strip()
    if len(text) >= 19:
        return text[:19]
    if len(text) >= 10:
        return text[:10] + " 00:00:00"
    return fallback_date + " 00:00:00"


def _structured_records(
    start: date,
    end: date,
    *,
    query: str,
) -> List[Dict[str, Any]]:
    materials = collect_time_event_materials(start.isoformat(), end.isoformat())
    records: List[Dict[str, Any]] = []

    def add(day: str, source: str, time_text: str, text: str, **extra: Any) -> None:
        if not text.strip() or not _query_matches(query, text):
            return
        records.append({
            "date": day,
            "time": _time_text(time_text, day),
            "source": f"structured:{source}",
            "text": text.strip()[:1600],
            **extra,
        })

    for day, items in (materials.get("account", {}).get("records_by_date") or {}).items():
        for item in items or []:
            if not isinstance(item, dict):
                continue
            amount = item.get("amount")
            direction = str(item.get("direction") or "expense")
            category = str(item.get("category") or "").strip()
            label = "收入" if direction == "income" else "支出"
            text = f"{label} {amount} 元"
            if category:
                text += f"（{category}）"
            if item.get("note"):
                text += f"：{item.get('note')}"
            add(str(day), "account", item.get("time") or item.get("timestamp") or "", text,
                amount=amount, direction=direction, category=category)

    for day, items in (materials.get("schedule", {}).get("items_by_date") or {}).items():
        for item in items or []:
            if not isinstance(item, dict):
                continue
            affairs = str(item.get("affairs") or item.get("title") or "").strip()
            if not affairs:
                continue
            status = str(item.get("status") or "").strip()
            text = affairs + (f"（{status}）" if status else "")
            add(str(day), "schedule", item.get("completed_at") or item.get("date") or "", text,
                status=status, schedule_id=item.get("id"))

    for day, items in (materials.get("diet", {}).get("items_by_date") or {}).items():
        for item in items or []:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            if not name:
                continue
            meal = str(item.get("meal_type") or "").strip()
            text = f"{meal}：{name}" if meal else name
            add(str(day), "diet", item.get("time") or "", text, meal_type=meal)

    for day, items in (materials.get("location", {}).get("items_by_date") or {}).items():
        for item in items or []:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            if not name:
                continue
            add(str(day), "location", item.get("timestamp") or item.get("time") or "", f"到过 {name}",
                location_name=name)

    return records


def _dialogue_records(
    start: date,
    end: date,
    *,
    query: str,
    conversation_id: str | None = None,
) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    for day in _iter_days(start, end):
        day_text = day.isoformat()
        rows = history_manager.get_daily_records_by_date(
            day_text, session_id=get_memory_owner_session_id(), conversation_id=conversation_id,
        )
        for row in rows:
            if not isinstance(row, dict):
                continue
            user_input = str(row.get("user_input") or "").strip()
            assistant = str(row.get("assistant_response") or "").strip()
            text = "\n".join(
                part for part in (
                    f"用户：{user_input}" if user_input else "",
                    f"助手：{assistant}" if assistant else "",
                ) if part
            )
            if not text or not _query_matches(query, text):
                continue
            records.append({
                "date": day_text,
                "time": _time_text(row.get("timestamp"), day_text),
                "source": "dialogue",
                "text": text[:2400],
                "conversation_id": row.get("conversation_id") or "",
                "session_id": row.get("session_id") or "",
                "client_type": row.get("client_type") or "",
                "record_id": row.get("id"),
            })
    return records




def resolve_range_text(value: Any, *, strict: bool = False) -> Tuple[date, date]:
    """Resolve a broad natural-language range without requiring ISO fields."""
    text = str(value or "").strip()
    dates = re.findall(r"\d{4}[-/.]\d{1,2}[-/.]\d{1,2}", text)
    if len(dates) >= 2:
        start = _iso_date(dates[0])
        end = _iso_date(dates[-1])
        if start and end:
            return (start, end) if start <= end else (end, start)
        if strict:
            raise ValueError("invalid date range")
    explicit = _iso_date(dates[0] if strict and dates else text)
    if explicit:
        return explicit, explicit
    today = date.today()
    normalized = text.lower()
    if "前天" in normalized:
        target = today - timedelta(days=2)
        return target, target
    if "昨天" in normalized or "昨日" in normalized:
        target = today - timedelta(days=1)
        return target, target
    if "今天" in normalized or "今日" in normalized:
        return today, today
    if "上周" in normalized:
        this_monday = today - timedelta(days=today.weekday())
        start = this_monday - timedelta(days=7)
        return start, start + timedelta(days=6)
    if "本周" in normalized or "这周" in normalized:
        start = today - timedelta(days=today.weekday())
        return start, start + timedelta(days=6)
    if "最近一周" in normalized or "近一周" in normalized:
        return today - timedelta(days=6), today
    if "上个月" in normalized:
        first_this_month = today.replace(day=1)
        end = first_this_month - timedelta(days=1)
        return end.replace(day=1), end
    if "本月" in normalized or "这个月" in normalized:
        return today.replace(day=1), today
    if "最近一个月" in normalized or "近一个月" in normalized:
        return today - timedelta(days=29), today
    if strict and text:
        raise ValueError("unrecognized date range")
    return today, today


def search_time_data(
    *,
    date_text: str = "",
    start_date: str = "",
    end_date: str = "",
    sources: Any = "all",
    query: str = "",
    conversation_id: str | None = None,
) -> Dict[str, Any]:
    start, end = resolve_date_range(
        date_text=date_text,
        start_date=start_date,
        end_date=end_date,
    )
    if (end - start).days + 1 > MAX_DAYS:
        end = start + timedelta(days=MAX_DAYS - 1)
    selected_sources = _normalize_sources(sources)
    records: List[Dict[str, Any]] = []
    warnings: List[str] = []
    if "structured" in selected_sources:
        try:
            records.extend(_structured_records(start, end, query=query))
        except Exception as exc:
            warnings.append(f"structured: {exc}")
    if "dialogue" in selected_sources:
        try:
            records.extend(_dialogue_records(start, end, query=query, conversation_id=conversation_id))
        except Exception as exc:
            warnings.append(f"dialogue: {exc}")
    records.sort(key=lambda item: (str(item.get("time") or ""), str(item.get("source") or "")))
    records = records[:MAX_RECORDS]
    structured_count = sum(1 for item in records if str(item.get("source") or "").startswith("structured:"))
    dialogue_count = sum(1 for item in records if str(item.get("source") or "") == "dialogue")
    date_label = start.isoformat() if start == end else f"{start.isoformat()} ~ {end.isoformat()}"
    summary = (
        f"时间查询 {date_label}：结构化记录 {structured_count} 条，"
        f"对话记录 {dialogue_count} 条。"
    )
    if not records:
        summary = f"时间查询 {date_label}：没有可用记录。"
    return {
        "query": str(query or "").strip(),
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "sources": selected_sources,
        "records": records,
        "structured_count": structured_count,
        "dialogue_count": dialogue_count,
        "warnings": warnings,
        "summary": summary,
    }


__all__ = ["resolve_date_range", "resolve_range_text", "search_time_data"]
