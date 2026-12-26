"""Internal query planning for fact search and time-scoped memory.

The supervisor only supplies a natural-language question (and an optional broad
range for timeline questions).  This module turns that into bounded internal
subqueries with categories, keywords, record kinds and a concrete date window.
It is the only place that knows the retrieval taxonomy.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Dict, List, Sequence

from server.app.core_tool.core.chat_llm import Chat_llm_json
from server.app.core_tool.core.memory_domains import (
    ALL_SUBCATEGORIES,
    VALID_DOMAINS,
    normalize_domain,
    normalize_subcategory,
)
from .time_data import (
    TIMELINE_KINDS,
    normalize_clock,
    normalize_keywords,
    normalize_timeline_kinds,
    resolve_range_text,
)


@dataclass
class FactSubquery:
    query: str
    domains: List[str] = field(default_factory=list)
    subcategories: List[str] = field(default_factory=list)


@dataclass
class TimelineSubquery:
    keywords: List[str] = field(default_factory=list)
    kinds: List[str] = field(default_factory=list)
    clock: str = ""


@dataclass
class TimelinePlan:
    start_date: date
    end_date: date
    subqueries: List[TimelineSubquery] = field(default_factory=list)
    scope: str = "current"
    scope_reason: str = ""


def _text(value: Any, limit: int = 320) -> str:
    return " ".join(str(value or "").strip().split())[:limit]


def _as_list(value: Any) -> List[str]:
    if isinstance(value, (list, tuple, set)):
        return [str(item).strip() for item in value if str(item).strip()]
    text = str(value or "").strip()
    return [text] if text else []


def _parse_json(raw: Any) -> Dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    text = str(raw or "").strip()
    match = re.search(r"\{[\s\S]*\}", text)
    if not match:
        return {}
    import json
    try:
        value = json.loads(match.group(0))
    except Exception:
        return {}
    return value if isinstance(value, dict) else {}


def plan_fact_subqueries(question: str, *, limit: int = 4) -> List[FactSubquery]:
    question = _text(question, 1200)
    if not question:
        return []
    prompt = f"""
你是长期事实检索的查询规划器。主管只会给你一个完整问题，不提供分类字段。
请把问题拆成 0-4 个互补的检索子问题；每个子问题明确它要查的事实类别。

分类：
- domain: event（发生的事）、preference（稳定偏好/约束/习惯）、resource（资料线索）
- subcategory:
  event: event, plan, temporary_state, person_context, project_event
  preference: preference, constraint, routine, aversion, goal, practice
  resource: resource

要求：
1. 子问题合起来覆盖原问题，不增加原问题没有的假设。
2. 一个子问题只查一个方面；简单问题可以只返回一个。
3. 子问题里保留对象、关键词、限定条件和用户对证据的要求。
4. 分类是内部排序提示，不是过滤条件。不确定类别时 domains/subcategories 留空，不要为了分类而分类。
5. 这是事实检索，不处理具体日期范围、会话记录或生活数据库。
6. 只返回 JSON：
{{"subqueries":[{{"query":"...","domains":["preference"],"subcategories":["constraint"]}}]}}

