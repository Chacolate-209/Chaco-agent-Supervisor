"""Internal query planning for fact search and time-scoped memory.

The supervisor only supplies a natural-language question (and an optional broad
range for timeline questions).  This module turns that into bounded internal
subqueries with categories, sources and a concrete date window.  It is the only
place that knows the retrieval taxonomy.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Dict, List, Sequence

from server.app.core_tool.core.chat_llm import Chat_llm_json
from server.app.core_tool.core.memory_domains import (
    ALL_SUBCATEGORIES,
    VALID_DOMAINS,
    normalize_domain,
    normalize_subcategory,
)
from .time_data import resolve_range_text


@dataclass
class FactSubquery:
    query: str
    domains: List[str] = field(default_factory=list)
    subcategories: List[str] = field(default_factory=list)


@dataclass
class TimelineSubquery:
    query: str
    sources: List[str] = field(default_factory=list)


@dataclass
class TimelinePlan:
    start_date: date
    end_date: date
    subqueries: List[TimelineSubquery] = field(default_factory=list)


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
4. 不确定类别时 domains/subcategories 留空，不要为了分类而分类。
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



def _fallback_timeline_filter(question: str) -> str:
    tokens = re.findall(r"[\u4e00-\u9fff]{2,}|[A-Za-z0-9_]{2,}", str(question or ""))
    stop = {
        "昨天", "今天", "前天", "上周", "这周", "本周", "最近", "当天",
        "什么", "怎么", "如何", "说了", "做过", "干了", "查询", "看看",
        "以及", "还有", "当时", "那个", "一下",
    }
    for token in tokens:
        if token not in stop:
            return token[:80]
    return ""


def plan_timeline_query(
    question: str,
    *,
    range_text: str = "",
    limit: int = 4,
) -> TimelinePlan:
    question = _text(question, 1200)
    fallback_start, fallback_end = resolve_range_text(range_text or question)
    prompt = f"""
你是时间范围记忆查询的规划器。主管给一个问题和一个大致时间范围。
请把问题拆成 0-4 个时间查询子问题，并确定实际日期范围。

可用来源：
- structured：账目、日程、饮食、位置等结构化生活数据
- dialogue：用户和助手当时说过的话（可跨会话）

要求：
1. 只查与问题直接相关的来源和方面，不要要求导出整天全部数据。
2. subquery 用短关键词或短描述，便于在当天记录中过滤；例如“组会”“日程”“账目”。
3. 问题涉及“当时说了什么/做了什么/日程/账目/饮食/位置”时，才选择 structured/dialogue。
4. date 使用 YYYY-MM-DD；如果主管给了大致范围，优先遵守。
5. 只返回 JSON：
{{"start_date":"YYYY-MM-DD","end_date":"YYYY-MM-DD","subqueries":[{{"query":"组会","sources":["dialogue"]}}]}}

今天是 {date.today().isoformat()}。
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

    result: List[TimelineSubquery] = []
    seen: set[str] = set()
    for raw in parsed.get("subqueries") or []:
        if not isinstance(raw, dict):
            continue
        sub_query = _text(raw.get("query") or raw.get("question"), 240)
        if not sub_query:
            continue
        sources = [
            str(item).strip().lower()
            for item in _as_list(raw.get("sources") or raw.get("source"))
            if str(item).strip().lower() in {"structured", "dialogue", "all"}
        ]
        if "all" in sources or not sources:
            sources = ["structured", "dialogue"]
        key = "".join(sub_query.lower().split())
        if key in seen:
            continue
        seen.add(key)
        result.append(TimelineSubquery(query=sub_query, sources=sources))
        if len(result) >= max(1, int(limit)):
            break
    if not result:
        result = [
            TimelineSubquery(
                query=_fallback_timeline_filter(question),
                sources=["structured", "dialogue"],
            )
        ]
    return TimelinePlan(start_date=start, end_date=end, subqueries=result)


__all__ = [
    "FactSubquery",
    "TimelinePlan",
    "TimelineSubquery",
    "plan_fact_subqueries",
    "plan_timeline_query",
]
