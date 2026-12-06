import asyncio
import json
import os
import re
import uuid
from copy import copy, deepcopy
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, Iterable, List, Optional, Tuple

from server.app.core_tool.agent_toolkit.agent.prompts.sections import SystemPromptSection
from server.app.core_tool.agent_toolkit.common.logger import get_logger
from server.app.core_tool.agent_toolkit.common.types import Tool, ToolCall
from server.app.core_tool.agent_toolkit.common.constants import resolve_output_dir
from server.app.core_tool.agent_toolkit.tools.base import ToolBase
from server.app.core_tool.agent_toolkit.tools.file_tools import FileTools

logger = get_logger()

MAX_TOOL_NAME_LEN = int(os.getenv("MAX_TOOL_NAME_LEN", 64))
TOOL_CALL_TIMEOUT = int(os.getenv("TOOL_CALL_TIMEOUT", 120))
MAX_CONCURRENT_TOOLS = int(os.getenv("MAX_CONCURRENT_TOOLS", 10))

# Core tools: narrow file utility from task_io. Re-export for callers.
from server.app.core_tool.core.task_io import (  # noqa: E402
    CORE_TOOL_KEYS as CORE_RESIDENT_TOOL_KEYS,
    get_core_tool_keys as get_core_resident_tool_keys,
    is_core_tool_key as is_core_resident_tool_key,
)


def _build_runtime_config(
    output_dir: str,
    *,
    file_system_fixed_paths: Optional[List[str]] = None,
    file_system_read_paths: Optional[List[str]] = None,
    file_system_write_paths: Optional[List[str]] = None,
    file_system_normalize_workspace_prefix: bool = False,
    file_runtime: Any = None,
) -> Any:
    tools_obj = SimpleNamespace()
    cfg = SimpleNamespace(output_dir=output_dir, tools=tools_obj)
    setattr(cfg, "file_system_fixed_paths", list(file_system_fixed_paths or []))
    setattr(cfg, "file_system_read_paths", list(file_system_read_paths or []))
    setattr(cfg, "file_system_write_paths", list(file_system_write_paths or []))
    setattr(cfg, "file_system_normalize_workspace_prefix", bool(file_system_normalize_workspace_prefix))
    setattr(cfg, "file_runtime", file_runtime)
    setattr(tools_obj, "file_runtime", file_runtime)
    return cfg


