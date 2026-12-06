from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.file.file_agent.tools import file_text_reader


def main() -> None:
    state = {"installed": False}
    commands: list[list[str]] = []

    def module_exists(name: str) -> bool:
        return name != "easyocr" or state["installed"]

    def run(command: list[str], **_kwargs):
        commands.append(command)
        if "install" in command:
            assert "--user" in command
            assert file_text_reader._EASYOCR_REQUIREMENT in command
            state["installed"] = True
        return SimpleNamespace(returncode=0, stdout="ok", stderr="")

    with patch.object(file_text_reader, "_module_exists", side_effect=module_exists), patch.object(
        file_text_reader, "_activate_user_site_packages"
    ), patch.object(file_text_reader.subprocess, "run", side_effect=run):
        assert file_text_reader._ensure_easyocr_available()
        assert len(commands) == 2, commands
        assert file_text_reader._ensure_easyocr_available()
        assert len(commands) == 2, commands

    with patch.object(file_text_reader, "_module_exists", return_value=False), patch.object(
        file_text_reader, "_on_demand_ocr_download_enabled", return_value=False
    ):
        assert not file_text_reader._ensure_easyocr_available()

    print("on-demand OCR tests passed")


if __name__ == "__main__":
    main()
