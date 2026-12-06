#!/usr/bin/env python3
"""Verify P0-P3 cleanup: tool keys, workspace skills, agent_dispatch retire."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.agent_toolkit.api import list_tool_catalog  # noqa: E402
from server.app.core_tool.agent_workbench import agent_workbench_service  # noqa: E402
from server.app.core_tool.agent_workbench._defaults import WorkbenchDefaults  # noqa: E402
from server.app.core_tool.core.task_processor import TaskProcessor  # noqa: E402
from server.app.core_tool.delegate_agent.toolkit_runner import (  # noqa: E402
    build_toolkit_runtime_context,
)
from server.app.prompt import main_prompt  # noqa: E402


def check(results: list, name: str, cond: bool, detail: str = "") -> None:
    results.append((bool(cond), name, detail))
    print(("PASS" if cond else "FAIL"), "-", name, "|", detail)


def main() -> int:
    results: list = []

    # P0 defaults
    keys = list(WorkbenchDefaults.WORKBENCH_TOGGLEABLE_TOOL_KEYS)
    check(
        results,
        "P0 retired planning tools absent from defaults",
        not any(key.startswith(("todo_list---", "split_task---", "skill---")) for key in keys),
        str(keys),
    )

    rows = agent_workbench_service.list_toggleable_local_tools()
    row_keys = [str(r.get("key") or "") for r in rows]
    check(
        results,
        "P0 retired planning tools absent from catalog",
        not any(key.startswith(("todo_list---", "split_task---", "skill---")) for key in row_keys),
        str(row_keys),
    )

    ctx = build_toolkit_runtime_context(base_context={})
    allowed = list(ctx.get("allowed_tool_keys") or [])
    check(
        results,
        "P0 steward only receives explicitly enabled non-core tools",
        "site_scoped_search---run" not in allowed
        and "paper_search---run" not in allowed,
        [k for k in allowed if "site_" in k or "paper_" in k],
    )
    check(results, "P0 no legacy skill enable flag", "enable_skill_tools" not in ctx)

    # P1
    smw = (REPO_ROOT / "chat/src/components/SemanticMemoryWindow.vue").read_text(encoding="utf-8")
    script = smw.split("<script setup>")[1].split("</script>")[0]
    check(results, "P1 no getHomeSkills", "getHomeSkills" not in script)
    check(results, "P1 no selectedSkillIds", "selectedSkillIds" not in script)
    intact = (REPO_ROOT / "chat/src/views/IntactView.vue").read_text(encoding="utf-8")
    check(results, "P1 Intact importWorkspaceSkill kept", "importWorkspaceSkill" in intact)

    cap = (REPO_ROOT / "chat/src/views/agent/CapabilityManageView.vue").read_text(encoding="utf-8")
    check(
        results,
        "P2 UI copy mentions workspace import",
        "导入工作区" in cap,
    )
    check(
        results,
        "P2 create button renamed",
        "创建 Skill 包" in cap,
    )

    # P2 catalog
    catalog = asyncio.run(list_tool_catalog({}))
    skills = [
        t
        for t in (catalog.get("tools") or [])
        if str(t.get("management_mode") or "") == "skill" or str(t.get("type") or "") == "skill"
    ]
    check(
        results,
        "P2 legacy skill rows absent",
        not skills,
        f"count={len(skills)}",
    )
    check(
        results,
        "P2 catalog has no legacy skill protocol",
        "available_skill_ids" not in catalog and "skills_binding_deprecated" not in catalog,
    )

    # P3
    tp = TaskProcessor()
    check(results, "P3 no agent_dispatch tool", "agent_dispatch" not in tp.available_tools)
    check(results, "P3 has delegate_agent", "delegate_agent" in tp.available_tools)
    plan = tp._prepare_task_plan_for_execution(
        {"tool": "agent_dispatch", "query": "x"},
        "x",
        apply_guardrails=False,
    )
    rejected = tp._execute_task_plan(plan, "x")
    check(
        results,
        "P3 retired alias is rejected",
        rejected.get("success") is False and rejected.get("result", {}).get("tool") == "agent_dispatch",
        str(rejected),
    )
    check(
        results,
        "P3 main_prompt task_processing deprecated",
        "DEPRECATED" in str(main_prompt.task_processing_prompt),
    )
    mcp_doc = (REPO_ROOT / "server/app/views/mcp.py").read_text(encoding="utf-8")
    check(results, "P3 mcp view not registered note", "not registered" in mcp_doc.lower() or "未注册" in mcp_doc or "not registered" in mcp_doc)

    failed = [name for ok, name, _ in results if not ok]
    summary = {
        "passed": sum(1 for ok, _, _ in results if ok),
        "total": len(results),
        "failed": failed,
    }
    print("---")
    print(json.dumps(summary, ensure_ascii=False))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
