"""Tool executor — compact methods, tool guard, completion contract, tool ledger.

Extracted from LLMAgent to reduce its size.  The executor holds an
``agent`` reference so it can call helpers that remain on LLMAgent.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Tuple, TYPE_CHECKING

from server.app.core_tool.agent_toolkit.common.logger import get_logger
from server.app.core_tool.agent_toolkit.common.types import Message, ToolCall, ToolResult

if TYPE_CHECKING:
    from server.app.core_tool.agent_toolkit.agent.llm_agent import LLMAgent

logger = get_logger(__name__)


class ToolExecutor:
    """Wraps compact + execution methods that were previously on LLMAgent."""

    def __init__(self, agent: "LLMAgent") -> None:
        self.agent = agent

    # -- helpers that only need agent ref -----------------------------------

    @property
    def _context_layers(self) -> Dict[str, Any]:
        return self.agent._context_layers

    @property
    def _compaction_state(self) -> Dict[str, Any]:
        return self.agent._compaction_state

    # ------------------------------------------------------------------ #
    #  Compact dispatcher                                                #
    # ------------------------------------------------------------------ #

    def compact_tool_result(
        self,
        *,
        call: ToolCall,
        result_format: ToolResult,
    ) -> Tuple[str, Dict[str, Any]]:
        tool_name = str(call.get("tool_name") or "").strip()
        raw_text = str(result_format.text or "")
        extra = result_format.extra if isinstance(result_format.extra, dict) else {}

        if tool_name == "site_scoped_search---run":
            compact_text, metadata = self._compact_site_search_tool_result(
                call=call, raw_text=raw_text, extra=extra,
            )
        elif tool_name == "paper_search---run":
            compact_text, metadata = self._compact_paper_search_tool_result(
                call=call, raw_text=raw_text, extra=extra,
            )
        elif tool_name == "downloader---download":
            compact_text, metadata = self._compact_downloader_tool_result(
                call=call, raw_text=raw_text,
            )
        elif tool_name == "py---run":
            compact_text, metadata = self._compact_python_run_tool_result(
                call=call, raw_text=raw_text,
            )
        elif self.agent._is_write_like_tool_name(tool_name):
            compact_text, metadata = self._compact_write_like_tool_result(
                tool_name=tool_name, call=call, raw_text=raw_text,
            )
        elif tool_name == "file_system---read_file":
            compact_text, metadata = self._compact_read_file_tool_result(
                call=call, raw_text=raw_text,
            )
        elif tool_name == "file_system---search_file_content":
            compact_text, metadata = self._compact_search_file_content_tool_result(
                call=call, raw_text=raw_text,
            )
        elif tool_name in {"file_system---list_files", "file_system---search_file_name"}:
            compact_text, metadata = self._compact_path_discovery_tool_result(
                tool_name=tool_name, call=call, raw_text=raw_text,
            )
        else:
            compact_text, metadata = self._compact_generic_tool_result(
                tool_name=tool_name, raw_text=raw_text, extra=extra,
            )

        metadata.setdefault("tool_name", tool_name)
        metadata.setdefault("raw_char_count", len(raw_text))
        self._compaction_state["microcompact_count"] = (
            int(self._compaction_state.get("microcompact_count", 0) or 0) + 1
        )
        return compact_text, metadata

    # ------------------------------------------------------------------ #
    #  Per-tool compact methods                                          #
    # ------------------------------------------------------------------ #

    def _compact_write_like_tool_result(
        self,
        *,
        tool_name: str,
        call: ToolCall,
        raw_text: str,
    ) -> Tuple[str, Dict[str, Any]]:
        parsed_args = self.agent._parse_tool_call_args(call)
        requested_path = str(parsed_args.get("path") or "").strip()
        payload = self.agent._extract_tool_payload_dict(raw_text)
        payload_data = self.agent._tool_payload_data(payload)
        payload_status = self.agent._tool_payload_status(payload)
        payload_message = self.agent._tool_payload_message(payload)
        content_chars = (
            len(str(parsed_args.get("content") or ""))
            or int(payload_data.get("content_chars", 0) or 0)
            or int(payload_data.get("target_chars", 0) or 0)
        )
        metadata: Dict[str, Any] = {
            "tool_kind": "file_write",
            "write_path": requested_path,
            "content_chars": content_chars,
        }
        exit_code: Optional[int] = None
        if isinstance(payload, dict):
            try:
                exit_code = int(payload.get("exit_code", 1))
            except Exception:
                exit_code = 1
        raw_text_stripped = str(raw_text or "").strip()
        success_markers = ("wrote file:", "appended file:", "replaced text in", "replaced lines")
        is_success = False
        if isinstance(payload, dict):
            is_success = bool(payload.get("ok")) and payload_status not in {"error", "invalid_arguments"}
        if not is_success and (exit_code == 0 or raw_text_stripped.lower().startswith(success_markers)):
            is_success = True

        if is_success:
            summary_text = payload_message or raw_text_stripped
            write_path = (
                str(payload_data.get("path") or "").strip()
                or requested_path
                or self.agent._extract_changed_file_path(raw_text)
            )
            result_status = payload_status or "success"
            metadata["result_status"] = result_status
            metadata["write_path"] = write_path
            metadata["recent_files"] = (
                [{"path": write_path, "action": "write", "preview": summary_text}]
                if write_path
                else []
            )
            metadata["evidence_items"] = (
                [{"kind": "file_write", "path": write_path, "summary": summary_text}]
                if write_path
                else []
            )
            if result_status != "success":
                metadata["failure_summary"] = summary_text
            compact_text = "\n".join(
                [
                    f"[tool-summary] {tool_name}",
                    f"- status: {result_status}",
                    f"- path: {write_path or 'unknown'}",
                    f"- content_chars: {content_chars}",
                ]
            )
            if summary_text and result_status != "success":
                compact_text += f"\n- detail: {self.agent._truncate_text(summary_text, limit=240)}"
            return compact_text, metadata

        if raw_text.startswith("Invalid JSON arguments:"):
            invalid_payload = self.agent._extract_first_json_object(raw_text)
            attempted_path = ""
            attempted_content = ""
            if isinstance(invalid_payload, dict):
                attempted_path = str(invalid_payload.get("path") or "").strip()
                attempted_content = str(invalid_payload.get("content") or "")
            artifact_ref = self.agent._store_artifact(
                kind="write_file_invalid_arguments",
                content=raw_text,
                extension="txt",
            )
            metadata.update(
                {
                    "result_status": "invalid_arguments",
                    "failure_summary": f"{tool_name} failed because tool arguments were invalid JSON",
                    "artifact_ref": artifact_ref,
                }
            )
            compact_text = "\n".join(
                [
                    f"[tool-summary] {tool_name}",
                    "- status: invalid_arguments",
                    f"- path: {attempted_path or requested_path or 'unknown'}",
                    f"- content_chars: {len(attempted_content) or content_chars}",
                    f"- artifact_ref: {artifact_ref}",
                ]
            )
            return compact_text, metadata

        failure_text = self.agent._truncate_text(
            payload_message or self.agent._message_text(Message(role="tool", content=raw_text)),
            limit=240,
        )
        failure_status = payload_status or "error"
        metadata.update(
            {
                "result_status": failure_status,
                "failure_summary": failure_text or f"{tool_name} failed",
                "write_path": requested_path,
            }
        )
        lowered_failure = str(failure_text or "").lower()
        if requested_path and (
            "先读" in str(failure_text or "")
            or "重读" in str(failure_text or "")
            or "read before" in lowered_failure
            or "reread" in lowered_failure
        ):
            metadata["avoid_repeating"] = f"read `{requested_path}` before retrying {tool_name}"
        compact_text = "\n".join(
            [
                f"[tool-summary] {tool_name}",
                f"- status: {failure_status}",
                f"- path: {requested_path or 'unknown'}",
                f"- detail: {failure_text or 'unknown error'}",
            ]
        )
        return compact_text, metadata

    def _compact_read_file_tool_result(
        self,
        *,
        call: ToolCall,
        raw_text: str,
    ) -> Tuple[str, Dict[str, Any]]:
        payload = self.agent._extract_tool_payload_dict(raw_text)
        payload_data = self.agent._tool_payload_data(payload)
        structured_files = payload_data.get("files")
        if isinstance(structured_files, list):
            files = [item for item in structured_files if isinstance(item, dict)]
            combined_text = self.agent._format_structured_read_items(files)
            result_status = self.agent._tool_payload_status(payload) or ("success" if files else "empty")
            recent_files: List[Dict[str, Any]] = []
            for f in files:
                path = str(f.get("path") or "").strip()
                preview = str(f.get("preview") or "")[:200]
                if path:
                    recent_files.append({"path": path, "action": "read", "preview": preview})
            metadata: Dict[str, Any] = {
                "tool_kind": "file_read",
                "result_status": result_status,
                "read_files": [f.get("path") for f in files if f.get("path")],
                "recent_files": recent_files,
            }
            if result_status == "empty":
                metadata["failure_summary"] = "No files read (possibly empty or invalid path)."
            if len(combined_text) <= int(
                getattr(self.agent, "_module_globals", {}).get(
                    "TOOL_RESULT_INLINE_CHAR_LIMIT", 6000
                )
            ):
                compact_text = combined_text or raw_text
            else:
                artifact_ref = self.agent._store_artifact(
                    kind="read_file",
                    content={"files": files, "raw_text": raw_text},
                    extension="json",
                )
                metadata["artifact_ref"] = artifact_ref
                compact_text = "\n".join(
                    [
                        "[tool-summary] file_system---read_file",
                        f"- files: {len(files)}",
                        f"- chars: {len(combined_text)}",
                        f"- artifact_ref: {artifact_ref}",
                    ]
                )
            return compact_text, metadata

        # Non-structured fallback
        preview_text = self.agent._message_text(Message(role="tool", content=raw_text))
        result_status = self.agent._infer_plain_text_result_status(preview_text)
        metadata = {
            "tool_kind": "file_read",
            "result_status": result_status,
        }
        if len(preview_text) <= int(
            getattr(self.agent, "_module_globals", {}).get("TOOL_RESULT_INLINE_CHAR_LIMIT", 6000)
        ):
            return preview_text or raw_text, metadata

        artifact_ref = self.agent._store_artifact(
            kind="read_file", content={"text": preview_text}, extension="json"
        )
        metadata["artifact_ref"] = artifact_ref
        compact_text = "\n".join(
            [
                "[tool-summary] file_system---read_file",
                f"- chars: {len(preview_text)}",
                f"- preview: {self.agent._truncate_text(preview_text, limit=400)}",
                f"- artifact_ref: {artifact_ref}",
            ]
        )
        return compact_text, metadata

    def _compact_site_search_tool_result(
        self,
        *,
        call: ToolCall,
        raw_text: str,
        extra: Dict[str, Any],
    ) -> Tuple[str, Dict[str, Any]]:
        payload = self.agent._extract_tool_payload_dict(raw_text)
        payload_data = self.agent._tool_payload_data(payload)
        result_count = int(payload_data.get("result_count") or extra.get("result_count") or 0)
        metadata: Dict[str, Any] = {
            "tool_kind": "site_search",
            "result_count": result_count,
            "result_status": "success" if result_count > 0 else "no_result",
        }
        preferred = str(payload_data.get("preferred_write_content") or "").strip()
        if preferred:
            metadata["preferred_write_content"] = preferred
        summary = str(payload_data.get("summary") or "").strip()
        compact_text = "\n".join(
            [
                "[tool-summary] site_scoped_search---run",
                f"- results: {result_count}",
                f"- summary: {summary or 'no results'}",
            ]
        )
        if preferred:
            compact_text += f"\n- preferred_write: {self.agent._truncate_text(preferred, limit=500)}"
        return compact_text, metadata

    def _compact_paper_search_tool_result(
        self,
        *,
        call: ToolCall,
        raw_text: str,
        extra: Dict[str, Any],
    ) -> Tuple[str, Dict[str, Any]]:
        payload = self.agent._extract_tool_payload_dict(raw_text)
        payload_data = self.agent._tool_payload_data(payload)
        result_count = int(payload_data.get("result_count") or extra.get("result_count") or 0)
        metadata: Dict[str, Any] = {
            "tool_kind": "paper_search",
            "result_count": result_count,
            "result_status": "success" if result_count > 0 else "no_result",
        }
        summary = str(payload_data.get("summary") or "").strip()
        compact_text = "\n".join(
            [
                "[tool-summary] paper_search---run",
                f"- results: {result_count}",
                f"- summary: {summary or 'no results'}",
            ]
        )
        return compact_text, metadata

    def _compact_search_file_content_tool_result(
        self,
        *,
        call: ToolCall,
        raw_text: str,
    ) -> Tuple[str, Dict[str, Any]]:
        payload = self.agent._extract_tool_payload_dict(raw_text)
        payload_data = self.agent._tool_payload_data(payload)
        matches: List[Dict[str, Any]] = []
        # FileTools' structured contract calls these entries `hits`.  Keep
        # accepting the legacy `matches` key for older providers.
        raw_matches = payload_data.get("hits")
        if not isinstance(raw_matches, list):
            raw_matches = payload_data.get("matches")
        if isinstance(raw_matches, list):
            matches = [m for m in raw_matches if isinstance(m, dict)]
        result_count = int(payload_data.get("result_count") or len(matches))
        result_status = self.agent._tool_payload_status(payload) or (
            "success" if result_count > 0 else "no_result"
        )
        metadata: Dict[str, Any] = {
            "tool_kind": "search_file_content",
            "result_count": result_count,
            "result_status": result_status,
            "recent_files": [
                {
                    "path": str(item.get("path") or item.get("file") or "").strip(),
                    "action": "search_hit",
                    "preview": self.agent._truncate_text(
                        item.get("summary") or item.get("content") or item.get("text") or "",
                        limit=320,
                    ),
                }
                for item in matches[:4]
                if str(item.get("path") or item.get("file") or "").strip()
            ],
        }
        if not matches:
            metadata["failure_summary"] = "file_system---search_file_content returned no matching content"
        compact_lines = []
        for item in matches[:6]:
            path = str(item.get("path") or item.get("file") or "").strip()
            line_no = str(item.get("line") or item.get("line_no") or "").strip()
            content = " ".join(
                str(
                    item.get("summary")
                    or item.get("content")
                    or item.get("text")
                    or ""
                ).split()
            )
            compact_lines.append(
                f"  {path}:{line_no}: {self.agent._truncate_text(content, limit=320)}"
            )
        if result_count > len(compact_lines):
            compact_lines.append(f"  ... {result_count - len(compact_lines)} more match(es)")
        compact_text = (
            "[tool-summary] file_system---search_file_content\n"
            f"- status: {result_status}\n"
            f"- matches: {result_count}\n"
            + "\n".join(compact_lines)
        )
        return compact_text, metadata

    def _compact_path_discovery_tool_result(
        self,
        *,
        tool_name: str,
        call: ToolCall,
        raw_text: str,
    ) -> Tuple[str, Dict[str, Any]]:
        payload = self.agent._extract_tool_payload_dict(raw_text)
        payload_data = self.agent._tool_payload_data(payload)
        structured_paths = payload_data.get("paths")
        if isinstance(structured_paths, list):
            paths = [
                str(item).strip().replace("\\", "/")
                for item in structured_paths
                if str(item).strip()
            ]
            result_count = len(paths)
            result_status = self.agent._tool_payload_status(payload) or (
                "success" if paths else "no_result"
            )
            metadata: Dict[str, Any] = {
                "tool_kind": "path_discovery",
                "result_count": result_count,
                "result_status": result_status,
                "recent_files": [
                    {
                        "path": path,
                        "action": "discover",
                        "preview": f"discovered via {tool_name}",
                    }
                    for path in paths[:4]
                ],
            }
            if not paths:
                metadata["failure_summary"] = f"{tool_name} returned no matching paths"
            preview_limit = 20
            preview_lines = [f"  {path}" for path in paths[:preview_limit]]
            if result_count > preview_limit:
                preview_lines.append(f"  ... {result_count - preview_limit} more path(s)")
            compact_text = "\n".join(
                [
                    f"[tool-summary] {tool_name}",
                    f"- status: {result_status}",
                    f"- items: {result_count}",
                    *preview_lines,
                ]
            )
            return compact_text, metadata

        items: List[Dict[str, Any]] = []
        raw_items = payload_data.get("items") or payload_data.get("files") or payload_data.get("entries")
        if isinstance(raw_items, list):
            items = [i for i in raw_items if isinstance(i, dict)]
        result_count = int(payload_data.get("result_count") or len(items))
        result_status = "success" if result_count > 0 else "no_result"
        metadata: Dict[str, Any] = {
            "tool_kind": "path_discovery",
            "result_count": result_count,
            "result_status": result_status,
        }
        if result_count <= 10:
            lines = []
            for item in items[:10]:
                path_str = str(item.get("path") or item.get("name") or "").strip()
                size = item.get("size")
                size_str = f" ({size})" if size is not None else ""
                lines.append(f"  {path_str}{size_str}")
            compact_text = f"[tool-summary] {tool_name}\n- items: {result_count}\n" + "\n".join(lines)
            return compact_text, metadata
        else:
            compact_text = "\n".join(
                [
                    f"[tool-summary] {tool_name}",
                    f"- items: {result_count}",
                ]
            )
            return compact_text, metadata

    def _compact_downloader_tool_result(
        self,
        *,
        call: ToolCall,
        raw_text: str,
    ) -> Tuple[str, Dict[str, Any]]:
        payload = self.agent._extract_tool_payload_dict(raw_text)
        payload_data = self.agent._tool_payload_data(payload)
        downloaded_path = str(payload_data.get("path") or payload_data.get("output_path") or "").strip()
        result_status = self.agent._tool_payload_status(payload) or (
            "success" if downloaded_path else "error"
        )
        metadata: Dict[str, Any] = {
            "tool_kind": "downloader",
            "result_status": result_status,
        }
        if downloaded_path:
            metadata["write_path"] = downloaded_path
        compact_text = "\n".join(
            [
                "[tool-summary] downloader---download",
                f"- status: {result_status}",
                f"- path: {downloaded_path or 'unknown'}",
            ]
        )
        return compact_text, metadata

    def _compact_python_run_tool_result(
        self,
        *,
        call: ToolCall,
        raw_text: str,
    ) -> Tuple[str, Dict[str, Any]]:
        payload = self.agent._extract_tool_payload_dict(raw_text)
        payload_data = self.agent._tool_payload_data(payload)
        exit_code_raw = payload_data.get("exit_code")
        exit_code: Optional[int] = None
        if exit_code_raw is not None:
            try:
                exit_code = int(exit_code_raw)
            except Exception:
                pass
        stdout_preview = str(payload_data.get("stdout") or "").strip()[:400]
        stderr_preview = str(payload_data.get("stderr") or "").strip()[:400]
        result_status = "success" if exit_code == 0 else self.agent._tool_payload_status(payload) or "error"
        output_files = payload_data.get("output_files") or {}
        metadata: Dict[str, Any] = {
            "tool_kind": "python_run",
            "exit_code": exit_code,
            "result_status": result_status,
        }
        if isinstance(output_files, dict) and output_files:
            metadata["write_path"] = list(output_files.values())[0] if output_files else ""
            metadata["output_files"] = output_files
        compact_text = "\n".join(
            [
                "[tool-summary] py---run",
                f"- exit_code: {exit_code}",
                f"- stdout: {stdout_preview or '(empty)'}",
                f"- stderr: {stderr_preview or '(empty)'}",
            ]
        )
        return compact_text, metadata

    def _compact_generic_tool_result(
        self,
        *,
        tool_name: str,
        raw_text: str,
        extra: Dict[str, Any],
    ) -> Tuple[str, Dict[str, Any]]:
        pretty_text = self.agent._message_text(Message(role="tool", content=raw_text))
        result_status = self.agent._infer_plain_text_result_status(pretty_text)
        metadata: Dict[str, Any] = {
            "tool_kind": "generic",
            "result_status": result_status,
        }
        if result_status in {"error", "no_result", "blocked_repeat_call"}:
            metadata["failure_summary"] = self.agent._truncate_text(pretty_text, limit=220)

        inline_limit = int(
            getattr(self.agent, "_module_globals", {}).get("TOOL_RESULT_INLINE_CHAR_LIMIT", 6000)
        )
        if len(pretty_text) <= inline_limit:
            return pretty_text or raw_text, metadata

        artifact_ref = self.agent._store_artifact(
            kind=self.agent._safe_filename_fragment(tool_name),
            content={"text": pretty_text, "extra": extra},
            extension="json",
        )
        metadata["artifact_ref"] = artifact_ref
        compact_text = "\n".join(
            [
                f"[tool-summary] {tool_name}",
                f"- chars: {len(pretty_text)}",
                f"- preview: {self.agent._truncate_text(pretty_text, limit=400)}",
                f"- artifact_ref: {artifact_ref}",
            ]
        )
        return compact_text, metadata
