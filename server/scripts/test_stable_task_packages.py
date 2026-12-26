#!/usr/bin/env python3
"""Stable task-package and native-resume regression checks."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.delegate_agent.task_packages import PROTOCOL_VERSION, StableTaskPackageStore
from server.app.core_tool.delegate_agent.agent_threads import ConversationAgentStore


def test_data_blocks_are_materialized_for_all_executors(tmp_path: Path) -> None:
    store = StableTaskPackageStore()
    turn = store.open_turn(
        workspace_dir=tmp_path,
        conversation_id="conv-material",
        query="根据资料生成结论",
        contract={"title": "资料块测试", "user_goal": "使用统一材料"},
        context_items=[
            {
                "id": "block:7",
                "kind": "data_block",
                "block_id": 7,
                "title": "knowledge | fixture",
                "summary": "测试摘要",
                "content": "BLOCK-MATERIAL-MARKER-7319",
                "source": "fixture/source.md",
                "delivery": "material",
            }
        ],
    )
    manifest_path = Path(turn["context_manifest_path"])
    assert manifest_path.is_file()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["consumption_mode"] == "material"
    assert manifest["blocks"][0]["block_id"] == 7
    block_path = Path(turn["context_materials"][0]["dest"])
    assert "BLOCK-MATERIAL-MARKER-7319" in block_path.read_text(encoding="utf-8")
    current_turn = Path(turn["current_turn_path"]).read_text(encoding="utf-8")
    assert str(manifest_path) in current_turn
    assert str(block_path) in current_turn
    assert turn["protocol_version"] == PROTOCOL_VERSION


def test_delegate_materialization_reads_full_parent_block(tmp_path: Path) -> None:
    from server.app.core_tool.core.task_io import build_task_in
    from server.app.core_tool.delegate_agent.service import DelegateAgentService
    from server.app.data_context.data_manager import DataManager

    marker = "FULL-PARENT-BLOCK-MARKER-9842"
    manager = DataManager(llm=None)
    block_id = manager.add_data(
        ("A" * 15000) + marker,
        data_type="fixture",
        source="fixture/large.txt",
    )
    task_input = build_task_in(
        route="delegate_agent",
        query="读取大块末尾标记",
        data_manager=manager,
        source_block_ids=[block_id],
        block_consumption="material",
        max_item_chars=12000,
    )
    package = DelegateAgentService()._prepare_delegate_task_package(
        task="读取大块末尾标记",
        task_input=task_input,
        mode="local_external",
        target="toolkit",
        reason="fixture",
        request_payload={},
        runtime_context={"collaboration_workspace": str(tmp_path)},
        data_manager=manager,
    )
    material_path = Path(package["context_materials"][0]["dest"])
    assert marker in material_path.read_text(encoding="utf-8")


def test_package_reuses_contract_and_appends_turns(tmp_path: Path) -> None:
    store = StableTaskPackageStore()
    contract = {
        "title": "稳定任务包测试",
        "user_goal": "完成一个可持续推进的任务",
        "requirements": ["第一轮建立结构"],
        "deliverables": ["可核对结果"],
        "success_criteria": ["两轮共用 TASK.md"],
    }
    first = store.open_turn(
        workspace_dir=tmp_path,
        conversation_id="conv-a",
        query="先建立基础结构",
        contract=contract,
    )
    task_path = Path(first["task_path"])
    first_task_text = task_path.read_text(encoding="utf-8")
    first_turn_text = Path(first["current_turn_path"]).read_text(encoding="utf-8")
    assert "先建立基础结构" in first_turn_text
    node_review = json.loads(Path(first["node_review_path"]).read_text(encoding="utf-8"))
    assert node_review["status"] == "pending"

    store.finalize_turn(
        package_dir=first["task_dir"],
        turn_id=first["turn_id"],
        status="completed",
        result_payload={"success": True},
        files=[],
    )
    second = store.open_turn(
        workspace_dir=tmp_path,
        conversation_id="conv-a",
        package_id=first["package_id"],
        query="继续补充验证",
        contract={"title": "不应覆盖原合同"},
    )
    assert second["package_id"] == first["package_id"]
    assert second["turn_id"] != first["turn_id"]
    assert "## 最新进展" in task_path.read_text(encoding="utf-8")
    assert first_task_text in task_path.read_text(encoding="utf-8")
    assert "继续补充验证" in Path(second["current_turn_path"]).read_text(encoding="utf-8")
    metadata = json.loads((Path(first["task_dir"]) / "package.json").read_text(encoding="utf-8"))
    assert metadata["turn_count"] == 2
    assert metadata["contract"]["title"] == contract["title"]


def test_package_outputs_are_workspace_files_not_package_files(tmp_path: Path) -> None:
    store = StableTaskPackageStore()
    workspace = tmp_path / "project"
    turn = store.open_turn(
        workspace_dir=workspace,
        conversation_id="conv-output",
        query="产出交付物",
        contract={"title": "产物位置测试"},
    )
    assert Path(turn["task_dir"]).parent == workspace / ".chaco" / "tasks"
    assert not (workspace / "_tasks").exists()
    assert ".chaco" in str(turn["protocol_skill_path"])
    assert not (workspace / "skills").exists()
    package_output = Path(turn["task_dir"]) / "inside-package.md"
    workspace_output = workspace / "deliverable.md"
    package_output.write_text("management-only", encoding="utf-8")
    workspace_output.write_text("real-output", encoding="utf-8")
    store.finalize_turn(
        package_dir=turn["task_dir"],
        turn_id=turn["turn_id"],
        status="completed",
        result_payload={"message": "完成"},
        files=[str(package_output), str(workspace_output)],
    )

    snapshot = store.audit_snapshot(str(workspace), turn["package_id"], "conv-output")
    assert set(snapshot["artifact_versions"]) == {"deliverable.md"}


def test_package_state_recovers_audit_and_materials(tmp_path: Path) -> None:
    store = StableTaskPackageStore()
    workspace = tmp_path / "project"
    source = tmp_path / "input.txt"
    source.write_text("old", encoding="utf-8")

    def open_turn(query, *, package_id="", files=()):
        return store.open_turn(
            workspace_dir=workspace, conversation_id="conv-a", package_id=package_id,
            query=query, contract={"title": query}, material_files=files,
        )

    def finish(turn, status="completed", files=()):
        store.finalize_turn(
            package_dir=turn["task_dir"], turn_id=turn["turn_id"], status=status,
            result_payload={"message": "输出状态"}, files=files,
        )

    a = open_turn("A", files=[source])
    handout = workspace / "handout.md"
    handout.write_text("handout", encoding="utf-8")
    finish(a, files=[str(handout)])
    pid = a["package_id"]
    snap = store.audit_snapshot(str(workspace), pid, "conv-a")
    assert store.record_audit(str(workspace), pid, "conv-a", snap, {
        "audit_id": "review-1", "status": "needs_fix", "summary": "还缺来源",
        "issues": [{"problem": "缺数据来源", "evidence": "handout.md"}],
    })
    finish(open_turn("B"))
    source.write_text("new", encoding="utf-8")
    a2 = open_turn("回到 A 补齐来源", package_id=pid, files=[source, handout])
    assert "handout.md" in Path(a2["task_path"]).read_text(encoding="utf-8")
    audit_state = json.loads(
        (Path(a["task_dir"]) / "package.json").read_text(encoding="utf-8")
    )["package_state"]["audit"]
    assert audit_state["status"] == "needs_fix"
    assert audit_state["issues"][0]["problem"] == "缺数据来源"
    assert Path(a["gathered_files"][0]["dest"]).read_text(encoding="utf-8") == "old"
    assert Path(a2["gathered_files"][0]["dest"]).read_text(encoding="utf-8") == "new"
    assert Path(a2["gathered_files"][1]["dest"]) == handout
    assert (Path(a["task_dir"]) / "turns" / a["turn_id"] / "CURRENT_TURN.md").is_file()
    question_file = Path(a["task_dir"]) / "question.json"
    question_file.write_text(json.dumps({"question": "用哪个来源？"}, ensure_ascii=False), encoding="utf-8")
    slides = workspace / "slides.md"
    slides.write_text("slides", encoding="utf-8")
    finish(a2, files=[str(slides)])
    retry = open_turn("用官方统计", package_id=pid)
    finish(retry, "failed")
    assert store.read_package_question(workspace, pid)["question"] == "用哪个来源？"
    retry = open_turn("用官方统计", package_id=pid)
    finish(retry)
    assert not store.read_package_question(workspace, pid)

    snapshot = store.audit_snapshot(str(workspace), pid, "conv-a")
    assert set(snapshot["artifact_versions"]) == {"handout.md", "slides.md"}
    assert store.record_audit(str(workspace), pid, "conv-a", snapshot, {"audit_id": "review-2", "status": "pass"})
    handout.write_text("changed", encoding="utf-8")
    a3 = open_turn("回到 A 检查文件", package_id=pid)
    task_markdown = Path(a3["task_path"]).read_text(encoding="utf-8")
    assert "最近审计" not in task_markdown
    assert "待复核" not in task_markdown
    audit_state = json.loads(
        (Path(a["task_dir"]) / "package.json").read_text(encoding="utf-8")
    )["package_state"]["audit"]
    assert audit_state["stale"] is True
    assert (Path(a["task_dir"]) / "turns" / a["turn_id"] / "audits" / "review-1.json").is_file()


def test_package_cannot_cross_conversations(tmp_path: Path) -> None:
    store = StableTaskPackageStore()
    first = store.open_turn(
        workspace_dir=tmp_path,
        conversation_id="conv-owner",
        query="创建任务",
        contract={"title": "隔离测试", "user_goal": "验证会话隔离"},
    )
    try:
        store.open_turn(
            workspace_dir=tmp_path,
            conversation_id="conv-other",
            package_id=first["package_id"],
            query="越权继续",
            contract={},
        )
    except PermissionError:
        return
    raise AssertionError("package continuation must be conversation-scoped")


def test_package_scope_contract_is_bound_to_its_project(tmp_path: Path) -> None:
    store = StableTaskPackageStore()
    first = store.open_turn(
        workspace_dir=tmp_path,
        conversation_id="conv-scope",
        query="创建带作用域的任务",
        contract={"title": "作用域测试", "user_goal": "验证任务不能越过所属项目"},
    )
    assert first["scope_contract"]["scope_type"] == "task"
    assert first["scope_contract"]["scope_id"] == first["package_id"]
    assert first["scope_contract"]["parent_scope_id"] == "conv-scope"

    store.finalize_turn(
        package_dir=first["task_dir"],
        turn_id=first["turn_id"],
        status="completed",
    )
    metadata_path = Path(first["task_dir"]) / "package.json"
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    metadata["scope_contract"]["parent_scope_id"] = "conv-other"
    metadata_path.write_text(json.dumps(metadata, ensure_ascii=False), encoding="utf-8")
    try:
        store.open_turn(
            workspace_dir=tmp_path,
            conversation_id="conv-scope",
            package_id=first["package_id"],
            query="不应接受被篡改的作用域",
            contract={},
        )
    except ValueError:
        return
    raise AssertionError("a mismatched task scope contract must be rejected")


def test_experience_recall_uses_confirmed_functional_scope(tmp_path: Path) -> None:
    from server.app.core_tool import project_memory

    captured = {}
    original = project_memory.project_memory_service.retrieve_related_task_experience

    def fake_retrieve(query, **kwargs):
        captured["query"] = query
        captured["kwargs"] = kwargs
        return []

    project_memory.project_memory_service.retrieve_related_task_experience = fake_retrieve
    try:
        StableTaskPackageStore().open_turn(
            workspace_dir=tmp_path,
            conversation_id="conv-experience",
            query="开始处理",
            contract={
                "title": "经验召回测试",
                "functional_scope": "大模型长期记忆的混合检索与重排",
                "user_goal": "复用过去相似任务的有效做法",
            },
        )
    finally:
        project_memory.project_memory_service.retrieve_related_task_experience = original

    assert str(captured.get("query") or "").startswith("大模型长期记忆的混合检索与重排"), captured
    assert captured.get("kwargs", {}).get("project_profile", {}).get("functional_scope"), captured
    assert captured.get("kwargs", {}).get("project_id") == "conv-experience", captured


def test_package_rejects_parallel_turns(tmp_path: Path) -> None:
    store = StableTaskPackageStore()
    first = store.open_turn(
        workspace_dir=tmp_path,
        conversation_id="conv-parallel",
        query="尚未完成的一轮",
        contract={"title": "并发测试", "user_goal": "避免轮次交叉"},
    )
    try:
        store.open_turn(
            workspace_dir=tmp_path,
            conversation_id="conv-parallel",
            package_id=first["package_id"],
            query="不应并行开始",
            contract={},
        )
    except RuntimeError:
        return
    raise AssertionError("one package must not run two turns concurrently")


def test_one_cli_thread_survives_package_switches(tmp_path: Path) -> None:
    store = ConversationAgentStore(root=tmp_path / "conversations")
    first, created = store.get_or_create_thread(
        conversation_id="conv-session",
        agent_slot_id="cli.codex",
        kind="cli",
        provider_name="codex",
    )
    assert created is True
    store.update_native_session_id("conv-session", "cli.codex", "native-session-1")
    second, created_again = store.get_or_create_thread(
        conversation_id="conv-session",
        agent_slot_id="cli.codex",
        kind="cli",
        provider_name="codex",
    )
    assert created_again is False
    assert second["thread_id"] == first["thread_id"]
    assert second["native_session_id"] == "native-session-1"

    from server.app.core_tool import project_memory

    original_sync = project_memory.project_memory_service.sync_task_record
    project_memory.project_memory_service.sync_task_record = lambda *_a, **_k: None
    try:
        for package_id, turn_id in (("pkg-a", "turn-a1"), ("pkg-b", "turn-b1"), ("pkg-a", "turn-a2")):
            store.create_task_package_record(
                conversation_id="conv-session",
                task_id=turn_id,
                package_id=package_id,
                turn_id=turn_id,
                agent_slot_id="cli.codex",
                thread_id=first["thread_id"],
                confirmed_task_package={"title": package_id, "user_goal": package_id},
                disk_package={"workspace_dir": str(tmp_path)},
            )
            store.append_message(
                conversation_id="conv-session",
                agent_slot_id="cli.codex",
                role="user",
                text=f"execute {turn_id}",
                turn_id=turn_id,
            )
    finally:
        project_memory.project_memory_service.sync_task_record = original_sync
    after = store.get_thread("conv-session", "cli.codex")
    assert after and after["thread_id"] == first["thread_id"]
    assert after["native_session_id"] == "native-session-1"
    assert after["last_package_id"] == "pkg-a"
    assert after["last_turn_id"] == "turn-a2"
    packages = store.list_task_packages("conv-session", limit=10)
    assert len(packages) == 2
    package_a = next(item for item in packages if item["package_id"] == "pkg-a")
    assert package_a["turn_count"] == 2
    package_a_detail = store.get_stable_task_package("conv-session", "pkg-a")
    assert package_a_detail and package_a_detail["turn_count"] == 2
    turn_messages = store.list_messages(
        "conv-session", "cli.codex", turn_id="turn-a2"
    )
    assert len(turn_messages) == 1
    assert turn_messages[0]["turn_id"] == "turn-a2"
    assert "task_package_id" not in turn_messages[0]
    store.invalidate_native_session(
        "conv-session",
        "cli.codex",
        reason="session not found",
    )
    invalidated = store.get_thread("conv-session", "cli.codex")
    assert invalidated and not invalidated["native_session_id"]
    assert invalidated["native_session_history"][-1]["native_session_id"] == "native-session-1"


def test_recent_packages_keep_last_five_in_window(tmp_path: Path) -> None:
    store = ConversationAgentStore(root=tmp_path / "conversations")
    thread, _ = store.get_or_create_thread(
        conversation_id="conv-recent",
        agent_slot_id="cli.codex",
        kind="cli",
        provider_name="codex",
    )
    from server.app.core_tool import project_memory

    original_sync = project_memory.project_memory_service.sync_task_record
    project_memory.project_memory_service.sync_task_record = lambda *_a, **_k: None
    try:
        for index, package_id in enumerate(
            ("pkg-a", "pkg-b", "pkg-c", "pkg-d", "pkg-e", "pkg-f", "pkg-b", "pkg-g")
        ):
            store.create_task_package_record(
                conversation_id="conv-recent",
                task_id=f"turn-{index}",
                package_id=package_id,
                turn_id=f"turn-{index}",
                agent_slot_id="cli.codex",
                thread_id=thread["thread_id"],
                confirmed_task_package={"title": package_id, "user_goal": package_id},
            )
    finally:
        project_memory.project_memory_service.sync_task_record = original_sync
    after = store.get_thread("conv-recent", "cli.codex") or {}
    assert [item["package_id"] for item in after["recent_packages"]] == [
        "pkg-g",
        "pkg-b",
        "pkg-f",
        "pkg-e",
        "pkg-d",
    ]


def test_recent_package_window_keeps_repeated_package_old_entry(tmp_path: Path) -> None:
    store = ConversationAgentStore(root=tmp_path / "conversations")
    thread, _ = store.get_or_create_thread(
        conversation_id="conv-window",
        agent_slot_id="cli.codex",
        kind="cli",
        provider_name="codex",
    )
    from server.app.core_tool import project_memory

    original_sync = project_memory.project_memory_service.sync_task_record
    project_memory.project_memory_service.sync_task_record = lambda *_a, **_k: None
    try:
        packages = ["pkg-a"] + ["pkg-b"] * 7
        for index, package_id in enumerate(packages):
            store.create_task_package_record(
                conversation_id="conv-window",
                task_id=f"turn-{index}",
                package_id=package_id,
                turn_id=f"turn-{index}",
                agent_slot_id="cli.codex",
                thread_id=thread["thread_id"],
                confirmed_task_package={"title": package_id, "user_goal": package_id},
            )
        after_eight = store.get_thread("conv-window", "cli.codex") or {}
        assert [item["package_id"] for item in after_eight["recent_packages"]] == [
            "pkg-b",
            "pkg-a",
        ]
        store.create_task_package_record(
            conversation_id="conv-window",
            task_id="turn-9",
            package_id="pkg-b",
            turn_id="turn-9",
            agent_slot_id="cli.codex",
            thread_id=thread["thread_id"],
            confirmed_task_package={"title": "pkg-b", "user_goal": "pkg-b"},
        )
    finally:
        project_memory.project_memory_service.sync_task_record = original_sync
    after_nine = store.get_thread("conv-window", "cli.codex") or {}
    assert [item["package_id"] for item in after_nine["recent_packages"]] == ["pkg-b"]


def test_acquire_cli_thread_prefers_package_history(tmp_path: Path) -> None:
    store = ConversationAgentStore(root=tmp_path / "conversations")
    slots = ("cli.codex.a", "cli.codex.b", "cli.codex.c")
    threads = {}
    for slot in slots:
        thread, _ = store.get_or_create_thread(
            conversation_id="conv-pick",
            agent_slot_id=slot,
            kind="cli",
            provider_name="codex",
        )
        threads[slot] = thread
    store.update_native_session_id("conv-pick", "cli.codex.a", "native-a")
    from server.app.core_tool import project_memory

    original_sync = project_memory.project_memory_service.sync_task_record
    project_memory.project_memory_service.sync_task_record = lambda *_a, **_k: None
    try:
        for slot, package_id in zip(slots, ("pkg-a", "pkg-b", "pkg-c")):
            store.create_task_package_record(
                conversation_id="conv-pick",
                task_id=f"turn-{package_id}",
                package_id=package_id,
                turn_id=f"turn-{package_id}",
                agent_slot_id=slot,
                thread_id=threads[slot]["thread_id"],
                confirmed_task_package={"title": package_id, "user_goal": package_id},
            )
    finally:
        project_memory.project_memory_service.sync_task_record = original_sync

    picked, reused = store.acquire_cli_thread(
        conversation_id="conv-pick",
        provider_name="codex",
        max_concurrent=3,
        initial_status="running",
        package_id="pkg-a",
    )
    assert reused is True
    assert picked["agent_slot_id"] == "cli.codex.a"
    assert picked["native_session_id"] == "native-a"


def test_multiple_provider_instances_and_package_binding(tmp_path: Path) -> None:
    conversations = ConversationAgentStore(root=tmp_path / "conversations")
    first = conversations.create_cli_thread_instance(
        conversation_id="supervisor-a",
        provider_name="codex",
    )
    second = conversations.create_cli_thread_instance(
        conversation_id="supervisor-a",
        provider_name="codex",
    )
    other_conversation = conversations.create_cli_thread_instance(
        conversation_id="supervisor-b",
        provider_name="codex",
    )
    assert first["thread_id"] != second["thread_id"]
    assert first["agent_slot_id"] != second["agent_slot_id"]
    assert first["display_name"] == "Codex 1"
    assert second["display_name"] == "Codex 2"
    assert other_conversation["display_name"] == "Codex 1"

    conversations.update_native_session_id(
        "supervisor-a",
        first["agent_slot_id"],
        "native-codex-a1",
    )
    try:
        conversations.update_native_session_id(
            "supervisor-b",
            other_conversation["agent_slot_id"],
            "native-codex-a1",
        )
    except ValueError:
        pass
    else:
        raise AssertionError("a native CLI session must not be shared across supervisor chats")

    packages = StableTaskPackageStore()
    workspace = tmp_path / "workspace"
    first_turn = packages.open_turn(
        workspace_dir=workspace,
        conversation_id="supervisor-a",
        query="start",
        contract={"title": "bound task", "user_goal": "finish task"},
    )
    binding = packages.bind_executor(
        workspace_dir=workspace,
        package_id=first_turn["package_id"],
        conversation_id="supervisor-a",
        agent_slot_id=first["agent_slot_id"],
        thread_id=first["thread_id"],
        provider_name="codex",
        turn_id=first_turn["turn_id"],
        query="start",
    )
    packages.finalize_turn(
        package_dir=first_turn["task_dir"],
        turn_id=first_turn["turn_id"],
        status="completed",
    )
    continued = packages.open_turn(
        workspace_dir=workspace,
        conversation_id="supervisor-a",
        package_id=first_turn["package_id"],
        query="continue",
        contract={},
    )
    assert continued["executor_history"][-1] == binding
    assert not continued["current_binding"]


def test_codex_resume_uses_stdin_without_add_dir() -> None:
    from server.app.core_tool.delegate_agent.adapters import codex_cli

    captured = {}
    original_run_cli = codex_cli.run_cli

    def fake_run_cli(**kwargs):
        captured.update(kwargs)
        return {
            "success": True,
            "returncode": 0,
            "duration_ms": 1,
            "stdout": "\n".join(
                [
                    json.dumps({"type": "thread.started", "thread_id": "session-123"}),
                    json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "完成"}}),
                    json.dumps({"type": "turn.completed", "usage": {"input_tokens": 1}}),
                ]
            ),
            "stderr": "",
            "message": "",
            "command_args": kwargs.get("command_args"),
        }

    codex_cli.run_cli = fake_run_cli
    try:
        result = codex_cli.run_codex(
            prompt="只执行当前增量",
            provider_cfg={
                "enabled": True,
                "resumeCommandTemplate": "codex exec --json resume {SESSION_ID} - {PROMPT_STDIN}",
                "templateVars": {"THREAD_DIR": "C:/tmp/thread", "WORKSPACE_DIR": "C:/tmp/work"},
                "requiredEnv": [],
            },
            session_state={
                "native_session_id": "session-123",
                "thread_dir": "C:/tmp/thread",
                "workspace_dir": "C:/tmp/work",
            },
        )
    finally:
        codex_cli.run_cli = original_run_cli
    args = list(captured.get("command_args") or [])
    assert result["success"] is True
    assert "resume" in args and "session-123" in args
    assert "--add-dir" not in args
    assert captured.get("stdin_text") == "只执行当前增量"


def test_supervisor_compact_dispatch_schema() -> None:
    from server.app.core_tool.core.task_processor import TaskProcessor

    processor = TaskProcessor.__new__(TaskProcessor)
    processor._get_context_file_names = lambda: []
    created = TaskProcessor._build_internal_params(
        processor,
        {
            "tool": "delegate_agent",
            "query": "建立基础结构",
            "package": {
                "title": "演示任务",
                "goal": "完成两轮实现",
                "requirements": ["保持结构简洁"],
                "deliverables": ["实现结果"],
                "acceptance": ["测试通过"],
            },
        },
        "建立基础结构",
    )
    assert created.get("package", {}).get("user_goal") == "完成两轮实现"
    assert created.get("package", {}).get("success_criteria") == ["测试通过"]
    assert not created.get("package_id")

    continued = TaskProcessor._build_internal_params(
        processor,
        {
            "tool": "delegate_agent",
            "package_id": "pkg-demo",
            "query": "继续补充测试",
        },
        "继续补充测试",
    )
    assert continued.get("package_id") == "pkg-demo"
    assert "package" not in continued
    assert "confirmed_task_package" not in continued

    from server.app.core_tool.delegate_agent.service import DelegateAgentService

    assert not hasattr(DelegateAgentService, "continue_toolkit_thread_sync")

    assert DelegateAgentService._native_session_invalid_reason(
        {"success": False, "result": {"stderr": "session not found"}}
    )
    assert not DelegateAgentService._native_session_invalid_reason(
        {"success": False, "result": {"stderr": "network timeout"}}
    )


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        test_data_blocks_are_materialized_for_all_executors(Path(tmp))
    with tempfile.TemporaryDirectory() as tmp:
        test_delegate_materialization_reads_full_parent_block(Path(tmp))
    with tempfile.TemporaryDirectory() as tmp:
        test_package_reuses_contract_and_appends_turns(Path(tmp))
    with tempfile.TemporaryDirectory() as tmp:
        test_package_state_recovers_audit_and_materials(Path(tmp))
    with tempfile.TemporaryDirectory() as tmp:
        test_package_cannot_cross_conversations(Path(tmp))
    with tempfile.TemporaryDirectory() as tmp:
        test_experience_recall_uses_confirmed_functional_scope(Path(tmp))
    with tempfile.TemporaryDirectory() as tmp:
        test_package_rejects_parallel_turns(Path(tmp))
    with tempfile.TemporaryDirectory() as tmp:
        test_one_cli_thread_survives_package_switches(Path(tmp))
    with tempfile.TemporaryDirectory() as tmp:
        test_recent_packages_keep_last_five_in_window(Path(tmp))
    with tempfile.TemporaryDirectory() as tmp:
        test_recent_package_window_keeps_repeated_package_old_entry(Path(tmp))
    with tempfile.TemporaryDirectory() as tmp:
        test_acquire_cli_thread_prefers_package_history(Path(tmp))
    with tempfile.TemporaryDirectory() as tmp:
        test_multiple_provider_instances_and_package_binding(Path(tmp))
    test_codex_resume_uses_stdin_without_add_dir()
    test_supervisor_compact_dispatch_schema()
    print("test_stable_task_packages: ALL PASS")


if __name__ == "__main__":
    main()
