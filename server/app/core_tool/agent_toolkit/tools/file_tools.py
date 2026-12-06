from __future__ import annotations

import fnmatch
import json
import re
import shutil
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Optional, Set, Tuple

from server.app.core_tool.agent_toolkit.common.types import Tool
from server.app.core_tool.agent_toolkit.tools.base import ToolBase
from server.app.core_tool.agent_toolkit.tools.file_runtime import FileToolRuntime
from server.app.core_tool.agent_toolkit.tools.workspace_scope import WorkspaceScope


def _truncate_text(text: Any, limit: int = 12000) -> str:
    value = str(text or "")
    if len(value) <= limit:
        return value
    return value[:limit] + f"\n...[truncated {len(value) - limit} chars]"


RESULT_TEXT_MAX_CHARS = 32000
READ_FILE_SMALL_FILE_MAX_LINES = 300
READ_FILE_SMALL_FILE_MAX_CHARS = 16000
READ_FILE_MAX_BATCH_FILES = 3
READ_FILE_BATCH_OUTPUT_MAX_CHARS = 24000
READ_FILE_PREVIEW_MAX_CHARS = 3000
EXTRACT_FILE_TEXT_DEFAULT_MAX_CHARS = 12000
EXTRACT_FILE_TEXT_MAX_CHARS = 32000
EXTRACT_FILE_TEXT_DEFAULT_MAX_BYTES = 4_000_000
EXTRACT_FILE_TEXT_MAX_BYTES = 12_000_000
SEARCH_FILE_CONTENT_MAX_MATCHES = 50
SEARCH_FILE_CONTENT_FALLBACK_MAX_TERMS = 8
PATH_DISCOVERY_MAX_RESULTS = 200
SEARCH_FILE_CONTENT_SUFFIXES = (
    "建议",
    "方案",
    "动作",
    "流程",
    "措施",
    "资料",
    "说明",
    "内容",
    "步骤",
    "方法",
    "记录",
    "摘要",
    "要点",
)
SEARCH_FILE_CONTENT_REPLACEMENTS = (
    ("故障恢复", "错误恢复"),
    ("故障", "错误"),
    ("方案", "策略"),
    ("动作", "建议"),
)


