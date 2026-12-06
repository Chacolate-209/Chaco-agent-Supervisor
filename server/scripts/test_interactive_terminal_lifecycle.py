"""Regression checks for native CLI terminal lifecycle handling."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.delegate_agent.interactive_terminal import (  # noqa: E402
    InteractiveTerminalManager,
    InteractiveTerminalSession,
)


class FakeProcess:
    pid = 43210

    def terminate(self, _force: bool = False) -> None:
        raise AssertionError("Windows process-tree termination should be used first")


def test_windows_close_terminates_the_whole_cli_tree() -> None:
    session = InteractiveTerminalSession(
        terminal_id="pty-test",
        conversation_id="conv-test",
        agent_slot_id="cli.codex",
        provider="codex",
        native_session_id="session-test",
        command=["codex", "resume", "session-test"],
        cwd=str(REPO_ROOT),
        process=FakeProcess(),
    )
    completed = SimpleNamespace(returncode=0, stdout="", stderr="")
    with patch(
        "server.app.core_tool.delegate_agent.interactive_terminal.subprocess.run",
        return_value=completed,
    ) as run:
        asyncio.run(InteractiveTerminalManager._terminate_process_tree(session))
    args = run.call_args.args[0]
    assert args == ["taskkill", "/PID", "43210", "/T", "/F"], args


if __name__ == "__main__":
    test_windows_close_terminates_the_whole_cli_tree()
    print("interactive terminal lifecycle checks passed")
