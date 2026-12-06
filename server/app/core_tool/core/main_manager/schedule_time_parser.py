"""Deterministic parsing for personal schedule times.

A calendar write needs stricter behaviour than a general conversational time
parser: it must not silently invent a clock time or depend on a planner
paraphrasing the user's original request.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Optional, Tuple
from zoneinfo import ZoneInfo


SCHEDULE_TIMEZONE = ZoneInfo("Asia/Shanghai")

_CHINESE_NUMBERS = {
    "零": 0, "一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
    "六": 6, "七": 7, "八": 8, "九": 9, "十": 10, "两": 2,
}
_WEEKDAYS = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}
_PERIOD_RE = re.compile(r"早上|早晨|凌晨|上午|中午|午饭|下午|傍晚|晚上|夜里|深夜")
_CLOCK_COLON_RE = re.compile(r"(?<!\d)(\d{1,2})\s*[:：]\s*(\d{1,2})(?!\d)")
_CLOCK_DIAN_RE = re.compile(
    r"(?P<hour>\d{1,2}|[零一二三四五六七八九十两]+)\s*点"
    r"(?:(?P<half>半)|(?P<minute>\d{1,2}|[零一二三四五六七八九十两]+)\s*(?:分)?)?"
)
_DURATION_RE = re.compile(r"(\d+|[零一二三四五六七八九十两]+)\s*(分钟|小时|天|周)[后後]")
_ISO_DATE_RE = re.compile(r"(?<!\d)(\d{4})[/-](\d{1,2})[/-](\d{1,2})(?!\d)")
_CHINESE_DATE_RE = re.compile(r"(?<!\d)(?:(\d{4})年)?(\d{1,2})月(\d{1,2})(?:日|号)?")
_WEEKDAY_RE = re.compile(r"(?:(下下|下|本|这|上)?(?:周|星期|礼拜))([一二三四五六日天])")


def schedule_now() -> datetime:
    """Return a naive local datetime for the persisted schedule format."""
    return datetime.now(SCHEDULE_TIMEZONE).replace(tzinfo=None)


def _coerce_now(now: Optional[datetime]) -> datetime:
    if now is None:
        return schedule_now()
    if now.tzinfo is not None:
        return now.astimezone(SCHEDULE_TIMEZONE).replace(tzinfo=None)
    return now.replace(tzinfo=None)


def _chinese_number(value: str) -> Optional[int]:
    if value.isdigit():
        return int(value)
    if value in _CHINESE_NUMBERS:
        return _CHINESE_NUMBERS[value]
    if value.startswith("十"):
        return 10 + _CHINESE_NUMBERS.get(value[1:], 0)
    if value.endswith("十"):
        return _CHINESE_NUMBERS.get(value[:-1], 1) * 10
    if "十" in value:
        left, right = value.split("十", 1)
        return _CHINESE_NUMBERS.get(left, 1) * 10 + _CHINESE_NUMBERS.get(right, 0)
    return None


def extract_clock_time(text: str) -> Optional[Tuple[int, int]]:
    """Extract an explicit clock time; a period alone is deliberately invalid."""
    raw = str(text or "").strip()
    if not raw:
        return None

    match = _CLOCK_COLON_RE.search(raw)
    if match:
        hour, minute = (int(part) for part in match.groups())
    else:
        match = _CLOCK_DIAN_RE.search(raw)
        if not match:
            return None
        hour = _chinese_number(match.group("hour"))
        if hour is None:
            return None
        if match.group("half"):
            minute = 30
        elif match.group("minute"):
            minute = _chinese_number(match.group("minute"))
            if minute is None:
                return None
        else:
            minute = 0

    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None

    period_match = _PERIOD_RE.search(raw)
    period = period_match.group(0) if period_match else ""
    if not period and ("今晚" in raw or "明晚" in raw):
        period = "晚上"
    elif not period and ("今早" in raw or "明早" in raw):
        period = "早上"
    if period in {"下午", "傍晚", "晚上", "夜里", "深夜"} and hour < 12:
        hour += 12
    elif period == "凌晨" and hour == 12:
        hour = 0
    elif period in {"中午", "午饭"} and 1 <= hour < 11:
        hour += 12

    return (hour, minute) if 0 <= hour <= 23 else None


def has_explicit_clock_time(text: str) -> bool:
    return extract_clock_time(text) is not None


def _parse_duration(text: str, now: datetime) -> Optional[datetime]:
    match = _DURATION_RE.search(text)
    if not match:
        return None
    amount = _chinese_number(match.group(1))
    if amount is None or amount <= 0:
        return None
    unit = match.group(2)
    delta = {
        "分钟": timedelta(minutes=amount),
        "小时": timedelta(hours=amount),
        "天": timedelta(days=amount),
        "周": timedelta(weeks=amount),
    }[unit]
    return (now + delta).replace(second=0, microsecond=0)


def _parse_date(text: str, now: datetime) -> tuple[Optional[datetime], bool]:
    """Return a day and whether the user explicitly named that day."""
    iso_match = _ISO_DATE_RE.search(text)
    if iso_match:
        year, month, day = (int(part) for part in iso_match.groups())
        return datetime(year, month, day), True

    chinese_match = _CHINESE_DATE_RE.search(text)
    if chinese_match:
        year_text, month_text, day_text = chinese_match.groups()
        year = int(year_text) if year_text else now.year
        candidate = datetime(year, int(month_text), int(day_text))
        if not year_text and candidate.date() < now.date():
            candidate = candidate.replace(year=year + 1)
        return candidate, True

    if "大后天" in text:
        return now + timedelta(days=3), True
    if "后天" in text:
        return now + timedelta(days=2), True
    if "明天" in text:
        return now + timedelta(days=1), True
    if "明晚" in text or "明早" in text:
        return now + timedelta(days=1), True
    if "今天" in text or "今晚" in text:
        return now, True

    weekday_match = _WEEKDAY_RE.search(text)
    if weekday_match:
        qualifier, weekday_token = weekday_match.groups()
        weekday = _WEEKDAYS[weekday_token]
        monday = now - timedelta(days=now.weekday())
        week_offset = {"下下": 14, "下": 7, "上": -7}.get(qualifier, 0)
        return monday + timedelta(days=week_offset + weekday), True

    # "下周下午三点" names a range, not a day.  Do not turn it into a
    # same-day reminder merely because it also contains a clock time.
    if re.search(r"下下周|下周|上周|本周|这周", text):
        return None, True

    return None, False


def parse_schedule_datetime(text: str, *, now: Optional[datetime] = None) -> Optional[datetime]:
    """Parse one precise schedule occurrence without inventing a time of day.

    A bare clock such as ``9点`` means the next occurrence of that time.  An
    explicitly named past day remains past so the caller can ask the user for
    clarification instead of silently moving the event.
    """
    raw = str(text or "").strip()
    current = _coerce_now(now)
    if not raw:
        return None

    duration = _parse_duration(raw, current)
    if duration is not None:
        return duration

    clock = extract_clock_time(raw)
    if clock is None:
        return None
    hour, minute = clock

    try:
        day, explicit_day = _parse_date(raw, current)
    except ValueError:
        return None
    if day is None:
        if explicit_day:
            return None
        candidate = current.replace(hour=hour, minute=minute, second=0, microsecond=0)
        return candidate if candidate > current else candidate + timedelta(days=1)

    candidate = day.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if not explicit_day:
        return candidate if candidate > current else candidate + timedelta(days=1)
    return candidate
