from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.agent_workbench._role_context import extract_explicit_preference_signal
from server.app.core_tool.core.main_manager.session_entity_extractor import WorkingMemoryManager
from server.app.core_tool.core.task_processor import TaskProcessor
from server.app.core_tool.core.tinydb_util import db_manager
from server.app.core_tool.knowledge_agent import lightweight_context


def test_keywords_do_not_trigger_extraction() -> None:
    manager = WorkingMemoryManager(message_threshold=50, char_threshold=10_000)
    triggered = []
    manager._trigger_extraction = lambda conversation_id: triggered.append(conversation_id)  # type: ignore[method-assign]
    manager._append_message(
        "semantic-only",
        role="user",
        text="我喜欢这种写法，以后也可以参考，但这句话本身不应靠关键词触发抽取。",
    )
    assert triggered == [], triggered


def test_domain_normalization_and_storage_projection() -> None:
    manager = WorkingMemoryManager()
    item = manager._normalize_item(
        {
            "type": "preference",
            "subject": "用户",
            "predicate": "工作方式",
            "value": "先确认交付物再执行",
            "text": "用户处理复杂工作时倾向先确认交付物再执行",
            "memory_role": "preference",
            "memory_domain": "preference",
            "evidence_text": "我做复杂任务时希望先确认交付物",
        },
        conversation_id="domain-test",
        date_str="2026-10-26",
        updated_at=datetime.now().isoformat(),
    )
    assert item is not None
    assert item["memory_domain"] == "preference", item

    payload = db_manager._build_memory_fact_payload(
        {
            "subject": "用户",
            "predicate": "工作方式",
            "value": "先确认交付物再执行",
            "text": "用户处理复杂工作时倾向先确认交付物再执行",
            "fact_type": "fact",
            "status": "confirmed",
            "memory_role": "preference",
            "memory_domain": "preference",
        }
    )
    assert payload and payload["memory_domain"] == "preference", payload
    projected = db_manager._project_semantic_fact_row(payload)
    assert projected["status"] == "confirmed", projected
    assert "lifecycle_status" not in projected, projected

    reviewed_practice = db_manager._build_memory_fact_payload(
        {
            "subject": "用户",
            "predicate": "工作经验",
            "value": "交付文档前执行渲染检查",
            "text": "交付文档前执行渲染检查",
            "fact_type": "fact",
            "status": "confirmed",
            "memory_role": "practice",
            "memory_domain": "preference",
            "source_type": "project_review",
            "source_ref": "project_node:test",
            "evidence_origin": "manual",
        }
    )
    assert reviewed_practice["memory_role"] == "practice", reviewed_practice
    assert reviewed_practice["memory_domain"] == "preference", reviewed_practice
    assert reviewed_practice["source_type"] == "project_review", reviewed_practice

    resource = manager._normalize_item(
        {
            "type": "resource",
            "subject": "用户",
            "predicate": "文件路径",
            "value": "D:/docs/验收规范.md",
            "text": "用户希望后续复用验收规范",
            "evidence_text": "文件在 D:/docs/验收规范.md，后续可能会用到",
        },
        conversation_id="domain-test",
        date_str="2026-10-26",
        updated_at=datetime.now().isoformat(),
    )
    assert resource is not None
    assert resource["type"] == "fact" and resource["memory_domain"] == "resource", resource
    assert resource["resource_locator"] == "D:/docs/验收规范.md", resource

    # Project practices can only enter through the graph review projection,
    # never through direct conversation extraction.
    direct_practice = manager._normalize_item(
        {
            "type": "fact",
            "subject": "用户",
            "predicate": "工作经验",
            "value": "构建后检查输出",
            "text": "构建后检查输出",
            "memory_role": "practice",
            "memory_domain": "preference",
            "evidence_text": "这次构建后检查了输出",
        },
        conversation_id="domain-test",
        date_str="2026-10-26",
        updated_at=datetime.now().isoformat(),
    )
    assert direct_practice is None


