"""Bridge life day-structure output → working memory → graph/fact promotion.

Wave 1 (existing): structure LLM → account/diet + notes (stored as usual).
Wave 2: map structured rows into provisional working-memory items under
conversation_id ``life_capture``, then run the same graph/entity + semantic-fact
path as chat daily consolidation (second model pass for facts/episode).

Records stay in data/life/events; this only feeds memory/graph layers.
"""

from __future__ import annotations

import logging
import re
import uuid
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

LIFE_CONVERSATION_ID = "life_capture"

_HARD_CONSTRAINT_RE = re.compile(
    r"(过敏|不能吃|不要|别给|忌口|不吃|禁用|禁止|绝不能|千万别)",
    re.I,
)
_SOFT_PREF_RE = re.compile(
    r"(喜欢|爱吃|爱喝|常去|经常|习惯|偏好|最爱|钟意)",
    re.I,
)


def _source_ref_from_ids(ids: Any, *, event_date: str) -> str:
    if isinstance(ids, list):
        for raw in ids:
            sid = str(raw or "").strip()
            if sid:
                return f"life_event:{sid}"
    return f"life_day:{event_date}"


def build_working_items_from_structure(
    event_date: str,
    structured: Dict[str, Any],
    *,
    ready_events: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Map structure payload → working-memory raw items (not yet persisted)."""
    day = str(event_date or "")[:10]
    if not day:
        return []
    structured = structured if isinstance(structured, dict) else {}
    accounts = structured.get("accounts") if isinstance(structured.get("accounts"), list) else []
    diet = structured.get("diet") if isinstance(structured.get("diet"), list) else []
    notes = structured.get("notes") if isinstance(structured.get("notes"), list) else []

    items: List[Dict[str, Any]] = []
    seen_entity_keys: set[str] = set()

    def _add_entity(
        *,
        name: str,
        category: str,
        text: str,
        predicate: str,
        value: str,
        source_ref: str,
        attributes: Optional[Dict[str, Any]] = None,
        salience: float = 0.55,
    ) -> None:
        n = str(name or "").strip()[:80]
        if not n or n in {"未分类", "unknown", "其他", "其它"}:
            return
        key = f"{category}:{n.lower()}"
        if key in seen_entity_keys:
            return
        seen_entity_keys.add(key)
        items.append(
            {
                "item_id": uuid.uuid4().hex[:16],
                "type": "entity",
                "subject": "用户",
                "predicate": predicate,
                "value": n,
                "text": text[:180],
                "confidence": 0.78,
                "salience": salience,
                "memory_role": "fact",
                "memory_domain": "event",
                "evidence_text": text[:180],
                "evidence_level": "stated",
                "source_type": "life_capture",
                "source_ref": source_ref,
                "entity": {
                    "name": n,
                    "category": category,
                    "attributes": attributes or {},
                },
            }
        )

    for row in accounts:
        if not isinstance(row, dict):
            continue
        name = str(row.get("name") or row.get("merchant") or row.get("category") or "").strip()
        money = row.get("money", row.get("amount"))
        bz = str(row.get("bz") or row.get("note") or "").strip()
        ref = _source_ref_from_ids(row.get("source_item_ids"), event_date=day)
        money_s = ""
        try:
            if money is not None and float(money) != 0:
                money_s = f" {float(money):.2f}元"
        except (TypeError, ValueError):
            money_s = ""
        note_s = f"（{bz}）" if bz else ""
        _add_entity(
            name=name,
            category="organization",
            text=f"{day} 消费相关：{name}{money_s}{note_s}",
            predicate="消费于",
            value=name,
            source_ref=ref,
            attributes={"life_kind": "merchant", "event_date": day},
            salience=0.52,
        )

    for row in diet:
        if not isinstance(row, dict):
            continue
        name = str(row.get("name") or row.get("food") or "").strip()
        ref = _source_ref_from_ids(row.get("source_item_ids"), event_date=day)
        _add_entity(
            name=name,
            category="food",
            text=f"{day} 饮食：{name}",
            predicate="食用",
            value=name,
            source_ref=ref,
            attributes={"life_kind": "food", "event_date": day},
            salience=0.55,
        )

    for note in notes:
        if not isinstance(note, dict):
            continue
        summary = str(note.get("summary") or "").strip()
        if len(summary) < 4:
            continue
        ref = _source_ref_from_ids(note.get("source_item_ids"), event_date=day)
        if _HARD_CONSTRAINT_RE.search(summary):
            items.append(
                {
                    "item_id": uuid.uuid4().hex[:16],
                    "type": "preference",
                    "subject": "用户",
                    "predicate": "约束",
                    "value": summary[:80],
                    "text": summary[:180],
                    "confidence": 0.88,
                    "salience": 0.9,
                    "memory_role": "constraint",
                    "memory_domain": "preference",
                    "stability": "stable",
                    "evidence_text": summary[:180],
                    "evidence_level": "stated",
                    "source_type": "life_capture",
                    "source_ref": ref,
                }
            )
        elif _SOFT_PREF_RE.search(summary):
            items.append(
                {
                    "item_id": uuid.uuid4().hex[:16],
                    "type": "preference",
                    "subject": "用户",
                    "predicate": "偏好",
                    "value": summary[:80],
                    "text": summary[:180],
                    "confidence": 0.8,
                    "salience": 0.72,
                    "memory_role": "preference",
                    "memory_domain": "preference",
                    "evidence_text": summary[:180],
                    "evidence_level": "stated",
                    "source_type": "life_capture",
                    "source_ref": ref,
                }
            )
        else:
            # Narrative / other notes: light topic for graph-side LLM, not forced fact
            items.append(
                {
                    "item_id": uuid.uuid4().hex[:16],
                    "type": "topic",
                    "subject": "用户",
                    "predicate": "生活记录",
                    "value": summary[:80],
                    "text": f"{day} {summary}"[:180],
                    "confidence": 0.7,
                    "salience": 0.45,
                    "memory_role": "fact",
                    "memory_domain": "event",
                    "evidence_text": summary[:180],
                    "evidence_level": "stated",
                    "source_type": "life_capture",
                    "source_ref": ref,
                    "time_hint": day,
                }
            )

    # Fallback: if structure returned nothing useful but raw text events exist, surface as topics
    if not items and ready_events:
        for ev in ready_events:
            if not isinstance(ev, dict):
                continue
            body = str(ev.get("text") or ev.get("ocr_text") or "").strip()
            if len(body) < 4:
                continue
            eid = str(ev.get("id") or "").strip()
            t0 = str(ev.get("time_start") or "").strip()
            t1 = str(ev.get("time_end") or "").strip()
            window = f"{t0}-{t1} " if (t0 or t1) else ""
            items.append(
                {
                    "item_id": uuid.uuid4().hex[:16],
                    "type": "topic",
                    "subject": "用户",
                    "predicate": "时间轴",
                    "value": body[:80],
                    "text": f"{day} {window}{body}"[:180],
                    "confidence": 0.68,
                    "salience": 0.42,
                    "memory_domain": "event",
                    "source_type": "life_capture",
                    "source_ref": f"life_event:{eid}" if eid else f"life_day:{day}",
                    "evidence_text": body[:180],
                    "evidence_level": "stated",
                    "time_hint": f"{t0}-{t1}" if (t0 or t1) else day,
                }
            )
            if len(items) >= 8:
                break

    return items


def inject_structure_into_working_memory(
    event_date: str,
    structured: Dict[str, Any],
    *,
    ready_events: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Persist structure-derived provisional items under conversation life_capture."""
    day = str(event_date or "")[:10]
    raw_items = build_working_items_from_structure(
        day, structured, ready_events=ready_events
    )
    if not raw_items:
        return {"ok": True, "injected": 0, "conversation_id": LIFE_CONVERSATION_ID, "date": day}

    try:
        from server.app.core_tool.core.main_manager.session_entity_extractor import (
            session_entity_extractor,
        )
    except Exception as exc:
        logger.warning("life memory bridge: working memory unavailable: %s", exc)
        return {"ok": False, "error": str(exc), "injected": 0}

    try:
        stored = session_entity_extractor.inject_external_items(
            raw_items,
            conversation_id=LIFE_CONVERSATION_ID,
            date_str=day,
            default_source_type="life_capture",
        )
    except Exception as exc:
        logger.exception("life memory bridge inject failed")
        return {"ok": False, "error": str(exc), "injected": 0}

    return {
        "ok": True,
        "injected": len(stored),
        "conversation_id": LIFE_CONVERSATION_ID,
        "date": day,
        "types": _count_types(stored),
    }


def promote_life_capture_for_date(event_date: str) -> Dict[str, Any]:
    """Run graph/fact consolidation for life_capture provisional items on a day.

    Uses the same promote_entities + semantic fact LLM path as chat day-end,
    scoped to conversation_id=life_capture so it can run right after structure
    without waiting for chat consolidator ordering.
    """
    day = str(event_date or "")[:10]
    if not day:
        return {"ok": False, "error": "missing event_date"}

    try:
        from server.app.core_tool.core.main_manager.daily_relation_extractor import (
            daily_relation_extractor,
        )
    except Exception as exc:
        return {"ok": False, "error": f"consolidator unavailable: {exc}"}

    try:
        return daily_relation_extractor.consolidate_conversation_bucket(
            day,
            conversation_id=LIFE_CONVERSATION_ID,
            episode_topic_default="生活记录",
            episode_source_label="life_capture",
        )
    except Exception as exc:
        logger.exception("life capture promote failed for %s", day)
        return {"ok": False, "error": str(exc), "event_date": day}


def bridge_structure_to_graph_memory(
    event_date: str,
    structured: Dict[str, Any],
    *,
    ready_events: Optional[List[Dict[str, Any]]] = None,
    promote: bool = True,
) -> Dict[str, Any]:
    """Full wave-2: inject working items then optionally promote to graph/facts."""
    inject = inject_structure_into_working_memory(
        event_date, structured, ready_events=ready_events
    )
    result: Dict[str, Any] = {"inject": inject}
    if not inject.get("ok"):
        result["ok"] = False
        return result
    if not promote or int(inject.get("injected") or 0) <= 0:
        result["ok"] = True
        result["promote"] = {"ok": True, "skipped": True, "reason": "nothing_to_promote"}
        return result
    prom = promote_life_capture_for_date(event_date)
    result["promote"] = prom
    result["ok"] = bool(prom.get("ok", True))
    return result


def _count_types(items: List[Dict[str, Any]]) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for item in items:
        t = str(item.get("type") or "unknown")
        counts[t] = counts.get(t, 0) + 1
    return counts
