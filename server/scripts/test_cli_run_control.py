from __future__ import annotations

import sys
import tempfile
import threading
import time
from pathlib import Path

from server.app.core_tool.delegate_agent.adapters.common import run_cli
from server.app.core_tool.delegate_agent.cli_events import cli_run_event_store
from server.app.core_tool.delegate_agent.consultation import _consultation_config
from server.app.core_tool.delegate_agent.result_capsule import attach_result_capsule
from server.app.core_tool.delegate_agent.run_controller import cli_run_controller


def test_persistent_state_and_instruction() -> None:
    with tempfile.TemporaryDirectory(prefix="chaco-cli-control-") as raw:
        old_root = cli_run_controller.root
        cli_run_controller.root = Path(raw)
        try:
            state = cli_run_controller.create(
                "control-state",
                scope="intact_delegate",
                provider="codex",
                metadata={"conversation_id": "c1", "prompt": "must not persist"},
            )
            assert state["status"] == "queued"
            assert "prompt" not in state["metadata"]
            cli_run_controller.start_attempt("control-state")
            queued = cli_run_controller.queue_instruction("control-state", "只补做验证")
            assert queued["pending_instruction"]["text"] == "只补做验证"
            assert cli_run_controller.take_instruction("control-state")["text"] == "只补做验证"
            assert not cli_run_controller.take_instruction("control-state")
            cli_run_controller.update("control-state", status="completed")
            assert cli_run_controller.get("control-state")["finished_at"]
            cli_run_controller.create("orphaned", scope="test", provider="codex")
            cli_run_controller.start_attempt("orphaned")
            assert cli_run_controller.recover_orphaned_runs() == 1
            orphaned = cli_run_controller.get("orphaned")
            assert orphaned["status"] == "failed"
            assert orphaned["failure_code"] == "server_restarted"
        finally:
            cli_run_controller.root = old_root


def test_live_process_cancellation() -> None:
    with tempfile.TemporaryDirectory(prefix="chaco-cli-cancel-") as raw:
        old_root = cli_run_controller.root
        cli_run_controller.root = Path(raw)
        run_id = "control-cancel"
        cli_run_controller.create(run_id, scope="test", provider="python")
        result = {}

        def invoke() -> None:
            with cli_run_controller.bind(run_id):
                result.update(
                    run_cli(
                        command_args=[
                            sys.executable,
                            "-c",
                            "import time; print('started', flush=True); time.sleep(30)",
                        ],
                        timeout_sec=40,
                        workdir=raw,
                    )
                )

        try:
            thread = threading.Thread(target=invoke, daemon=True)
            thread.start()
            deadline = time.time() + 8
            while time.time() < deadline:
                if cli_run_controller.get(run_id).get("pid"):
                    break
                time.sleep(0.05)
            assert cli_run_controller.get(run_id).get("pid")
            cli_run_controller.request_cancel(run_id, reason="test")
            thread.join(timeout=10)
            assert not thread.is_alive()
            assert result.get("returncode") == -4 or result.get("cancelled") is True
        finally:
            cli_run_controller.root = old_root


def test_result_capsule_is_bounded() -> None:
    result = attach_result_capsule(
        {
            "success": True,
            "message": "完成了资料整理与验证",
            "result": {
                "file_names": ["report.md", "chart.png"],
                "report": {
                    "completion_status": "completed",
                    "task_summary": "已完成报告",
                    "commands_and_validation": ["pytest: pass"],
                },
                "stdout": "x" * 100_000,
            },
        },
        run_id="capsule-run",
    )
    capsule = result["result"]["result_capsule"]
    assert capsule["summary"] == "已完成报告"
    assert capsule["artifacts"] == ["report.md", "chart.png"]
    assert capsule["verification"] == ["pytest: pass"]
    assert "stdout" not in capsule


def test_normalized_lifecycle_events() -> None:
    with tempfile.TemporaryDirectory(prefix="chaco-cli-events-") as raw:
        old_root = cli_run_event_store.root
        cli_run_event_store.root = Path(raw)
        try:
            cli_run_event_store.start("event-run", scope="test", provider="codex")
            cli_run_event_store.sink("event-run")("stdout", "hello\n")
            cli_run_event_store.lifecycle(
                "event-run",
                "question_required",
                text="question",
                status="continuing",
            )
            rows = cli_run_event_store.read("event-run")
            assert any(row.get("normalized_type") == "text" for row in rows)
            assert any(row.get("normalized_type") == "question_required" for row in rows)
        finally:
            cli_run_event_store.root = old_root


def test_consultation_stays_read_only_on_resume() -> None:
    codex = _consultation_config("codex", {"sessionStrategy": "native_resume"})
    claude = _consultation_config("claude", {"sessionStrategy": "native_resume"})
    dsh = _consultation_config("deepseek_harness", {"sessionStrategy": "native_resume"})
    assert codex["ephemeralSession"] is False
    assert "--ephemeral" not in codex["commandTemplate"]
    assert "--sandbox read-only" in codex["commandTemplate"]
    # A resumed turn must not lose the read-only sandbox or the git-repo bypass.
    resume = codex["resumeCommandTemplate"]
    assert resume.startswith("codex exec --skip-git-repo-check")
    assert "--sandbox read-only" in resume
    assert claude["ephemeralSession"] is False
    assert "--no-session-persistence" not in claude["commandTemplate"]
    assert "--restricted" in claude["resumeCommandTemplate"]
    assert dsh["permissionMode"] == "read-only"


if __name__ == "__main__":
    test_persistent_state_and_instruction()
    test_live_process_cancellation()
    test_result_capsule_is_bounded()
    test_normalized_lifecycle_events()
    test_consultation_stays_read_only_on_resume()
    print("cli run control tests passed")

