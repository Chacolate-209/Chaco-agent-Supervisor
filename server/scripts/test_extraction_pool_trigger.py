from __future__ import annotations

import sys
import tempfile
import threading
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.core.main_manager.session_entity_extractor import WorkingMemoryManager
from server.app.core_tool.core.tinydb_util import DatabaseManager
from server.app.core_tool.delegate_agent.agent_threads import conversation_agent_store


def _wait_until(predicate, timeout=3.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return False


def test_conversation_threshold_and_context():
    manager = WorkingMemoryManager(
        message_threshold=5,
        char_threshold=300,
        global_message_threshold=10,
        global_char_threshold=600,
    )
    calls = []
    event = threading.Event()

    def fake_extract(units):
        calls.append(units)
        event.set()
        return []

    manager._extract_units = fake_extract  # type: ignore[method-assign]
    manager.add_user_message("conv-a", "之前第一轮用户消息，用于提供上下文。")
    manager.add_assistant_message("conv-a", "之前第一轮助手回复。")
    manager.add_user_message("conv-a", "之前第二轮用户消息，用于提供上下文。")
    manager.add_assistant_message("conv-a", "之前第二轮助手回复。")
    # These two turns are already processed context, not pending extraction.
    with manager._lock:
        manager._conversations["conv-a"]["pending_user_ids"] = []
    for index in range(4):
        manager.add_user_message("conv-a", f"本轮第{index}条用户消息，内容足够长但不该触发。" + "内容填充" * 20)
        manager.add_assistant_message("conv-a", "确认。")
    assert event.wait(0.3) is False, calls
    manager.add_user_message("conv-a", "本轮第4条用户消息，内容足够长，达到五条阈值。" + "内容填充" * 20)
    assert event.wait(2.0), calls
    units = calls[0]
    assert len(units) == 1 and units[0]["conversation_id"] == "conv-a"
    assert len(units[0]["messages"]) == 5
    assert len(units[0]["context"]) == 4
    assert [item["role"] for item in units[0]["context"]] == ["user", "assistant", "user", "assistant"]


def test_global_grouping_across_conversations():
    manager = WorkingMemoryManager(
        message_threshold=5,
        char_threshold=300,
        global_message_threshold=10,
        global_char_threshold=600,
    )
    calls = []
    event = threading.Event()

    def fake_extract(units):
        calls.append(units)
        if len(calls) >= 2:
            event.set()
        return []

    manager._extract_units = fake_extract  # type: ignore[method-assign]
    for conversation, count in (("conv-a", 3), ("conv-b", 3), ("conv-c", 4)):
        manager.add_user_message(conversation, "上一轮上下文用户消息。")
        manager.add_assistant_message(conversation, "上一轮上下文助手回复。")
        with manager._lock:
            manager._conversations[conversation]["pending_user_ids"] = []
        for index in range(count):
            manager.add_user_message(
                conversation,
                f"{conversation} 第{index}条待抽取用户消息，内容足够长用于累计全局阈值。" + "内容填充" * 20,
            )
            manager.add_assistant_message(conversation, "确认。")
    assert event.wait(3.0), calls
    first, second = calls[:2]
    assert sum(len(unit["messages"]) for unit in first) >= 5
    assert sum(len(unit["messages"]) for unit in second) >= 5
    for units in (first, second):
        for unit in units:
            assert unit["conversation_id"] in {"conv-a", "conv-b", "conv-c"}
            assert len(unit["context"]) <= 4


def test_assistant_does_not_count():
    manager = WorkingMemoryManager(
        message_threshold=5,
        char_threshold=300,
        global_message_threshold=10,
        global_char_threshold=600,
    )
    triggered = []
    manager._extract_units = lambda units: triggered.append(units) or []  # type: ignore[method-assign]
    for _ in range(4):
        manager.add_user_message("conv-x", "一条足够长的用户消息，但只有四条。" + "内容填充" * 20)
    for _ in range(20):
        manager.add_assistant_message("conv-x", "很长的助手回复，不应该增加未处理用户计数。" * 4)
    time.sleep(0.2)
    assert triggered == [], triggered
    manager.add_user_message("conv-x", "第五条用户消息，达到触发条件。" + "内容填充" * 20)
    assert _wait_until(lambda: bool(triggered))
    assert len(triggered[0][0]["messages"]) == 5


def test_project_capture_conversation_bypasses_extraction_pool():
    """Project-capture sessions must not trigger or enter the fact batch."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp_dir:
        original_root = conversation_agent_store.root
        conversation_agent_store.root = Path(temp_dir) / "conversations"
        try:
            conversation_agent_store.set_project_capture("conv-work", True)
            manager = WorkingMemoryManager(
                message_threshold=5,
                char_threshold=300,
                global_message_threshold=10,
                global_char_threshold=600,
            )
            calls = []
            triggered = threading.Event()

            def fake_extract(units):
                calls.append(units)
                triggered.set()
                return []

            manager._extract_units = fake_extract  # type: ignore[method-assign]
            for index in range(12):
                manager.add_user_message(
                    "conv-work",
                    f"工作会话第{index}条，不能进入普通事实抽取。" + "内容填充" * 20,
                )
                manager.add_assistant_message("conv-work", "项目执行中。")
            time.sleep(0.2)
            assert triggered.is_set() is False, calls
            with manager._lock:
                assert "conv-work" not in manager._conversations

            for index in range(5):
                manager.add_user_message(
                    "conv-chat",
                    f"普通会话第{index}条，达到单会话阈值。" + "内容填充" * 20,
                )
            assert triggered.wait(2.0), calls
            assert [unit["conversation_id"] for unit in calls[0]] == ["conv-chat"], calls
        finally:
            conversation_agent_store.root = original_root


def test_invalid_json_is_an_extraction_failure():
    try:
        WorkingMemoryManager._parse_json_array("not json", strict=True)
        raise AssertionError("malformed model output must not count as a successful empty extraction")
    except ValueError:
        pass
    assert WorkingMemoryManager._parse_json_array('{"facts":[]}', strict=True) == []


def test_commit_failure_keeps_pending_user_messages():
    manager = WorkingMemoryManager(
        message_threshold=5,
        char_threshold=300,
        global_message_threshold=10,
        global_char_threshold=600,
    )
    attempted = threading.Event()

    def fake_extract(_units):
        return [{"type": "fact", "text": "用户有一条需要保留的事实"}]

    def fail_commit(_items):
        attempted.set()
        raise RuntimeError("temporary database failure")

    manager._extract_units = fake_extract  # type: ignore[method-assign]
    manager._commit_extracted_facts = fail_commit  # type: ignore[method-assign]
    for index in range(5):
        manager.add_user_message(
            "conv-failure",
            f"第{index}条需要重试的用户信息。" + "内容填充" * 20,
        )
    assert attempted.wait(2.0)
    assert _wait_until(lambda: not manager._worker_running)
    with manager._lock:
        pending = list(manager._conversations["conv-failure"]["pending_user_ids"])
    assert len(pending) == 5, pending


def test_pool_output_commits_directly_to_memory_facts():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp_dir:
        store = DatabaseManager(
            str(Path(temp_dir) / "facts.json"),
            vector_sync_enabled=False,
        )
        item = {
            "type": "fact",
            "subject": "用户",
            "predicate": "事实：用户饲养团子",
            "value": "用户饲养一只名叫团子的橘猫。",
            "text": "用户饲养一只名叫团子的橘猫。",
            "memory_domain": "event",
            "conversation_id": "conv-direct",
            "updated_at": "2026-11-14T09:00:00",
            "evidence_text": "我养了一只叫团子的橘猫",
            "evidence_origin": "user",
            "entity_refs": ["用户", "团子"],
            "entity_mentions": [
                {"name": "用户", "description": "当前系统使用者"},
                {"name": "团子", "description": "用户饲养的橘猫"},
            ],
        }
        ids = WorkingMemoryManager._commit_extracted_facts([item], fact_store=store)
        assert len(ids) == 1, ids
        row = store.list_semantic_facts(fact_ids=ids)
        assert row and row[0]["memory_domain"] == "event", row
        assert {mention["name"] for mention in row[0]["entity_mentions"]} == {"用户", "团子"}
        store.db.close()


def main():
    test_conversation_threshold_and_context()
    test_global_grouping_across_conversations()
    test_assistant_does_not_count()
    test_project_capture_conversation_bypasses_extraction_pool()
    test_invalid_json_is_an_extraction_failure()
    test_commit_failure_keeps_pending_user_messages()
    test_pool_output_commits_directly_to_memory_facts()
    print("extraction pool trigger tests passed")


if __name__ == "__main__":
    main()
