"""Shared query profile for memory scouting and full retrieval."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Iterable, List


MEMORY_INTENT_RULES = (
    ("life_data_lookup", (
        "账目", "记账", "消费", "支出", "收入", "花了", "多少钱", "日程", "行程",
        "饮食", "热量", "吃了", "摄入", "位置", "地点", "去过", "生活记录", "生活数据",
    )),
    ("state_followup", ("提醒", "待办", "计划", "打算", "安排", "别忘", "下次", "准备", "继续", "还没")),
    ("fact_recall", ("喜欢", "偏好", "习惯", "经常", "通常", "爱吃", "不喜欢", "讨厌", "关系", "谁是", "谁和", "跟谁", "关联")),
    ("episode_recall", ("上次", "刚才", "之前", "以前", "记得", "聊到", "说过", "昨天", "前天", "上周", "哪天", "什么时候", "时间线", "最近")),
)


def _text(value: Any, limit: int = 500) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


def _list(values: Iterable[Any], *, limit: int = 8) -> List[str]:
    result: List[str] = []
    seen = set()
    for value in values or []:
        text = _text(value, 80)
        key = "".join(text.lower().split())
        if not text or not key or key in seen:
            continue
        seen.add(key)
        result.append(text)
        if len(result) >= limit:
            break
    return result


def infer_memory_intent(query: str) -> str:
    text = str(query or "")
    for intent, markers in MEMORY_INTENT_RULES:
        if any(marker in text for marker in markers):
            return intent
    return "fact_recall"


def matched_memory_intent_markers(query: str, intent: str) -> List[str]:
    text = str(query or "")
    for rule_intent, markers in MEMORY_INTENT_RULES:
        if rule_intent == intent:
            return [marker for marker in markers if marker in text]
    return []


def infer_time_scope(query: str) -> str:
    text = str(query or "")
    if "今天" in text or "今日" in text:
        return "today"
    if "昨天" in text or "昨日" in text:
        return "yesterday"
    if "上周" in text or "最近一周" in text:
        return "last_week"
    if "上个月" in text or "最近一个月" in text:
        return "last_month"
    return ""


@dataclass
class MemoryQueryProfile:
    raw_query: str
    normalized_query: str
    retrieval_query: str
    effective_query: str
    intent_hint: str
    intent_source: str = "scout_rules"
    intent_confidence: float = 0.78
    time_scope: str = ""
    conversation_id: str = ""
    session_id: str = ""
    project_id: str = ""
    functional_scope: str = ""
    entities: List[str] = field(default_factory=list)
    topics: List[str] = field(default_factory=list)
    must_terms: List[str] = field(default_factory=list)
    file_names: List[str] = field(default_factory=list)
    ref_scope: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def build_memory_query_profile(
    query: Any,
    *,
    conversation_id: str = "",
    session_id: str = "",
    project_id: str = "",
    functional_scope: str = "",
    intent_hint: str = "",
    intent_source: str = "scout_rules",
    intent_confidence: float = 0.78,
    time_scope: str = "",
    anchors: Dict[str, Any] | None = None,
) -> MemoryQueryProfile:
    raw = _text(query, 1600)
    normalized = "".join(raw.lower().split())
    anchor_data = dict(anchors or {})
    entities = _list(anchor_data.get("entities") or [], limit=4)
    topics = _list(anchor_data.get("topics") or [], limit=4)
    must_terms = _list(anchor_data.get("must_terms") or [], limit=4)
    file_names = _list(anchor_data.get("file_names") or [], limit=5)
    pieces = [raw]
    for item in entities + must_terms + topics:
        if item and item not in pieces:
            pieces.append(item)
        if len(pieces) >= 5:
            break
    effective = _text(" ".join(pieces), 120)
    return MemoryQueryProfile(
        raw_query=raw,
        normalized_query=normalized,
        retrieval_query=raw,
        effective_query=effective,
        intent_hint=str(intent_hint or infer_memory_intent(raw)),
        intent_source=str(intent_source or "scout_rules"),
        intent_confidence=max(0.0, min(float(intent_confidence), 1.0)),
        time_scope=str(time_scope or anchor_data.get("time_scope") or infer_time_scope(raw)),
        conversation_id=_text(conversation_id, 160),
        session_id=_text(session_id, 160),
        project_id=_text(project_id or conversation_id, 160),
        functional_scope=_text(functional_scope, 240),
        entities=entities,
        topics=topics,
        must_terms=must_terms,
        file_names=file_names,
        ref_scope=_text(anchor_data.get("ref_scope"), 80),
    )


def enrich_memory_query_profile(
    value: Any,
    *,
    retrieval_query: Any,
    anchors: Dict[str, Any] | None = None,
    conversation_id: str = "",
    session_id: str = "",
) -> MemoryQueryProfile:
    raw = dict(value) if isinstance(value, dict) else {}
    try:
        profile_confidence = float(raw.get("intent_confidence") or 0.78)
    except (TypeError, ValueError):
        profile_confidence = 0.78
    base_query = raw.get("raw_query") or retrieval_query
    merged_anchors = {
        "entities": list(raw.get("entities") or []),
        "topics": list(raw.get("topics") or []),
        "must_terms": list(raw.get("must_terms") or []),
        "file_names": list(raw.get("file_names") or []),
        "time_scope": raw.get("time_scope") or "",
        "ref_scope": raw.get("ref_scope") or "",
    }
    for key, values in dict(anchors or {}).items():
        if key in {"entities", "topics", "must_terms", "file_names"}:
            merged_anchors[key] = list(merged_anchors.get(key) or []) + list(values or [])
        elif values:
            merged_anchors[key] = values
    profile = build_memory_query_profile(
        base_query,
        conversation_id=conversation_id or raw.get("conversation_id") or "",
        session_id=session_id or raw.get("session_id") or "",
        project_id=raw.get("project_id") or conversation_id,
        functional_scope=raw.get("functional_scope") or "",
        intent_hint=raw.get("intent_hint") or "",
        intent_source=raw.get("intent_source") or "scout_profile",
        intent_confidence=profile_confidence,
        time_scope=raw.get("time_scope") or "",
        anchors=merged_anchors,
    )
    profile.retrieval_query = _text(retrieval_query, 1600) or profile.raw_query
    pieces = [profile.retrieval_query]
    for item in profile.entities + profile.must_terms + profile.topics:
        if item and item not in pieces:
            pieces.append(item)
        if len(pieces) >= 5:
            break
    profile.effective_query = _text(" ".join(pieces), 120)
    return profile


__all__ = [
    "MemoryQueryProfile",
    "build_memory_query_profile",
    "enrich_memory_query_profile",
    "infer_memory_intent",
    "infer_time_scope",
    "matched_memory_intent_markers",
]
