from __future__ import annotations

import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.agent_toolkit.api import _normalize_toolkit_query


def test_workspace_handoff_structure() -> None:
    text = _normalize_toolkit_query(
        "基于已收集资料整理周报并写入 workspace/report.md",
        goal="输出一份可以继续修改的 markdown 草稿",
        context_text="Files:\n- sales_notes.md\n- team_summary.txt",
    )
    assert text.startswith("Workspace execution brief:"), text
    assert "Task goal: 基于已收集资料整理周报并写入 workspace/report.md" in text, text
    assert "Supervisor intent: 输出一份可以继续修改的 markdown 草稿" in text, text
    assert "Execution contract:" in text, text
    assert "Task context:" in text, text
    assert "sales_notes.md" in text, text


def test_workspace_handoff_without_optional_parts() -> None:
    text = _normalize_toolkit_query("把会议纪要整理成对外通知初稿")
    assert text.startswith("Workspace execution brief:"), text
    assert "Task goal: 把会议纪要整理成对外通知初稿" in text, text
    assert "Execution contract:" in text, text


def main() -> None:
    test_workspace_handoff_structure()
    test_workspace_handoff_without_optional_parts()
    print("toolkit prompt standardization tests passed")


if __name__ == "__main__":
    main()
