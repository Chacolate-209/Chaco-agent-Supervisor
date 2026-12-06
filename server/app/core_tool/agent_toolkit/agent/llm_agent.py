import inspect
import json
import uuid
import os
import hashlib
import re
from difflib import SequenceMatcher
from datetime import datetime, timezone
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple, Union
from server.app.core_tool.agent_toolkit.agent.context_budget import TaskContextBudgetHelper
from server.app.core_tool.agent_toolkit.agent.context_compaction import TaskContextCompactionHelper
from server.app.core_tool.agent_toolkit.agent.context_state import TaskContextStateHelper
from server.app.core_tool.agent_toolkit.agent.context_summary import TaskContextSummaryHelper
from server.app.core_tool.agent_toolkit.agent.prompts.base import BASE_SYSTEM_PROMPT as DEFAULT_SYSTEM_PROMPT
from server.app.core_tool.agent_toolkit.agent.runtime import Runtime
from server.app.core_tool.agent_toolkit.agent.state_store import TaskStateStore
from server.app.core_tool.agent_toolkit.common.logger import get_logger
from server.app.core_tool.agent_toolkit.common.types import Message, ToolCall, ToolResult
from server.app.core_tool.agent_toolkit.tools.base import ToolBase
from server.app.core_tool.agent_toolkit.agent import message_utils
from server.app.core_tool.agent_toolkit.agent.loop import AgentLoop
from server.app.core_tool.agent_toolkit.agent.tool_executor import ToolExecutor
from server.app.core_tool.agent_toolkit.tools.file_runtime import FileToolRuntime
from server.app.core_tool.agent_toolkit.tools.tool_manager import ToolManager
logger = get_logger()
MAX_CONSECUTIVE_SAME_TOOL_CALL = int(os.getenv("MAX_CONSECUTIVE_SAME_TOOL_CALL", "2"))
TOOL_RESULT_INLINE_CHAR_LIMIT = int(os.getenv("AGENT_TOOLKIT_TOOL_RESULT_INLINE_CHAR_LIMIT", "6000"))
TOOL_LEDGER_MAX_ITEMS = int(os.getenv("AGENT_TOOLKIT_TOOL_LEDGER_MAX_ITEMS", "60"))
ARTIFACT_HISTORY_MAX_ITEMS = int(os.getenv("AGENT_TOOLKIT_ARTIFACT_HISTORY_MAX_ITEMS", "80"))
SEARCH_SIMILAR_NO_RESULT_BLOCK_THRESHOLD = int(
    os.getenv("AGENT_TOOLKIT_SEARCH_SIMILAR_NO_RESULT_BLOCK_THRESHOLD", "3")
)
RECENT_TOOL_CALL_WINDOW = int(os.getenv("AGENT_TOOLKIT_RECENT_TOOL_CALL_WINDOW", "8"))
RECENT_SAME_TOOL_CALL_BLOCK_THRESHOLD = int(
    os.getenv("AGENT_TOOLKIT_RECENT_SAME_TOOL_CALL_BLOCK_THRESHOLD", "2")
)


