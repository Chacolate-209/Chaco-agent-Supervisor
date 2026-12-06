from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.core import chat_llm
from server.app.core_tool.core.main_manager.session_entity_extractor import WorkingMemoryManager
from server.app.core_tool.core.tinydb_util import DatabaseManager


def main() -> None:
    captured = {}
    original = chat_llm.Chat_llm

    def fake_chat_llm(*, message="", prompt="", flag=0):
        captured["prompt"] = prompt
        return json.dumps(
            {
                "facts": [
                    {
                        "domain": "event",
                        "text": "用户去了市图书馆，借了两本历史书。",
                        "evidence": "去了市图书馆，借了两本历史书",
                        "subject": "用户",
                        "entities": [
                            {"name": "用户", "description": "当前系统使用者"},
                            {"name": "市图书馆", "description": "用户去过的地点"},
                        ],
                    }
                ]
            },
            ensure_ascii=False,
        )

    chat_llm.Chat_llm = fake_chat_llm  # type: ignore[assignment]
    try:
        manager = WorkingMemoryManager(
            message_threshold=1,
            char_threshold=1,
            global_message_threshold=1,
            global_char_threshold=1,
        )
        items = manager._extract_units(
            [
                {
                    "conversation_id": "conv-time",
                    "messages": [
                        {
                            "id": "m1",
                            "role": "user",
                            "text": "去了市图书馆，借了两本历史书",
                            "timestamp": "2026-11-10T09:00:00",
                        }
                    ],
                    "context": [],
                }
            ]
        )
    finally:
        chat_llm.Chat_llm = original

    prompt = captured.get("prompt") or ""
    assert "[当前时间]" in prompt, prompt[:300]
    assert "user [2026-11-10T09:00:00]" in prompt, prompt[:500]
    assert len(items) == 1, items
    assert items[0]["observed_at"] == "2026-11-10T09:00:00", items[0]
    assert items[0]["date"] == "2026-11-10", items[0]

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        store = DatabaseManager(
            str(Path(folder) / "facts.json"),
            vector_sync_enabled=False,
        )
        ids = WorkingMemoryManager._commit_extracted_facts(items, fact_store=store)
        row = store.list_semantic_facts(fact_ids=ids)[0]
        assert row["valid_at"].startswith("2026-11-10"), row
        assert row["observed_at"].startswith("2026-11-10"), row
        store.db.close()

    print("memory extraction time tests passed")


if __name__ == "__main__":
    main()
