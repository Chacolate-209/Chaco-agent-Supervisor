from __future__ import annotations

import sys
import time
import uuid
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import server.app.core_tool.core.tinydb_util as tinydb_module
from server.app.core_tool.core.main_manager.vector_store import (
    MemoryFactVectorStore,
    local_search_index,
)
from server.app.core_tool.core.tinydb_util import DatabaseManager


def main() -> None:
    db_name = f"test_memory_vector_{uuid.uuid4().hex}.json"
    namespace = f"diag_memory_{uuid.uuid4().hex[:12]}"
    vector_store = MemoryFactVectorStore(collection_name=namespace)
    original_getter = tinydb_module._get_fact_vector_store
    tinydb_module._get_fact_vector_store = lambda: vector_store
    db = DatabaseManager(db_file=db_name, vector_sync_enabled=True)

    try:
        upsert_started = time.perf_counter()
        inserted_ids = db.upsert_semantic_facts(
            [
                {
                "subject": "用户",
                "predicate": "设计评审安排",
                "value": "明天下午四点",
                "text": "用户的设计评审安排在明天下午四点",
                "fact_type": "plan",
                "memory_role": "plan",
                "status": "proposed",
                "entity_refs": ["用户", "设计评审"],
                },
                {
                "subject": "用户",
                "predicate": "任务处理偏好",
                "value": "先收集充分资料再委派",
                "text": "用户偏好先收集充分资料再委派智能体",
                "memory_role": "preference",
                "status": "confirmed",
                "evidence_level": "confirmed",
                "entity_refs": ["用户", "调度智能体"],
                },
                {
                "subject": "项目",
                "predicate": "季度营收",
                "value": "128万元，同比增长16%",
                "text": "项目季度营收为128万元，同比增长16%",
                "memory_role": "resource",
                "status": "proposed",
                "entity_refs": ["项目", "财务"],
                },
            ]
        )
        upsert_ms = (time.perf_counter() - upsert_started) * 1000
        if len(inserted_ids) != 3:
            raise AssertionError(f"expected three inserted facts, got: {inserted_ids!r}")
        preference_id = inserted_ids[1]

        started = time.perf_counter()
        hits = db.query_semantic_facts("委派任务之前应该先做什么", top_k=3)
        cold_query_ms = (time.perf_counter() - started) * 1000
        if not hits or hits[0].get("id") != preference_id:
            raise AssertionError(f"expected preference fact first, got: {hits!r}")
        if not any(float(hit.get("vector_confidence") or 0.0) > 0 for hit in hits):
            raise AssertionError(f"vector confidence missing from results: {hits!r}")

        started = time.perf_counter()
        warm_hits = db.query_semantic_facts("委派任务之前应该先做什么", top_k=3)
        warm_query_ms = (time.perf_counter() - started) * 1000
        if not warm_hits or warm_hits[0].get("id") != preference_id:
            raise AssertionError(f"warm query changed ranking: {warm_hits!r}")

        db.update_semantic_fact(preference_id, {"status": "ignored"})
        after_ignore = db.query_semantic_facts("委派任务之前应该先做什么", top_k=3)
        if any(hit.get("id") == preference_id for hit in after_ignore):
            raise AssertionError(f"ignored fact is still retrievable: {after_ignore!r}")

        print(
            f"memory local-index integration passed; backend={local_search_index.vector_backend}; "
            f"upsert_ms={upsert_ms:.2f}; cold_query_ms={cold_query_ms:.2f}; "
            f"warm_query_ms={warm_query_ms:.2f}"
        )
        print(
            "top_hit=",
            {
                "id": hits[0].get("id"),
                "text": hits[0].get("text"),
                "vector_confidence": round(float(hits[0].get("vector_confidence") or 0.0), 4),
            },
        )
    finally:
        try:
            db.db.close()
        except Exception:
            pass
        Path(db.db_file).unlink(missing_ok=True)
        tinydb_module._get_fact_vector_store = original_getter
        local_search_index.clear(namespace)


if __name__ == "__main__":
    main()
