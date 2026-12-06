"""Focused checks for the unified supervisor preflight."""

import json
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.core import context_scout
from server.app.core_tool.core.source_eval import render_source_eval_context
from server.app.core_tool.knowledge_agent.agent import KnowledgeAgent


class _FakeDb:
    @staticmethod
    def list_semantic_facts(**kwargs):
        rows = [
            {
                "id": 1,
                "memory_id": "global-constraint",
                "text": "交付前必须完成验证",
                "memory_domain": "preference",
                "memory_role": "constraint",
                "status": "confirmed",
                "source_type": "manual",
                "evidence_origin": "manual",
            },
            {
                "id": 2,
                "memory_id": "project-risk",
                "text": "某项目的旧风险不能直接全局化",
                "memory_domain": "preference",
                "memory_role": "constraint",
                "status": "confirmed",
                "source_type": "project_review",
                "evidence_origin": "manual",
            },
        ]

        def allowed(value, candidates):
            values = {str(item).strip().lower() for item in (candidates or [])}
            return not values or str(value or "").strip().lower() in values

        result = []
        for row in rows:
            if not allowed(row.get("memory_domain"), kwargs.get("memory_domains")):
                continue
            if not allowed(row.get("memory_role"), kwargs.get("memory_roles")):
                continue
            if not allowed(row.get("source_type"), kwargs.get("source_types")):
                continue
            if not allowed(row.get("evidence_origin"), kwargs.get("evidence_origins")):
                continue
            excluded = {str(item).strip().lower() for item in (kwargs.get("exclude_source_types") or [])}
            if str(row.get("source_type") or "").strip().lower() in excluded:
                continue
            result.append(row)
        return result

    @staticmethod
    def probe_semantic_facts(*_args, **kwargs):
        assert kwargs == {"lexical_limit": 6, "vector_limit": 6}, kwargs
        return {
            "lexical": [
                {
                    "id": 3,
                    "memory_id": "presentation-style",
                    "status": "confirmed",
                    "keyword_overlap": 0.62,
                    "relevance_score": 0.72,
                }
            ],
            "vector": [
                {
                    "id": 3,
                    "memory_id": "presentation-style",
                    "status": "confirmed",
                    "vector_confidence": 0.84,
                    "relevance_score": 0.81,
                },
                {
                    "id": 4,
                    "memory_id": "presentation-language",
                    "status": "proposed",
                    "vector_confidence": 0.45,
                    "relevance_score": 0.43,
                },
            ],
        }


def main() -> None:
    original = context_scout.db_manager
    context_scout.db_manager = _FakeDb()  # type: ignore[assignment]
    try:
        scout = context_scout.build_context_scout("请记得我的演示偏好")
    finally:
        context_scout.db_manager = original

    assert scout["personal_memory"]["recommend"] is True, scout
    assert scout["personal_memory"]["hit_count"] == 2, scout
    assert scout["personal_memory"]["lexical_hit_count"] == 1, scout
    assert scout["personal_memory"]["vector_hit_count"] == 2, scout
    assert scout["personal_memory"]["confidence"] == "high", scout
    assert scout["personal_memory"]["best_score"] == 0.81, scout
    assert set(scout["personal_memory"]["signals"]) == {"lexical", "vector", "confirmed"}, scout
    assert "text" not in scout["personal_memory"], scout
    profile = scout["query_profile"]
    assert profile["raw_query"] == "请记得我的演示偏好", profile
    assert profile["intent_hint"] == "fact_recall", profile
    assert scout["memory_refs"] == [], scout
    constraints = scout["global_constraints"]
    assert [item["memory_id"] for item in constraints] == ["global-constraint"], constraints
    rendered = context_scout.render_context_scout(scout)
    assert "memory_search" in rendered, rendered

    agent = KnowledgeAgent.__new__(KnowledgeAgent)
    plan, resolution = agent._build_query_plan(
        "请记得我的演示偏好",
        conversation_id="project-a",
        session_id="session-a",
        anchors={"entities": ["演示文稿"], "time_scope": "last_month"},
        query_profile=profile,
    )
    assert resolution.reason == "shared_query_profile", resolution
    assert plan.intent == profile["intent_hint"], plan
    assert plan.time_scope == "last_month", plan
    assert plan.query_profile["raw_query"] == profile["raw_query"], plan.query_profile
    assert plan.query_profile["conversation_id"] == "project-a", plan.query_profile
    assert plan.anchors["entities"] == ["演示文稿"], plan.anchors

    source_scores = agent._summarize_source_scores(
        [
            {"source_layer": "semantic", "score": 0.82},
            {"source_layer": "semantic", "score": 0.51},
            {"source_layer": "episode", "score": 0.33},
        ]
    )
    assert source_scores["semantic"]["confidence"] == "high", source_scores
    assert source_scores["semantic"]["candidate_count"] == 2, source_scores
    assert source_scores["episode"]["confidence"] == "low", source_scores

    source_eval = json.loads(
        render_source_eval_context(
            {
                "enabled_sources": ["files", "materials"],
                "association": {
                    "scores": {"memory": 0.92, "files": 0.3, "materials": 0.2, "execution": 0.1}
                },
                "recommended": [],
            }
        )
    )
    assert "memory" not in source_eval["association"], source_eval
    print("context scout tests passed")


if __name__ == "__main__":
    main()
