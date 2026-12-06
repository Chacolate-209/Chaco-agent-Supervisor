"""One bounded, scope-aware preflight for supervisor context.

The scout is deliberately not a retriever.  It only decides which memory
boundary may help, exposes a few binding global constraints and current-project
guards, and leaves full bodies to the corresponding retrieval path.
"""

from __future__ import annotations

from typing import Any, Dict, List

from server.app.core_tool.core.tinydb_util import db_manager
from server.app.core_tool.knowledge_agent.query_profile import build_memory_query_profile


_PERSONAL_MARKERS = (
    "之前", "以前", "上次", "记得", "聊过", "说过", "偏好", "习惯", "喜欢", "讨厌",
    "关系", "谁是", "日程", "饮食", "账目", "生活记录", "remember", "recall", "history",
)
_WORK_MARKERS = (
    "项目", "任务", "代码", "系统", "文档", "方案", "设计", "开发", "实现", "修改", "修复",
    "测试", "交付", "报告", "ppt", "论文", "文件", "执行", "工作", "制作", "创作", "生成",
    "视频", "音频", "配音", "剪辑", "脚本", "演讲", "汇报", "网页", "应用", "部署", "重构",
    "build", "create", "implement", "video", "audio", "editing", "presentation", "agent", "code",
)


def _text(value: Any, limit: int = 320) -> str:
    return str(value or "").strip()[:limit]


def _contains_marker(text: str, markers: tuple[str, ...]) -> bool:
    lowered = str(text or "").strip().lower()
    return bool(lowered and any(marker in lowered for marker in markers))


def _rank_summary(items: List[Dict[str, Any]]) -> Dict[str, Any]:
    scores = sorted(
        (max(0.0, min(float(item.get("score") or 0.0), 1.0)) for item in items),
        reverse=True,
    )
    best = scores[0] if scores else 0.0
    runner_up = scores[1] if len(scores) > 1 else 0.0
    margin = max(0.0, best - runner_up)
    if best >= 0.68 or (best >= 0.58 and margin >= 0.12):
        confidence = "high"
    elif best >= 0.44:
        confidence = "medium"
    elif scores:
        confidence = "low"
    else:
        confidence = "none"
    return {
        "best_score": round(best, 4),
        "runner_up_score": round(runner_up, 4),
        "score_margin": round(margin, 4),
        "hit_count": len(scores),
        "confidence": confidence,
    }


def _semantic_probe_summary(payload: Dict[str, Any], *, explicit_signal: bool) -> Dict[str, Any]:
    lexical = [item for item in payload.get("lexical") or [] if isinstance(item, dict)]
    vector = [item for item in payload.get("vector") or [] if isinstance(item, dict)]
    merged: Dict[str, Dict[str, Any]] = {}
    for source, rows in (("lexical", lexical), ("vector", vector)):
        for row in rows:
            key = str(row.get("memory_id") or row.get("id") or "").strip()
            if not key:
                continue
            current = merged.setdefault(key, {"id": key, "signals": []})
            if source not in current["signals"]:
                current["signals"].append(source)
            for field in (
                "relevance_score", "keyword_overlap", "vector_confidence", "status",
                "memory_role", "memory_domain",
            ):
                if row.get(field) not in (None, ""):
                    if field in {"relevance_score", "keyword_overlap", "vector_confidence"}:
                        current[field] = max(float(current.get(field) or 0.0), float(row.get(field) or 0.0))
                    else:
                        current[field] = row.get(field)

    ranked = sorted(
        merged.values(),
        key=lambda item: float(item.get("relevance_score") or 0.0),
        reverse=True,
    )
    best = float(ranked[0].get("relevance_score") or 0.0) if ranked else 0.0
    runner_up = float(ranked[1].get("relevance_score") or 0.0) if len(ranked) > 1 else 0.0
    margin = max(0.0, best - runner_up)
    if best >= 0.68 or (best >= 0.58 and margin >= 0.12):
        confidence = "high"
    elif best >= 0.44:
        confidence = "medium"
    elif ranked:
        confidence = "low"
    else:
        confidence = "none"
    best_signals = list(ranked[0].get("signals") or []) if ranked else []
    if ranked and str(ranked[0].get("status") or "") == "confirmed":
        best_signals.append("confirmed")
    recommend = confidence in {"high", "medium"} or bool(explicit_signal)
    return {
        "recommend": recommend,
        "confidence": confidence,
        "best_score": round(best, 4),
        "runner_up_score": round(runner_up, 4),
        "score_margin": round(margin, 4),
        "hit_count": len(ranked),
        "lexical_hit_count": len(lexical),
        "vector_hit_count": len(vector),
        "evidence_count": sum(1 for item in ranked if str(item.get("status") or "") == "confirmed"),
        "signals": best_signals,
        "reason": "explicit_personal_signal" if explicit_signal else ("hybrid_recall" if ranked else ""),
        "retrieval_source": "memory",
    }


