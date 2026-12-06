import json
import os
import re
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from server.app.core_tool.agent_toolkit.execution import (
    ExecutionInput,
    ExecutionRuntime,
)
from server.app.core_tool.agent_toolkit.common.types import Tool
from server.app.core_tool.agent_toolkit.tools.base import ToolBase
from server.app.core_tool.agent_toolkit.tools.workspace_scope import WorkspaceScope


def _truncate_text(text: str, limit: int = 12000) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n...[truncated {len(text) - limit} chars]"


class CLITools(ToolBase):
    SERVER = "cli"
    PY_SERVER = "py"
    SHELL_SERVER = "shell"

    CLI_TOOLS_BASE_PROMPT = """
## 命令行工具

### 搜索 (cli---search)
- 基于 ripgrep 的文本内容搜索，支持正则表达式、glob 文件过滤
""".strip()

    CLI_PYTHON_PROMPT = """
### Python 执行 (py---run)
- 执行工作区中的 Python 脚本文件
- 适用场景：结构化计算、批量处理、格式转换
- 不要直接把长脚本内联在 shell 命令中，先写入文件再调用 py---run
""".strip()

    CLI_SHELL_PROMPT = """
### Shell 执行 (shell---execute_single)
- 执行单个 shell 命令；工作目录固定在工作区内
- 适用场景：git、npm、docker、pytest 等终端任务
- 不要用 shell 读写工作区外路径；外部资料请用 file_system 读取或 copy_into_workspace
- 文件搜索优先用 file_system---search_file_name 和 search_file_content，不用 find/grep 命令
- 读文件用 file_system---read_file，不用 cat/head/tail
""".strip()

    def __init__(
        self,
        config,
        *,
        enable_python_tool: bool = False,
        enable_shell_tool: bool = False,
        forbid_agent_cli_shell: bool = False,
    ):
        super().__init__(config)
        self.enable_python_tool = bool(enable_python_tool)
        self.enable_shell_tool = bool(enable_shell_tool)
        self.forbid_agent_cli_shell = bool(forbid_agent_cli_shell)

    async def connect(self) -> None:
        return None

    # ---- S3: Concurrency-safety interface ----

    def is_read_only(self, tool_name: str) -> bool:
        return str(tool_name or "").strip() == "search"

    def is_concurrency_safe(self, tool_name: str, tool_args: dict) -> bool:
        return self.is_read_only(tool_name)

    def get_prompt_section(self) -> Optional[str]:
        parts = [self.CLI_TOOLS_BASE_PROMPT]
        if self.enable_python_tool:
            parts.append(self.CLI_PYTHON_PROMPT)
        if self.enable_shell_tool:
            parts.append(self.CLI_SHELL_PROMPT)
        return "\n\n".join(parts).strip()

    def _scope(self) -> WorkspaceScope:
        return WorkspaceScope(str(getattr(self, "output_dir", "") or "."))

    def _resolve_path(self, value: Any, *, default_to_work_dir: bool = True) -> str:
        scope = self._scope()
        return str(scope.resolve(value, default_to_root=default_to_work_dir))

    @staticmethod
    def _fail(stderr: str, *, exit_code: int = 2) -> str:
        return json.dumps(
            {
                "exit_code": int(exit_code),
                "stdout": "",
                "stderr": _truncate_text(str(stderr or "")),
            },
            ensure_ascii=False,
        )

    @staticmethod
    def _shell_tokens(command: str) -> List[str]:
        return re.findall(r'"[^"]*"|\'[^\']*\'|\S+', command or "")

    def _validate_shell_command_scope(self, command: str) -> str:
        if not str(command or "").strip():
            return "command is required"

        tokens = self._shell_tokens(command)
        for token in tokens:
            text = token.strip().strip("\"'")
            if not text:
                continue
            if text.startswith(("-", "--")):
                continue

            if "../" in text or "..\\" in text or text == "..":
                return "shell command cannot use parent directory traversal (..)"
            if re.match(r"^[A-Za-z]:[\\/]", text):
                return "shell command cannot reference absolute paths"
            if text.startswith("/") or text.startswith("\\\\"):
                return "shell command cannot reference absolute paths"
            if text.startswith("~/") or text.startswith("~\\"):
                return "shell command cannot reference home paths"
            lowered = text.lower()
            if lowered in {"$home", "${home}", "$env:homepath", "%userprofile%"}:
                return "shell command cannot reference home paths"
            if "$HOME" in text or "${HOME}" in text or "%USERPROFILE%" in text:
                return "shell command cannot reference home paths"

        return ""

    @staticmethod
    def _starts_agent_cli_segment(command: str) -> bool:
        """Detect a direct agent-CLI launch without blocking ordinary CLI work.

        Collaborative runs must use ``collaboration---delegate_cli`` so the
        child receives a task package and appears in the conversation index.
        This is a routing guard rather than a security boundary; it covers the
        direct command forms the toolkit normally emits on PowerShell/sh.
        """
        agent_names = (
            "codex",
            "claude",
            "opencode",
            "antigravity",
            "agy",
            "deepseek-harness",
        )
        segments = re.split(r"(?:&&|\|\||[;|])", str(command or ""))
        for segment in segments:
            text = segment.strip()
            if not text:
                continue
            # PowerShell's call operator is a common prefix for executables.
            text = re.sub(r"^&\s*", "", text).strip()
            match = re.match(r"^[\"']?([^\s\"']+)", text)
            executable = (match.group(1) if match else "").strip().lower()
            executable = executable.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
            if executable.endswith(".exe"):
                executable = executable[:-4]
            if executable in agent_names:
                return True
        return False

    @staticmethod
    def _normalize_shell_command(command: str) -> str:
        text = str(command or "").strip()
        if not text:
            return text
        if os.name != "nt":
            return text

        lowered = text.lower()
        dir_match = re.fullmatch(r"dir((?:\s+/[asb])+)", lowered)
        if dir_match:
            switches = set(re.findall(r"/([asb])", dir_match.group(1)))
            parts = ["Get-ChildItem"]
            if "a" in switches:
                parts.append("-Force")
            if "s" in switches:
                parts.append("-Recurse")
            if "b" in switches:
                parts.append("-Name")
            return " ".join(parts)
        if lowered.startswith("cat "):
            return "type " + text[4:].strip()
        return text

    @staticmethod
    def _build_shell_invocation(command: str) -> tuple[Any, bool]:
        if os.name == "nt":
            return (
                [
                    "powershell",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-Command",
                    command,
                ],
                False,
            )
        return command, True

    @staticmethod
    def _python_executable() -> str:
        return str(sys.executable or "").strip() or "python"

    @staticmethod
    def _normalize_python_args(value: Any) -> List[str]:
        if value is None:
            return []
        if isinstance(value, (list, tuple)):
            return [str(item) for item in value]
        text = str(value).strip()
        return [text] if text else []

    def _build_python_runtime(self, work_dir: str) -> ExecutionRuntime:
        runtime_root = (
            Path(work_dir).resolve()
            / ".execution_runtime"
            / f"py-run-{uuid.uuid4().hex[:8]}"
        )
        return ExecutionRuntime(
            runtime_dir=runtime_root,
            use_sandbox=False,
            network_enabled=False,
        )

    async def _get_tools_inner(self) -> Dict[str, Any]:
        cli_tools = [
            Tool(
                tool_name="search",
                description=(
                    "快速搜索工作区中的文本内容，底层基于 rg。"
                    "适合大范围粗筛关键词、正则或符号；命中后通常用 file_system---read_file 局部读取上下文。"
                    "若只是读取已知文件，优先使用 file_system---read_file；不要用 shell/cat/type 代替读文件工具。"
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "pattern": {"type": "string"},
                        "path": {"type": "string", "default": "."},
                        "glob": {"type": "string"},
                    },
                    "required": ["pattern"],
                },
            ),
        ]
        tools: Dict[str, Any] = {self.SERVER: cli_tools}
        if self.enable_python_tool:
            tools[self.PY_SERVER] = [
                Tool(
                    tool_name="run",
                    description=(
                        "执行工作区中的 Python 脚本文件。"
                        "仅在专用工具无法直接完成时使用，适合本地结构化计算、批处理、格式转换或生成辅助产物。"
                        "先用 file_system---write_file 把脚本写入工作区，再调用本工具运行。"
                        "不要把多行 Python 代码塞进 shell 命令；git、npm、docker、pytest 等终端任务请改用 shell---execute_single。"
                    ),
                    parameters={
                        "type": "object",
                        "properties": {
                            "script_path": {"type": "string"},
                            "args": {
                                "type": "array",
                                "items": {"type": "string"},
                                "default": [],
                            },
                            "work_dir": {"type": "string", "default": "."},
                        },
                        "required": ["script_path"],
                        "additionalProperties": False,
                    },
                )
            ]
        if self.enable_shell_tool:
            tools[self.SHELL_SERVER] = [
                Tool(
                    tool_name="execute_single",
                    description=(
                        "执行单条 shell 命令。"
                        "仅在没有更合适的专用工具时使用；优先 file_system 等专用工具，本地结构化计算或批处理优先使用 py---run。"
                        "适合 git、npm、docker、pytest、系统命令或项目 CLI。"
                        "不要把多行 Python 代码直接塞进 command，也不要把 shell 当作 Python 的默认执行入口。"
                        "不要用 shell 的 cat/type/head/tail 读取文件，已知路径请用 file_system---read_file。"
                        "work_dir 为相对工作区路径。"
                    ),
                    parameters={
                        "type": "object",
                        "properties": {
                            "command": {"type": "string"},
                            "work_dir": {"type": "string"},
                        },
                        "required": ["command", "work_dir"],
                        "additionalProperties": False,
                    },
                )
            ]
        return tools

    def _fallback_search(self, pattern: str, path: str) -> Tuple[int, str]:
        root = Path(path)
        if not root.exists():
            return 2, f"Path not found: {path}"

        lines: List[str] = []
        for file in root.rglob("*"):
            if not file.is_file():
                continue
            try:
                text = file.read_text(encoding="utf-8", errors="ignore")
            except Exception:
                continue
            for idx, line in enumerate(text.splitlines(), start=1):
                if pattern in line:
                    lines.append(f"{file}:{idx}:{line}")

        if lines:
            return 0, "\n".join(lines)
        return 1, ""

    def _read(self, path: str, start: int, end: int) -> Tuple[int, str]:
        p = Path(path)
        if not p.exists() or not p.is_file():
            return 2, f"File not found: {path}"

        lines = p.read_text(encoding="utf-8", errors="ignore").splitlines()
        real_start = max(start, 1)
        real_end = end if end and end >= real_start else len(lines)
        real_end = min(real_end, len(lines))

        out_lines = [f"{i:>6} | {lines[i - 1]}" for i in range(real_start, real_end + 1)]
        return 0, "\n".join(out_lines)

    async def call_tool(self, server_name: str, *, tool_name: str, tool_args: dict) -> str:
        if tool_name == "search":
            pattern = str(tool_args.get("pattern", "")).strip()
            if not pattern:
                return self._fail("pattern is required")
            try:
                path = self._resolve_path(tool_args.get("path") or ".", default_to_work_dir=True)
            except ValueError as exc:
                return self._fail(str(exc))
            glob_expr = tool_args.get("glob")
            cmd = ["rg", "-n", pattern, path]
            if glob_expr:
                cmd.extend(["-g", str(glob_expr)])
            try:
                proc = subprocess.run(
                    cmd,
                    text=True,
                    capture_output=True,
                    encoding="utf-8",
                    errors="replace",
                )
                body = (proc.stdout or "") + (
                    proc.stderr if proc.stderr and proc.returncode not in (0, 1) else ""
                )
                return json.dumps(
                    {
                        "exit_code": proc.returncode,
                        "stdout": _truncate_text(body),
                    },
                    ensure_ascii=False,
                )
            except FileNotFoundError:
                code, text = self._fallback_search(pattern, path)
                return json.dumps({"exit_code": code, "stdout": _truncate_text(text)}, ensure_ascii=False)

        if tool_name == "read":
            try:
                path = self._resolve_path(tool_args.get("path"), default_to_work_dir=False)
            except ValueError as exc:
                return self._fail(str(exc))
            start = int(tool_args.get("start", 1) or 1)
            end = int(tool_args.get("end", 0) or 0)
            code, text = self._read(path=path, start=start, end=end)
            return json.dumps({"exit_code": code, "stdout": _truncate_text(text)}, ensure_ascii=False)

        if server_name == self.PY_SERVER and tool_name == "run":
            script_path_raw = str(tool_args.get("script_path", "")).strip()
            if not script_path_raw:
                return self._fail("script_path is required")
            try:
                script_path = self._resolve_path(script_path_raw, default_to_work_dir=False)
                work_dir = self._resolve_path(tool_args.get("work_dir") or ".", default_to_work_dir=True)
            except ValueError as exc:
                return self._fail(str(exc))

            script_file = Path(script_path)
            if not script_file.exists() or not script_file.is_file():
                return self._fail(f"Python script not found: {script_path}")
            if script_file.suffix.lower() != ".py":
                return self._fail("script_path must point to a .py file")

            script_args = self._normalize_python_args(tool_args.get("args"))
            runtime = self._build_python_runtime(work_dir)
            try:
                output = await runtime.execute_python_script(
                    script_path=script_file,
                    source_id="py_run",
                    input_spec=ExecutionInput(
                        args=script_args,
                        working_dir=Path(work_dir),
                    ),
                )
                runtime.save_spec_log()
                spec_path = runtime.logs_dir / "execution_spec.md"
                return json.dumps(
                    {
                        "exit_code": output.exit_code,
                        "stdout": _truncate_text(output.stdout or ""),
                        "stderr": _truncate_text(output.stderr or ""),
                        "duration_ms": output.duration_ms,
                        "runtime_dir": str(runtime.runtime_dir),
                        "spec_log_path": str(spec_path),
                        "output_files": {
                            key: str(value) for key, value in output.output_files.items()
                        },
                    },
                    ensure_ascii=False,
                )
            except Exception as exc:
                return self._fail(f"python runtime execution failed: {exc}")

        if tool_name in {"shell", "execute_single"}:
            command = self._normalize_shell_command(str(tool_args.get("command", "")))
            validation_error = self._validate_shell_command_scope(command)
            if validation_error:
                return self._fail(validation_error)
            if self.forbid_agent_cli_shell and self._starts_agent_cli_segment(command):
                return self._fail(
                    "collaborative runs must launch agent CLIs through "
                    "collaboration---delegate_cli; direct shell launch would bypass "
                    "the conversation thread and task-package registry"
                )
            try:
                work_dir = self._resolve_path(tool_args.get("work_dir"), default_to_work_dir=True)
            except ValueError as exc:
                return self._fail(str(exc))
            invocation, use_shell = self._build_shell_invocation(command)
            proc = subprocess.run(
                invocation,
                shell=use_shell,
                cwd=work_dir,
                text=True,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
            )
            return json.dumps(
                {
                    "exit_code": proc.returncode,
                    "stdout": _truncate_text(proc.stdout or ""),
                    "stderr": _truncate_text(proc.stderr or ""),
                },
                ensure_ascii=False,
            )

        return self._fail(f"Unknown cli tool: {tool_name}")
