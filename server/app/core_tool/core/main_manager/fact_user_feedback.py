"""User-driven semantic fact correction (explicit affirm / deny).

Automatic extraction stays humble (proposed); only clear user language
or panel actions should confirm / ignore / supersede facts.
Long-horizon staleness only soft-downgrades confidence at query time.
"""

from __future__ import annotations

import logging
import os
import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

# Explicit affirmation — user accepts a memory claim
_AFFIRM_RE = re.compile(
    r"(确认|没错|对的|是的|就是这样|记对了|可以这么记|记下来吧|按这个记|同意这条|这条对)",
    re.I,
)

# Explicit negation / correction
_DENY_RE = re.compile(
    r"(不对|不是这样|记错了|记错|别记|不要记|取消这条|删掉这条|忽略这条|"
    r"其实不|已经不|不再|并没有|没有过敏|不过敏|不喜欢|不爱|别当|"
    r"说错了|搞错了|纠正一下|更正一下)",
    re.I,
)

_WHITESPACE_RE = re.compile(r"\s+")


def _norm(text: str) -> str:
    return _WHITESPACE_RE.sub("", str(text or "").strip().lower())


def classify_user_feedback(text: str) -> str:
    """Return affirm | deny | none."""
    raw = str(text or "").strip()
    if not raw:
        return "none"
    # Deny takes precedence if both (e.g. 「不对，确认一下…」 rare)
    if _DENY_RE.search(raw):
        return "deny"
    if _AFFIRM_RE.search(raw):
        return "affirm"
    return "none"


def _fact_match_score(user_text: str, fact: Dict[str, Any]) -> float:
    """Heuristic relevance of a fact to a user correction utterance."""
    blob = _norm(user_text)
    if not blob:
        return 0.0
    value = _norm(fact.get("value") or "")
    text = _norm(fact.get("text") or "")
    predicate = _norm(fact.get("predicate") or "")
    score = 0.0
    if value and len(value) >= 2 and value in blob:
        score += 0.55
    if text and len(text) >= 4:
        # partial: any 4-gram of fact text in user text
        for i in range(0, max(0, len(text) - 3)):
            piece = text[i : i + 4]
            if piece in blob:
                score += 0.25
                break
    if predicate and len(predicate) >= 2 and predicate in blob:
        score += 0.1
    # entity refs
    for ref in fact.get("entity_refs") or []:
        r = _norm(ref)
        if r and r != "用户" and len(r) >= 2 and r in blob:
            score += 0.2
            break
    return min(1.0, score)


def _list_active_facts(db_manager) -> List[Tuple[int, Dict[str, Any]]]:
    out: List[Tuple[int, Dict[str, Any]]] = []
    for row in db_manager.memory_facts.all():
        doc_id = getattr(row, "doc_id", None)
        if doc_id is None:
            continue
        if db_manager._should_skip_semantic_fact(row):
            continue
        normalized = db_manager._normalize_semantic_fact_row(row)
        out.append((int(doc_id), normalized))
    return out