def _project_capture_enabled(conversation_id: str) -> bool:
    cid = str(conversation_id or "").strip()
    if not cid:
        return False
    try:
        from server.app.core_tool.delegate_agent.agent_threads import (
            conversation_agent_store,
        )

        return conversation_agent_store.get_project_capture(cid)
    except Exception:
        return False


def _global_preference_constraints() -> List[Dict[str, str]]:
    """Only user-confirmed, cross-project constraints may bind every task."""
    try:
        rows = db_manager.list_semantic_facts(
            limit=24,
            statuses=["confirmed"],
            sort_by="resolution",
            memory_domains=["preference"],
            source_types=["user_message", "user_confirmed", "manual", ""],
            evidence_origins=["user", "manual"],
            exclude_source_types=["project_review"],
        )
    except Exception:
        return []

    result: List[Dict[str, str]] = []
    seen = set()
    for row in rows:
        content = _text(row.get("text"), 260)
        role = str(row.get("memory_role") or "").strip().lower()
        constraint_signal = role == "constraint" or any(
            token in content.lower()
            for token in (
                "要求", "必须", "不能", "不要", "只能", "需要先",
                "constraint", "must", "must not", "never", "always",
            )
        )
        if not constraint_signal:
            continue
        key = str(row.get("memory_id") or row.get("id") or content).strip()
        if not content or not key or key in seen:
            continue
        seen.add(key)
        result.append({"memory_id": key, "content": content})
        if len(result) >= 3:
            break
    return result


def build_context_scout(
    query: Any,
    *,
    conversation_id: str = "",
    session_id: str = "",
) -> Dict[str, Any]:
    """Build one small preflight envelope for a supervisor turn.

    No returned semantic-memory reference is considered *used*.  Usage and
    reinforcement remain owned by the full retrieval/final-answer path.
    """
    query_text = _text(query, 1600)
    work_like = _contains_marker(query_text, _WORK_MARKERS)
    profile = build_memory_query_profile(
        query_text,
        conversation_id=conversation_id,
        session_id=session_id,
        project_id=conversation_id,
        # Before a task package exists, the turn goal is the narrowest reliable
        # expression of current project purpose. Package opening later replaces
        # this with the confirmed functional_scope for experience-card recall.
        functional_scope=query_text if work_like else "",
    )
    personal_signal = _contains_marker(query_text, _PERSONAL_MARKERS)
    semantic_probe: Dict[str, Any] = {"lexical": [], "vector": []}
    if query_text:
        try:
            probe_kwargs = {"lexical_limit": 6, "vector_limit": 6}
            if profile.time_scope:
                probe_kwargs["time_scope"] = profile.time_scope
            semantic_probe = db_manager.probe_semantic_facts(
                profile.effective_query,
                **probe_kwargs,
            )
        except Exception:
            semantic_probe = {"lexical": [], "vector": []}
    personal_memory = _semantic_probe_summary(semantic_probe, explicit_signal=personal_signal)

    project_guards: List[Dict[str, Any]] = []
    experience_cards: List[Dict[str, Any]] = []
    project_id = _text(conversation_id, 160)
    if project_id and work_like:
        try:
            from server.app.core_tool.project_memory import project_memory_service

            project_guards = project_memory_service.retrieve_project_guardrails(
                project_id,
                query_text,
                limit=3,
            )
        except Exception:
            project_guards = []
    if project_id and query_text and _project_capture_enabled(project_id):
        try:
            from server.app.core_tool.project_memory import project_memory_service

            # The persisted experience index is small and the scout does not
            # sync task folders or read card bodies into the supervisor prompt.
            # Probe it for every substantive query so work recall does not depend
            # on a brittle list of words such as "project", "code" or "PPT".
            experience_cards = project_memory_service.retrieve_related_task_experience(
                query_text,
                project_id=project_id,
                project_profile={"functional_scope": query_text, "user_goal": query_text},
                limit=4,
                sync_index=False,
            )
            # A single incidental shared term is weak evidence.  Keep only
            # cards with a meaningful score; package opening performs the
            # broader full recall against the confirmed task contract.
            experience_cards = [
                item for item in experience_cards
                if isinstance(item, dict) and float(item.get("score") or 0.0) >= 0.18
            ][:2]
        except Exception:
            experience_cards = []

    return {
        "schema_version": 1,
        "query": query_text,
        "query_profile": profile.to_dict(),
        "scope": {
            "conversation_id": project_id,
            "session_id": _text(session_id, 160),
        },
        "continuity": {
            # Recent dialogue is already rendered by TaskProcessor.  This is a
            # declaration of scope, not a second keyword cache.
            "source": "conversation_history",
            "scope": "current_conversation",
        },
        "global_constraints": _global_preference_constraints(),
        "personal_memory": personal_memory,
        "current_project": {
            "recommend": bool(project_guards),
            "guardrails": project_guards,
            "scope": "current_project_only",
            **_rank_summary(project_guards),
        },
        "related_task_experience": {
            "recommend": bool(experience_cards),
            "card_count": len(experience_cards),
            "current_project_count": sum(
                1 for item in experience_cards
                if item.get("experience_scope") == "current_project_history"
            ),
            "cross_project_count": sum(
                1 for item in experience_cards
                if item.get("experience_scope") == "cross_project"
            ),
            **_rank_summary(experience_cards),
            "domains": [
                _text((item.get("experience_card") or {}).get("domain_label"), 90)
                for item in experience_cards
                if isinstance(item, dict)
            ],
            "scope": "reviewed_cards_only",
            "materialize": "task_package_open",
        },
        "constraint_precedence": [
            "system_policy",
            "current_user_request",
            "task_package_constraints",
            "current_project_guardrails",
            "global_work_constraints",
            "related_task_experience",
        ],
        "memory_refs": [],
    }


