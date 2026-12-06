"""Checks that the desktop-bundled DeepSeek Harness CLI is callable."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from unittest.mock import patch


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.delegate_agent import cli_install  # noqa: E402
from server.app.core_tool.delegate_agent.config import DEFAULT_CONFIG  # noqa: E402
from server.app.core_tool.delegate_agent.adapters import session_probe  # noqa: E402


def test_desktop_bundle_candidate() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        launcher = (
            home
            / "AppData"
            / "Local"
            / "Programs"
            / "DeepSeek Harness"
            / "resources"
            / "runtime"
            / "cli"
            / "bin"
            / "dsh.cmd"
        )
        launcher.parent.mkdir(parents=True)
        launcher.write_text("@echo off\n", encoding="utf-8")
        with (
            patch.object(session_probe.shutil, "which", return_value=None),
            patch.object(session_probe, "linux_and_windows_homes", return_value=[home]),
        ):
            candidates = session_probe.deepseek_harness_binary_candidates()
        assert candidates == [launcher], candidates


def test_install_detection_uses_desktop_bundle() -> None:
    launcher = Path(
        "C:/Users/test/AppData/Local/Programs/DeepSeek Harness/resources/runtime/cli/bin/dsh.cmd"
    )
    with (
        patch.object(cli_install.shutil, "which", return_value=None),
        patch.object(cli_install, "deepseek_harness_binary_candidates", return_value=[launcher]),
        patch.object(cli_install, "deepseek_harness_home_dirs", return_value=[]),
        patch.object(cli_install, "deepseek_harness_session_roots", return_value=[]),
    ):
        result = cli_install._detect_one("deepseek_harness")
    assert result["detected"] is True, result
    assert result["binary_available"] is True, result
    assert result["callable"] is True, result
    assert result["binary_path"] == str(launcher), result
    assert result["binary_source"] == "desktop_bundle", result


def test_headless_templates_match_bundled_cli() -> None:
    provider = DEFAULT_CONFIG["providers"]["deepseek_harness"]
    command = provider["commandTemplate"]
    resume = provider["resumeCommandTemplate"]
    assert command == "dsh --profile headless --json - {PROMPT_STDIN}", command
    assert resume == (
        "dsh --profile headless --json --session-id {SESSION_ID} - {PROMPT_STDIN}"
    ), resume
    assert "--permission-mode" not in command
    assert "--approval-policy" not in command
    # The bundled DeepSeek app currently exposes desktop/headless profiles,
    # not a standalone TUI that can be embedded in xterm.js.
    assert provider["interactiveCommandTemplate"] == ""


if __name__ == "__main__":
    test_desktop_bundle_candidate()
    test_install_detection_uses_desktop_bundle()
    test_headless_templates_match_bundled_cli()
    print("deepseek desktop CLI discovery checks passed")
