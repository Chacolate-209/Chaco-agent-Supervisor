"""Conservative LLM reconciliation for semantic facts.

The storage layer already deduplicates exact keys and replaces facts inside the
same slot.  What it cannot do is recognise that a *new* fact contradicts an
older one that uses a different slot (e.g. "不吃辣" vs "爱吃辣", or a changed
job/city/relationship).  This module asks the model once per new high-value fact
whether any semantically close neighbour is contradicted, and expires only when
the new statement is grounded in the user's own words.

Rules that keep it safe:
- only facts with user/manual evidence can retire an older fact;
- pinned facts are never retired;
- the model must name the old memory id and say "contradicts";
- failure is silent and never blocks consolidation.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime
from typing import Any, Dict, List, Optional

from server.app.core_tool.core.chat_llm import Chat_llm_json

logger = logging.getLogger(__name__)

MAX_FACTS_PER_RUN = max(1, int(os.getenv("CHACO_MEMORY_RECONCILE_MAX_FACTS", "6") or 6))
MIN_CANDIDATE_SCORE = 0.35
MAX_CANDIDATES = 4
_RECONCILE_ENABLED = str(
    os.getenv("CHACO_MEMORY_RECONCILE_ENABLED", "1") or "1"
).strip().lower() not in {"0", "false", "no", "off"}

_RECONCILE_PROMPT = """
你是长期记忆的冲突裁决器。给定一条“新事实”和若干“旧事实”，判断新事实是否推翻某条旧事实。

只输出 JSON 对象，不要解释。格式：
{"results": [{"old_memory_id": "旧事实的 memory_id", "relation": "contradicts|refines|unrelated", "reason": "一句话"}]}

判定规则：
1. contradicts：两者不能同时为真。例如“用户不吃辣”与“用户爱吃辣”、“用户在上海工作”与“用户已搬到北京”、“用户养猫”与“用户对猫毛过敏无法养猫”。
2. refines：新事实是旧事实的补充或更具体，不否定旧事实。例如“用户喜欢咖啡”与“用户早上喝美式”。
3. unrelated：主体不同、方面不同，或信息不足以判断。
4. 宁缺毋滥。不确定时一律用 unrelated，绝不为了显得聪明而判冲突。
5. 只针对给出的旧事实判断，不要引入外部常识。

新事实：
{new_fact}

