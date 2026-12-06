from __future__ import annotations

import os
import sys
import threading
import time
import uuid
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.core.global_params import DATABASE_DIR
from server.app.core_tool.core.main_manager.session_entity_extractor import WorkingMemoryManager
from server.app.core_tool.core.tinydb_util import DatabaseManager
from server.app.core_tool.knowledge_agent import agent as knowledge_agent_module
from server.app.core_tool.knowledge_agent.agent import KnowledgeAgent


class TempMemoryDb:
    def __init__(self) -> None:
        self.name = f"test_memory_safety_{uuid.uuid4().hex}.json"
        self.manager = DatabaseManager(db_file=self.name, vector_sync_enabled=False)
        self.path = Path(DATABASE_DIR) / self.name

    def close(self) -> None:
        self.manager.db.close()
        if self.path.exists():
            os.remove(self.path)


def test_proposed_conflict_cannot_replace_confirmed() -> None:
    temp = TempMemoryDb()
    try:
        old_id = temp.manager.upsert_semantic_fact(
            {
                "subject": "用户",
                "predicate": "回答风格",
                "value": "简洁",
                "memory_role": "preference",
                "status": "confirmed",
                "evidence_origin": "manual",
                "valid_at": "2026-01-01T09:00:00",
            }
        )
        candidate_id = temp.manager.upsert_semantic_fact(
            {
                "subject": "用户",
                "predicate": "回答风格",
                "value": "详细",
                "memory_role": "preference",
                "status": "proposed",
                "evidence_origin": "user",
                "valid_at": "2026-02-01T09:00:00",
            }
        )

        rows = temp.manager.list_semantic_facts(limit=10, include_expired=True)
        by_id = {row["id"]: row for row in rows}
        assert by_id[old_id]["status"] == "confirmed", rows
        assert by_id[candidate_id]["status"] == "proposed", rows
        recalled = temp.manager.query_semantic_facts("回答风格", top_k=5)
        target = next(row for row in recalled if row.get("predicate") == "回答风格")
        assert target["value"] == "简洁", recalled

        updated = temp.manager.update_semantic_fact(candidate_id, {"status": "confirmed"})
        assert updated and updated["status"] == "confirmed", updated
        rows = temp.manager.list_semantic_facts(limit=10, include_expired=True)
        by_id = {row["id"]: row for row in rows}
        assert by_id[old_id]["status"] == "expired", rows
        assert by_id[old_id]["expired_by_memory_id"] == updated["memory_id"], rows
    finally:
        temp.close()


def test_untrusted_evidence_is_only_a_weak_candidate() -> None:
    temp = TempMemoryDb()
    try:
        fact_id = temp.manager.upsert_semantic_fact(
            {
                "subject": "用户",
                "predicate": "界面偏好",
                "value": "全部使用红色",
                "memory_role": "preference",
                "status": "confirmed",
                "source_type": "assistant_summary",
                "evidence_origin": "assistant",
                "evidence_level": "confirmed",
            }
        )
        row = temp.manager.list_semantic_facts(
            limit=5,
            fact_ids=[fact_id],
            include_expired=True,
        )[0]
        assert row["status"] == "proposed", row
        assert row["evidence_level"] == "weak", row
        assert row["evidence_origin"] == "assistant", row
    finally:
        temp.close()


def test_repeat_observation_preserves_valid_start() -> None:
    temp = TempMemoryDb()
    try:
        fact = {
            "subject": "用户",
            "predicate": "文档偏好",
            "value": "只保留核心内容",
            "memory_role": "preference",
            "status": "confirmed",
            "evidence_origin": "user",
            "observed_at": "2026-01-03T10:00:00",
            "valid_at": "2026-01-03T10:00:00",
        }
        fact_id = temp.manager.upsert_semantic_fact(fact)
        temp.manager.upsert_semantic_fact(
            {
                **fact,
                "observed_at": "2026-03-05T11:00:00",
                "valid_at": "2026-03-05T11:00:00",
            }
        )
        row = temp.manager.list_semantic_facts(limit=5, fact_ids=[fact_id])[0]
        assert row["valid_at"] == "2026-01-03T10:00:00", row
        assert row["last_observed_at"] == "2026-03-05T11:00:00", row
    finally:
        temp.close()