def test_compact_model_contract_expands_to_internal_memory() -> None:
    manager = WorkingMemoryManager()
    now = datetime.now().isoformat()

    constraint = manager._normalize_item(
        {
            "kind": "constraint",
            "domain": "preference",
            "content": "复杂任务开始前先确认交付物",
            "evidence": "我做复杂任务时希望先确认交付物",
            # Conflicting rich fields must not override the compact kind.
            "type": "topic",
            "memory_role": "topic",
            "predicate": "错误分类",
        },
        conversation_id="compact-contract",
        date_str="2026-10-28",
        updated_at=now,
    )
    assert constraint is not None, constraint
    assert constraint["type"] == "fact", constraint
    assert constraint["subject"] == "用户", constraint
    assert constraint["predicate"].startswith("约束："), constraint
    assert constraint["value"] == "复杂任务开始前先确认交付物", constraint
    assert constraint["text"] == "复杂任务开始前先确认交付物", constraint
    assert constraint["memory_role"] == "constraint", constraint
    assert constraint["memory_domain"] == "preference", constraint
    assert constraint["evidence_text"] == "我做复杂任务时希望先确认交付物", constraint

    followup = manager._normalize_item(
        {"kind": "followup", "content": "后续确认旅行时间"},
        conversation_id="compact-contract",
        date_str="2026-10-28",
        updated_at=now,
    )
    assert followup is not None, followup
    assert followup["type"] == "open_loop", followup
    assert followup["memory_role"] == "followup", followup

    resource = manager._normalize_item(
        {
            "kind": "resource",
            "content": "后续复用验收规范",
            "locator": "D:/docs/验收规范.md",
        },
        conversation_id="compact-contract",
        date_str="2026-10-28",
        updated_at=now,
    )
    assert resource is not None, resource
    assert resource["memory_domain"] == "resource", resource
    assert resource["resource_locator"] == "D:/docs/验收规范.md", resource

    second_resource = manager._normalize_item(
        {
            "kind": "resource",
            "content": "后续复用部署说明",
            "locator": "D:/docs/部署说明.md",
        },
        conversation_id="compact-contract",
        date_str="2026-10-28",
        updated_at=now,
    )
    assert second_resource is not None, second_resource
    first_slot = db_manager._build_semantic_fact_slot_key(
        {**resource, "fact_type": "fact", "entity_refs": ["用户"]}
    )
    second_slot = db_manager._build_semantic_fact_slot_key(
        {**second_resource, "fact_type": "fact", "entity_refs": ["用户"]}
    )
    assert first_slot and second_slot and first_slot != second_slot, (first_slot, second_slot)

    person = manager._normalize_item(
        {
            "kind": "person_context",
            "subject": "王越",
            "content": "王越是用户的项目合作人",
        },
        conversation_id="compact-contract",
        date_str="2026-10-28",
        updated_at=now,
    )
    assert person is not None and person["subject"] == "王越", person

    entity = manager._normalize_item(
        {
            "kind": "entity",
            "entity": {
                "name": "拿铁",
                "category": "food",
                "attributes": {"temperature": "热"},
            },
        },
        conversation_id="compact-contract",
        date_str="2026-10-28",
        updated_at=now,
    )
    assert entity is not None, entity
    assert entity["subject"] == "拿铁", entity
    assert entity["entity"]["attributes"]["temperature"] == "热", entity

    unsupported = manager._normalize_item(
        {"kind": "practice", "content": "构建后检查输出"},
        conversation_id="compact-contract",
        date_str="2026-10-28",
        updated_at=now,
    )
    assert unsupported is None, unsupported


