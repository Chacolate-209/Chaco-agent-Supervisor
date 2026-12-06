#!/usr/bin/env python3
"""Smoke: external search rejects overbroad roots; allows concrete folders."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server.app.core_tool.agent_toolkit.tools.file_tools import FileTools  # noqa: E402


def _payload(raw: str) -> dict:
    return json.loads(raw)


def main() -> int:
    cfg = SimpleNamespace(file_runtime=None, allowed_read_paths=None, allowed_write_paths=None)
    tools = FileTools.__new__(FileTools)
    FileTools.__init__(tools, cfg)
    ws = Path(tempfile.mkdtemp(prefix="chaco_ws_"))
    tools.output_dir = str(ws)
    scope = tools._scope()

    ext = Path(tempfile.mkdtemp(prefix="chaco_ext_"))
    (ext / "hello_demo.txt").write_text("keyword-alpha-findme\n", encoding="utf-8")

    blocked = [
        ("search_file_name", lambda: tools._search_file_name(scope, file="x", parent_path="/")),
        ("search_file_name", lambda: tools._search_file_name(scope, file="x", parent_path="/home")),
        ("search_file_name", lambda: tools._search_file_name(scope, file="x", parent_path="/home/alice")),
        (
            "search_file_content",
            lambda: tools._search_file_content(
                scope, content="x", parent_path="/Users/bob", file_pattern="*", context_lines=0
            ),
        ),
        ("list_files", lambda: tools._list_files(scope, base_path="/root", glob_pattern="*")),
    ]
    for kind, call in blocked:
        data = _payload(call())
        assert data.get("ok") is False, kind
        assert data.get("error_code") == "parent_path_too_broad", (kind, data)

    allowed = [
        tools._search_file_name(scope, file="hello_demo", parent_path=str(ext)),
        tools._search_file_content(
            scope, content="keyword-alpha", parent_path=str(ext), file_pattern="*", context_lines=0
        ),
        tools._list_files(scope, base_path=str(ext), glob_pattern="*"),
    ]
    for raw in allowed:
        data = _payload(raw)
        assert data.get("ok") is True, data
        assert data.get("status") == "success", data

    # workspace-relative still allowed
    (ws / "in_ws.txt").write_text("inside", encoding="utf-8")
    data = _payload(tools._search_file_name(scope, file="in_ws", parent_path="."))
    assert data.get("ok") is True and data.get("status") == "success", data

    print("PASS test_file_search_root_guard")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