def render_context_scout(scout: Dict[str, Any]) -> str:
    if not isinstance(scout, dict):
        return ""
    lines: List[str] = ["统一上下文探测（仅作路由和约束提示，不等于已读取完整记忆）："]
    constraints = [item for item in scout.get("global_constraints") or [] if isinstance(item, dict)]
    if constraints:
        lines.append("- 已确认的全局偏好约束：")
        lines.extend(f"  - {_text(item.get('content'), 260)}" for item in constraints)
    guards = [item for item in ((scout.get("current_project") or {}).get("guardrails") or []) if isinstance(item, dict)]
    if guards:
        lines.append("- 当前项目已审核护栏（低于本轮用户要求与任务包约束）：")
        for item in guards:
            label = "风险" if _text(item.get("node_type")) == "risk" else "决策"
            lines.append(f"  - [{label}] {_text(item.get('content'), 240)}")
    personal = scout.get("personal_memory") if isinstance(scout.get("personal_memory"), dict) else {}
    if personal.get("recommend"):
        signals = "/".join(str(item) for item in personal.get("signals") or []) or "intent"
        lines.append(
            "- 个人记忆可能相关："
            f"confidence={personal.get('confidence') or 'none'}，"
            f"best={float(personal.get('best_score') or 0.0):.2f}，"
            f"second={float(personal.get('runner_up_score') or 0.0):.2f}，"
            f"hits={int(personal.get('hit_count') or 0)}，signals={signals}；"
            "需要事实时调用 memory_search；需要某天记录或原话时调用 memory_timeline。"
        )
    experience = scout.get("related_task_experience") if isinstance(scout.get("related_task_experience"), dict) else {}
    if experience.get("recommend"):
        domains = "、".join(item for item in experience.get("domains") or [] if item) or "相关用途域"
        local_count = int(experience.get("current_project_count") or 0)
        cross_count = int(experience.get("cross_project_count") or 0)
        lines.append(
            f"- 已发现 {int(experience.get('card_count') or 0)} 张相关经验卡"
            f"（本项目历史 {local_count}，跨项目 {cross_count}；{domains}）；"
            "确认创建任务包时会按最终 functional_scope 再召回，不把它当硬约束。"
        )
    return "\n".join(lines) if len(lines) > 1 else ""


def render_task_context_scout(scout: Dict[str, Any]) -> str:
    """Bounded context for an executor; experience cards stay package-owned."""
    if not isinstance(scout, dict):
        return ""
    lines: List[str] = []
    for item in scout.get("global_constraints") or []:
        if isinstance(item, dict) and _text(item.get("content")):
            lines.append(f"- [全局偏好约束] {_text(item.get('content'), 260)}")
    current = scout.get("current_project") if isinstance(scout.get("current_project"), dict) else {}
    for item in current.get("guardrails") or []:
        if not isinstance(item, dict) or not _text(item.get("content")):
            continue
        label = "项目风险边界" if _text(item.get("node_type")) == "risk" else "项目已审核决策"
        lines.append(f"- [{label}，低于任务包约束] {_text(item.get('content'), 240)}")
    return "\n".join(lines)
