from __future__ import annotations

import json
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from server.app.core_tool.delegate_agent.adapters import resumable_cli
from server.app.core_tool.delegate_agent.config import DEFAULT_CONFIG
from server.app.core_tool.delegate_agent.interactive_terminal import _DEFAULT_INTERACTIVE_COMMANDS
from server.app.core_tool.delegate_agent.history import resumable as resumable_history


def _jsonl(*events: dict) -> str:
    return "\n".join(json.dumps(event, ensure_ascii=False) for event in events) + "\n"


class ResumableCliProviderTests(unittest.TestCase):
    def _run(self, provider: str, stdout: str, *, session_lists=None):
        visible: list[str] = []

        def fake_run_cli(**kwargs):
            sink = kwargs.get("on_output")
            if sink:
                # Split in awkward places to exercise incremental JSONL decode.
                pivot = max(1, len(stdout) // 3)
                sink("stdout", stdout[:pivot])
                sink("stdout", stdout[pivot : pivot * 2])
                sink("stdout", stdout[pivot * 2 :])
            return {
                "success": True,
                "stdout": stdout,
                "stderr": "",
                "returncode": 0,
                "duration_ms": 10,
                "command_args": kwargs.get("command_args"),
                "message": "completed",
            }

        list_values = list(session_lists or [])

        def fake_lists(*args, **kwargs):
            return list_values.pop(0) if list_values else []

        cfg = dict(DEFAULT_CONFIG["providers"][provider])
        cfg["requiredEnv"] = []
        with patch.object(resumable_cli, "run_cli", side_effect=fake_run_cli), patch.object(
            resumable_cli, "_list_provider_sessions", side_effect=fake_lists
        ):
            result = resumable_cli.run_resumable_cli(
                provider,
                prompt="完成测试",
                provider_cfg=cfg,
                session_state={"thread_dir": "", "workspace_dir": ""},
                on_output=lambda channel, text: visible.append(text),
            )
        rendered = "".join(visible)
        self.assertNotIn('{"type"', rendered)
        self.assertNotIn('"session_id"', rendered)
        return result, rendered

    def test_qwen_tracks_named_session_field_and_renders_dialogue(self):
        session_id = "qwen-session-001"
        stdout = _jsonl(
            {"type": "system", "subtype": "session_start", "uuid": str(uuid.uuid4()), "session_id": session_id},
            {"type": "assistant", "session_id": session_id, "message": {"role": "assistant", "content": [{"type": "text", "text": "Qwen 完成"}]}},
            {"type": "result", "subtype": "success", "session_id": session_id, "result": "Qwen 完成"},
        )
        result, rendered = self._run("qwen", stdout)
        self.assertTrue(result["success"])
        self.assertEqual(result["result"]["session_id"], session_id)
        self.assertIn("Qwen 完成", rendered)

    def test_cursor_concatenates_assistant_chunks(self):
        session_id = str(uuid.uuid4())
        stdout = _jsonl(
            {"type": "system", "subtype": "init", "session_id": session_id},
            {"type": "assistant", "session_id": session_id, "message": {"role": "assistant", "content": [{"type": "text", "text": "第一"}]}},
            {"type": "assistant", "session_id": session_id, "message": {"role": "assistant", "content": [{"type": "text", "text": "第二"}]}},
            {"type": "result", "subtype": "success", "session_id": session_id, "result": "第一第二"},
        )
        result, rendered = self._run("cursor_agent", stdout)
        self.assertTrue(result["success"])
        self.assertEqual(result["result"]["session_id"], session_id)
        self.assertIn("第一第二", rendered)

    def test_copilot_preallocates_exact_session_id(self):
        stdout = _jsonl(
            {"type": "assistant.message", "data": {"role": "assistant", "content": "Copilot 完成"}},
        )
        result, rendered = self._run("github_copilot", stdout)
        self.assertTrue(result["success"])
        session_id = result["result"]["session_id"]
        uuid.UUID(session_id)
        args = result["result"]["command_args"]
        self.assertEqual(args[args.index("--session-id") + 1], session_id)
        self.assertIn("Copilot 完成", rendered)

    def test_kiro_uses_session_list_delta_when_stream_omits_id(self):
        stdout = _jsonl(
            {"type": "assistant_message", "data": {"role": "assistant", "content": "Kiro 完成"}},
        )
        result, rendered = self._run("kiro", stdout, session_lists=[[], ["kiro-session-001"]])
        self.assertTrue(result["success"])
        self.assertEqual(result["result"]["session_id"], "kiro-session-001")
        self.assertIn("Kiro 完成", rendered)

    def test_success_without_session_is_rejected(self):
        stdout = _jsonl({"type": "assistant", "message": {"role": "assistant", "content": "没有会话"}})
        result, _ = self._run("qwen", stdout)
        self.assertFalse(result["success"])
        self.assertEqual(result["result"]["status"], "session_binding_failed")

    def test_native_tui_commands_never_enable_machine_json(self):
        for provider in ("qwen", "github_copilot", "cursor_agent", "kiro"):
            command = _DEFAULT_INTERACTIVE_COMMANDS[provider]
            self.assertIn("{SESSION_ID}", command)
            self.assertNotIn("json", command.lower())
            configured = DEFAULT_CONFIG["providers"][provider]["interactiveCommandTemplate"]
            self.assertNotIn("json", configured.lower())

    def test_history_reader_ignores_unknown_protocol_objects(self):
        session_id = "history-session-001"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / f"{session_id}.jsonl"
            path.write_text(
                _jsonl(
                    {"type": "assistant", "session_id": session_id, "message": {"role": "assistant", "content": [{"type": "text", "text": "可读回答"}]}},
                    {"type": "assistant", "session_id": session_id, "message": {"role": "assistant", "content": {"opaque": {"raw": "json"}}}},
                    {"type": "tool_call", "session_id": session_id, "role": "assistant", "content": {"command": "secret"}},
                ),
                encoding="utf-8",
            )
            with patch.object(resumable_history, "_paths", return_value=[path]):
                result = resumable_history.fetch_messages(
                    provider="qwen",
                    session_id=session_id,
                    limit=20,
                )
        text = "\n".join(str(item.get("text") or "") for item in result["messages"])
        self.assertEqual(text, "可读回答")
        self.assertNotIn("opaque", text)


if __name__ == "__main__":
    unittest.main()
