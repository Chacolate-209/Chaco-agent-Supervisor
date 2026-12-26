from __future__ import annotations

import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.core.main_manager.session_entity_extractor import (
    normalize_extracted_fact_payload,
)
from server.app.core_tool.core.tinydb_util import DatabaseManager
from server.app.core_tool.knowledge_agent import time_data, query_planner
from server.app.core_tool.knowledge_agent.agent import KnowledgeAgent, MemoryQueryPlan


def test_subcategory_payload() -> None:
    event = normalize_extracted_fact_payload(
        {
            "domain": "event",
            "subcategory": "plan",
            "text": "用户计划明天去图书馆。",
            "evidence": "明天去图书馆",
            "subject": "用户",
            "entities": [{"name": "用户"}],
        }
    )
    if event.get("subcategory") != "plan" or event.get("memory_role") != "plan":
        raise AssertionError(f"event subcategory not preserved: {event!r}")

    preference = normalize_extracted_fact_payload(
        {
            "domain": "preference",
            "text": "用户要求以后报告都用中文。",
            "evidence": "以后报告都用中文",
            "subject": "用户",
            "entities": [{"name": "用户"}],
        }
    )
    if preference.get("subcategory") != "preference":
        raise AssertionError(f"preference default subcategory missing: {preference!r}")


def test_agent_hints_are_soft_and_not_time_filtered() -> None:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp_dir:
        manager = DatabaseManager(
            str(Path(temp_dir) / "facts.json"),
            vector_sync_enabled=False,
        )
        old_time = (datetime.now() - timedelta(days=60)).replace(microsecond=0).isoformat()
        manager.upsert_semantic_fact(
            {
                "subject": "用户",
                "predicate": "报告语言",
                "value": "以后报告都用中文",
                "text": "用户要求以后报告都用中文。",
                "memory_domain": "preference",
                "subcategory": "constraint",
                "status": "confirmed",
                "evidence_level": "confirmed",
                "evidence_origin": "manual",
                "observed_at": old_time,
                "valid_at": old_time,
            }
        )

        agent = KnowledgeAgent(memory_db=manager)
        # Both hints are deliberately wrong, and the old time scope would have
        # dropped a 60-day-old fact.  The fact must still be retrievable because
        # categories/time are no longer hard filters in memory_search.
        plan = MemoryQueryPlan(
            intent="fact_recall",
            time_scope="last_month",
            domains=["preference"],
            subcategories=["preference"],
            top_k=8,
        )
        items = agent._retrieve_semantic_memory("报告语言", plan)
        fact_items = [
            item for item in items
            if item.get("source_layer") == "semantic" and "报告" in str(item.get("text") or "")
        ]
        if not fact_items:
            raise AssertionError(f"soft hints/time scope removed a valid fact: {items!r}")

        hint_plan = MemoryQueryPlan(
            intent="fact_recall",
            domains=["preference"],
            subcategories=["constraint"],
        )
        matching_bonus = KnowledgeAgent._plan_hint_bonus(
            {"memory_domain": "preference", "subcategory": "constraint"}, hint_plan
        )
        mismatched_bonus = KnowledgeAgent._plan_hint_bonus(
            {"memory_domain": "preference", "subcategory": "constraint"},
            MemoryQueryPlan(intent="fact_recall", domains=["preference"], subcategories=["preference"]),
        )
        if matching_bonus <= mismatched_bonus:
            raise AssertionError(
                f"hint bonus should rank matching categories higher: {matching_bonus} vs {mismatched_bonus}"
            )


def test_fact_filters() -> None:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp_dir:
        manager = DatabaseManager(
            str(Path(temp_dir) / "facts.json"),
            vector_sync_enabled=False,
        )
        manager.upsert_semantic_fact(
            {
                "subject": "用户",
                "predicate": "报告语言",
                "value": "以后报告都用中文",
                "text": "用户要求以后报告都用中文。",
                "memory_domain": "preference",
                "subcategory": "constraint",
                "status": "confirmed",
                "evidence_level": "confirmed",
                "evidence_origin": "manual",
            }
        )
        manager.upsert_semantic_fact(
            {
                "subject": "用户",
                "predicate": "饮品偏好",
                "value": "喜欢喝咖啡",
                "text": "用户喜欢喝咖啡。",
                "memory_domain": "preference",
                "subcategory": "preference",
                "status": "confirmed",
                "evidence_level": "confirmed",
                "evidence_origin": "manual",
            }
        )
        manager.upsert_semantic_fact(
            {
                "subject": "用户",
                "predicate": "昨日行程",
                "value": "去了图书馆",
                "text": "用户昨天去了图书馆。",
                "memory_domain": "event",
                "subcategory": "event",
                "status": "confirmed",
                "evidence_level": "confirmed",
                "evidence_origin": "manual",
            }
        )

        rows = manager.query_semantic_facts(
            "报告",
            top_k=8,
            domains=["preference"],
            subcategories=["constraint"],
            use_vector=False,
        )
        if len(rows) != 1 or rows[0].get("subcategory") != "constraint":
            raise AssertionError(f"explicit subcategory filter failed: {rows!r}")

        rows = manager.query_semantic_facts(
            "咖啡",
            top_k=8,
            domains=["event"],
            use_vector=False,
        )
        if rows:
            raise AssertionError(f"domain filter leaked preference fact: {rows!r}")

        # Role words in the query must not become an implicit hard filter.
        rows = manager.query_semantic_facts(
            "我喜欢什么饮料",
            top_k=8,
            use_vector=False,
        )
        if not any(row.get("subcategory") == "preference" for row in rows):
            raise AssertionError(f"query wording filtered a valid preference: {rows!r}")


