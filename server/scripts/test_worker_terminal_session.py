"""Worker TUI workspace and delayed native-session discovery checks."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
WORKER_PROJECT = ROOT / "chaco_worker"
for value in (str(WORKER_PROJECT), str(ROOT)):
    if value not in sys.path:
        sys.path.insert(0, value)

from chaco_worker import terminal_session  # noqa: E402


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="worker-terminal-session-") as tmp:
        root = Path(tmp) / "workspace"
        folder = terminal_session._cli_workspace(root, "codex")
        folder.mkdir(parents=True)
        terminal_session._ensure_cli_workspace_rules(folder, "codex")
        assert folder == root.resolve() / "sessions" / "codex"
        assert (folder / "AGENTS.md").is_file()
        rules = (folder / "CLAUDE.md").read_text(encoding="utf-8")
        assert "Other CLIs keep their files" in rules
        assert "do not" in rules and "modify" in rules

        session = terminal_session.TerminalSession(
            terminal_id="wpty-test",
            folder=str(folder),
            cli_id="codex",
            binary="codex",
            process=None,
            cwd=str(folder),
            registry_root=str(root),
        )
        manager = terminal_session.TerminalManager()
        with (
            patch.object(terminal_session, "_detect_cli_session", side_effect=["", "session-late"]),
            patch.object(terminal_session.time, "sleep", return_value=None),
        ):
            manager._capture_session_id(session)
        saved = terminal_session._load_cli_sessions(root)
        assert saved["codex"]["session_id"] == "session-late", saved
        assert session.native_session_id == "session-late"
        assert session.capture_active is False

        remembered = manager.resolve("codex", str(root))
        assert remembered is not None and Path(remembered.folder) == folder
        opencode_folder = root / "sessions" / "opencode"
        opencode_folder.mkdir(parents=True)
        history = manager.list_history(str(root))
        by_cli = {item["cli_id"]: item for item in history}
        assert by_cli["codex"]["folder"] == str(folder)
        assert by_cli["opencode"]["session_id"] == ""
        assert Path(by_cli["opencode"]["folder"]) == opencode_folder.resolve()
        print("WORKER_TERMINAL_SESSION_OK", by_cli["codex"]["session_id"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