class LLMAgent:
    """
    Lightweight LLM agent loop modeled after ms_agent.llm_agent:
    LLM -> tool_calls -> tool_results -> next round, until stop.
    Memory is task-oriented (state/checkpoints), not chat preference memory.
    """
    DEFAULT_SYSTEM = DEFAULT_SYSTEM_PROMPT
    DEFAULT_MAX_CHAT_ROUND = 20
    WRITE_LIKE_TOOL_NAMES = frozenset(
        {
            "file_system---write_file",
            "file_system---append_file",
            "file_system---replace_text",
            "file_system---replace_file_lines",
        }
    )

    def __init__(
        self,
        *,
        llm: Any,
        work_dir: Optional[Union[str, Path]] = None,
        max_chat_round: int = DEFAULT_MAX_CHAT_ROUND,
        system_prompt: Optional[str] = None,
        allowed_tool_keys: Optional[Iterable[str]] = None,
        file_system_fixed_paths: Optional[Iterable[str]] = None,
        file_system_read_paths: Optional[Iterable[str]] = None,
        file_system_write_paths: Optional[Iterable[str]] = None,
        file_system_normalize_workspace_prefix: bool = False,
        task_state_dir: Optional[Union[str, Path]] = None,
        enable_tool_guard: bool = True,
        tool_guard_max_retry_rounds: int = 2,
        agent_id: str = "",
        agent_name: str = "",
        conversation_id: str = "",
        runtime_context: Optional[Dict[str, Any]] = None,
        tag: str = "agent_toolkit",
    ) -> None:
        self.llm = llm
        self.work_dir = str(work_dir) if work_dir is not None else None
        self.max_chat_round = max_chat_round
        self.system_prompt = system_prompt or self.DEFAULT_SYSTEM
        self.allowed_tool_keys = [str(x) for x in (allowed_tool_keys or []) if str(x).strip()]
        self.file_system_fixed_paths = [
            str(x).strip().replace("\\", "/")
            for x in (file_system_fixed_paths or [])
            if str(x).strip()
        ]
        self.file_system_read_paths = [
            str(x).strip().replace("\\", "/")
            for x in (file_system_read_paths or [])
            if str(x).strip()
        ]
        self.file_system_write_paths = [
            str(x).strip().replace("\\", "/")
            for x in (file_system_write_paths or [])
            if str(x).strip()
        ]
        self.file_system_normalize_workspace_prefix = bool(file_system_normalize_workspace_prefix)
        # Keep compatibility with caller-side tool guard settings.
        self.enable_tool_guard = bool(enable_tool_guard)
        self.tool_guard_max_retry_rounds = max(0, int(tool_guard_max_retry_rounds or 0))
        self.tag = str(agent_id or "").strip() or tag
        self.agent_id = str(agent_id or "").strip()
        self.agent_name = str(agent_name or "").strip()
        self.conversation_id = str(conversation_id or "").strip()
        self.runtime_context = dict(runtime_context or {})
        self._last_tool_call_fingerprint: Optional[str] = None
        self._last_tool_call_repeat_count: int = 0
        self._active_task_id: str = ""
        self._tool_guard_retry_count: int = 0
        self._context_layers: Dict[str, Any] = {}
        self._compaction_state: Dict[str, Any] = {}
        self._artifact_sequence: int = 0
        self.file_runtime = FileToolRuntime(work_dir=self.work_dir)
        self._context_budget_helper = TaskContextBudgetHelper(agent=self)
        self._context_state_helper = TaskContextStateHelper(agent=self)
        self._context_summary_helper = TaskContextSummaryHelper(agent=self)
        self._context_compaction_helper = TaskContextCompactionHelper(agent=self)

        state_dir = self._resolve_state_dir(task_state_dir=task_state_dir, work_dir=self.work_dir)
        self.state_store = TaskStateStore(state_dir)
        self.runtime = Runtime(tag=tag)
        self.tool_manager: Optional[ToolManager] = None
        self._tool_prompt_injected: bool = False
        # ---- S2: Modular sub-components ----
        self.tool_executor = ToolExecutor(self)
        self.agent_loop = AgentLoop(self)

    @staticmethod
    def _resolve_state_dir(
        *,
        task_state_dir: Optional[Union[str, Path]],
        work_dir: Optional[str],
    ) -> str:
        explicit = str(task_state_dir or "").strip()
        if explicit:
            return str(Path(explicit).resolve())
        base = (Path(".agent_toolkit") / "state").resolve()
        if not work_dir:
            return str(base)
        work_dir_text = str(Path(work_dir).resolve())
        work_hash = hashlib.sha1(work_dir_text.encode("utf-8")).hexdigest()[:12]
        return str(base / f"work-{work_hash}")

    @staticmethod
    def _to_message_dict(message: Message) -> Dict[str, Any]:
        if is_dataclass(message):
            return asdict(message)
        return dict(message)

    @staticmethod
    def _from_message_dict(data: Dict[str, Any]) -> Message:
        defaults = Message(role=data.get("role", "assistant"))
        payload = asdict(defaults)
        payload.update(data)
        return Message(**payload)

    def _normalize_tool_calls(self, raw_tool_calls: Any) -> List[ToolCall]:
        if not raw_tool_calls:
            return []
        tool_calls: List[ToolCall] = []
        for item in raw_tool_calls:
            if not isinstance(item, dict):
                continue

            # OpenAI-style: {"id": "...", "type":"function", "function":{"name":"...", "arguments":"..."}}
            if "function" in item and isinstance(item["function"], dict):
                fn = item["function"]
                tool_calls.append(
                    ToolCall(
                        id=item.get("id") or str(uuid.uuid4())[:8],
                        index=item.get("index", 0),
                        type=item.get("type", "function"),
                        tool_name=fn.get("name", ""),
                        arguments=fn.get("arguments", "{}"),
                    )
                )
                continue

            # Internal-style: {"tool_name":"...", "arguments":{...}}
            arguments = item.get("arguments", "{}")
            if isinstance(arguments, dict):
                arguments = json.dumps(arguments, ensure_ascii=False)

            tool_calls.append(
                ToolCall(
                    id=item.get("id") or str(uuid.uuid4())[:8],
                    index=item.get("index", 0),
                    type=item.get("type", "function"),
                    tool_name=item.get("tool_name", ""),
                    arguments=arguments,
                )
            )

        return tool_calls

    def _normalize_message(self, raw_response: Any) -> Message:
        if isinstance(raw_response, Message):
            raw_response.tool_calls = self._normalize_tool_calls(raw_response.tool_calls)
            return raw_response

        if isinstance(raw_response, dict):
            message = self._from_message_dict(raw_response)
            message.tool_calls = self._normalize_tool_calls(message.tool_calls)
            return message

        content = getattr(raw_response, "content", str(raw_response) if raw_response is not None else "")
        tool_calls = self._normalize_tool_calls(getattr(raw_response, "tool_calls", []))
        return Message(
            role=getattr(raw_response, "role", "assistant"),
            content=content or "",
            tool_calls=tool_calls,
            reasoning_content=getattr(raw_response, "reasoning_content", "") or "",
            completion_tokens=int(getattr(raw_response, "completion_tokens", 0) or 0),
            prompt_tokens=int(getattr(raw_response, "prompt_tokens", 0) or 0),
            cached_tokens=int(getattr(raw_response, "cached_tokens", 0) or 0),
            cache_creation_input_tokens=int(
                getattr(raw_response, "cache_creation_input_tokens", 0) or 0
            ),
        )

    def _consume_llm_output(self, output: Any) -> Message:
        if output is None:
            return Message(role="assistant", content="")

        # Stream/generator: keep last chunk.
        if inspect.isgenerator(output):
            last = None
            for chunk in output:
                last = chunk
            return self._normalize_message(last)

        if inspect.isasyncgen(output):
            raise TypeError("Async generator output is not supported in non-stream mode")

        if hasattr(output, "__iter__") and not isinstance(output, (str, bytes, dict, Message)):
            try:
                last = None
                for chunk in output:
                    last = chunk
                if last is not None:
                    return self._normalize_message(last)
            except TypeError:
                pass

        return self._normalize_message(output)

    async def _prepare_tool_manager(self) -> None:
        if self.tool_manager is not None:
            return
        self.tool_manager = ToolManager(
            work_dir=self.work_dir,
            allowed_tool_keys=self.allowed_tool_keys,
            file_system_fixed_paths=self.file_system_fixed_paths,
            file_system_read_paths=self.file_system_read_paths,
            file_system_write_paths=self.file_system_write_paths,
            file_system_normalize_workspace_prefix=self.file_system_normalize_workspace_prefix,
            file_runtime=self.file_runtime,
        )
        await self.tool_manager.connect()
        # ---- S1: Inject per-tool prompt sections into the system prompt ----
        if not getattr(self, "_tool_prompt_injected", False):
            self._inject_tool_prompt_sections()
            self._tool_prompt_injected = True

    def _inject_tool_prompt_sections(self) -> None:
        """Collect per-tool prompt sections from the tool manager and append
        them to the current system prompt.  Called once after tool manager connects.
        """
        if self.tool_manager is None:
            return
        tool_sections = self.tool_manager.collect_tool_prompt_sections()
        if not tool_sections:
            return
        tool_blocks = [s.as_block() for s in tool_sections if s.as_block()]
        if not tool_blocks:
            return
        current = str(getattr(self, "system_prompt", "") or "").strip()
        appended = "\n\n".join(tool_blocks).strip()
        self.system_prompt = f"{current}\n\n{appended}" if current else appended

    async def _cleanup_tool_manager(self) -> None:
        if self.tool_manager is None:
            return
        await self.tool_manager.cleanup()
        self.tool_manager = None

    def _create_messages(self, payload: Union[str, List[Message], List[Dict[str, Any]]]) -> List[Message]:
        if isinstance(payload, str):
            return [
                Message(role="system", content=self.system_prompt),
                Message(role="user", content=payload),
            ]
        if isinstance(payload, list) and payload:
            out: List[Message] = []
            for msg in payload:
                if isinstance(msg, Message):
                    out.append(msg)
                else:
                    out.append(self._from_message_dict(msg))
            if out[0].role != "system":
                out.insert(0, Message(role="system", content=self.system_prompt))
            elif not out[0].content:
                out[0].content = self.system_prompt
            return out

        return [
            Message(role="system", content=self.system_prompt),
            Message(role="user", content=""),
        ]

    def _dump_pre_llm_context(self, *, messages: List[Message], tools: List[Dict[str, Any]]) -> None:
        try:
            task_id = str(self._active_task_id or "unknown_task")
            debug_dir = Path(self.state_store.base_dir) / "llm_call_context" / task_id
            debug_dir.mkdir(parents=True, exist_ok=True)
            file_path = debug_dir / "output.json"
            now = datetime.now(timezone.utc).isoformat()

            history: Dict[str, Any]
            if file_path.exists():
                try:
                    loaded = json.loads(file_path.read_text(encoding="utf-8"))
                    history = loaded if isinstance(loaded, dict) else {}
                except Exception:
                    history = {}
            else:
                history = {}

            calls = history.get("calls")
            if not isinstance(calls, list):
                calls = []
            created_at = str(history.get("created_at") or now)

            message_snapshot: List[Dict[str, Any]] = []
            for msg in messages or []:
                if isinstance(msg, Message):
                    message_snapshot.append(self._to_message_dict(msg))
                elif isinstance(msg, dict):
                    message_snapshot.append(dict(msg))
                else:
                    message_snapshot.append({"role": str(getattr(msg, "role", "")), "content": str(getattr(msg, "content", ""))})

            tool_snapshot: List[Dict[str, Any]] = []
            for tool in tools or []:
                if not isinstance(tool, dict):
                    continue
                tool_snapshot.append(
                    {
                        "tool_name": str(tool.get("tool_name") or ""),
                        "description": str(tool.get("description") or ""),
                        "parameters": tool.get("parameters") if isinstance(tool.get("parameters"), dict) else {},
                    }
                )

            role_prompts: List[str] = []
            for item in message_snapshot:
                if not isinstance(item, dict):
                    continue
                if str(item.get("role") or "") != "system":
                    continue
                role_prompts.append(str(item.get("content") or ""))

            calls.append(
                {
                    "call_index": len(calls) + 1,
                    "timestamp_utc": now,
                    "role_prompts": role_prompts,
                    "messages": message_snapshot,
                    "tools": tool_snapshot,
                }
            )

            history = {
                "task_id": task_id,
                "created_at": created_at,
                "updated_at": now,
                "calls": calls,
            }

            file_path.write_text(
                json.dumps(history, ensure_ascii=False, indent=2, default=str),
                encoding="utf-8",
            )
        except Exception:
            # Debug snapshot failure must not impact execution.
            pass

    def _default_context_layers(self, *, query: str) -> Dict[str, Any]:
        return self._context_state_helper.default_context_layers(query=query)

    def _resolve_expected_output_files(
        self,
        *,
        query: str,
        existing: Optional[Iterable[str]] = None,
    ) -> List[str]:
        out: List[str] = []
        seen: set[str] = set()

        def _add_path(raw: Any) -> None:
            path = str(raw or "").strip().replace("\\", "/")
            lowered = path.lower()
            if not path or lowered in seen:
                return
            seen.add(lowered)
            out.append(path)

        def _looks_like_output_file_path(raw: Any) -> bool:
            normalized = str(raw or "").strip().replace("\\", "/").rstrip("/")
            if not normalized:
                return False
            if self.work_dir:
                candidate = Path(normalized)
                if not candidate.is_absolute():
                    candidate = Path(self.work_dir) / normalized
                try:
                    if candidate.exists():
                        return candidate.is_file()
                except Exception:
                    pass
            name = normalized.rsplit("/", 1)[-1]
            return bool(name and name not in {".", ".."} and "." in name)

        def _within_write_scope(raw: Any, scopes: Iterable[str]) -> bool:
            normalized = str(raw or "").strip().replace("\\", "/").strip("/")
            if not normalized:
                return False
            for scope in scopes:
                base = str(scope or "").strip().replace("\\", "/").strip("/")
                if base in {"", "."}:
                    return True
                if normalized == base or normalized.startswith(base.rstrip("/") + "/"):
                    return True
            return False

        configured_write_paths = [
            str(item or "").strip().replace("\\", "/")
            for item in self.file_system_write_paths
            if str(item or "").strip()
        ]
        configured_write_scope = {item.lower() for item in configured_write_paths}
        if configured_write_scope:
            if isinstance(existing, Iterable) and not isinstance(existing, (str, bytes)):
                for item in existing:
                    normalized = str(item or "").strip().replace("\\", "/")
                    if _looks_like_output_file_path(normalized) and _within_write_scope(normalized, configured_write_paths):
                        _add_path(normalized)
            for item in configured_write_paths:
                if _looks_like_output_file_path(item):
                    _add_path(item)
            for item in self._extract_expected_output_files(query):
                normalized = str(item or "").strip().replace("\\", "/")
                if _looks_like_output_file_path(normalized) and _within_write_scope(normalized, configured_write_paths):
                    _add_path(normalized)
            return out

        if isinstance(existing, Iterable) and not isinstance(existing, (str, bytes)):
            for item in existing:
                _add_path(item)

        for item in self._extract_expected_output_files(query):
            _add_path(item)

        normalized_query = str(query or "").replace("\\", "/").lower()
        for item in self.file_system_write_paths:
            normalized = str(item or "").strip().replace("\\", "/")
            if normalized and _looks_like_output_file_path(normalized) and normalized.lower() in normalized_query:
                _add_path(normalized)

        if (
            not out
            and len(self.file_system_write_paths) == 1
            and _looks_like_output_file_path(self.file_system_write_paths[0])
            and re.search(r"(?:修改|编辑|替换|追加|补充|更新|局部|append|replace|edit|update)", str(query or ""), re.IGNORECASE)
        ):
            _add_path(self.file_system_write_paths[0])

        return out

    def _expected_output_files(self, *, query: str) -> List[str]:
        task_contract = self._context_layers.get("task_contract")
        existing: Optional[Iterable[str]] = None
        if isinstance(task_contract, dict) and isinstance(task_contract.get("expected_output_files"), list):
            existing = task_contract.get("expected_output_files")
        resolved = self._resolve_expected_output_files(query=query, existing=existing)
        if isinstance(task_contract, dict):
            task_contract["expected_output_files"] = list(resolved)
        return resolved

    @classmethod
    def _is_write_like_tool_name(cls, tool_name: Any) -> bool:
        return str(tool_name or "").strip() in cls.WRITE_LIKE_TOOL_NAMES

    @staticmethod
    def _append_unique_path(out: List[str], seen: set[str], value: Any) -> None:
        normalized = str(value or "").strip().replace("\\", "/")
        lowered = normalized.lower()
        if not normalized or lowered in seen:
            return
        seen.add(lowered)
        out.append(normalized)

    @staticmethod
    def _extract_expected_edit_steps(query: str) -> List[Dict[str, str]]:
        text = str(query or "")
        if not text:
            return []

        steps: List[Dict[str, str]] = []
        seen: set[Tuple[str, str, str]] = set()

        replace_patterns = [
            re.compile(
                r"(?:把|将)\s*[“\"](?P<source>.+?)[”\"]\s*(?:改成|改为|替换为)\s*[“\"](?P<target>.+?)[”\"]"
            ),
            re.compile(
                r"(?:把|将)\s*[\"'](?P<source>.+?)[\"']\s*(?:改成|改为|替换为)\s*[\"'](?P<target>.+?)[\"']"
            ),
            re.compile(
                r"(?:把|将)(?:所有)?\s*(?P<source>[^\s“”\"'；;，,。]+)\s*(?:改成|改为|替换为)\s*(?P<target>[^\s“”\"'；;，,。]+)"
            ),
            re.compile(
                r"(?:replace|change)\s*[“\"](?P<source>.+?)[”\"]\s*(?:with|to)\s*[“\"](?P<target>.+?)[”\"]",
                re.IGNORECASE,
            ),
            re.compile(
                r"(?:replace|change)\s*[\"'](?P<source>.+?)[\"']\s*(?:with|to)\s*[\"'](?P<target>.+?)[\"']",
                re.IGNORECASE,
            ),
            re.compile(
                r"(?:replace|change)(?:\s+every|\s+all)?\s*(?P<source>[^\s“”\"'；;，,。]+)\s*(?:with|to)\s*(?P<target>[^\s“”\"'；;，,。]+)",
                re.IGNORECASE,
            ),
        ]
        append_patterns = [
            re.compile(
                r"(?:在文末)?(?:追加|添加|补充)(?:一个|一段|一节|一小节|一个小节|章节|标题)?[“\"](?P<marker>.+?)[”\"]"
            ),
            re.compile(
                r"(?:在文末)?(?:追加|添加|补充)(?:一个|一段|一节|一小节|一个小节|章节|标题)?[\"'](?P<marker>.+?)[\"']"
            ),
            re.compile(
                r"(?:append|add)\s+(?:a\s+)?(?:section|subsection|heading)\s+(?:named|called)?\s*[\"“](?P<marker>.+?)[\"”]",
                re.IGNORECASE,
            ),
            re.compile(
                r"(?:append|add)\s+(?:a\s+)?(?:section|subsection|heading)\s+(?:named|called)?\s*['](?P<marker>.+?)[']",
                re.IGNORECASE,
            ),
        ]
        insert_patterns = [
            re.compile(
                r"(?:insert|add)\s+(?:a\s+)?(?:section|subsection|heading)\s+(?:named|called)?\s*[\"“](?P<marker>.+?)[\"”].{0,80}?\s+before\s+(?:the\s+)?[\"“](?P<before>.+?)[\"”]",
                re.IGNORECASE,
            ),
            re.compile(
                r"(?:insert|add)\s+(?:a\s+)?(?:section|subsection|heading)\s+(?:named|called)?\s*['](?P<marker>.+?)['].*?\s+before\s+(?:the\s+)?['](?P<before>.+?)[']",
                re.IGNORECASE,
            ),
            re.compile(
                r"(?:在)?(?P<before>#+\s*.+?)\s*(?:之前|前面).{0,24}(?:插入|添加|加入)(?:一个|一段|一节|一小节|标题)?[“\"](?P<marker>.+?)[”\"]"
            ),
            re.compile(
                r"(?:在)?(?P<before>#+\s*.+?)\s*(?:之前|前面).{0,24}(?:插入|添加|加入)(?:一个|一段|一节|一小节|标题)?[\"'](?P<marker>.+?)[\"']"
            ),
        ]

        for pattern in replace_patterns:
            for match in pattern.finditer(text):
                source = str(match.group("source") or "").strip().strip(".,;:，。；：")
                target = str(match.group("target") or "").strip().strip(".,;:，。；：")
                fingerprint = ("replace", source, target)
                if not source or not target or fingerprint in seen:
                    continue
                seen.add(fingerprint)
                steps.append(
                    {
                        "kind": "replace",
                        "source": source,
                        "target": target,
                        "label": f"replace `{source}` -> `{target}`",
                    }
                )

        for pattern in append_patterns:
            for match in pattern.finditer(text):
                marker = str(match.group("marker") or "").strip().strip(".,;:，。；：")
                fingerprint = ("append_marker", marker, "")
                if not marker or fingerprint in seen:
                    continue
                seen.add(fingerprint)
                steps.append(
                    {
                        "kind": "section_marker",
                        "marker": marker,
                        "requires_nonempty_content": True,
                        "label": f"append section `{marker}`",
                    }
                )

        for match in re.finditer(r"(?:追加|添加|补充).{0,20}(?P<marker>##\s*[^\n；;。]+)", text):
            marker = str(match.group("marker") or "").strip().strip(".,;:，。；：")
            fingerprint = ("append_marker", marker, "")
            if not marker or fingerprint in seen:
                continue
            seen.add(fingerprint)
            steps.append(
                {
                    "kind": "section_marker",
                    "marker": marker,
                    "requires_nonempty_content": True,
                    "label": f"append section `{marker}`",
                }
            )

        for pattern in insert_patterns:
            for match in pattern.finditer(text):
                marker = str(match.group("marker") or "").strip().strip(".,;:，。；：")
                before = str(match.group("before") or "").strip().strip(".,;:，。；：")
                fingerprint = ("section_marker_before", marker, before)
                if not marker or not before or fingerprint in seen:
                    continue
                seen.add(fingerprint)
                steps.append(
                    {
                        "kind": "section_marker",
                        "marker": marker,
                        "before_marker": before,
                        "requires_nonempty_content": True,
                        "label": f"insert section `{marker}` before `{before}`",
                    }
                )

        return steps

    def _expected_edit_steps(self, *, query: str) -> List[Dict[str, str]]:
        task_contract = self._context_layers.get("task_contract")
        if isinstance(task_contract, dict) and isinstance(task_contract.get("expected_edit_steps"), list):
            existing = [
                item
                for item in task_contract.get("expected_edit_steps") or []
                if isinstance(item, dict)
            ]
        else:
            existing = []
        resolved = existing or self._extract_expected_edit_steps(query=query)
        if isinstance(task_contract, dict):
            task_contract["expected_edit_steps"] = list(resolved)
        return resolved

    def _primary_edit_target_path(self) -> str:
        if len(self.file_system_write_paths) != 1:
            return ""
        return str(self.file_system_write_paths[0] or "").strip().replace("\\", "/")

    def _read_workspace_file_text(self, relative_path: str) -> str:
        normalized = str(relative_path or "").strip().replace("\\", "/")
        if not normalized:
            return ""
        if not self.work_dir:
            return ""
        try:
            return (Path(self.work_dir) / normalized).read_text(encoding="utf-8", errors="ignore")
        except Exception:
            return ""

    @staticmethod
    def _normalize_heading_marker(value: str) -> str:
        text = str(value or "").strip()
        if not text:
            return ""
        text = re.sub(r"^#+\s*", "", text)
        text = re.sub(r"\s+", " ", text).strip()
        return text.strip("`'\"“”‘’.,;:，。；：()（）[]【】")

    @classmethod
    def _find_heading_line_index(cls, lines: List[str], marker: str) -> int:
        raw_target = str(marker or "").strip()
        normalized_target = cls._normalize_heading_marker(raw_target)
        if not raw_target and not normalized_target:
            return -1
        for index, line in enumerate(lines):
            line_text = str(line or "").strip()
            if not line_text:
                continue
            if raw_target and line_text == raw_target:
                return index
            normalized_line = cls._normalize_heading_marker(line_text)
            if normalized_target and normalized_line == normalized_target:
                return index
            if (
                normalized_target
                and normalized_line
                and min(len(normalized_target), len(normalized_line)) >= 6
                and SequenceMatcher(None, normalized_target, normalized_line).ratio() >= 0.82
            ):
                return index
        return -1

    @staticmethod
    def _section_has_nonempty_body(lines: List[str], marker_index: int) -> bool:
        if marker_index < 0:
            return False
        for line in lines[marker_index + 1:]:
            stripped = str(line).strip()
            if not stripped:
                continue
            if stripped.startswith("#"):
                return False
            return True
        return False

    @staticmethod
    def _section_is_before_anchor(text: str, marker: str, before_marker: str) -> bool:
        lines = str(text or "").splitlines()
        marker_index = LLMAgent._find_heading_line_index(lines, marker)
        before_index = LLMAgent._find_heading_line_index(lines, before_marker)
        if marker_index < 0 or before_index < 0:
            return False
        return marker_index < before_index

    def _collect_pending_edit_steps(self, *, query: str) -> List[Dict[str, str]]:
        steps = self._expected_edit_steps(query=query)
        if not steps:
            return []
        target_path = self._primary_edit_target_path()
        if not target_path:
            return steps
        text = self._read_workspace_file_text(target_path)
        if not text:
            return steps

        pending: List[Dict[str, str]] = []
        lines = str(text or "").splitlines()
        for step in steps:
            kind = str(step.get("kind") or "").strip()
            if kind == "replace":
                target = str(step.get("target") or "").strip()
                if target and target in text:
                    continue
            elif kind == "section_marker":
                marker = str(step.get("marker") or "").strip()
                marker_index = self._find_heading_line_index(lines, marker)
                if not marker or marker_index < 0:
                    pending.append(step)
                    continue
                requires_nonempty_content = bool(step.get("requires_nonempty_content"))
                if requires_nonempty_content and not self._section_has_nonempty_body(lines, marker_index):
                    pending.append(step)
                    continue
                before_marker = str(step.get("before_marker") or "").strip()
                if before_marker and not self._section_is_before_anchor(text, marker, before_marker):
                    pending.append(step)
                    continue
                continue
            else:
                pending.append(step)
                continue
            pending.append(step)
        return pending

    @staticmethod
    def _query_requires_source_paths(query: str) -> bool:
        text = str(query or "").strip()
        if not text:
            return False
        return bool(
            re.search(
                r"(source\s+relative\s+path|source\s+path|relative\s+path|path\s+it\s+came\s+from|来源路径|相对路径|出处|来源)",
                text,
                re.IGNORECASE,
            )
        )

    @staticmethod
    def _query_requires_grouping_support_paths(query: str) -> bool:
        text = str(query or "").strip()
        if not text:
            return False
        return bool(
            re.search(
                r"(grouped\s+by\s+owner|by\s+owner|按负责人|负责人分组|owner\s+section|group\s+by\s+assignee)",
                text,
                re.IGNORECASE,
            )
        )

    def _candidate_source_paths(self, *, query: str) -> List[str]:
        expected_outputs = {item.lower() for item in self._expected_output_files(query=query)}
        evidence_raw = self._context_layers.get("evidence_cache")
        out: List[str] = []
        seen: set[str] = set()
        if not isinstance(evidence_raw, list):
            return out
        for item in evidence_raw:
            if not isinstance(item, dict):
                continue
            kind = str(item.get("kind") or "").strip()
            if kind not in {"file_read", "search_hit"}:
                continue
            path = str(item.get("path") or "").strip().replace("\\", "/")
            lowered = path.lower()
            if not path or lowered in seen or lowered in expected_outputs:
                continue
            seen.add(lowered)
            out.append(path)
        return out

    def _existing_download_relative_paths(self) -> List[str]:
        work_dir = str(self.work_dir or "").strip()
        if not work_dir:
            return []
        root = Path(work_dir)
        downloads_dir = root / "downloads"
        if not downloads_dir.exists() or not downloads_dir.is_dir():
            return []
        out: List[str] = []
        seen: set[str] = set()
        try:
            for child in sorted(downloads_dir.rglob("*")):
                if not child.is_file():
                    continue
                rel_path = str(child.resolve().relative_to(root.resolve())).replace("\\", "/")
                lowered = rel_path.lower()
                if not rel_path or lowered in seen:
                    continue
                seen.add(lowered)
                out.append(rel_path)
        except Exception:
            return []
        return out

    def _output_references_existing_downloads(self, *, query: str) -> bool:
        output_paths = self._expected_output_files(query=query)
        if not output_paths:
            return False
        existing_downloads = self._existing_download_relative_paths()
        if not existing_downloads:
            return False
        combined_output = "\n".join(
            [self._read_workspace_file_text(path) for path in output_paths if str(path).strip()]
        )
        if not combined_output.strip():
            return False
        lowered_output = combined_output.lower()
        return any(path.lower() in lowered_output for path in existing_downloads)

    def _download_action_applies_to_current_task(self, *, query: str) -> bool:
        text = str(query or "")
        lowered_text = text.lower()
        negative_markers = (
            "无arxiv id需要下载",
            "无 arxiv id 需要下载",
            "无 arxiv id 可下载",
            "无文件下载",
            "无需执行实际下载",
            "无需执行下载",
            "无需下载",
            "no arxiv id to download",
            "no files to download",
            "no download required",
            "skip download because no candidate",
        )
        if any(marker in text or marker in lowered_text for marker in negative_markers):
            return False

        expected_outputs = [item.lower() for item in self._expected_output_files(query=query)]
        if any(
            output == "download_manifest.md"
            or output.startswith("downloads/")
            or "/downloads/" in output
            for output in expected_outputs
        ):
            return True

        write_paths = [
            str(item or "").strip().replace("\\", "/").lower()
            for item in self.file_system_write_paths
            if str(item or "").strip()
        ]
        if any(
            path == "download_manifest.md"
            or path.startswith("downloads/")
            or "/downloads/" in path
            for path in write_paths
        ):
            return True

        role_markers = (
            "role type: file operator",
            "current role: file operator",
            "pdf 下载员",
            "pdf downloader",
            "download manifest",
            "download_manifest.md",
        )
        return any(marker in lowered_text for marker in role_markers)

    def _collect_source_path_issues(
        self,
        *,
        query: str,
    ) -> List[str]:
        if not self._query_requires_source_paths(query):
            return []
        output_paths = self._expected_output_files(query=query)
        if not output_paths:
            return []
        candidate_paths = self._candidate_source_paths(query=query)
        if not candidate_paths:
            return []

        issues: List[str] = []
        all_output_text = ""
        for output_path in output_paths:
            text = self._read_workspace_file_text(output_path)
            if not text:
                issues.append(f"{output_path} is missing or empty")
                continue
            all_output_text += "\n" + text
            if not any(path in text for path in candidate_paths):
                issues.append(f"{output_path} does not cite any source path")

        if self._query_requires_grouping_support_paths(query):
            support_paths = [
                path
                for path in candidate_paths
                if re.search(r"(?:^|/)(?:owners?|roster|assignees?|mapping)(?:/|$|\.)", path, re.IGNORECASE)
            ]
            for support_path in support_paths:
                if support_path not in all_output_text:
                    issues.append(f"missing supporting source path `{support_path}` for grouping")
        return issues

    @staticmethod
    def _used_tool_names(*, messages: List[Message]) -> set[str]:
        used: set[str] = set()
        for message in messages:
            if message.role == "tool":
                tool_name = str(message.name or "").strip()
                if tool_name:
                    used.add(tool_name)
                continue
            if message.role != "assistant" or not message.tool_calls:
                continue
            for call in list(message.tool_calls or []):
                tool_name = str(call.get("tool_name") or "").strip()
                if tool_name:
                    used.add(tool_name)
        return used

    @staticmethod
    def _text_contains_any(text: str, tokens: Iterable[str]) -> bool:
        haystack = str(text or "").lower()
        for token in tokens:
            needle = str(token or "").strip().lower()
            if needle and needle in haystack:
                return True
        return False

    def _available_tool_names(self) -> set[str]:
        if self.tool_manager is not None:
            tool_index = getattr(self.tool_manager, "_tool_index", None)
            if isinstance(tool_index, dict):
                return {str(name).strip() for name in tool_index.keys() if str(name).strip()}
        return {str(name).strip() for name in self.allowed_tool_keys if str(name).strip()}

    def _is_tool_available(self, tool_name: str) -> bool:
        target = str(tool_name or "").strip()
        if not target:
            return False
        available = self._available_tool_names()
        if target in available:
            return True
        server_name = target.split("---", 1)[0]
        return any(name.startswith(f"{server_name}---") for name in available)

    @staticmethod
    def _query_requires_network_search(query: str) -> bool:
        text = str(query or "").strip()
        if not text:
            return False
        negative_patterns = (
            r"(不要|无需|无须|不用|禁止)[^。\n]{0,16}(联网|搜索|检索|网页|网站)",
            r"(do\s+not|don't|no\s+need\s+to|without)\s+(search|browse|use\s+the\s+web|go\s+online)",
        )
        for pattern in negative_patterns:
            if re.search(pattern, text, re.IGNORECASE):
                return False
        direct_tokens = (
            "联网",
            "网络搜索",
            "联网搜索",
            "网页搜索",
            "网站搜索",
            "站点搜索",
            "站点限定",
            "site_scoped",
            "site scoped",
            "site-scoped",
            "search the web",
            "web search",
            "新闻",
            "资讯",
            "动态",
            "semantic scholar",
            "arxiv",
            "doi",
            "论文",
            "paper",
        )
        if LLMAgent._text_contains_any(text, direct_tokens):
            return True

        search_verbs = (
            "搜索",
            "检索",
            "查找",
            "查询",
            "搜集",
            "收集",
            "search",
            "find",
            "lookup",
        )
        strong_external_targets = (
            "网页",
            "网站",
            "站点",
            "互联网",
            "新闻",
            "资讯",
            "动态",
            "论文",
            "paper",
            "arxiv",
            "doi",
            "semantic scholar",
        )
        soft_external_targets = ("资料", "信息", "资源")
        local_targets = (
            "工作区",
            "文件",
            "目录",
            "路径",
            "段落",
            "read_file",
            "search_file",
            "list_files",
        )
        if LLMAgent._text_contains_any(text, search_verbs):
            if LLMAgent._text_contains_any(text, strong_external_targets):
                return True
            if (
                LLMAgent._text_contains_any(text, soft_external_targets)
                and not LLMAgent._text_contains_any(text, local_targets)
            ):
                return True
        return False

    @staticmethod
    def _query_has_direct_network_inputs(query: str) -> bool:
        text = str(query or "").strip()
        if not text:
            return False
        return bool(
            re.search(
                r"(https?://|arxiv\.org/(?:abs|pdf)/|pdf\s*url\s*:|doi\s*:)",
                text,
                re.IGNORECASE,
            )
        )

    @staticmethod
    def _query_prefers_paper_search(query: str) -> bool:
        text = str(query or "").strip()
        if not text:
            return False
        return bool(re.search(r"(论文|paper|arxiv|semantic scholar|doi|research)", text, re.IGNORECASE))

    @staticmethod
    def _query_team_role_category(query: str) -> str:
        text = str(query or "").strip()
        if not text:
            return ""
        role_map = {
            "collector": ("role type: collector",),
            "browser_operator": ("role type: browser operator",),
            "file_operator": ("role type: file operator",),
            "analyst": ("role type: analyst",),
            "publisher": ("role type: publisher",),
            "writer": ("role type: writer",),
        }
        lowered = text.lower()
        for role_key, markers in role_map.items():
            if any(marker in lowered for marker in markers):
                return role_key
        return ""

    @staticmethod
    def _query_requires_download_action(query: str) -> bool:
        text = str(query or "").strip()
        if not text:
            return False
        negative_cn_patterns = (
            r"(不需要|无需|不用|不要|不必)\s*下载",
            r"只需要[^。；\n]{0,40}(检索|搜索|整理|写入|写文件)[^。；\n]{0,40}(不需要|无需|不用|不要|不必)\s*下载",
        )
        for pattern in negative_cn_patterns:
            if re.search(pattern, text, re.IGNORECASE):
                return False

        lowered = text.lower()
        negative_en_patterns = (
            r"\b(?:do\s+not|don't|no\s+need\s+to|not\s+required\s+to|without\s+having\s+to)\s+download(?:er|ing|ed|s)?\b",
            r"\bonly\s+need\s+to\s+(?:search|collect|write|summari[sz]e)[^.:\n]{0,60}\b(?:do\s+not|don't|no\s+need\s+to)\s+download(?:er|ing|ed|s)?\b",
        )
        for pattern in negative_en_patterns:
            if re.search(pattern, lowered, re.IGNORECASE):
                return False

        if "下载" in text:
            return True
        return bool(re.search(r"\bdownload(?:er|ing|ed|s)?\b", lowered, re.IGNORECASE))

    @staticmethod
    def _query_requires_chart_action(query: str) -> bool:
        text = str(query or "").strip()
        if not text:
            return False
        return bool(re.search(r"(图表|柱状图|折线图|饼图|chart|graph|plot)", text, re.IGNORECASE))

    @classmethod
    def _query_requires_external_tool_action(cls, query: str) -> bool:
        return (
            cls._query_requires_network_search(query)
            or cls._query_requires_download_action(query)
            or cls._query_requires_chart_action(query)
        )

    @classmethod
    def _team_role_owns_network_search_action(cls, query: str) -> bool:
        role = cls._query_team_role_category(query)
        if not role:
            return True
        return role in {"collector", "browser_operator"}

    @classmethod
    def _team_role_owns_download_action(cls, query: str) -> bool:
        role = cls._query_team_role_category(query)
        if not role:
            return True
        return role == "file_operator"

    def _collect_tool_action_issues(
        self,
        *,
        messages: List[Message],
        query: str,
    ) -> List[str]:
        used_tools = self._used_tool_names(messages=messages)
        if not used_tools and not self._query_requires_external_tool_action(query):
            return []

        issues: List[str] = []
        requires_network_search = self._query_requires_network_search(query)
        if requires_network_search and self._query_has_direct_network_inputs(query):
            requires_network_search = False
        if requires_network_search and not self._team_role_owns_network_search_action(query):
            requires_network_search = False

        if requires_network_search:
            has_search = (
                "site_scoped_search---run" in used_tools
                or "paper_search---run" in used_tools
                or any(name.startswith("browser_use---") for name in used_tools)
            )
            if not has_search:
                search_available = (
                    self._is_tool_available("site_scoped_search---run")
                    or self._is_tool_available("paper_search---run")
                    or self._is_tool_available("browser_use---run")
                )
                if search_available:
                    issues.append("task requires network search but no search tool was called")
                else:
                    issues.append("task requires network search but no search tool is available in current scope")

        requires_download_action = self._query_requires_download_action(query)
        if requires_download_action and not self._team_role_owns_download_action(query):
            requires_download_action = False
        download_action_satisfied = (
            "downloader---download" in used_tools
            or self._output_references_existing_downloads(query=query)
        )
        if (
            requires_download_action
            and self._download_action_applies_to_current_task(query=query)
            and not download_action_satisfied
        ):
            if self._is_tool_available("downloader---download"):
                issues.append("task requires downloading resources but downloader---download was not called")
            else:
                issues.append("task requires downloading resources but downloader---download is unavailable in current scope")

        requires_chart_action = self._query_requires_chart_action(query)
        if requires_chart_action and "chart_generator---generate_chart" not in used_tools:
            if self._is_tool_available("chart_generator---generate_chart"):
                issues.append("task requires chart generation but chart_generator---generate_chart was not called")
            # In scheduler mode the local toolkit intentionally has no chart
            # generator.  The delegated CLI may create the chart as part of
            # its deliverable, so tool absence is not a local failure.

        if not issues and (requires_network_search or requires_download_action or requires_chart_action) and not used_tools:
            issues.append("task requires external tool actions but no tool was called")
        return issues

    @staticmethod
    def _default_compaction_state() -> Dict[str, Any]:
        return TaskContextStateHelper.default_compaction_state()

    def _sync_context_state_from_state(self, *, state: Dict[str, Any], query: str) -> None:
        self._context_state_helper.sync_from_state(state=state, query=query)

    def _sync_context_state_to_state(self, state: Dict[str, Any]) -> None:
        self._context_state_helper.sync_to_state(state)

    def _sync_file_runtime_from_state(self, *, state: Dict[str, Any]) -> None:
        self.file_runtime.load_state(state.get("file_state"))

    def _sync_file_runtime_to_state(self, state: Dict[str, Any]) -> None:
        state["file_state"] = self.file_runtime.dump_state()

    def _artifact_root_dir(self) -> Path:
        task_id = str(self._active_task_id or "unknown_task")
        root = Path(self.state_store.base_dir) / "artifacts" / task_id
        root.mkdir(parents=True, exist_ok=True)
        return root

    @staticmethod
    def _safe_filename_fragment(value: str) -> str:
        text = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(value or "").strip())
        text = text.strip("._")
        return text[:48] or "artifact"

    @staticmethod
    def _truncate_text(text: Any, *, limit: int = 240) -> str:
        value = str(text or "").strip()
        if len(value) <= limit:
            return value
        return value[:limit].rstrip() + "..."

    def _relativize_to_work_dir(self, value: Any) -> str:
        text = str(value or "").strip().replace("\\", "/")
        if not text:
            return ""
        candidate = Path(text)
        try:
            resolved = candidate.resolve()
        except Exception:
            return text
        if not self.work_dir:
            return str(resolved).replace("\\", "/")
        try:
            work_root = Path(self.work_dir).resolve()
            return str(resolved.relative_to(work_root)).replace("\\", "/")
        except Exception:
            return str(resolved).replace("\\", "/")

    def _store_artifact(self, *, kind: str, content: Any, extension: str = "txt") -> str:
        self._artifact_sequence += 1
        safe_kind = self._safe_filename_fragment(kind)
        ext = self._safe_filename_fragment(extension).lstrip(".") or "txt"
        file_name = f"{self._artifact_sequence:04d}_{safe_kind}.{ext}"
        target = self._artifact_root_dir() / file_name
        if ext == "json":
            try:
                serialized = json.dumps(content, ensure_ascii=False, indent=2, default=str)
            except Exception:
                serialized = json.dumps({"value": str(content)}, ensure_ascii=False, indent=2)
        else:
            serialized = str(content or "")
        target.write_text(serialized, encoding="utf-8")
        rel_path = Path("artifacts") / str(self._active_task_id or "unknown_task") / file_name
        artifact_meta = {
            "path": rel_path.as_posix(),
            "kind": safe_kind,
            "chars": len(serialized),
        }
        artifact_list = self._context_layers.setdefault("artifacts", [])
        if isinstance(artifact_list, list):
            artifact_list.append(artifact_meta)
            if len(artifact_list) > ARTIFACT_HISTORY_MAX_ITEMS:
                del artifact_list[:-ARTIFACT_HISTORY_MAX_ITEMS]
        return rel_path.as_posix()

    @staticmethod
    def _message_payload_char_count(message: Message) -> int:
        total = len(LLMAgent._message_text(message))
        for call in list(getattr(message, "tool_calls", []) or []):
            total += len(LLMAgent._normalize_tool_arguments(call.get("arguments")))
        metadata = getattr(message, "metadata", None)
        if isinstance(metadata, dict) and metadata:
            try:
                total += len(json.dumps(metadata, ensure_ascii=False, default=str))
            except Exception:
                total += len(str(metadata))
        return total

    @staticmethod
    def _is_context_summary_message(message: Optional[Message]) -> bool:
        if message is None:
            return False
        metadata = getattr(message, "metadata", None)
        if isinstance(metadata, dict) and metadata.get("synthetic") == "context_summary":
            return True
        return False

    @staticmethod
    def _is_context_boundary_message(message: Optional[Message]) -> bool:
        if message is None:
            return False
        metadata = getattr(message, "metadata", None)
        return isinstance(metadata, dict) and metadata.get("synthetic") == "context_boundary"

    @staticmethod
    def _is_context_attachment_message(message: Optional[Message]) -> bool:
        if message is None:
            return False
        metadata = getattr(message, "metadata", None)
        return isinstance(metadata, dict) and metadata.get("synthetic") == "context_attachment"

    @staticmethod
    def _is_context_synthetic_message(message: Optional[Message]) -> bool:
        return (
            LLMAgent._is_context_summary_message(message)
            or LLMAgent._is_context_boundary_message(message)
            or LLMAgent._is_context_attachment_message(message)
        )

    @staticmethod
    def _normalize_intent_tokens(text: str) -> List[str]:
        raw = str(text or "").lower()
        tokens = re.findall(r"[a-z0-9]{2,}|[\u4e00-\u9fff]{2,}", raw)
        stopwords = {
            "最新",
            "新闻",
            "动态",
            "相关",
            "近7天",
            "近一周",
            "近一个月",
            "最近",
            "搜索",
            "收集",
            "中文",
            "ai",
        }
        out: List[str] = []
        seen: set[str] = set()
        for token in tokens:
            if token in stopwords or token in seen:
                continue
            seen.add(token)
            out.append(token)
        return out[:12]

    @staticmethod
    def _token_jaccard(left: List[str], right: List[str]) -> float:
        if not left or not right:
            return 0.0
        left_set = set(left)
        right_set = set(right)
        union = left_set | right_set
        if not union:
            return 0.0
        return len(left_set & right_set) / len(union)

    @staticmethod
    def _normalize_intent_path(value: Any) -> str:
        return str(value or "").strip().replace("\\", "/").lower()

    @staticmethod
    def _coerce_intent_int(value: Any, default: int = 0) -> int:
        try:
            return int(value)
        except Exception:
            return default

    def _tool_call_intent_key(self, *, call: ToolCall, metadata: Optional[Dict[str, Any]] = None) -> str:
        metadata = metadata if isinstance(metadata, dict) else {}
        tool_name = str(call.get("tool_name") or "").strip()
        parsed_args = self._parse_tool_call_args(call)

        if tool_name == "file_system---read_file":
            raw_paths = parsed_args.get("paths")
            if isinstance(raw_paths, list) and raw_paths:
                paths = [self._normalize_intent_path(item) for item in raw_paths if str(item or "").strip()]
            else:
                paths = [
                    self._normalize_intent_path(
                        parsed_args.get("path") or metadata.get("read_path")
                    )
                ]
            paths = [path for path in paths if path]
            line = parsed_args.get("line")
            if line is not None:
                center = self._coerce_intent_int(line)
                context = self._coerce_intent_int(parsed_args.get("context_lines"), 20)
                start = max(1, center - max(0, context)) if center > 0 else 0
                end = center + max(0, context) if center > 0 else 0
            else:
                start = self._coerce_intent_int(parsed_args.get("start_line"), 0)
                end = self._coerce_intent_int(parsed_args.get("end_line"), 0)
            range_key = f"{start}-{end}" if start or end else "full"
            return "read:" + ",".join(paths or ["unknown"]) + ":" + range_key

        if tool_name == "file_system---search_file_content":
            query = str(parsed_args.get("content") or metadata.get("query") or "").strip().lower()
            parent = self._normalize_intent_path(parsed_args.get("parent_path") or ".")
            pattern = str(parsed_args.get("file_pattern") or "*").strip().lower()
            return f"search_content:{parent}:{pattern}:{query}"

        if tool_name == "file_system---search_file_name":
            query = str(parsed_args.get("file") or metadata.get("query") or "").strip().lower()
            parent = self._normalize_intent_path(parsed_args.get("parent_path") or ".")
            return f"search_name:{parent}:{query}"

        if tool_name == "file_system---list_files":
            path = self._normalize_intent_path(parsed_args.get("path") or metadata.get("query") or ".")
            glob = str(parsed_args.get("glob") or parsed_args.get("file_pattern") or "*").strip().lower()
            return f"list:{path}:{glob}"

        if self._is_write_like_tool_name(tool_name):
            path = self._normalize_intent_path(parsed_args.get("path") or metadata.get("write_path"))
            return f"write:{tool_name}:{path or 'unknown'}"

        if tool_name in {"cli---search", "site_scoped_search---run", "paper_search---run"}:
            query = str(
                parsed_args.get("query")
                or parsed_args.get("pattern")
                or metadata.get("query")
                or ""
            ).strip().lower()
            scope = self._normalize_intent_path(parsed_args.get("path") or parsed_args.get("parent_path") or ".")
            return f"search:{tool_name}:{scope}:{query}"

        return f"{tool_name}::{self._normalize_tool_arguments(call.get('arguments'))}"

    def _refresh_working_summary(self, *, query: str) -> None:
        self._context_summary_helper.refresh_working_summary(query=query)

    def _build_context_summary_message(self, *, query: str) -> Message:
        return self._context_summary_helper.build_context_summary_message(query=query)

    def _maybe_compact_messages(
        self,
        *,
        messages: List[Message],
        query: str,
        tools: Optional[List[Dict[str, Any]]] = None,
        force: bool = False,
    ) -> List[Message]:
        return self._context_compaction_helper.maybe_compact_messages(
            messages=messages,
            query=query,
            tools=tools,
            force=force,
        )

    def _load_or_init_state(
        self,
        *,
        query: str,
        task_id: Optional[str],
        resume: bool,
        rollback_to: Optional[Union[str, int]],
        meta: Optional[Dict[str, Any]] = None,
    ) -> Tuple[str, Dict[str, Any], Optional[Dict[str, Any]]]:
        if task_id is None:
            task_id = self.state_store.build_task_id()

        selected_checkpoint: Optional[Dict[str, Any]] = None

        if resume:
            state = self.state_store.load(task_id)
            if state is None:
                raise ValueError(f"Task id not found for resume: {task_id}")
            if rollback_to is not None:
                state, selected_checkpoint = self.state_store.rollback(state, rollback_to)
                self.state_store.add_checkpoint(state, reason=f"rollback_to:{selected_checkpoint['id']}")
            self._sync_context_state_from_state(state=state, query=query)
            self._sync_file_runtime_from_state(state=state)
            self._sync_file_runtime_to_state(state)
            self._sync_context_state_to_state(state)
            self.state_store.save(state)
            return task_id, state, selected_checkpoint

        # new task
        self.runtime = Runtime(tag=self.tag)
        messages = self._create_messages(query)
        state = self.state_store.create_state(
            task_id=task_id,
            query=query,
            runtime=self.runtime.to_dict(),
            messages=[self._to_message_dict(m) for m in messages],
            meta=meta,
        )
        self._sync_context_state_from_state(state=state, query=query)
        self._sync_file_runtime_from_state(state=state)
        self._sync_file_runtime_to_state(state)
        self._sync_context_state_to_state(state)
        self.state_store.add_checkpoint(state, reason="start")
        self.state_store.save(state)
        return task_id, state, selected_checkpoint

    @staticmethod
    def _extract_query(messages: List[Message], fallback: str = "") -> str:
        for m in messages:
            if m.role == "user":
                return str(m.content)
        return fallback

    @staticmethod
    def _message_text(message: Optional[Message]) -> str:
        if message is None:
            return ""
        content = getattr(message, "content", "")
        if isinstance(content, list):
            parts: List[str] = []
            for item in content:
                if isinstance(item, dict):
                    parts.append(str(item.get("text") or item.get("content") or ""))
                else:
                    parts.append(str(item))
            return "\n".join([part for part in parts if part]).strip()
        text = str(content or "").strip()
        if not text:
            return text
        try:
            payload = json.loads(text)
        except Exception:
            return text
        if not isinstance(payload, dict):
            return text
        parts: List[str] = []
        for preferred_key in ("message", "text", "stdout", "stderr"):
            value = payload.get(preferred_key)
            if isinstance(value, str) and value.strip():
                parts.append(value.strip())
        data = payload.get("data")
        if not parts and isinstance(data, dict):
            for preferred_key in ("message", "text", "stdout", "stderr"):
                value = data.get(preferred_key)
                if isinstance(value, str) and value.strip():
                    parts.append(value.strip())
        if not parts:
            for value in payload.values():
                if isinstance(value, str) and value.strip():
                    parts.append(value.strip())
        return "\n".join(parts).strip() or text

    @staticmethod
    def _extract_tool_payload_dict(text: str) -> Optional[Dict[str, Any]]:
        raw = str(text or "").strip()
        if not raw:
            return None
        try:
            payload = json.loads(raw)
        except Exception:
            return None
        return payload if isinstance(payload, dict) else None

    @staticmethod
    def _tool_payload_data(payload: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        if not isinstance(payload, dict):
            return {}
        data = payload.get("data")
        return data if isinstance(data, dict) else {}

    @staticmethod
    def _tool_payload_status(payload: Optional[Dict[str, Any]]) -> str:
        if not isinstance(payload, dict):
            return ""
        return str(payload.get("status") or "").strip()

    @staticmethod
    def _tool_payload_message(payload: Optional[Dict[str, Any]]) -> str:
        if not isinstance(payload, dict):
            return ""
        for key in ("message", "stdout", "text", "stderr"):
            value = payload.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        return ""

    @staticmethod
    def _is_tool_result_envelope(payload: Optional[Dict[str, Any]]) -> bool:
        if not isinstance(payload, dict):
            return False
        keys = {str(key).strip() for key in payload.keys()}
        marker_keys = {"ok", "kind", "status", "exit_code", "error_code"}
        envelope_keys = {
            "ok",
            "kind",
            "status",
            "exit_code",
            "message",
            "stdout",
            "stderr",
            "error_code",
            "data",
        }
        if not keys.intersection(marker_keys):
            return False
        return "data" in keys or keys.issubset(envelope_keys)

    def _sanitize_tool_call_for_history(self, *, call: ToolCall) -> ToolCall:
        tool_name = str(call.get("tool_name") or "").strip()
        parsed_args = self._parse_tool_call_args(call)
        compact_args: Dict[str, Any]
        if tool_name == "file_system---write_file":
            path = str(parsed_args.get("path") or "").strip()
            content = str(parsed_args.get("content") or "")
            compact_args = {
                "path": path,
                "content_chars": len(content),
                "content_preview": self._truncate_text(content, limit=160),
            }
            if content:
                compact_args["artifact_ref"] = self._store_artifact(
                    kind="write_file_content",
                    content=content,
                    extension="txt",
                )
        else:
            normalized = self._normalize_tool_arguments(call.get("arguments"))
            if len(normalized) <= 480:
                compact_args = parsed_args if parsed_args else {"raw": normalized}
            else:
                compact_args = {}
                for key, value in list(parsed_args.items())[:8]:
                    if key == "content":
                        continue
                    compact_args[str(key)] = self._truncate_text(value, limit=160)
                compact_args["arguments_trimmed"] = True
                compact_args["artifact_ref"] = self._store_artifact(
                    kind=f"{self._safe_filename_fragment(tool_name)}_args",
                    content=normalized,
                    extension="txt",
                )
        return ToolCall(
            id=str(call.get("id") or ""),
            index=int(call.get("index", 0) or 0),
            type=str(call.get("type") or "function"),
            tool_name=tool_name,
            arguments=json.dumps(compact_args, ensure_ascii=False),
        )

    def _record_tool_ledger_entry(
        self,
        *,
        call: ToolCall,
        metadata: Dict[str, Any],
    ) -> None:
        ledger = self._context_layers.setdefault("tool_ledger", [])
        if not isinstance(ledger, list):
            ledger = []
            self._context_layers["tool_ledger"] = ledger
        parsed_args = self._parse_tool_call_args(call)
        intent_key = self._tool_call_intent_key(call=call, metadata=metadata)
        entry = {
            "tool_name": str(call.get("tool_name") or "").strip(),
            "intent_key": intent_key,
            "normalized_arguments": self._normalize_tool_arguments(call.get("arguments")),
            "query": str(metadata.get("query") or parsed_args.get("query") or "").strip(),
            "write_path": str(metadata.get("write_path") or parsed_args.get("path") or "").strip(),
            "read_path": str(metadata.get("read_path") or "").strip(),
            "read_start_line": int(metadata.get("read_start_line", 0) or 0),
            "read_end_line": int(metadata.get("read_end_line", 0) or 0),
            "read_line_count": int(metadata.get("read_line_count", 0) or 0),
            "is_partial_view": bool(metadata.get("is_partial_view", False)),
            "script_path": str(
                metadata.get("script_path") or parsed_args.get("script_path") or ""
            ).strip().replace("\\", "/"),
            "work_dir": str(
                metadata.get("work_dir") or parsed_args.get("work_dir") or ""
            ).strip().replace("\\", "/"),
            "result_status": str(metadata.get("result_status") or "").strip(),
            "result_count": int(metadata.get("result_count", 0) or 0),
            "artifact_ref": str(metadata.get("artifact_ref") or "").strip(),
            "failure_summary": str(metadata.get("failure_summary") or "").strip(),
            "avoid_repeating": str(metadata.get("avoid_repeating") or "").strip(),
            "intent_tokens": list(metadata.get("intent_tokens") or []),
            "downloaded_paths": [str(item).strip() for item in (metadata.get("downloaded_paths") or []) if str(item).strip()],
            "downloaded_urls": [str(item).strip() for item in (metadata.get("downloaded_urls") or []) if str(item).strip()],
            "download_items": [
                dict(item)
                for item in (metadata.get("download_items") or [])
                if isinstance(item, dict)
            ],
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        }
        ledger.append(entry)
        if len(ledger) > TOOL_LEDGER_MAX_ITEMS:
            del ledger[:-TOOL_LEDGER_MAX_ITEMS]
        self._context_state_helper.record_tool_metadata(metadata)

    @staticmethod
    def _extract_changed_file_path(tool_text: str) -> str:
        text = str(tool_text or "")
        payload = LLMAgent._extract_tool_payload_dict(text)
        data = LLMAgent._tool_payload_data(payload)
        for key in ("path", "write_path"):
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip().replace("\\", "/")
        patterns = (
            r"wrote file:\s*(.+)$",
            r"appended file:\s*(.+)$",
            r"deleted:\s*(.+)$",
            r"replaced text in\s+(.+?)(?:;|$)",
            r"replaced lines .*? in file <(.+?)>",
        )
        for pattern in patterns:
            match = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
            if match:
                return str(match.group(1) or "").strip().replace("\\", "/")
        return ""

    @staticmethod
    def _extract_search_hits(stdout: str) -> List[Dict[str, Any]]:
        hits: List[Dict[str, Any]] = []
        current_path = ""
        for raw_line in str(stdout or "").splitlines():
            match = re.match(r"File:\s*(.+?),\s*Line:\s*(\d+)", raw_line.strip())
            if match:
                current_path = str(match.group(1) or "").strip().replace("\\", "/")
                try:
                    line_no = int(match.group(2))
                except Exception:
                    line_no = 0
                hits.append({"path": current_path, "line": line_no, "summary": ""})
                continue
            if not hits:
                continue
            if raw_line.startswith("> ") or raw_line.startswith("  "):
                snippet = raw_line.strip()
                if snippet:
                    current = hits[-1]
                    current["summary"] = (str(current.get("summary") or "") + "\n" + snippet).strip()
        return hits

    @staticmethod
    def _extract_listed_paths(stdout: str) -> List[str]:
        out: List[str] = []
        seen: set[str] = set()
        for raw_line in str(stdout or "").splitlines():
            line = str(raw_line or "").strip()
            if not line:
                continue
            if line.startswith("[") or line.startswith("- "):
                continue
            if any(
                marker in line.lower()
                for marker in (
                    "no files found",
                    "retry advice",
                    "follow-up",
                    "path discovery truncated",
                )
            ):
                continue
            normalized = line.replace("\\", "/")
            lowered = normalized.lower()
            if lowered in seen:
                continue
            seen.add(lowered)
            out.append(normalized)
        return out

    @staticmethod
    def _format_read_file_payload(payload: Dict[str, Any]) -> str:
        sections: List[str] = []
        for path, text in payload.items():
            if not isinstance(text, str):
                text = str(text)
            sections.append(f"[file] {path}\n{text}")
        return "\n\n".join(sections).strip()

    @staticmethod
    def _format_structured_read_items(items: List[Dict[str, Any]]) -> str:
        sections: List[str] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            path = str(item.get("path") or "").strip()
            status = str(item.get("status") or "").strip()
            content = str(item.get("content") or "").strip()
            message = str(item.get("message") or "").strip()
            preview = str(item.get("preview") or "").strip()
            if status == "success":
                body = content
                if not body:
                    continue
                sections.append(f"[file] {path}\n{body}")
                continue
            if status == "guarded":
                body = message
                if preview and preview not in body:
                    body = f"{body}\n\npreview:\n{preview}"
                sections.append(body.strip())
                continue
            if status in {"dedup", "skipped"}:
                body = message or content
                if body:
                    prefix = f"[file] {path}\n" if path else ""
                    sections.append((prefix + body).strip())
                continue
            if status == "missing":
                if message:
                    sections.append(message)
                continue
            body = content or message
            if body:
                prefix = f"[file] {path}\n" if path else ""
                sections.append((prefix + body).strip())
        return "\n\n".join([section for section in sections if section]).strip()

    @staticmethod
    def _format_structured_search_hits(
        *,
        query: str,
        hits: List[Dict[str, Any]],
        attempted_terms: List[str],
        used_term: str,
        truncated: bool,
        parent_path: str,
        file_pattern: str,
    ) -> str:
        if not hits:
            attempted = " | ".join([str(item).strip() for item in attempted_terms if str(item).strip()]) or query
            retry_parent = str(parent_path or ".").strip() or "."
            retry_pattern = str(file_pattern or "*").strip() or "*"
            return "\n".join(
                [
                    f"No matches found for <{query}>",
                    "[retry advice]",
                    "- 先缩短关键词，或拆成更小的中文短语继续搜",
                    f"- attempted_terms: {attempted}",
                    f"- 保持 parent_path={retry_parent} 和 file_pattern={retry_pattern}，不要发散到其他目录",
                ]
            )

        lines: List[str] = []
        normalized_used_term = str(used_term or "").strip()
        normalized_query = str(query or "").strip()
        if normalized_used_term and normalized_used_term != normalized_query:
            lines.append(f"[search_file_content fallback] used_term: {normalized_used_term}")
            lines.append(
                "attempted_terms: "
                + " | ".join([str(item).strip() for item in attempted_terms if str(item).strip()])
            )
            lines.append("")
        for item in hits:
            if not isinstance(item, dict):
                continue
            path = str(item.get("path") or "").strip().replace("\\", "/")
            try:
                line_no = int(item.get("line", 0) or 0)
            except Exception:
                line_no = 0
            summary = str(item.get("summary") or "").strip()
            lines.append(f"File: {path}, Line: {line_no}")
            if summary:
                lines.extend(summary.splitlines())
            lines.append("")
        if truncated:
            lines.append(
                "[search_file_content truncated] reached "
                f"{len(hits)} matches; 缩小关键词、限制 parent_path，或继续 read_file 局部读取。"
            )
        return "\n".join(lines).strip()

    @staticmethod
    def _format_structured_paths(
        *,
        tool_name: str,
        query: str,
        paths: List[str],
        follow_up: str,
        truncated: bool,
    ) -> str:
        if not paths:
            if tool_name == "file_system---search_file_name":
                return f"No files found matching pattern <{query or '*'}>"
            return f"No files found under <{query or '.'}>"
        lines: List[str] = [str(path).strip().replace("\\", "/") for path in paths if str(path).strip()]
        path_count = len(lines)
        if len(lines) == 1 and follow_up:
            lines.extend(["[follow-up]", f"- 继续 {follow_up}"])
        if truncated:
            lines.append(f"[path discovery truncated] reached {path_count} results")
        return "\n".join(lines).strip()

    def _compact_write_like_tool_result(
        self,
        *,
        tool_name: str,
        call: ToolCall,
        raw_text: str,
    ) -> Tuple[str, Dict[str, Any]]:
        parsed_args = self._parse_tool_call_args(call)
        requested_path = str(parsed_args.get("path") or "").strip()
        payload = self._extract_tool_payload_dict(raw_text)
        payload_data = self._tool_payload_data(payload)
        payload_status = self._tool_payload_status(payload)
        payload_message = self._tool_payload_message(payload)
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
                or self._extract_changed_file_path(raw_text)
            )
            result_status = payload_status or "success"
            metadata["result_status"] = result_status
            metadata["write_path"] = write_path
            metadata["recent_files"] = [
                {
                    "path": write_path,
                    "action": "write",
                    "preview": summary_text,
                }
            ] if write_path else []
            metadata["evidence_items"] = [
                {
                    "kind": "file_write",
                    "path": write_path,
                    "summary": summary_text,
                }
            ] if write_path else []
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
                compact_text += f"\n- detail: {self._truncate_text(summary_text, limit=240)}"
            return compact_text, metadata

        if raw_text.startswith("Invalid JSON arguments:"):
            invalid_payload = self._extract_first_json_object(raw_text)
            attempted_path = ""
            attempted_content = ""
            if isinstance(invalid_payload, dict):
                attempted_path = str(invalid_payload.get("path") or "").strip()
                attempted_content = str(invalid_payload.get("content") or "")
            artifact_ref = self._store_artifact(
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

        failure_text = self._truncate_text(
            payload_message or self._message_text(Message(role="tool", content=raw_text)),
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
            metadata["avoid_repeating"] = (
                f"read `{requested_path}` before retrying {tool_name}"
            )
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
        payload = self._extract_tool_payload_dict(raw_text)
        payload_data = self._tool_payload_data(payload)
        structured_files = payload_data.get("files")
        if isinstance(structured_files, list):
            files = [item for item in structured_files if isinstance(item, dict)]
            combined_text = self._format_structured_read_items(files)
            result_status = self._tool_payload_status(payload) or ("success" if files else "empty")
            recent_files: List[Dict[str, Any]] = []
            evidence_items: List[Dict[str, Any]] = []
            for item in files[:6]:
                path = str(item.get("path") or "").strip().replace("\\", "/")
                if not path:
                    continue
                preview_source = (
                    str(item.get("content") or "").strip()
                    or str(item.get("message") or "").strip()
                    or str(item.get("preview") or "").strip()
                )
                preview = self._truncate_text(preview_source, limit=420)
                recent_files.append(
                    {
                        "path": path,
                        "action": str(item.get("status") or "read").strip() or "read",
                        "preview": preview,
                        "start_line": item.get("start_line"),
                        "end_line": item.get("end_line"),
                        "line_count": item.get("line_count"),
                        "char_count": item.get("char_count"),
                        "is_partial_view": item.get("is_partial_view"),
                        "next": item.get("next"),
                    }
                )
                evidence_items.append(
                    {
                        "kind": "file_read",
                        "path": path,
                        "summary": preview,
                    }
                )

            if not combined_text:
                combined_text = self._tool_payload_message(payload) or raw_text

            metadata: Dict[str, Any] = {
                "tool_kind": "file_read",
                "result_status": result_status,
                "result_count": len(files),
                "read_path": str(files[0].get("path") or "").strip() if files else "",
                "read_start_line": int(files[0].get("start_line", 0) or 0) if files else 0,
                "read_end_line": int(files[0].get("end_line", 0) or 0) if files else 0,
                "read_line_count": int(files[0].get("line_count", 0) or 0) if files else 0,
                "is_partial_view": bool(files[0].get("is_partial_view", False)) if files else False,
                "recent_files": recent_files[:4],
                "evidence_items": evidence_items[:6],
            }
            if result_status in {"error", "empty", "guarded", "dedup"}:
                metadata["failure_summary"] = self._truncate_text(combined_text, limit=240)
            if result_status == "dedup" and metadata.get("read_path"):
                metadata["avoid_repeating"] = (
                    f"reuse the earlier read result for `{metadata.get('read_path')}` instead of reading it again"
                )
            elif result_status == "guarded" and metadata.get("read_path"):
                metadata["avoid_repeating"] = (
                    f"continue reading `{metadata.get('read_path')}` with line ranges on the same path"
                )
            if len(combined_text) <= TOOL_RESULT_INLINE_CHAR_LIMIT:
                return combined_text, metadata

            artifact_ref = self._store_artifact(
                kind="read_file",
                content=combined_text,
                extension="txt",
            )
            metadata["artifact_ref"] = artifact_ref
            for item in recent_files:
                item.setdefault("artifact_ref", artifact_ref)
            for item in evidence_items:
                item.setdefault("artifact_ref", artifact_ref)
            compact_text = "\n".join(
                [
                    "[tool-summary] file_system---read_file",
                    f"- status: {result_status}",
                    f"- file_count: {len(files)}",
                    f"- first_path: {str(files[0].get('path') or '').strip() if files else 'unknown'}",
                    f"- preview: {self._truncate_text(combined_text, limit=400)}",
                    f"- artifact_ref: {artifact_ref}",
                ]
            )
            return compact_text, metadata

        if not isinstance(payload, dict):
            return self._compact_generic_tool_result(
                tool_name="file_system---read_file",
                raw_text=raw_text,
                extra={},
            )

        if self._is_tool_result_envelope(payload):
            payload_status = self._tool_payload_status(payload) or "error"
            payload_message = self._tool_payload_message(payload) or raw_text
            read_path = (
                str(payload_data.get("path") or "").strip().replace("\\", "/")
                if isinstance(payload_data, dict)
                else ""
            )
            metadata: Dict[str, Any] = {
                "tool_kind": "file_read",
                "result_status": payload_status,
                "result_count": 0,
                "read_path": read_path,
                "recent_files": [],
                "evidence_items": [],
            }
            if payload_status != "success":
                metadata["failure_summary"] = self._truncate_text(payload_message, limit=240)
            compact_text = "\n".join(
                [
                    "[tool-summary] file_system---read_file",
                    f"- status: {payload_status}",
                    f"- path: {read_path or 'unknown'}",
                    f"- detail: {self._truncate_text(payload_message, limit=240)}",
                ]
            )
            return compact_text, metadata

        read_items = {
            str(path).strip().replace("\\", "/"): str(content or "")
            for path, content in payload.items()
            if isinstance(path, str)
        }
        combined_text = self._format_read_file_payload(read_items)
        recent_files: List[Dict[str, Any]] = []
        evidence_items: List[Dict[str, Any]] = []
        for path, content in list(read_items.items())[:4]:
            preview = self._truncate_text(content, limit=420)
            recent_files.append(
                {
                    "path": path,
                    "action": "read",
                    "preview": preview,
                    "start_line": 1,
                    "end_line": 0,
                    "line_count": 0,
                    "is_partial_view": False,
                }
            )
            evidence_items.append(
                {
                    "kind": "file_read",
                    "path": path,
                    "summary": preview,
                }
            )

        metadata: Dict[str, Any] = {
            "tool_kind": "file_read",
            "result_status": "success" if read_items else "empty",
            "result_count": len(read_items),
            "read_path": next(iter(read_items.keys()), ""),
            "read_start_line": 1 if read_items else 0,
            "read_end_line": 0,
            "read_line_count": 0,
            "is_partial_view": False,
            "recent_files": recent_files,
            "evidence_items": evidence_items,
        }
        if len(combined_text) <= TOOL_RESULT_INLINE_CHAR_LIMIT:
            return combined_text, metadata

        artifact_ref = self._store_artifact(
            kind="read_file",
            content=combined_text,
            extension="txt",
        )
        metadata["artifact_ref"] = artifact_ref
        for item in recent_files:
            item.setdefault("artifact_ref", artifact_ref)
        for item in evidence_items:
            item.setdefault("artifact_ref", artifact_ref)
        compact_text = "\n".join(
            [
                "[tool-summary] file_system---read_file",
                f"- file_count: {len(read_items)}",
                f"- first_path: {next(iter(read_items.keys()), 'unknown')}",
                f"- preview: {self._truncate_text(combined_text, limit=400)}",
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
        parsed_args = self._parse_tool_call_args(call)
        query = str(extra.get("query") or parsed_args.get("query") or "").strip()
        compact_text = str(raw_text or "").strip()
        result_count = int(extra.get("result_count", 0) or 0)
        full_report_text = str(extra.get("full_report_text") or "").strip()
        artifact_ref = ""
        if full_report_text:
            artifact_ref = self._store_artifact(
                kind="site_search_report",
                content=full_report_text,
                extension="txt",
            )
        intent_tokens = self._normalize_intent_tokens(query)
        metadata = {
            "tool_kind": "site_search",
            "query": query,
            "result_status": str(extra.get("status") or ("success" if result_count > 0 else "no_result")).strip(),
            "result_count": result_count,
            "profile_id": str(extra.get("profile_id") or "").strip(),
            "include_sites": list(extra.get("include_sites") or []),
            "time_range": str(extra.get("time_range") or "").strip(),
            "items": list(extra.get("items") or []),
            "artifact_ref": artifact_ref,
            "preferred_write_content": compact_text,
            "intent_tokens": intent_tokens,
        }
        if metadata["result_status"] == "no_result":
            metadata["failure_summary"] = (
                f"site search returned no result for query `{self._truncate_text(query, limit=120)}`"
            )
        return compact_text, metadata

    def _compact_paper_search_tool_result(
        self,
        *,
        call: ToolCall,
        raw_text: str,
        extra: Dict[str, Any],
    ) -> Tuple[str, Dict[str, Any]]:
        parsed_args = self._parse_tool_call_args(call)
        query = str(extra.get("query") or parsed_args.get("query") or "").strip()
        compact_text = str(raw_text or "").strip()
        result_count = int(extra.get("result_count", 0) or 0)
        full_report_text = str(extra.get("full_report_text") or "").strip()
        artifact_ref = ""
        if full_report_text:
            artifact_ref = self._store_artifact(
                kind="paper_search_report",
                content=full_report_text,
                extension="txt",
            )
        intent_tokens = self._normalize_intent_tokens(query)
        metadata = {
            "tool_kind": "paper_search",
            "query": query,
            "result_status": str(extra.get("status") or ("success" if result_count > 0 else "no_result")).strip(),
            "result_count": result_count,
            "download_ready_count": int(extra.get("download_ready_count", 0) or 0),
            "items": list(extra.get("items") or []),
            "downloadable_pdf_urls": list(extra.get("downloadable_pdf_urls") or []),
            "artifact_ref": artifact_ref,
            "preferred_write_content": compact_text,
            "intent_tokens": intent_tokens,
        }
        if metadata["result_status"] == "no_result":
            metadata["failure_summary"] = (
                f"paper search returned no result for query `{self._truncate_text(query, limit=120)}`"
            )
        return compact_text, metadata

    def _compact_search_file_content_tool_result(
        self,
        *,
        call: ToolCall,
        raw_text: str,
    ) -> Tuple[str, Dict[str, Any]]:
        parsed_args = self._parse_tool_call_args(call)
        query = str(parsed_args.get("content") or "").strip()
        payload = self._extract_tool_payload_dict(raw_text)
        payload_data = self._tool_payload_data(payload)
        structured_hits = payload_data.get("hits")
        if isinstance(structured_hits, list):
            hits = [item for item in structured_hits if isinstance(item, dict)]
            normalized_query = query or str(payload_data.get("query") or "").strip()
            pretty_text = self._format_structured_search_hits(
                query=normalized_query,
                hits=hits,
                attempted_terms=list(payload_data.get("attempted_terms") or []),
                used_term=str(payload_data.get("used_term") or "").strip(),
                truncated=bool(payload_data.get("truncated", False)),
                parent_path=str(payload_data.get("parent_path") or "").strip(),
                file_pattern=str(payload_data.get("file_pattern") or "*").strip() or "*",
            )
            result_status = self._tool_payload_status(payload) or ("success" if hits else "no_result")
            metadata: Dict[str, Any] = {
                "tool_kind": "search_file_content",
                "query": normalized_query,
                "result_status": result_status,
                "result_count": len(hits),
                "intent_tokens": self._normalize_intent_tokens(normalized_query),
                "recent_files": [
                    {
                        "path": str(item.get("path") or "").strip(),
                        "action": "search_hit",
                        "preview": self._truncate_text(item.get("summary") or "", limit=320),
                        "query": normalized_query,
                    }
                    for item in hits[:4]
                    if str(item.get("path") or "").strip()
                ],
                "evidence_items": [
                    {
                        "kind": "search_hit",
                        "path": str(item.get("path") or "").strip(),
                        "summary": self._truncate_text(item.get("summary") or "", limit=320),
                        "query": normalized_query,
                    }
                    for item in hits[:6]
                    if str(item.get("path") or "").strip()
                ],
            }
            if not hits:
                metadata["failure_summary"] = (
                    f"search_file_content returned no result for query `{self._truncate_text(normalized_query, limit=120)}`"
                )
            if len(pretty_text) <= TOOL_RESULT_INLINE_CHAR_LIMIT:
                return pretty_text, metadata
            artifact_ref = self._store_artifact(
                kind="search_file_content",
                content=pretty_text,
                extension="txt",
            )
            metadata["artifact_ref"] = artifact_ref
            compact_text = "\n".join(
                [
                    "[tool-summary] file_system---search_file_content",
                    f"- status: {result_status}",
                    f"- result_count: {len(hits)}",
                    f"- preview: {self._truncate_text(pretty_text, limit=400)}",
                    f"- artifact_ref: {artifact_ref}",
                ]
            )
            return compact_text, metadata

        pretty_text = self._message_text(Message(role="tool", content=raw_text))
        stdout = str(payload.get("stdout") or pretty_text).strip() if isinstance(payload, dict) else pretty_text
        hits = self._extract_search_hits(stdout)
        metadata: Dict[str, Any] = {
            "tool_kind": "search_file_content",
            "query": query,
            "result_status": "success" if hits else "no_result",
            "result_count": len(hits),
            "intent_tokens": self._normalize_intent_tokens(query),
            "recent_files": [
                {
                    "path": str(item.get("path") or "").strip(),
                    "action": "search_hit",
                    "preview": self._truncate_text(item.get("summary") or "", limit=320),
                    "query": query,
                }
                for item in hits[:4]
                if str(item.get("path") or "").strip()
            ],
            "evidence_items": [
                {
                    "kind": "search_hit",
                    "path": str(item.get("path") or "").strip(),
                    "summary": self._truncate_text(item.get("summary") or "", limit=320),
                    "query": query,
                }
                for item in hits[:6]
                if str(item.get("path") or "").strip()
            ],
        }
        if not hits:
            metadata["failure_summary"] = (
                f"search_file_content returned no result for query `{self._truncate_text(query, limit=120)}`"
            )
        if len(pretty_text) <= TOOL_RESULT_INLINE_CHAR_LIMIT:
            return pretty_text, metadata
        artifact_ref = self._store_artifact(
            kind="search_file_content",
            content=pretty_text,
            extension="txt",
        )
        metadata["artifact_ref"] = artifact_ref
        compact_text = "\n".join(
            [
                "[tool-summary] file_system---search_file_content",
                f"- chars: {len(pretty_text)}",
                f"- result_count: {len(hits)}",
                f"- preview: {self._truncate_text(pretty_text, limit=400)}",
                f"- artifact_ref: {artifact_ref}",
            ]
        )
        return compact_text, metadata

    def _compact_path_discovery_tool_result(
        self,
        *,
        tool_name: str,
        call: ToolCall,
        raw_text: str,
    ) -> Tuple[str, Dict[str, Any]]:
        parsed_args = self._parse_tool_call_args(call)
        payload = self._extract_tool_payload_dict(raw_text)
        payload_data = self._tool_payload_data(payload)
        structured_paths = payload_data.get("paths")
        if tool_name == "file_system---list_files":
            query = (
                str(parsed_args.get("path") or "").strip()
                or str(payload_data.get("parent_path") or "").strip()
                or "."
            )
        else:
            query = (
                str(parsed_args.get("file") or parsed_args.get("glob") or parsed_args.get("path") or "").strip()
                or str(payload_data.get("query") or payload_data.get("parent_path") or "").strip()
            )
        if isinstance(structured_paths, list):
            paths = [
                str(item).strip().replace("\\", "/")
                for item in structured_paths
                if str(item).strip()
            ]
            pretty_text = self._format_structured_paths(
                tool_name=tool_name,
                query=query,
                paths=paths,
                follow_up=str(payload_data.get("follow_up") or "").strip(),
                truncated=bool(payload_data.get("truncated", False)),
            )
            result_status = self._tool_payload_status(payload) or ("success" if paths else "no_result")
            metadata: Dict[str, Any] = {
                "tool_kind": "path_discovery",
                "query": query,
                "result_status": result_status,
                "result_count": len(paths),
                "intent_tokens": self._normalize_intent_tokens(query),
                "recent_files": [
                    {
                        "path": path,
                        "action": "discover",
                        "preview": f"discovered via {tool_name}",
                        "query": query,
                    }
                    for path in paths[:4]
                ],
            }
            if not paths:
                metadata["failure_summary"] = f"{tool_name} returned no matching paths"
            if len(pretty_text) <= TOOL_RESULT_INLINE_CHAR_LIMIT:
                return pretty_text, metadata
            artifact_ref = self._store_artifact(
                kind=self._safe_filename_fragment(tool_name),
                content=pretty_text,
                extension="txt",
            )
            metadata["artifact_ref"] = artifact_ref
            compact_text = "\n".join(
                [
                    f"[tool-summary] {tool_name}",
                    f"- status: {result_status}",
                    f"- result_count: {len(paths)}",
                    f"- preview: {self._truncate_text(pretty_text, limit=400)}",
                    f"- artifact_ref: {artifact_ref}",
                ]
            )
            return compact_text, metadata

        pretty_text = self._message_text(Message(role="tool", content=raw_text))
        stdout = str(payload.get("stdout") or pretty_text).strip() if isinstance(payload, dict) else pretty_text
        paths = self._extract_listed_paths(stdout)
        metadata: Dict[str, Any] = {
            "tool_kind": "path_discovery",
            "query": query,
            "result_status": "success" if paths else "no_result",
            "result_count": len(paths),
            "recent_files": [
                {
                    "path": path,
                    "action": "discover",
                    "preview": f"discovered via {tool_name}",
                    "query": query,
                }
                for path in paths[:4]
            ],
        }
        if not paths:
            metadata["failure_summary"] = f"{tool_name} returned no matching paths"
        if len(pretty_text) <= TOOL_RESULT_INLINE_CHAR_LIMIT:
            return pretty_text, metadata
        artifact_ref = self._store_artifact(
            kind=self._safe_filename_fragment(tool_name),
            content=pretty_text,
            extension="txt",
        )
        metadata["artifact_ref"] = artifact_ref
        compact_text = "\n".join(
            [
                f"[tool-summary] {tool_name}",
                f"- result_count: {len(paths)}",
                f"- preview: {self._truncate_text(pretty_text, limit=400)}",
                f"- artifact_ref: {artifact_ref}",
            ]
        )
        return compact_text, metadata

    def _compact_downloader_tool_result(
        self,
        *,
        call: ToolCall,
        raw_text: str,
    ) -> Tuple[str, Dict[str, Any]]:
        try:
            payload = json.loads(str(raw_text or "").strip() or "{}")
        except Exception:
            payload = None
        if not isinstance(payload, dict):
            return self._compact_generic_tool_result(
                tool_name="downloader---download",
                raw_text=raw_text,
                extra={},
            )

        results = [item for item in (payload.get("results") or []) if isinstance(item, dict)]
        download_items: List[Dict[str, str]] = []
        downloaded_paths: List[str] = []
        downloaded_urls: List[str] = []
        recent_files: List[Dict[str, Any]] = []
        evidence_items: List[Dict[str, Any]] = []
        failed_samples: List[str] = []
        seen_pair: set[tuple[str, str]] = set()

        for item in results:
            url = str(item.get("url") or "").strip()
            path = self._relativize_to_work_dir(item.get("path"))
            pair = (url.lower(), path.lower())
            if bool(item.get("success")) and (url or path):
                if pair in seen_pair:
                    continue
                seen_pair.add(pair)
                record = {
                    "url": url,
                    "path": path,
                    "type": str(item.get("type") or "").strip(),
                }
                download_items.append(record)
                if path:
                    downloaded_paths.append(path)
                    recent_files.append(
                        {
                            "path": path,
                            "action": "download",
                            "preview": url or str(item.get("content_type") or "").strip(),
                        }
                    )
                    evidence_items.append(
                        {
                            "kind": "file_download",
                            "path": path,
                            "summary": url or str(item.get("content_type") or "").strip(),
                        }
                    )
                if url:
                    downloaded_urls.append(url)
                continue

            failure_bits = [
                str(item.get("url") or "").strip(),
                str(item.get("message") or "").strip(),
            ]
            failure_text = " | ".join([part for part in failure_bits if part])
            if failure_text:
                failed_samples.append(self._truncate_text(failure_text, limit=180))

        total = int(payload.get("total", len(results)) or 0)
        succeeded = int(payload.get("succeeded", len(download_items)) or 0)
        failed = int(payload.get("failed", max(0, total - succeeded)) or 0)
        if not total:
            total = len(results) or len(self._parse_tool_call_args(call).get("urls") or [])
        if not succeeded:
            succeeded = len(download_items)
        if total and failed < 0:
            failed = 0

        result_status = "error"
        if succeeded > 0 and failed == 0:
            result_status = "success"
        elif succeeded > 0:
            result_status = "partial_success"
        elif bool(payload.get("success")):
            result_status = "success"

        metadata: Dict[str, Any] = {
            "tool_kind": "download",
            "result_status": result_status,
            "result_count": len(download_items),
            "downloaded_paths": downloaded_paths,
            "downloaded_urls": downloaded_urls,
            "download_items": download_items,
            "recent_files": recent_files[:6],
            "evidence_items": evidence_items[:8],
        }
        if download_items:
            metadata["avoid_repeating"] = (
                "do not call downloader---download again for files that are already in the workspace; "
                "reuse the downloaded paths and write the required output"
            )
        payload_message = str(payload.get("message") or "").strip()
        if result_status != "success":
            metadata["failure_summary"] = (
                failed_samples[0]
                if failed_samples
                else self._truncate_text(payload_message or "download failed", limit=220)
            )

        lines = [
            "[tool-summary] downloader---download",
            f"- status: {result_status}",
            f"- succeeded: {succeeded}/{total or len(results) or len(download_items)}",
        ]
        if download_items:
            lines.append("- downloaded_files:")
            for item in download_items[:5]:
                path = str(item.get("path") or "").strip() or "unknown"
                url = str(item.get("url") or "").strip()
                if url:
                    lines.append(f"  - {path} <= {self._truncate_text(url, limit=140)}")
                else:
                    lines.append(f"  - {path}")
            if len(download_items) > 5:
                lines.append(f"  - ... and {len(download_items) - 5} more")
        if failed_samples:
            lines.append("- failed_samples:")
            for item in failed_samples[:2]:
                lines.append(f"  - {item}")
        if payload_message and result_status != "success":
            lines.append(f"- detail: {self._truncate_text(payload_message, limit=220)}")

        compact_text = "\n".join(lines).strip()
        if len(compact_text) <= TOOL_RESULT_INLINE_CHAR_LIMIT:
            return compact_text, metadata

        artifact_ref = self._store_artifact(
            kind="downloader_result",
            content=payload,
            extension="json",
        )
        metadata["artifact_ref"] = artifact_ref
        compact_text = "\n".join(
            [
                "[tool-summary] downloader---download",
                f"- status: {result_status}",
                f"- succeeded: {succeeded}/{total or len(results) or len(download_items)}",
                f"- preview: {self._truncate_text(compact_text, limit=360)}",
                f"- artifact_ref: {artifact_ref}",
            ]
        )
        return compact_text, metadata

    def _compact_python_run_tool_result(
        self,
        *,
        call: ToolCall,
        raw_text: str,
    ) -> Tuple[str, Dict[str, Any]]:
        parsed_args = self._parse_tool_call_args(call)
        payload = self._extract_tool_payload_dict(raw_text)
        script_path = str(parsed_args.get("script_path") or "").strip().replace("\\", "/")
        work_dir = str(parsed_args.get("work_dir") or ".").strip().replace("\\", "/") or "."
        raw_args = parsed_args.get("args")
        if isinstance(raw_args, list):
            script_args = [str(item) for item in raw_args]
        elif raw_args is None or not str(raw_args).strip():
            script_args = []
        else:
            script_args = [str(raw_args)]

        stdout = ""
        stderr = ""
        exit_code = 0
        result_status = "success"
        if isinstance(payload, dict):
            stdout = str(payload.get("stdout") or "").strip()
            stderr = str(payload.get("stderr") or "").strip()
            try:
                exit_code = int(payload.get("exit_code", 0) or 0)
            except Exception:
                exit_code = 0
            result_status = "success" if exit_code == 0 else "error"
        else:
            stdout = self._message_text(Message(role="tool", content=raw_text))
            inferred_status = self._infer_plain_text_result_status(stdout)
            result_status = inferred_status if inferred_status != "empty" else "error"
            if result_status != "success":
                exit_code = 1
        metadata: Dict[str, Any] = {
            "tool_kind": "python_script",
            "result_status": result_status,
            "result_count": 1 if exit_code == 0 else 0,
            "script_path": script_path,
            "work_dir": work_dir,
        }
        if result_status == "success":
            metadata["avoid_repeating"] = (
                "do not rerun py---run with the same script_path and args unless you first edit the script "
                "or change the arguments; reuse the existing execution result or inspect the generated files"
            )
        else:
            metadata["failure_summary"] = self._truncate_text(
                stderr or stdout or f"py---run failed with exit_code={exit_code}",
                limit=220,
            )
            metadata["avoid_repeating"] = (
                "do not rerun py---run with the same script_path and args until you first edit the script "
                "or change the arguments"
            )

        args_text = json.dumps(script_args, ensure_ascii=False)
        lines = [
            "[tool-summary] py---run",
            f"- status: {result_status}",
            f"- script: {script_path or 'unknown'}",
            f"- work_dir: {work_dir}",
            f"- args: {args_text}",
            f"- exit_code: {exit_code}",
        ]
        if stdout:
            lines.append("- stdout:")
            lines.append(stdout)
        if stderr:
            lines.append("- stderr:")
            lines.append(stderr)
        combined_text = "\n".join(lines).strip()
        if len(combined_text) <= TOOL_RESULT_INLINE_CHAR_LIMIT:
            return combined_text, metadata

        artifact_ref = self._store_artifact(
            kind="python_run_result",
            content={
                "script_path": script_path,
                "work_dir": work_dir,
                "args": script_args,
                "exit_code": exit_code,
                "stdout": stdout,
                "stderr": stderr,
            },
            extension="json",
        )
        metadata["artifact_ref"] = artifact_ref
        compact_text = "\n".join(
            [
                "[tool-summary] py---run",
                f"- status: {result_status}",
                f"- script: {script_path or 'unknown'}",
                f"- work_dir: {work_dir}",
                f"- args: {args_text}",
                f"- exit_code: {exit_code}",
                f"- stdout_preview: {self._truncate_text(stdout, limit=320) if stdout else '(empty)'}",
                f"- stderr_preview: {self._truncate_text(stderr, limit=220) if stderr else '(empty)'}",
                f"- artifact_ref: {artifact_ref}",
            ]
        )
        return compact_text, metadata

    @staticmethod
    def _infer_plain_text_result_status(text: str) -> str:
        pretty = str(text or "").strip()
        if not pretty:
            return "empty"
        lowered = pretty.lower()
        if lowered.startswith("skipped repeated"):
            return "blocked_repeat_call"
        error_markers = (
            "invalid json arguments",
            "unknown tool",
            "not allowed under fixed file policy",
            "disabled under fixed file policy",
            "toolkit execution failed",
            "traceback",
        )
        if any(marker in lowered for marker in error_markers):
            return "error"
        no_result_markers = (
            "no files found",
            "no matches found",
            "no result",
        )
        if any(marker in lowered for marker in no_result_markers):
            return "no_result"
        return "success"

    def _compact_generic_tool_result(
        self,
        *,
        tool_name: str,
        raw_text: str,
        extra: Dict[str, Any],
    ) -> Tuple[str, Dict[str, Any]]:
        pretty_text = self._message_text(Message(role="tool", content=raw_text))
        result_status = self._infer_plain_text_result_status(pretty_text)
        metadata: Dict[str, Any] = {
            "tool_kind": "generic",
            "result_status": result_status,
        }
        if result_status in {"error", "no_result", "blocked_repeat_call"}:
            metadata["failure_summary"] = self._truncate_text(pretty_text, limit=220)
        if len(pretty_text) <= TOOL_RESULT_INLINE_CHAR_LIMIT:
            return pretty_text or raw_text, metadata
        artifact_ref = self._store_artifact(
            kind=self._safe_filename_fragment(tool_name),
            content={"text": pretty_text, "extra": extra},
            extension="json",
        )
        metadata["artifact_ref"] = artifact_ref
        compact_text = "\n".join(
            [
                f"[tool-summary] {tool_name}",
                f"- chars: {len(pretty_text)}",
                f"- preview: {self._truncate_text(pretty_text, limit=400)}",
                f"- artifact_ref: {artifact_ref}",
            ]
        )
        return compact_text, metadata

    def _compact_tool_result(
        self,
        *,
        call: ToolCall,
        result_format: ToolResult,
    ) -> Tuple[str, Dict[str, Any]]:
        # ---- S2: delegate to ToolExecutor ----
        return self.tool_executor.compact_tool_result(call=call, result_format=result_format)

    @staticmethod
    def _site_search_result_count_from_metadata(message: Optional[Message]) -> int:
        if message is None:
            return 0
        metadata = getattr(message, "metadata", None)
        if isinstance(metadata, dict):
            try:
                return max(0, int(metadata.get("result_count", 0) or 0))
            except Exception:
                return 0
        return 0

    def _latest_site_search_write_content(self, *, messages: List[Message]) -> str:
        for message in reversed(messages):
            if message.role != "tool":
                continue
            if str(message.name or "").strip() != "site_scoped_search---run":
                continue
            metadata = getattr(message, "metadata", None)
            if not isinstance(metadata, dict):
                continue
            preferred = str(metadata.get("preferred_write_content") or "").strip()
            if preferred:
                return preferred
        return ""

    def _latest_successful_site_search_compact_text(self, *, messages: List[Message]) -> str:
        for message in reversed(messages):
            if message.role != "tool":
                continue
            if str(message.name or "").strip() != "site_scoped_search---run":
                continue
            if self._site_search_result_count_from_metadata(message) <= 0:
                continue
            metadata = getattr(message, "metadata", None)
            if isinstance(metadata, dict):
                preferred = str(metadata.get("preferred_write_content") or "").strip()
                if preferred:
                    return preferred
            tool_text = self._message_text(message)
            if tool_text:
                return tool_text
        return ""

    def _count_recent_similar_no_result_searches(self, *, call: ToolCall) -> int:
        tool_name = str(call.get("tool_name") or "").strip()
        parsed_args = self._parse_tool_call_args(call)
        current_query = str(
            parsed_args.get("query")
            or parsed_args.get("content")
            or parsed_args.get("pattern")
            or parsed_args.get("file")
            or ""
        ).strip()
        current_tokens = self._normalize_intent_tokens(current_query)
        if not current_tokens:
            return 0
        ledger = self._context_layers.get("tool_ledger")
        if not isinstance(ledger, list):
            return 0
        count = 0
        for entry in reversed(ledger[-10:]):
            if not isinstance(entry, dict):
                continue
            if str(entry.get("tool_name") or "").strip() != tool_name:
                continue
            if str(entry.get("result_status") or "").strip() != "no_result":
                continue
            previous_tokens = list(entry.get("intent_tokens") or [])
            if self._token_jaccard(current_tokens, previous_tokens) >= 0.6:
                count += 1
        return count

    def _recent_entries_by_intent_key(self, intent_key: str, *, limit: int = RECENT_TOOL_CALL_WINDOW) -> List[Dict[str, Any]]:
        normalized = str(intent_key or "").strip()
        if not normalized:
            return []
        return [
            entry
            for entry in self._recent_tool_ledger_entries(limit=limit)
            if str(entry.get("intent_key") or "").strip() == normalized
        ]

    @staticmethod
    def _read_intent_path_and_range(intent_key: str) -> Tuple[str, str]:
        text = str(intent_key or "").strip()
        if not text.startswith("read:"):
            return "", ""
        rest = text[len("read:") :]
        if ":" not in rest:
            return rest, ""
        path, range_key = rest.rsplit(":", 1)
        return path, range_key

    def _latest_full_read_status_for_path(self, path_key: str) -> str:
        normalized_path = str(path_key or "").strip()
        if not normalized_path:
            return ""
        for entry in reversed(self._recent_tool_ledger_entries(limit=TOOL_LEDGER_MAX_ITEMS)):
            intent_key = str(entry.get("intent_key") or "").strip()
            path, range_key = self._read_intent_path_and_range(intent_key)
            if path != normalized_path or range_key != "full":
                continue
            status = str(entry.get("result_status") or "").strip()
            if status:
                return status
        return ""

    def _has_write_after_intent_entry(self, *, intent_key: str, path_key: str) -> bool:
        normalized_intent = str(intent_key or "").strip()
        normalized_path = self._normalize_intent_path(path_key)
        if not normalized_intent or not normalized_path:
            return False
        entries = self._recent_tool_ledger_entries(limit=TOOL_LEDGER_MAX_ITEMS)
        last_match_index = -1
        for index, entry in enumerate(entries):
            if str(entry.get("intent_key") or "").strip() == normalized_intent:
                last_match_index = index
        if last_match_index < 0:
            return False
        for entry in entries[last_match_index + 1 :]:
            if not self._is_write_like_tool_name(entry.get("tool_name")):
                continue
            write_path = self._normalize_intent_path(entry.get("write_path"))
            if write_path == normalized_path:
                return True
        return False

    def _blocked_tool_result_for_call(self, call: ToolCall) -> Optional[str]:
        tool_name = str(call.get("tool_name") or "").strip()
        intent_key = self._tool_call_intent_key(call=call)

        if tool_name == "file_system---read_file":
            read_path, range_key = self._read_intent_path_and_range(intent_key)
            matching_entries = self._recent_entries_by_intent_key(intent_key, limit=TOOL_LEDGER_MAX_ITEMS)
            has_write_after_read = self._has_write_after_intent_entry(
                intent_key=intent_key,
                path_key=read_path,
            )
            if matching_entries and not has_write_after_read:
                last_status = str(matching_entries[-1].get("result_status") or "").strip()
                if last_status in {"success", "partial", "dedup"}:
                    return (
                        "Skipped repeated tool call: file_system---read_file already read the same path/range recently.\n"
                        f"- status: blocked_repeat_read\n"
                        f"- intent_key: {intent_key}\n"
                        "- detail: reuse recent_files, evidence_cache, or artifact_ref instead of reading the same content again."
                    )
                if last_status == "guarded" and range_key == "full":
                    return (
                        "Skipped repeated tool call: file_system---read_file already reported this as a guarded large file.\n"
                        f"- status: blocked_repeat_read\n"
                        f"- path: {read_path or 'unknown'}\n"
                        "- detail: continue with read_file(start_line/end_line) or read_file(line/context_lines), not another full read."
                    )
            if range_key == "full":
                previous_full_status = self._latest_full_read_status_for_path(read_path)
                if previous_full_status == "guarded" and not has_write_after_read:
                    return (
                        "Skipped repeated tool call: this path was already identified as a guarded large file.\n"
                        f"- status: blocked_repeat_read\n"
                        f"- path: {read_path or 'unknown'}\n"
                        "- detail: use line ranges on the same path instead of retrying a full read."
                    )

        search_like_tools = {
            "site_scoped_search---run",
            "paper_search---run",
            "file_system---search_file_content",
            "file_system---search_file_name",
            "file_system---list_files",
            "cli---search",
        }
        if tool_name in search_like_tools:
            exact_no_result_count = sum(
                1
                for entry in self._recent_entries_by_intent_key(intent_key, limit=TOOL_LEDGER_MAX_ITEMS)
                if str(entry.get("result_status") or "").strip() == "no_result"
            )
            if exact_no_result_count >= 1:
                return (
                    f"[tool-summary] {tool_name}\n"
                    "- status: blocked_repeat_search\n"
                    f"- intent_key: {intent_key}\n"
                    "- detail: the same search/list intent already returned no result. Change query/path/pattern or use existing context."
                )
            repeat_no_result_count = self._count_recent_similar_no_result_searches(call=call)
            if repeat_no_result_count >= SEARCH_SIMILAR_NO_RESULT_BLOCK_THRESHOLD:
                parsed_args = self._parse_tool_call_args(call)
                query = str(
                    parsed_args.get("query")
                    or parsed_args.get("content")
                    or parsed_args.get("pattern")
                    or parsed_args.get("file")
                    or ""
                ).strip()
                return (
                    f"[tool-summary] {tool_name}\n"
                    "- status: blocked_repeat_search\n"
                    f"- query: {self._truncate_text(query, limit=140)}\n"
                    f"- detail: similar no-result searches already happened {repeat_no_result_count} times; "
                    "do not keep retrying the same search intent. analyze existing results or write the required file instead."
                )
        return None

    @staticmethod
    def _query_requires_file_content(query: str) -> bool:
        text = str(query or "").strip()
        if not text:
            return False
        return bool(
            re.search(
                r"(读取|阅读|读一下|总结|摘要|整理|提炼|分析|查看|全文|内容|交付文件|建议|要点|说明|复盘|digest|summary|summari[sz]e|analy[sz]e|extract|read)",
                text,
                re.IGNORECASE,
            )
        )

    @staticmethod
    def _query_requires_whole_file_summary(query: str) -> bool:
        text = str(query or "").strip()
        if not text:
            return False
        return bool(
            re.search(
                r"(交付文件|阅读并总结|完整摘要|整份.*(文件|文档|日志|交付)|全文.*(总结|摘要)|接手同事)",
                text,
                re.IGNORECASE,
            )
        )

    @staticmethod
    def _extract_hint_path(tool_text: str) -> str:
        text = str(tool_text or "")
        path_match = re.search(r"^path:\s*(.+)$", text, re.MULTILINE)
        if path_match:
            return str(path_match.group(1) or "").strip()
        path_match = re.search(r"^- path:\s*(.+)$", text, re.MULTILINE)
        if path_match:
            return str(path_match.group(1) or "").strip()
        file_header_match = re.search(r"^\[file\]\s+(.+)$", text, re.MULTILINE)
        if file_header_match:
            return str(file_header_match.group(1) or "").strip()
        read_path_match = re.search(r'read_file\(path="([^"]+)"', text)
        if read_path_match:
            return str(read_path_match.group(1) or "").strip()
        first_line = text.splitlines()[0].strip() if text.splitlines() else ""
        if first_line and not first_line.startswith("[") and ("\\" in first_line or "/" in first_line):
            return first_line
        return ""

    @staticmethod
    def _parse_tool_call_args(call: ToolCall) -> Dict[str, Any]:
        raw = call.get("arguments")
        if isinstance(raw, dict):
            return raw
        text = str(raw or "").strip()
        if not text:
            return {}
        try:
            payload = json.loads(text)
        except Exception:
            return {}
        return payload if isinstance(payload, dict) else {}

    @staticmethod
    def _normalize_tool_arguments(arguments: Any) -> str:
        if isinstance(arguments, dict):
            try:
                return json.dumps(arguments, ensure_ascii=False, sort_keys=True)
            except Exception:
                return str(arguments)
        if isinstance(arguments, str):
            text = arguments.strip()
            if not text:
                return "{}"
            try:
                payload = json.loads(text)
                if isinstance(payload, dict):
                    return json.dumps(payload, ensure_ascii=False, sort_keys=True)
            except Exception:
                pass
            return text
        if arguments is None:
            return "{}"
        return str(arguments)

    def _tool_call_fingerprint(self, call: ToolCall) -> str:
        tool_name = str(call.get("tool_name") or "").strip()
        arguments = self._normalize_tool_arguments(call.get("arguments"))
        return f"{tool_name}::{arguments}"

    @staticmethod
    def _normalize_url_values(values: Any) -> List[str]:
        if isinstance(values, str):
            values = [values]
        if not isinstance(values, list):
            return []
        out: List[str] = []
        seen: set[str] = set()
        for item in values:
            url = str(item or "").strip()
            lowered = url.lower()
            if not url or lowered in seen:
                continue
            seen.add(lowered)
            out.append(url)
        return out

    def _recent_tool_ledger_entries(self, *, limit: int = RECENT_TOOL_CALL_WINDOW) -> List[Dict[str, Any]]:
        ledger = self._context_layers.get("tool_ledger")
        if not isinstance(ledger, list):
            return []
        entries = [item for item in ledger if isinstance(item, dict)]
        if limit <= 0:
            return entries
        return entries[-limit:]

    def _collect_successful_download_items(self) -> List[Dict[str, str]]:
        out: List[Dict[str, str]] = []
        seen: set[tuple[str, str]] = set()
        for entry in self._recent_tool_ledger_entries(limit=TOOL_LEDGER_MAX_ITEMS):
            if str(entry.get("tool_name") or "").strip() != "downloader---download":
                continue
            if str(entry.get("result_status") or "").strip() not in {"success", "partial_success"}:
                continue
            for item in (entry.get("download_items") or []):
                if not isinstance(item, dict):
                    continue
                url = str(item.get("url") or "").strip()
                path = str(item.get("path") or "").strip().replace("\\", "/")
                pair = (url.lower(), path.lower())
                if (not url and not path) or pair in seen:
                    continue
                seen.add(pair)
                out.append(
                    {
                        "url": url,
                        "path": path,
                        "type": str(item.get("type") or "").strip(),
                    }
                )
        return out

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
                payload = json.loads(LLMAgent._sanitize_json_string_controls(raw_json))
            except Exception:
                return None
        return payload if isinstance(payload, dict) else None

    @staticmethod
    def _looks_like_raw_tool_arguments(text: str) -> bool:
        stripped = str(text or "").lstrip()
        return bool(stripped) and (
            stripped.startswith("{")
            or stripped.startswith("```")
            or stripped.lower().startswith("json")
        )

    def _find_tool_name_mention(self, *, content: str, tools: List[Dict[str, Any]]) -> str:
        text = str(content or "").strip()
        if not text:
            return ""
        available_names = {
            str(item.get("tool_name") or "").strip()
            for item in tools
            if isinstance(item, dict) and str(item.get("tool_name") or "").strip()
        }
        if not available_names:
            return ""

        pattern = re.compile(r"([a-zA-Z0-9_\-*]+---[a-zA-Z0-9_\-*]+)")
        for match in pattern.finditer(text):
            tool_name = str(match.group(1) or "").strip()
            if tool_name in available_names:
                return tool_name
        return ""

    def _infer_text_tool_call(self, *, content: str, tools: List[Dict[str, Any]]) -> Optional[ToolCall]:
        text = str(content or "").strip()
        if not text:
            return None
        available_names = {
            str(item.get("tool_name") or "").strip()
            for item in tools
            if isinstance(item, dict) and str(item.get("tool_name") or "").strip()
        }
        if not available_names:
            return None

        # Try strict line-based match first: one line is exactly tool_name, followed by JSON args.
        lines = text.splitlines()
        offset = 0
        for line in lines:
            raw_line = str(line or "")
            line_text = raw_line.strip().strip("`")
            if line_text in available_names:
                suffix = text[offset + len(raw_line) :].strip()
                args = self._extract_first_json_object(suffix)
                if args is not None:
                    return ToolCall(
                        id=str(uuid.uuid4())[:8],
                        index=0,
                        type="function",
                        tool_name=line_text,
                        arguments=json.dumps(args, ensure_ascii=False),
                    )
                if self._looks_like_raw_tool_arguments(suffix):
                    return ToolCall(
                        id=str(uuid.uuid4())[:8],
                        index=0,
                        type="function",
                        tool_name=line_text,
                        arguments=suffix,
                    )
            offset += len(raw_line) + 1

        # Fallback: search any available tool_name token with JSON object behind it.
        pattern = re.compile(r"([a-zA-Z0-9_\-*]+---[a-zA-Z0-9_\-*]+)")
        for match in pattern.finditer(text):
            tool_name = str(match.group(1) or "").strip()
            if tool_name not in available_names:
                continue
            suffix = text[match.end() :].strip()
            args = self._extract_first_json_object(suffix)
            if args is None:
                continue
            return ToolCall(
                id=str(uuid.uuid4())[:8],
                index=0,
                type="function",
                tool_name=tool_name,
                arguments=json.dumps(args, ensure_ascii=False),
            )
            if self._looks_like_raw_tool_arguments(suffix):
                return ToolCall(
                    id=str(uuid.uuid4())[:8],
                    index=0,
                    type="function",
                    tool_name=tool_name,
                    arguments=suffix,
                )
        return None

    @staticmethod
    def _extract_first_fenced_block(text: str) -> str:
        source = str(text or "").strip()
        if not source:
            return ""
        match = re.search(r"```(?:[a-zA-Z0-9_-]+)?\s*([\s\S]*?)```", source)
        if not match:
            return ""
        return str(match.group(1) or "").strip()

    def _infer_missing_output_write_call(
        self,
        *,
        messages: List[Message],
        response_message: Message,
        query: str,
    ) -> Optional[ToolCall]:
        expected_paths = self._expected_output_files(query=query)
        if not expected_paths:
            return None

        written_lookup = {
            str(item or "").strip().lower()
            for item in self._collect_successful_write_paths(messages=messages)
            if str(item or "").strip()
        }
        missing_paths = [item for item in expected_paths if item.lower() not in written_lookup]
        if len(missing_paths) != 1:
            return None

        missing_path = missing_paths[0]
        text = str(response_message.content or "").strip()
        if len(text) < 120:
            return None

        candidate_content = self._extract_first_fenced_block(text)
        if not candidate_content:
            stripped = text.lstrip()
            if stripped.startswith("#") or stripped.startswith("{") or stripped.startswith("["):
                candidate_content = stripped
        if len(candidate_content) < 80:
            return None

        return ToolCall(
            id=str(uuid.uuid4())[:8],
            index=0,
            type="function",
            tool_name="file_system---write_file",
            arguments=json.dumps(
                {
                    "path": missing_path,
                    "content": candidate_content,
                },
                ensure_ascii=False,
            ),
        )

    def _redirect_guarded_write_to_read_call(
        self,
        *,
        messages: List[Message],
        response_message: Message,
    ) -> Optional[ToolCall]:
        tool_calls = response_message.tool_calls or []
        if len(tool_calls) != 1:
            return None

        current_call = tool_calls[0]
        tool_name = str(current_call.get("tool_name") or "").strip()
        if not self._is_write_like_tool_name(tool_name):
            return None

        parsed_args = self._parse_tool_call_args(current_call)
        current_path = str(parsed_args.get("path") or "").strip().replace("\\", "/")
        if not current_path:
            return None

        last_tool: Optional[Message] = None
        for candidate in reversed(messages[:-1]):
            if candidate.role == "tool":
                last_tool = candidate
                break
        if last_tool is None:
            return None

        last_tool_name = str(last_tool.name or "").strip()
        if not self._is_write_like_tool_name(last_tool_name):
            return None

        metadata = getattr(last_tool, "metadata", None)
        previous_path = ""
        previous_status = ""
        failure_summary = ""
        avoid_repeating = ""
        if isinstance(metadata, dict):
            previous_path = str(metadata.get("write_path") or "").strip().replace("\\", "/")
            previous_status = str(metadata.get("result_status") or "").strip()
            failure_summary = str(metadata.get("failure_summary") or "").strip()
            avoid_repeating = str(metadata.get("avoid_repeating") or "").strip()
        if not previous_path:
            previous_path = self._extract_changed_file_path(self._message_text(last_tool))

        if previous_path.lower() != current_path.lower():
            return None
        if previous_status == "success":
            return None

        retry_advice_raw = "\n".join([failure_summary, avoid_repeating])
        retry_advice = retry_advice_raw.lower()
        if (
            "read before" not in retry_advice
            and "before retrying" not in retry_advice
            and "reread" not in retry_advice
            and "先读" not in retry_advice_raw
            and "重读" not in retry_advice_raw
        ):
            return None

        return ToolCall(
            id=str(uuid.uuid4())[:8],
            index=0,
            type="function",
            tool_name="file_system---read_file",
            arguments=json.dumps({"path": current_path}, ensure_ascii=False),
        )

    @staticmethod
    def _extract_site_search_hit_count(tool_text: str) -> int:
        text = str(tool_text or "")
        if not text:
            return 0
        if "未命中有效结果" in text:
            return 0
        match = re.search(r"命中\s*(\d+)\s*条结果", text)
        if not match:
            return 0
        try:
            return max(0, int(match.group(1)))
        except Exception:
            return 0

    def _latest_successful_site_search_text(self, *, messages: List[Message]) -> str:
        return self._latest_successful_site_search_compact_text(messages=messages)

    def _redirect_repeated_search_to_write_call(
        self,
        *,
        messages: List[Message],
        response_message: Message,
        query: str,
    ) -> Optional[ToolCall]:
        tool_calls = response_message.tool_calls or []
        if len(tool_calls) != 1:
            return None
        current_call = tool_calls[0]
        if str(current_call.get("tool_name") or "").strip() != "site_scoped_search---run":
            return None

        expected_paths = self._expected_output_files(query=query)
        if not any(item.lower() == "collector_data.md" for item in expected_paths):
            return None

        written_lookup = {
            str(item or "").strip().lower()
            for item in self._collect_successful_write_paths(messages=messages)
            if str(item or "").strip()
        }
        if "collector_data.md" in written_lookup:
            return None

        search_text = self._latest_site_search_write_content(messages=messages)
        if not search_text:
            search_text = self._latest_successful_site_search_compact_text(messages=messages)
        if not search_text:
            return None

        return ToolCall(
            id=str(uuid.uuid4())[:8],
            index=0,
            type="function",
            tool_name="file_system---write_file",
            arguments=json.dumps(
                {
                    "path": "collector_data.md",
                    "content": search_text,
                },
                ensure_ascii=False,
            ),
        )


    @staticmethod
    def _extract_expected_output_files(query: str) -> List[str]:
        text = str(query or "")
        if not text:
            return []
        pattern = re.compile(
            r"\b([A-Za-z0-9_.-]+\.(?:md|markdown|txt|json|csv|html|yml|yaml))\b",
            re.IGNORECASE,
        )
        matches = list(pattern.finditer(text))
        if not matches:
            return []

        output_context_patterns = [
            re.compile(
                r"(?:输出到|输出为|写入|写出|生成|产出|导出|保存到|保存为|落盘到|整理成)\s*$",
                re.IGNORECASE,
            ),
            re.compile(
                r"(?:同时生成|同时输出|生成以下|输出以下|写出以下).{0,12}(?:文件|文档)\s*[:：]?\s*$",
                re.IGNORECASE,
            ),
        ]
        output_block_starts = [
            m.end()
            for m in re.finditer(
                r"(?:同时生成|同时输出|生成以下|输出以下|写出以下).{0,12}(?:文件|文档)\s*[:：]?",
                text,
                re.IGNORECASE,
            )
        ]
        out: List[str] = []
        seen: set[str] = set()
        for match in matches:
            raw = str(match.group(1) or "")
            normalized = raw.strip().replace("\\", "/")
            lowered = normalized.lower()
            if not normalized or lowered in seen:
                continue
            start = match.start(1)
            before = text[max(0, start - 40) : start]
            after = text[start : min(len(text), match.end(1) + 20)]
            is_output = any(pattern.search(before) for pattern in output_context_patterns)
            if not is_output and output_block_starts:
                is_output = any(start >= block_start for block_start in output_block_starts)
            if not is_output and re.search(r"(?:写入|写出|输出|生成).{0,20}$", before, re.IGNORECASE):
                is_output = True
            if not is_output and re.search(r"^(?:\s*[：:]\s*|\s+)", after):
                is_output = any(start >= block_start for block_start in output_block_starts)
            if not is_output:
                continue
            seen.add(lowered)
            out.append(normalized)
        return out

    @staticmethod
    def _is_successful_tool_message(message: Optional[Message]) -> bool:
        if message is None or getattr(message, "role", "") != "tool":
            return False
        metadata = getattr(message, "metadata", None)
        if isinstance(metadata, dict):
            status = str(metadata.get("result_status") or "").strip()
            if status == "success":
                return True
            if status in {"error", "invalid_arguments", "blocked_repeat_call", "blocked_repeat_search"}:
                return False
        content = getattr(message, "content", "")
        text = str(content or "").strip()
        if not text:
            return False
        try:
            payload = json.loads(text)
        except Exception:
            return "wrote file:" in text.lower()
        if isinstance(payload, dict):
            ok = payload.get("ok")
            if isinstance(ok, bool):
                return ok
            exit_code = payload.get("exit_code")
            if isinstance(exit_code, int):
                return exit_code == 0
        return False

    @staticmethod
    def _extract_written_file_path(tool_text: str) -> str:
        return LLMAgent._extract_changed_file_path(tool_text)

    def _collect_successful_write_paths(self, *, messages: List[Message]) -> List[str]:
        out: List[str] = []
        seen: set[str] = set()
        for message in messages:
            if message.role != "tool":
                continue
            if not self._is_write_like_tool_name(message.name):
                continue
            if not self._is_successful_tool_message(message):
                continue
            metadata = getattr(message, "metadata", None)
            written_path = ""
            if isinstance(metadata, dict):
                written_path = str(metadata.get("write_path") or "").strip().replace("\\", "/")
            if not written_path:
                written_path = self._extract_written_file_path(self._message_text(message))
            lowered = written_path.lower()
            if not written_path or lowered in seen:
                continue
            seen.add(lowered)
            out.append(written_path)
        tool_ledger = self._context_layers.get("tool_ledger")
        if isinstance(tool_ledger, list):
            for entry in tool_ledger:
                if not isinstance(entry, dict):
                    continue
                if not self._is_write_like_tool_name(entry.get("tool_name")):
                    continue
                if str(entry.get("result_status") or "").strip() != "success":
                    continue
                written_path = str(entry.get("write_path") or "").strip().replace("\\", "/")
                lowered = written_path.lower()
                if not written_path or lowered in seen:
                    continue
                seen.add(lowered)
                out.append(written_path)
        return out

    def _collect_latest_write_results(
        self,
        *,
        messages: List[Message],
    ) -> Dict[str, Dict[str, str]]:
        latest: Dict[str, Dict[str, str]] = {}
        tool_ledger = self._context_layers.get("tool_ledger")
        if isinstance(tool_ledger, list) and tool_ledger:
            for entry in tool_ledger:
                if not isinstance(entry, dict):
                    continue
                tool_name = str(entry.get("tool_name") or "").strip()
                if not self._is_write_like_tool_name(tool_name):
                    continue
                write_path = str(entry.get("write_path") or "").strip().replace("\\", "/")
                if not write_path:
                    continue
                latest[write_path.lower()] = {
                    "path": write_path,
                    "tool_name": tool_name,
                    "result_status": str(entry.get("result_status") or "").strip() or "unknown",
                    "failure_summary": str(entry.get("failure_summary") or "").strip(),
                }
            if latest:
                return latest

        for message in messages:
            if message.role != "tool":
                continue
            tool_name = str(message.name or "").strip()
            if not self._is_write_like_tool_name(tool_name):
                continue
            metadata = getattr(message, "metadata", None)
            write_path = ""
            result_status = ""
            failure_summary = ""
            if isinstance(metadata, dict):
                write_path = str(metadata.get("write_path") or "").strip().replace("\\", "/")
                result_status = str(metadata.get("result_status") or "").strip()
                failure_summary = str(metadata.get("failure_summary") or "").strip()
            if not write_path:
                write_path = self._extract_written_file_path(self._message_text(message))
            if not result_status:
                result_status = "success" if self._is_successful_tool_message(message) else "error"
            if not write_path:
                continue
            latest[write_path.lower()] = {
                "path": write_path,
                "tool_name": tool_name,
                "result_status": result_status,
                "failure_summary": failure_summary,
            }
        return latest


    def _collect_missing_output_paths(
        self,
        *,
        messages: List[Message],
        query: str,
    ) -> List[str]:
        expected_paths = self._expected_output_files(query=query)
        if not expected_paths:
            return []
        latest_results = self._collect_latest_write_results(messages=messages)
        missing_or_incomplete: List[str] = []
        seen: set[str] = set()
        for item in expected_paths:
            latest = latest_results.get(item.lower())
            if latest is None:
                self._append_unique_path(missing_or_incomplete, seen, item)
                continue
            if str(latest.get("result_status") or "").strip() != "success":
                self._append_unique_path(missing_or_incomplete, seen, item)
        for item in self._collect_workspace_missing_output_paths(expected_paths=expected_paths):
            self._append_unique_path(missing_or_incomplete, seen, item)
        return missing_or_incomplete

    def _collect_workspace_missing_output_paths(
        self,
        *,
        expected_paths: Iterable[str],
    ) -> List[str]:
        if not self.work_dir:
            return []
        base_dir = Path(self.work_dir)
        missing: List[str] = []
        seen: set[str] = set()
        for item in expected_paths:
            normalized = str(item or "").strip().replace("\\", "/")
            if not normalized:
                continue
            candidate = Path(normalized)
            if not candidate.is_absolute():
                candidate = base_dir / normalized
            if candidate.exists():
                continue
            self._append_unique_path(missing, seen, normalized)
        return missing

    def _has_completion_contract(self, *, query: str) -> bool:
        return bool(self._expected_output_files(query=query) or self._expected_edit_steps(query=query))



    def _build_tool_guard_message(self, *, query: str, tool_name: str, tool_text: str) -> Optional[str]:
        path_hint = self._extract_hint_path(tool_text)
        path_text = f" `{path_hint}`" if path_hint else ""
        if "File unchanged since last read. Reuse the earlier result." in tool_text:
            return (
                "Do not read the same file again."
                f" Reuse the earlier read result for{path_text or ' the unchanged file'}"
                " and continue with the next tool call or the required write."
            )
        if "[read_file guarded]" in tool_text:
            return (
                "继续调用工具。上一条结果是 [read_file guarded]；"
                f"固定在同一路径{path_text}继续 read_file 或 search_file_content，不要停在对话回复。"
            )
        if "[retry advice]" in tool_text:
            return (
                "继续调用工具。上一条结果带有 [retry advice]；"
                f"按提示缩小关键词或校正路径{path_text}后重试。"
            )
        if (
            tool_name == "file_system---search_file_name"
            and "[follow-up]" in tool_text
            and self._query_requires_file_content(query)
        ):
            return (
                "继续调用工具。路径已经找到；"
                f"直接读取{path_text or '目标文件'}，或在同一路径继续 search_file_content。"
            )
        return None

    def _build_no_tool_action_followup_message(
        self,
        *,
        messages: List[Message],
        query: str,
    ) -> Optional[str]:
        issues = self._collect_tool_action_issues(messages=messages, query=query)
        if not issues:
            return None

        required_tools: List[str] = []
        if any("network search" in issue and "unavailable in current scope" not in issue for issue in issues):
            required_tools.append(
                "paper_search---run" if self._query_prefers_paper_search(query) else "site_scoped_search---run"
            )
        if any("downloading resources" in issue and "unavailable in current scope" not in issue for issue in issues):
            required_tools.append("downloader---download")
        if any("chart generation" in issue and "unavailable in current scope" not in issue for issue in issues):
            required_tools.append("chart_generator---generate_chart")

        if not required_tools:
            return None

        tool_text = ", ".join(required_tools) if required_tools else "the required tool"
        detail = "; ".join(issues[:3])
        return (
            f"Continue by calling {tool_text}. "
            f"This task is still incomplete: {detail}. "
            "Do not stop with a text-only reply before the required tool action actually happens."
        )

    def _build_write_followup_message(
        self,
        *,
        messages: List[Message],
        query: str,
    ) -> Optional[str]:
        expected_paths = self._expected_output_files(query=query)
        if len(expected_paths) <= 1:
            return None
        last_tool: Optional[Message] = None
        for candidate in reversed(messages[:-1]):
            if candidate.role == "tool":
                last_tool = candidate
                break
        if last_tool is None or not self._is_write_like_tool_name(last_tool.name):
            return None
        if not self._is_successful_tool_message(last_tool):
            return None

        missing_paths = self._collect_missing_output_paths(messages=messages, query=query)
        if not missing_paths:
            return None
        missing_text = ", ".join([f"`{item}`" for item in missing_paths])
        return f"继续调用工具。还有输出文件未完成：{missing_text}。继续生成并写入，不要停在对话回复。"

    def _build_missing_output_followup_message(
        self,
        *,
        messages: List[Message],
        query: str,
    ) -> Optional[str]:
        missing_paths = self._collect_missing_output_paths(messages=messages, query=query)
        if not missing_paths:
            return None
        missing_text = ", ".join([f"`{item}`" for item in missing_paths])
        return f"继续调用工具。任务要求的输出还未完成：{missing_text}；继续整理结果并写文件。"

    def _build_pending_edit_followup_message(
        self,
        *,
        query: str,
    ) -> Optional[str]:
        pending_steps = self._collect_pending_edit_steps(query=query)
        if not pending_steps:
            return None
        target_path = self._primary_edit_target_path() or "目标文件"
        return f"继续调用工具。`{target_path}` 还有编辑要求未完成；继续修改并在结束前重读核对。"

    def _build_source_path_followup_message(
        self,
        *,
        query: str,
    ) -> Optional[str]:
        issues = self._collect_source_path_issues(query=query)
        if not issues:
            return None
        candidate_paths = self._candidate_source_paths(query=query)
        issue_text = "；".join(issues[:3])
        output_paths = self._expected_output_files(query=query)
        output_text = ", ".join([f"`{item}`" for item in output_paths[:4]]) or "交付文件"
        candidate_hint = ""
        if candidate_paths:
            candidate_text = ", ".join([f"`{item}`" for item in candidate_paths[:6]])
            candidate_hint = f" 可引用的来源路径例如：{candidate_text}。"
        return (
            f"继续调用工具。{output_text} 还没有满足来源路径要求：{issue_text}。"
            "重写相关文件，确保每个要点、结论或分组都显式写出实际依据的相对路径，"
            "不要只写结论或只写产出文件路径。"
            f"{candidate_hint}"
        )

    def _build_pseudo_tool_repair_message(
        self,
        *,
        response_message: Message,
        tools: List[Dict[str, Any]],
    ) -> Optional[str]:
        tool_name = self._find_tool_name_mention(
            content=str(response_message.content or ""),
            tools=tools,
        )
        if not tool_name:
            return None
        return f"重试 `{tool_name}`，只输出合法 JSON 的 tool_call，不要输出伪工具文本。"

    def _collect_summary_read_progress(self, *, messages: List[Message]) -> Optional[Dict[str, Any]]:
        last_guard_index = -1
        last_guard_path = ""
        total_line_count = 0
        for index, message in enumerate(messages[:-1]):
            if message.role != "tool":
                continue
            tool_text = self._message_text(message)
            if "[read_file guarded]" not in tool_text:
                continue
            last_guard_index = index
            last_guard_path = self._extract_hint_path(tool_text)
            line_count_match = re.search(r"^line_count:\s*(\d+)$", tool_text, re.MULTILINE)
            total_line_count = int(line_count_match.group(1)) if line_count_match else 0

        if last_guard_index < 0 or not last_guard_path:
            return None

        last_range_start: Optional[int] = None
        last_range_end: Optional[int] = None
        for message in messages[last_guard_index + 1 : -1]:
            if message.role != "assistant" or not message.tool_calls:
                continue
            for call in message.tool_calls:
                if str(call.get("tool_name") or "").strip() != "file_system---read_file":
                    continue
                args = self._parse_tool_call_args(call)
                if not any(key in args for key in ("start_line", "end_line", "line", "context_lines")):
                    continue
                if args.get("line") is not None:
                    center = int(args.get("line") or 0)
                    context = int(args.get("context_lines") or 20)
                    last_range_start = max(1, center - context)
                    last_range_end = center + context
                else:
                    start_value = int(args.get("start_line") or 1)
                    end_value = args.get("end_line")
                    if end_value is not None:
                        last_range_start = start_value
                        last_range_end = int(end_value)

        return {
            "path": last_guard_path,
            "total_line_count": total_line_count,
            "last_range_start": last_range_start,
            "last_range_end": last_range_end,
        }

    def _build_summary_followup_tool_call(
        self,
        *,
        messages: List[Message],
        query: str,
    ) -> Optional[ToolCall]:
        if not self._query_requires_whole_file_summary(query):
            return None

        progress = self._collect_summary_read_progress(messages=messages)
        if not progress:
            return None

        last_guard_path = str(progress.get("path") or "")
        total_line_count = int(progress.get("total_line_count") or 0)
        last_range_start = progress.get("last_range_start")
        last_range_end = progress.get("last_range_end")
        if total_line_count > 0 and last_range_end is not None and last_range_end >= total_line_count:
            return None
        if total_line_count <= 0 and last_range_end is not None:
            return None

        if last_range_start is not None and last_range_end is not None:
            chunk_size = max(40, last_range_end - last_range_start + 1)
            next_start = last_range_end + 1
            next_end = next_start + chunk_size - 1
        else:
            next_start = 1
            next_end = 120

        if total_line_count > 0:
            next_start = min(next_start, total_line_count)
            next_end = min(next_end, total_line_count)
        if next_start > next_end:
            return None

        return ToolCall(
            id=str(uuid.uuid4())[:8],
            index=0,
            type="function",
            tool_name="file_system---read_file",
            arguments=json.dumps(
                {
                    "path": last_guard_path,
                    "start_line": next_start,
                    "end_line": next_end,
                    "with_line_numbers": True,
                },
                ensure_ascii=False,
            ),
        )

    def _apply_tool_guard_if_needed(
        self,
        *,
        messages: List[Message],
        response_message: Message,
    ) -> bool:
        if not self.enable_tool_guard:
            return False
        if response_message.tool_calls:
            self._tool_guard_retry_count = 0
            return False
        if self.tool_guard_max_retry_rounds <= 0:
            return False
        if self._tool_guard_retry_count >= self.tool_guard_max_retry_rounds:
            return False

        query = self._extract_query(messages, fallback="")
        guard_message = self._build_write_followup_message(
            messages=messages,
            query=query,
        )
        if not guard_message:
            guard_message = self._build_missing_output_followup_message(
                messages=messages,
                query=query,
            )
        if not guard_message:
            guard_message = self._build_pending_edit_followup_message(
                query=query,
            )
        if not guard_message:
            guard_message = self._build_source_path_followup_message(
                query=query,
            )
        if not guard_message:
            guard_message = self._build_no_tool_action_followup_message(
                messages=messages,
                query=query,
            )
        if guard_message:
            self._tool_guard_retry_count += 1
            messages.append(Message(role="user", content=guard_message))
            return True

        last_tool: Optional[Message] = None
        for candidate in reversed(messages[:-1]):
            if candidate.role == "tool":
                last_tool = candidate
                break
        if last_tool is None:
            return False

        tool_text = self._message_text(last_tool)
        if not tool_text:
            return False
        guard_message = self._build_tool_guard_message(
            query=query,
            tool_name=str(last_tool.name or ""),
            tool_text=tool_text,
        )
        if not guard_message:
            return False

        self._tool_guard_retry_count += 1
        messages.append(Message(role="user", content=guard_message))
        return True

    def _should_block_repeated_call(self, call: ToolCall) -> bool:
        fp = self._tool_call_fingerprint(call)
        if fp == self._last_tool_call_fingerprint:
            self._last_tool_call_repeat_count += 1
        else:
            self._last_tool_call_fingerprint = fp
            self._last_tool_call_repeat_count = 1

        return self._last_tool_call_repeat_count > MAX_CONSECUTIVE_SAME_TOOL_CALL

    def _build_repeated_call_block_message(
        self,
        *,
        call: ToolCall,
        messages: List[Message],
        query: str,
    ) -> Optional[str]:
        tool_name = str(call.get("tool_name") or "").strip()
        parsed_args = self._parse_tool_call_args(call)
        normalized_arguments = self._normalize_tool_arguments(call.get("arguments"))
        recent_entries = self._recent_tool_ledger_entries()

        if tool_name == "downloader---download":
            requested_urls = self._normalize_url_values(parsed_args.get("urls"))
            if requested_urls:
                covered_urls: set[str] = set()
                covered_paths: List[str] = []
                seen_paths: set[str] = set()
                for entry in recent_entries:
                    if str(entry.get("tool_name") or "").strip() != tool_name:
                        continue
                    if str(entry.get("result_status") or "").strip() not in {"success", "partial_success"}:
                        continue
                    for item in (entry.get("download_items") or []):
                        if not isinstance(item, dict):
                            continue
                        url = str(item.get("url") or "").strip().lower()
                        path = str(item.get("path") or "").strip().replace("\\", "/")
                        if url:
                            covered_urls.add(url)
                        lowered_path = path.lower()
                        if path and lowered_path not in seen_paths:
                            seen_paths.add(lowered_path)
                            covered_paths.append(path)
                if requested_urls and set(url.lower() for url in requested_urls).issubset(covered_urls):
                    pending_outputs = self._collect_missing_output_paths(messages=messages, query=query)
                    pending_text = (
                        f" Write the remaining output files instead: {', '.join(pending_outputs)}."
                        if pending_outputs
                        else " Reuse the existing files and finish the task."
                    )
                    path_preview = ", ".join(covered_paths[:4]) or "downloads/"
                    return (
                        "Skipped repeated tool call: downloader---download already succeeded for the same URLs. "
                        f"Reuse the downloaded files ({path_preview}).{pending_text}"
                    )

        if tool_name == "py---run":
            script_path = str(parsed_args.get("script_path") or "").strip().replace("\\", "/")
            same_run_entries: List[Tuple[int, Dict[str, Any]]] = []
            for idx, entry in enumerate(recent_entries):
                if str(entry.get("tool_name") or "").strip() != tool_name:
                    continue
                if self._normalize_tool_arguments(entry.get("normalized_arguments")) != normalized_arguments:
                    continue
                same_run_entries.append((idx, entry))

            if same_run_entries:
                last_idx, last_entry = same_run_entries[-1]
                script_rewritten = False
                if script_path:
                    script_path_lower = script_path.lower()
                    for entry in recent_entries[last_idx + 1 :]:
                        if not self._is_write_like_tool_name(entry.get("tool_name")):
                            continue
                        written_path = str(entry.get("write_path") or "").strip().replace("\\", "/").lower()
                        if written_path == script_path_lower:
                            script_rewritten = True
                            break

                if not script_rewritten:
                    previous_status = str(last_entry.get("result_status") or "").strip() or "unknown"
                    if previous_status in {"success", "partial_success"}:
                        return (
                            "Skipped repeated tool call: py---run already succeeded for the same script_path and args. "
                            "Reuse the existing execution result or inspect the generated files instead of rerunning it."
                        )
                    return (
                        "Skipped repeated tool call: the same py---run with identical script_path and args "
                        "was already attempted recently. Edit the script file or change the arguments before retrying."
                    )

        repeated_exact_count = sum(
            1
            for entry in recent_entries
            if str(entry.get("tool_name") or "").strip() == tool_name
            and self._normalize_tool_arguments(entry.get("normalized_arguments")) == normalized_arguments
        )
        repeat_sensitive_tools = {
            "cli---search",
            "file_system---list_files",
            "file_system---search_file_name",
            "file_system---search_file_content",
        }
        if (
            tool_name in repeat_sensitive_tools
            and repeated_exact_count >= RECENT_SAME_TOOL_CALL_BLOCK_THRESHOLD
        ):
            return (
                "Skipped repeated tool call: the same tool arguments were already used several times recently. "
                "Use existing results, change the query, or switch to the required write step."
            )

        if self._should_block_repeated_call(call):
            return (
                "Skipped repeated tool call: same tool and arguments were "
                f"requested more than {MAX_CONSECUTIVE_SAME_TOOL_CALL} times consecutively. "
                "Please analyze existing tool outputs or change arguments."
            )
        return None

    async def _execute_tool_calls_serial(self, messages: List[Message]) -> List[Message]:
        assert self.tool_manager is not None, "tool_manager is not initialized"
        tool_calls = self.tool_manager.normalize_tool_calls(messages[-1].tool_calls)
        messages[-1].tool_calls = tool_calls
        sanitized_calls: List[ToolCall] = []
        query = self._extract_query(messages, fallback="")

        # ---- S3: Collect execution vs blocked/resolved calls ----
        # Phase 1: resolve blocked/repeated calls (no I/O yet)
        need_execution: List[Tuple[int, ToolCall]] = []  # (index, call)
        blocked_results: Dict[int, tuple] = {}  # index → (compact_text, metadata)

        for idx, call in enumerate(tool_calls):
            blocked_result = self._blocked_tool_result_for_call(call)
            repeated_block_message: Optional[str] = None
            if blocked_result is not None:
                result = blocked_result
            else:
                repeated_block_message = self._build_repeated_call_block_message(
                    call=call, messages=messages, query=query,
                )
            if blocked_result is not None or repeated_block_message is not None:
                result = blocked_result or repeated_block_message
                result_format = ToolResult.from_raw(result if result is not None else "")
                compact_text, metadata = self._compact_tool_result(call=call, result_format=result_format)
                if blocked_result is not None:
                    if "blocked_repeat_read" in str(blocked_result):
                        metadata.setdefault("result_status", "blocked_repeat_read")
                        metadata.setdefault(
                            "avoid_repeating",
                            "reuse the existing file read result or switch to a line-range read",
                        )
                    else:
                        metadata.setdefault("result_status", "blocked_repeat_search")
                        metadata.setdefault(
                            "avoid_repeating",
                            "do not repeat search/list with the same intent after no-result outcomes",
                        )
                else:
                    metadata.setdefault("result_status", "blocked_repeat_call")
                    metadata.setdefault(
                        "avoid_repeating",
                        "do not call the same tool with identical or already-satisfied arguments again",
                    )
                blocked_results[idx] = (compact_text, metadata, result_format)
            else:
                need_execution.append((idx, call))

        # Phase 2: batch-execute unblocked calls
        if need_execution:
            try:
                batch_results = await self.tool_manager.execute_tool_calls_batched(
                    [c for _, c in need_execution]
                )
            except Exception:
                logger.exception("Batched tool execution failed — falling back to serial")
                batch_results = []
                for _, c in need_execution:
                    try:
                        r = await self.tool_manager.single_call_tool(c)
                    except Exception as e:
                        r = f"Tool calling failed: {e}"
                    batch_results.append(r)

            # Match results back to indices
            for (call_idx, call), batch_result in zip(need_execution, batch_results):
                result_format = ToolResult.from_raw(batch_result if batch_result is not None else "")
                compact_text, metadata = self._compact_tool_result(call=call, result_format=result_format)
                blocked_results[call_idx] = (compact_text, metadata, result_format)

        # Phase 3: assemble in original order
        for idx in range(len(tool_calls)):
            call = tool_calls[idx]
            compact_text, metadata, result_format = blocked_results[idx]
            self._record_tool_ledger_entry(call=call, metadata=metadata)
            sanitized_calls.append(self._sanitize_tool_call_for_history(call=call))
            messages.append(
                Message(
                    role="tool",
                    content=compact_text,
                    tool_call_id=call.get("id"),
                    name=call.get("tool_name"),
                    resources=result_format.resources,
                    metadata=metadata,
                )
            )

        messages[-1].tool_calls = sanitized_calls
        self._refresh_working_summary(query=self._extract_query(messages, fallback=""))
        return messages

    async def step(self, messages: List[Message]) -> List[Message]:
        assert self.tool_manager is not None, "tool_manager is not initialized"
        tools = await self.tool_manager.get_tools()
        query = self._extract_query(messages, fallback="")
        messages = self._maybe_compact_messages(messages=messages, query=query, tools=tools)
        self._dump_pre_llm_context(messages=messages, tools=tools)

        # ---- S4: Reactive compact — retry once on context_length_exceeded ----
        response_message: Optional[Message] = None
        reactive_compact_attempted = bool(
            self._compaction_state.get("reactive_compact_attempted")
        )
        for _retry in range(2):
            try:
                response = self.llm.generate(messages, tools=tools)
                response_message = self._consume_llm_output(response)
                self._compaction_state.pop("reactive_compact_attempted", None)
                break
            except Exception as exc:
                error_text = str(exc).lower()
                is_context_error = any(
                    keyword in error_text
                    for keyword in (
                        "context_length_exceeded",
                        "maximum context length",
                        "token limit",
                        "reduce the length",
                        "too many tokens",
                        "4003",
                    )
                )
                if not is_context_error or reactive_compact_attempted or _retry >= 1:
                    raise

                logger.warning(
                    "Context length exceeded — triggering reactive compact (retry %d/1)",
                    _retry + 1,
                )
                self._compaction_state["reactive_compact_attempted"] = True
                reactive_compact_attempted = True

                # Force-compact: drop extra messages aggressively
                messages = self._maybe_compact_messages(
                    messages=messages, query=query, tools=tools, force=True,
                )
                self._dump_pre_llm_context(messages=messages, tools=tools)

        if response_message is None:
            raise RuntimeError("LLM generate failed after reactive-compact retry")
        self._context_budget_helper.update_state(
            messages=messages,
            tools=tools,
            actual_prompt_tokens=int(getattr(response_message, "prompt_tokens", 0) or 0),
        )

        if not response_message.role:
            response_message.role = "assistant"
        if response_message.role != "assistant":
            response_message.role = "assistant"

        if not messages or messages[-1] is not response_message:
            messages.append(response_message)

        query = self._extract_query(messages, fallback="")

        if not response_message.tool_calls:
            inferred_call = self._infer_text_tool_call(
                content=str(response_message.content or ""),
                tools=tools,
            )
            if inferred_call is not None:
                response_message.tool_calls = [inferred_call]
                # Avoid keeping duplicated pseudo-command text once it is converted to real function call.
                response_message.content = ""
            else:
                inferred_write_call = self._infer_missing_output_write_call(
                    messages=messages,
                    response_message=response_message,
                    query=query,
                )
                if inferred_write_call is not None:
                    response_message.tool_calls = [inferred_write_call]
                    response_message.content = ""
        else:
            redirected_read_call = self._redirect_guarded_write_to_read_call(
                messages=messages,
                response_message=response_message,
            )
            if redirected_read_call is not None:
                response_message.tool_calls = [redirected_read_call]
                response_message.content = ""
            else:
                redirected_write_call = self._redirect_repeated_search_to_write_call(
                    messages=messages,
                    response_message=response_message,
                    query=query,
                )
                if redirected_write_call is not None:
                    response_message.tool_calls = [redirected_write_call]
                    response_message.content = ""

        if response_message.tool_calls:
            missing_output_paths = self._collect_missing_output_paths(messages=messages, query=query)
            pending_edit_steps = self._collect_pending_edit_steps(query=query)
            source_path_issues = self._collect_source_path_issues(query=query)
            tool_action_issues = self._collect_tool_action_issues(messages=messages, query=query)
            # Do not short-circuit follow-up tool calls while edit obligations are still pending.
            if (
                self._has_completion_contract(query=query)
                and not missing_output_paths
                and not pending_edit_steps
                and not source_path_issues
                and not tool_action_issues
            ):
                pending_non_write_calls = [
                    call
                    for call in (response_message.tool_calls or [])
                    if not self._is_write_like_tool_name(call.get("tool_name"))
                ]
                if pending_non_write_calls:
                    response_message.tool_calls = []
                    if not str(response_message.content or "").strip():
                        response_message.content = "已完成要求的文件写出，结束当前任务。"
                    self.runtime.should_stop = True
                    return messages
            messages = await self._execute_tool_calls_serial(messages)
            self._tool_guard_retry_count = 0
        else:
            auto_followup_call = self._build_summary_followup_tool_call(
                messages=messages,
                query=query,
            )
            if auto_followup_call is not None:
                response_message.content = ""
                response_message.tool_calls = [auto_followup_call]
                messages = await self._execute_tool_calls_serial(messages)
                self._tool_guard_retry_count = 0
            elif not self._apply_tool_guard_if_needed(messages=messages, response_message=response_message):
                self.runtime.should_stop = True

        return messages

    @staticmethod
    def _summarize_result(messages: List[Message], runtime: Runtime) -> Dict[str, Any]:
        final_assistant = ""
        for msg in reversed(messages):
            if msg.role == "assistant" and msg.content:
                final_assistant = str(msg.content)
                break

        tool_calls = []
        for msg in messages:
            if msg.role == "assistant" and msg.tool_calls:
                for call in msg.tool_calls:
                    tool_calls.append(
                        {
                            "id": call.get("id"),
                            "tool_name": call.get("tool_name"),
                        }
                    )

        return {
            "final_assistant": final_assistant,
            "round": runtime.round,
            "stopped": runtime.should_stop,
            "message_count": len(messages),
            "tool_calls": tool_calls,
        }

    def _build_completion_report(
        self,
        *,
        messages: List[Message],
        query: str,
        max_round_exceeded: bool,
    ) -> Dict[str, Any]:
        expected_output_files = self._expected_output_files(query=query)
        missing_output_files = self._collect_missing_output_paths(messages=messages, query=query)
        pending_edit_steps = self._collect_pending_edit_steps(query=query)
        source_path_issues = self._collect_source_path_issues(query=query)
        tool_action_issues = self._collect_tool_action_issues(messages=messages, query=query)

        if max_round_exceeded:
            status = "max_round_exceeded"
        elif missing_output_files or pending_edit_steps or source_path_issues or tool_action_issues:
            status = "incomplete"
        else:
            status = "completed"

        result_summary = self._summarize_result(messages, self.runtime)
        result_summary["status"] = status
        result_summary["expected_output_files"] = expected_output_files
        if missing_output_files:
            result_summary["missing_output_files"] = missing_output_files
        if pending_edit_steps:
            result_summary["pending_edit_steps"] = pending_edit_steps
        if source_path_issues:
            result_summary["source_path_issues"] = source_path_issues
        if tool_action_issues:
            result_summary["tool_action_issues"] = tool_action_issues

        return {
            "status": status,
            "result": result_summary,
        }

    async def run_loop(
        self,
        *,
        query: str,
        task_id: Optional[str] = None,
        resume: bool = False,
        rollback_to: Optional[Union[str, int]] = None,
        include_messages: bool = False,
    ) -> Dict[str, Any]:
        """
        Run the LLM -> tool loop with task state persistence.
        """
        task_id, state, rolled_back_checkpoint = self._load_or_init_state(
            query=query,
            task_id=task_id,
            resume=resume,
            rollback_to=rollback_to,
            meta={
                "work_dir": self.work_dir,
            },
        )

        messages = [self._from_message_dict(m) for m in state.get("messages", [])]
        self._active_task_id = str(task_id or "")
        self.runtime = Runtime(tag=self.tag)
        self.runtime.from_dict(state.get("runtime", {}))
        await self._prepare_tool_manager()
        max_round_exceeded = False

        try:
            while not self.runtime.should_stop:
                messages = await self.step(messages)
                self.runtime.round += 1

                if self.runtime.round >= self.max_chat_round + 1:
                    if not self.runtime.should_stop:
                        max_round_exceeded = True
                        messages.append(
                            Message(
                                role="assistant",
                                content=(
                                    f"Task was cut off because max round({self.max_chat_round}) exceeded."
                                ),
                            )
                        )
                    self.runtime.should_stop = True

                state["runtime"] = self.runtime.to_dict()
                state["messages"] = [self._to_message_dict(m) for m in messages]
                self._sync_file_runtime_to_state(state)
                self._sync_context_state_to_state(state)
                self.state_store.add_checkpoint(state, reason=f"round_{self.runtime.round}")
                self.state_store.save(state)

            completion_report = self._build_completion_report(
                messages=messages,
                query=query,
                max_round_exceeded=max_round_exceeded,
            )
            state["status"] = str(completion_report.get("status") or "failed")
            state["result"] = (
                completion_report.get("result")
                if isinstance(completion_report.get("result"), dict)
                else {}
            )
            state["runtime"] = self.runtime.to_dict()
            state["messages"] = [self._to_message_dict(m) for m in messages]
            self._sync_file_runtime_to_state(state)
            self._sync_context_state_to_state(state)
            self.state_store.save(state)

            result = {
                "mode": "agent",
                "task_id": task_id,
                "status": state["status"],
                "query": state.get("query", query),
                "runtime": state["runtime"],
                "result": state["result"],
                "checkpoints": self.state_store.list_checkpoints(state),
            }
            if rolled_back_checkpoint is not None:
                result["rolled_back_to"] = rolled_back_checkpoint
            if include_messages:
                result["messages"] = state["messages"]
            return result

        except Exception as e:
            state["status"] = "failed"
            state["error"] = str(e)
            state["runtime"] = self.runtime.to_dict()
            state["messages"] = [self._to_message_dict(m) for m in messages]
            self._sync_file_runtime_to_state(state)
            self._sync_context_state_to_state(state)
            self.state_store.add_checkpoint(state, reason="error")
            self.state_store.save(state)
            raise
        finally:
            await self._cleanup_tool_manager()