用户问题：{question}
""".strip()
    try:
        parsed = _parse_json(Chat_llm_json(message="", prompt=prompt, flag=0))
    except Exception:
        parsed = {}

    result: List[FactSubquery] = []
    seen: set[str] = set()
    for raw in parsed.get("subqueries") or []:
        if not isinstance(raw, dict):
            continue
        sub_query = _text(raw.get("query") or raw.get("question"), 400)
        key = "".join(sub_query.lower().split())
        if not key or key in seen:
            continue
        domains = [
            normalize_domain(item)
            for item in _as_list(raw.get("domains") or raw.get("domain"))
            if normalize_domain(item) in VALID_DOMAINS
        ]
        subcategories = [
            normalize_subcategory(item)
            for item in _as_list(raw.get("subcategories") or raw.get("subcategory"))
            if normalize_subcategory(item) in ALL_SUBCATEGORIES
        ]
        seen.add(key)
        result.append(
            FactSubquery(
                query=sub_query,
                domains=list(dict.fromkeys(domains)),
                subcategories=list(dict.fromkeys(subcategories)),
            )
        )
        if len(result) >= max(1, int(limit)):
            break
    return result or [FactSubquery(query=question)]


# ---------------------------------------------------------------------------
# Timeline query planning
# ---------------------------------------------------------------------------

_CURRENT_SCOPE_MARKERS = (
    "当前会话",
    "当前对话",
    "本会话",
    "本对话",
    "这个会话",
    "这个对话",
    "本次会话",
    "本次对话",
    "本次聊天",
    "这个聊天",
)
_ALL_SCOPE_MARKERS = (
    "所有会话",
    "全部会话",
    "所有对话",
    "全部对话",
    "跨会话",
    "跨对话",
    "历史记录",
    "历史对话",
    "全部历史",
    "所有历史",
    "所有聊天",
    "全部聊天",
)
_SPECIFIC_TIME_PATTERNS = (
    re.compile(r"(?<!\d)\d{4}\s*年(?:\s*\d{1,2}\s*月)?"),
    re.compile(r"(?<!\d)\d{4}\s*[-/.]\s*\d{1,2}\s*[-/.]\s*\d{1,2}"),
    re.compile(r"(?<!\d)\d{1,2}\s*月\s*\d{1,2}\s*(?:日|号)?"),
    re.compile(r"(?:上|本|这|下|上上)?(?:周|星期|礼拜)\s*[一二三四五六日天1-7]"),
    re.compile(r"(?:最近|近|过去)\s*[0-9一二两三四五六七八九十百]+\s*(?:个)?\s*(?:小时|天|日|周|星期|月|年)"),
    re.compile(r"\d{1,2}\s*[:：]\s*\d{2}"),
    re.compile(r"\d{1,2}\s*点"),
)
_SPECIFIC_TIME_TERMS = (
    "今天",
    "今日",
    "今晚",
    "今早",
    "今晨",
    "昨天",
    "昨日",
    "昨晚",
    "昨夜",
    "前天",
    "前日",
    "大前天",
    "本周",
    "这周",
    "上周",
    "下周",
    "本月",
    "这个月",
    "上个月",
    "上月",
    "下个月",
    "下月",
    "去年",
    "今年",
    "前年",
    "明年",
    "上周末",
    "这周末",
    "本周末",
    "下周末",
)
_VAGUE_TIME_TERMS = (
    "最近",
    "近期",
    "近来",
    "这几天",
    "这些天",
    "前几天",
    "前些天",
    "前些日子",
    "前段时间",
    "前阵子",
    "这阵子",
    "那阵子",
    "那段时间",
    "这段时间",
    "过去",
    "以前",
    "之前",
    "从前",
    "当时",
    "那时",
    "上次",
    "上回",
    "刚才",
    "刚刚",
    "方才",
    "很久以前",
    "很久前",
)
_FALLBACK_STOP_PHRASES = (
    "昨天晚上",
    "昨天下午",
    "今天上午",
    "今天下午",
    "今天早上",
    "前天",
    "昨天",
    "昨日",
    "今天",
    "今晚",
    "今早",
    "上周",
    "本周",
    "这周",
    "最近",
    "过去",
    "当时",
    "那天",
    "当天",
    "说了什么",
    "做过什么",
    "干了什么",
    "发生了什么",
    "怎么样",
    "怎么",
    "什么",
    "哪些",
    "哪里",
    "哪个",
    "如何",
    "为什么",
    "有没有",
    "是不是",
    "查一下",
    "查询",
    "看看",
    "看一下",
    "以及",
    "还有",
    "顺便",
    "我们",
    "我在",
    "我的",
    "的事",
    "事情",
    "内容",
    "记录",
)


def _has_specific_time_reference(text: str) -> bool:
    if any(pattern.search(text) for pattern in _SPECIFIC_TIME_PATTERNS):
        return True
    return any(term in text for term in _SPECIFIC_TIME_TERMS)


def _has_vague_time_reference(text: str) -> bool:
    return any(term in text for term in _VAGUE_TIME_TERMS)


def infer_timeline_scope(question: str, range_text: str = "") -> tuple[str, str]:
    """Return ``(scope, reason)`` for a timeline query.

    Specific, bounded time references search every conversation.  Vague or
    anaphoric ones (最近 / 以前 / 当时) stay in the current conversation.  The
    original question controls when it contains a time expression; a concrete
    ``range`` is only used when the question has none.  Explicit phrases such as
    "当前会话" / "所有会话" always win.
    """
    query = str(question or "")
    range_value = str(range_text or "")
    if any(marker in query for marker in _CURRENT_SCOPE_MARKERS):
        return "current", "explicit_current"
    if any(marker in query for marker in _ALL_SCOPE_MARKERS):
        return "all", "explicit_all"

    if _has_specific_time_reference(query):
        return "all", "query_specific_time"
    if _has_vague_time_reference(query):
        return "current", "query_vague_time"

    if _has_specific_time_reference(range_value):
        return "all", "range_specific_time"
    if _has_vague_time_reference(range_value):
        return "current", "range_vague_time"
    return "current", "no_time_reference"


def _fallback_timeline_keywords(question: str) -> List[str]:
    text = str(question or "")
    for phrase in sorted(_FALLBACK_STOP_PHRASES, key=len, reverse=True):
        text = text.replace(phrase, " ")
    tokens = re.findall(r"[A-Za-z0-9_]{2,}|[\u4e00-\u9fff]{2,}", text)
    result: List[str] = []
    seen: set[str] = set()
    for token in tokens:
        if token in seen:
            continue
        seen.add(token)
        result.append(token)
        if len(result) >= 4:
            break
    return result


def _split_kind_keywords(keywords: Sequence[str]) -> tuple[List[str], List[str]]:
    """Pull category words such as 账目/日程 out of keyword lists.

    Planner models occasionally put a record category into ``keywords``.  That
    never appears in the rendered record text, so move it to the kind filter.
    """
    remaining: List[str] = []
    extra_kinds: List[str] = []
    for keyword in keywords:
        mapped = normalize_timeline_kinds(keyword)
        if mapped:
            for kind in mapped:
                if kind not in extra_kinds:
                    extra_kinds.append(kind)
            continue
        if str(keyword or "").strip().lower() in {"all", "全部", "所有", "structured", "life", "生活数据"}:
            continue
        remaining.append(keyword)
    return remaining, extra_kinds


def _parse_timeline_subqueries(parsed: Dict[str, Any], question: str, limit: int) -> List[TimelineSubquery]:
    result: List[TimelineSubquery] = []
    seen: set[tuple] = set()
    raw_items = parsed.get("subqueries") if isinstance(parsed.get("subqueries"), list) else []
    for raw in raw_items:
        if not isinstance(raw, dict):
            continue
        keywords = normalize_keywords(raw.get("keywords") or raw.get("keyword") or raw.get("query"))
        kinds = normalize_timeline_kinds(raw.get("kinds") or raw.get("kind"))
        keywords, kind_from_keywords = _split_kind_keywords(keywords)
        for kind in kind_from_keywords:
            if kind not in kinds:
                kinds.append(kind)
        if kinds and len(kinds) == len(TIMELINE_KINDS):
            # A complete list is equivalent to "no kind filter".
            kinds = []
        clock = normalize_clock(raw.get("clock") or raw.get("time"))
        key = (tuple(keywords), tuple(kinds), clock)
        if key in seen:
            continue
        seen.add(key)
        result.append(TimelineSubquery(keywords=keywords, kinds=kinds, clock=clock))
        if len(result) >= max(1, int(limit)):
            break
    if not result:
        result = [TimelineSubquery(keywords=_fallback_timeline_keywords(question))]
    return result


def plan_timeline_query(
    question: str,
    *,
    range_text: str = "",
    limit: int = 4,
) -> TimelinePlan:
    question = _text(question, 1200)
    fallback_text = range_text or question
    fallback_start, fallback_end = resolve_range_text(fallback_text)
    if not _has_specific_time_reference(fallback_text):
        fallback_end = date.today()
        fallback_start = fallback_end - timedelta(days=6)
    prompt = f"""
