"""Event-based preference promotion with explicit multi-day standards.

Layers
------
1) **Event layer** (day structure → account/diet): timeline & amounts. Not this module.
2) **Candidate layer** (this module, daily): observe entities per calendar day.
3) **Fact layer** (this module, consolidate): only after thresholds → semantic facts.

Standards (defaults; env-overridable)
-------------------------------------
Window: last N calendar days (default 30), excluding today unless forced.

| Signal            | Day unit              | Promote when                         | memory_role | evidence_level        |
|-------------------|-----------------------|--------------------------------------|-------------|------------------------|
| merchant / category | 1 day counts once   | distinct_days >= 4 in window         | routine     | observed_aggregated    |
| food name         | 1 day counts once     | distinct_days >= 4 in window         | routine     | observed_aggregated    |
| hard constraint   | note keywords 过敏/不要… | distinct_days >= 1 (explicit)      | constraint  | stated                 |
| soft preference note | note 喜欢/爱/常…    | distinct_days >= 2 with same entity  | preference  | observed_aggregated    |

Anti-patterns (will NOT promote):
- Same-day multi purchases → still 1 day observation only.
- Single random bill / single meal → never a preference fact.
- Day-end model dump of all structured rows into semantic DB.

Env:
  CHACO_LIFE_FACT_PROMOTE=0          disable all promote
  CHACO_PREF_WINDOW_DAYS=30
  CHACO_PREF_MIN_DAYS=4              merchant/food routine
  CHACO_PREF_SOFT_NOTE_MIN_DAYS=2
  CHACO_PREF_HARD_CONSTRAINT_MIN_DAYS=1
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from server.app.core_tool.core.global_params import DATA_PATH

logger = logging.getLogger(__name__)

_LOCK = threading.RLock()
_CANDIDATES_PATH = Path(DATA_PATH) / "life" / "pref_candidates.json"

_SKIP_NAMES = {"未分类", "unknown", "其他", "其它", "无", "n/a", "-", "—"}

# Explicit constraint language (user-stated on notes / OCR-derived notes)
_HARD_CONSTRAINT_RE = re.compile(
    r"(过敏|不能吃|不要|别给|忌口|不吃|禁用|禁止|绝不能|千万别)",
    re.I,
)
# Soft preference language
_SOFT_PREF_RE = re.compile(
    r"(喜欢|爱吃|爱喝|常去|经常|习惯|偏好|最爱|钟意)",
    re.I,
)


def _enabled() -> bool:
    return str(os.getenv("CHACO_LIFE_FACT_PROMOTE", "1")).strip().lower() not in {
        "0",
        "false",
        "no",
        "off",
    }


def _window_days() -> int:
    try:
        return max(7, min(120, int(os.getenv("CHACO_PREF_WINDOW_DAYS", "30"))))
    except Exception:
        return 30


def _min_days_routine() -> int:
    try:
        return max(2, min(30, int(os.getenv("CHACO_PREF_MIN_DAYS", "4"))))
    except Exception:
        return 4


def _min_days_soft_note() -> int:
    try:
        return max(1, min(30, int(os.getenv("CHACO_PREF_SOFT_NOTE_MIN_DAYS", "2"))))
    except Exception:
        return 2


def _min_days_hard() -> int:
    try:
        return max(1, min(10, int(os.getenv("CHACO_PREF_HARD_CONSTRAINT_MIN_DAYS", "1"))))
    except Exception:
        return 1


def _norm_entity(name: str) -> str:
    text = re.sub(r"\s+", "", str(name or "").strip())
    return text[:40]


def _entity_key(kind: str, name: str) -> str:
    return f"{kind}:{_norm_entity(name).lower()}"


def _load_candidates() -> Dict[str, Any]:
    if not _CANDIDATES_PATH.exists():
        return {"entities": {}, "updated_at": ""}
    try:
        with _CANDIDATES_PATH.open("r", encoding="utf-8") as handle:
            raw = json.load(handle)
        if isinstance(raw, dict) and isinstance(raw.get("entities"), dict):
            return raw
    except Exception:
        pass
    return {"entities": {}, "updated_at": ""}


def _save_candidates(payload: Dict[str, Any]) -> None:
    _CANDIDATES_PATH.parent.mkdir(parents=True, exist_ok=True)
    payload["updated_at"] = datetime.now().isoformat(timespec="seconds")
    tmp = _CANDIDATES_PATH.with_suffix(".json.tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
    os.replace(tmp, _CANDIDATES_PATH)


def _touch_observation(
    entities: Dict[str, Any],
    *,
    kind: str,
    name: str,
    day: str,
    signal: str,
    sample_text: str = "",
    source_item_ids: Optional[List[Any]] = None,
) -> None:
    key = _entity_key(kind, name)
    if not _norm_entity(name) or _norm_entity(name).lower() in {s.lower() for s in _SKIP_NAMES}:
        return
    row = entities.get(key)
    if not isinstance(row, dict):
        row = {
            "key": key,
            "kind": kind,
            "name": str(name).strip()[:80],
            "days": [],
            "signals": {},
            "samples": [],
            "source_item_ids": [],
            "status": "observing",
            "promoted_fact_key": "",
        }
    days: List[str] = [str(d)[:10] for d in (row.get("days") or []) if str(d).strip()]
    if day not in days:
        days.append(day)
    days = sorted(set(days))[-120:]
    row["days"] = days
    signals = row.get("signals") if isinstance(row.get("signals"), dict) else {}
    sig_days = [str(d)[:10] for d in (signals.get(signal) or []) if str(d).strip()]
    if day not in sig_days:
        sig_days.append(day)
    signals[signal] = sorted(set(sig_days))[-120:]
    row["signals"] = signals
    if sample_text:
        samples = [str(s) for s in (row.get("samples") or []) if str(s).strip()]
        if sample_text not in samples:
            samples.append(sample_text[:160])
        row["samples"] = samples[-8:]
    if source_item_ids:
        ids = [str(x) for x in (row.get("source_item_ids") or [])]
        for sid in source_item_ids:
            s = str(sid or "").strip()
            if s and s not in ids:
                ids.append(s)
        row["source_item_ids"] = ids[-40:]
    if row.get("status") not in {"promoted", "rejected"}:
        row["status"] = "observing"
    entities[key] = row


def observe_structured_day(event_date: str, structured: Dict[str, Any]) -> Dict[str, Any]:
    """
    Day-end hook: record observations only (no preference semantic facts).
    Same calendar day counts once per entity regardless of purchase count.
    """
    if not _enabled():
        return {"ok": True, "skipped": True, "reason": "disabled"}

    day = str(event_date or "")[:10]
    if not day:
        return {"ok": False, "error": "missing event_date"}

    accounts = structured.get("accounts") if isinstance(structured.get("accounts"), list) else []
    diet = structured.get("diet") if isinstance(structured.get("diet"), list) else []
    notes = structured.get("notes") if isinstance(structured.get("notes"), list) else []

    with _LOCK:
        store = _load_candidates()
        entities: Dict[str, Any] = store.get("entities") if isinstance(store.get("entities"), dict) else {}
        before = len(entities)

        # Merchants / categories: one day one mark
        seen_merchants: Set[str] = set()
        for row in accounts:
            if not isinstance(row, dict):
                continue
            name = str(row.get("name") or row.get("merchant") or "").strip()
            if not name:
                continue
            ek = _entity_key("merchant", name)
            if ek in seen_merchants:
                continue
            seen_merchants.add(ek)
            _touch_observation(
                entities,
                kind="merchant",
                name=name,
                day=day,
                signal="visit",
                sample_text=f"{day} 消费 {name}",
                source_item_ids=row.get("source_item_ids")
                if isinstance(row.get("source_item_ids"), list)
                else [],
            )

        seen_foods: Set[str] = set()
        for row in diet:
            if not isinstance(row, dict):
                continue
            name = str(row.get("name") or "").strip()
            if not name:
                continue
            ek = _entity_key("food", name)
            if ek in seen_foods:
                continue
            seen_foods.add(ek)
            _touch_observation(
                entities,
                kind="food",
                name=name,
                day=day,
                signal="meal",
                sample_text=f"{day} 饮食 {name}",
                source_item_ids=row.get("source_item_ids")
                if isinstance(row.get("source_item_ids"), list)
                else [],
            )

        for note in notes:
            if not isinstance(note, dict):
                continue
            summary = str(note.get("summary") or "").strip()
            if len(summary) < 4:
                continue
            ids = note.get("source_item_ids") if isinstance(note.get("source_item_ids"), list) else []
            if _HARD_CONSTRAINT_RE.search(summary):
                # entity: use short slice of note as name key
                label = summary[:24]
                _touch_observation(
                    entities,
                    kind="constraint_note",
                    name=label,
                    day=day,
                    signal="hard_constraint",
                    sample_text=summary,
                    source_item_ids=ids,
                )
            elif _SOFT_PREF_RE.search(summary):
                label = summary[:24]
                _touch_observation(
                    entities,
                    kind="pref_note",
                    name=label,
                    day=day,
                    signal="soft_pref",
                    sample_text=summary,
                    source_item_ids=ids,
                )
            # plain notes stay on event layer only (no candidate)

        store["entities"] = entities
        _save_candidates(store)

    return {
        "ok": True,
        "mode": "observe_only",
        "event_date": day,
        "entities_total": len(entities),
        "entities_touched": max(0, len(entities) - before) if False else len(seen_merchants) + len(seen_foods),
        "note": "No preference facts written at day-end; run consolidate_preferences for promotion.",
    }


# Back-compat name used by service.py
def promote_structured_day(event_date: str, structured: Dict[str, Any]) -> Dict[str, Any]:
    return observe_structured_day(event_date, structured)


def _days_in_window(days: List[str], window_start: str, window_end: str) -> List[str]:
    out = []
    for d in days:
        dd = str(d)[:10]
        if window_start <= dd <= window_end:
            out.append(dd)
    return sorted(set(out))


def _build_fact_for_entity(row: Dict[str, Any], *, window_days: List[str], role: str) -> Dict[str, Any]:
    name = str(row.get("name") or "").strip()
    kind = str(row.get("kind") or "")
    n = len(window_days)
    if kind == "merchant":
        text = f"用户近{_window_days()}天内有{n}天与「{name}」相关消费，可能形成惯例"
        predicate = "常消费于"
        value = name
    elif kind == "food":
        text = f"用户近{_window_days()}天内有{n}天记录饮食「{name}」，可能形成饮食惯例"
        predicate = "常食用"
        value = name
    elif kind == "constraint_note":
        sample = (row.get("samples") or ["约束"])[0]
        text = str(sample)
        predicate = "约束"
        value = text[:80]
        role = "constraint"
    else:
        sample = (row.get("samples") or [name])[0]
        text = str(sample)
        predicate = "偏好相关"
        value = text[:80]
        role = "preference"

    first_day = window_days[0] if window_days else date.today().isoformat()
    # Auto multi-day promote still needs user confirm for hard trust (status=proposed)
    return {
        "fact_type": "fact",
        "subject": "用户",
        "predicate": predicate,
        "value": value,
        "text": text,
        "status": "proposed",
        "memory_role": role,
        "memory_domain": "preference",
        "valid_at": f"{first_day}T00:00:00",
        "invalid_at": "",
        "entity_refs": ["用户", name] if name else ["用户"],
        "evidence_text": "；".join(str(s) for s in (row.get("samples") or [])[:3])[:200],
        "evidence_level": "stated" if kind == "constraint_note" else "inferred",
        "source_type": "daily_consolidation",
        "source_ref": f"pref:{row.get('key')}|days={','.join(window_days[:12])}",
    }


def consolidate_preferences(*, as_of: Optional[str] = None) -> Dict[str, Any]:
    """
    Promote observing candidates that meet multi-day thresholds into semantic facts.
    Safe to run daily after day structure.
    """
    if not _enabled():
        return {"ok": True, "skipped": True, "reason": "disabled"}

    end = str(as_of or date.today().isoformat())[:10]
    try:
        end_dt = datetime.strptime(end, "%Y-%m-%d").date()
    except Exception:
        end_dt = date.today()
        end = end_dt.isoformat()
    # Prefer not to count incomplete "today"
    end_dt = end_dt - timedelta(days=0)
    start_dt = end_dt - timedelta(days=_window_days() - 1)
    window_start, window_end = start_dt.isoformat(), end_dt.isoformat()

    min_routine = _min_days_routine()
    min_soft = _min_days_soft_note()
    min_hard = _min_days_hard()

    promoted = 0
    observing = 0
    ready = 0
    errors = 0

    try:
        from server.app.core_tool.core.tinydb_util import db_manager
    except Exception as exc:
        return {"ok": False, "error": f"semantic db unavailable: {exc}"}

    with _LOCK:
        store = _load_candidates()
        entities: Dict[str, Any] = store.get("entities") if isinstance(store.get("entities"), dict) else {}

        for key, row in list(entities.items()):
            if not isinstance(row, dict):
                continue
            if row.get("status") == "rejected":
                continue
            kind = str(row.get("kind") or "")
            days_all = [str(d)[:10] for d in (row.get("days") or [])]
            days_w = _days_in_window(days_all, window_start, window_end)
            signals = row.get("signals") if isinstance(row.get("signals"), dict) else {}

            if kind in {"merchant", "food"}:
                need = min_routine
                role = "routine"
                ok = len(days_w) >= need
            elif kind == "constraint_note":
                hard_days = _days_in_window(
                    [str(d)[:10] for d in (signals.get("hard_constraint") or [])],
                    window_start,
                    window_end,
                )
                days_w = hard_days or days_w
                need = min_hard
                role = "constraint"
                ok = len(days_w) >= need
            elif kind == "pref_note":
                soft_days = _days_in_window(
                    [str(d)[:10] for d in (signals.get("soft_pref") or [])],
                    window_start,
                    window_end,
                )
                days_w = soft_days or days_w
                need = min_soft
                role = "preference"
                ok = len(days_w) >= need
            else:
                continue

            if not ok:
                observing += 1
                row["status"] = "observing"
                row["last_check"] = {
                    "window": [window_start, window_end],
                    "distinct_days": len(days_w),
                    "need": need,
                }
                entities[key] = row
                continue

            ready += 1
            if row.get("status") == "promoted" and row.get("promoted_fact_key"):
                # already promoted; refresh last_check only
                row["last_check"] = {
                    "window": [window_start, window_end],
                    "distinct_days": len(days_w),
                    "need": need,
                    "already_promoted": True,
                }
                entities[key] = row
                continue

            fact = _build_fact_for_entity(row, window_days=days_w, role=role)
            try:
                doc_id = db_manager.upsert_semantic_fact(fact)
                if doc_id:
                    promoted += 1
                    row["status"] = "promoted"
                    row["promoted_at"] = datetime.now().isoformat(timespec="seconds")
                    row["promoted_fact_key"] = str(fact.get("text") or "")[:120]
                    row["last_check"] = {
                        "window": [window_start, window_end],
                        "distinct_days": len(days_w),
                        "need": need,
                        "promoted": True,
                    }
                else:
                    errors += 1
            except Exception:
                errors += 1
                logger.debug("pref promote upsert failed", exc_info=True)
            entities[key] = row

        store["entities"] = entities
        store["last_consolidate"] = {
            "at": datetime.now().isoformat(timespec="seconds"),
            "window": [window_start, window_end],
            "promoted": promoted,
            "ready": ready,
            "observing": observing,
            "errors": errors,
            "standards": {
                "window_days": _window_days(),
                "min_days_routine": min_routine,
                "min_days_soft_note": min_soft,
                "min_days_hard_constraint": min_hard,
            },
        }
        _save_candidates(store)

    return {
        "ok": True,
        "window": {"start": window_start, "end": window_end},
        "promoted": promoted,
        "ready": ready,
        "observing": observing,
        "errors": errors,
        "standards": store.get("last_consolidate", {}).get("standards"),
    }


def get_promotion_standards() -> Dict[str, Any]:
    """Public summary of thresholds for docs / API."""
    return {
        "window_days": _window_days(),
        "min_days_routine_merchant_or_food": _min_days_routine(),
        "min_days_soft_preference_note": _min_days_soft_note(),
        "min_days_hard_constraint_note": _min_days_hard(),
        "same_day_multi_purchase_counts_as": 1,
        "day_end_writes_preference_facts": False,
        "day_end_only_records_observations": True,
        "consolidate_writes_semantic_facts": True,
        "notes": [
            "Preferences may be promoted from events only after multi-day thresholds.",
            "Explicit constraint language can promote faster (default 1 day).",
            "Timeline/event search stays on account/diet/life_events, not semantic facts.",
        ],
    }
