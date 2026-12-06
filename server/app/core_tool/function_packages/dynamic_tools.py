"""ToolBase provider that exposes one loaded function package as toolkit tools."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from server.app.core_tool.agent_toolkit.tools.base import ToolBase

from .loader import load_function_package


class FunctionPackageTools(ToolBase):
    SERVERS = ("function_package",)

    def __init__(self, config, *, package_id: str) -> None:
        super().__init__(config)
        self.package_id = str(package_id or "").strip()
        loaded = load_function_package(self.package_id)
        self._loaded = loaded
        self._handlers: Dict[str, Any] = {}
        self._tool_defs: List[Tool] = []
        for item in list(loaded.get("tools") or []):
            tool_name = str(item.get("tool_name") or item.get("name") or "").strip()
            if not tool_name:
                continue
            self._handlers[tool_name] = item.get("handler")
            self._tool_defs.append(
                {
                    "tool_name": tool_name,
                    "description": str(item.get("description") or tool_name),
                    "parameters": item.get("parameters") if isinstance(item.get("parameters"), dict) else {},
                }
            )

    @property
    def tool_keys(self) -> List[str]:
        return [
            f"function_package---{str(tool.get('tool_name') or '').strip()}"
            for tool in self._tool_defs
            if str(tool.get("tool_name") or "").strip()
        ]

    def get_prompt_section(self) -> Optional[str]:
        title = str((self._loaded.get("manifest") or {}).get("title") or self.package_id)
        names = ", ".join(str(tool.get("tool_name") or "") for tool in self._tool_defs) or "(none)"
        return (
            "## 功能包工具 (function_package)\n"
            f"- 当前绑定功能包：{title} (`{self.package_id}`)\n"
            f"- 可用工具：{names}\n"
            "- 这些工具来自功能包动态注册，仅对本轮 workbench run 有效。\n"
        ).strip()

    async def connect(self) -> None:
        return None

    async def _get_tools_inner(self) -> Dict[str, Any]:
        return {"function_package": [dict(item) for item in self._tool_defs]}

    async def call_tool(self, server_name: str, *, tool_name: str, tool_args: dict) -> str:
        del server_name
        handler = self._handlers.get(str(tool_name or "").strip())
        if not callable(handler):
            return json.dumps(
                {"ok": False, "error": f"unknown function package tool: {tool_name}"},
                ensure_ascii=False,
            )
        args = tool_args if isinstance(tool_args, dict) else {}
        try:
            result = handler(**args)
        except TypeError:
            # Some handlers expect a single payload dict.
            result = handler(args)
        except Exception as exc:
            return json.dumps(
                {"ok": False, "error": str(exc), "tool": tool_name, "package_id": self.package_id},
                ensure_ascii=False,
            )
        if isinstance(result, (dict, list)):
            return json.dumps(result, ensure_ascii=False)
        return str(result)


def build_function_package_tools(config: Any, package_id: str) -> Optional[FunctionPackageTools]:
    pid = str(package_id or "").strip()
    if not pid:
        return None
    return FunctionPackageTools(config, package_id=pid)
