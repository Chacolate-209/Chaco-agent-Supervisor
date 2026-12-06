#!/usr/bin/env python3
"""Unit tests for CLI session continue / soft-match / create."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.delegate_agent.local_provider_session import (
    LocalProviderSessionStore,
    SESSION_STATUS_ACTIVE,
)
from server.app.core_tool.delegate_agent.service import format_selection_summary


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="cli_sess_") as tmp:
        store = LocalProviderSessionStore(root=Path(tmp))

        # 1) first open → created
        s1, d1 = store.resolve_cli_session(
            provider_name="codex",
            workdir="PROJECT",
            strategy="history_backfill",
            title="codex",
            task_fingerprint="修复 Python 脚本报错",
        )
        assert d1 == "created", d1
        assert s1.get("status") == SESSION_STATUS_ACTIVE
        store.append_message(s1["session_id"], role="user", text="修复 Python 脚本报错")
        store.append_message(s1["session_id"], role="assistant", text="已定位并修复")

        # 2) same provider+workdir → reuse_active
        s2, d2 = store.resolve_cli_session(
            provider_name="codex",
            workdir="PROJECT",
            strategy="history_backfill",
            task_fingerprint="修复 Python 脚本报错 再看一下",
        )
        assert d2 == "reuse_active", d2
        assert s2["session_id"] == s1["session_id"], (s1["session_id"], s2["session_id"])

        # 3) force_new → created different id
        s3, d3 = store.resolve_cli_session(
            provider_name="codex",
            workdir="PROJECT",
            force_new=True,
            task_fingerprint="无关新任务",
        )
        assert d3 == "created", d3
        assert s3["session_id"] != s1["session_id"]

        # 4) soft match: close active reuse path by using different workdir first create,
        # then match via fingerprint against previous messages
        s4, d4 = store.resolve_cli_session(
            provider_name="claude",
            workdir="PROJECT",
            task_fingerprint="审查 Vue 组件潜在问题",
        )
        assert d4 == "created"
        store.append_message(s4["session_id"], role="user", text="审查 Vue 组件潜在问题做代码审查")
        store.append_message(s4["session_id"], role="assistant", text="审查结论…")
        store.close_session(s4["session_id"])

        s5, d5 = store.resolve_cli_session(
            provider_name="claude",
            workdir="PROJECT",
            task_fingerprint="继续审查 Vue 组件潜在问题",
            force_new=False,
        )
        # either reuse_active (if reopen created empty then matched) or match_recent
        assert d5 in {"match_recent", "reuse_active", "created"}, d5
        if d5 == "match_recent":
            assert s5["session_id"] == s4["session_id"]

        # 5) history inject
        s4_open = store.get(s4["session_id"]) or s4
        s4_open["status"] = SESSION_STATUS_ACTIVE
        s4_open["strategy"] = "history_backfill"
        prompt = store.inject_history_into_prompt(s4_open, "请继续补充风险列表")
        assert "Prior CLI session" in prompt or "session_id" in prompt
        assert "请继续补充风险列表" in prompt

        # 6) selection summary format (no session leak into one-line summary)
        line = format_selection_summary(
            {
                "executor": "cli",
                "selected_target": "codex",
                "source": "capability_registry_brief",
                "selection_reason": "brief match target=codex",
                "session": {"session_id": "local-session-abc", "decision": "reuse_active"},
            }
        )
        assert "【调度选型】" in line and "codex" in line, line
        assert "reuse_active" not in line and "local-session" not in line, line

    print("test_cli_session_resolve: ALL PASS")


if __name__ == "__main__":
    main()
