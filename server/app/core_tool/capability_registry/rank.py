"""Lightweight ranking of local work-profile brief items against a task text.

Used by local CLI auto-selection only. No network transport and no LLM calls.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

# Latin words; continuous CJK is expanded into character n-grams separately.
_LATIN_RE = re.compile(r"[a-z0-9_]{2,}", re.IGNORECASE)
_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]+")
# Lightweight phrase splits (space / punctuation / separators).
_PHRASE_SPLIT_RE = re.compile(r"[\s,，。；;、|/\\]+")


def _normalize_text(value: Any) -> str:
    return str(value or "").strip().lower()


def _cjk_ngrams(run: str, *, sizes: Sequence[int] = (2, 3)) -> List[str]:
    out: List[str] = []
    n = len(run)
    if n < 2:
        return out
    for size in sizes:
        if n < size:
            continue
        for i in range(0, n - size + 1):
            out.append(run[i : i + size])
    # Also keep full run when short enough to be a meaningful phrase.
    if 2 <= n <= 8:
        out.append(run)
    return out


def _tokens(text: str) -> List[str]:
    """Tokenize mixed CN/EN text for keyword overlap scoring."""
    if not text:
        return []
    found: List[str] = []
    for m in _LATIN_RE.finditer(text):
        found.append(m.group(0).lower())
    for m in _CJK_RUN_RE.finditer(text):
        found.extend(_cjk_ngrams(m.group(0)))
    # Deduplicate while preserving order.
    seen = set()
    ordered: List[str] = []
    for tok in found:
        if tok in seen:
            continue
        seen.add(tok)
        ordered.append(tok)
    return ordered


def _phrases(text: str) -> List[str]:
    return [p for p in _PHRASE_SPLIT_RE.split(text) if len(p) >= 2]


def _overlap_score(task_tokens: Sequence[str], task_text: str, candidate: str) -> int:
    """Score how well candidate text matches the task."""
    cand = _normalize_text(candidate)
    if not cand or not task_text:
        return 0
    score = 0
    # Whole-phrase containment (cheap and strong signal).
    if len(cand) >= 4 and cand in task_text:
        score += 8
    if len(task_text) >= 4 and task_text in cand:
        score += 6

    # Phrase-level hits from suitable_for bullet fragments.
    for phrase in _phrases(cand):
        if len(phrase) >= 2 and phrase in task_text:
            score += 5 if len(phrase) >= 4 else 3

    cand_tokens = _tokens(cand)
    if not cand_tokens:
        return score

    task_set = set(task_tokens)
    hits = 0
    for tok in cand_tokens:
        if tok in task_set:
            hits += 1
            score += 3 if len(tok) >= 3 else 2
        elif len(tok) >= 2 and tok in task_text:
            hits += 1
            score += 1
    # Soft density bonus when several tokens match.
    if hits >= 2:
        score += min(hits, 4)
    return score


def score_cli_brief_item(
    task_text: str,
    item: Dict[str, Any],
    *,
    task_tokens: Optional[Sequence[str]] = None,
) -> Tuple[int, Dict[str, Any]]:
    """Return (score, detail) for one selection-brief item.

    Higher score = better match. Negative components from not_suitable_for.
    """
    text = _normalize_text(task_text)
    tokens = list(task_tokens) if task_tokens is not None else _tokens(text)
    detail: Dict[str, Any] = {
        "entry_id": item.get("id"),
        "target": ((item.get("ref") or {}).get("target") if isinstance(item.get("ref"), dict) else None)
        or item.get("target"),
        "preference_rank": int(item.get("preference_rank") or 100),
        "parts": {},
    }

    if not item.get("selectable", True):
        detail["parts"]["gate"] = "not_selectable"
        return -10_000, detail

    suitable = str(item.get("suitable_for") or "")
    not_suitable = str(item.get("not_suitable_for") or "")
    tags = item.get("tags") or []
    caps = item.get("capabilities") or []

    s_suitable = _overlap_score(tokens, text, suitable)
    s_not = _overlap_score(tokens, text, not_suitable)
    s_tags = 0
    for tag in tags:
        tag_text = _normalize_text(tag)
        if not tag_text:
            continue
        if tag_text in text:
            s_tags += 4
        elif any(tok == tag_text for tok in tokens):
            s_tags += 3

    s_caps = 0
    for cap in caps:
        if not isinstance(cap, dict):
            continue
        s_caps += _overlap_score(tokens, text, str(cap.get("name") or ""))
        s_caps += _overlap_score(tokens, text, str(cap.get("description") or ""))

    # Base floor so confirmed items still order by preference when no keyword hit.
    base = 1
    total = base + s_suitable + s_tags + s_caps - s_not
    detail["parts"] = {
        "base": base,
        "suitable_for": s_suitable,
        "not_suitable_for": -s_not,
        "tags": s_tags,
        "capabilities": s_caps,
        "total": total,
    }
    return total, detail


def rank_cli_brief_items(
    task_text: str,
    items: Sequence[Dict[str, Any]],
    *,
    allowed_targets: Optional[Sequence[str]] = None,
) -> List[Dict[str, Any]]:
    """Rank cli_agent brief items for a task.

    Returns scored rows sorted best-first:
      score desc, preference_rank asc, target name asc.
    Only items with a resolvable ref.target are kept.
    If allowed_targets is set, filter to those provider names.
    """
    text = _normalize_text(task_text)
    tokens = _tokens(text)
    allowed = {str(t).strip().lower() for t in (allowed_targets or []) if str(t).strip()} or None

    ranked: List[Dict[str, Any]] = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("kind") or "").strip()
        # Allow cli agents and local toolkit runtime profiles for scheduler ranking.
        if kind and kind not in {"cli_agent", "toolkit_runtime", "toolkit_skill"}:
            continue
        ref = item.get("ref") if isinstance(item.get("ref"), dict) else {}
        target = str(ref.get("target") or item.get("target") or "").strip().lower()
        if kind == "toolkit_runtime" and not target:
            target = "toolkit"
        if not target:
            continue
        if allowed is not None and target not in allowed:
            continue

        score, detail = score_cli_brief_item(text, item, task_tokens=tokens)
        if score <= -10_000:
            continue
        ranked.append(
            {
                "target": target,
                "entry_id": str(item.get("id") or ""),
                "score": score,
                "preference_rank": int(item.get("preference_rank") or 100),
                "title": item.get("title"),
                "suitable_for": str(item.get("suitable_for") or "")[:200],
                "detail": detail,
            }
        )

    ranked.sort(key=lambda row: (-int(row["score"]), int(row["preference_rank"]), str(row["target"])))
    return ranked