class FileTools(ToolBase):
    SERVERS = ("file_system",)
    READ_ONLY_TOOL_NAMES = {
        "read_file",
        "extract_file_text",
        "list_files",
        "search_file_name",
        "search_file_content",
        "search_warehouse",
    }

    FILE_TOOLS_PROMPT = """
## 文件操作工具 (file_system)

使用 file_system 系列工具进行所有文件操作，不要用 Bash 命令（cat/head/tail/sed/awk/echo）代替。

### 权限边界
4. **读取/查找**：可访问工作区内外的真实路径（含绝对路径），用于定位、阅读、抽取资料。
5. **写入/修改/删除/建目录**：只能落在工作目录内。
6. 需要外部文件参与交付时，默认用 `copy_into_workspace`；只有上游明确要求移动源文件时才用 `move_into_workspace`。

### 路径查找（禁止全盘扫描；外部只在给定范围内找）
7. 任务/材料里已有完整路径：直接 read_file / copy_into_workspace，不要先搜。
8. 外部查找按「平时怎么找文件」做，且**必须**有 search_root / parent_path（项目目录、Downloads、Documents 等）：
   - 先 list_files 看一层子目录，确认范围是否对；
   - 知道文件名/后缀 → search_file_name(parent_path=该范围)；
   - 只记得正文关键词/报错/函数名 → search_file_content(parent_path=该范围)；
   - 多命中 → 列出候选让上游/用户选，不要猜；
   - 范围内无结果 → 说明已搜范围并请收窄/换目录，**禁止**扩大到 `/`、`/home`、用户家目录整树。
9. 没有目录范围时：不要盲搜；在回复里说明缺少 search_root，请用户或上游补充大概目录。
10. 仓库相对路径（如 library/...）按已知路径直接访问；不要用 search 代替已知路径。
11. 只知道仓库中文件的大致名称或主题时，用 search_warehouse；它只返回候选位置，不把仓库内容当知识库答案。

### 读取
12. 已知路径后再用 file_system---read_file；只需要局部内容时，用 line/context_lines 或 start_line/end_line。大文件 guarded 后不要重复全读，应按行段继续读。
13. 读取资料型文件时：代码/纯文本/需要行号定位用 read_file；PDF、Office、图片或普通读取乱码/空内容时用 extract_file_text。

### 写入
14. 修改已有文件前，先读取目标文件或相关行段。局部修改优先 replace_text 或 replace_file_lines；新建文件或确需整体重写时才用 write_file；追加内容才用 append_file。
""".strip()

    def __init__(self, config) -> None:
        super().__init__(config)
        runtime = getattr(config, "file_runtime", None)
        self.file_runtime: Optional[FileToolRuntime] = (
            runtime if isinstance(runtime, FileToolRuntime) else None
        )

    async def connect(self) -> None:
        return None

    def get_prompt_section(self) -> Optional[str]:
        return self.FILE_TOOLS_PROMPT

    def _scope(self) -> WorkspaceScope:
        return WorkspaceScope(str(getattr(self, "output_dir", "") or "."))

    def _path_policy(self, field_name: str) -> Tuple[Set[str], bool]:
        raw = getattr(self.config, field_name, None)
        configured = isinstance(raw, list) and bool(raw)
        if not isinstance(raw, list) or not raw:
            return set(), configured
        out: Set[str] = set()
        for item in raw:
            text = self._normalize_rel_path_text(item)
            if text:
                out.add(text)
        return out, configured

    @staticmethod
    def _is_read_tool(tool_name: str) -> bool:
        return str(tool_name or "").strip() in FileTools.READ_ONLY_TOOL_NAMES

    # ---- S3: Concurrency-safety interface ----

    def is_read_only(self, tool_name: str) -> bool:
        return self._is_read_tool(tool_name)

    def is_concurrency_safe(self, tool_name: str, tool_args: dict) -> bool:
        return self.is_read_only(tool_name)

    def _should_normalize_workspace_prefix(self) -> bool:
        return bool(getattr(self.config, "file_system_normalize_workspace_prefix", False))

    @staticmethod
    def _is_host_absolute_path(text: str) -> bool:
        value = str(text or "").strip().replace("\\", "/")
        if not value:
            return False
        if value.startswith("/") or value.startswith("~/") or value == "~":
            return True
        return bool(re.match(r"^[A-Za-z]:/", value))

    @staticmethod
    def _normalize_rel_path_text(value: Any) -> str:
        text = str(value or "").strip().replace("\\", "/")
        text = re.sub(r"/+", "/", text)
        while text.startswith("./"):
            text = text[2:]
        return text.lstrip("/")

    def _normalize_tool_path_input(self, value: Any, *, for_read: bool = False) -> str:
        raw = str(value or "").strip().replace("\\", "/")
        raw = re.sub(r"/+", "/", raw)
        if for_read and self._is_host_absolute_path(raw):
            return raw
        text = self._normalize_rel_path_text(raw)
        if not text:
            return text
        if self._should_normalize_workspace_prefix():
            lower = text.lower()
            while lower.startswith("workspace/"):
                text = text[len("workspace/") :]
                lower = text.lower()
            if lower == "workspace":
                return ""
        return text

    def _enforce_fixed_file_policy(self, scope: WorkspaceScope, target: Path, *, tool_name: str) -> None:
        fixed_paths, fixed_configured = self._path_policy("file_system_fixed_paths")
        read_paths, read_configured = self._path_policy("file_system_read_paths")
        write_paths, write_configured = self._path_policy("file_system_write_paths")
        is_read = self._is_read_tool(tool_name) or tool_name == "copy_into_workspace_source"
        host_read = any(str(item).strip() in {"*", "<host>", "host"} for item in read_paths)

        if is_read:
            # "*" / empty explicit whitelist → host-wide read & copy-source.
            if host_read or (not read_configured and not fixed_configured):
                return
            # Absolute/outside-workspace reads allowed when only write_paths is configured.
            if not scope.is_within(target) and not read_configured:
                return

        if not fixed_configured and not read_configured and not write_configured:
            return

        if is_read:
            allowed_paths = read_paths if read_configured else fixed_paths
            if not allowed_paths and not read_configured:
                return
        else:
            allowed_paths = write_paths if write_configured else fixed_paths

        if not allowed_paths:
            mode_text = "read" if is_read else "write"
            raise ValueError(f"{mode_text} is not allowed under fixed file policy")

        if not scope.is_within(target):
            if not is_read:
                raise ValueError(f"path is outside workspace scope: {target} (root={scope.root})")
            if read_configured and not host_read:
                raise ValueError(f"path <{target}> is outside configured read whitelist")
            return

        rel_path = self._normalize_rel_path_text(self._relative(scope, target))
        allowed_by_policy = self._path_allowed_by_policy(scope, rel_path, allowed_paths)
        if not allowed_by_policy:
            allowed = ", ".join(sorted(allowed_paths))
            raise ValueError(
                f"path <{rel_path or '.'}> is not allowed under fixed file policy. allowed: {allowed}"
            )

    def _path_allowed_by_policy(self, scope: WorkspaceScope, rel_path: str, allowed_paths: Set[str]) -> bool:
        normalized_rel = self._normalize_rel_path_text(rel_path).rstrip("/")
        for raw_allowed in allowed_paths:
            allowed_raw = str(raw_allowed or "").strip()
            if allowed_raw in {"*", "<host>", "host"}:
                return True
            allowed = self._normalize_rel_path_text(allowed_raw)
            allowed_base = allowed.rstrip("/")
            if allowed_base in {"", "."}:
                return True
            if normalized_rel == allowed_base:
                return True
            if allowed.endswith("/") and normalized_rel.startswith(allowed_base + "/"):
                return True
            try:
                allowed_target = scope.resolve(allowed_base, default_to_root=False)
                if allowed_target.exists() and allowed_target.is_dir() and normalized_rel.startswith(allowed_base + "/"):
                    return True
            except Exception:
                continue
        return False

    def _resolve_tool_path(
        self,
        scope: WorkspaceScope,
        value: Any,
        *,
        default_to_root: bool,
        tool_name: str,
    ) -> Path:
        is_read = self._is_read_tool(tool_name) or tool_name == "copy_into_workspace_source"
        normalized = self._normalize_tool_path_input(value, for_read=is_read)
        target = scope.resolve(
            normalized,
            default_to_root=default_to_root,
            mode="read" if is_read else "write",
        )
        self._enforce_fixed_file_policy(scope, target, tool_name=tool_name)
        return target

    def _fixed_policy_read_candidates(
        self,
        scope: WorkspaceScope,
        *,
        parent_path: str,
    ) -> Optional[List[Path]]:
        read_paths, read_configured = self._path_policy("file_system_read_paths")
        fixed_paths, fixed_configured = self._path_policy("file_system_fixed_paths")
        allowed_paths = read_paths if read_configured else fixed_paths
        if not allowed_paths and not read_configured and not fixed_configured:
            return None
        # A host-read sentinel is a permission mode, not a literal filename.
        # Resolve the caller's concrete parent path normally in this mode.
        if any(str(item).strip() in {"*", "<host>", "host"} for item in allowed_paths):
            return None

        normalized_parent = self._normalize_tool_path_input(parent_path or ".").rstrip("/")
        candidates: List[Path] = []
        seen: Set[str] = set()

        def _add_candidate(path: Path) -> None:
            try:
                canonical = str(path.resolve())
            except Exception:
                canonical = str(path)
            if canonical in seen:
                return
            seen.add(canonical)
            candidates.append(path)

        for rel_path in sorted(allowed_paths):
            if normalized_parent and normalized_parent not in {"", "."}:
                if rel_path != normalized_parent and not rel_path.startswith(normalized_parent + "/"):
                    target = scope.resolve(rel_path, default_to_root=False)
                    if not target.exists() or not target.is_dir():
                        continue
                else:
                    target = scope.resolve(rel_path, default_to_root=False)
            else:
                target = scope.resolve(rel_path, default_to_root=False)
            if not target.exists():
                continue
            if target.is_file():
                _add_candidate(target)
                continue
            if not target.is_dir():
                continue
            for child in sorted(target.rglob("*")):
                if not child.exists() or not child.is_file():
                    continue
                child_rel = self._normalize_rel_path_text(self._relative(scope, child))
                if normalized_parent and normalized_parent not in {"", "."}:
                    if child_rel != normalized_parent and not child_rel.startswith(normalized_parent + "/"):
                        continue
                _add_candidate(child)
        return candidates

    @staticmethod
    def _result(
        *,
        kind: str,
        ok: bool,
        status: str,
        message: str = "",
        stdout: str = "",
        stderr: str = "",
        exit_code: int = 0,
        error_code: str = "",
        data: Optional[Dict[str, Any]] = None,
    ) -> str:
        payload = {
            "ok": bool(ok),
            "kind": str(kind or "").strip(),
            "status": str(status or "").strip() or ("success" if ok else "error"),
            "exit_code": int(exit_code),
            "message": _truncate_text(message, limit=4000),
            "stdout": _truncate_text(stdout, limit=RESULT_TEXT_MAX_CHARS),
            "stderr": _truncate_text(stderr, limit=RESULT_TEXT_MAX_CHARS),
            "error_code": str(error_code or "").strip(),
            "data": data if isinstance(data, dict) else {},
        }
        return json.dumps(payload, ensure_ascii=False)

    @classmethod
    def _success(
        cls,
        *,
        kind: str,
        message: str = "",
        stdout: str = "",
        status: str = "success",
        data: Optional[Dict[str, Any]] = None,
    ) -> str:
        return cls._result(
            kind=kind,
            ok=True,
            status=status,
            message=message,
            stdout=stdout,
            stderr="",
            exit_code=0,
            data=data,
        )

    @classmethod
    def _error(
        cls,
        *,
        kind: str,
        message: str,
        stderr: str = "",
        exit_code: int = 2,
        error_code: str = "",
        data: Optional[Dict[str, Any]] = None,
    ) -> str:
        detail = stderr or message
        return cls._result(
            kind=kind,
            ok=False,
            status="error",
            message=message,
            stdout="",
            stderr=detail,
            exit_code=exit_code,
            error_code=error_code,
            data=data,
        )

    def _relative(self, scope: WorkspaceScope, path: Path) -> str:
        try:
            return str(path.resolve().relative_to(scope.root)).replace("\\", "/")
        except Exception:
            return str(path.resolve()).replace("\\", "/")

    @staticmethod
    def _mtime_ms(path: Path) -> int:
        try:
            stat = path.stat()
        except Exception:
            return 0
        mtime_ns = getattr(stat, "st_mtime_ns", None)
        if isinstance(mtime_ns, int) and mtime_ns > 0:
            return max(0, mtime_ns // 1_000_000)
        return max(0, int(float(getattr(stat, "st_mtime", 0.0) or 0.0) * 1000))

    def _guard_before_write(self, *, path: Path, operation: str) -> Optional[str]:
        if self.file_runtime is None:
            return None
        return self.file_runtime.guard.check_before_write(path=path, operation=operation)

    @staticmethod
    def _contains_cjk(text: str) -> bool:
        return bool(re.search(r"[\u4e00-\u9fff]", str(text or "")))

    @staticmethod
    def _has_regex_meta(text: str) -> bool:
        return bool(re.search(r"[\\.^$*+?{}\[\]|()]", str(text or "")))

    @staticmethod
    def _add_unique_term(target: List[str], seen: Set[str], term: str) -> None:
        normalized = str(term or "").strip()
        if not normalized or len(normalized) < 2:
            return
        if normalized in seen:
            return
        seen.add(normalized)
        target.append(normalized)

    @classmethod
    def _build_search_fallback_terms(cls, content: str) -> List[str]:
        raw = str(content or "").strip()
        if not raw:
            return []

        terms: List[str] = []
        seen: Set[str] = set()
        cls._add_unique_term(terms, seen, raw)

        if not cls._contains_cjk(raw) or cls._has_regex_meta(raw):
            return terms

        compact = re.sub(r"\s+", "", raw)
        cls._add_unique_term(terms, seen, compact)

        for part in re.split(r"[\s,，。；;、]+", raw):
            cls._add_unique_term(terms, seen, part)

        queue: List[str] = list(terms)
        index = 0
        while index < len(queue) and len(terms) < SEARCH_FILE_CONTENT_FALLBACK_MAX_TERMS:
            current = queue[index]
            index += 1

            stripped = current
            changed = True
            while changed and len(terms) < SEARCH_FILE_CONTENT_FALLBACK_MAX_TERMS:
                changed = False
                for suffix in SEARCH_FILE_CONTENT_SUFFIXES:
                    if stripped.endswith(suffix) and len(stripped) > len(suffix) + 1:
                        stripped = stripped[: -len(suffix)]
                        if stripped not in seen:
                            cls._add_unique_term(terms, seen, stripped)
                            queue.append(stripped)
                        changed = True
                        break

            for old, new in SEARCH_FILE_CONTENT_REPLACEMENTS:
                if old not in current:
                    continue
                candidate = current.replace(old, new)
                if candidate in seen:
                    continue
                cls._add_unique_term(terms, seen, candidate)
                queue.append(candidate)
                if len(terms) >= SEARCH_FILE_CONTENT_FALLBACK_MAX_TERMS:
                    break

        return terms[:SEARCH_FILE_CONTENT_FALLBACK_MAX_TERMS]

    @staticmethod
    def _tool_defs() -> List[Tool]:
        return [
            Tool(
                tool_name="write_file",
                description=(
                    "写入完整最终文件，会覆盖原内容。"
                    "用于新建文件或确认需要整体重写；若目标文件已存在，通常先 read_file。"
                    "若只改局部内容，优先 replace_text、replace_file_lines 或 append_file。"
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "content": {"type": "string"},
                    },
                    "required": ["path", "content"],
                    "additionalProperties": False,
                },
            ),
            Tool(
                tool_name="append_file",
                description=(
                    "向文件末尾追加内容。"
                    "适合补充结尾、日志或变更记录；目标文件已存在时通常先 read_file。不要用它重写整篇正文。"
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "content": {"type": "string"},
                    },
                    "required": ["path", "content"],
                    "additionalProperties": False,
                },
            ),
            Tool(
                tool_name="read_file",
                description=(
                    "读取已知路径的文本/代码文件内容。只需局部内容时传 line/context_lines 或 start_line/end_line。"
                    "适合需要行号定位、局部上下文或后续编辑的纯文本文件。PDF、Office、图片或读出乱码/空内容时改用 extract_file_text。"
                    "路径未知先 search_file_name 或 list_files；只知道关键词、配置项、错误文本、段落或函数名时先 search_file_content，再读取命中文件的局部上下文。"
                    "大文件 guarded 后不要重复全读，应按返回的 next 建议继续读取行段。"
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "paths": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "批量读取多个文件，单次最多 3 个。",
                        },
                        "path": {"type": "string"},
                        "start_line": {
                            "type": "integer",
                            "default": 0,
                            "description": "1-based 起始行，配合 end_line 使用。",
                        },
                        "end_line": {
                            "type": "integer",
                            "description": "1-based 结束行，包含该行。",
                        },
                        "line": {
                            "type": "integer",
                            "description": "命中行号，配合 context_lines 使用。",
                        },
                        "context_lines": {
                            "type": "integer",
                            "default": 20,
                            "description": "读取命中行上下各多少行。",
                        },
                        "with_line_numbers": {
                            "type": "boolean",
                            "default": True,
                            "description": "是否附带行号；建议保持 true，便于后续局部修改和引用。",
                        },
                    },
                    "additionalProperties": False,
                },
            ),
            Tool(
                tool_name="extract_file_text",
                description=(
                    "从资料型文件中抽取可读文本，不提供稳定行号。"
                    "适合 PDF、Word(doc/docx/rtf)、Excel(xls/xlsx)、PowerPoint(ppt/pptx)、图片(png/jpg/webp/bmp/gif/tiff)，也可读取普通文本。"
                    "扫描 PDF/图片依赖 OCR 或视觉模型配置；解析失败或缺少依赖时会返回 missing_text/unsupported_type/read_error。"
                    "如仍无法解析且已授权 py---run，可再写临时 Python 脚本兜底。"
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "max_chars": {
                            "type": "integer",
                            "default": EXTRACT_FILE_TEXT_DEFAULT_MAX_CHARS,
                            "description": "最多返回字符数。",
                        },
                        "max_bytes": {
                            "type": "integer",
                            "default": EXTRACT_FILE_TEXT_DEFAULT_MAX_BYTES,
                            "description": "读取原文件的最大字节数，主要用于文本文件。",
                        },
                    },
                    "required": ["path"],
                    "additionalProperties": False,
                },
            ),
            Tool(
                tool_name="list_files",
                description=(
                    "列出指定目录中的候选文件或目录。"
                    "适合已知大致目录但文件名不确定；path 应为明确目录（工作区相对路径或绝对路径），不要对根盘做全盘列举。"
                    "若主要根据文件名或后缀定位，优先 search_file_name(parent_path=该目录)。"
                    "列表结果只用于定位，找到目标路径后再 read_file。"
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "default": "."},
                        "glob": {"type": "string", "default": "*"},
                        "file_pattern": {"type": "string"},
                    },
                    "required": [],
                    "additionalProperties": False,
                },
            ),

            Tool(
                tool_name="delete_path",
                description=(
                    "删除文件或目录。仅在任务明确要求清理、删除或重置时使用；删目录需 recursive=true。"
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "recursive": {"type": "boolean", "default": False},
                    },
                    "required": ["path"],
                    "additionalProperties": False,
                },
            ),
            Tool(
                tool_name="replace_text",
                description=(
                    "按原文字符串做精确替换。"
                    "适合少量局部改动；先 read_file 确认原文和上下文，再执行替换。"
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "source": {"type": "string"},
                        "target": {"type": "string"},
                        "count": {"type": "integer", "default": -1},
                    },
                    "required": ["path", "source", "target"],
                    "additionalProperties": False,
                },
            ),
            Tool(
                tool_name="replace_file_lines",
                description=(
                    "按行范围替换或插入内容。"
                    "适合已知行区间的小段改写；先 read_file(start_line/end_line 或 line/context_lines) 确认行号。"
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "content": {"type": "string"},
                        "start_line": {"type": "integer"},
                        "end_line": {"type": "integer"},
                    },
                    "required": ["path", "content", "start_line"],
                    "additionalProperties": False,
                },
            ),
            Tool(
                tool_name="copy_into_workspace",
                description=(
                    "把工作区外（或任意可读路径）的文件复制进工作目录。"
                    "适合先从外部目录取资料，再在工作区内继续整理/改写；不会修改源文件。"
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "source": {
                            "type": "string",
                            "description": "源文件路径，可为绝对路径或工作区相对路径。",
                        },
                        "dest": {
                            "type": "string",
                            "description": "目标路径（相对工作区）。可省略，默认使用源文件名。",
                        },
                    },
                    "required": ["source"],
                    "additionalProperties": False,
                },
            ),
            Tool(
                tool_name="move_into_workspace",
                description=(
                    "把明确选定的工作区外文件移动进工作目录，源文件会被移除。"
                    "只有任务明确要求移动而非复制时使用；不确定时使用 copy_into_workspace。"
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "source": {"type": "string"},
                        "dest": {
                            "type": "string",
                            "description": "目标路径（相对工作区），可省略。",
                        },
                    },
                    "required": ["source"],
                    "additionalProperties": False,
                },
            ),
            Tool(
                tool_name="search_file_name",
                description=(
                    "按文件名或路径关键词定位文件。"
                    "适合知道文件名、后缀或部分路径但不知道完整路径；找到后通常下一步是 read_file 或 copy_into_workspace。"
                    "在工作区外搜索时必须提供 parent_path（用户/任务给出的目录范围）；禁止用空 parent_path 对整盘搜索。"
                    "如果只知道函数名、配置项、错误文本或正文片段，用 search_file_content。"
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "file": {"type": "string"},
                        "parent_path": {
                            "type": "string",
                            "description": "搜索根目录。工作区外查找时必填，限制在该目录子树内。",
                        },
                    },
                    "required": ["file"],
                    "additionalProperties": False,
                },
            ),
            Tool(
                tool_name="search_file_content",
                description=(
                    "按内容关键词定位文件和命中行。"
                    "适合只记得术语、段落、函数名、配置项或错误文本；命中后通常用 read_file(line, context_lines) 读取局部上下文。"
                    "工作区外搜索时必须提供 parent_path；无结果时缩短关键词或收窄 parent_path，不要扩大到整盘。"
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "content": {"type": "string"},
                        "parent_path": {
                            "type": "string",
                            "description": "搜索根目录。工作区外查找时必填。",
                        },
                        "file_pattern": {"type": "string", "default": "*"},
                        "context_lines": {"type": "integer", "default": 2},
                    },
                    "required": ["content"],
                    "additionalProperties": False,
                },
            ),
            Tool(
                tool_name="search_warehouse",
                description=(
                    "在 Chaco 文件仓库内按文件名、主题和已有索引定位候选文件。"
                    "仅返回位置与客观索引信息；不要用它代替长期事实检索。"
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "limit": {"type": "integer", "default": 8},
                    },
                    "required": ["query"],
                    "additionalProperties": False,
                },
            ),
        ]

    async def _get_tools_inner(self) -> Dict[str, Any]:
        defs = self._tool_defs()
        return {server: list(defs) for server in self.SERVERS}

    def _resolve_read_paths(self, tool_args: dict, scope: WorkspaceScope) -> List[Path]:
        raw_paths = tool_args.get("paths")
        if isinstance(raw_paths, list) and raw_paths:
            return [
                self._resolve_tool_path(
                    scope,
                    item,
                    default_to_root=False,
                    tool_name="read_file",
                )
                for item in raw_paths
            ]
        if tool_args.get("path") is not None:
            return [
                self._resolve_tool_path(
                    scope,
                    tool_args.get("path"),
                    default_to_root=False,
                    tool_name="read_file",
                )
            ]
        raise ValueError("paths or path is required")

    @staticmethod
    def _normalize_read_window(tool_args: dict) -> Tuple[int, Any, bool]:
        line = tool_args.get("line")
        context_lines = tool_args.get("context_lines")
        raw_start = tool_args.get("start_line", 0)
        raw_end = tool_args.get("end_line")

        if line is not None:
            center_line = int(line)
            if center_line <= 0:
                raise ValueError("line must be >= 1")
            context = int(context_lines if context_lines is not None else 20)
            if context < 0:
                raise ValueError("context_lines must be >= 0")
            start_line = max(1, center_line - context)
            end_line = center_line + context
            return start_line, end_line, True

        if context_lines is not None:
            raise ValueError("context_lines requires line")

        start_line = int(raw_start or 0)
        end_line = raw_end
        if start_line < 0:
            raise ValueError("start_line must be >= 0")
        if end_line is not None:
            end_line = int(end_line)
            if end_line < 1:
                raise ValueError("end_line must be >= 1")
        return start_line, end_line, bool(start_line > 0 or end_line is not None)

    @staticmethod
    def _read_text_lines(path: Path) -> List[str]:
        return path.read_text(encoding="utf-8", errors="ignore").splitlines()

    @staticmethod
    def _format_lines(lines: List[str], *, start_line: int, with_line_numbers: bool) -> str:
        if not with_line_numbers:
            return "\n".join(lines)
        return "\n".join(
            f"{line_no:6d} | {line}"
            for line_no, line in enumerate(lines, start=start_line)
        )

    @classmethod
    def _read_file_window(
        cls,
        path: Path,
        *,
        start_line: int = 0,
        end_line: Any = None,
        with_line_numbers: bool = False,
    ) -> Dict[str, Any]:
        lines = cls._read_text_lines(path)
        total_lines = len(lines)

        if start_line <= 0 and end_line is None:
            selected = lines
            actual_start = 1 if total_lines > 0 else 0
            actual_end = total_lines
        else:
            actual_start = max(1, int(start_line or 1))
            actual_end = total_lines if end_line is None else min(int(end_line), total_lines)
            if actual_start > total_lines:
                raise ValueError(
                    f"start_line {actual_start} exceeds file length ({total_lines} lines)"
                )
            if actual_start > actual_end:
                raise ValueError(f"start_line {actual_start} > end_line {actual_end}")
            selected = lines[actual_start - 1 : actual_end]

        raw_text = "\n".join(selected)
        display_text = cls._format_lines(
            selected,
            start_line=(actual_start or 1),
            with_line_numbers=with_line_numbers,
        )
        return {
            "total_lines": total_lines,
            "raw_text": raw_text,
            "display_text": display_text,
            "start_line": actual_start,
            "end_line": actual_end,
            "char_count": len(raw_text),
        }

    @staticmethod
    def _scan_file_stats_and_preview(
        path: Path,
        *,
        preview_chars: int = READ_FILE_PREVIEW_MAX_CHARS,
    ) -> Tuple[int, int, str]:
        line_count = 0
        char_count = 0
        preview_parts: List[str] = []
        preview_len = 0
        with path.open("r", encoding="utf-8", errors="ignore") as handle:
            for raw_line in handle:
                line_count += 1
                char_count += len(raw_line)
                if preview_len >= preview_chars:
                    continue
                remain = preview_chars - preview_len
                piece = raw_line[:remain]
                preview_parts.append(piece)
                preview_len += len(piece)
        return line_count, char_count, "".join(preview_parts)

    @staticmethod
    def _large_file_read_message(path_key: str, *, line_count: int, char_count: int, preview: str) -> str:
        preview_text = preview.strip() or "(no preview)"
        normalized_path = str(path_key or "").replace("\\", "/").strip()
        first_chunk_end = min(max(80, min(line_count, 120)), line_count)
        search_hint = f"search_file_content(content=\"<keyword>\", parent_path=\"{str(PurePosixPath(normalized_path).parent) or '.'}\")"
        return (
            "[read_file guarded]\n"
            f"path: {path_key}\n"
            f"line_count: {line_count}\n"
            f"char_count: {char_count}\n"
            "hint: large file; do not retry full read\n"
            "next:\n"
            f"- read_file(path=\"{normalized_path}\", start_line=1, end_line={first_chunk_end}, with_line_numbers=true)\n"
            f"- read_file(path=\"{normalized_path}\", line=<known_line>, context_lines=40, with_line_numbers=true)\n"
            f"- {search_hint}\n\n"
            "preview:\n"
            f"{_truncate_text(preview_text, limit=READ_FILE_PREVIEW_MAX_CHARS)}"
        )

    @staticmethod
    def _file_not_found_message(path_key: str) -> str:
        normalized_path = str(path_key or "").replace("\\", "/").strip()
        pure_path = PurePosixPath(normalized_path or ".")
        file_name = pure_path.name or normalized_path or "."
        parent_path = str(pure_path.parent).replace("\\", "/")
        if parent_path in {"", "."}:
            parent_path = "."
        return (
            f"Read file <{path_key}> failed: FileNotFound\n"
            "[retry advice]\n"
            "- 先找准路径\n"
            f"- 可用 list_files(path=\"{parent_path}\") 或 search_file_name(file=\"{file_name}\", parent_path=\"{parent_path}\")"
        )

    @staticmethod
    def _search_file_content_no_result_text(
        *,
        query: str,
        attempted_terms: List[str],
        parent_path: str,
        file_pattern: str,
    ) -> str:
        retry_parent = str(parent_path or ".").strip() or "."
        retry_pattern = str(file_pattern or "*").strip() or "*"
        attempted = " | ".join(attempted_terms) or query
        return (
            f"No matches found for <{query}>\n"
            "[retry advice]\n"
            "- 先缩短关键词，或拆成更小的中文短语继续搜\n"
            f"- attempted_terms: {attempted}\n"
            f"- 保持 parent_path={retry_parent} 和 file_pattern={retry_pattern}，不要发散到其他目录"
        )

    @staticmethod
    def _count_by_status(items: List[Dict[str, Any]]) -> Dict[str, int]:
        counts: Dict[str, int] = {}
        for item in items:
            status = str(item.get("status") or "").strip() or "unknown"
            counts[status] = counts.get(status, 0) + 1
        return counts

    @classmethod
    def _read_overall_status(cls, items: List[Dict[str, Any]]) -> str:
        if not items:
            return "empty"
        counts = cls._count_by_status(items)
        if counts.get("success"):
            if len(counts) == 1:
                return "success"
            return "partial"
        if counts.get("guarded"):
            return "guarded"
        if counts.get("dedup"):
            return "dedup"
        if counts.get("missing") or counts.get("error"):
            return "error"
        return "empty"

    @staticmethod
    def _read_summary_message(items: List[Dict[str, Any]]) -> str:
        counts = FileTools._count_by_status(items)
        total = len(items)
        if total <= 0:
            return "read 0 files"
        if counts.get("success") == total:
            return f"read {total} file(s)"
        fragments = [f"{name}={value}" for name, value in sorted(counts.items()) if value]
        return f"read {total} file(s): " + ", ".join(fragments)

    @staticmethod
    def _read_next_suggestions(item: Dict[str, Any]) -> List[str]:
        path = str(item.get("path") or "").strip().replace("\\", "/")
        if not path:
            return []
        status = str(item.get("status") or "").strip()
        try:
            start_line = int(item.get("start_line", 0) or 0)
        except Exception:
            start_line = 0
        try:
            end_line = int(item.get("end_line", 0) or 0)
        except Exception:
            end_line = 0
        try:
            line_count = int(item.get("line_count", 0) or 0)
        except Exception:
            line_count = 0

        suggestions: List[str] = []
        if status == "guarded":
            next_end = min(max(80, min(line_count, 120)), line_count) if line_count > 0 else 120
            suggestions.append(
                f"read_file(path=\"{path}\", start_line=1, end_line={next_end}, with_line_numbers=true)"
            )
            suggestions.append(
                f"read_file(path=\"{path}\", line=<known_line>, context_lines=40, with_line_numbers=true)"
            )
            suggestions.append(
                f"search_file_content(content=\"<keyword>\", parent_path=\"{str(PurePosixPath(path).parent) or '.'}\")"
            )
            return suggestions
        if status == "success" and line_count > 0 and end_line > 0 and end_line < line_count:
            next_start = end_line + 1
            next_end = min(line_count, end_line + max(80, end_line - max(start_line, 1) + 1))
            suggestions.append(
                f"read_file(path=\"{path}\", start_line={next_start}, end_line={next_end}, with_line_numbers=true)"
            )
        if status == "dedup":
            suggestions.append("reuse earlier read result from recent_files/artifact instead of reading again")
        if status == "missing":
            suggestions.append(
                f"search_file_name(file=\"{PurePosixPath(path).name}\", parent_path=\"{str(PurePosixPath(path).parent) or '.'}\")"
            )
        return suggestions

    @staticmethod
    def _read_stdout(items: List[Dict[str, Any]]) -> str:
        sections: List[str] = []
        for item in items:
            path = str(item.get("path") or "").strip()
            status = str(item.get("status") or "").strip()
            message = str(item.get("message") or "").strip()
            preview = str(item.get("preview") or "").strip()
            if status == "guarded":
                body = message
                if preview:
                    body = f"{body}\n\npreview:\n{preview}"
                sections.append(body.strip())
                continue
            if status == "missing":
                sections.append(message)
                continue
            if status in {"dedup", "skipped", "error"}:
                prefix = f"[file] {path}\n" if path else ""
                sections.append((prefix + message).strip())
        return "\n\n".join([section for section in sections if section]).strip()

    def _replace_text(self, path: Path, source: str, target: str, count: int, *, scope: WorkspaceScope, kind: str) -> str:
        rel_path = self._relative(scope, path)
        if not path.exists() or not path.is_file():
            return self._error(
                kind=kind,
                message=f"file not found: {rel_path}",
                error_code="file_not_found",
                data={"path": rel_path},
            )
        if not source:
            return self._error(
                kind=kind,
                message="source is required",
                error_code="missing_source",
                data={"path": rel_path},
            )
        guard_message = self._guard_before_write(path=path, operation="edit")
        if guard_message:
            return self._error(
                kind=kind,
                message=guard_message,
                exit_code=1,
                error_code="guard_blocked",
                data={"path": rel_path},
            )

        content = path.read_text(encoding="utf-8", errors="ignore")
        hit_count = content.count(source)
        if hit_count <= 0:
            return self._error(
                kind=kind,
                message="source text not found",
                exit_code=1,
                error_code="source_not_found",
                data={"path": rel_path, "source": source},
            )

        if count > 0:
            next_content = content.replace(source, target, count)
            replaced = min(hit_count, count)
        else:
            next_content = content.replace(source, target)
            replaced = hit_count

        path.write_text(next_content, encoding="utf-8")
        if self.file_runtime is not None:
            self.file_runtime.state.record_write(
                path=str(path),
                content=next_content,
                timestamp_ms=self._mtime_ms(path),
                source="edit",
            )
        stdout = f"replaced text in {rel_path}; replaced_count={replaced}"
        return self._success(
            kind=kind,
            message="replaced text",
            stdout=stdout,
            data={
                "path": rel_path,
                "replaced_count": replaced,
                "source_chars": len(source),
                "target_chars": len(target),
            },
        )

    def _replace_file_lines(
        self,
        path: Path,
        *,
        content: str,
        start_line: int,
        end_line: Any,
        scope: WorkspaceScope,
        kind: str,
    ) -> str:
        rel_path = self._relative(scope, path)
        guard_message = self._guard_before_write(path=path, operation="edit")
        if guard_message and path.exists():
            return self._error(
                kind=kind,
                message=guard_message,
                exit_code=1,
                error_code="guard_blocked",
                data={"path": rel_path},
            )
        if path.exists():
            lines = path.read_text(encoding="utf-8", errors="ignore").splitlines(keepends=True)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            lines = []

        insert_text = str(content or "")
        if insert_text and not insert_text.endswith("\n"):
            insert_text += "\n"
        total_lines = len(lines)

        if start_line == 0:
            new_lines = [insert_text] + lines
            op = "inserted at beginning"
            actual_end = 0
        elif start_line == -1:
            new_lines = lines + [insert_text]
            op = "appended at end"
            actual_end = total_lines
        else:
            if end_line is None:
                return self._error(
                    kind=kind,
                    message="end_line is required when start_line is not 0 or -1",
                    error_code="missing_end_line",
                    data={"path": rel_path},
                )
            start_line = int(start_line)
            end_line = int(end_line)
            if start_line < 1 or start_line > total_lines + 1:
                return self._error(
                    kind=kind,
                    message=f"start_line {start_line} is out of range (file has {total_lines} lines)",
                    error_code="line_out_of_range",
                    data={"path": rel_path},
                )
            if end_line < start_line:
                return self._error(
                    kind=kind,
                    message=f"end_line {end_line} must be >= start_line {start_line}",
                    error_code="invalid_line_range",
                    data={"path": rel_path},
                )
            start_idx = start_line - 1
            end_idx = end_line
            new_lines = lines[:start_idx] + [insert_text] + lines[end_idx:]
            op = f"replaced lines {start_line}-{end_line}"
            actual_end = end_line

        updated_text = "".join(new_lines)
        path.write_text(updated_text, encoding="utf-8")
        if self.file_runtime is not None:
            self.file_runtime.state.record_write(
                path=str(path),
                content=updated_text,
                timestamp_ms=self._mtime_ms(path),
                source="edit",
            )
        stdout = f"{op} in file <{rel_path}>"
        return self._success(
            kind=kind,
            message=op,
            stdout=stdout,
            data={
                "path": rel_path,
                "start_line": start_line,
                "end_line": actual_end,
                "content_chars": len(content or ""),
                "result_line_count": len(updated_text.splitlines()),
            },
        )

    def _reject_overbroad_search_root(self, scope: WorkspaceScope, base: Path, *, kind: str) -> Optional[str]:
        """Block accidental full-disk / whole-home scans outside the workspace.

        Allowed: project dirs, Downloads/Documents, or other concrete folders from the task.
        Rejected: /, /home, /Users, /root, and bare user homes like /home/<user>.
        """
        try:
            resolved = base.resolve()
        except Exception:
            return None
        try:
            resolved.relative_to(scope.root.resolve())
            return None  # inside workspace: ok
        except Exception:
            pass

        text = str(resolved)
        anchor = str(resolved.anchor or "")
        try:
            relative_parts = resolved.relative_to(Path(anchor)).parts if anchor else resolved.parts
        except Exception:
            relative_parts = resolved.parts
        folded_parts = [str(part).casefold() for part in relative_parts]
        top = folded_parts[0] if folded_parts else ""

        # Work on both POSIX and Windows.  On Windows an input such as `/home`
        # resolves to `C:\\home`, so checking only for a leading `/` silently
        # allowed a drive-wide recursive scan.
        is_fs_root = not relative_parts or resolved.parent == resolved
        is_home_container = len(folded_parts) == 1 and top in {"home", "users", "root"}
        # Bare user home (/home/alice, /Users/bob, C:\Users\alice) is still too
        # wide for rglob. Also block the actual current home even if its layout
        # does not use one of those conventional container names.
        is_bare_user_home = (
            len(folded_parts) == 2
            and top in {"home", "users"}
            and bool(folded_parts[1])
        )
        try:
            is_bare_user_home = is_bare_user_home or resolved == Path.home().resolve()
        except Exception:
            pass

        if is_fs_root or is_home_container or is_bare_user_home:
            return self._error(
                kind=kind,
                message=(
                    f"parent_path too broad: {resolved}. "
                    "Provide a narrower directory from the task "
                    "(project folder, Downloads, Documents, Desktop, etc.). "
                    "Full-disk or whole-home scans are not allowed; ask the user for a search_root."
                ),
                error_code="parent_path_too_broad",
                data={"parent_path": text},
            )
        return None

    def _search_file_name(self, scope: WorkspaceScope, *, file: str, parent_path: str) -> str:
        fixed_candidates = self._fixed_policy_read_candidates(scope, parent_path=parent_path or ".")
        if fixed_candidates is None:
            base = self._resolve_tool_path(
                scope,
                parent_path or ".",
                default_to_root=True,
                tool_name="search_file_name",
            )
        else:
            base = None
        if fixed_candidates is None and base is not None:
            blocked = self._reject_overbroad_search_root(scope, base, kind="search_file_name")
            if blocked:
                return blocked
        if fixed_candidates is None and (not base.exists() or not base.is_dir()):
            return self._error(
                kind="search_file_name",
                message=f"parent_path not found: {self._relative(scope, base)}",
                error_code="path_not_found",
                data={"query": str(file or ""), "parent_path": self._relative(scope, base)},
            )

        query = str(file or "")
        use_regex = False
        pattern = None
        if query:
            try:
                pattern = re.compile(query)
                use_regex = True
            except re.error:
                use_regex = False

        matched: List[str] = []
        truncated = False
        iterable = fixed_candidates if fixed_candidates is not None else base.rglob("*")
        for item in iterable:
            if not item.is_file():
                continue
            name = item.name
            if not query:
                hit = True
            elif use_regex:
                hit = bool(pattern.search(name)) if pattern is not None else False
            else:
                hit = query in name
            if not hit:
                continue
            matched.append(self._relative(scope, item))
            if len(matched) >= PATH_DISCOVERY_MAX_RESULTS:
                truncated = True
                break

        ordered = sorted(matched)
        follow_up = ""
        stdout_lines: List[str] = []
        if ordered:
            stdout_lines.extend(ordered)
            if len(ordered) == 1:
                follow_up = f"read_file(path=\"{ordered[0]}\")"
                stdout_lines.extend(["[follow-up]", f"- 继续 {follow_up}"])
            if truncated:
                stdout_lines.append(
                    f"[path discovery truncated] reached {PATH_DISCOVERY_MAX_RESULTS} results"
                )
            return self._success(
                kind="search_file_name",
                message=f"found {len(ordered)} path(s)",
                stdout="\n".join(stdout_lines).strip(),
                status="success",
                data={
                    "query": query,
                    "parent_path": (
                        self._normalize_tool_path_input(parent_path or ".") or "."
                        if fixed_candidates is not None
                        else self._relative(scope, base)
                    ),
                    "paths": ordered,
                    "truncated": truncated,
                    "follow_up": follow_up,
                },
            )

        return self._success(
            kind="search_file_name",
            message="no matching path",
            stdout=f"No files found matching pattern <{query or '*'}>",
            status="no_result",
            data={
                "query": query,
                "parent_path": (
                    self._normalize_tool_path_input(parent_path or ".") or "."
                    if fixed_candidates is not None
                    else self._relative(scope, base)
                ),
                "paths": [],
                "truncated": False,
                "follow_up": "",
            },
        )

    def _search_file_content(
        self,
        scope: WorkspaceScope,
        *,
        content: str,
        parent_path: str,
        file_pattern: str,
        context_lines: int,
    ) -> str:
        fixed_candidates = self._fixed_policy_read_candidates(scope, parent_path=parent_path or ".")
        if fixed_candidates is None:
            base = self._resolve_tool_path(
                scope,
                parent_path or ".",
                default_to_root=True,
                tool_name="search_file_content",
            )
        else:
            base = None
        if fixed_candidates is None and base is not None:
            blocked = self._reject_overbroad_search_root(scope, base, kind="search_file_content")
            if blocked:
                return blocked
        if fixed_candidates is None and (not base.exists() or not base.is_dir()):
            return self._error(
                kind="search_file_content",
                message=f"parent_path not found: {self._relative(scope, base)}",
                error_code="path_not_found",
                data={
                    "query": str(content or ""),
                    "parent_path": self._relative(scope, base),
                    "file_pattern": str(file_pattern or "*"),
                },
            )
        if not content:
            return self._error(
                kind="search_file_content",
                message="content is required",
                error_code="missing_query",
                data={"parent_path": self._relative(scope, base)},
            )

        file_pattern = str(file_pattern or "*")
        context_lines = max(0, int(context_lines or 0))

        def _search_once(term: str) -> Tuple[List[Dict[str, Any]], bool]:
            use_regex = False
            regex = None
            try:
                regex = re.compile(term)
                use_regex = True
            except re.error:
                use_regex = False

            hits: List[Dict[str, Any]] = []
            truncated_local = False
            iterable = fixed_candidates if fixed_candidates is not None else base.rglob("*")
            for item in iterable:
                if not item.is_file():
                    continue
                if not fnmatch.fnmatch(item.name, file_pattern):
                    continue
                lines = item.read_text(encoding="utf-8", errors="ignore").splitlines()
                for idx, line in enumerate(lines, start=1):
                    if use_regex:
                        hit = bool(regex.search(line)) if regex is not None else False
                    else:
                        hit = term in line
                    if not hit:
                        continue
                    start = max(1, idx - context_lines)
                    end = min(len(lines), idx + context_lines)
                    snippet_lines: List[str] = []
                    for line_no in range(start, end + 1):
                        prefix = "> " if line_no == idx else "  "
                        snippet_lines.append(f"{prefix}{line_no:4d} | {lines[line_no - 1]}")
                    hits.append(
                        {
                            "path": self._relative(scope, item),
                            "line": idx,
                            "summary": "\n".join(snippet_lines).strip(),
                        }
                    )
                    if len(hits) >= SEARCH_FILE_CONTENT_MAX_MATCHES:
                        truncated_local = True
                        break
                if truncated_local:
                    break
            return hits, truncated_local

        attempted_terms = self._build_search_fallback_terms(content)
        if not attempted_terms:
            attempted_terms = [str(content or "").strip()]

        for attempt_index, term in enumerate(attempted_terms, start=1):
            hits, truncated = _search_once(term)
            if not hits:
                continue
            stdout_lines = [f"found {len(hits)} match(es)"]
            if attempt_index > 1:
                stdout_lines.insert(0, f"[search_file_content fallback] used_term: {term}")
                stdout_lines.insert(1, f"attempted_terms: {' | '.join(attempted_terms[:attempt_index])}")
            if truncated:
                stdout_lines.append(
                    f"[search_file_content truncated] reached {SEARCH_FILE_CONTENT_MAX_MATCHES} matches"
                )
            return self._success(
                kind="search_file_content",
                message=f"found {len(hits)} match(es)",
                stdout="\n".join(stdout_lines).strip(),
                status="success",
                data={
                    "query": content,
                    "parent_path": (
                        self._normalize_tool_path_input(parent_path or ".") or "."
                        if fixed_candidates is not None
                        else self._relative(scope, base)
                    ),
                    "file_pattern": file_pattern,
                    "attempted_terms": attempted_terms[:attempt_index],
                    "used_term": term,
                    "truncated": truncated,
                    "hits": hits,
                },
            )

        no_result_text = self._search_file_content_no_result_text(
            query=content,
            attempted_terms=attempted_terms,
            parent_path=(
                self._normalize_tool_path_input(parent_path or ".") or "."
                if fixed_candidates is not None
                else self._relative(scope, base)
            ),
            file_pattern=file_pattern,
        )
        return self._success(
            kind="search_file_content",
            message="no match",
            stdout=no_result_text,
            status="no_result",
            data={
                "query": content,
                "parent_path": (
                    self._normalize_tool_path_input(parent_path or ".") or "."
                    if fixed_candidates is not None
                    else self._relative(scope, base)
                ),
                "file_pattern": file_pattern,
                "attempted_terms": attempted_terms,
                "used_term": "",
                "truncated": False,
                "hits": [],
            },
        )

    def _read_file(self, scope: WorkspaceScope, tool_args: dict) -> str:
        paths = self._resolve_read_paths(tool_args, scope)
        if len(paths) > READ_FILE_MAX_BATCH_FILES:
            raise ValueError(f"read_file supports at most {READ_FILE_MAX_BATCH_FILES} files per call")

        start_line, end_line, use_range = self._normalize_read_window(tool_args)
        with_line_numbers = bool(tool_args.get("with_line_numbers", True))
        if use_range and len(paths) != 1:
            raise ValueError("range read supports a single file per call")

        items: List[Dict[str, Any]] = []
        total_output_chars = 0

        for file_path in paths:
            rel_path = self._relative(scope, file_path)
            if not file_path.exists() or not file_path.is_file():
                items.append(
                    {
                        "path": rel_path,
                        "status": "missing",
                        "message": self._file_not_found_message(rel_path),
                        "preview": "",
                        "content": "",
                        "start_line": 0,
                        "end_line": 0,
                        "line_count": 0,
                        "char_count": 0,
                        "is_partial_view": False,
                        "with_line_numbers": with_line_numbers,
                    }
                )
                items[-1]["next"] = self._read_next_suggestions(items[-1])
                continue

            timestamp_ms = self._mtime_ms(file_path)
            read_offset = start_line if use_range else None
            read_limit = (
                max(1, int(end_line) - int(start_line) + 1)
                if use_range and end_line is not None
                else None
            )
            if (
                self.file_runtime is not None
                and self.file_runtime.state.should_dedup_read(
                    path=str(file_path),
                    timestamp_ms=timestamp_ms,
                    offset=read_offset,
                    limit=read_limit,
                )
            ):
                items.append(
                    {
                        "path": rel_path,
                        "status": "dedup",
                        "message": "File unchanged since last read. Reuse the earlier result.",
                        "preview": "",
                        "content": "",
                        "start_line": start_line if use_range else 1,
                        "end_line": int(end_line or 0) if use_range else 0,
                        "line_count": 0,
                        "char_count": 0,
                        "is_partial_view": False,
                        "with_line_numbers": with_line_numbers,
                    }
                )
                items[-1]["next"] = self._read_next_suggestions(items[-1])
                continue

            if use_range:
                read_result = self._read_file_window(
                    file_path,
                    start_line=start_line,
                    end_line=end_line,
                    with_line_numbers=with_line_numbers,
                )
                raw_text = str(read_result.get("raw_text") or "")
                display_text = str(read_result.get("display_text") or "")
                if self.file_runtime is not None:
                    self.file_runtime.state.record_read(
                        path=str(file_path),
                        content=raw_text,
                        timestamp_ms=timestamp_ms,
                        offset=read_offset,
                        limit=read_limit,
                        is_partial_view=False,
                        source="read",
                    )
                remaining = READ_FILE_BATCH_OUTPUT_MAX_CHARS - total_output_chars
                if remaining <= 0:
                    items.append(
                        {
                            "path": rel_path,
                            "status": "skipped",
                            "message": "[read_file skipped] batch output budget exhausted; 请分多次读取。",
                            "preview": "",
                            "content": "",
                            "start_line": int(read_result.get("start_line", 0) or 0),
                            "end_line": int(read_result.get("end_line", 0) or 0),
                            "line_count": int(read_result.get("total_lines", 0) or 0),
                            "char_count": int(read_result.get("char_count", 0) or 0),
                            "is_partial_view": True,
                            "with_line_numbers": with_line_numbers,
                        }
                    )
                    items[-1]["next"] = self._read_next_suggestions(items[-1])
                    continue
                if len(display_text) > remaining:
                    clipped = max(200, remaining - 80)
                    display_text = _truncate_text(display_text, limit=clipped) + "\n\n...[batch output limit reached]"
                total_output_chars += len(display_text)
                items.append(
                    {
                        "path": rel_path,
                        "status": "success",
                        "message": "read file range",
                        "preview": "",
                        "content": display_text,
                        "start_line": int(read_result.get("start_line", 0) or 0),
                        "end_line": int(read_result.get("end_line", 0) or 0),
                        "line_count": int(read_result.get("total_lines", 0) or 0),
                        "char_count": int(read_result.get("char_count", 0) or 0),
                        "is_partial_view": True,
                        "with_line_numbers": with_line_numbers,
                    }
                )
                items[-1]["next"] = self._read_next_suggestions(items[-1])
                continue

            line_count, char_count, preview = self._scan_file_stats_and_preview(file_path)
            if line_count > READ_FILE_SMALL_FILE_MAX_LINES or char_count > READ_FILE_SMALL_FILE_MAX_CHARS:
                guard_message = self._large_file_read_message(
                    rel_path,
                    line_count=line_count,
                    char_count=char_count,
                    preview=preview,
                )
                if self.file_runtime is not None:
                    self.file_runtime.state.record_read(
                        path=str(file_path),
                        content=preview,
                        timestamp_ms=timestamp_ms,
                        offset=None,
                        limit=None,
                        is_partial_view=True,
                        source="guarded_preview",
                    )
                items.append(
                    {
                        "path": rel_path,
                        "status": "guarded",
                        "message": guard_message,
                        "preview": _truncate_text(preview, limit=READ_FILE_PREVIEW_MAX_CHARS),
                        "content": _truncate_text(preview, limit=READ_FILE_PREVIEW_MAX_CHARS),
                        "start_line": 1 if line_count > 0 else 0,
                        "end_line": min(max(80, min(line_count, 120)), line_count) if line_count > 0 else 0,
                        "line_count": line_count,
                        "char_count": char_count,
                        "is_partial_view": True,
                        "with_line_numbers": with_line_numbers,
                    }
                )
                items[-1]["next"] = self._read_next_suggestions(items[-1])
                continue

            read_result = self._read_file_window(
                file_path,
                start_line=0,
                end_line=None,
                with_line_numbers=with_line_numbers,
            )
            raw_text = str(read_result.get("raw_text") or "")
            display_text = str(read_result.get("display_text") or "")
            if self.file_runtime is not None:
                self.file_runtime.state.record_read(
                    path=str(file_path),
                    content=raw_text,
                    timestamp_ms=timestamp_ms,
                    offset=None,
                    limit=None,
                    is_partial_view=False,
                    source="read",
                )
            remaining = READ_FILE_BATCH_OUTPUT_MAX_CHARS - total_output_chars
            if remaining <= 0:
                items.append(
                    {
                        "path": rel_path,
                        "status": "skipped",
                        "message": "[read_file skipped] batch output budget exhausted; 请分多次读取。",
                        "preview": "",
                        "content": "",
                        "start_line": 1 if line_count > 0 else 0,
                        "end_line": line_count,
                        "line_count": line_count,
                        "char_count": char_count,
                        "is_partial_view": True,
                        "with_line_numbers": with_line_numbers,
                    }
                )
                items[-1]["next"] = self._read_next_suggestions(items[-1])
                continue
            if len(display_text) > remaining:
                clipped = max(200, remaining - 80)
                display_text = _truncate_text(display_text, limit=clipped) + "\n\n...[batch output limit reached]"
            total_output_chars += len(display_text)
            items.append(
                {
                    "path": rel_path,
                    "status": "success",
                    "message": "read file",
                    "preview": "",
                    "content": display_text,
                    "start_line": 1 if line_count > 0 else 0,
                    "end_line": line_count,
                    "line_count": line_count,
                    "char_count": char_count,
                    "is_partial_view": False,
                    "with_line_numbers": with_line_numbers,
                }
            )
            items[-1]["next"] = self._read_next_suggestions(items[-1])

        status = self._read_overall_status(items)
        message = self._read_summary_message(items)
        stdout = self._read_stdout(items)
        return self._success(
            kind="read_file",
            message=message,
            stdout=stdout,
            status=status,
            data={"files": items},
        )

    @staticmethod
    def _bounded_int(value: Any, *, default: int, minimum: int, maximum: int) -> int:
        try:
            number = int(value)
        except Exception:
            number = default
        return max(minimum, min(maximum, number))

    def _extract_file_text(self, scope: WorkspaceScope, tool_args: dict) -> str:
        file_path = self._resolve_tool_path(
            scope,
            tool_args.get("path"),
            default_to_root=False,
            tool_name="extract_file_text",
        )
        rel_path = self._relative(scope, file_path)
        if not file_path.exists() or not file_path.is_file():
            return self._error(
                kind="extract_file_text",
                message=self._file_not_found_message(rel_path),
                error_code="file_not_found",
                data={"path": rel_path},
            )

        max_chars = self._bounded_int(
            tool_args.get("max_chars"),
            default=EXTRACT_FILE_TEXT_DEFAULT_MAX_CHARS,
            minimum=200,
            maximum=EXTRACT_FILE_TEXT_MAX_CHARS,
        )
        max_bytes = self._bounded_int(
            tool_args.get("max_bytes"),
            default=EXTRACT_FILE_TEXT_DEFAULT_MAX_BYTES,
            minimum=1024,
            maximum=EXTRACT_FILE_TEXT_MAX_BYTES,
        )
        from server.app.core_tool.file.file_agent.tools.file_text_reader import read_file_text

        text, source = read_file_text(file_path, max_chars=max_chars, max_bytes=max_bytes)
        content = str(text or "").strip()
        source_text = str(source or "").strip() or "unknown"
        status = "success" if source_text.startswith("file:") and content else source_text
        message = "extracted file text" if status == "success" else f"extract file text: {source_text}"

        return self._success(
            kind="extract_file_text",
            message=message,
            stdout=content,
            status=status,
            data={
                "path": rel_path,
                "source": source_text,
                "content_chars": len(content),
                "max_chars": max_chars,
                "max_bytes": max_bytes,
                "supported_summary": "text, PDF, Word, Excel, PowerPoint, images; OCR/vision required for scanned PDF and image-only files",
            },
        )

    def _list_files(self, scope: WorkspaceScope, *, base_path: str, glob_pattern: str) -> str:
        fixed_candidates = self._fixed_policy_read_candidates(scope, parent_path=base_path or ".")
        if fixed_candidates is None:
            base = self._resolve_tool_path(
                scope,
                base_path or ".",
                default_to_root=True,
                tool_name="list_files",
            )
        else:
            base = None
        if fixed_candidates is None and base.is_file():
            rel_path = self._relative(scope, base)
            return self._success(
                kind="list_files",
                message="found 1 path",
                stdout=rel_path,
                status="success",
                data={
                    "query": str(glob_pattern or "*"),
                    "parent_path": self._relative(scope, base.parent),
                    "paths": [rel_path],
                    "truncated": False,
                    "follow_up": f"read_file(path=\"{rel_path}\")",
                },
            )
        if fixed_candidates is None and base is not None:
            blocked = self._reject_overbroad_search_root(scope, base, kind="list_files")
            if blocked:
                return blocked
        if fixed_candidates is None and (not base.exists() or not base.is_dir()):
            return self._error(
                kind="list_files",
                message=f"path not found: {self._relative(scope, base)}",
                error_code="path_not_found",
                data={"parent_path": self._relative(scope, base)},
            )

        lines: List[str] = []
        truncated = False
        iterable = fixed_candidates if fixed_candidates is not None else sorted(base.rglob("*"))
        normalized_pattern = str(glob_pattern or "*").strip().replace("\\", "/") or "*"
        for item in iterable:
            if not item.is_file():
                continue
            if fixed_candidates is None and base is not None:
                try:
                    match_path = item.relative_to(base).as_posix()
                except ValueError:
                    match_path = self._relative(scope, item).replace("\\", "/")
            else:
                match_path = self._relative(scope, item).replace("\\", "/")
            matches_pattern = normalized_pattern in {"*", "**", "**/*"} or any(
                (
                    fnmatch.fnmatch(item.name, normalized_pattern),
                    fnmatch.fnmatch(match_path, normalized_pattern),
                )
            )
            if not matches_pattern:
                continue
            lines.append(self._relative(scope, item))
            if len(lines) >= PATH_DISCOVERY_MAX_RESULTS:
                truncated = True
                break

        stdout_lines = list(lines)
        if truncated:
            stdout_lines.append(f"[path discovery truncated] reached {PATH_DISCOVERY_MAX_RESULTS} results")
        status = "success" if lines else "no_result"
        message = f"found {len(lines)} path(s)" if lines else "no matching path"
        parent_display = (
            self._normalize_tool_path_input(base_path or ".") or "."
            if fixed_candidates is not None
            else self._relative(scope, base)
        )
        stdout = "\n".join(stdout_lines).strip() if stdout_lines else f"No files found under <{parent_display}>"
        return self._success(
            kind="list_files",
            message=message,
            stdout=stdout,
            status=status,
            data={
                "query": str(glob_pattern or "*"),
                "parent_path": (
                    self._normalize_tool_path_input(base_path or ".") or "."
                    if fixed_candidates is not None
                    else self._relative(scope, base)
                ),
                "paths": lines,
                "truncated": truncated,
                "follow_up": "",
            },
        )

    def _copy_into_workspace(self, scope: WorkspaceScope, tool_args: dict) -> str:
        source = self._resolve_tool_path(
            scope,
            tool_args.get("source"),
            default_to_root=False,
            tool_name="copy_into_workspace_source",
        )
        if not source.exists() or not source.is_file():
            raise ValueError(f"source file not found: {source}")
        dest_raw = str(tool_args.get("dest") or "").strip()
        if not dest_raw:
            dest_raw = source.name
        dest = self._resolve_tool_path(
            scope,
            dest_raw,
            default_to_root=False,
            tool_name="copy_into_workspace",
        )
        if not scope.is_within(dest):
            raise ValueError(f"destination must be inside workspace: {dest}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(source), str(dest))
        rel_dest = self._relative(scope, dest)
        return self._success(
            kind="copy_into_workspace",
            message="copied into workspace",
            stdout=f"copied {source} -> {rel_dest}",
            data={
                "source": str(source),
                "dest": rel_dest,
            },
        )

    def _search_warehouse(self, tool_args: dict) -> str:
        from server.app.core_tool.file.file_agent.tools.file_tools import smart_find_file

        query = str(tool_args.get("query") or "").strip()
        if not query:
            raise ValueError("query is required")
        limit = max(1, min(int(tool_args.get("limit") or 8), 20))
        result = smart_find_file(
            query,
            result_limit=limit,
            recall_limit=max(limit, 16),
            record_usage=False,
        )
        files = [item for item in list(result.get("files") or []) if isinstance(item, dict)]
        return self._success(
            kind="search_warehouse",
            message=str(result.get("message") or f"found {len(files)} warehouse files"),
            stdout="\n".join(
                f"{item.get('file_path')}\t{item.get('file_name')}\t{item.get('summary', '')}"
                for item in files
            ),
            data={
                "query": query,
                "count": len(files),
                "search_method": result.get("search_method"),
                "files": files,
            },
        )

    def _move_into_workspace(self, scope: WorkspaceScope, tool_args: dict) -> str:
        source = self._resolve_tool_path(
            scope,
            tool_args.get("source"),
            default_to_root=False,
            tool_name="copy_into_workspace_source",
        )
        if not source.exists() or not source.is_file():
            raise ValueError(f"source file not found: {source}")
        dest_raw = str(tool_args.get("dest") or source.name).strip() or source.name
        dest = self._resolve_tool_path(
            scope,
            dest_raw,
            default_to_root=False,
            tool_name="move_into_workspace",
        )
        if not scope.is_within(dest):
            raise ValueError(f"destination must be inside workspace: {dest}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(source), str(dest))
        rel_dest = self._relative(scope, dest)
        return self._success(
            kind="move_into_workspace",
            message="moved into workspace",
            stdout=f"moved {source} -> {rel_dest}",
            data={"source": str(source), "dest": rel_dest},
        )

    async def call_tool(self, server_name: str, *, tool_name: str, tool_args: dict) -> str:
        del server_name
        scope = self._scope()
        try:
            if tool_name == "search_warehouse":
                return self._search_warehouse(tool_args)

            if tool_name == "move_into_workspace":
                return self._move_into_workspace(scope, tool_args)

            if tool_name == "copy_into_workspace":
                return self._copy_into_workspace(scope, tool_args)

            if tool_name == "write_file":
                target = self._resolve_tool_path(
                    scope,
                    tool_args.get("path"),
                    default_to_root=False,
                    tool_name="write_file",
                )
                guard_message = self._guard_before_write(path=target, operation="write")
                rel_path = self._relative(scope, target)
                if guard_message:
                    return self._error(
                        kind="write_file",
                        message=guard_message,
                        exit_code=1,
                        error_code="guard_blocked",
                        data={"path": rel_path},
                    )
                content = str(tool_args.get("content", ""))
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
                if self.file_runtime is not None:
                    self.file_runtime.state.record_write(
                        path=str(target),
                        content=content,
                        timestamp_ms=self._mtime_ms(target),
                        source="write",
                    )
                return self._success(
                    kind="write_file",
                    message="wrote file",
                    stdout=f"wrote file: {rel_path}",
                    data={"path": rel_path, "content_chars": len(content)},
                )

            if tool_name == "append_file":
                target = self._resolve_tool_path(
                    scope,
                    tool_args.get("path"),
                    default_to_root=False,
                    tool_name="append_file",
                )
                guard_message = self._guard_before_write(path=target, operation="append")
                rel_path = self._relative(scope, target)
                if guard_message:
                    return self._error(
                        kind="append_file",
                        message=guard_message,
                        exit_code=1,
                        error_code="guard_blocked",
                        data={"path": rel_path},
                    )
                content = str(tool_args.get("content", ""))
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("a", encoding="utf-8") as handle:
                    handle.write(content)
                merged = target.read_text(encoding="utf-8", errors="ignore")
                if self.file_runtime is not None:
                    self.file_runtime.state.record_write(
                        path=str(target),
                        content=merged,
                        timestamp_ms=self._mtime_ms(target),
                        source="append",
                    )
                return self._success(
                    kind="append_file",
                    message="appended file",
                    stdout=f"appended file: {rel_path}",
                    data={
                        "path": rel_path,
                        "content_chars": len(content),
                        "total_chars": len(merged),
                    },
                )

            if tool_name == "read_file":
                return self._read_file(scope, tool_args)

            if tool_name == "extract_file_text":
                return self._extract_file_text(scope, tool_args)

            if tool_name == "list_files":
                glob_pattern = str(tool_args.get("glob") or tool_args.get("file_pattern") or "*").strip() or "*"
                base_path = str(tool_args.get("path") or ".")
                return self._list_files(scope, base_path=base_path, glob_pattern=glob_pattern)

            if tool_name in {"delete_path", "delete_file_or_dir"}:
                target = self._resolve_tool_path(
                    scope,
                    tool_args.get("path"),
                    default_to_root=False,
                    tool_name=tool_name,
                )
                rel_path = self._relative(scope, target)
                if target.resolve() == scope.root:
                    return self._error(
                        kind=tool_name,
                        message="refuse to delete workspace root",
                        error_code="forbidden_path",
                        data={"path": rel_path},
                    )
                if not target.exists():
                    return self._error(
                        kind=tool_name,
                        message=f"path not found: {rel_path}",
                        error_code="path_not_found",
                        data={"path": rel_path},
                    )
                recursive = bool(tool_args.get("recursive", False))
                if tool_name == "delete_file_or_dir":
                    recursive = True
                is_dir = target.is_dir()
                if is_dir:
                    if not recursive:
                        return self._error(
                            kind=tool_name,
                            message="target is a directory; set recursive=true",
                            error_code="recursive_required",
                            data={"path": rel_path},
                        )
                    shutil.rmtree(target)
                else:
                    target.unlink()
                if self.file_runtime is not None:
                    self.file_runtime.state.remove(str(target))
                return self._success(
                    kind=tool_name,
                    message="deleted path",
                    stdout=f"deleted: {rel_path}",
                    data={"path": rel_path, "recursive": recursive, "is_dir": is_dir},
                )

            if tool_name == "replace_text":
                target = self._resolve_tool_path(
                    scope,
                    tool_args.get("path"),
                    default_to_root=False,
                    tool_name=tool_name,
                )
                source = str(tool_args.get("source", ""))
                replacement = str(tool_args.get("target", ""))
                count = int(tool_args.get("count", -1) or -1)
                return self._replace_text(
                    target,
                    source,
                    replacement,
                    count,
                    scope=scope,
                    kind=tool_name,
                )

            if tool_name == "replace_file_lines":
                target = self._resolve_tool_path(
                    scope,
                    tool_args.get("path"),
                    default_to_root=False,
                    tool_name=tool_name,
                )
                if tool_args.get("start_line") is None:
                    raise ValueError("start_line is required")
                content = str(tool_args.get("content", ""))
                start_line = int(tool_args.get("start_line"))
                end_line = tool_args.get("end_line")
                return self._replace_file_lines(
                    target,
                    content=content,
                    start_line=start_line,
                    end_line=end_line,
                    scope=scope,
                    kind=tool_name,
                )

            if tool_name == "search_file_name":
                query = str(tool_args.get("file", ""))
                parent_path = str(tool_args.get("parent_path", "") or "")
                return self._search_file_name(scope, file=query, parent_path=parent_path)

            if tool_name == "search_file_content":
                content = str(tool_args.get("content", ""))
                parent_path = str(tool_args.get("parent_path", "") or "")
                file_pattern = str(tool_args.get("file_pattern", "*") or "*")
                context_lines = int(tool_args.get("context_lines", 2) or 2)
                return self._search_file_content(
                    scope,
                    content=content,
                    parent_path=parent_path,
                    file_pattern=file_pattern,
                    context_lines=context_lines,
                )

            return self._error(
                kind=tool_name,
                message=f"Unknown file tool: {tool_name}",
                error_code="unknown_tool",
            )
        except ValueError as exc:
            return self._error(
                kind=tool_name,
                message=str(exc),
                error_code="invalid_arguments",
            )
        except Exception as exc:
            return self._error(
                kind=tool_name,
                message=f"file tool failed: {exc}",
                error_code="tool_failed",
            )
