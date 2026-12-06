from __future__ import annotations

import os
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.core.global_params import DATABASE_DIR
from server.app.core_tool.core.tinydb_util import DatabaseManager
from server.app.core_tool.knowledge_agent.agent import KnowledgeAgent, MemoryQueryPlan


class TempMemoryDb:
    def __init__(self) -> None:
        self.name = f"test_memory_identity_{uuid.uuid4().hex}.json"
        self.manager = DatabaseManager(db_file=self.name, vector_sync_enabled=False)
        self.path = Path(DATABASE_DIR) / self.name

    def close(self) -> None:
        try:
            self.manager.db.close()
        finally:
            if self.path.exists():
                os.remove(self.path)


def test_canonical_identity_and_fingerprint() -> None:
    temp = TempMemoryDb()
    try:
        first = temp.manager.upsert_semantic_fact(
            {
                "subject": "我",
                "predicate": "文档偏好",
                "value": "只保留核心内容。",
                "memory_role": "preference",
            }
        )
        second = temp.manager.upsert_semantic_fact(
            {
                "subject": "用户",
                "predicate": "文档偏好",
                "value": "只保留核心内容",
                "memory_role": "偏好",
            }
        )
        assert first == second
        rows = temp.manager.list_semantic_facts(limit=10)
        assert len(rows) == 1, rows
        row = rows[0]
        assert row["memory_id"]
        assert len(row["content_hash"]) == 32
        assert row["slot_hash"]
        assert row["normalized_key"] == "用户|文档偏好|只保留核心内容"
    finally:
        temp.close()


def test_read_time_slot_collapse() -> None:
    temp = TempMemoryDb()
    try:
        older = temp.manager._build_memory_fact_payload(
            {
                "subject": "用户",
                "predicate": "早餐时间",
                "value": "7点",
                "memory_role": "routine",
                "valid_at": (datetime.now() - timedelta(days=2)).isoformat(),
            }
        )
        newer = temp.manager._build_memory_fact_payload(
            {
                "subject": "用户",
                "predicate": "早餐时间",
                "value": "8点",
                "memory_role": "routine",
                "valid_at": datetime.now().isoformat(),
            }
        )
        # Bypass the normal write path to simulate an imported/concurrent dirty DB.
        temp.manager.memory_facts.insert_multiple([older, newer])
        rows = temp.manager.query_semantic_facts("早餐时间", top_k=10)
        matches = [row for row in rows if row.get("predicate") == "早餐时间"]
        assert len(matches) == 1, matches
        assert matches[0]["value"] == "8点", matches
    finally:
        temp.close()


def test_fact_id_listing_preserves_request_order() -> None:
    temp = TempMemoryDb()
    try:
        first = temp.manager.upsert_semantic_fact(
            {"subject": "用户", "predicate": "语言", "value": "中文"}
        )
        second = temp.manager.upsert_semantic_fact(
            {"subject": "用户", "predicate": "格式", "value": "简洁"}
        )
        rows = temp.manager.list_semantic_facts(
            limit=10,
            fact_ids=[second, first],
            include_expired=True,
        )
        assert [row["id"] for row in rows] == [second, first], rows
    finally:
        temp.close()


def test_cross_layer_dedup_prefers_semantic() -> None:
    plan = MemoryQueryPlan(intent="general_chat")
    structured = {
        "subject": "用户",
        "predicate": "文档偏好",
        "value": "只保留核心内容",
    }
    rows = KnowledgeAgent._dedupe_and_rank(
        [
            {
                "source_layer": "working",
                "item_type": "preference",
                "text": "用户偏好文档只保留核心内容",
                "structured_data": dict(structured),
                "confidence": 0.7,
                "score": 0.9,
            },
            {
                "source_layer": "semantic",
                "item_type": "fact",
                "text": "用户偏好文档只保留核心内容",
                "structured_data": {**structured, "evidence_level": "confirmed"},
                "confidence": 0.95,
                "score": 0.8,
            },
        ],
        top_k=5,
        plan=plan,
    )
    assert len(rows) == 1, rows
    assert rows[0]["source_layer"] == "semantic", rows
    assert set(rows[0]["source_layers"]) == {"working", "semantic"}
    assert rows[0]["score"] == 0.9


def test_concurrent_upsert_is_idempotent() -> None:
    temp = TempMemoryDb()
    try:
        fact = {
            "subject": "用户",
            "predicate": "开发约束",
            "value": "模块按功能拆分",
            "memory_role": "constraint",
        }
        with ThreadPoolExecutor(max_workers=12) as pool:
            ids = list(pool.map(lambda _index: temp.manager.upsert_semantic_fact(fact), range(48)))
        assert len(set(ids)) == 1, ids
        assert len(temp.manager.memory_facts.all()) == 1
    finally:
        temp.close()


def test_large_same_slot_batch_collapses_before_write() -> None:
    temp = TempMemoryDb()
    try:
        facts = [
            {
                "subject": "用户",
                "predicate": "早餐时间",
                "value": f"{index % 24}点{index}",
                "memory_role": "routine",
                "valid_at": datetime.now().isoformat(),
            }
            for index in range(3000)
        ]
        started = time.perf_counter()
        ids = temp.manager.upsert_semantic_facts(facts)
        elapsed = time.perf_counter() - started
        assert len(ids) == len(facts)
        assert len(set(ids)) == 1
        assert len(temp.manager.memory_facts.all()) == 1
        assert elapsed < 5.0, f"same-slot batch took {elapsed:.2f}s"
    finally:
        temp.close()


def main() -> None:
    test_canonical_identity_and_fingerprint()
    test_read_time_slot_collapse()
    test_fact_id_listing_preserves_request_order()
    test_cross_layer_dedup_prefers_semantic()
    test_concurrent_upsert_is_idempotent()
    test_large_same_slot_batch_collapses_before_write()
    print("memory identity and dedup tests passed")


if __name__ == "__main__":
    main()