def test_batch_merge_preserves_trusted_fact_metadata() -> None:
    temp = TempMemoryDb()
    try:
        ids = temp.manager.upsert_semantic_facts(
            [
                {
                    "subject": "用户",
                    "predicate": "输出偏好",
                    "value": "使用清晰标题",
                    "memory_role": "preference",
                    "status": "confirmed",
                    "evidence_origin": "user",
                    "evidence_text": "我希望使用清晰标题",
                    "observed_at": "2026-01-01T09:00:00",
                    "valid_at": "2026-01-01T09:00:00",
                },
                {
                    "subject": "用户",
                    "predicate": "输出偏好",
                    "value": "使用清晰标题",
                    "memory_role": "preference",
                    "status": "confirmed",
                    "evidence_origin": "assistant",
                    "evidence_text": "助手推断用户偏好标题",
                    "observed_at": "2026-04-01T09:00:00",
                    "valid_at": "2026-04-01T09:00:00",
                },
            ]
        )
        assert len(ids) == 2 and ids[0] == ids[1], ids
        row = temp.manager.list_semantic_facts(limit=5, fact_ids=[ids[0]])[0]
        assert row["status"] == "confirmed", row
        assert row["evidence_origin"] == "user", row
        assert row["evidence_text"] == "我希望使用清晰标题", row
        assert row["valid_at"] == "2026-01-01T09:00:00", row
        assert row["last_observed_at"] == "2026-04-01T09:00:00", row
    finally:
        temp.close()


def test_virtual_core_profile_only_uses_confirmed_facts() -> None:
    temp = TempMemoryDb()
    original_db = knowledge_agent_module.db_manager
    try:
        temp.manager.upsert_semantic_fact(
            {
                "subject": "用户",
                "predicate": "执行约束",
                "value": "发送消息前必须确认",
                "memory_role": "constraint",
                "status": "confirmed",
                "evidence_origin": "manual",
            }
        )
        temp.manager.upsert_semantic_fact(
            {
                "subject": "用户",
                "predicate": "颜色偏好",
                "value": "喜欢紫色",
                "memory_role": "preference",
                "status": "proposed",
                "evidence_origin": "user",
            }
        )
        knowledge_agent_module.db_manager = temp.manager
        core = KnowledgeAgent._retrieve_core_memory()
        assert [item["structured_data"]["predicate"] for item in core] == ["执行约束"], core
        assert core[0]["structured_data"]["core_profile"] is True
    finally:
        knowledge_agent_module.db_manager = original_db
        temp.close()


def test_retrieved_memory_ids_only_include_semantic_facts() -> None:
    items = [
        {
            "source_layer": "semantic",
            "structured_data": {"memory_id": "mem-one"},
        },
        {
            "source_layer": "working",
            "structured_data": {"memory_id": "working-one"},
        },
        {
            "source_layer": "semantic",
            "structured_data": {"memory_id": "mem-one"},
        },
        {
            "source_layer": "semantic",
            "structured_data": {"memory_id": "mem-two"},
        },
    ]
    assert KnowledgeAgent._semantic_memory_ids(items) == ["mem-one", "mem-two"]


def test_debounced_flush_runs_off_the_calling_thread() -> None:
    manager = WorkingMemoryManager(message_threshold=100, char_threshold=10000)
    extracted = threading.Event()

    def fake_extract(messages, conversation_id):
        assert messages
        assert conversation_id == "async-memory-test"
        extracted.set()
        return []

    manager._extract_items = fake_extract  # type: ignore[method-assign]
    manager.add_user_message("async-memory-test", "请记住我偏好简洁回答")
    manager.add_assistant_message("async-memory-test", "好的")
    started = time.perf_counter()
    manager.schedule_conversation_flush("async-memory-test", delay_seconds=0.05)
    elapsed = time.perf_counter() - started
    assert elapsed < 0.05, elapsed
    assert extracted.wait(1.0), "scheduled extraction did not run"
    manager.flush_all_conversations()


def main() -> None:
    test_proposed_conflict_cannot_replace_confirmed()
    test_untrusted_evidence_is_only_a_weak_candidate()
    test_repeat_observation_preserves_valid_start()
    test_batch_merge_preserves_trusted_fact_metadata()
    test_virtual_core_profile_only_uses_confirmed_facts()
    test_retrieved_memory_ids_only_include_semantic_facts()
    test_debounced_flush_runs_off_the_calling_thread()
    print("memory safety pipeline tests passed")


if __name__ == "__main__":
    main()
