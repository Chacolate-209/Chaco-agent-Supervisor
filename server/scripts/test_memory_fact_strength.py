from __future__ import annotations

import atexit
import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.core.global_params import DATABASE_DIR
from server.app.core_tool.core.main_manager import fact_reconciler
from server.app.core_tool.core.tinydb_util import DatabaseManager


def _new_manager() -> DatabaseManager:
    db_name = f"test_fact_strength_{uuid.uuid4().hex}.json"
    db_path = Path(DATABASE_DIR) / db_name
    atexit.register(lambda: db_path.unlink(missing_ok=True))
    return DatabaseManager(db_file=db_name, vector_sync_enabled=False)


def test_strength_defaults_and_decay() -> None:
    manager = _new_manager()
    ids = manager.upsert_semantic_facts(
        [
            {
                "subject": "用户",
                "predicate": "饮食偏好：不吃辣",
                "value": "不吃辣",
                "text": "用户不吃辣。",
                "memory_role": "preference",
                "memory_domain": "event",
                "status": "proposed",
                "evidence_level": "stated",
                "evidence_origin": "user",
            }
        ]
    )
    assert len(ids) == 1
    fact = manager.list_semantic_facts(limit=5)[0]
    assert 0.85 <= float(fact["strength"]) <= 0.9, fact
    assert fact["pinned"] is False

    # Age the reinforcement anchor by one half-life; strength should halve.
    old = (datetime.now() - timedelta(days=60)).isoformat()
    manager.memory_facts.update(
        {"last_reinforced_at": old, "last_observed_at": old, "created_at": old},
        doc_ids=[ids[0]],
    )
    aged = manager.list_semantic_facts(limit=5)[0]
    assert 0.42 <= float(aged["strength"]) <= 0.48, aged


def test_reinforce_and_pin() -> None:
    manager = _new_manager()
    ids = manager.upsert_semantic_facts(
        [
            {
                "subject": "用户",
                "predicate": "偏好：喝美式",
                "value": "喝美式",
                "text": "用户早上喝美式。",
                "memory_role": "preference",
                "status": "confirmed",
                "evidence_level": "confirmed",
                "evidence_origin": "manual",
            }
        ]
    )
    updated = manager.reinforce_memory_facts([{"id": ids[0]}])
    assert updated == 1
    fact = manager.list_semantic_facts(limit=5)[0]
    assert int(fact["reinforcement_count"]) == 1, fact
    assert float(fact["strength_base"]) > 0.95, fact

    manager.memory_facts.update({"pinned": True}, doc_ids=[ids[0]])
    pinned = manager.list_semantic_facts(limit=5)[0]
    assert float(pinned["strength"]) >= 0.9, pinned


def test_reconciler_expires_contradicted_fact() -> None:
    manager = _new_manager()
    old_ids = manager.upsert_semantic_facts(
        [
            {
                "subject": "用户",
                "predicate": "饮食偏好：不吃辣",
                "value": "不吃辣",
                "text": "用户不吃辣。",
                "memory_role": "preference",
                "memory_domain": "event",
                "status": "confirmed",
                "evidence_level": "stated",
                "evidence_origin": "user",
            }
        ]
    )
    new_ids = manager.upsert_semantic_facts(
        [
            {
                "subject": "用户",
                "predicate": "饮食偏好：爱吃辣",
                "value": "爱吃辣",
                "text": "用户爱吃辣。",
                "memory_role": "preference",
                "memory_domain": "event",
                "status": "proposed",
                "evidence_level": "stated",
                "evidence_origin": "user",
            }
        ]
    )
    old_fact = manager.list_semantic_facts(limit=10, include_expired=True)
    old_memory_id = next(item["memory_id"] for item in old_fact if item["text"] == "用户不吃辣。")
    new_memory_id = next(item["memory_id"] for item in old_fact if item["text"] == "用户爱吃辣。")

    original_ask = fact_reconciler._ask_model
    fact_reconciler._ask_model = lambda fact, candidates: [
        {"old_memory_id": old_memory_id, "relation": "contradicts", "reason": "test"}
    ]
    try:
        result = fact_reconciler.reconcile_new_facts(new_ids, db_manager=manager)
    finally:
        fact_reconciler._ask_model = original_ask

    assert result["expired"] == 1, result
    rows = manager.list_semantic_facts(limit=10, include_expired=True)
    old_row = next(item for item in rows if item["memory_id"] == old_memory_id)
    assert old_row["status"] == "expired", old_row
    assert old_row["expired_by_memory_id"] == new_memory_id


def main() -> None:
    test_strength_defaults_and_decay()
    test_reinforce_and_pin()
    test_reconciler_expires_contradicted_fact()
    print("memory fact strength tests passed")


if __name__ == "__main__":
    main()
