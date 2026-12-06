"""Regression checks for the unified Scout -> Full Retrieval fixes."""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.core.source_eval import SituationSnapshot, build_source_eval_payload
from server.app.core_tool.core.task_io import merge_confirmed_task_package
from server.app.core_tool.delegate_agent.task_packages import render_task_markdown
from server.app.core_tool.knowledge_agent.agent import KnowledgeAgent
from server.app.core_tool.knowledge_agent.query_profile import build_memory_query_profile
from server.app.core_tool.project_memory.service import _experience_terms


def test_profile_priority_and_time() -> None:
    profile = build_memory_query_profile("今天花了多少钱", conversation_id="c1", session_id="s1")
    assert profile.intent_hint == "life_data_lookup", profile.intent_hint
    agent = KnowledgeAgent.__new__(KnowledgeAgent)

    plan, resolution = agent._build_query_plan(
        "上周的消费是多少",
        conversation_id="c1",
        session_id="s1",
        intent_hint="state_followup",
        query_profile=profile.to_dict(),
    )
    assert plan.intent == "state_followup", (plan.intent, resolution)
    assert plan.time_scope == "last_week", plan.time_scope
    assert resolution.source == "explicit", resolution

    plan2, resolution2 = agent._build_query_plan(
        "今天花了多少钱",
        conversation_id="c1",
        session_id="s1",
        query_profile=profile.to_dict(),
    )
    assert plan2.intent == "life_data_lookup", (plan2.intent, resolution2)
    assert plan2.time_scope == "today", plan2.time_scope


def test_core_profile_excludes_project_review() -> None:
    agent = KnowledgeAgent.__new__(KnowledgeAgent)
    row = {
        "memory_id": "project-risk",
        "id": 1,
        "text": "项目A 的风险：不要动生产库",
        "memory_role": "constraint",
        "subject": "用户",
        "status": "confirmed",
        "source_type": "project_review",
        "evidence_origin": "manual",
        "relevance_score": 0.9,
    }
    with patch(
        "server.app.core_tool.knowledge_agent.agent.db_manager.list_semantic_facts",
        return_value=[row],
    ):
        with patch(
            "server.app.core_tool.knowledge_agent.agent.db_manager.query_semantic_facts",
            return_value=[row],
        ):
            got = agent._retrieve_core_memory(query="生产库")
    assert got == [], got


def test_source_eval_does_not_apply_memory() -> None:
    snap = SituationSnapshot(user_goal="我喜欢什么咖啡")
    payload = build_source_eval_payload(
        "我喜欢什么咖啡",
        snap,
        association={
            "scores": {"memory": 0.9, "files": 0.1, "materials": 0.1, "execution": 0.05},
            "share": {"memory": 0.9},
        },
        include_memory=False,
    )
    snapshot = payload["situation_snapshot"]
    assert snapshot["needs_personal_history"] == "unclear", snapshot
    assert snapshot["scene_hints"] != ["memory"], snapshot
    assert "memory" not in payload["association"]["scores"], payload


def test_generic_acceptance_is_marked() -> None:
    package = merge_confirmed_task_package(
        {"title": "交付", "user_goal": "生成一份报告"},
        fallback_query="生成一份报告",
    )
    assert package.get("success_criteria_source") == "generic_fallback", package
    markdown = render_task_markdown("pkg-1", package)
    assert "通用兜底" in markdown, markdown


def test_experience_alias_matches_cut_clip() -> None:
    query_terms = _experience_terms("帮我剪片")
    card_terms = _experience_terms("视频剪辑的节奏控制")
    assert query_terms & card_terms, (query_terms, card_terms)


def main() -> None:
    test_profile_priority_and_time()
    test_core_profile_excludes_project_review()
    test_source_eval_does_not_apply_memory()
    test_generic_acceptance_is_marked()
    test_experience_alias_matches_cut_clip()
    print("unified memory flow regression tests passed")


if __name__ == "__main__":
    main()