def test_time_query() -> None:
    account_materials = {
        "records_by_date": {
            "2026-11-26": [
                {"time": "2026-11-26T09:30:00", "amount": 18, "direction": "expense", "category": "早餐"}
            ]
        }
    }
    schedule_materials = {
        "items_by_date": {
            "2026-11-26": [
                {"id": "s1", "affairs": "项目组会", "status": "done", "completed_at": "2026-11-26T10:00:00"}
            ]
        }
    }
    location_materials = {
        "items_by_date": {
            "2026-11-26": [
                {"id": "l1", "name": "图书馆", "timestamp": "2026-11-26T14:00:00"}
            ]
        }
    }
    diet_rows = [{"name": "牛肉面", "time": "12:00:00", "meal_type": "午餐"}]
    dialogues = [
        {
            "id": 1,
            "timestamp": "2026-11-26 10:00:00",
            "conversation_id": "conv-a",
            "session_id": "s1",
            "user_input": "今天做项目汇报",
            "assistant_response": "好，先列提纲。",
        },
        {
            "id": 2,
            "timestamp": "2026-11-26 11:00:00",
            "conversation_id": "conv-b",
            "session_id": "s2",
            "user_input": "下午去图书馆",
            "assistant_response": "记下了。",
        },
    ]
    def fake_dialogues(day, *, session_id=None, conversation_id=None):
        rows = [dict(row) for row in dialogues]
        if conversation_id is not None:
            rows = [row for row in rows if row.get("conversation_id") == conversation_id]
        return rows

    with (
        patch.object(time_data, "collect_account_material", return_value=account_materials),
        patch.object(time_data, "collect_schedule_material", return_value=schedule_materials),
        patch.object(time_data, "collect_location_material", return_value=location_materials),
        patch.object(time_data, "get_diet_records", return_value=diet_rows),
        patch.object(time_data.history_manager, "get_daily_records_by_date", side_effect=fake_dialogues),
    ):
        result = time_data.search_time_data(date_text="2026-11-26")
    counts = result.get("kind_counts") or {}
    if counts != {"account": 1, "schedule": 1, "diet": 1, "location": 1, "dialogue": 2}:
        raise AssertionError(f"time query kind counts wrong: {result!r}")
    if result.get("structured_count") != 4 or result.get("dialogue_count") != 2:
        raise AssertionError(f"time query aggregate counts wrong: {result!r}")
    diet = [row for row in result["records"] if row.get("kind") == "diet"]
    if len(diet) != 1 or diet[0].get("time") != "2026-11-26 12:00:00":
        raise AssertionError(f"diet time normalization wrong: {diet!r}")

    with (
        patch.object(time_data, "collect_account_material", return_value=account_materials),
        patch.object(time_data, "collect_schedule_material", return_value=schedule_materials),
        patch.object(time_data, "collect_location_material", return_value=location_materials),
        patch.object(time_data, "get_diet_records", return_value=diet_rows),
        patch.object(time_data.history_manager, "get_daily_records_by_date", side_effect=fake_dialogues),
    ):
        filtered = time_data.search_time_data(date_text="2026-11-26", keywords=["图书馆"])
        clock_filtered = time_data.search_time_data(date_text="2026-11-26", clock="12:00")
        kind_filtered = time_data.search_time_data(date_text="2026-11-26", kinds=["account"])
    if {row.get("kind") for row in filtered.get("records") or []} != {"dialogue", "location"}:
        raise AssertionError(f"keyword filter failed: {filtered!r}")
    if len(clock_filtered.get("records") or []) != 1 or clock_filtered["records"][0].get("kind") != "diet":
        raise AssertionError(f"clock filter failed: {clock_filtered!r}")
    if len(kind_filtered.get("records") or []) != 1 or kind_filtered["records"][0].get("kind") != "account":
        raise AssertionError(f"kind filter failed: {kind_filtered!r}")

    with (
        patch.object(time_data, "collect_account_material", return_value=account_materials),
        patch.object(time_data, "collect_schedule_material", return_value=schedule_materials),
        patch.object(time_data, "collect_location_material", return_value=location_materials),
        patch.object(time_data, "get_diet_records", return_value=diet_rows),
        patch.object(time_data.history_manager, "get_daily_records_by_date", side_effect=fake_dialogues),
    ):
        cross = time_data.search_time_data(date_text="2026-11-26", kinds=["dialogue"])
        current = time_data.search_time_data(
            date_text="2026-11-26", kinds=["dialogue"], conversation_id="conv-a"
        )
    if {row.get("conversation_id") for row in cross["records"]} != {"conv-a", "conv-b"}:
        raise AssertionError(f"cross-conversation dialogue missing: {cross!r}")
    if {row.get("conversation_id") for row in current["records"]} != {"conv-a"}:
        raise AssertionError(f"conversation-scoped dialogue wrong: {current!r}")