def test_lightweight_context_excludes_life_and_unsafe_candidates() -> None:
    class FakeDb:
        @staticmethod
        def list_semantic_facts(**_kwargs):
            return [
                {
                    "memory_id": "work-1",
                    "subject": "用户",
                    "text": "复杂任务先确认交付标准",
                    "memory_role": "preference",
                    "memory_domain": "preference",
                    "status": "confirmed",
                },
                {
                    "memory_id": "life-1",
                    "subject": "用户",
                    "text": "早餐偏好清淡",
                    "memory_role": "preference",
                    "memory_domain": "event",
                    "status": "confirmed",
                },
                {
                    "memory_id": "unsafe-1",
                    "subject": "用户",
                    "text": "助手猜测的工作偏好",
                    "memory_role": "preference",
                    "memory_domain": "preference",
                    "status": "proposed",
                    "evidence_origin": "assistant",
                    "evidence_level": "weak",
                },
            ]

        @staticmethod
        def query_semantic_facts(*_args, **_kwargs):
            return [
                {
                    "memory_id": "resource-1",
                    "text": "项目验收规范资料",
                    "value": "验收规范.md",
                    "source_ref": "file:C:/docs/验收规范.md",
                    "resource_locator": "C:/docs/验收规范.md",
                    "memory_role": "resource",
                    "memory_domain": "resource",
                    "status": "confirmed",
                    "score": 0.6,
                    "keyword_overlap": 0.5,
                },
                {
                    "memory_id": "goal-1",
                    "text": "当前目标是完成桌面端交付",
                    "memory_role": "goal",
                    "memory_domain": "",
                    "status": "confirmed",
                    "score": 0.6,
                    "keyword_overlap": 0.5,
                },
                {
                    "memory_id": "practice-1",
                    "text": "交付文档前进行一次渲染检查",
                    "memory_role": "practice",
                    "memory_domain": "preference",
                    "status": "confirmed",
                    "score": 0.7,
                    "keyword_overlap": 0.6,
                },
                {
                    "memory_id": "life-2",
                    "text": "晚饭不要太辣",
                    "memory_role": "constraint",
                    "memory_domain": "event",
                    "status": "confirmed",
                    "score": 0.6,
                    "keyword_overlap": 0.5,
                },
            ]

    original = lightweight_context.db_manager
    lightweight_context.db_manager = FakeDb()  # type: ignore[assignment]
    try:
        context = lightweight_context.build_lightweight_memory_context("完成桌面端交付")
    finally:
        lightweight_context.db_manager = original

    assert context["work_preferences"] == ["复杂任务先确认交付标准"], context
    assert context["work_practices"] == ["交付文档前进行一次渲染检查"], context
    assert context["relevant_memory"] == ["当前目标是完成桌面端交付"], context
    assert context["resource_refs"][0]["source_ref"].endswith("验收规范.md"), context
    rendered = lightweight_context.render_lightweight_memory_context(context)
    assert "早餐" not in rendered and "晚饭" not in rendered and "助手猜测" not in rendered


def test_workbench_no_longer_uses_phrase_matching() -> None:
    assert extract_explicit_preference_signal("以后都用这个方式，记住这个") == ""


def test_task_input_gets_scoped_scout_guardrails() -> None:
    processor = TaskProcessor()
    processor._context_scout = {
        "global_constraints": [
            {"memory_id": "work-task", "content": "交付前先完成可用性检查"},
        ],
        "current_project": {
            "guardrails": [
                {"node_type": "risk", "content": "修改前先保留可回滚版本"},
            ],
        },
    }
    task_input = processor._build_task_input(
        route="delegate_agent",
        query="制作一个可以直接交付的演示文稿",
    )
    items = ((task_input.get("context") or {}).get("items") or [])
    guard_items = [item for item in items if item.get("kind") == "scoped_context_guardrails"]
    assert len(guard_items) == 1, items
    content = guard_items[0].get("content", "")
    assert "交付前先完成可用性检查" in content, guard_items
    assert "修改前先保留可回滚版本" in content, guard_items
    assert not processor._implicit_memory_refs, processor._implicit_memory_refs


def test_planner_gets_tiny_pre_routing_brief() -> None:
    class FakeDb:
        @staticmethod
        def list_semantic_facts(**_kwargs):
            return [
                {
                    "id": 9,
                    "memory_id": "constraint-9",
                    "subject": "用户",
                    "text": "交付前必须完成验证",
                    "memory_role": "constraint",
                    "memory_domain": "preference",
                    "status": "confirmed",
                }
            ]

        @staticmethod
        def query_semantic_facts(*_args, **_kwargs):
            return []

    original = lightweight_context.db_manager
    lightweight_context.db_manager = FakeDb()  # type: ignore[assignment]
    try:
        brief = lightweight_context.build_planner_memory_brief("制作交付物")
    finally:
        lightweight_context.db_manager = original
    assert "[已确认约束]" in brief["text"], brief
    assert brief["memory_refs"][0]["memory_id"] == "constraint-9", brief


def main() -> None:
    test_keywords_do_not_trigger_extraction()
    test_domain_normalization_and_storage_projection()
    test_compact_model_contract_expands_to_internal_memory()
    test_lightweight_context_excludes_life_and_unsafe_candidates()
    test_workbench_no_longer_uses_phrase_matching()
    test_task_input_gets_scoped_scout_guardrails()
    test_planner_gets_tiny_pre_routing_brief()
    print("lightweight preference memory tests passed")


if __name__ == "__main__":
    main()

