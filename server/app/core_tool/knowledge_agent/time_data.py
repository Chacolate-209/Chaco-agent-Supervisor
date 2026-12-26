"""Date-scoped memory queries.

Time-anchored records are loaded into one shape regardless of where they live:
``account``, ``schedule``, ``diet``, ``location`` and ``dialogue``.  The
internal loaders stay separate because the stores differ, but callers never
select a generic ``structured`` vs ``dialogue`` category.  They select record
kinds when known; otherwise every time source is searched.
"""

from __future__ import annotations

import logging
import re
from datetime import date, timedelta
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from server.app.core_tool.core.main_manager.history_manager import history_manager
from server.app.core_tool.core.main_manager.memory_identity import get_memory_owner_session_id
from server.app.core_tool.core.report_material_collector import (
    collect_account_material,
    collect_location_material,
    collect_schedule_material,
)
from server.app.core_tool.services.diet_utils import get_diet_records

logger = logging.getLogger(__name__)

MAX_DAYS = 31
MAX_RECORDS = 120
LIFE_KINDS = ("account", "schedule", "diet", "location")
TIMELINE_KINDS = ("account", "schedule", "diet", "location", "dialogue")
KIND_LABELS = {
    "account": "账目",
    "schedule": "日程",
    "diet": "饮食",
    "location": "位置",
    "dialogue": "对话",
}

_KIND_ALIASES = {
    "account": "account",
    "accounts": "account",
    "bill": "account",
    "bills": "account",
    "money": "account",
    "finance": "account",
    "账目": "account",
    "记账": "account",
    "账单": "account",
    "花销": "account",
    "花费": "account",
    "收支": "account",
    "schedule": "schedule",
    "schedules": "schedule",
    "calendar": "schedule",
    "reminder": "schedule",
    "reminders": "schedule",
    "日程": "schedule",
    "行程": "schedule",
    "安排": "schedule",
    "待办": "schedule",
    "提醒": "schedule",
    "diet": "diet",
    "meal": "diet",
    "meals": "diet",
    "food": "diet",
    "饮食": "diet",
    "吃饭": "diet",
    "吃什么": "diet",
    "餐": "diet",
    "食物": "diet",
    "餐饮": "diet",
    "location": "location",
    "locations": "location",
    "place": "location",
    "places": "location",
    "位置": "location",
    "行踪": "location",
    "去过": "location",
    "地点": "location",
    "轨迹": "location",
    "dialogue": "dialogue",
    "dialog": "dialogue",
    "chat": "dialogue",
    "chats": "dialogue",
    "conversation": "dialogue",
    "history": "dialogue",
    "对话": "dialogue",
    "聊天": "dialogue",
    "原话": "dialogue",
    "说过": "dialogue",
    "谈话": "dialogue",
}

_DATE_PATTERN = re.compile(
    r"(?P<y1>\d{4})\s*年\s*(?P<m1>\d{1,2})\s*月\s*(?P<d1>\d{1,2})\s*[日号]?"
    r"|(?P<y2>\d{4})[-/.](?P<m2>\d{1,2})[-/.](?P<d2>\d{1,2})"
    r"|(?P<m3>\d{1,2})\s*月\s*(?P<d3>\d{1,2})\s*[日号]?"
)
_WEEKDAY_PATTERN = re.compile(
    r"(?P<prefix>上上|上|本|这|下)?\s*"
    r"(?<![0-9一二两三四五六七八九十])(?P<marker>周|星期|礼拜)\s*"
    r"(?P<day>[一二三四五六日天1-7])"
)
_WEEKDAY_OFFSETS = {
    "一": 0,
    "二": 1,
    "三": 2,
    "四": 3,
    "五": 4,
    "六": 5,
    "日": 6,
    "天": 6,
    "1": 0,
    "2": 1,
    "3": 2,
    "4": 3,
    "5": 4,
    "6": 5,
    "7": 6,
}
_BOUNDED_RECENT_PATTERN = re.compile(
    r"(?:最近|近|过去)\s*([0-9一二两三四五六七八九十百]+)\s*(?:个)?\s*"
    r"(小时|天|日|周|星期|月|年)"
)
_TIME_ONLY_PATTERN = re.compile(r"^\s*(\d{1,2}):(\d{2})(?::(\d{2}))?\s*$")
_CLOCK_PATTERN = re.compile(r"(?<!\d)([01]?\d|2[0-3]):([0-5]\d)(?::([0-5]\d))?(?!\d)")
_DATE_TIME_PATTERN = re.compile(
    r"(?<!\d)(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})"
    r"(?:[ T](\d{1,2}):(\d{2})(?::(\d{2}))?)?"
)
_CJK_OR_WORD = re.compile(r"[^\w\u4e00-\u9fff]+", re.UNICODE)