你是时间范围记忆查询的规划器。主管只给你一个问题和一个大致时间范围。
请把问题拆成 0-4 个时间查询子问题，并确定实际日期范围。

时间记录类型（kinds）：
- account：账目、收支、金额、分类
- schedule：日程、事项、完成状态
- diet：饮食、餐次、吃了什么
- location：位置、到过哪里
- dialogue：当时用户和助手说过的话

要求：
1. 日期用 YYYY-MM-DD。今天是 {date.today().isoformat()}；优先遵守主管给的范围，范围最多 31 天。没有给范围且问题里没有具体日期时，默认查最近 7 天；模糊时间（最近/以前/当时）也先按最近 7 天算。
2. keywords 是原文里可能出现的短词，可列同义/近义词，子查询内任一命中即可；不要把“账目”“日程”“饮食”“位置”“对话”这类类别词放进 keywords，它们应放进 kinds。
3. 问某个类别整体（如“昨天日程”“昨天账目”“昨天吃了什么”）时，把对应类别放进 kinds，keywords 留空；不确定类别或问题综合时 kinds 留空数组，表示查全部。
4. clock 只在用户明确提到具体时刻/钟点时填 HH:MM，否则留空。
5. 不要要求导出整天全部内容；按问题选择相关 kinds 和 keywords。最多 4 个子查询。
6. 只返回 JSON：
{{"start_date":"YYYY-MM-DD","end_date":"YYYY-MM-DD","subqueries":[{{"keywords":["组会"],"kinds":["dialogue","schedule"],"clock":""}}]}}

大致范围：{range_text or "未指定"}
用户问题：{question}
""".strip()
    try:
        parsed = _parse_json(Chat_llm_json(message="", prompt=prompt, flag=0))
    except Exception:
        parsed = {}

    start = fallback_start
    end = fallback_end
    try:
        parsed_start = date.fromisoformat(str(parsed.get("start_date") or "")[:10])
        parsed_end = date.fromisoformat(str(parsed.get("end_date") or "")[:10])
        if parsed_start and parsed_end:
            start, end = (parsed_start, parsed_end) if parsed_start <= parsed_end else (parsed_end, parsed_start)
    except Exception:
        pass

    scope, scope_reason = infer_timeline_scope(question, range_text)
    subqueries = _parse_timeline_subqueries(parsed, question, limit)
    return TimelinePlan(
        start_date=start,
        end_date=end,
        subqueries=subqueries,
        scope=scope,
        scope_reason=scope_reason,
    )


__all__ = [
    "FactSubquery",
    "TimelinePlan",
    "TimelineSubquery",
    "TIMELINE_KINDS",
    "infer_timeline_scope",
    "plan_fact_subqueries",
    "plan_timeline_query",
]
