#!/usr/bin/env python3
"""Smoke tests for workbench function packages + dynamic tool registration."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def main() -> None:
    from server.app.core_tool.function_packages.store import function_package_store
    from server.app.core_tool.function_packages.loader import load_function_package
    from server.app.core_tool.function_packages.dynamic_tools import build_function_package_tools

    packages = function_package_store.list_packages()
    assert any(item.get("id") == "demo-echo" for item in packages), packages

    loaded = load_function_package("demo-echo")
    assert "function_package---demo-echo__echo" in loaded.get("tool_keys"), loaded

    tools = build_function_package_tools(SimpleNamespace(output_dir="."), "demo-echo")
    assert tools is not None
    assert "function_package---demo-echo__echo" in tools.tool_keys

    import asyncio

    async def _call():
        result = await tools.call_tool(
            "function_package",
            tool_name="demo-echo__echo",
            tool_args={"text": "hi"},
        )
        return result

    out = asyncio.run(_call())
    assert "demo-echo" in out and "hi" in out, out

    from server.app.core_tool.agent_workbench import agent_workbench_service

    listed = agent_workbench_service.list_function_packages()
    assert any(item.get("id") == "demo-echo" for item in listed), listed
    preview = agent_workbench_service.preview_function_package_tools("demo-echo")
    assert preview.get("tool_keys"), preview

    print("test_function_packages: ALL PASS")


if __name__ == "__main__":
    main()