def _parse_count(value: str) -> int:
    text = str(value or "").strip()
    if text.isdigit():
        return int(text)
    mapping = {
        "一": 1,
        "二": 2,
        "两": 2,
        "三": 3,
        "四": 4,
        "五": 5,
        "六": 6,
        "七": 7,
        "八": 8,
        "九": 9,
    }
    if text in mapping:
        return mapping[text]
    if "十" in text:
        left, right = text.split("十", 1)
        tens = mapping.get(left, 1) if left else 1
        ones = mapping.get(right, 0) if right else 0
        return tens * 10 + ones
    if text == "半":
        return 0
    return 0


def _valid_date(year: int, month: int, day: int) -> Optional[date]:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _find_dates(text: str) -> List[date]:
    today = date.today()
    found: List[date] = []
    for match in _DATE_PATTERN.finditer(str(text or "")):
        if match.group("y1"):
            value = _valid_date(int(match.group("y1")), int(match.group("m1")), int(match.group("d1")))
        elif match.group("y2"):
            value = _valid_date(int(match.group("y2")), int(match.group("m2")), int(match.group("d2")))
        else:
            value = _valid_date(today.year, int(match.group("m3")), int(match.group("d3")))
        if value:
            found.append(value)
    return found


def _find_weekday_dates(text: str) -> List[date]:
    today = date.today()
    monday = today - timedelta(days=today.weekday())
    found: List[date] = []
    for match in _WEEKDAY_PATTERN.finditer(str(text or "")):
        offset = _WEEKDAY_OFFSETS.get(match.group("day"))
        if offset is None:
            continue
        prefix = str(match.group("prefix") or "")
        if prefix == "上上":
            base = monday - timedelta(days=14)
        elif prefix == "上":
            base = monday - timedelta(days=7)
        elif prefix == "下":
            base = monday + timedelta(days=7)
        else:
            base = monday
        found.append(base + timedelta(days=offset))
    return found


def _month_bounds(offset: int, today: date) -> Tuple[date, date]:
    first_this = today.replace(day=1)
    if offset == 0:
        start = first_this
    elif offset < 0:
        start = first_this
        for _ in range(-offset):
            start = (start - timedelta(days=1)).replace(day=1)
    else:
        start = first_this
        for _ in range(offset):
            start = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
    next_start = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
    end = next_start - timedelta(days=1)
    if offset == 0:
        end = min(end, today)
    return start, end


