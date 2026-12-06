from __future__ import annotations

import sys
import tempfile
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
    materials = {
        "account": {
            "records_by_date": {
                "2026-11-26": [
                    {"time": "2026-11-26T09:30:00", "amount": 18, "direction": "expense", "category": "早餐"}
                ]
            }
        },
        "schedule": {"items_by_date": {}},
        "diet": {"items_by_date": {}},
        "location": {"items_by_date": {}},
    }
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
    with patch.object(time_data, "collect_time_event_materials", return_value=materials), patch.object(
        time_data.history_manager, "get_daily_records_by_date", return_value=dialogues
    ):
        result = time_data.search_time_data(date_text="2026-11-26")
    if result.get("structured_count") != 1 or result.get("dialogue_count") != 2:
        raise AssertionError(f"time query counts wrong: {result!r}")
    if {row.get("conversation_id") for row in result["records"] if row.get("source") == "dialogue"} != {
        "conv-a",
        "conv-b",
    }:
        raise AssertionError(f"cross-conversation dialogue missing: {result!r}")

    with patch.object(time_data, "collect_time_event_materials", return_value=materials), patch.object(
        time_data.history_manager, "get_daily_records_by_date", return_value=dialogues
    ):
        filtered = time_data.search_time_data(date_text="2026-11-26", query="图书馆")
    if len(filtered.get("records") or []) != 1:
        raise AssertionError(f"time query filter failed: {filtered!r}")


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
                {"query": "组会", "sources": ["dialogue"]},
                {"query": "日程", "sources": ["structured"]},
            ],
        },
    ):
        plan = query_planner.plan_timeline_query("昨天组会说了什么，日程呢", range_text="昨天")
    if plan.start_date.isoformat() != "2026-11-25" or plan.end_date.isoformat() != "2026-11-25":
        raise AssertionError(f"timeline planner range wrong: {plan!r}")
    if [item.sources for item in plan.subqueries] != [["dialogue"], ["structured"]]:
        raise AssertionError(f"timeline planner sources wrong: {plan!r}")


def main() -> None:
    test_subcategory_payload()
    test_fact_filters()
    test_time_query()
    test_query_planner()
    print("memory retrieval split tests passed")


if __name__ == "__main__":
    main()