旧事实：
{candidates}
"""


def _fact_brief(fact: Dict[str, Any]) -> Dict[str, str]:
    return {
        "memory_id": str(fact.get("memory_id") or ""),
        "text": str(fact.get("text") or "")[:300],
        "memory_role": str(fact.get("memory_role") or ""),
        "status": str(fact.get("status") or ""),
        "valid_at": str(fact.get("valid_at") or "")[:19],
    }


def _eligible_new_fact(fact: Dict[str, Any]) -> bool:
    if str(fact.get("status") or "") not in {"proposed", "confirmed"}:
        return False
    if str(fact.get("memory_role") or "") in {"resource", "practice"}:
        return False
    if not str(fact.get("text") or "").strip():
        return False
    # Only a statement grounded in the user can retire something the user
    # previously said.  Assistant guesses and file inferences stay additive.
    return (
        str(fact.get("evidence_origin") or "") in {"user", "manual"}
        and str(fact.get("evidence_level") or "") in {"stated", "confirmed"}
    )


def _find_candidates(db_manager, fact: Dict[str, Any]) -> List[Dict[str, Any]]:
    try:
        rows = db_manager.query_semantic_facts(
            str(fact.get("text") or ""),
            top_k=MAX_CANDIDATES + 3,
            statuses=["confirmed", "proposed"],
            use_vector=True,
        )
    except Exception as exc:
        logger.debug("fact reconcile candidate search failed", exc_info=exc)
        return []

    candidates: List[Dict[str, Any]] = []
    seen = set()
    for row in rows:
        memory_id = str(row.get("memory_id") or "").strip()
        if not memory_id or memory_id == str(fact.get("memory_id") or ""):
            continue
        if memory_id in seen:
            continue
        if str(row.get("subject") or "") != str(fact.get("subject") or ""):
            continue
        if str(row.get("normalized_key") or "") == str(fact.get("normalized_key") or ""):
            continue
        try:
            score = float(row.get("score") or 0.0)
        except (TypeError, ValueError):
            score = 0.0
        if score < MIN_CANDIDATE_SCORE:
            continue
        seen.add(memory_id)
        candidates.append(row)
        if len(candidates) >= MAX_CANDIDATES:
            break
    return candidates


def _ask_model(fact: Dict[str, Any], candidates: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    prompt = _RECONCILE_PROMPT.replace(
        "{new_fact}",
        json.dumps(_fact_brief(fact), ensure_ascii=False),
    ).replace(
        "{candidates}",
        json.dumps([_fact_brief(item) for item in candidates], ensure_ascii=False),
    )
    try:
        raw = Chat_llm_json(message="", prompt=prompt, flag=0)
        parsed = json.loads(str(raw or "").strip())
    except Exception as exc:
        logger.debug("fact reconcile model call failed", exc_info=exc)
        return []
    if isinstance(parsed, dict):
        parsed = parsed.get("results") or parsed.get("items") or []
    return [item for item in parsed if isinstance(item, dict)] if isinstance(parsed, list) else []


def reconcile_new_facts(
    facts: List[Dict[str, Any]],
    *,
    db_manager=None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Expire contradicted facts after daily consolidation.

    Returns a small report used by tests/logs; never raises.
    """
    if not _RECONCILE_ENABLED or not facts:
        return {"checked": 0, "expired": 0, "skipped": "disabled_or_empty"}

    if db_manager is None:
        from server.app.core_tool.core.tinydb_util import db_manager as _db

        db_manager = _db

    checked = 0
    expired = 0
    normalized_facts: List[Dict[str, Any]] = []
    for item in facts[:MAX_FACTS_PER_RUN]:
        row: Optional[Dict[str, Any]] = None
        if isinstance(item, dict):
            row = dict(item)
        else:
            try:
                doc_id = int(item)
            except (TypeError, ValueError):
                continue
            stored = db_manager.memory_facts.get(doc_id=doc_id)
            if stored:
                row = dict(stored)
                row["id"] = doc_id
        if row:
            normalized_facts.append(row)

    for fact in normalized_facts:
        if not _eligible_new_fact(fact):
            continue
        candidates = _find_candidates(db_manager, fact)
        if not candidates:
            continue
        checked += 1
        candidate_by_id = {
            str(item.get("memory_id") or ""): item for item in candidates
        }
        for verdict in _ask_model(fact, candidates):
            if str(verdict.get("relation") or "").strip().lower() != "contradicts":
                continue
            old_id = str(verdict.get("old_memory_id") or "").strip()
            old = candidate_by_id.get(old_id)
            if not old or old.get("pinned"):
                continue
            if str(old.get("status") or "") not in {"confirmed", "proposed"}:
                continue
            if dry_run:
                logger.info(
                    "fact reconcile (dry-run): %s would expire %s",
                    fact.get("memory_id"),
                    old_id,
                )
                continue
            try:
                db_manager.update_semantic_fact(
                    int(old.get("id")),
                    {
                        "status": "expired",
                        "state": "expired",
                        "invalid_at": datetime.now().isoformat(timespec="seconds"),
                        "expired_by_memory_id": str(fact.get("memory_id") or ""),
                    },
                )
                expired += 1
            except Exception:
                logger.debug("fact reconcile expire failed", exc_info=True)

    if checked or expired:
        logger.info(
            "fact reconcile: checked=%s expired=%s dry_run=%s",
            checked,
            expired,
            dry_run,
        )
    return {"checked": checked, "expired": expired}
