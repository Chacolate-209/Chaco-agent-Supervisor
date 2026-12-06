from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Sequence, Tuple

from server.app.core_tool.core.report_material_collector import collect_time_event_materials


ACCOUNT_KEYWORDS = (
    "账目",
    "账单",
    "记账",
    "消费",
    "花了",
    "花费",
    "支出",
    "收入",
    "开销",
    "花钱",
    "多少钱",
)
SCHEDULE_KEYWORDS = (
    "日程",
    "行程",
    "待办",
    "提醒事项",
    "有什么安排",
    "哪些安排",
    "安排了什么",
    "查安排",
)
LOCATION_KEYWORDS = (
    "位置",
    "地点",
    "去过",
    "到过",
    "去了哪里",
    "去哪",
    "在哪里",
)
GENERAL_LIFE_DATA_KEYWORDS = (
    "生活记录",
    "日常记录",
    "生活数据",
    "数据库",
    "最近记录",
    "当天记录",
    "做了什么",
    "干了什么",
    "发生了什么",
)
# Narrative / day-axis recall → life timeline events (data/life/events)
TIMELINE_KEYWORDS = (
    "时间轴",
    "时间线",
    "日记",
    "速记",
    "片段",
    "下午",
    "上午",
    "晚上",
    "早上",
    "中午",
    "半夜",
    "凌晨",
    "几点",
    "时段",
    "那会儿",
    "那时候",
    "记了一笔",
    "记下了",
    "生活片段",
)
ACTIVITY_RECALL_KEYWORDS = (
    "做了什么",
    "干了什么",
    "发生了什么",
    "去哪了",
    "忙什么",
    "在干嘛",
    "在做什么",
    "怎么过",
    "一天",
    "整天",
)
TIME_HINT_KEYWORDS = (
    "今天",
    "今日",
    "明天",
    "明日",
    "昨天",
    "昨日",
    "前天",
    "上周",
    "本周",
    "这周",
    "最近",
    "本月",
    "这个月",
    "上个月",
)
ALL_SOURCES = ("account", "schedule", "diet", "location", "timeline")


def detect_life_data_sources(query: str) -> List[str]:
    text = str(query or "").strip()
    if not text:
        return []

    sources: List[str] = []
    if any(keyword in text for keyword in ACCOUNT_KEYWORDS):
        sources.append("account")
    if any(keyword in text for keyword in SCHEDULE_KEYWORDS):
        sources.append("schedule")
    if _looks_like_diet_query(text):
        sources.append("diet")
    if any(keyword in text for keyword in LOCATION_KEYWORDS):
        sources.append("location")
    if _looks_like_timeline_query(text):
        sources.append("timeline")

    if sources:
        return _dedupe(sources)

    if any(keyword in text for keyword in GENERAL_LIFE_DATA_KEYWORDS):
        return list(ALL_SOURCES)

    if any(keyword in text for keyword in ("回顾", "总结", "汇总")) and any(
        keyword in text for keyword in TIME_HINT_KEYWORDS
    ):
        return list(ALL_SOURCES)

    # Time-scoped activity recall without explicit domain: prefer timeline
    if any(keyword in text for keyword in TIME_HINT_KEYWORDS) and any(
        keyword in text for keyword in ACTIVITY_RECALL_KEYWORDS
    ):
        return ["timeline"]

    return []


