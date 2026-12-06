"""Expose supported local coding CLIs as toolkit tools for workers."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

from server.app.core_tool.agent_toolkit.common.types import Tool
from server.app.core_tool.agent_toolkit.tools.base import ToolBase
from server.app.core_tool.agent_toolkit.tools.workspace_scope import WorkspaceScope
from server.app.core_tool.delegate_agent.adapters.session_probe import deepseek_harness_binary_candidates


def _truncate(text: str, limit: int = 16000) -> str:
    raw = str(text or "")
    if len(raw) <= limit:
        return raw
    return raw[:limit] + f"\n...[truncated {len(raw) - limit} chars]"


_CLI_BINARIES = {
    "codex": ("codex",),
    "claude": ("claude",),
    "opencode": ("opencode",),
    "deepseek_harness": ("dsh",),
}


def resolve_cli_binary(cli_id: str) -> str:
    normalized = str(cli_id or "").strip().lower()
    names = _CLI_BINARIES.get(normalized) or ()
    for name in names:
        path = shutil.which(name)
        if path:
            return path
    if normalized == "deepseek_harness":
        candidates = deepseek_harness_binary_candidates()
        if candidates:
            return str(candidates[0])
    return ""


class CodingCLITools(ToolBase):
    """Worker-oriented coding CLI runners used by remote device jobs."""

    SERVER = "coding_cli"

    PROMPT = """
## 本机编码 CLI 工具（coding_cli）

在需要深度编码/重构时，可调用本机已安装的 CLI（Codex / Claude / OpenCode / DeepSeek Harness）。
- 工作目录必须落在当前任务 work 目录内。
- 优先小步任务；把结果写回工作区文件，再继续用 file_system 检查。
- 不要假设存在远程管家聊天；CLI 只是本地子进程工具。
""".strip()

    def __init__(
        self,
        config,
        *,
        allowed_cli_ids: Optional[Sequence[str]] = None,
        default_timeout_sec: int = 900,
    ):
        super().__init__(config)
        allowed = [str(x).strip().lower() for x in (allowed_cli_ids or []) if str(x).strip()]
        if not allowed:
            allowed = [cid for cid in _CLI_BINARIES if resolve_cli_binary(cid)]
        self.allowed_cli_ids = [cid for cid in allowed if cid in _CLI_BINARIES and resolve_cli_binary(cid)]
        self.default_timeout_sec = max(30, int(default_timeout_sec or 900))

    async def connect(self) -> None:
        return None

    def is_read_only(self, tool_name: str) -> bool:
        return False

    def is_concurrency_safe(self, tool_name: str, tool_args: dict) -> bool:
        return False

    def get_prompt_section(self) -> Optional[str]:
        if not self.allowed_cli_ids:
            return None
        available = ", ".join(self.allowed_cli_ids)
        return f"{self.PROMPT}\n\n当前可用 CLI：{available}"

    def _scope(self) -> WorkspaceScope:
        return WorkspaceScope(str(getattr(self, "output_dir", "") or "."))

    async def _get_tools_inner(self) -> Dict[str, Any]:
        tools: List[Tool] = []
        for cli_id in self.allowed_cli_ids:
            tools.append(
                Tool(
                    tool_name=f"run_{cli_id}",
                    description=(
                        f"在任务工作区内调用本机 {cli_id} CLI。"
                        "传入 prompt（任务说明）与可选 work_dir（相对工作区）。"
                        "适合编码实现、修复、重构；结果以 stdout/stderr 摘要返回，"
                        "请同时检查工作区文件变更。"
                    ),
                    parameters={
                        "type": "object",
                        "properties": {
                            "prompt": {"type": "string"},
                            "work_dir": {"type": "string", "default": "."},
                            "extra_args": {
                                "type": "array",
                                "items": {"type": "string"},
                                "default": [],
                            },
                            "timeout_sec": {"type": "integer", "default": self.default_timeout_sec},
                        },
                        "required": ["prompt"],
                        "additionalProperties": False,
                    },
                )
            )
        return {self.SERVER: tools} if tools else {}

    async def call_tool(self, server_name: str, *, tool_name: str, tool_args: dict) -> str:
        _ = server_name
        name = str(tool_name or "").strip()
        arguments = tool_args if isinstance(tool_args, dict) else {}
        if not name.startswith("run_"):
            return json.dumps({"ok": False, "error": f"unknown tool: {name}"}, ensure_ascii=False)
        cli_id = name[len("run_") :].strip().lower()
        if cli_id not in self.allowed_cli_ids:
            return json.dumps({"ok": False, "error": f"cli not allowed: {cli_id}"}, ensure_ascii=False)

        binary = resolve_cli_binary(cli_id)
        if not binary:
            return json.dumps({"ok": False, "error": f"cli binary not found: {cli_id}"}, ensure_ascii=False)

        prompt = str(arguments.get("prompt") or "").strip()
        if not prompt:
            return json.dumps({"ok": False, "error": "prompt is required"}, ensure_ascii=False)

        scope = self._scope()
        work_rel = str(arguments.get("work_dir") or ".").strip() or "."
        try:
            work_abs = scope.resolve(work_rel, default_to_root=True)
        except Exception as exc:
            return json.dumps({"ok": False, "error": f"invalid work_dir: {exc}"}, ensure_ascii=False)
        work_path = Path(work_abs)
        if not work_path.exists():
            work_path.mkdir(parents=True, exist_ok=True)

        extra_args = arguments.get("extra_args") or []
        if not isinstance(extra_args, list):
            extra_args = []
        extra = [str(x) for x in extra_args if str(x).strip()]
        timeout_sec = int(arguments.get("timeout_sec") or self.default_timeout_sec)
        timeout_sec = max(30, min(timeout_sec, 3600))

        # Conservative argv shapes; users can pass extra_args for flags.
        if cli_id == "codex":
            cmd = [binary, "exec", "--skip-git-repo-check", *extra, prompt]
        elif cli_id == "claude":
            cmd = [binary, "-p", prompt, "--output-format", "text", *extra]
        elif cli_id == "opencode":
            cmd = [binary, "run", *extra, prompt]
        else:  # DeepSeek Harness headless reads the task from stdin.
            cmd = [binary, "--profile", "headless", "--json", *extra, "-"]

        env = dict(os.environ)
        env.setdefault("NO_COLOR", "1")
        stdin_text = prompt if cli_id == "deepseek_harness" else None
        if cli_id == "deepseek_harness":
            env.setdefault("DSH_PERMISSION_MODE", "workspace-write")
        try:
            completed = subprocess.run(
                cmd,
                cwd=str(work_path),
                env=env,
                capture_output=True,
                text=True,
                input=stdin_text,
                timeout=timeout_sec,
                check=False,
            )
            payload = {
                "ok": completed.returncode == 0,
                "cli": cli_id,
                "binary": binary,
                "exit_code": completed.returncode,
                "work_dir": work_rel,
                "stdout": _truncate(completed.stdout or ""),
                "stderr": _truncate(completed.stderr or ""),
            }
            return json.dumps(payload, ensure_ascii=False)
        except subprocess.TimeoutExpired:
            return json.dumps(
                {"ok": False, "cli": cli_id, "error": f"timeout after {timeout_sec}s"},
                ensure_ascii=False,
            )
        except Exception as exc:
            return json.dumps({"ok": False, "cli": cli_id, "error": str(exc)}, ensure_ascii=False)
