#!/usr/bin/env python3
"""Offline tests for toolkit handoff protocol (TaskIn + package + core tools + entry gate).

No live LLM / Milvus required.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def main() -> None:
    from server.app.core_tool.core.task_io import (
        CORE_TOOL_KEYS,
        TaskIn,
        apply_toolkit_handoff_normalize,
        build_task_in,
        ensure_task_package,
        get_core_tool_keys,
        is_core_tool_key,
        normalize_allowed_tool_keys,
        normalize_workspace_paths,
        resolve_caller_profile,
        task_in_runtime_context,
    )
    from server.app.core_tool.agent_toolkit.entry_gate import gate_toolkit_invocation
    from server.app.core_tool.agent_toolkit.tools.tool_manager import (
        get_core_resident_tool_keys,
        is_core_resident_tool_key,
    )

    # --- E1: empty keys → narrow file utility only ---
    core = get_core_tool_keys()
    assert core == list(CORE_TOOL_KEYS), core
    assert "file_system---search_warehouse" in core, core
    assert "file_system---copy_into_workspace" in core, core
    assert "file_system---move_into_workspace" in core, core
    assert "file_system---write_file" in core, core
    assert "file_system---append_file" in core, core
    assert "file_system---replace_text" in core, core
    assert "file_system---delete_path" in core, core
    assert "shell---execute_single" not in core, core
    empty_keys = normalize_allowed_tool_keys()
    assert empty_keys == core, empty_keys
    empty_keys2 = normalize_allowed_tool_keys()
    assert empty_keys2 == core, empty_keys2
    assert "py---run" not in empty_keys
    assert "cli---search" not in empty_keys
    print("E1 empty→core OK", empty_keys)

    # --- E2: Toolkit contract is fixed to resident file tools ---
    fixed_keys = normalize_allowed_tool_keys()
    assert "py---run" not in fixed_keys
    assert "file_system---read_file" in fixed_keys
    assert "file_system---search_warehouse" in fixed_keys
    print("E2 fixed core tools OK", fixed_keys)

    # --- core helpers ---
    assert is_core_tool_key("file_system---read_file")
    assert not is_core_tool_key("shell---execute_single")
    assert not is_core_tool_key("py---run")
    assert get_core_resident_tool_keys() == core
    assert is_core_resident_tool_key("file_system---list_files")
    assert not is_core_resident_tool_key("py---run")
    print("E2b core helpers OK")

    # --- E3: workspace defaults by profile ---
    wb = normalize_workspace_paths(caller_profile="workbench_role")
    assert wb["file_system_read_paths"] == ["*"], wb
    assert wb["file_system_write_paths"] == ["work", "results"], wb
    assert wb["file_system_normalize_workspace_prefix"] is True
    dft = normalize_workspace_paths(caller_profile="default")
    assert dft["file_system_read_paths"] == ["*"], dft
    assert dft["file_system_write_paths"] == ["."], dft
    sched = normalize_workspace_paths(caller_profile="scheduler_toolkit")
    assert sched["file_system_read_paths"] == ["."], sched
    # explicit paths preserved
    custom = normalize_workspace_paths(
        caller_profile="workbench_role",
        read_paths=["materials"],
        write_paths=["results"],
    )
    assert custom["file_system_read_paths"] == ["materials"]
    assert custom["file_system_write_paths"] == ["results"]
    print("E3 workspace defaults OK")

    # --- E4: gate fills package ---
    gated = gate_toolkit_invocation(
        task="列出 materials 并写说明到 results",
        context={"work_dir": "/tmp/wb_test", "caller_profile": "workbench_role"},
    )
    packet = gated["packet"]
    assert isinstance(packet, TaskIn)
    pkg = packet.meta.get("confirmed_task_package")
    assert isinstance(pkg, dict), packet.meta
    assert str(pkg.get("user_goal") or "").strip(), pkg
    assert gated["caller_profile"] == "workbench_role"
    assert packet.capability.allowed_tool_keys == core
    assert packet.constraints.file_system_read_paths == ["*"]
    assert packet.constraints.file_system_write_paths == ["work", "results"]
    assert gated["ctx"]["allowed_tool_keys"] == core
    assert gated["ctx"].get("enforce_non_core_tool_permissions") is True
    print("E4 gate package+core+paths OK", pkg.get("title"), packet.capability.allowed_tool_keys)

    # --- E5: TaskIn paths roundtrip into runtime ---
    packet2 = build_task_in(
        route="agent_workbench_act",
        query="写 results/a.md",
        goal="规范助手",
        block_consumption="none",
        capability={"allowed_tool_keys": ["py---run"]},
        constraints={
            "work_dir": "/tmp/ws",
            "file_system_read_paths": ["materials", "work"],
            "file_system_write_paths": ["results"],
            "file_system_normalize_workspace_prefix": True,
        },
        runtime_context={"caller_profile": "workbench_act", "mode": "workbench_act"},
        meta={},
    )
    packet2 = apply_toolkit_handoff_normalize(packet2)
    rt = task_in_runtime_context(packet2)
    assert "py---run" not in rt["allowed_tool_keys"]
    assert "file_system---read_file" in rt["allowed_tool_keys"]
    assert rt["file_system_read_paths"] == ["materials", "work"]
    assert rt["file_system_write_paths"] == ["results"]
    assert rt.get("confirmed_task_package")
    print("E5 runtime roundtrip OK", rt["allowed_tool_keys"])

    # --- E6: workbench-shaped TaskIn ---
    wb_in = build_task_in(
        route="agent_workbench_act",
        query="按规范写说明",
        goal="规范助手",
        block_consumption="none",
        capability={"allowed_tool_keys": ["file_system---*", "shell---execute_single", "py---run"]},
        constraints={
            "work_dir": "/tmp/role-ws",
            "file_system_read_paths": ["materials", "work", "results"],
            "file_system_write_paths": ["work", "results"],
            "file_system_normalize_workspace_prefix": True,
        },
        runtime_context={
            "caller_profile": "workbench_act",
            "mode": "workbench_act",
            "agent_id": "role-1",
            "system_prompt": "role prompt",
        },
        meta={"route": "agent_workbench_act"},
    )
    gated6 = gate_toolkit_invocation(task=wb_in.query, task_input=wb_in.to_dict(), context={})
    p6 = gated6["packet"]
    assert p6.route == "agent_workbench_act"
    assert p6.meta.get("confirmed_task_package")
    assert "py---run" not in p6.capability.allowed_tool_keys
    assert gated6["ctx"].get("system_prompt") == "role prompt" or p6.runtime_context.get("system_prompt") == "role prompt"
    print("E6 workbench TaskIn OK", p6.route, p6.capability.allowed_tool_keys)

    # --- ensure_task_package standalone ---
    pkg2 = ensure_task_package({}, query="hello", goal="g")
    assert pkg2.get("user_goal") == "hello"
    print("E4b ensure_task_package OK")

    # --- resolve profile ---
    assert resolve_caller_profile(caller_profile="workbench_role") == "workbench_role"
    assert resolve_caller_profile(caller_profile="scheduler_toolkit") == "scheduler_toolkit"
    print("E3b profile resolve OK")

    # --- scheduler-style empty keys via gate ---
    g_sched = gate_toolkit_invocation(
        task="搜索并汇总",
        context={"caller_profile": "scheduler_toolkit", "mode": "scheduler_toolkit"},
    )
    scheduler_keys = normalize_allowed_tool_keys(caller_profile="scheduler_toolkit")
    assert "file_system---search_warehouse" not in scheduler_keys
    assert g_sched["packet"].capability.allowed_tool_keys == scheduler_keys
    assert g_sched["packet"].constraints.file_system_read_paths == ["."]
    print("E7 scheduler materials-only keys OK")

    print("ALL_HANDOFF_TESTS_PASSED")


if __name__ == "__main__":
    main()