def apply_user_fact_feedback(
    user_text: str,
    *,
    db_manager=None,
    min_match: float = 0.45,
    max_hits: int = 1,
) -> Dict[str, Any]:
    """Apply explicit user affirm/deny to matching semantic facts.

    - affirm → status=confirmed, evidence_level=confirmed, source_type=user_confirmed
    - deny   → status=ignored, invalid_at=now (stops recall)
    """
    kind = classify_user_feedback(user_text)
    if kind == "none":
        return {"ok": True, "action": "none", "updated": 0, "ids": []}

    if db_manager is None:
        from server.app.core_tool.core.tinydb_util import db_manager as _db

        db_manager = _db

    candidates = _list_active_facts(db_manager)
    scored: List[Tuple[float, int, Dict[str, Any]]] = []
    for doc_id, fact in candidates:
        score = _fact_match_score(user_text, fact)
        if score >= min_match:
            scored.append((score, doc_id, fact))
    scored.sort(key=lambda item: item[0], reverse=True)
    scored = scored[: max(2, int(max_hits))]

    if not scored:
        # Deny without a clear target: still ok; no silent mass-delete
        return {
            "ok": True,
            "action": kind,
            "updated": 0,
            "ids": [],
            "note": "no_matching_fact",
        }

    # Never silently mutate several similar memories from a short correction.
    # When two candidates are almost equally plausible, leave them untouched so
    # the management UI (or a later explicit statement) can disambiguate them.
    if len(scored) > 1 and (scored[0][0] - scored[1][0]) < 0.15:
        return {
            "ok": True,
            "action": kind,
            "updated": 0,
            "ids": [],
            "note": "ambiguous_matches",
            "candidate_ids": [doc_id for _score, doc_id, _fact in scored[:3]],
        }

    scored = scored[:1]

    now_iso = datetime.now().isoformat(timespec="seconds")
    updated_ids: List[int] = []
    for _score, doc_id, fact in scored:
        try:
            if kind == "affirm":
                # Only boost a recallable candidate; leave ignored/expired alone.
                if fact.get("status") in {"ignored", "expired"}:
                    continue
                patch = {
                    "status": "confirmed",
                    "state": "confirmed",
                    "evidence_level": "confirmed",
                    "source_type": "user_confirmed",
                    "source_ref": f"user_feedback:affirm|{now_iso}",
                    "updated_at": now_iso,
                }
            else:
                patch = {
                    "status": "ignored",
                    "state": "ignored",
                    "invalid_at": now_iso,
                    "source_ref": (
                        str(fact.get("source_ref") or "")
                        + (";" if fact.get("source_ref") else "")
                        + f"user_feedback:deny|{now_iso}"
                    )[:240],
                    "updated_at": now_iso,
                }
            # Preserve identity fields
            patch.setdefault("subject", fact.get("subject"))
            patch.setdefault("predicate", fact.get("predicate"))
            patch.setdefault("value", fact.get("value"))
            patch.setdefault("text", fact.get("text"))
            result = db_manager.update_semantic_fact(doc_id, patch)
            if result:
                updated_ids.append(doc_id)
                if kind == "deny":
                    try:
                        db_manager._delete_memory_fact_vector(doc_id)
                    except Exception:
                        pass
        except Exception:
            logger.debug("user fact feedback update failed doc=%s", doc_id, exc_info=True)

    return {
        "ok": True,
        "action": kind,
        "updated": len(updated_ids),
        "ids": updated_ids,
    }


def stale_days_threshold() -> int:
    """Days without update before soft confidence downgrade (query-time only)."""
    try:
        return max(60, min(730, int(os.getenv("CHACO_FACT_STALE_DAYS", "180"))))
    except Exception:
        return 180


def query_time_staleness_penalty(fact_row: Dict[str, Any]) -> float:
    """Small score penalty for very stale non-confirmed facts (does not change status)."""
    status = str(fact_row.get("status") or fact_row.get("state") or "").strip().lower()
    if status == "confirmed":
        return 0.0
    level = str(fact_row.get("evidence_level") or "").strip().lower()
    if level == "confirmed":
        return 0.0
    stamp = str(
        fact_row.get("updated_at")
        or fact_row.get("observed_at")
        or fact_row.get("valid_at")
        or ""
    ).strip()
    if not stamp:
        return 0.0
    try:
        # handle trailing Z
        cleaned = stamp.replace("Z", "+00:00")
        if "T" in cleaned:
            dt = datetime.fromisoformat(cleaned[:26])
        else:
            dt = datetime.strptime(cleaned[:10], "%Y-%m-%d")
        age_days = (datetime.now() - dt.replace(tzinfo=None)).days
    except Exception:
        return 0.0
    thr = stale_days_threshold()
    if age_days < thr:
        return 0.0
    # Mild: -0.03 after thr, up to -0.08
    extra = min(0.05, (age_days - thr) / 365.0 * 0.05)
    return -0.03 - extra