def _extract_date_range(text: str) -> Optional[Tuple[date, date]]:
    raw = str(text or "").strip()
    if not raw:
        return None
    today = date.today()

    dates = _find_dates(raw)
    if dates:
        return (min(dates), max(dates))

    weekdays = _find_weekday_dates(raw)
    if weekdays:
        return (min(weekdays), max(weekdays))

    if "大前天" in raw:
        target = today - timedelta(days=3)
        return target, target
    if "前天" in raw or "前日" in raw:
        target = today - timedelta(days=2)
        return target, target
    if "昨天" in raw or "昨日" in raw or "昨晚" in raw or "昨夜" in raw:
        target = today - timedelta(days=1)
        return target, target
    if "今天" in raw or "今日" in raw or "今晚" in raw or "今早" in raw or "今晨" in raw:
        return today, today

    bounded = _BOUNDED_RECENT_PATTERN.search(raw)
    if bounded:
        count = max(1, _parse_count(bounded.group(1)))
        unit = bounded.group(2)
        if unit in {"天", "日"}:
            return today - timedelta(days=count - 1), today
        if unit in {"周", "星期"}:
            return today - timedelta(days=count * 7 - 1), today
        if unit == "月":
            return today - timedelta(days=count * 30 - 1), today
        if unit == "年":
            return today - timedelta(days=count * 365 - 1), today
        # Hour windows stay within the current day for date-level stores.
        return today, today

    if "上上周" in raw:
        monday = today - timedelta(days=today.weekday())
        start = monday - timedelta(days=14)
        return start, start + timedelta(days=6)
    if "上周" in raw:
        monday = today - timedelta(days=today.weekday())
        start = monday - timedelta(days=7)
        return start, start + timedelta(days=6)
    if "本周" in raw or "这周" in raw:
        start = today - timedelta(days=today.weekday())
        return start, start + timedelta(days=6)
    if "下周" in raw:
        start = today - timedelta(days=today.weekday()) + timedelta(days=7)
        return start, start + timedelta(days=6)

    if "上个月" in raw or "上月" in raw:
        return _month_bounds(-1, today)
    if "下个月" in raw or "下月" in raw:
        return _month_bounds(1, today)
    if "本月" in raw or "这个月" in raw:
        return _month_bounds(0, today)

    return None


def resolve_range_text(value: Any, *, strict: bool = False) -> Tuple[date, date]:
    """Resolve a broad natural-language range without requiring ISO fields."""
    text = str(value or "").strip()
    found = _extract_date_range(text)
    if found:
        return found
    if strict and text:
        raise ValueError("unrecognized date range")
    today = date.today()
    return today, today


def resolve_date_range(
    *,
    date_text: str = "",
    start_date: str = "",
    end_date: str = "",
) -> Tuple[date, date]:
    explicit = _extract_date_range(str(date_text or ""))
    if explicit:
        return explicit
    start_range = _extract_date_range(str(start_date or ""))
    end_range = _extract_date_range(str(end_date or ""))
    start = start_range[0] if start_range else None
    end = end_range[1] if end_range else None
    if start and end:
        return (start, end) if start <= end else (end, start)
    if start:
        return start, start
    if end:
        return end, end
    today = date.today()
    return today, today


def normalize_timeline_kinds(value: Any) -> List[str]:
    raw = value if isinstance(value, (list, tuple, set)) else [value]
    out: List[str] = []
    saw_all = False
    for item in raw:
        text = str(item or "").strip().lower()
        if not text:
            continue
        if text in {"all", "全部", "所有", "anything"}:
            saw_all = True
            continue
        if text in {"structured", "life", "生活数据", "生活记录", "结构化"}:
            for kind in LIFE_KINDS:
                if kind not in out:
                    out.append(kind)
            continue
        kind = _KIND_ALIASES.get(text)
        if kind and kind not in out:
            out.append(kind)
    if saw_all:
        return []
    return out


def normalize_keywords(value: Any) -> List[str]:
    raw = value if isinstance(value, (list, tuple, set)) else [value]
    result: List[str] = []
    seen: set[str] = set()
    for item in raw:
        text = str(item or "").strip()
        if not text:
            continue
        for piece in re.split(r"[\s,，、;；\n]+", text):
            piece = " ".join(piece.split())
            if not piece:
                continue
            key = _normalize_search_text(piece)
            if not key or key in seen:
                continue
            seen.add(key)
            result.append(piece[:80])
            if len(result) >= 8:
                return result
    return result


