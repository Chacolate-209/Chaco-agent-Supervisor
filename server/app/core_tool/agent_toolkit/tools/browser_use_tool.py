from __future__ import annotations

import json
import logging
from typing import Any, Dict, Optional

from server.app.core_tool.agent_toolkit.common.types import Tool
from server.app.core_tool.agent_toolkit.tools.base import ToolBase

logger = logging.getLogger(__name__)


class BrowserUseTool(ToolBase):
    """agent_toolkit tool that exposes browser automation via browser_use."""

    SERVER = "browser_use"
    TOOL_NAME = "run"

    def __init__(self, config: Any) -> None:
        super().__init__(config)

    @classmethod
    def tool_key(cls) -> str:
        return f"{cls.SERVER}---{cls.TOOL_NAME}"

    async def connect(self) -> None:
        return None

    async def _get_tools_inner(self) -> Dict[str, Any]:
        return {
            self.SERVER: [
                Tool(
                    tool_name=self.TOOL_NAME,
                    description=(
                        "执行真实浏览器多步交互任务。"
                        "优先用于：登录、点击、表单填写、需要 JS 渲染或会话状态的网页流程。\n"
                        "不要用于：普通网页搜索、直接下载、或已可由 site_scoped_search / downloader 等专用工具完成的任务。\n"
                        "参数说明:\n"
                        "- instruction (必填): 要执行的浏览器任务描述\n"
                        "- start_url (可选): 起始网址，如果已知目标站点可直接提供\n"
                        "- task_type (可选): search/login/extract_product/fill_form/custom，默认 custom\n"
                        "- max_steps (可选): 最大操作步数，默认 20\n"
                        "- headless (可选): 是否无头模式，默认 false（可见浏览器）"
                    ),
                    parameters={
                        "type": "object",
                        "properties": {
                            "instruction": {
                                "type": "string",
                                "description": "浏览器任务描述，如'在淘宝搜索iPhone 16价格'",
                            },
                            "start_url": {
                                "type": "string",
                                "description": "起始网址（可选）",
                            },
                            "task_type": {
                                "type": "string",
                                "enum": ["search", "login", "extract_product", "fill_form", "custom"],
                                "description": "任务类型，默认 custom",
                            },
                            "max_steps": {
                                "type": "integer",
                                "description": "最大操作步数，默认 20",
                            },
                            "headless": {
                                "type": "boolean",
                                "description": "是否无头模式，默认 false",
                            },
                        },
                        "required": ["instruction"],
                        "additionalProperties": False,
                    },
                )
            ]
        }

    async def call_tool(self, server_name: str, *, tool_name: str, tool_args: dict) -> str:
        if tool_name != self.TOOL_NAME:
            return f"Unknown browser_use tool: {tool_name}"

        instruction = str(tool_args.get("instruction") or "").strip()
        if not instruction:
            return json.dumps({"success": False, "message": "instruction is required"}, ensure_ascii=False)

        try:
            from server.app.extend_util.browser.browser_agent import BrowserUseAgent
            from server.app.extend_util.browser.task_router import task_router
            from server.app.extend_util.browser.site_memory import site_memory

            # 通过 task_router 解析意图 + 注入站点记忆
            routed = task_router.route(instruction, {
                "start_url": tool_args.get("start_url"),
            })
            enhanced_instruction = routed.get("instruction") or instruction
            start_url = routed.get("start_url") or str(tool_args.get("start_url") or "").strip()
            task_type = str(tool_args.get("task_type") or routed.get("task_type") or "custom").strip()

            task = {
                "task": enhanced_instruction,
                "headless": tool_args.get("headless", False),
                "max_steps": int(tool_args.get("max_steps") or 20),
                "browser_type": "chromium",
                "operation": task_type,
            }
            if start_url:
                task["task"] = (
                    f"先打开这个精确网址:\n{start_url}\n\n"
                    f"然后执行任务:\n{enhanced_instruction}"
                )

            agent = BrowserUseAgent()
            result = await agent.arun(task, data_manager=None, data_lock=None)

            success = str(result.get("status") or "").lower() == "success"
            inner = result.get("result") or {}
            content = ""
            urls: list = []
            if isinstance(inner, dict):
                content = str(inner.get("content") or inner.get("result") or "").strip()
                urls = inner.get("urls") or []

            # 回写站点记忆
            visit_url = start_url
            if not visit_url and urls:
                visit_url = urls[0]
            if visit_url:
                try:
                    site_memory.record_visit(
                        visit_url,
                        task=instruction,
                        result="success" if success else "failed",
                        key_finding=content[:500] if success else "",
                    )
                except Exception:
                    logger.debug("site_memory record_visit failed", exc_info=True)

            output = {
                "success": success,
                "content": content,
                "urls": urls,
                "steps": inner.get("steps") if isinstance(inner, dict) else 0,
                "memory_hit": routed.get("memory_hit", False),
            }
            return json.dumps(output, ensure_ascii=False, default=str)

        except Exception as e:
            logger.exception("browser_use tool call failed")
            return json.dumps({"success": False, "message": f"browser_use failed: {e}"}, ensure_ascii=False)