class ToolManager:
    """
    Unified ToolManager aligned with ms_agent style:
    - connect/cleanup
    - reindex_tool/get_tools
    - single_call_tool/parallel_call_tool
    - register_tool for extension
    """

    TOOL_SPLITER = "---"

    def __init__(
        self,
        *,
        work_dir: Optional[str] = None,
        allowed_tool_keys: Optional[Iterable[str]] = None,
        file_system_fixed_paths: Optional[Iterable[str]] = None,
        file_system_read_paths: Optional[Iterable[str]] = None,
        file_system_write_paths: Optional[Iterable[str]] = None,
        file_system_normalize_workspace_prefix: bool = False,
        file_runtime: Any = None,
        tool_call_timeout: int = TOOL_CALL_TIMEOUT,
    ) -> None:
        self.tool_call_timeout = tool_call_timeout
        self._tool_index: Dict[str, Tuple[ToolBase, str, Tool]] = {}
        self._concurrent_limiter = asyncio.Semaphore(MAX_CONCURRENT_TOOLS)
        self.providers: List[ToolBase] = []
        self.enforce_non_core_tool_permissions = True
        self.allowed_tool_patterns = self._normalize_allowed_tool_patterns(allowed_tool_keys)

        output_dir = resolve_output_dir(work_dir)
        runtime_config = _build_runtime_config(
            output_dir=output_dir,
            file_system_fixed_paths=(
                [str(x) for x in (file_system_fixed_paths or []) if str(x).strip()]
            ),
            file_system_read_paths=(
                [str(x) for x in (file_system_read_paths or []) if str(x).strip()]
            ),
            file_system_write_paths=(
                [str(x) for x in (file_system_write_paths or []) if str(x).strip()]
            ),
            file_system_normalize_workspace_prefix=bool(file_system_normalize_workspace_prefix),
            file_runtime=file_runtime,
        )
        self.providers.append(FileTools(runtime_config))

    def collect_tool_prompt_sections(self) -> List[SystemPromptSection]:
        """Collect prompt sections from all registered providers.

        Each provider may optionally implement ``get_prompt_section()`` to
        inject tool-usage guidance into the system prompt.
        """
        sections: List[SystemPromptSection] = []
        for provider in self.providers:
            prompt_text = getattr(provider, "get_prompt_section", None)
            if prompt_text is None:
                continue
            text = str(prompt_text() or "").strip()
            if not text:
                continue
            section_name = f"tool:{type(provider).__name__}"
            sections.append(
                SystemPromptSection(
                    name=section_name,
                    content=text,
                    priority=50,
                )
            )
        return sections

    async def connect(self) -> None:
        for provider in self.providers:
            await provider.connect()
        await self.reindex_tool()

    async def cleanup(self) -> None:
        for provider in self.providers:
            try:
                await provider.cleanup()
            except Exception:
                pass
        self._tool_index.clear()

    def _make_tool_key(self, server_name: str, tool_name: str) -> str:
        max_server_len = MAX_TOOL_NAME_LEN - len(tool_name) - len(self.TOOL_SPLITER)
        short_server = server_name[:max(0, max_server_len)] if len(server_name) > max_server_len else server_name
        return f"{short_server}{self.TOOL_SPLITER}{tool_name}"

    @classmethod
    def _normalize_one_tool_pattern(cls, value: Any) -> Optional[str]:
        text = str(value or "").strip()
        if not text or cls.TOOL_SPLITER not in text:
            return None
        left, right = text.split(cls.TOOL_SPLITER, 1)
        left = left.strip()
        right = right.strip()
        return f"{left}{cls.TOOL_SPLITER}{right}" if left and right else None

    @classmethod
    def _normalize_allowed_tool_patterns(cls, values: Optional[Iterable[str]]) -> List[str]:
        out: List[str] = []
        seen: set[str] = set()
        for raw in values or []:
            norm = cls._normalize_one_tool_pattern(raw)
            if not norm or norm in seen:
                continue
            seen.add(norm)
            out.append(norm)
        return out

    def _is_tool_allowed(self, tool_key: str) -> bool:
        if not self.enforce_non_core_tool_permissions:
            return True
        if not self.allowed_tool_patterns:
            return False

        for pattern in self.allowed_tool_patterns:
            if pattern == tool_key:
                return True
            if pattern.endswith(f"{self.TOOL_SPLITER}*"):
                prefix = pattern[: -1]
                if tool_key.startswith(prefix):
                    return True
        return False

    async def reindex_tool(self) -> None:
        self._tool_index.clear()

        def extend_tool(tool_ins: ToolBase, server_name: str, tool_list: List[Tool]) -> None:
            for tool in tool_list:
                key = self._make_tool_key(server_name, tool["tool_name"])
                assert key not in self._tool_index, f'Tool name duplicated: {tool["tool_name"]}'
                tool_copy = copy(tool)
                tool_copy["tool_name"] = key
                self._tool_index[key] = (tool_ins, server_name, tool_copy)

        for provider in self.providers:
            tools_by_server = await provider.get_tools()
            for server_name, tool_list in tools_by_server.items():
                extend_tool(provider, server_name, tool_list)

        if self.enforce_non_core_tool_permissions:
            filtered: Dict[str, Tuple[ToolBase, str, Tool]] = {}
            for key, value in self._tool_index.items():
                if self._is_tool_allowed(key):
                    filtered[key] = value
            self._tool_index = filtered

    async def get_tools(self) -> List[Tool]:
        tools = [item[2] for item in self._tool_index.values()]
        return sorted(tools, key=lambda t: t.get("tool_name", ""))

    async def single_call_tool(self, tool_info: ToolCall) -> Any:
        async with self._concurrent_limiter:
            brief_info = json.dumps(tool_info, ensure_ascii=False)
            if len(brief_info) > 1024:
                brief_info = brief_info[:1024] + "..."
            try:
                tool_name = self._resolve_tool_name(tool_info.get("tool_name"))
                tool_args = self._normalize_tool_arguments(
                    tool_info.get("arguments", {}),
                    tool_name=tool_name,
                )
                if tool_args is None:
                    return f"Invalid JSON arguments: {tool_info.get('arguments', {})}"
                if tool_name not in self._tool_index:
                    return f"Tool not found: {tool_name}"

                tool_ins, server_name, _ = self._tool_index[tool_name]
                timeout_seconds = self.tool_call_timeout
                # Some tools intentionally wrap a slower bounded operation
                # (for example one external CLI run).  Let that provider ask
                # for a larger timeout so the generic 120s guard does not
                # cancel the await while its worker thread keeps running in
                # the background and tempt the steward to dispatch a duplicate.
                provider_timeout = getattr(tool_ins, "tool_call_timeout_seconds", None)
                try:
                    if provider_timeout is not None:
                        timeout_seconds = max(timeout_seconds, int(provider_timeout))
                except (TypeError, ValueError):
                    pass
                return await asyncio.wait_for(
                    tool_ins.call_tool(
                        server_name,
                        tool_name=tool_name.split(self.TOOL_SPLITER)[1],
                        tool_args=tool_args or {},
                    ),
                    timeout=timeout_seconds,
                )
            except asyncio.TimeoutError:
                return f"Tool calling timeout: {brief_info}"
            except Exception as e:
                logger.exception("Tool calling failed")
                return f"Tool calling failed: {brief_info}, details: {e}"

    # ------------------------------------------------------------------ #
    #  S3: Batch execution — partition by concurrency safety            #
    # ------------------------------------------------------------------ #

    def _find_provider_for_tool(self, tool_name: str) -> Optional[ToolBase]:
        """Return the ToolBase provider that owns *tool_name*."""
        resolved = self._resolve_tool_name(tool_name)
        entry = self._tool_index.get(resolved)
        if entry is None:
            return None
        provider, _server_name, _tool_def = entry
        return provider

    def _is_concurrency_safe(self, tool_name: str, tool_args: dict) -> bool:
        provider = self._find_provider_for_tool(tool_name)
        if provider is None:
            return False
        resolved = self._resolve_tool_name(tool_name)
        short_name = resolved.split(self.TOOL_SPLITER, 1)[-1] if self.TOOL_SPLITER in resolved else resolved
        return provider.is_concurrency_safe(short_name, tool_args)

    def partition_tool_calls(
        self, tool_calls: List[ToolCall]
    ) -> List[Tuple[bool, List[ToolCall]]]:
        """Partition tool calls into batches.

        Each batch is ``(is_concurrency_safe: bool, calls: list)``.
        Consecutive calls with the same safety flag are merged into one batch.
        Non-safe calls always appear in their own single-element batch.
        """
        if not tool_calls:
            return []

        batches: List[Tuple[bool, List[ToolCall]]] = []
        current_safe: Optional[bool] = None
        current_batch: List[ToolCall] = []

        for call in tool_calls:
            tool_name = str(call.get("tool_name") or "").strip()
            args = self._normalize_tool_arguments(
                call.get("arguments", {}), tool_name=tool_name,
            ) or {}
            safe = self._is_concurrency_safe(tool_name, args)

            if not safe:
                # Non-safe calls always go alone
                if current_batch:
                    batches.append((bool(current_safe), current_batch))
                    current_batch = []
                batches.append((False, [call]))
                current_safe = None
            else:
                if current_safe is True:
                    current_batch.append(call)
                else:
                    if current_batch:
                        batches.append((bool(current_safe), current_batch))
                    current_batch = [call]
                    current_safe = True

        if current_batch:
            batches.append((bool(current_safe), current_batch))

        return batches

    async def execute_tool_calls_batched(self, tool_calls: List[ToolCall]) -> List[Any]:
        """Execute tool calls in partitioned batches.

        - Concurrency-safe batches run in parallel (``asyncio.gather``).
        - Non-safe batches run serially, one at a time.
        """
        batches = self.partition_tool_calls(tool_calls)
        results: List[Any] = []
        for is_safe, batch in batches:
            if is_safe and len(batch) > 1:
                # Run all safe calls concurrently
                batch_results = await asyncio.gather(
                    *(self.single_call_tool(call) for call in batch),
                    return_exceptions=True,
                )
                for i, r in enumerate(batch_results):
                    if isinstance(r, Exception):
                        logger.warning(
                            "Concurrent tool call failed: %s — %s",
                            batch[i].get("tool_name"), r,
                        )
                        results.append(f"Tool calling failed: {r}")
                    else:
                        results.append(r)
            else:
                # Run serially (already single-element for non-safe)
                for call in batch:
                    results.append(await self.single_call_tool(call))
        return results

    def _resolve_tool_name(self, raw_tool_name: Any) -> str:
        return str(raw_tool_name or "").strip()

    @staticmethod
    def _sanitize_json_string_controls(text: str) -> str:
        source = str(text or "")
        out: List[str] = []
        in_string = False
        escape = False
        for ch in source:
            if in_string:
                if escape:
                    out.append(ch)
                    escape = False
                    continue
                if ch == "\\":
                    out.append(ch)
                    escape = True
                    continue
                if ch == "\"":
                    out.append(ch)
                    in_string = False
                    continue
                if ch == "\n":
                    out.append("\\n")
                    continue
                if ch == "\r":
                    out.append("\\r")
                    continue
                if ch == "\t":
                    out.append("\\t")
                    continue
                out.append(ch)
                continue
            out.append(ch)
            if ch == "\"":
                in_string = True
        return "".join(out)

    @staticmethod
    def _extract_first_json_object(text: str) -> Optional[Dict[str, Any]]:
        source = str(text or "")
        start = source.find("{")
        if start < 0:
            return None
        depth = 0
        in_string = False
        escape = False
        end = -1
        for idx in range(start, len(source)):
            ch = source[idx]
            if in_string:
                if escape:
                    escape = False
                    continue
                if ch == "\\":
                    escape = True
                    continue
                if ch == "\"":
                    in_string = False
                continue
            if ch == "\"":
                in_string = True
                continue
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    end = idx
                    break
        if end < 0:
            return None
        raw_json = source[start : end + 1]
        try:
            payload = json.loads(raw_json)
        except Exception:
            try:
                payload = json.loads(ToolManager._sanitize_json_string_controls(raw_json))
            except Exception:
                return None
        return payload if isinstance(payload, dict) else None

    @classmethod
    def _strip_markdown_code_fence(cls, text: str) -> str:
        source = str(text or "").strip()
        if not source:
            return source
        # Only unwrap when the entire payload is a fenced block. This avoids
        # corrupting valid JSON strings whose content field itself contains ``` fences.
        fence_match = re.fullmatch(r"```(?:json)?\s*([\s\S]*?)\s*```", source, re.IGNORECASE)
        if fence_match:
            return str(fence_match.group(1) or "").strip()
        return source

    @staticmethod
    def _decode_jsonish_string(text: str) -> str:
        source = str(text or "")
        out: List[str] = []
        index = 0
        while index < len(source):
            ch = source[index]
            if ch != "\\" or index + 1 >= len(source):
                out.append(ch)
                index += 1
                continue

            nxt = source[index + 1]
            mapping = {
                '"': '"',
                "\\": "\\",
                "/": "/",
                "b": "\b",
                "f": "\f",
                "n": "\n",
                "r": "\r",
                "t": "\t",
            }
            if nxt in mapping:
                out.append(mapping[nxt])
                index += 2
                continue
            if nxt == "u" and index + 5 < len(source):
                hex_value = source[index + 2 : index + 6]
                try:
                    out.append(chr(int(hex_value, 16)))
                    index += 6
                    continue
                except Exception:
                    pass
            out.append(nxt)
            index += 2
        return "".join(out)

    @classmethod
    def _extract_jsonish_string_field(
        cls,
        text: str,
        *,
        key: str,
        next_keys: Optional[Iterable[str]] = None,
    ) -> Optional[str]:
        source = str(text or "")
        match = re.search(rf'"{re.escape(key)}"\s*:\s*"', source)
        if not match:
            return None

        start = match.end()
        next_positions: List[int] = []
        for next_key in next_keys or []:
            next_match = re.search(
                rf'"\s*,\s*"{re.escape(str(next_key))}"\s*:',
                source[start:],
            )
            if next_match:
                next_positions.append(start + next_match.start())

        if next_positions:
            raw_value = source[start : min(next_positions)]
            return cls._decode_jsonish_string(raw_value)

        brace_end = source.rfind("}")
        if brace_end < start:
            brace_end = len(source)
        quote_end = source.rfind('"', start, brace_end)
        if quote_end < start:
            quote_end = brace_end
        raw_value = source[start:quote_end]
        return cls._decode_jsonish_string(raw_value)

    @classmethod
    def _recover_write_like_arguments(cls, raw_arguments: Any) -> Optional[Dict[str, Any]]:
        text = cls._strip_markdown_code_fence(str(raw_arguments or ""))
        if not text:
            return None
        if "{" in text:
            text = text[text.find("{") :]
        path = cls._extract_jsonish_string_field(text, key="path", next_keys=("content",))
        content = cls._extract_jsonish_string_field(text, key="content")
        if path is None or content is None:
            return None
        normalized_path = str(path).strip()
        if not normalized_path:
            return None
        return {
            "path": normalized_path,
            "content": content,
        }

    @classmethod
    def _recover_tool_arguments_by_name(
        cls,
        *,
        tool_name: str,
        raw_arguments: Any,
    ) -> Optional[Dict[str, Any]]:
        normalized_tool_name = str(tool_name or "").strip()
        if normalized_tool_name.endswith("---write_file") or normalized_tool_name.endswith("---append_file"):
            return cls._recover_write_like_arguments(raw_arguments)
        return None

    @classmethod
    def _normalize_tool_arguments(
        cls,
        raw_arguments: Any,
        *,
        tool_name: str = "",
    ) -> Optional[Dict[str, Any]]:
        candidate: Any = raw_arguments
        for _ in range(3):
            if isinstance(candidate, dict):
                return candidate
            if candidate is None:
                return {}
            if isinstance(candidate, str):
                text = candidate.strip()
                if not text:
                    return {}
                try:
                    candidate = json.loads(text)
                    continue
                except Exception:
                    stripped = cls._strip_markdown_code_fence(text)
                    if stripped != text:
                        candidate = stripped
                        continue
                    break
            break

        if isinstance(raw_arguments, str):
            extracted = cls._extract_first_json_object(raw_arguments)
            if extracted is not None:
                return extracted
        recovered = cls._recover_tool_arguments_by_name(
            tool_name=tool_name,
            raw_arguments=raw_arguments,
        )
        if recovered is not None:
            return recovered
        return None

    async def parallel_call_tool(self, tool_list: List[ToolCall]) -> List[Any]:
        # Compatibility entrypoint: enforce serial tool execution globally.
        results: List[Any] = []
        for tool in tool_list:
            results.append(await self.single_call_tool(tool))
        return results

    def normalize_tool_calls(self, tool_calls: List[ToolCall]) -> List[ToolCall]:
        fixed = self.ensure_tool_call_ids(tool_calls)
        out: List[ToolCall] = []
        for item in fixed:
            obj = deepcopy(item)
            resolved_name = self._resolve_tool_name(obj.get("tool_name"))
            obj["tool_name"] = resolved_name
            out.append(obj)
        return out

    @staticmethod
    def ensure_tool_call_ids(tool_calls: List[ToolCall]) -> List[ToolCall]:
        fixed = []
        for item in tool_calls:
            obj = deepcopy(item)
            if not obj.get("id"):
                obj["id"] = str(uuid.uuid4())[:8]
            fixed.append(obj)
        return fixed
