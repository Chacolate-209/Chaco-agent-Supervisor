"""Small, reusable user context for task execution.

This module deliberately does not decide whether memory should be searched from
keywords.  The supervisor and workbench call it for every actionable task; it
then returns only a few durable work preferences, query-relevant facts and
resource pointers.  Full documents remain in the file/source systems.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List

from server.app.core_tool.core.tinydb_util import db_manager


_ACTIVE_STATUSES = {"confirmed", "proposed"}
_DORMANT_STRENGTH = 0.2


def _status_rank(row: Dict[str, Any]) -> int:
    return {
        "confirmed": 3,
        "proposed": 2,
    }.get(str(row.get("status") or row.get("state") or "").strip().lower(), 0)


def _safe_candidate(row: Dict[str, Any]) -> bool:
    status = str(row.get("status") or row.get("state") or "").strip().lower()
    if status not in _ACTIVE_STATUSES:
        return False
    # Dormant facts are still searchable, but they should not be injected into
    # every task package just because they once existed.
    try:
        strength = float(row.get("strength") if row.get("strength") is not None else 1.0)
    except (TypeError, ValueError):
        strength = 1.0
    if strength < _DORMANT_STRENGTH:
        return False
    if status != "proposed":
        return True
    return (
        str(row.get("evidence_origin") or "").strip().lower() in {"user", "manual"}
        and str(row.get("evidence_level") or "").strip().lower() in {"stated", "confirmed"}
    )


def _dedupe_rows(rows: Iterable[Dict[str, Any]], *, limit: int) -> List[Dict[str, Any]]:
    normalized_limit = max(0, int(limit))
    if normalized_limit == 0:
        return []
    out: List[Dict[str, Any]] = []
    seen = set()
    for row in rows:
        text = str(row.get("text") or "").strip()
        key = str(row.get("memory_id") or row.get("normalized_key") or text).strip()
        if not text or not key or key in seen:
            continue
        seen.add(key)
        out.append(dict(row))
        if len(out) >= normalized_limit:
            break
    return out


def _row_identity(row: Dict[str, Any]) -> str:
    return str(
        row.get("memory_id")
        or row.get("normalized_key")
        or row.get("text")
        or ""
    ).strip()


def _resource_pointer(row: Dict[str, Any]) -> Dict[str, str]:
    return {
        "title": str(row.get("value") or row.get("text") or "").strip()[:240],
        "source_ref": str(row.get("resource_locator") or row.get("source_ref") or "").strip()[:500],
        "text": str(row.get("text") or "").strip()[:320],
    }


def _memory_reference(row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": row.get("id"),
        "memory_id": str(row.get("memory_id") or "").strip(),
        "text": str(row.get("text") or "").strip()[:500],
        "subject": str(row.get("subject") or "").strip()[:160],
        "predicate": str(row.get("predicate") or "").strip()[:160],
        "value": str(row.get("value") or "").strip()[:500],
        "fact_type": str(row.get("fact_type") or "fact").strip().lower()[:40],
        "status": str(row.get("status") or "proposed").strip().lower()[:40],
        "memory_role": str(row.get("memory_role") or "").strip().lower()[:80],
        "memory_domain": str(row.get("memory_domain") or "").strip().lower()[:40],
        "score": float(row.get("score") or 0.0),
    }


def _has_resource_locator(row: Dict[str, Any]) -> bool:
    return bool(str(row.get("resource_locator") or "").strip())


def _relevant_enough(row: Dict[str, Any]) -> bool:
    try:
        overlap = float(row.get("keyword_overlap") or 0.0)
        score = float(row.get("score") or 0.0)
    except (TypeError, ValueError):
        return False
    return overlap >= 0.12 or score >= 0.24


def build_lightweight_memory_context(
    query: Any,
    *,
    preference_limit: int = 4,
    practice_limit: int = 3,
    relevant_limit: int = 3,
    resource_limit: int = 3,
) -> Dict[str, Any]:
    """Return bounded task context without invoking an LLM.

    Work preferences are intentionally global and broad.  Life preferences are
    not injected into work execution.  Proposed candidates can be used only as
    soft context when their evidence came directly from the user.
    """

    query_text = str(query or "").strip()
    try:
        all_rows = db_manager.list_semantic_facts(
            limit=160,
            statuses=sorted(_ACTIVE_STATUSES),
            sort_by="resolution",
        )
    except Exception:
        all_rows = []

    work_rows = [
        row
        for row in all_rows
        if _safe_candidate(row)
        and str(row.get("memory_domain") or "").strip().lower() == "preference"
        and str(row.get("source_type") or "").strip().lower() != "project_review"
        and str(row.get("subject") or "").strip() in {"", "用户"}
    ]
    work_rows.sort(
        key=lambda row: (
            _status_rank(row),
            str(row.get("updated_at") or row.get("valid_at") or ""),
        ),
        reverse=True,
    )
    work_preferences = _dedupe_rows(work_rows, limit=preference_limit)

    try:
        relevant_rows = db_manager.query_semantic_facts(
            query_text,
            top_k=max(12, relevant_limit + resource_limit + 4),
            use_vector=False,
        ) if query_text else []
    except Exception:
        relevant_rows = []

    work_practices = _dedupe_rows(
        (
            row
            for row in relevant_rows
            if _safe_candidate(row)
            and _relevant_enough(row)
            and str(row.get("memory_domain") or "").strip().lower() == "preference"
            and (
                str(row.get("source_type") or "").strip().lower() == "project_review"
                or str(row.get("memory_role") or "").strip().lower() == "practice"
            )
        ),
        limit=practice_limit,
    )

    resources = _dedupe_rows(
        (
            row
            for row in relevant_rows
            if _safe_candidate(row)
            and _relevant_enough(row)
            and _has_resource_locator(row)
            and str(row.get("memory_domain") or "").strip().lower() == "resource"
        ),
        limit=resource_limit,
    )
    specialized_keys = {
        _row_identity(row)
        for row in list(work_preferences) + list(work_practices) + list(resources)
        if _row_identity(row)
    }
    relevant_memory = _dedupe_rows(
        (
            row
            for row in relevant_rows
            if _safe_candidate(row)
            and _relevant_enough(row)
            and str(row.get("memory_domain") or "").strip().lower() != "event"
            and _row_identity(row) not in specialized_keys
        ),
        limit=relevant_limit,
    )

    referenced_rows = _dedupe_rows(
        list(work_preferences) + list(work_practices) + list(relevant_memory) + list(resources),
        limit=preference_limit + practice_limit + relevant_limit + resource_limit,
    )
    return {
        "work_preferences": [str(row.get("text") or "").strip() for row in work_preferences],
        "work_preference_items": [dict(row) for row in work_preferences],
        "work_practices": [str(row.get("text") or "").strip() for row in work_practices],
        "work_practice_items": [dict(row) for row in work_practices],
        "relevant_memory": [str(row.get("text") or "").strip() for row in relevant_memory],
        "resource_refs": [_resource_pointer(row) for row in resources],
        "memory_refs": [_memory_reference(row) for row in referenced_rows],
        "candidate_count": sum(
            1
            for row in work_preferences + work_practices + relevant_memory + resources
            if str(row.get("status") or row.get("state") or "").strip().lower() == "proposed"
        ),
    }


def render_lightweight_memory_context(context: Dict[str, Any]) -> str:
    lines: List[str] = []
    preferences = [str(item).strip() for item in context.get("work_preferences") or [] if str(item).strip()]
    preference_items = [item for item in context.get("work_preference_items") or [] if isinstance(item, dict)]
    practices = [str(item).strip() for item in context.get("work_practices") or [] if str(item).strip()]
    relevant = [str(item).strip() for item in context.get("relevant_memory") or [] if str(item).strip()]
    resources = [item for item in context.get("resource_refs") or [] if isinstance(item, dict)]
    if preferences:
        lines.append("[偏好（仅作执行参考）]")
        for index, item in enumerate(preferences):
            detail = preference_items[index] if index < len(preference_items) else {}
            candidate = str(detail.get("status") or "").strip().lower() == "proposed"
            lines.append(f"- {item}" + ("（候选，不能当作硬性规则）" if candidate else ""))
    if practices:
        if lines:
            lines.append("")
        lines.append("[与本任务相关、经用户确认的工作经验]")
        lines.extend(f"- {item}" for item in practices)
    if relevant:
        if lines:
            lines.append("")
        lines.append("[与本任务相关的记忆]")
        lines.extend(f"- {item}" for item in relevant)
    if resources:
        if lines:
            lines.append("")
        lines.append("[可按需读取的资料线索]")
        for item in resources:
            title = str(item.get("title") or item.get("text") or "资料").strip()
            source_ref = str(item.get("source_ref") or "").strip()
            lines.append(f"- {title}" + (f"（{source_ref}）" if source_ref else ""))
    return "\n".join(lines).strip()


def build_planner_memory_brief(query: Any, *, limit: int = 3) -> Dict[str, Any]:
    """Tiny pre-routing brief: only broad work constraints/preferences."""
    context = build_lightweight_memory_context(
        query,
        preference_limit=max(1, min(int(limit or 3), 3)),
        practice_limit=0,
        relevant_limit=0,
        resource_limit=0,
    )
    lines: List[str] = []
    for row in context.get("work_preference_items") or []:
        if not isinstance(row, dict):
            continue
        text = str(row.get("text") or "").strip()
        if not text:
            continue
        role = str(row.get("memory_role") or "").strip().lower()
        status = str(row.get("status") or "proposed").strip().lower()
        constraint_signal = role == "constraint" or any(
            token in text.lower()
            for token in ("要求", "必须", "不能", "不要", "只能", "must", "never")
        )
        role_label = "约束" if constraint_signal else "偏好"
        trust_label = "已确认" if status == "confirmed" else "候选"
        lines.append(f"- [{trust_label}{role_label}] {text}")
    return {
        "text": "\n".join(lines).strip(),
        "memory_refs": list(context.get("memory_refs") or []),
    }

