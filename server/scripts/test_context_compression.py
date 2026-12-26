"""Offline checks for shared conversation notes and the compressed-context layer.

Covers:

* per-conversation default note files in the shared file area;
* periodic folding of older turns into internal compressed-context state;
* clearing the home conversation drops derived compression, keeps its note;
* the wake context reads the home note and compressed summary.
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

from server.app.core_tool.core.main_manager.context_compression import (
    COMPRESS_KEEP_TURNS,
    ContextCompressionStore,
    RECENT_HISTORY_TURNS,
    context_compression_store,
)
from server.app.core_tool.core.main_manager.history_manager import HistoryManager
from server.app.core_tool.core.main_manager.memory_identity import (
    SHARED_CONVERSATION_ID,
    SHARED_CONVERSATION_TITLE,
)
from server.app.core_tool.core.supervisor_library import (
    conversation_note_ref,
    delete_conversation_note,
    ensure_conversation_note,
    read_conversation_note,
    render_conversation_note_context,
    save_library_file,
)
from server.app.core_tool.core.main_manager.wake_push_log import wake_push_log
from server.app.core_tool.core.main_manager.schedule_context import _default_conversation
from server.app.core_tool.core.main_manager.schedule_scheduler import ScheduleScheduler


def _seed(manager: HistoryManager, turns: int, conversation_id: str) -> None:
    with patch(
        "server.app.core_tool.core.main_manager.context_compression.context_compression_store.maybe_compress_async"
    ):
        for index in range(turns):
            manager.add_dialogue(
                f"第{index}轮：用户说他在等数据同步",
                f"第{index}轮：助手说还差一份表",
                conversation_id=conversation_id,
                timestamp=f"2026-11-26 10:{index:02d}:00",
                date="2026-11-26",
            )


def _fake_summary_llm(calls: list[dict]):
    def fake(message, prompt, **kwargs):
        calls.append(json.loads(message))
        return json.dumps({"summary": "较早对话摘要：用户在等数据同步后出周报"}, ensure_ascii=False)

    return fake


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


def test_shared_notes_are_per_conversation_files() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        with patch("server.app.core_tool.core.supervisor_library.DATA_PATH", str(root / "data")):
            assert conversation_note_ref("test-a") == "shared/test-a.md"
            assert ensure_conversation_note("test-a") == "shared/test-a.md"
            assert read_conversation_note("test-a") == ""
            save_library_file("shared/test-a.md", "仅会话 A 的笔记")
            save_library_file("shared/清单.md", "共享资料")

            assert read_conversation_note("test-a") == "仅会话 A 的笔记"
            assert read_conversation_note("test-b") == ""
            rendered = render_conversation_note_context("test-a")
            assert "仅会话 A" in rendered and "不代表用户确认" in rendered
            assert render_conversation_note_context("test-b") == ""
            assert (root / "data" / "supervisor_library" / "test-a.md").is_file()

            assert delete_conversation_note("test-a") is True
            assert read_conversation_note("test-a") == ""
            assert delete_conversation_note("test-a") is False
            assert read_conversation_note("test-b") == ""


def test_fold_older_turns_into_context_state() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        manager = HistoryManager(db_path=str(root / "chat.db"))
        store = ContextCompressionStore(root=root / "conversations")
        assert RECENT_HISTORY_TURNS == COMPRESS_KEEP_TURNS
        _seed(manager, RECENT_HISTORY_TURNS + 7, SHARED_CONVERSATION_ID)
        records = manager.get_conversation_records(SHARED_CONVERSATION_ID)
        assert len(records) == RECENT_HISTORY_TURNS + 7, len(records)
        calls: list[dict] = []

        with (
            patch(
                "server.app.core_tool.core.main_manager.history_manager.history_manager",
                manager,
            ),
            patch(
                "server.app.core_tool.core.chat_llm.Chat_llm_json",
                side_effect=_fake_summary_llm(calls),
            ),
        ):
            result = store.compress(
                SHARED_CONVERSATION_ID, trigger_turns=RECENT_HISTORY_TURNS + 1
            )

        assert result["compressed"] is True, result
        assert result["folded_turns"] == 7, result
        assert calls and calls[0]["新增较早对话"], calls
        assert store.summary(SHARED_CONVERSATION_ID).startswith("较早对话摘要")
        assert store.folded_upto_id(SHARED_CONVERSATION_ID) == records[6]["id"], records
        rendered = store.render_context(SHARED_CONVERSATION_ID)
        assert "较早对话摘要" in rendered and "不代表用户确认" in rendered
        assert (root / "conversations" / SHARED_CONVERSATION_ID / "context_compression.json").is_file()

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
            again = store.compress(
                SHARED_CONVERSATION_ID, trigger_turns=RECENT_HISTORY_TURNS + 1
            )
        assert again["compressed"] is False and again["reason"] == "below_trigger", again


def test_clear_drops_compression_but_keeps_note() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        manager = HistoryManager(db_path=str(root / "chat.db"))
        store = ContextCompressionStore(root=root / "conversations")
        _seed(manager, RECENT_HISTORY_TURNS + 7, SHARED_CONVERSATION_ID)
        calls: list[dict] = []
        with (
            patch(
                "server.app.core_tool.core.main_manager.history_manager.history_manager",
                manager,
            ),
            patch(
                "server.app.core_tool.core.chat_llm.Chat_llm_json",
                side_effect=_fake_summary_llm(calls),
            ),
        ):
            assert store.compress(
                SHARED_CONVERSATION_ID, trigger_turns=RECENT_HISTORY_TURNS + 1
            )["compressed"]
        with patch("server.app.core_tool.core.supervisor_library.DATA_PATH", str(root / "data")):
            save_library_file(conversation_note_ref(SHARED_CONVERSATION_ID), "主页保留笔记")
            deleted = manager.clear_conversation(SHARED_CONVERSATION_ID)
            store.clear(SHARED_CONVERSATION_ID)
            assert deleted == RECENT_HISTORY_TURNS + 7, deleted
            assert manager.get_conversation_records(SHARED_CONVERSATION_ID) == []
            assert store.summary(SHARED_CONVERSATION_ID) == ""
            assert store.folded_upto_id(SHARED_CONVERSATION_ID) == 0
            assert read_conversation_note(SHARED_CONVERSATION_ID) == "主页保留笔记"


def test_wake_context_reads_home_note_and_compressed_summary() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        with (
            patch("server.app.core_tool.core.supervisor_library.DATA_PATH", str(root / "data")),
            patch.object(
                context_compression_store,
                "root",
                (root / "conversations").resolve(),
            ),
            patch.object(wake_push_log, "root", (root / "conversations").resolve()),
            patch(
                "server.app.core_tool.core.main_manager.schedule_context._recent_conversations",
                return_value=[],
            ),
        ):
            save_library_file(conversation_note_ref(SHARED_CONVERSATION_ID), "主页笔记")
            wake_push_log.append(SHARED_CONVERSATION_ID, "上次推送的内容")
            state_dir = root / "conversations" / SHARED_CONVERSATION_ID
            state_dir.mkdir(parents=True, exist_ok=True)
            (state_dir / "context_compression.json").write_text(
                json.dumps({"summary": "早先摘要", "folded_upto_id": 7}, ensure_ascii=False),
                encoding="utf-8",
            )
            home = _default_conversation(limit=2)

        assert home["conversation_id"] == SHARED_CONVERSATION_ID, home
        assert home["memory"] == "主页笔记", home
        assert "早先摘要" in home["compressed_context"], home
        assert "上次推送的内容" in home["pushes"], home
        assert "上次推送的内容" not in home["memory"], home
        assert home["recent"] == [], home


def test_execute_wake_query_does_not_duplicate_injected_context() -> None:
    query = ScheduleScheduler._build_supervisor_query(
        {"agent_task": "检查一下"},
        {
            "now": "2026-12-16T22:00:00+08:00",
            "default_conversation": {
                "conversation_id": SHARED_CONVERSATION_ID,
                "memory": "MEMORY_SECRET_SHOULD_NOT_DUPLICATE",
                "compressed_context": "SUMMARY_SECRET_SHOULD_NOT_DUPLICATE",
                "pushes": "PUSH_SECRET_SHOULD_NOT_DUPLICATE",
                "recent": [{"user": "RECENT_SECRET_SHOULD_NOT_DUPLICATE"}],
            },
        },
    )
    for secret in (
        "MEMORY_SECRET_SHOULD_NOT_DUPLICATE",
        "SUMMARY_SECRET_SHOULD_NOT_DUPLICATE",
        "PUSH_SECRET_SHOULD_NOT_DUPLICATE",
        "RECENT_SECRET_SHOULD_NOT_DUPLICATE",
    ):
        assert secret not in query, (secret, query)


def main() -> None:
    test_home_conversation_is_permanent_and_first()
    test_shared_notes_are_per_conversation_files()
    test_fold_older_turns_into_context_state()
    test_clear_drops_compression_but_keeps_note()
    test_wake_context_reads_home_note_and_compressed_summary()
    test_execute_wake_query_does_not_duplicate_injected_context()
    print("context compression tests passed")


if __name__ == "__main__":
    main()
