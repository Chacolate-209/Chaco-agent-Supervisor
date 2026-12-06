"""Offline checks for the home-conversation memory and context folding.

Covers:

* the permanent default (home) conversation appears first even when empty;
* clearing that conversation drops dialogue + Block state but keeps memory.md;
* once the context window is exceeded, older turns are folded into memory.md
  together with the existing memory text, and the cursor advances exactly once.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server.app.core_tool.core.main_manager.conversation_memory import (
    MAX_ENTRIES,
    ConversationMemoryStore,
)
from server.app.core_tool.core.main_manager.history_manager import HistoryManager
from server.app.core_tool.core.main_manager.memory_identity import (
    SHARED_CONVERSATION_ID,
    SHARED_CONVERSATION_TITLE,
)


def _seed(manager: HistoryManager, turns: int, conversation_id: str) -> None:
    for index in range(turns):
        manager.add_dialogue(
            f"第{index}轮：用户说他在等数据同步",
            f"第{index}轮：助手说还差一份表",
            conversation_id=conversation_id,
            timestamp=f"2026-11-26 10:{index:02d}:00",
            date="2026-11-26",
        )


def test_home_conversation_is_permanent_and_first() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        manager = HistoryManager(db_path=str(Path(tmp) / "chat.db"))
        conversations = manager.list_conversations(limit=10)
        assert conversations, conversations
        first = conversations[0]
        assert first["conversation_id"] == SHARED_CONVERSATION_ID, first
        assert first["is_default"] is True, first
        assert first["title"] == SHARED_CONVERSATION_TITLE, first

        _seed(manager, 3, "conv-other")
        conversations = manager.list_conversations(limit=10)
        assert conversations[0]["conversation_id"] == SHARED_CONVERSATION_ID, conversations
        assert conversations[0]["turn_count"] == 0, conversations[0]
        assert any(item["conversation_id"] == "conv-other" for item in conversations)


def test_clear_context_keeps_memory() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        manager = HistoryManager(db_path=str(root / "chat.db"))
        store = ConversationMemoryStore(root=root / "conversations")
        _seed(manager, 4, SHARED_CONVERSATION_ID)
        store.remember(SHARED_CONVERSATION_ID, "用户在等数据同步")

        deleted = manager.clear_conversation(SHARED_CONVERSATION_ID)

        assert deleted == 4, deleted
        assert manager.get_conversation_records(SHARED_CONVERSATION_ID) == []
        entries = store.list_entries(SHARED_CONVERSATION_ID)
        assert [item["text"] for item in entries] == ["用户在等数据同步"], entries


def test_fold_older_turns_into_memory() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        manager = HistoryManager(db_path=str(root / "chat.db"))
        store = ConversationMemoryStore(root=root / "conversations")
        _seed(manager, 15, SHARED_CONVERSATION_ID)
        store.remember(SHARED_CONVERSATION_ID, "用户在等 11-27 的数据同步")

        records = manager.get_conversation_records(SHARED_CONVERSATION_ID)
        assert len(records) == 15, len(records)

        calls = []

        def fake_llm(message, prompt, **kwargs):
            calls.append(json.loads(message))
            return json.dumps(
                {
                    "ops": [
                        {"op": "add", "text": "用户的目标是等数据同步后出一份周报"},
                        {
                            "op": "revise",
                            "id": "M-0001",
                            "text": "用户在等 11-27 数据同步（已确认）",
                        },
                    ]
                },
                ensure_ascii=False,
            )

        with (
            patch(
                "server.app.core_tool.core.main_manager.history_manager.history_manager",
                manager,
            ),
            patch(
                "server.app.core_tool.core.chat_llm.Chat_llm_json",
                side_effect=fake_llm,
            ),
        ):
            result = store.compress(SHARED_CONVERSATION_ID, trigger_turns=12)

        assert result["compressed"] is True, result
        assert result["folded_turns"] == 9, result  # 15 - keep 6
        assert calls and calls[0]["当前会话记忆"], calls
        texts = [item["text"] for item in store.list_entries(SHARED_CONVERSATION_ID)]
        assert "用户的目标是等数据同步后出一份周报" in texts, texts
        assert "用户在等 11-27 数据同步（已确认）" in texts, texts
        assert store.folded_upto_id(SHARED_CONVERSATION_ID) == records[8]["id"], records

        # A second call with only 6 unfolded turns must not call the model again.
        with (
            patch(
                "server.app.core_tool.core.main_manager.history_manager.history_manager",
                manager,
            ),
            patch(
                "server.app.core_tool.core.chat_llm.Chat_llm_json",
                side_effect=AssertionError("must not fold again"),
            ),
        ):
            again = store.compress(SHARED_CONVERSATION_ID, trigger_turns=12)
        assert again["compressed"] is False and again["reason"] == "below_trigger", again


def test_push_note_survives_a_full_memory() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        store = ConversationMemoryStore(root=Path(tmp) / "conversations")
        for index in range(MAX_ENTRIES):
            store.remember(SHARED_CONVERSATION_ID, f"旧记忆条目 {index}")
        result = store.remember_push(SHARED_CONVERSATION_ID, "数据还没有同步完")
        assert result["changed"] is True, result
        entries = store.list_entries(SHARED_CONVERSATION_ID)
        assert len(entries) == MAX_ENTRIES, len(entries)
        assert any("已推送：数据还没有同步完" in item["text"] for item in entries), entries


def main() -> None:
    test_home_conversation_is_permanent_and_first()
    test_clear_context_keeps_memory()
    test_fold_older_turns_into_memory()
    test_push_note_survives_a_full_memory()
    print("conversation memory compression tests passed")


if __name__ == "__main__":
    main()
