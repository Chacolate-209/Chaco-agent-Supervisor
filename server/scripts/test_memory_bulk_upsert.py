from __future__ import annotations

import os
import sys
import time
import uuid
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.core.global_params import DATABASE_DIR
from server.app.core_tool.core.tinydb_util import DatabaseManager


def _fact(index: int, value: str | None = None) -> dict:
    return {
        "subject": f"批量实体{index}",
        "predicate": "资料位置",
        "value": value or f"temp/item-{index}.md",
        "text": f"批量实体{index}的资料位于{value or f'temp/item-{index}.md'}。",
        "memory_role": "resource",
        "status": "proposed",
    }


def main() -> None:
    db_name = f"test_memory_bulk_{uuid.uuid4().hex}.json"
    db_path = Path(DATABASE_DIR) / db_name
    manager = DatabaseManager(db_file=db_name, vector_sync_enabled=False)
    try:
        facts = [_fact(index) for index in range(1000)]
        started = time.perf_counter()
        ids = manager.upsert_semantic_facts(facts)
        elapsed = time.perf_counter() - started
        assert len(ids) == 1000, len(ids)
        assert len(set(ids)) == 1000
        assert len(manager.memory_facts.all()) == 1000
        assert elapsed < 5.0, f"bulk insert took {elapsed:.2f}s"

        # Existing-key merge and same-slot replacement must still take the
        # strict path and preserve the original semantics.
        merged = [_fact(0)] + [_fact(2000 + index) for index in range(7)]
        merged[0]["evidence_level"] = "confirmed"
        manager.upsert_semantic_facts(merged)
        rows = manager.query_semantic_facts("批量实体0 资料位置", top_k=5)
        target = next(row for row in rows if row["subject"] == "批量实体0")
        assert target["evidence_level"] == "confirmed", target
        assert len(manager.memory_facts.all()) == 1007
        print(f"memory bulk upsert passed: 1000 rows in {elapsed:.3f}s")
    finally:
        manager.db.close()
        if db_path.exists():
            os.remove(db_path)


if __name__ == "__main__":
    main()