def test_date_parsing() -> None:
    today = date.today()
    found = time_data.resolve_range_text("11月25日")
    if found != (date(today.year, 11, 25), date(today.year, 11, 25)):
        raise AssertionError(f"Chinese month/day parse failed: {found!r}")
    found = time_data.resolve_range_text("2026年11月25日")
    if found != (date(2026, 11, 25), date(2026, 11, 25)):
        raise AssertionError(f"Chinese full date parse failed: {found!r}")
    monday = today - timedelta(days=today.weekday())
    friday = monday - timedelta(days=7) + timedelta(days=4)
    found = time_data.resolve_range_text("上周五")
    if found != (friday, friday):
        raise AssertionError(f"weekday parse failed: {found!r}")
    found = time_data.resolve_range_text("最近一周")
    if found != (today - timedelta(days=6), today):
        raise AssertionError(f"bounded recent parse failed: {found!r}")
    found = time_data.resolve_range_text("近三天")
    if found != (today - timedelta(days=2), today):
        raise AssertionError(f"near-days parse failed: {found!r}")
    try:
        time_data.resolve_range_text("最近", strict=True)
    except ValueError:
        pass
    else:
        raise AssertionError("vague range should not be treated as a concrete range")


def test_timeline_scope_rules() -> None:
    cases = [
        ("昨天组会说了什么", "", "all"),
        ("上周五的组会怎么安排", "", "all"),
        ("最近一周的组会", "", "all"),
        ("最近组会怎么安排", "", "current"),
        ("最近组会怎么安排", "2026-11-25", "current"),
        ("组会怎么安排", "2026-11-25", "all"),
        ("所有会话里最近说过什么", "", "all"),
        ("当前会话里昨天说了什么", "", "current"),
    ]
    for question, range_text, expected in cases:
        scope, reason = query_planner.infer_timeline_scope(question, range_text)
        if scope != expected:
            raise AssertionError(
                f"scope mismatch for {question!r}/{range_text!r}: {scope} ({reason}) != {expected}"
            )


def test_query_planner() -> None:
    with patch.object(
        query_planner,
        "Chat_llm_json",
        return_value={
            "subqueries": [
                {"query": "报告语言要求", "domains": ["preference"], "subcategories": ["constraint"]},
                {"query": "组会汇报偏好", "domains": ["preference"], "subcategories": ["preference"]},
            ]
        },
    ):
        plans = query_planner.plan_fact_subqueries("报告语言和组会汇报偏好")
    if [item.query for item in plans] != ["报告语言要求", "组会汇报偏好"]:
        raise AssertionError(f"fact planner subqueries wrong: {plans!r}")
    if plans[0].subcategories != ["constraint"]:
        raise AssertionError(f"fact planner category wrong: {plans!r}")

    with patch.object(
        query_planner,
        "Chat_llm_json",
        return_value={
            "start_date": "2026-11-25",
            "end_date": "2026-11-25",
            "subqueries": [
                {"keywords": ["组会"], "kinds": ["dialogue"], "clock": ""},
                {"keywords": ["账目"], "kinds": [], "clock": ""},
                {"keywords": [], "kinds": [], "clock": "15:30"},
            ],
        },
    ):
        plan = query_planner.plan_timeline_query("昨天组会说了什么，账目和下午三点呢", range_text="昨天")
    if plan.start_date.isoformat() != "2026-11-25" or plan.end_date.isoformat() != "2026-11-25":
        raise AssertionError(f"timeline planner range wrong: {plan!r}")
    if plan.scope != "all":
        raise AssertionError(f"timeline planner scope wrong: {plan!r}")
    if plan.subqueries[0].keywords != ["组会"] or plan.subqueries[0].kinds != ["dialogue"]:
        raise AssertionError(f"timeline planner keyword/kind wrong: {plan.subqueries!r}")
    if plan.subqueries[1].keywords != [] or plan.subqueries[1].kinds != ["account"]:
        raise AssertionError(f"category keyword was not moved to kinds: {plan.subqueries!r}")
    if plan.subqueries[2].clock != "15:30":
        raise AssertionError(f"timeline planner clock wrong: {plan.subqueries!r}")


def main() -> None:
    test_subcategory_payload()
    test_agent_hints_are_soft_and_not_time_filtered()
    test_fact_filters()
    test_time_query()
    test_date_parsing()
    test_timeline_scope_rules()
    test_query_planner()
    print("memory retrieval split tests passed")


if __name__ == "__main__":
    main()
