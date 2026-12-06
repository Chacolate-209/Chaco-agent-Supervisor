"""Deterministic classification and lookup for supervisor schedule requests.

The supervisor protocol is deliberately small: ``schedule(query, kind?)``.
Creating is the default; editing or cancelling is expressed by mentioning a
stable ``S-xxxxxx`` reference (or, when the model omits it, by the affair/time
the user described).  Everything that must agree on "is this a create, an
edit, or a cancel" imports this module instead of re-deriving it:

- ``schedule_tool`` decides what to do;
- ``action_invariants`` decides whether the "must have a concrete time"
  guardrail applies (it must not apply to edits or cancels).

Keeping one classifier is what prevents the guardrail and the tool from
disagreeing again.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, List, Optional

KIND_SCHEDULE = "schedule"
KIND_WAKE = "wake"
#: Compatibility aliases used by older call sites and tests.
KIND_REMINDER = KIND_SCHEDULE
KIND_TASK = KIND_WAKE
VALID_KINDS = {KIND_SCHEDULE, KIND_WAKE}

INTENT_CREATE = "create"
INTENT_UPDATE = "update"
INTENT_CANCEL = "cancel"

_WAKE_MARKERS = (
    "计划唤醒",
    "到时候看看",
    "到点看看",
    "到时检查",
    "到点检查",
    "必要时继续",
    "到时候继续",
    "定时执行",
    "定时任务",
    "自动执行",
)

#: A new reminder that merely *mentions* cancelling something stays a create.
#: ("明天下午三点提醒我取消会员")
_CREATE_MARKERS = (
    "提醒我",
    "提醒一下",
    "提醒下",
    "帮我提醒",
    "设个提醒",
    "设一个提醒",
    "定个提醒",
    "新建日程",
    "添加日程",
    "创建日程",
    "新建提醒",
    "添加提醒",
    "创建提醒",
    "安排一个日程",
    "设闹钟",
    "定闹钟",
    "到时候提醒",
)

_CANCEL_MARKERS = ("取消", "删除", "删掉", "删了", "撤销", "不用了", "撤掉", "不要了")
_UPDATE_MARKERS = (
    "推迟到",
    "推迟",
    "提前到",
    "提前",
    "调整到",
    "调整为",
    "改到",
    "改成",
    "改期",
    "挪到",
    "换到",
    "改一下",
    "修改",
    "往后延",
    "延后",
)

_REFERENCE_RE = re.compile(r"(?i)(S[-_ ]?[0-9a-f]{4,12})")

_DAY_WORD_RE = re.compile(
    r"(今天|明天|后天|大后天|下周|下下周|本周|这周|"
    r"(?:周|星期|礼拜)[一二三四五六日天]|"
    r"\d{4}[/-]\d{1,2}[/-]\d{1,2}|"
    r"\d{1,2}月\d{1,2}(?:日|号)?)"
)

_TIME_PHRASE_RE = re.compile(
    r"(今天|明天|后天|大后天|下周|下下周|本周|这周|"
    r"(?:周|星期|礼拜)[一二三四五六日天]|"
    r"每天|每日|每周|每星期|工作日|周末|休息日|"
    r"\d{4}[/-]\d{1,2}[/-]\d{1,2}|"
    r"\d{1,2}月\d{1,2}(?:日|号)?|"
    r"\d+\s*(?:分钟|小时|天|周)[后後]?|"
    r"[\d零一二三四五六七八九十两]+\s*点(?:半|一刻|三刻)?|"
    r"\d{1,2}\s*[:：]\s*\d{1,2}|"
    r"早上|早晨|凌晨|上午|中午|午饭|下午|傍晚|晚上|夜里|深夜)"
)

_TARGET_NOISE = (
    "那个", "这个", "那件", "这件", "那条", "这条", "那一次", "这次",
    "请", "帮我", "麻烦", "一下", "的", "了", "吧", "呢", "啊", "呀",
    "把", "将", "给", "日程", "提醒", "计划唤醒", "事情", "事项",
)


@dataclass(frozen=True)
class ScheduleRequest:
    """One classified supervisor request; pure data, no side effects."""

    intent: str = INTENT_CREATE
    kind: str = KIND_SCHEDULE
    reference: str = ""
    #: What the user is pointing at ("取快递", "六点那个", "S-abc123").
    target_text: str = ""
    #: Text after the edit verb ("晚上七点"); used as the new trigger time.
    update_time_text: str = ""

    @property
    def is_mutation(self) -> bool:
        return self.intent in {INTENT_UPDATE, INTENT_CANCEL}


def normalize_text(value: Any) -> str:
    return " ".join(str(value or "").split())


def extract_reference(text: str) -> str:
    match = _REFERENCE_RE.search(str(text or ""))
    return str(match.group(1) if match else "").strip()


def infer_kind(raw_kind: Any, query_text: str) -> str:
    explicit = str(raw_kind or "").strip().lower()
    aliases = {
        "schedule": KIND_SCHEDULE,
        "reminder": KIND_SCHEDULE,
        "remind": KIND_SCHEDULE,
        "calendar": KIND_SCHEDULE,
        "agenda": KIND_SCHEDULE,
        "日程": KIND_SCHEDULE,
        "提醒": KIND_SCHEDULE,
        "wake": KIND_WAKE,
        "planned_wake": KIND_WAKE,
        "task": KIND_WAKE,
        "agent": KIND_WAKE,
        "计划唤醒": KIND_WAKE,
        "唤醒": KIND_WAKE,
    }
    if explicit in aliases:
        return aliases[explicit]
    text = str(query_text or "").strip()
    return KIND_WAKE if any(marker in text for marker in _WAKE_MARKERS) else KIND_SCHEDULE


def _first_marker(text: str, markers: tuple) -> tuple:
    """Return ``(position, marker)`` for the earliest marker, longest on tie."""
    best_position = -1
    best_marker = ""
    for marker in markers:
        position = text.find(marker)
        if position < 0:
            continue
        if best_position < 0 or position < best_position or (
            position == best_position and len(marker) > len(best_marker)
        ):
            best_position = position
            best_marker = marker
    return best_position, best_marker


def _strip_target(text: str) -> str:
    cleaned = normalize_text(text)
    cleaned = cleaned.strip("，,。.!！?？、:：;；（）()[]【】\"'“”‘’ -—~～·")
    for token in _TARGET_NOISE:
        cleaned = cleaned.replace(token, " ")
    return normalize_text(cleaned)


def _split_mutation(text: str, markers: tuple) -> tuple:
    position, marker = _first_marker(text, markers)
    if position < 0:
        return "", ""
    before = text[:position]
    after = text[position + len(marker):]
    return _strip_target(before), _strip_target(after)


def _is_creation_phrase(text: str) -> bool:
    return any(marker in text for marker in _CREATE_MARKERS)


def classify_schedule_request(query: str, kind: Any = None) -> ScheduleRequest:
    """Classify one request without touching storage or the clock.

    Rules, in order:

    1. A stable ``S-xxxxxx`` reference plus an edit/cancel verb is a mutation.
    2. Without a reference, an edit/cancel verb is still a mutation unless the
       sentence is an explicit "remind me to ..." creation.
    3. Everything else is a create.
    """
    text = normalize_text(query)
    resolved_kind = infer_kind(kind, text)
    reference = extract_reference(text)

    if reference:
        if any(marker in text for marker in _CANCEL_MARKERS):
            before, after = _split_mutation(text, _CANCEL_MARKERS)
            return ScheduleRequest(
                intent=INTENT_CANCEL,
                kind=resolved_kind,
                reference=reference,
                target_text=after or before,
            )
        if any(marker in text for marker in _UPDATE_MARKERS):
            update_target, update_time = _split_mutation(text, _UPDATE_MARKERS)
            return ScheduleRequest(
                intent=INTENT_UPDATE,
                kind=resolved_kind,
                reference=reference,
                target_text=update_target,
                update_time_text=update_time,
            )
        return ScheduleRequest(intent=INTENT_CREATE, kind=resolved_kind, reference=reference, target_text=text)

    # An explicit "create a planned wake" is never a mutation: a wake goal may
    # legitimately contain words like 取消/提前 ("六点检查并取消过期订单").
    explicit_kind = str(kind or "").strip().lower()
    if explicit_kind in {"wake", "planned_wake", "task", "agent"}:
        return ScheduleRequest(
            intent=INTENT_CREATE, kind=KIND_WAKE, target_text=text
        )

    if _is_creation_phrase(text):
        return ScheduleRequest(intent=INTENT_CREATE, kind=resolved_kind, target_text=text)

    if any(marker in text for marker in _CANCEL_MARKERS):
        before, after = _split_mutation(text, _CANCEL_MARKERS)
        return ScheduleRequest(
            intent=INTENT_CANCEL,
            kind=resolved_kind,
            target_text=after or before,
        )

    if any(marker in text for marker in _UPDATE_MARKERS):
        target, update_time = _split_mutation(text, _UPDATE_MARKERS)
        return ScheduleRequest(
            intent=INTENT_UPDATE,
            kind=resolved_kind,
            target_text=target,
            update_time_text=update_time,
        )

    return ScheduleRequest(intent=INTENT_CREATE, kind=resolved_kind, target_text=text)


def _has_day_word(text: str) -> bool:
    return bool(_DAY_WORD_RE.search(str(text or "")))


def _clock_matches(moment, clock: tuple) -> bool:
    if moment is None or not clock:
        return False
    hour, minute = int(clock[0]), int(clock[1])
    if moment.minute != minute:
        return False
    return moment.hour in {hour, hour + 12, hour - 12}


def _affair_terms(text: str) -> List[str]:
    cleaned = _TIME_PHRASE_RE.sub(" ", str(text or ""))
    cleaned = re.sub(r"[，,。.!！?？、:：;；（）()\[\]【】\"'“”‘’\-—~～·]", " ", cleaned)
    for token in _TARGET_NOISE:
        cleaned = cleaned.replace(token, " ")
    terms = [term for term in cleaned.split() if len(term) >= 2]
    return terms[:6]


def _candidate_score(row: dict, terms: List[str], clock, day_hint) -> int:
    affair_text = f"{row.get('affairs') or ''} {row.get('agent_task') or ''}"
    score = 0
    if terms:
        hits = sum(1 for term in terms if term in affair_text)
        if not hits:
            return 0
        score += 3 * hits
    try:
        from server.app.core_tool.core.main_manager.schedule_manager import schedule_manager

        moment = schedule_manager._parse_datetime(row.get("date"))
    except Exception:
        moment = None
    if clock and _clock_matches(moment, clock):
        score += 2
    elif clock and not terms:
        # A bare clock that does not match is not a candidate at all.
        return 0
    if day_hint is not None and moment is not None and moment.date() == day_hint.date():
        score += 1
    return score


def find_mutation_candidates(
    request: ScheduleRequest,
    *,
    status: str = "pending",
    limit: int = 5,
) -> List[dict]:
    """Deterministically match future schedules for an un-referenced mutation.

    Matching is intentionally conservative: a unique best match may be acted
    on; zero or several matches must go back to the user for confirmation.
    """
    from server.app.core_tool.core.main_manager.schedule_manager import schedule_manager
    from server.app.core_tool.core.main_manager.schedule_time_parser import (
        extract_clock_time,
        parse_schedule_datetime,
    )

    target = request.target_text or ""
    terms = _affair_terms(target)
    clock = extract_clock_time(target)
    day_hint = parse_schedule_datetime(target) if _has_day_word(target) else None

    scored: List[tuple] = []
    for row in schedule_manager.list_all():
        if str(row.get("status") or "") != status:
            continue
        score = _candidate_score(row, terms, clock, day_hint)
        if score > 0:
            scored.append((score, row))
    if not scored:
        return []
    best = max(score for score, _ in scored)
    winners = [row for score, row in scored if score == best]
    return winners[:limit]


def candidate_summary(row: dict) -> dict:
    from server.app.core_tool.core.main_manager.schedule_manager import schedule_manager

    return {
        "id": str(row.get("id") or ""),
        "display_id": schedule_manager.display_id(row),
        "date": str(row.get("date") or ""),
        "affairs": str(row.get("affairs") or ""),
        "kind": str(row.get("kind") or KIND_SCHEDULE),
    }
