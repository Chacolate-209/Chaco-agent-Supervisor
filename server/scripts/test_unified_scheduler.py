"""Focused checks for the strict, non-keyword scheduler boundary."""

from __future__ import annotations

import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.delegate_agent.schedule import (  # noqa: E402
    normalize_requested_target,
    resolve_executor,
)


def _expect(condition: bool, detail: object) -> None:
    if not condition:
        raise AssertionError(detail)


def main() -> None:
    kind, meta = resolve_executor(
        task_text="任意任务内容不参与关键词路由",
        requested_target="auto",
    )
    _expect(kind == "cli" and meta.get("selected_target") == "", (kind, meta))

    kind, meta = resolve_executor(
        task_text="简单文件写入",
        requested_target="toolkit",
    )
    _expect(kind == "toolkit" and meta.get("selected_target") == "toolkit", (kind, meta))

    # Toolkit cannot produce Office artifacts; an explicit toolkit request for a
    # PPT/讲稿 package must fall through to CLI selection instead of failing.
    kind, meta = resolve_executor(
        task_text="制作项目介绍 PPT 和讲稿",
        requested_target="toolkit",
        task_package={
            "title": "英文项目介绍 PPT + 逐页讲稿 + 来源说明",
            "deliverables": ["英文项目介绍 .pptx", "逐页讲稿 .docx"],
            "requirements": ["生成可打开的幻灯片"],
        },
    )
    _expect(kind == "cli" and meta.get("source") == "toolkit_capability_guard", (kind, meta))

    # A genuine lightweight inventory (no Office deliverable) stays with toolkit.
    kind, meta = resolve_executor(
        task_text="盘点工作区文件",
        requested_target="toolkit",
        task_package={
            "title": "项目资料盘点",
            "functional_scope": "列出文件并记录内容",
            "deliverables": ["reports/materials_inventory.md"],
        },
    )
    _expect(kind == "toolkit" and meta.get("selected_target") == "toolkit", (kind, meta))

    # A broad scan is multi-step and must not be treated as one direct file op.
    kind, meta = resolve_executor(
        task_text="盘点工作区全部文件并递归扫描所有目录",
        requested_target="toolkit",
    )
    _expect(kind == "cli" and meta.get("source") == "toolkit_capability_guard", (kind, meta))

    kind, meta = resolve_executor(
        task_text="执行已指定智能体任务",
        requested_target="deepseek_harness",
    )
    _expect(kind == "cli" and meta.get("selected_target") == "deepseek_harness", (kind, meta))

    _expect(normalize_requested_target("dsh") == "deepseek_harness", "DSH alias must resolve canonically")
    _expect(normalize_requested_target("copilot") == "github_copilot", "Copilot alias must resolve canonically")
    _expect(normalize_requested_target("cursor-agent") == "cursor_agent", "Cursor alias must resolve canonically")
    print("test_unified_scheduler: ALL PASS")


if __name__ == "__main__":
    main()
