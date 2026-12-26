#!/usr/bin/env python3
"""CLI install detect, self-reported session id, and native history parse."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.delegate_agent.adapters.common import inject_add_dir
from server.app.core_tool.delegate_agent.cli_install import DEFAULT_CLI_PROVIDERS, ensure_default_providers
from server.app.core_tool.delegate_agent.history.claude import fetch_messages as fetch_claude
from server.app.core_tool.delegate_agent.history.codex import fetch_messages as fetch_codex
from server.app.core_tool.delegate_agent.history.deepseek_harness import fetch_messages as fetch_deepseek_harness
from server.app.core_tool.delegate_agent.native_session import (
    NATIVE_SESSION_FILENAME,
    capture_native_session_id,
    handshake_prompt_section,
    read_self_reported_session,
    thread_native_session_path,
)


def test_ensure_default_providers() -> None:
    out = ensure_default_providers({"codex": {"enabled": False}}, defaults={"codex": {"timeoutSec": 1}, "claude": {"timeoutSec": 2}, "opencode": {"timeoutSec": 3}})
    for name in DEFAULT_CLI_PROVIDERS:
        assert name in out, name
    assert out["codex"]["enabled"] is False
    assert out["claude"]["timeoutSec"] == 2


def test_handshake_is_prompt_text_not_skill() -> None:
    text = handshake_prompt_section(
        provider="codex",
        thread_dir="/tmp/thread",
        workspace_dir="/tmp/ws",
        already_bound=False,
    )
    assert "native_session.json" in text
    assert ".chaco" in text
    assert "native_session.json" in text
    assert "SKILL.md" not in text
    assert "Native session handshake" in text


def test_self_report_beats_mtime(tmp_path: Path) -> None:
    thread_dir = tmp_path / "thread"
    workspace_dir = tmp_path / "ws"
    thread_dir.mkdir()
    workspace_dir.mkdir()
    payload = {
        "provider": "codex",
        "native_session_id": "11111111-1111-1111-1111-111111111111",
        "reported_at": "2026-08-27T00:00:00Z",
    }
    (thread_dir / NATIVE_SESSION_FILENAME).write_text(json.dumps(payload), encoding="utf-8")
    reported = read_self_reported_session(thread_dir=thread_dir, workspace_dir=workspace_dir)
    assert reported["native_session_id"] == payload["native_session_id"]
    captured = capture_native_session_id(
        existing_id="",
        thread_dir=thread_dir,
        workspace_dir=workspace_dir,
        stdout="session_id: 22222222-2222-2222-2222-222222222222",
        mtime_fallback=lambda: "33333333-3333-3333-3333-333333333333",
    )
    assert captured["native_session_id"] == payload["native_session_id"]
    assert captured["source"] == "cli_self_report"
    assert thread_native_session_path(thread_dir).name == "native_session.json"


def test_stdout_then_mtime_fallback() -> None:
    captured = capture_native_session_id(
        existing_id="",
        stdout="done session_id=44444444-4444-4444-4444-444444444444",
        mtime_fallback=lambda: "55555555-5555-5555-5555-555555555555",
    )
    assert captured["native_session_id"].startswith("44444444")
    assert captured["source"] == "stdout"
    captured = capture_native_session_id(
        existing_id="",
        stdout="no id here",
        mtime_fallback=lambda: "55555555-5555-5555-5555-555555555555",
    )
    assert captured["native_session_id"].startswith("55555555")
    assert captured["source"] == "filesystem"


def test_inject_add_dir() -> None:
    args = ["codex", "exec", "--sandbox", "workspace-write", "--add-dir", "/ws", "PROMPT"]
    out = inject_add_dir(args, "/thread")
    assert "--add-dir" in out and "/thread" in out
    again = inject_add_dir(out, "/thread")
    assert again.count("/thread") == 1


def test_codex_history_parse(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "sessions" / "2026" / "08" / "27"
    root.mkdir(parents=True)
    sid = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
    path = root / f"rollout-{sid}.jsonl"
    rows = [
        {"type": "event_msg", "timestamp": "2026-08-27T01:00:00Z", "payload": {"type": "user_message", "message": "hello from user"}},
        {"type": "event_msg", "timestamp": "2026-08-27T01:00:00.500Z", "payload": {"type": "agent_reasoning", "message": "private chain of thought"}},
        {"type": "event_msg", "timestamp": "2026-08-27T01:00:00.750Z", "payload": {"type": "agent_reasoning_delta", "message": "private delta"}},
        {"type": "event_msg", "timestamp": "2026-08-27T01:00:01Z", "payload": {"type": "agent_message", "message": "hello from agent"}},
    ]
    path.write_text("\n".join(json.dumps(item) for item in rows) + "\n", encoding="utf-8")
    from server.app.core_tool.delegate_agent.history import codex as codex_hist

    monkeypatch.setattr(codex_hist, "codex_session_roots", lambda: [tmp_path / "sessions"])
    result = fetch_codex(session_id=sid, limit=20)
    texts = [item["text"] for item in result["messages"]]
    assert texts == ["hello from user", "hello from agent"], texts


def test_claude_history_parse(tmp_path: Path, monkeypatch) -> None:
    project = tmp_path / "projects" / "demo"
    project.mkdir(parents=True)
    sid = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
    path = project / f"{sid}.jsonl"
    rows = [
        {"type": "user", "timestamp": "2026-08-27T02:00:00Z", "message": {"role": "user", "content": [{"type": "text", "text": "review this"}]}},
        {"type": "assistant", "timestamp": "2026-08-27T02:00:02Z", "message": {"role": "assistant", "content": [{"type": "text", "text": "looks fine"}]}},
    ]
    path.write_text("\n".join(json.dumps(item) for item in rows) + "\n", encoding="utf-8")
    from server.app.core_tool.delegate_agent.history import claude as claude_hist

    monkeypatch.setattr(claude_hist, "claude_session_roots", lambda: [tmp_path / "projects"])
    result = fetch_claude(session_id=sid, limit=20)
    texts = [item["text"] for item in result["messages"]]
    assert "review this" in texts
    assert "looks fine" in texts


def test_deepseek_harness_history_parse(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "sessions" / "--demo--" / "encoded-session"
    root.mkdir(parents=True)
    sid = "dsh-history-session"
    path = root / "session.v3.jsonl"
    rows = [
        {"type": "session", "version": 3, "id": sid, "createdAt": "2026-10-17T01:00:00Z", "cwd": "C:/demo"},
        {"type": "session/title", "data": {"title": "Harness history test"}},
        {"type": "user/message", "id": "u1", "time": "2026-10-17T01:00:01Z", "data": {"role": "user", "content": [{"type": "text", "text": "inspect this repo"}]}},
        {"type": "assistant/message", "id": "a1", "time": "2026-10-17T01:00:02Z", "data": {"message": {"role": "assistant", "content": [{"type": "text", "text": "inspection complete"}]}}},
    ]
    path.write_text("\n".join(json.dumps(item) for item in rows) + "\n", encoding="utf-8")
    from server.app.core_tool.delegate_agent.history import deepseek_harness as dsh_hist

    monkeypatch.setattr(dsh_hist, "deepseek_harness_session_roots", lambda: [tmp_path / "sessions"])
    result = fetch_deepseek_harness(session_id=sid, limit=20)
    texts = [item["text"] for item in result["messages"]]
    assert texts == ["inspect this repo", "inspection complete"], texts
    assert result["sessions"][0]["title"] == "Harness history test"


def main() -> None:
    test_ensure_default_providers()
    test_handshake_is_prompt_text_not_skill()
    test_stdout_then_mtime_fallback()
    test_inject_add_dir()
    with tempfile.TemporaryDirectory() as tmp:
        test_self_report_beats_mtime(Path(tmp))

    class _Patch:
        def __init__(self):
            self._restores = []

        def setattr(self, obj, name, value):
            old = getattr(obj, name)
            self._restores.append((obj, name, old))
            setattr(obj, name, value)

        def undo(self):
            for obj, name, old in reversed(self._restores):
                setattr(obj, name, old)

    with tempfile.TemporaryDirectory() as tmp:
        patch = _Patch()
        try:
            test_codex_history_parse(Path(tmp), patch)
        finally:
            patch.undo()
    with tempfile.TemporaryDirectory() as tmp:
        patch = _Patch()
        try:
            test_claude_history_parse(Path(tmp), patch)
        finally:
            patch.undo()
    with tempfile.TemporaryDirectory() as tmp:
        patch = _Patch()
        try:
            test_deepseek_harness_history_parse(Path(tmp), patch)
        finally:
            patch.undo()
    print("test_cli_native_session_and_history: ALL PASS")


if __name__ == "__main__":
    main()