def resolve_life_data_range(query: str, time_scope: str = "") -> Tuple[str, str]:
    text = str(query or "").strip()
    explicit_dates = _extract_explicit_dates(text)
    if len(explicit_dates) >= 2:
        ordered = sorted(explicit_dates)
        return ordered[0].isoformat(), ordered[-1].isoformat()
    if len(explicit_dates) == 1:
        value = explicit_dates[0].isoformat()
        return value, value

    today = date.today()
    scope = str(time_scope or "").strip().lower()

    if "明天" in text or "明日" in text or scope == "tomorrow":
        target = today + timedelta(days=1)
        return target.isoformat(), target.isoformat()
    if "前天" in text:
        target = today - timedelta(days=2)
        return target.isoformat(), target.isoformat()
    if "昨天" in text or "昨日" in text or scope == "yesterday":
        target = today - timedelta(days=1)
        return target.isoformat(), target.isoformat()
    if "今天" in text or "今日" in text or scope == "today":
        return today.isoformat(), today.isoformat()

    if "上周" in text:
        this_monday = today - timedelta(days=today.weekday())
        start = this_monday - timedelta(days=7)
        end = start + timedelta(days=6)
        return start.isoformat(), end.isoformat()
    if "本周" in text or "这周" in text:
        start = today - timedelta(days=today.weekday())
        end = start + timedelta(days=6)
        return start.isoformat(), end.isoformat()
    if scope == "last_week" or "最近一周" in text or "近一周" in text:
        start = today - timedelta(days=6)
        return start.isoformat(), today.isoformat()

    if "上个月" in text:
        first_this_month = today.replace(day=1)
        end = first_this_month - timedelta(days=1)
        start = end.replace(day=1)
        return start.isoformat(), end.isoformat()
    if "本月" in text or "这个月" in text:
        return today.replace(day=1).isoformat(), today.isoformat()
    if scope == "last_month" or "最近一个月" in text or "近一个月" in text:
        start = today - timedelta(days=29)
        return start.isoformat(), today.isoformat()

    start = today - timedelta(days=6)
    return start.isoformat(), today.isoformat()