def normalize_clock(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    match = re.fullmatch(r"(\d{1,2})\s*[:：]\s*(\d{2})(?:\s*[:：]\s*(\d{2}))?", text)
    if match:
        hour, minute = int(match.group(1)), int(match.group(2))
        second = int(match.group(3)) if match.group(3) else None
    else:
        match = re.fullmatch(r"(\d{1,2})\s*点(?:\s*(\d{1,2})\s*分?)?", text)
        if not match:
            return ""
        hour, minute = int(match.group(1)), int(match.group(2) or 0)
        second = None
    if hour > 23 or minute > 59 or (second is not None and second > 59):
        return ""
    return f"{hour:02d}:{minute:02d}" + (f":{second:02d}" if second is not None else "")


def _normalize_search_text(value: Any) -> str:
    return _CJK_OR_WORD.sub("", str(value or "").strip().lower())


def _query_matches(keywords: Sequence[str], text: str) -> bool:
    if not keywords:
        return True
    haystack = _normalize_search_text(text)
    if not haystack:
        return False
    for keyword in keywords:
        needle = _normalize_search_text(keyword)
        if needle and needle in haystack:
            return True
    return False


def _parse_clock_parts(value: Any) -> Optional[Tuple[int, int, Optional[int]]]:
    text = str(value or "").strip()
    match = _CLOCK_PATTERN.search(text)
    if not match:
        return None
    hour = int(match.group(1))
    minute = int(match.group(2))
    second = int(match.group(3)) if match.group(3) else None
    return hour, minute, second


def _clock_matches(raw_time: Any, clock: str) -> bool:
    if not clock:
        return True
    parts = _parse_clock_parts(raw_time)
    if parts is None:
        return False
    hour, minute, second = parts
    if len(clock) == 5:
        return f"{hour:02d}:{minute:02d}" == clock
    if second is None:
        second = 0
    return f"{hour:02d}:{minute:02d}:{second:02d}" == clock


def _record_time(value: Any, fallback_day: str) -> Tuple[str, bool]:
    text = str(value or "").strip().replace("T", " ")
    if not text:
        return f"{fallback_day} 00:00:00", False

    time_only = _TIME_ONLY_PATTERN.match(text)
    if time_only:
        hour = int(time_only.group(1))
        minute = int(time_only.group(2))
        second = int(time_only.group(3) or 0)
        if 0 <= hour <= 23 and 0 <= minute <= 59 and 0 <= second <= 59:
            return f"{fallback_day} {hour:02d}:{minute:02d}:{second:02d}", True
        return f"{fallback_day} 00:00:00", False

    match = _DATE_TIME_PATTERN.search(text)
    if match:
        normalized_day = _valid_date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        day_text = normalized_day.isoformat() if normalized_day else fallback_day
        if match.group(4) is not None:
            hour = int(match.group(4))
            minute = int(match.group(5))
            second = int(match.group(6) or 0)
            if 0 <= hour <= 23 and 0 <= minute <= 59 and 0 <= second <= 59:
                return f"{day_text} {hour:02d}:{minute:02d}:{second:02d}", True
        return f"{day_text} 00:00:00", False

    return f"{fallback_day} 00:00:00", False


def _iter_days(start: date, end: date) -> Iterable[date]:
    current = start
    while current <= end:
        yield current
        current += timedelta(days=1)


def _structured_records(
    start: date,
    end: date,
    *,
    kinds: Sequence[str],
    keywords: Sequence[str],
    clock: str,
    warnings: List[str],
) -> List[Dict[str, Any]]:
    start_text, end_text = start.isoformat(), end.isoformat()
    records: List[Dict[str, Any]] = []

    def add(day: str, kind: str, raw_time: Any, text: str, **extra: Any) -> None:
        text = str(text or "").strip()
        if not text:
            return
        if not _query_matches(keywords, text):
            return
        if clock and not _clock_matches(raw_time, clock):
            return
        record_time, _has_time = _record_time(raw_time, day)
        records.append(
            {
                "date": day,
                "time": record_time,
                "source": kind,
                "kind": kind,
                "text": text[:1600],
                **extra,
            }
        )

    if "account" in kinds:
        try:
            account_materials = collect_account_material(start_text, end_text)
        except Exception as exc:  # pragma: no cover - defensive around stores
            logger.debug("account material load failed", exc_info=True)
            account_materials = {}
            warnings.append(f"account: {exc}")
        for day, items in (account_materials.get("records_by_date") or {}).items():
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

    if "schedule" in kinds:
        try:
            schedule_materials = collect_schedule_material(start_text, end_text)
        except Exception as exc:  # pragma: no cover - defensive around stores
            logger.debug("schedule material load failed", exc_info=True)
            schedule_materials = {}
            warnings.append(f"schedule: {exc}")
        for day, items in (schedule_materials.get("items_by_date") or {}).items():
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

    if "diet" in kinds:
        for day in _iter_days(start, end):
            day_text = day.isoformat()
            try:
                diet_rows = get_diet_records(day_text) or []
            except Exception as exc:  # pragma: no cover - defensive around json files
                logger.debug("diet material load failed for %s", day_text, exc_info=True)
                warnings.append(f"diet {day_text}: {exc}")
                continue
            for item in diet_rows:
                if not isinstance(item, dict):
                    continue
                name = str(item.get("name") or "").strip()
                if not name:
                    continue
                meal = str(item.get("meal_type") or "").strip()
                text = f"{meal}：{name}" if meal else name
                add(day_text, "diet", item.get("time") or "", text, meal_type=meal)

    if "location" in kinds:
        try:
            location_materials = collect_location_material(start_text, end_text)
        except Exception as exc:  # pragma: no cover - defensive around stores
            logger.debug("location material load failed", exc_info=True)
            location_materials = {}
            warnings.append(f"location: {exc}")
        for day, items in (location_materials.get("items_by_date") or {}).items():
            for item in items or []:
                if not isinstance(item, dict):
                    continue
                name = str(item.get("name") or "").strip()
                if not name:
                    continue
                add(str(day), "location", item.get("timestamp") or item.get("time") or "",
                    f"到过 {name}", location_name=name)

    return records


def _dialogue_records(
    start: date,
    end: date,
    *,
    keywords: Sequence[str],
    clock: str,
    conversation_id: Optional[str],
    warnings: List[str],
) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    for day in _iter_days(start, end):
        day_text = day.isoformat()
        try:
            rows = history_manager.get_daily_records_by_date(
                day_text,
                session_id=get_memory_owner_session_id(),
                conversation_id=conversation_id,
            )
        except Exception as exc:  # pragma: no cover - defensive around SQLite
            logger.debug("dialogue load failed for %s", day_text, exc_info=True)
            warnings.append(f"dialogue {day_text}: {exc}")
            continue
        for row in rows or []:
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
            if not text or not _query_matches(keywords, text):
                continue
            raw_time = row.get("timestamp") or ""
            if clock and not _clock_matches(raw_time, clock):
                continue
            record_time, _has_time = _record_time(raw_time, day_text)
            records.append(
                {
                    "date": day_text,
                    "time": record_time,
                    "source": "dialogue",
                    "kind": "dialogue",
                    "text": text[:2400],
                    "conversation_id": row.get("conversation_id") or "",
                    "session_id": row.get("session_id") or "",
                    "client_type": row.get("client_type") or "",
                    "record_id": row.get("id"),
                }
            )
    return records


def _kinds_from_legacy_sources(value: Any) -> List[str]:
    raw = value if isinstance(value, (list, tuple, set)) else [value]
    out: List[str] = []
    for item in raw:
        text = str(item or "").strip().lower()
        if text == "structured":
            for kind in LIFE_KINDS:
                if kind not in out:
                    out.append(kind)
        elif text == "dialogue":
            if "dialogue" not in out:
                out.append("dialogue")
        elif text in {"all", "全部", "所有"}:
            return []
    return out


def search_time_data(
    *,
    date_text: str = "",
    start_date: str = "",
    end_date: str = "",
    kinds: Any = None,
    keywords: Any = None,
    clock: str = "",
    query: str = "",
    sources: Any = None,
    conversation_id: Optional[str] = None,
) -> Dict[str, Any]:
    warnings: List[str] = []
    start, end = resolve_date_range(
        date_text=date_text,
        start_date=start_date,
        end_date=end_date,
    )
    if (end - start).days + 1 > MAX_DAYS:
        end = start + timedelta(days=MAX_DAYS - 1)
        warnings.append(f"时间范围超过 {MAX_DAYS} 天，已截断为 {start.isoformat()} ~ {end.isoformat()}。")

    selected_kinds = normalize_timeline_kinds(kinds)
    if not selected_kinds and sources is not None:
        selected_kinds = _kinds_from_legacy_sources(sources)
    if not selected_kinds:
        selected_kinds = list(TIMELINE_KINDS)

    if keywords is None:
        keyword_list = normalize_keywords(query)
    else:
        keyword_list = normalize_keywords(keywords)
    normalized_clock = normalize_clock(clock)
    if clock and not normalized_clock:
        warnings.append(f"无法识别时刻 {clock!r}，已按无时刻过滤处理。")

    records: List[Dict[str, Any]] = []
    life_kinds = [kind for kind in selected_kinds if kind in LIFE_KINDS]
    if life_kinds:
        records.extend(
            _structured_records(
                start,
                end,
                kinds=life_kinds,
                keywords=keyword_list,
                clock=normalized_clock,
                warnings=warnings,
            )
        )
    if "dialogue" in selected_kinds:
        records.extend(
            _dialogue_records(
                start,
                end,
                keywords=keyword_list,
                clock=normalized_clock,
                conversation_id=conversation_id,
                warnings=warnings,
            )
        )

    records.sort(key=lambda item: (str(item.get("time") or ""), str(item.get("source") or "")))
    if len(records) > MAX_RECORDS:
        records = records[-MAX_RECORDS:]
        warnings.append(f"命中记录超过 {MAX_RECORDS} 条，已保留最近的 {MAX_RECORDS} 条。")

    structured_count = sum(1 for item in records if str(item.get("kind") or "") != "dialogue")
    dialogue_count = sum(1 for item in records if str(item.get("kind") or "") == "dialogue")
    kind_counts: Dict[str, int] = {}
    for kind in TIMELINE_KINDS:
        count = sum(1 for item in records if str(item.get("kind") or "") == kind)
        if count:
            kind_counts[kind] = count
    date_label = start.isoformat() if start == end else f"{start.isoformat()} ~ {end.isoformat()}"
    parts = [f"{KIND_LABELS[kind]} {count} 条" for kind, count in kind_counts.items()]
    summary = (
        f"时间查询 {date_label}：{'，'.join(parts)}。"
        if parts
        else f"时间查询 {date_label}：没有可用记录。"
    )
    return {
        "query": str(query or "").strip(),
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "kinds": list(selected_kinds),
        "keywords": keyword_list,
        "clock": normalized_clock,
        "records": records,
        "structured_count": structured_count,
        "dialogue_count": dialogue_count,
        "kind_counts": kind_counts,
        "warnings": warnings,
        "summary": summary,
    }


__all__ = [
    "LIFE_KINDS",
    "TIMELINE_KINDS",
    "KIND_LABELS",
    "MAX_DAYS",
    "MAX_RECORDS",
    "resolve_date_range",
    "resolve_range_text",
    "normalize_timeline_kinds",
    "normalize_keywords",
    "normalize_clock",
    "search_time_data",
]