def search_life_data(
    query: str,
    *,
    time_scope: str = "",
    top_k: int = 8,
    force_sources: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Search structured life stores + optional life timeline events.

    force_sources: e.g. (\"timeline\",) when knowledge intent is timeline_lookup.
    Timeline items carry event_id / time_start / time_end for provenance; they are
    records, not semantic facts.
    """
    sources = detect_life_data_sources(query)
    if force_sources:
        sources = _dedupe(list(sources) + [str(s).strip() for s in force_sources if str(s).strip()])
    if not sources:
        return {
            "sources": [],
            "range": {},
            "items": [],
            "summary": "",
        }

    start_date, end_date = resolve_life_data_range(query, time_scope=time_scope)
    materials = collect_time_event_materials(start_date, end_date)
    items: List[Dict[str, Any]] = []

    if "account" in sources:
        items.extend(_build_account_items(materials.get("account") or {}, query, start_date, end_date))
    if "schedule" in sources:
        items.extend(_build_schedule_items(materials.get("schedule") or {}, query, start_date, end_date))
    if "diet" in sources:
        items.extend(_build_diet_items(materials.get("diet") or {}, query, start_date, end_date))
    if "location" in sources:
        items.extend(_build_location_items(materials.get("location") or {}, query, start_date, end_date))
    if "timeline" in sources:
        items.extend(_build_timeline_items(query, start_date, end_date))

    items.sort(key=lambda item: float(item.get("score") or 0.0), reverse=True)
    limit = max(1, int(top_k or 8))
    selected = items[:limit]
    summary = "；".join(str(item.get("text") or "").strip() for item in selected[:3] if item.get("text"))
    return {
        "sources": sources,
        "range": {
            "start": start_date,
            "end": end_date,
        },
        "items": selected,
        "summary": summary,
    }


def _looks_like_timeline_query(text: str) -> bool:
    if any(keyword in text for keyword in TIMELINE_KEYWORDS):
        return True
    if any(keyword in text for keyword in ACTIVITY_RECALL_KEYWORDS):
        return True
    # e.g. "昨天下午在干嘛" already covered; bare "日记/时间轴"
    return False


def _looks_like_diet_query(text: str) -> bool:
    strong = (
        "饮食",
        "热量",
        "摄入",
        "吃了",
        "吃过",
        "吃什么",
        "吃啥",
        "吃点啥",
        "吃点什么",
        "吃什么好",
        "餐饮记录",
        "食物",
        "卡路里",
        "外卖",
    )
    if any(keyword in text for keyword in strong):
        return True
    meal_words = ("早餐", "早饭", "午餐", "午饭", "晚餐", "晚饭", "夜宵")
    return any(word in text for word in meal_words) and any(
        keyword in text for keyword in ("吃", "记录", "热量", "摄入")
    )


def _extract_explicit_dates(text: str) -> List[date]:
    results: List[date] = []
    for match in re.finditer(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})", text):
        parsed = _safe_date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        if parsed:
            results.append(parsed)
    current_year = date.today().year
    for match in re.finditer(r"(?<!\d)(\d{1,2})月(\d{1,2})[日号]?", text):
        parsed = _safe_date(current_year, int(match.group(1)), int(match.group(2)))
        if parsed:
            results.append(parsed)
    return _dedupe_dates(results)


def _safe_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _build_account_items(account: Dict[str, Any], query: str, start_date: str, end_date: str) -> List[Dict[str, Any]]:
    summary = account.get("summary") or {}
    total_income = _safe_float(summary.get("total_income"))
    total_expense = _safe_float(summary.get("total_expense"))
    net_amount = _safe_float(summary.get("net_amount"))
    record_count = int(summary.get("record_count") or 0)

    items = [
        _item(
            source="account",
            kind="summary",
            text=(
                f"账目：{start_date} 至 {end_date} 收入 {total_income:.2f}，"
                f"支出 {total_expense:.2f}，净额 {net_amount:.2f}，共 {record_count} 笔。"
            ),
            score=0.82,
            data={"summary": summary},
            date_text=end_date,
        )
    ]

    expense_categories = (account.get("category_stats") or {}).get("expense") or []
    if expense_categories:
        top = "，".join(
            f"{row.get('category')} { _safe_float(row.get('amount')):.2f}"
            for row in expense_categories[:3]
        )
        items.append(
            _item(
                source="account",
                kind="category_summary",
                text=f"账目主要支出类别：{top}。",
                score=0.72 + _text_relevance(query, top) * 0.1,
                data={"categories": expense_categories[:5]},
                date_text=end_date,
            )
        )

    records = []
    for date_key, day_records in (account.get("records_by_date") or {}).items():
        for record in day_records or []:
            record = dict(record)
            record["_date_key"] = date_key
            records.append(record)
    records.sort(key=lambda item: (str(item.get("time") or item.get("_date_key") or ""), item.get("id") or 0), reverse=True)

    detail_rows = _rank_records(records, query, limit=4)
    for record in detail_rows:
        direction = "收入" if record.get("direction") == "income" or record.get("type") == 1 else "支出"
        category = str(record.get("category") or "未分类")
        note = str(record.get("note") or "").strip()
        note_text = f"，备注：{note}" if note else ""
        amount = _safe_float(record.get("amount"))
        text = f"账目明细：{record.get('time') or record.get('_date_key')} {direction} {category} {amount:.2f}{note_text}。"
        items.append(
            _item(
                source="account",
                kind="record",
                text=text,
                score=0.66 + _text_relevance(query, text) * 0.16,
                data=record,
                date_text=str(record.get("time") or record.get("_date_key") or end_date),
            )
        )

    return items


def _build_schedule_items(schedule: Dict[str, Any], query: str, start_date: str, end_date: str) -> List[Dict[str, Any]]:
    summary = schedule.get("summary") or {}
    items = [
        _item(
            source="schedule",
            kind="summary",
            text=(
                f"日程：{start_date} 至 {end_date} 待办 {int(summary.get('pending') or 0)}，"
                f"完成 {int(summary.get('completed') or 0)}，取消 {int(summary.get('cancelled') or 0)}，"
                f"过期 {int(summary.get('expired') or 0)}。"
            ),
            score=0.8,
            data={"summary": summary},
            date_text=end_date,
        )
    ]

    records = []
    for row in schedule.get("active_items") or []:
        records.append({**dict(row), "_schedule_bucket": "active"})
    for row in schedule.get("history_items") or []:
        records.append({**dict(row), "_schedule_bucket": "history"})
    for row in schedule.get("tracking_items") or []:
        records.append({**dict(row), "_schedule_bucket": "tracking"})
    records.sort(key=lambda item: str(item.get("date") or item.get("completed_at") or ""), reverse=True)

    for row in _rank_records(records, query, limit=5):
        status = str(row.get("status") or "pending")
        date_text = str(row.get("date") or row.get("completed_at") or row.get("archived_at") or "")
        if row.get("_schedule_bucket") == "tracking":
            duration_text = f"，用时 {row.get('duration')}" if row.get("duration") not in {None, ""} else ""
            note_text = f"，备注：{row.get('note')}" if row.get("note") else ""
            text = f"日程跟踪：{date_text} {row.get('affairs') or ''}{duration_text}{note_text}。"
        else:
            text = f"日程明细：{date_text} {row.get('affairs') or ''}，状态 {status}，优先级 {row.get('priority') or 'normal'}。"
        items.append(
            _item(
                source="schedule",
                kind="schedule",
                text=text,
                score=0.67 + _text_relevance(query, text) * 0.16,
                data=row,
                date_text=date_text[:10] or end_date,
            )
        )

    return items


def _build_diet_items(diet: Dict[str, Any], query: str, start_date: str, end_date: str) -> List[Dict[str, Any]]:
    summary = diet.get("summary") or {}
    total_items = int(summary.get("total_items") or 0)
    items = [
        _item(
            source="diet",
            kind="summary",
            text=f"饮食：{start_date} 至 {end_date} 共 {total_items} 条餐食记录。",
            score=0.79,
            data={"summary": summary},
            date_text=end_date,
        )
    ]

    meal_counts = summary.get("meal_type_counts") or {}
    if meal_counts:
        meal_text = "，".join(f"{key} {int(_safe_float(value))} 条" for key, value in meal_counts.items())
        items.append(
            _item(
                source="diet",
                kind="meal_summary",
                text=f"饮食分餐记录：{meal_text}。",
                score=0.7 + _text_relevance(query, meal_text) * 0.1,
                data={"meal_type_counts": meal_counts},
                date_text=end_date,
            )
        )

    records = []
    for date_key, day_items in (diet.get("items_by_date") or {}).items():
        for record in day_items or []:
            record = dict(record)
            record["_date_key"] = date_key
            records.append(record)
    records.sort(key=lambda item: (str(item.get("_date_key") or ""), str(item.get("time") or "")), reverse=True)

    for record in _rank_records(records, query, limit=5):
        text = f"饮食明细：{record.get('_date_key')} {record.get('meal_type') or 'unknown'} {record.get('name') or 'Unknown'}。"
        items.append(
            _item(
                source="diet",
                kind="food",
                text=text,
                score=0.66 + _text_relevance(query, text) * 0.16,
                data=record,
                date_text=str(record.get("_date_key") or end_date),
            )
        )

    return items


def _build_location_items(location: Dict[str, Any], query: str, start_date: str, end_date: str) -> List[Dict[str, Any]]:
    summary = location.get("summary") or {}
    items = [
        _item(
            source="location",
            kind="summary",
            text=(
                f"位置：{start_date} 至 {end_date} 共 {int(summary.get('visit_count') or 0)} 次记录，"
                f"涉及 {int(summary.get('location_count') or 0)} 个地点。"
            ),
            score=0.76,
            data={"summary": summary},
            date_text=end_date,
        )
    ]

    records = []
    for date_key, day_items in (location.get("items_by_date") or {}).items():
        for record in day_items or []:
            record = dict(record)
            record["_date_key"] = date_key
            records.append(record)
    records.sort(key=lambda item: str(item.get("timestamp") or item.get("_date_key") or ""), reverse=True)

    for record in _rank_records(records, query, limit=4):
        text = f"位置明细：{record.get('_date_key')} {record.get('time') or ''} 到过 {record.get('name') or '未知地点'}。"
        items.append(
            _item(
                source="location",
                kind="visit",
                text=text,
                score=0.64 + _text_relevance(query, text) * 0.16,
                data=record,
                date_text=str(record.get("_date_key") or end_date),
            )
        )

    return items


def _build_timeline_items(query: str, start_date: str, end_date: str) -> List[Dict[str, Any]]:
    """Life timeline nodes from data/life/events (temporal records, not facts)."""
    try:
        from server.app.core_tool.services.life_events.service import list_timeline_range
    except Exception:
        return []

    try:
        result = list_timeline_range(start_date=start_date, end_date=end_date)
    except Exception:
        return []
    if not result.get("ok"):
        return []

    nodes = list(result.get("nodes") or [])
    if not nodes:
        return []

    # Summary row
    items: List[Dict[str, Any]] = [
        _item(
            source="timeline",
            kind="summary",
            text=f"生活时间轴：{start_date} 至 {end_date} 共 {len(nodes)} 个片段。",
            score=0.78,
            data={"count": len(nodes), "start": start_date, "end": end_date},
            date_text=end_date,
        )
    ]

    # Rank by query relevance; keep temporal fields for provenance
    def _node_blob(n: Dict[str, Any]) -> str:
        return " ".join(
            str(n.get(k) or "")
            for k in ("text", "text_preview", "time_start", "time_end", "event_date", "kind")
        )

    ranked = sorted(nodes, key=lambda n: _text_relevance(query, _node_blob(n)), reverse=True)
    if not ranked or _text_relevance(query, _node_blob(ranked[0])) <= 0:
        # Fall back to chronological (later first within day order from list)
        ranked = sorted(
            nodes,
            key=lambda n: (
                str(n.get("event_date") or ""),
                int(n.get("start_minutes") or 0),
            ),
            reverse=True,
        )

    for node in ranked[:8]:
        if not isinstance(node, dict):
            continue
        event_id = str(node.get("id") or "").strip()
        day = str(node.get("event_date") or end_date)[:10]
        t0 = str(node.get("time_start") or "").strip()
        t1 = str(node.get("time_end") or "").strip()
        preview = str(node.get("text_preview") or "").strip()
        full = str(node.get("text") or "").strip()
        body = preview or (full[:36] + ("…" if len(full) > 36 else "")) if full else ""
        if not body and int(node.get("media_count") or 0) > 0:
            body = f"图片×{int(node.get('media_count') or 0)}"
        if not body:
            body = "（空片段）"
        window = f"{t0}–{t1}" if t0 or t1 else ""
        text = f"时间轴：{day} {window} {body}".strip()
        items.append(
            _item(
                source="timeline",
                kind="event",
                text=text,
                score=0.7 + _text_relevance(query, text + " " + full) * 0.2,
                data={
                    "event_id": event_id,
                    "source_ref": f"life_event:{event_id}" if event_id else "",
                    "event_date": day,
                    "time_start": t0,
                    "time_end": t1,
                    "start_minutes": node.get("start_minutes"),
                    "end_minutes": node.get("end_minutes"),
                    "text_preview": preview,
                    "media_count": node.get("media_count") or 0,
                    "color_index": node.get("color_index"),
                    "kind": node.get("kind"),
                },
                date_text=day,
            )
        )
    return items


def _item(
    *,
    source: str,
    kind: str,
    text: str,
    score: float,
    data: Dict[str, Any],
    date_text: str,
) -> Dict[str, Any]:
    return {
        "source": source,
        "kind": kind,
        "text": text,
        "score": round(float(score), 4),
        "date": str(date_text or "").strip(),
        "data": data,
    }


def _rank_records(records: List[Dict[str, Any]], query: str, *, limit: int) -> List[Dict[str, Any]]:
    if not records:
        return []
    ranked = sorted(
        records,
        key=lambda item: _text_relevance(query, " ".join(str(value) for value in item.values())),
        reverse=True,
    )
    if ranked and _text_relevance(query, " ".join(str(value) for value in ranked[0].values())) > 0:
        return ranked[:limit]
    return records[:limit]


def _text_relevance(query: str, text: str) -> float:
    query_terms = _bigrams(query)
    if not query_terms:
        return 0.0
    text_terms = _bigrams(text)
    if not text_terms:
        return 0.0
    return len(query_terms & text_terms) / max(1, len(query_terms))


def _bigrams(text: str) -> set[str]:
    normalized = "".join(str(text or "").strip().lower().split())
    if not normalized:
        return set()
    if len(normalized) == 1:
        return {normalized}
    return {normalized[index : index + 2] for index in range(len(normalized) - 1)}


def _safe_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _dedupe(values: List[str]) -> List[str]:
    result: List[str] = []
    seen = set()
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        result.append(value)
    return result


def _dedupe_dates(values: List[date]) -> List[date]:
    result: List[date] = []
    seen = set()
    for value in values:
        key = value.isoformat()
        if key in seen:
            continue
        seen.add(key)
        result.append(value)
    return result
