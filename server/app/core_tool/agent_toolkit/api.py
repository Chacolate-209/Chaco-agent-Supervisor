import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
import os
import re
import shutil
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any, Awaitable, Callable, Dict, List, Optional, Sequence, TypeVar

from server.app.core_tool.agent_toolkit.agent import LLMAgent
from server.app.core_tool.delegate_agent.agent_threads import conversation_agent_store
from server.app.core_tool.agent_toolkit.common.logger import get_logger
from server.app.core_tool.core.llm_error_handling import (
    format_llm_exception,
    resolve_retry_attempts,
    resolve_retry_delay_seconds,
    run_llm_request,
)
from server.app.core_tool.core.task_io import (
    BlockArtifact,
    TaskArtifacts,
    TaskLineage,
    TaskOut,
    get_core_tool_keys,
    is_core_tool_key,
    normalize_tool_key as _task_io_normalize_tool_key,
    record_task_out,
    render_context_items,
    task_out_to_response,
)
from server.app.core_tool.core.global_params import (
    DATA_PATH,
    CHACO_SUPERVISOR_DIR,
)

try:
    from server.app.core_tool.core.chat_llm import Chat_llm, Chat_llm_raw
except Exception:
    Chat_llm = None  # type: ignore[assignment]
    Chat_llm_raw = None  # type: ignore[assignment]

if TYPE_CHECKING:
    from server.app.data_context import DataManager

logger = get_logger()
_AsyncResultT = TypeVar("_AsyncResultT")


def _run_coroutine_sync(factory: Callable[[], Awaitable[_AsyncResultT]]) -> _AsyncResultT:
    """Run an async entrypoint from sync code, even if the caller already sits inside an event loop."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(factory())

    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="agent-toolkit-sync") as executor:
        return executor.submit(lambda: asyncio.run(factory())).result()

def _safe_json_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _to_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return _safe_json_dumps(value)


def _truncate(value: Any, limit: int = 1500) -> str:
    text = _to_text(value)
    if len(text) <= limit:
        return text
    return text[:limit] + f"...[truncated {len(text) - limit} chars]"


def _looks_like_low_signal_assistant_text(value: Any) -> bool:
    text = str(value or "").strip()
    if not text:
        return True
    if len(text) >= 16 and re.fullmatch(r"[!！?？\s]+", text):
        return True
    return False


def _agent_toolkit_model_name() -> str:
    return (
        os.getenv("AGENT_TOOLKIT_LLM_MODEL_NAME")
        or os.getenv("SYSTEM_LLM_MODEL_NAME")
        or os.getenv("TOOL_LLM_MODEL_NAME")
        or "qwen3.5-plus"
    )


def _openai_compat_thinking_extra(model_name: str) -> dict[str, Any]:
    """Provider-specific knobs so tool-call loops do not break on thinking models.

    DeepSeek V4 defaults thinking ON. With `tools`, every later request must echo
    prior `reasoning_content` or the API returns 400. For toolkit tool loops we
    disable thinking by default (same intent as qwen3 enable_thinking=false).
    """
    name = str(model_name or "").strip().lower()
    if not name:
        return {}
    if "qwen3" in name:
        return {"extra_body": {"enable_thinking": False}}
    if "deepseek" in name:
        # OpenAI-compatible DeepSeek V4: thinking.type = disabled
        return {"extra_body": {"thinking": {"type": "disabled"}}}
    return {}


def _agent_toolkit_base_url() -> str:
    return (
        os.getenv("AGENT_TOOLKIT_LLM_BASE_URL")
        or os.getenv("SYSTEM_LLM_BASE_URL")
        or os.getenv("TOOL_LLM_BASE_URL")
        or os.getenv("LLM_BASE_URL")
        or "https://dashscope.aliyuncs.com/compatible-mode/v1"
    )


def _agent_toolkit_api_key() -> str:
    return (
        os.getenv("AGENT_TOOLKIT_LLM_API_KEY")
        or os.getenv("SYSTEM_LLM_API_KEY")
        or os.getenv("TOOL_LLM_API_KEY")
        or os.getenv("LLM_API_KEY")
        or ""
    )

# 然后我们现在有个问题，我们内部的处理工具应该有应付部分工作的能力了，但在主流程中不一定保证主管可以选择正确的模块，（我们直接交流是在task_processor这个文件下）要能保证模型完全理解每个模块的功能并选择正确的模块
def _agent_toolkit_chat_flag() -> int:
    raw = str(os.getenv("AGENT_TOOLKIT_LLM_FLAG") or "").strip()
    if raw:
        try:
            return int(raw)
        except Exception:
            pass
    return 1


def _agent_toolkit_timeout_seconds() -> float:
    raw = str(
        os.getenv("AGENT_TOOLKIT_LLM_TIMEOUT_SECONDS")
        or os.getenv("SYSTEM_LLM_TIMEOUT_SECONDS")
        or os.getenv("LLM_TIMEOUT_SECONDS")
        or "180"
    ).strip()
    try:
        value = float(raw)
    except Exception:
        value = 180.0
    return max(10.0, value)


def _agent_toolkit_retry_attempts() -> int:
    return resolve_retry_attempts(
        "AGENT_TOOLKIT_LLM_RETRY_ATTEMPTS",
        "SYSTEM_LLM_RETRY_ATTEMPTS",
        "TOOL_LLM_RETRY_ATTEMPTS",
        "LLM_RETRY_ATTEMPTS",
        default=2,
    )


def _agent_toolkit_retry_delay_seconds() -> float:
    return resolve_retry_delay_seconds(
        "AGENT_TOOLKIT_LLM_RETRY_DELAY_SECONDS",
        "SYSTEM_LLM_RETRY_DELAY_SECONDS",
        "TOOL_LLM_RETRY_DELAY_SECONDS",
        "LLM_RETRY_DELAY_SECONDS",
        default=1.5,
    )


def _normalize_text_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        text = value.strip()
        return [text] if text else []
    if isinstance(value, (list, tuple, set)):
        out: list[str] = []
        seen: set[str] = set()
        for item in value:
            text = str(item or "").strip()
            if not text or text in seen:
                continue
            seen.add(text)
            out.append(text)
        return out
    text = str(value).strip()
    return [text] if text else []


def _append_agent_execution_hints(
    query: str,
    *,
    enable_file_tools: bool,
    file_system_fixed_paths: Sequence[str],
    file_system_read_paths: Sequence[str],
    file_system_write_paths: Sequence[str],
) -> str:
    def _format_paths(values: Sequence[str]) -> str:
        deduped: list[str] = []
        seen: set[str] = set()
        for item in values:
            text = str(item or "").strip().replace("\\", "/")
            lowered = text.lower()
            if not text or lowered in seen:
                continue
            seen.add(lowered)
            deduped.append(f"`{text}`")
        return ", ".join(deduped)

    lines: list[str] = []
    if enable_file_tools:
        fixed_text = _format_paths(file_system_fixed_paths)
        read_text = _format_paths(file_system_read_paths)
        write_text = _format_paths(file_system_write_paths)
        if fixed_text:
            lines.append(f"Keep file discovery within the known paths: {fixed_text}.")
        if read_text:
            lines.append(f"Preferred read paths: {read_text}.")
        if write_text:
            lines.append(f"Expected write paths: {write_text}.")
        lines.extend(
            [
                "Before overwriting, appending, or editing an existing file, read the target file or the relevant line range first.",
                "When locating files, use search_file_name for filename/path clues, list_files for known directories, and search_file_content for terms/functions/errors.",
                "After search_file_content hits a line, prefer read_file with line/context_lines or start_line/end_line instead of broad full-file reads.",
                "For reference materials, use read_file for text/code or line-level work; use extract_file_text for PDF, Office, images, or unreadable/garbled read_file output.",
                "If read_file reports a guarded large file, continue with line ranges on the same path; do not retry a full read.",
                "If read_file says 'File unchanged since last read. Reuse the earlier result.', do not read the same path/range again.",
            ]
        )

    if not lines:
        return query
    return query + "\n\nExecution guardrails:\n" + "\n".join([f"- {line}" for line in lines])


def _normalize_toolkit_query(
    query: str,
    *,
    goal: str = "",
    context_text: str = "",
) -> str:
    base_query = str(query or "").strip()
    goal_text = str(goal or "").strip()
    context_body = str(context_text or "").strip()
    if not base_query and not goal_text and not context_body:
        return ""

    lines: list[str] = ["Workspace execution brief:"]
    if base_query:
        lines.append(f"Task goal: {base_query}")
    if goal_text:
        lines.append(f"Supervisor intent: {goal_text}")
    lines.extend(
        [
            "Execution contract:",
            "- Treat this as one complete workspace task handoff.",
            "- First identify the concrete output to produce, then inspect the handoff context before using extra tools.",
            "- The supervisor may already have queried knowledge, file library, memory, or web modules; consume those provided materials first.",
            "- If output path, file format, required sections, or completion criteria are stated in the task, follow them explicitly.",
            "- If some of those details are missing, infer the minimum reasonable structure from the task and keep the result easy to continue editing.",
            "- Do not switch back to broad archive lookup behavior here; use the provided context and allowed workspace tools only.",
            "- If the handoff context is insufficient, add the smallest necessary evidence with targeted file search, local read, or CLI inspection.",
            "- Keep external/reference files distinct from workspace files that are intended to be edited.",
        ]
    )
    if context_body:
        lines.append("Task context:")
        lines.append(context_body)
    return "\n".join(lines).strip()


def _extract_json_object(text: str) -> Optional[dict[str, Any]]:
    source = str(text or "").strip()
    if not source:
        return None
    if source.startswith("```"):
        source = source.strip("`")
        source = source.replace("json\n", "", 1).strip()
    try:
        parsed = json.loads(source)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        pass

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
    try:
        parsed = json.loads(source[start : end + 1])
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


_SKILL_TOOL_SERVER = "skill"
_SKILL_RUNTIME_TOOL_NAMES = {"run"}


def _is_internal_skill_runtime_tool_key(value: Any) -> bool:
    key = _normalize_tool_key(value)
    if not key.startswith(f"{_SKILL_TOOL_SERVER}---"):
        return False
    _, tool_name = key.split("---", 1)
    return str(tool_name or "").strip() in _SKILL_RUNTIME_TOOL_NAMES


def _resolve_supervisor_work_dir() -> str:
    """Return the one shared workspace used by the supervisor and Toolkit."""
    supervisor_work = Path(CHACO_SUPERVISOR_DIR).expanduser().resolve()
    supervisor_work.mkdir(parents=True, exist_ok=True)
    return str(supervisor_work)


def _resolve_work_dir(context: dict[str, Any]) -> Optional[str]:
    explicit = str(context.get("work_dir") or "").strip()
    if explicit:
        path = Path(explicit).resolve()
        path.mkdir(parents=True, exist_ok=True)
        return str(path)

    team_id = str(context.get("team_id") or "").strip()
    if team_id:
        return _resolve_supervisor_work_dir()

    return _resolve_supervisor_work_dir()


def _normalize_file_name_list(value: Any) -> list[str]:
    if value is None:
        return []

    raw_items: list[str] = []
    if isinstance(value, str):
        text = value.replace("\r", "\n").replace(",", "\n")
        raw_items.extend([x.strip() for x in text.split("\n") if x.strip()])
    elif isinstance(value, (list, tuple, set)):
        for item in value:
            text = str(item or "").strip()
            if not text:
                continue
            text = text.replace("\r", "\n").replace(",", "\n")
            raw_items.extend([x.strip() for x in text.split("\n") if x.strip()])
    else:
        text = str(value or "").strip()
        if text:
            raw_items.append(text)

    out: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        name = Path(item).name
        if not name or name in seen:
            continue
        seen.add(name)
        out.append(name)
    return out


def _resolve_external_library_file(file_name: str) -> Optional[Path]:
    key = Path(str(file_name or "")).name
    if not key:
        return None

    try:
        from server.app.core_tool.file.chaco_file_manager import chaco_manager
        from server.app.core_tool.file.file_summary_manager import file_summary_manager
    except Exception:
        return None

    summary = file_summary_manager.get_summary(key) or {}
    raw_path = str(
        summary.get("file_path")
        or file_summary_manager.resolve_file_path(key, None)
        or ""
    ).strip()
    if not raw_path:
        return None

    src = Path(raw_path)
    if not src.is_absolute():
        src = (chaco_manager.chaco_folder / raw_path).resolve()
    else:
        src = src.resolve()

    try:
        rel = src.relative_to(chaco_manager.chaco_folder.resolve()).as_posix()
    except Exception:
        return None
    if rel.startswith("agent/") or rel.startswith("current_work/") or rel.startswith("projects/"):
        return None

    if src.exists() and src.is_file():
        return src
    return None


def _stage_external_read_files(file_names: Sequence[str], *, work_dir: Optional[str]) -> Dict[str, Any]:
    if not work_dir:
        return {"staged": [], "missing": list(file_names or [])}

    target_root = Path(work_dir).resolve() / "_external_files"
    target_root.mkdir(parents=True, exist_ok=True)

    staged: list[dict[str, str]] = []
    missing: list[str] = []
    seen_src: set[str] = set()
    for raw in file_names:
        name = Path(str(raw or "")).name
        if not name:
            continue

        src = _resolve_external_library_file(name)
        if src is None:
            missing.append(name)
            continue

        src_key = str(src)
        if src_key in seen_src:
            continue
        seen_src.add(src_key)

        dest = target_root / name
        if dest.exists():
            stem = dest.stem
            suffix = dest.suffix
            idx = 1
            while True:
                candidate = target_root / f"{stem}_{idx}{suffix}"
                if not candidate.exists():
                    dest = candidate
                    break
                idx += 1

        try:
            shutil.copy2(str(src), str(dest))
        except Exception:
            missing.append(name)
            continue

        staged.append(
            {
                "file_name": name,
                "staged_path": str(dest.relative_to(Path(work_dir).resolve()).as_posix()),
                "source_path": str(src),
            }
        )

    return {"staged": staged, "missing": missing}


def _extract_skill_id_from_selector(value: Any) -> str:
    raw_text = str(value or "").strip()
    if not raw_text:
        return ""

    known_skill_ids = _known_user_skill_ids()
    normalized = _normalize_tool_key(raw_text)
    if normalized and "---" in normalized:
        server_name, tool_name = normalized.split("---", 1)
        server_name = server_name.strip()
        tool_name = tool_name.strip()
        if (
            server_name == _SKILL_TOOL_SERVER
            and tool_name
            and tool_name not in _SKILL_RUNTIME_TOOL_NAMES
            and tool_name in known_skill_ids
        ):
            return tool_name

    if raw_text in known_skill_ids:
        return raw_text
    return ""


def _known_user_skill_ids() -> set[str]:
    """Return installed Skill package ids without consulting legacy availability state."""
    try:
        from server.app.core_tool.agent_toolkit.capability_skill.manager import SkillManager

        return {
            str(item.get("skill_id") or "").strip()
            for item in SkillManager().list()
            if str(item.get("skill_id") or "").strip()
        }
    except Exception:
        return set()


def _normalize_skill_binding_map(value: Any) -> dict[str, dict[str, Any]]:
    if not isinstance(value, dict):
        return {}
    out: dict[str, dict[str, Any]] = {}
    for raw_key, raw_value in value.items():
        sid = _extract_skill_id_from_selector(raw_key)
        if not sid:
            continue
        if not isinstance(raw_value, dict):
            continue
        if raw_value.get("enabled") is False:
            continue
        config = raw_value.get("config") if isinstance(raw_value.get("config"), dict) else raw_value
        out[sid] = dict(config if isinstance(config, dict) else {})
    return out


def _collect_skill_ids(context: dict[str, Any]) -> list[str]:
    ids: list[str] = []
    seen: set[str] = set()

    def _add(raw: Any) -> None:
        sid = _extract_skill_id_from_selector(raw)
        if not sid or sid in seen:
            return
        seen.add(sid)
        ids.append(sid)

    for field in ("selected_skill_ids",):
        for sid in _normalize_text_list(context.get(field)):
            _add(sid)

    for sid in _normalize_skill_binding_map(context.get("skill_bindings")).keys():
        _add(sid)
    return ids


def _resolve_skill_paths(context: dict[str, Any], *, work_dir: Optional[str]) -> tuple[list[str], list[str]]:
    del work_dir
    allowed_skill_ids = _collect_skill_ids(context)
    if not allowed_skill_ids:
        return [], []

    resolved_paths: list[str] = []
    resolved_ids: list[str] = []
    seen_path: set[str] = set()
    manager = None
    try:
        from server.app.core_tool.agent_toolkit.capability_skill.manager import SkillManager

        manager = SkillManager()
    except Exception:
        manager = None

    for sid in allowed_skill_ids:
        if manager is None:
            continue
        try:
            item = manager.get(sid)
        except Exception:
            item = None
        if not isinstance(item, dict):
            continue
        skill_path = Path(str(item.get("path") or "").strip()).resolve()
        if not skill_path.exists() or not skill_path.is_dir() or not (skill_path / "SKILL.md").exists():
            continue
        normalized_path = str(skill_path)
        if normalized_path in seen_path:
            continue
        seen_path.add(normalized_path)
        resolved_paths.append(normalized_path)
        resolved_ids.append(sid)

    return resolved_paths, resolved_ids


def _collect_tool_binding_config_map(context: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return _normalize_skill_binding_map(context.get("skill_bindings"))


def _collect_direct_tool_binding_config_map(context: dict[str, Any]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    bindings = context.get("tool_bindings")

    def _merge(tool_key: str, config: Any) -> None:
        normalized_key = _normalize_tool_key(tool_key)
        if not normalized_key:
            return
        if normalized_key not in {"site_scoped_search---run", "paper_search---run"}:
            return
        cfg = config if isinstance(config, dict) else {}
        merged = dict(out.get(normalized_key) or {})
        merged.update(dict(cfg))
        out[normalized_key] = merged

    if isinstance(bindings, list):
        for item in bindings:
            if not isinstance(item, dict):
                continue
            if item.get("enabled") is False:
                continue
            tool_id = item.get("tool_id")
            cfg = item.get("config") if isinstance(item.get("config"), dict) else {}
            _merge(str(tool_id or ""), cfg)
        return out

    if isinstance(bindings, dict):
        for tool_id, value in bindings.items():
            if not isinstance(value, dict):
                continue
            if value.get("enabled") is False:
                continue
            cfg = value.get("config") if isinstance(value.get("config"), dict) else value
            _merge(str(tool_id or ""), cfg)
            _merge(str(value.get("tool_id") or ""), cfg)
    return out


def _load_capability_spec_from_dir(skill_dir: Path) -> Optional[dict[str, Any]]:
    cap_path = skill_dir / "capability.json"
    if cap_path.exists():
        try:
            payload = json.loads(cap_path.read_text(encoding="utf-8"))
            if isinstance(payload, dict):
                return payload
        except Exception:
            pass

    skill_md = skill_dir / "SKILL.md"
    if skill_md.exists():
        return {
            "skill_id": skill_dir.name,
            "name": skill_dir.name,
            "metadata": {},
        }
    return None


def _load_selected_skill_specs(*, skill_ids: Sequence[str], skill_paths: Sequence[str]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    manager = None
    try:
        from server.app.core_tool.agent_toolkit.capability_skill.manager import SkillManager

        manager = SkillManager()
    except Exception:
        manager = None

    for raw_sid in skill_ids:
        sid = str(raw_sid or "").strip()
        if not sid or sid in out:
            continue
        if manager is None:
            continue
        try:
            item = manager.get(sid)
        except Exception:
            item = None
        if isinstance(item, dict) and isinstance(item.get("spec"), dict):
            out[sid] = dict(item["spec"])

    for raw_path in skill_paths:
        skill_path = Path(str(raw_path or "")).resolve()
        if not skill_path.exists() or not skill_path.is_dir():
            continue
        sid = skill_path.name
        if sid in out:
            continue
        spec = _load_capability_spec_from_dir(skill_path)
        if isinstance(spec, dict):
            spec.setdefault("skill_id", sid)
            out[sid] = spec
    return out


def _merge_skill_binding_configs(
    *,
    skill_ids: Sequence[str],
    config_map: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    merged: dict[str, Any] = {}
    for raw_sid in skill_ids:
        sid = str(raw_sid or "").strip()
        if not sid:
            continue
        cfg = config_map.get(sid) if isinstance(config_map, dict) else None
        if isinstance(cfg, dict):
            merged.update(dict(cfg))
    return merged


def _append_optional_prompt_block(base: Any, extra: Any) -> str:
    base_text = str(base or "").strip()
    extra_text = str(extra or "").strip()
    if base_text and extra_text:
        return f"{base_text}\n\n{extra_text}"
    return base_text or extra_text



def _resolve_requested_search_mode(context: Any) -> str:
    if not isinstance(context, dict):
        return ""

    def _normalize_search_mode(raw_value: Any) -> str:
        normalized = str(raw_value or "").strip().lower().replace("-", "_")
        if normalized in {"paper", "paper_search", "paper_download"}:
            return "paper"
        if normalized.startswith("paper_search"):
            return "paper"
        return ""

    search_spec = context.get("search_spec") if isinstance(context.get("search_spec"), dict) else {}
    team_search_spec = context.get("team_search_spec") if isinstance(context.get("team_search_spec"), dict) else {}
    candidates = [
        context.get("search_mode"),
        context.get("searchMode"),
        context.get("search_type"),
        context.get("searchType"),
        search_spec.get("mode"),
        search_spec.get("tool"),
        team_search_spec.get("mode"),
        team_search_spec.get("tool"),
    ]
    raw_mode = str(context.get("mode") or "").strip().lower()
    if raw_mode == "paper":
        candidates.append(raw_mode)

    for raw_value in candidates:
        normalized = _normalize_search_mode(raw_value)
        if normalized:
            return normalized
    return ""


def _append_requested_aspects(query: str, context: Any) -> str:
    if not isinstance(context, dict):
        return query

    raw_aspects = (
        context.get("aspects")
        or context.get("focus_aspects")
        or context.get("search_aspects")
        or context.get("target_aspects")
    )
    aspects = _normalize_text_list(raw_aspects)
    if not aspects:
        return query

    aspect_block = "Focus Aspects:\n" + "\n".join([f"- {item}" for item in aspects[:12]])
    if not str(query or "").strip():
        return aspect_block
    return f"{query}\n\n{aspect_block}".strip()


def _collect_allowed_tool_keys(context: dict[str, Any]) -> list[str]:
    keys: list[str] = []
    seen: set[str] = set()

    def _expand(raw: Any) -> list[str]:
        key = _normalize_tool_key(raw)
        if not key:
            return []

        if key == f"{_SKILL_TOOL_SERVER}---run":
            return []
        if key.startswith(f"{_SKILL_TOOL_SERVER}---"):
            sid = _extract_skill_id_from_selector(key)
            if sid:
                return []

        sid = _extract_skill_id_from_selector(raw)
        if sid:
            return []
        return [key]

    def _add_many(value: Any) -> None:
        for item in _normalize_text_list(value):
            for key in _expand(item):
                if not key or key in seen:
                    continue
                seen.add(key)
                keys.append(key)

    _add_many(context.get("allowed_tool_keys"))

    return keys


_ENABLED_TOOL_KEYS_FILE = Path(DATA_PATH).resolve() / "agent_toolkit" / "enabled_tools.json"


def _normalize_tool_key(value: Any) -> str:
    """Delegate to task_io single-source normalize."""
    try:
        return str(_task_io_normalize_tool_key(value) or "")
    except Exception:
        text = str(value or "").strip()
        if not text:
            return ""
        if "---" in text:
            left, right = text.split("---", 1)
            left, right = left.strip(), right.strip()
            return f"{left}---{right}" if left and right else ""
        return text


def _normalize_tool_key_list(values: Any) -> list[str]:
    """Non-core tool keys only (for enabled_tools.json storage)."""
    out: list[str] = []
    seen: set[str] = set()
    for raw in _normalize_text_list(values):
        if _extract_skill_id_from_selector(raw):
            continue
        key = _normalize_tool_key(raw)
        if key.startswith(f"{_SKILL_TOOL_SERVER}---"):
            continue
        if _is_internal_skill_runtime_tool_key(key):
            continue
        if _is_core_resident_tool_key(key):
            continue
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(key)
    return out


def _get_core_resident_tool_keys() -> list[str]:
    return list(get_core_tool_keys())


def _is_core_resident_tool_key(value: Any) -> bool:
    return bool(is_core_tool_key(value))


def get_enabled_non_core_tool_keys() -> list[str]:
    path = _ENABLED_TOOL_KEYS_FILE
    if not path.exists():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    if not isinstance(payload, dict):
        return []
    return _normalize_tool_key_list(payload.get("enabled_tool_keys"))


def set_enabled_non_core_tool_keys(keys: Any) -> list[str]:
    normalized = _normalize_tool_key_list(keys)
    path = _ENABLED_TOOL_KEYS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "enabled_tool_keys": normalized,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return normalized


def update_enabled_non_core_tool_key(*, tool_key: Any, enabled: bool) -> list[str]:
    key = _normalize_tool_key(tool_key)
    current = get_enabled_non_core_tool_keys()
    if not key:
        return current
    merged = [item for item in current if item != key]
    if bool(enabled):
        merged.append(key)
    return set_enabled_non_core_tool_keys(merged)


def _extract_execution_history(messages: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    history: list[dict[str, Any]] = []
    for index, msg in enumerate(messages, start=1):
        if not isinstance(msg, dict):
            continue
        role = str(msg.get("role") or "")
        if role == "assistant":
            tool_calls = msg.get("tool_calls")
            if isinstance(tool_calls, list) and tool_calls:
                history.append(
                    {
                        "index": index,
                        "action": "tool_call",
                        "tools": [
                            str(call.get("tool_name") or "")
                            for call in tool_calls
                            if isinstance(call, dict)
                        ],
                    }
                )
            continue

        if role == "tool":
            history.append(
                {
                    "index": index,
                    "action": "tool_result",
                    "tool": str(msg.get("name") or ""),
                    "output": _truncate(msg.get("content"), limit=1800),
                }
            )
    return history


def _safe_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )


def _safe_write_jsonl(path: Path, rows: Sequence[Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(row, ensure_ascii=False, default=str) for row in rows]
    path.write_text("\n".join(lines), encoding="utf-8")


def _write_run_log_bundle(
    *,
    task_id: str,
    query: str,
    raw: Dict[str, Any],
    messages: Sequence[dict[str, Any]],
    agent_result: Dict[str, Any],
    execution_history: Sequence[dict[str, Any]],
    result_payload: Dict[str, Any],
    output_payload: Dict[str, Any],
    resolved_work_dir: str,
    task_state_dir: Optional[str],
) -> str:
    safe_task_id = str(task_id or "").strip() or f"task_{uuid.uuid4().hex[:8]}"
    log_dir = Path(resolved_work_dir).resolve() / ".agent_toolkit_logs" / safe_task_id
    state_dir = LLMAgent._resolve_state_dir(
        task_state_dir=task_state_dir,
        work_dir=resolved_work_dir,
    )
    state_file = Path(state_dir) / f"{safe_task_id}.json"

    summary = {
        "task_id": safe_task_id,
        "query": query,
        "status": result_payload.get("status"),
        "work_dir": resolved_work_dir,
        "log_dir": str(log_dir),
        "state_dir": str(state_dir),
        "state_file": str(state_file),
        "tool_action_issues": result_payload.get("tool_action_issues") or [],
        "expected_output_files": result_payload.get("expected_output_files") or [],
        "missing_output_files": result_payload.get("missing_output_files") or [],
        "allowed_tool_keys": result_payload.get("allowed_tool_keys") or [],
        "execution_history_count": len(list(execution_history)),
        "message_count": len(list(messages)),
    }

    _safe_write_json(log_dir / "summary.json", summary)
    _safe_write_json(log_dir / "raw.json", raw)
    _safe_write_json(log_dir / "agent_result.json", agent_result)
    _safe_write_json(log_dir / "result_payload.json", result_payload)
    _safe_write_json(log_dir / "output_payload.json", output_payload)
    _safe_write_json(log_dir / "execution_history.json", list(execution_history))
    _safe_write_json(log_dir / "messages.json", list(messages))
    _safe_write_jsonl(
        log_dir / "messages.jsonl",
        [
            {
                "index": index,
                **(item if isinstance(item, dict) else {"value": item}),
            }
            for index, item in enumerate(messages, start=1)
        ],
    )
    return str(log_dir)


class ProjectChatLLMAdapter:
    """
    Adapter that routes LLM calls through project `chat_llm` functions.

    It emulates tool-calling by asking the model to output strict JSON:
    {
      "content": "...",
      "tool_calls": [{"tool_name":"...", "arguments": {...}}]
    }
    """

    def __init__(self, *, flag: Optional[int] = None, api_key: str = "", base_url: str = "", model_name: str = "") -> None:
        self.flag = int(_agent_toolkit_chat_flag() if flag is None else flag)
        self.api_key = str(api_key or "").strip()
        self.base_url = str(base_url or "").strip()
        self.model_name = str(model_name or "").strip()

    @staticmethod
    def _message_dict(msg: Any) -> dict[str, Any]:
        if isinstance(msg, dict):
            return dict(msg)
        return {
            "role": str(getattr(msg, "role", "user") or "user"),
            "content": _to_text(getattr(msg, "content", "")),
            "tool_calls": getattr(msg, "tool_calls", []) or [],
            "name": getattr(msg, "name", None),
            "tool_call_id": getattr(msg, "tool_call_id", None),
        }

    @staticmethod
    def _format_conversation(messages: Sequence[Any]) -> str:
        lines: list[str] = []
        raw_messages = list(messages or [])
        if len(raw_messages) > 16:
            selected_indices: list[int] = []
            if raw_messages:
                first_role = str(ProjectChatLLMAdapter._message_dict(raw_messages[0]).get("role") or "")
                if first_role == "system":
                    selected_indices.append(0)
            first_user_index = -1
            for index, item in enumerate(raw_messages):
                role = str(ProjectChatLLMAdapter._message_dict(item).get("role") or "")
                if role == "user":
                    first_user_index = index
                    break
            if first_user_index >= 0 and first_user_index not in selected_indices:
                selected_indices.append(first_user_index)
            tail_budget = max(1, 16 - len(selected_indices))
            tail_indices = list(range(max(0, len(raw_messages) - tail_budget), len(raw_messages)))
            for index in tail_indices:
                if index not in selected_indices:
                    selected_indices.append(index)
            selected_indices.sort()
            selected_messages = [raw_messages[index] for index in selected_indices]
        else:
            selected_messages = raw_messages

        for item in selected_messages:
            msg = ProjectChatLLMAdapter._message_dict(item)
            role = str(msg.get("role") or "user")
            if role == "assistant" and isinstance(msg.get("tool_calls"), list) and msg.get("tool_calls"):
                calls = msg.get("tool_calls") or []
                names = []
                for call in calls:
                    if isinstance(call, dict):
                        names.append(str(call.get("tool_name") or call.get("name") or ""))
                lines.append(f"[assistant.tool_calls] {', '.join([n for n in names if n])}")
                continue
            if role == "tool":
                tool_name = str(msg.get("name") or "")
                lines.append(f"[tool:{tool_name}] {_truncate(msg.get('content'), limit=1200)}")
                continue
            lines.append(f"[{role}] {_truncate(msg.get('content'), limit=3000)}")
        return "\n".join(lines).strip()

    @staticmethod
    def _format_tools(tools: Optional[Sequence[dict[str, Any]]]) -> tuple[str, set[str]]:
        tool_lines: list[str] = []
        allowed: set[str] = set()
        for tool in list(tools or []):
            if not isinstance(tool, dict):
                continue
            name = str(tool.get("tool_name") or "").strip()
            if not name:
                continue
            allowed.add(name)
            desc = _truncate(str(tool.get("description") or "").strip(), limit=260)
            params = tool.get("parameters")
            params_text = _truncate(_safe_json_dumps(params), limit=360)
            tool_lines.append(f"- {name}: {desc} | params={params_text}")
        return ("\n".join(tool_lines).strip() or "- (none)"), allowed

    @staticmethod
    def _infer_tool_status(content: Any) -> tuple[str, str]:
        text = str(content or "").strip()
        if not text:
            return "unknown", "empty output"

        parsed = _extract_json_object(text)
        if isinstance(parsed, dict):
            if isinstance(parsed.get("success"), bool):
                return ("success" if bool(parsed.get("success")) else "failed"), "from success field"

            status_text = str(parsed.get("status") or "").strip().lower()
            if status_text in {"completed", "success", "ok", "done"}:
                return "success", f"status={status_text}"
            if status_text in {"failed", "error", "timeout"}:
                return "failed", f"status={status_text}"

            if "exit_code" in parsed:
                try:
                    code = int(parsed.get("exit_code"))
                    return ("success" if code == 0 else "failed"), f"exit_code={code}"
                except Exception:
                    pass

        lowered = text.lower()
        if "skipped repeated tool call" in lowered:
            return "failed", "blocked as repeated call"
        if any(token in lowered for token in (" error", " failed", "exception", "traceback", " not found")):
            return "failed", "contains error markers"
        if any(token in text for token in ("失败", "错误", "异常")):
            return "failed", "contains failure markers"
        if any(token in lowered for token in ("success", "completed", "done")):
            return "success", "contains success markers"
        if any(token in text for token in ("完成", "成功")):
            return "success", "contains success markers"
        return "unknown", "unclassified output"

    @classmethod
    def _last_tool_state(cls, messages: Sequence[Any]) -> str:
        for item in reversed(list(messages or [])):
            msg = cls._message_dict(item)
            if str(msg.get("role") or "") != "tool":
                continue
            tool_name = str(msg.get("name") or "").strip() or "(unknown)"
            status, reason = cls._infer_tool_status(msg.get("content"))
            return f"tool={tool_name}, status={status}, reason={reason}"
        return "none"

    @staticmethod
    def _recover_tool_name(raw_name: str, allowed_tools: set[str]) -> str:
        name = str(raw_name or "").strip()
        if not name:
            return ""
        if not allowed_tools or name in allowed_tools:
            return name

        candidates = re.findall(r"[a-zA-Z0-9_\-*]+---[a-zA-Z0-9_\-*]+", name)
        for item in reversed(candidates):
            if item in allowed_tools:
                return item

        for key in allowed_tools:
            if name.endswith(key):
                return key
        return name

    @staticmethod
    def _normalize_tool_calls(parsed: dict[str, Any], allowed_tools: set[str]) -> list[dict[str, Any]]:
        raw_calls = parsed.get("tool_calls")
        if not isinstance(raw_calls, list):
            raw_calls = []
        if not raw_calls and isinstance(parsed.get("tool"), str):
            raw_calls = [
                {
                    "tool_name": parsed.get("tool"),
                    "arguments": parsed.get("arguments") or parsed.get("params") or {},
                }
            ]

        out: list[dict[str, Any]] = []
        for index, item in enumerate(raw_calls):
            if not isinstance(item, dict):
                continue
            tool_name = str(
                item.get("tool_name")
                or item.get("name")
                or item.get("tool")
                or ""
            ).strip()
            tool_name = ProjectChatLLMAdapter._recover_tool_name(tool_name, allowed_tools)
            if not tool_name:
                continue
            if allowed_tools and tool_name not in allowed_tools:
                continue
            arguments = item.get("arguments")
            if arguments is None:
                arguments = item.get("params", {})
            if isinstance(arguments, str):
                arg_text = arguments.strip() or "{}"
            else:
                arg_text = _safe_json_dumps(arguments if isinstance(arguments, dict) else {})
            out.append(
                {
                    "id": str(item.get("id") or str(uuid.uuid4())[:8]),
                    "index": int(item.get("index", index) or index),
                    "type": "function",
                    "tool_name": tool_name,
                    "arguments": arg_text,
                }
            )
        return out

    def generate(self, messages: Any, tools: Optional[list[dict[str, Any]]] = None) -> dict[str, Any]:
        if not callable(Chat_llm):
            return ProjectOpenAILLMAdapter().generate(messages=messages, tools=tools)

        message_list = list(messages or [])
        conversation = self._format_conversation(message_list)
        tools_text, allowed_tools = self._format_tools(tools)
        last_tool_state = self._last_tool_state(message_list)
        prompt = (
            "你是工具调用规划器。只输出一个 JSON 对象，不要输出 markdown。\n"
            "JSON 格式：\n"
            "{\n"
            '  "content": "assistant message",\n'
            '  "tool_calls": [\n'
            '    {"tool_name":"exact_tool_name", "arguments":{"k":"v"}}\n'
            "  ]\n"
            "}\n"
            "规则：\n"
            "1) 只能使用提供的精确 tool_name；arguments 必须是 JSON object。\n"
            "2) 只按当前可用工具工作，不要设想或寻找未提供的生成器、下载器、浏览器或技能工具。\n"
            "3) 本地文件定位、读取、复制、整理和校验优先使用 file_system 工具。\n"
            "4) shell---execute_single 只用于必要的系统命令、项目 CLI 和验收命令；不要用它启动其他智能体 CLI，也不要用安装依赖的方式接管专业任务。\n"
            "5) 文件读取分级：文本/代码/行号定位用 read_file；PDF、Office、图片或乱码/空内容用 extract_file_text。\n"
            "6) 根据上一条工具结果决定下一步；失败时调整参数或改用更合适的工具，不要机械重复同一调用。\n"
            "7) content 只写简短说明；不要在 content、tool_name 或 arguments 里伪造工具调用。\n"
            "8) 如果任务要求的文件、交付物或修改点还没完成，不要返回空的 tool_calls。\n"
            "9) 只有当请求已经满足、所需文件已写出且无需继续工具动作时，才返回空的 tool_calls。\n"
            "10) 调用 file_system---write_file 时，arguments.content 必须是完整最终内容；局部修改优先 replace_text、replace_file_lines 或 append_file。\n"
            "11) 如果任务给了固定的文件范围、目标路径或来源路径要求，优先在这些范围内定位、读取和写入。\n"
      
            f"上一条工具状态: {last_tool_state}\n\n"
            f"可用工具：\n{tools_text}\n"
        )
        raw = Chat_llm(
            message=conversation,
            prompt=prompt,
            flag=self.flag,
            api_key=self.api_key or None,
            base_url=self.base_url or None,
            model_name=self.model_name or None,
        )
        parsed = _extract_json_object(str(raw or ""))
        if not isinstance(parsed, dict):
            # Fallback: one more non-extract call, then treat as plain assistant text.
            raw_text = (
                Chat_llm_raw(
                    message=conversation,
                    prompt=prompt,
                    flag=self.flag,
                    api_key=self.api_key or None,
                    base_url=self.base_url or None,
                    model_name=self.model_name or None,
                )
                if callable(Chat_llm_raw)
                else str(raw or "")
            )
            parsed = _extract_json_object(str(raw_text or "")) or {}
            if not parsed:
                return {
                    "role": "assistant",
                    "content": str(raw_text or raw or ""),
                    "tool_calls": [],
                    "completion_tokens": 0,
                    "prompt_tokens": 0,
                }

        content = str(
            parsed.get("content")
            or parsed.get("answer")
            or parsed.get("final_answer")
            or ""
        )
        tool_calls = self._normalize_tool_calls(parsed, allowed_tools=allowed_tools)
        return {
            "role": "assistant",
            "content": content,
            "tool_calls": tool_calls,
            "completion_tokens": 0,
            "prompt_tokens": 0,
        }


class ProjectOpenAILLMAdapter:
    """
    OpenAI-compatible adapter for LLMAgent.
    Converts toolkit message/tool schema into chat.completions format.
    """

    def __init__(
        self,
        *,
        model_name: Optional[str] = None,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
    ) -> None:
        self.model_name = (
            model_name
            or _agent_toolkit_model_name()
        )
        self.base_url = (
            base_url
            or _agent_toolkit_base_url()
        )
        self.api_key = (
            api_key
            or _agent_toolkit_api_key()
        )
        self._client = None
        if self.api_key:
            try:
                from openai import OpenAI

                self._client = OpenAI(base_url=self.base_url, api_key=self.api_key)
            except Exception as exc:
                logger.warning(
                    "agent_toolkit LLM client init failed: provider=%s model=%s detail=%s",
                    self.base_url,
                    self.model_name,
                    format_llm_exception(exc),
                )
                self._client = None

    def is_available(self) -> bool:
        return self._client is not None

    def tool_mode_llm(self) -> "ProjectOpenAILLMAdapter":
        return self

    @staticmethod
    def _attach_reasoning_content(payload: dict[str, Any], *, role: str, reasoning: Any) -> None:
        """Echo DeepSeek thinking-mode CoT when present (required on tool-call turns)."""
        if role != "assistant":
            return
        text = str(reasoning or "").strip()
        if text:
            payload["reasoning_content"] = text

    @staticmethod
    def _format_message(msg: Any) -> dict[str, Any]:
        if isinstance(msg, dict):
            role = str(msg.get("role") or "user")
            content = _to_text(msg.get("content"))
            payload: dict[str, Any] = {"role": role, "content": content}
            if role == "assistant":
                tool_calls = msg.get("tool_calls")
                if isinstance(tool_calls, list) and tool_calls:
                    payload["tool_calls"] = [
                        {
                            "id": str(call.get("id") or ""),
                            "type": "function",
                            "function": {
                                "name": str(call.get("tool_name") or ""),
                                "arguments": str(call.get("arguments") or "{}"),
                            },
                        }
                        for call in tool_calls
                        if isinstance(call, dict)
                    ]
                ProjectOpenAILLMAdapter._attach_reasoning_content(
                    payload,
                    role=role,
                    reasoning=msg.get("reasoning_content"),
                )
            if role == "tool":
                if msg.get("tool_call_id"):
                    payload["tool_call_id"] = str(msg.get("tool_call_id"))
                if msg.get("name"):
                    payload["name"] = str(msg.get("name"))
            return payload

        role = str(getattr(msg, "role", "user"))
        content = _to_text(getattr(msg, "content", ""))
        payload = {"role": role, "content": content}
        tool_calls = getattr(msg, "tool_calls", None)
        if role == "assistant" and isinstance(tool_calls, list) and tool_calls:
            payload["tool_calls"] = [
                {
                    "id": str(call.get("id") or ""),
                    "type": "function",
                    "function": {
                        "name": str(call.get("tool_name") or ""),
                        "arguments": str(call.get("arguments") or "{}"),
                    },
                }
                for call in tool_calls
                if isinstance(call, dict)
            ]
        if role == "assistant":
            ProjectOpenAILLMAdapter._attach_reasoning_content(
                payload,
                role=role,
                reasoning=getattr(msg, "reasoning_content", None),
            )
        if role == "tool":
            tool_call_id = getattr(msg, "tool_call_id", None)
            name = getattr(msg, "name", None)
            if tool_call_id:
                payload["tool_call_id"] = str(tool_call_id)
            if name:
                payload["name"] = str(name)
        return payload

    @staticmethod
    def _format_tools(tools: Any) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for tool in list(tools or []):
            if not isinstance(tool, dict):
                continue
            name = str(tool.get("tool_name") or "").strip()
            if not name:
                continue
            out.append(
                {
                    "type": "function",
                    "function": {
                        "name": name,
                        "description": str(tool.get("description") or ""),
                        "parameters": dict(tool.get("parameters") or {}),
                    },
                }
            )
        return out

    def generate(self, messages: Any, tools: Optional[list[dict[str, Any]]] = None) -> dict[str, Any]:
        if self._client is None:
            return {
                "role": "assistant",
                "content": "LLM API key is not configured.",
                "tool_calls": [],
            }

        formatted_messages = [self._format_message(m) for m in list(messages or [])]
        payload: dict[str, Any] = {
            "model": self.model_name,
            "messages": formatted_messages,
        }
        thinking_extra = _openai_compat_thinking_extra(self.model_name)
        if thinking_extra.get("extra_body"):
            payload["extra_body"] = dict(thinking_extra["extra_body"])
        formatted_tools = self._format_tools(tools)
        allowed_tool_names = {
            str(item.get("function", {}).get("name") or "").strip()
            for item in formatted_tools
            if isinstance(item, dict)
        }
        allowed_tool_names = {name for name in allowed_tool_names if name}
        if formatted_tools:
            payload["tools"] = formatted_tools
            payload["tool_choice"] = "auto"

        completion = run_llm_request(
            lambda: self._client.chat.completions.create(
                **payload,
                timeout=_agent_toolkit_timeout_seconds(),
            ),
            scope="agent_toolkit.openai.generate",
            provider=self.base_url,
            model=self.model_name,
            attempts=_agent_toolkit_retry_attempts(),
            delay_seconds=_agent_toolkit_retry_delay_seconds(),
        )
        choice = completion.choices[0]
        message = choice.message
        tool_calls: list[dict[str, Any]] = []
        if message.tool_calls:
            for idx, call in enumerate(message.tool_calls):
                raw_tool_name = str(call.function.name if call.function else "")
                tool_name = ProjectChatLLMAdapter._recover_tool_name(raw_tool_name, allowed_tool_names)
                if allowed_tool_names and tool_name not in allowed_tool_names:
                    continue
                tool_calls.append(
                    {
                        "id": str(call.id or ""),
                        "index": idx,
                        "type": "function",
                        "tool_name": tool_name,
                        "arguments": str(call.function.arguments if call.function else "{}"),
                    }
                )
        usage = completion.usage
        result: dict[str, Any] = {
            "role": str(message.role or "assistant"),
            "content": str(message.content or ""),
            "tool_calls": tool_calls,
            "completion_tokens": int(getattr(usage, "completion_tokens", 0) or 0),
            "prompt_tokens": int(getattr(usage, "prompt_tokens", 0) or 0),
        }
        reasoning = getattr(message, "reasoning_content", None)
        if reasoning:
            result["reasoning_content"] = str(reasoning)
        return result
class ProjectPreferredLLMAdapter:
    """
    Prefer native OpenAI function-calling for tool mode, with Chat_llm fallback.
    """

    def __init__(
        self,
        *,
        primary: Optional[Any] = None,
        fallback: Optional[Any] = None,
        api_key: str = "",
        base_url: str = "",
        model_name: str = "",
    ) -> None:
        ak = str(api_key or "").strip()
        bu = str(base_url or "").strip()
        mn = str(model_name or "").strip()
        self.primary = primary or ProjectOpenAILLMAdapter(api_key=ak or None, base_url=bu or None, model_name=mn or None)
        self.fallback = fallback or ProjectChatLLMAdapter(api_key=ak, base_url=bu, model_name=mn)

    def tool_mode_llm(self) -> "ProjectPreferredLLMAdapter":
        primary = self.primary
        fallback = self.fallback
        primary_factory = getattr(primary, "tool_mode_llm", None)
        fallback_factory = getattr(fallback, "tool_mode_llm", None)
        if callable(primary_factory):
            try:
                primary = primary_factory()
            except Exception:
                primary = self.primary
        if callable(fallback_factory):
            try:
                fallback = fallback_factory()
            except Exception:
                fallback = self.fallback
        return ProjectPreferredLLMAdapter(primary=primary, fallback=fallback)

    @staticmethod
    def _is_unconfigured_response(payload: Any) -> bool:
        if not isinstance(payload, dict):
            return False
        content = str(payload.get("content") or "").strip().lower()
        return content == "llm api key is not configured."

    def generate(self, messages: Any, tools: Optional[list[dict[str, Any]]] = None) -> dict[str, Any]:
        primary_available = True
        check_available = getattr(self.primary, "is_available", None)
        if callable(check_available):
            try:
                primary_available = bool(check_available())
            except Exception:
                primary_available = True

        if primary_available:
            try:
                primary_result = self.primary.generate(messages=messages, tools=tools)
                if not self._is_unconfigured_response(primary_result):
                    return primary_result
            except Exception as exc:
                logger.warning(
                    "agent_toolkit primary LLM failed; falling back: detail=%s",
                    format_llm_exception(exc),
                )

        return self.fallback.generate(messages=messages, tools=tools)


def _write_session_log(
    *,
    ctx: Dict[str, Any],
    query: str,
    status: str,
    message: str,
    agent_result: Dict[str, Any],
) -> None:
    """Write toolkit.local thread + messages for the multi-agent frontend panel.

    Aligns with ConversationAgentStore pattern so the frontend's
    list_scheduled_agents() discovers toolkit.local alongside cli.codex etc.
    """
    conversation_id = str(ctx.get("conversation_id") or "").strip()
    if not conversation_id or bool(ctx.get("suppress_agent_thread_log")):
        return
    try:
        agent_slot = "toolkit.local"
        conversation_agent_store.get_or_create_thread(
            conversation_id=conversation_id,
            agent_slot_id=agent_slot,
            kind="toolkit",
            provider_name="toolkit",
            display_name="本地工具执行",
        )
        task_id = str(ctx.get("task_id") or "").strip()
        conversation_agent_store.append_message(
            conversation_id=conversation_id,
            agent_slot_id=agent_slot,
            role="user",
            text=str(query or "").strip(),
            turn_id=task_id,
            source="agent_toolkit",
        )
        final_text = str(message or "").strip()
        conversation_agent_store.append_message(
            conversation_id=conversation_id,
            agent_slot_id=agent_slot,
            role="assistant",
            text=final_text or status,
            turn_id=task_id,
            source="agent_toolkit",
            metadata={
                "status": status,
                "round": agent_result.get("round"),
                "tool_calls": agent_result.get("tool_calls"),
            },
        )
    except Exception:
        logger.exception("Failed to write agent_toolkit session log")


def run_task_sync(
    task: str,
    *,
    task_input: Optional[Dict[str, Any]] = None,
    context: Optional[Dict[str, Any]] = None,
    data_manager: Optional["DataManager"] = None,
    llm: Optional[Any] = None,
) -> Dict[str, Any]:
    """
    Project integration entrypoint:
    - Entry gate normalizes TaskIn + package + core tools + workspace paths
    - Execute LLMAgent main loop with query-first context strategy
    - Consume DataBlocks according to TaskContext.consumption_mode; scheduler
      execution uses materialized files rather than duplicating full text
    - Optionally write result back into DataManager as a new DataBlock
    """
    from server.app.core_tool.agent_toolkit.entry_gate import gate_toolkit_invocation

    gated = gate_toolkit_invocation(
        task=task,
        task_input=task_input,
        context=context,
        data_manager=data_manager,
    )
    packet = gated["packet"]
    ctx = dict(gated.get("ctx") or {})
    query = str(packet.query or task or ctx.get("query") or "").strip()
    context_text = render_context_items(
        packet.context.items,
        file_names=packet.context.file_names,
        max_chars=6000,
        include_content=str(packet.context.consumption_mode or "") != "material",
    )
    query = _normalize_toolkit_query(
        query,
        goal=packet.goal,
        context_text=context_text,
    )
    query = _append_requested_aspects(query, ctx)
    if not query:
        return {
            "success": False,
            "message": "Missing task/query for agent_toolkit.",
            "steps": [],
            "source": "agent_toolkit",
            "result": {},
        }
    resolved_work_dir = _resolve_work_dir(ctx)
    file_names = _normalize_file_name_list(ctx.get("file_names"))
    staged_external_files = _stage_external_read_files(
        file_names,
        work_dir=resolved_work_dir,
    ) if file_names else {"staged": [], "missing": []}
    staged_items = staged_external_files.get("staged") if isinstance(staged_external_files, dict) else []

    llm_adapter = llm or ctx.get("llm") or ProjectPreferredLLMAdapter()
    allowed_tool_keys = list(get_core_tool_keys())
    enable_file_tools = True
    file_system_fixed_paths: List[str] = []
    raw_fixed_paths = ctx.get("file_system_fixed_paths")
    if isinstance(raw_fixed_paths, list):
        file_system_fixed_paths = [str(item).strip() for item in raw_fixed_paths if str(item).strip()]
    elif str(ctx.get("mode") or "").strip().lower() == "team_workflow":
        seen_team_paths: set[str] = set()

        def _append_team_path(raw: Any) -> None:
            path = str(raw or "").strip().replace("\\", "/")
            if not path:
                return
            lowered = path.lower()
            if lowered in seen_team_paths:
                return
            seen_team_paths.add(lowered)
            file_system_fixed_paths.append(path)

        _append_team_path(ctx.get("expected_output_file"))
        for item in (ctx.get("upstream_files") or []):
            _append_team_path(item)
    file_system_read_paths: List[str] = []
    raw_read_paths = ctx.get("file_system_read_paths")
    if isinstance(raw_read_paths, list):
        file_system_read_paths = [str(item).strip() for item in raw_read_paths if str(item).strip()]
    file_system_write_paths: List[str] = []
    raw_write_paths = ctx.get("file_system_write_paths")
    if isinstance(raw_write_paths, list):
        file_system_write_paths = [str(item).strip() for item in raw_write_paths if str(item).strip()]
    if not file_system_read_paths:
        file_system_read_paths = list(file_system_fixed_paths)
    if not file_system_write_paths:
        file_system_write_paths = list(file_system_fixed_paths)
    file_system_normalize_workspace_prefix = bool(
        ctx.get("file_system_normalize_workspace_prefix", False)
        or str(ctx.get("mode") or "").strip().lower() == "team_workflow"
    )
    if isinstance(staged_items, list) and staged_items and enable_file_tools:
        query += (
            "\n\n可读取外部文件（已映射到当前工作目录）:\n"
            + "\n".join([f"- {str(item.get('staged_path') or '')}" for item in staged_items if str(item.get("staged_path") or "").strip()])
            + "\n请使用 file_system---read_file 按路径读取这些文件。"
        )
    query = _append_agent_execution_hints(
        query,
        enable_file_tools=enable_file_tools,
        file_system_fixed_paths=file_system_fixed_paths,
        file_system_read_paths=file_system_read_paths,
        file_system_write_paths=file_system_write_paths,
    )
    _caller_system_prompt = ctx.get("system_prompt")
    if _caller_system_prompt:
        resolved_system_prompt = str(_caller_system_prompt)
    else:
        from server.app.core_tool.agent_toolkit.agent.prompts import (
            SystemPromptBuilder,
            SystemPromptSection,
            BASE_SYSTEM_PROMPT,
            GENERAL_RULES,
            build_environment_section,
        )
        builder = SystemPromptBuilder()
        builder.add_section(SystemPromptSection("base", BASE_SYSTEM_PROMPT, priority=0))
        builder.add_section(SystemPromptSection("general", GENERAL_RULES, priority=1))
        env_section = build_environment_section(
            work_dir=str(resolved_work_dir or ""),
            model_name=str(getattr(llm_adapter, "model_name", "") or ""),
        )
        builder.add_section(SystemPromptSection("env", env_section, priority=99))
        resolved_system_prompt = builder.build()

    try:
        agent = LLMAgent(
            llm=llm_adapter,
            work_dir=resolved_work_dir,
            max_chat_round=int(ctx.get("max_chat_round", 20) or 20),
            system_prompt=resolved_system_prompt or None,
            allowed_tool_keys=allowed_tool_keys,
            file_system_fixed_paths=file_system_fixed_paths,
            file_system_read_paths=file_system_read_paths,
            file_system_write_paths=file_system_write_paths,
            file_system_normalize_workspace_prefix=file_system_normalize_workspace_prefix,
            task_state_dir=ctx.get("task_state_dir"),
            enable_tool_guard=bool(ctx.get("enable_tool_guard", True)),
            tool_guard_max_retry_rounds=int(ctx.get("tool_guard_max_retry_rounds", 2) or 2),
            agent_id=str(ctx.get("agent_id") or "").strip(),
            agent_name=str(ctx.get("agent_name") or "").strip(),
            conversation_id=str(ctx.get("conversation_id") or "").strip(),
            runtime_context=ctx,
        )
        raw = _run_coroutine_sync(
            lambda: agent.run_loop(
                query=query,
                task_id=ctx.get("task_id"),
                resume=bool(ctx.get("resume", False)),
                rollback_to=ctx.get("rollback_to"),
                include_messages=True,
            )
        )
    except Exception as exc:
        return {
            "success": False,
            "message": f"agent_toolkit run failed: {exc}",
            "steps": [],
            "source": "agent_toolkit",
            "result": {"error": str(exc)},
        }

    status = str(raw.get("status") or "")
    agent_result = raw.get("result") if isinstance(raw.get("result"), dict) else {}
    messages = raw.get("messages") if isinstance(raw.get("messages"), list) else []
    execution_history = _extract_execution_history(messages)

    final_assistant = str(agent_result.get("final_assistant") or "").strip()
    if not final_assistant:
        for msg in reversed(messages):
            if isinstance(msg, dict) and msg.get("role") == "assistant":
                candidate = str(msg.get("content") or "").strip()
                if candidate:
                    final_assistant = candidate
                    break

    expected_output_files = [
        str(item).strip()
        for item in list(
            agent_result.get("expected_output_files")
            or LLMAgent._extract_expected_output_files(query)
            or []
        )
        if str(item).strip()
    ]
    unresolved_output_files = [
        str(item).strip()
        for item in list(agent_result.get("missing_output_files") or [])
        if str(item).strip()
    ]
    pending_edit_steps = [
        item
        for item in list(agent_result.get("pending_edit_steps") or [])
        if isinstance(item, dict)
    ]
    source_path_issues = [
        str(item).strip()
        for item in list(agent_result.get("source_path_issues") or [])
        if str(item).strip()
    ]
    tool_action_issues = [
        str(item).strip()
        for item in list(agent_result.get("tool_action_issues") or [])
        if str(item).strip()
    ]
    success = (
        status == "completed"
        and not unresolved_output_files
        and not pending_edit_steps
        and not source_path_issues
        and not tool_action_issues
    )
    if success:
        message = "任务完成" if _looks_like_low_signal_assistant_text(final_assistant) else (final_assistant or "任务完成")
    elif unresolved_output_files:
        missing_text = ", ".join([f"`{item}`" for item in unresolved_output_files])
        if _looks_like_low_signal_assistant_text(final_assistant):
            message = f"任务提前结束，输出未完成: {missing_text}"
        else:
            message = f"{final_assistant}\n\n[输出未完成] {missing_text}"
    elif pending_edit_steps:
        pending_text = ", ".join(
            [
                str(item.get("label") or "").strip()
                for item in pending_edit_steps
                if str(item.get("label") or "").strip()
            ]
        ) or "存在未完成编辑步骤"
        if _looks_like_low_signal_assistant_text(final_assistant):
            message = f"任务提前结束，仍有未完成编辑步骤: {pending_text}"
        else:
            message = f"{final_assistant}\n\n[未完成编辑步骤] {pending_text}"
    elif source_path_issues:
        issue_text = "；".join(source_path_issues[:3])
        if _looks_like_low_signal_assistant_text(final_assistant):
            message = f"任务提前结束，交付文件仍有来源路径问题: {issue_text}"
        else:
            message = f"{final_assistant}\n\n[来源路径问题] {issue_text}"
    elif tool_action_issues:
        issue_text = "；".join(tool_action_issues[:3])
        if _looks_like_low_signal_assistant_text(final_assistant):
            message = f"任务提前结束，必要工具动作未执行: {issue_text}"
        else:
            message = f"{final_assistant}\n\n[工具动作缺失] {issue_text}"
    else:
        message = final_assistant or "任务执行失败"

    output_payload = {
        "query": query,
        "final_assistant": final_assistant,
        "status": status,
        "runtime": raw.get("runtime", {}),
        "tool_calls": agent_result.get("tool_calls", []),
        "execution_history": execution_history,
        "tool_action_issues": tool_action_issues,
        "work_dir": resolved_work_dir,
        "file_names": file_names,
        "staged_external_files": staged_external_files,
        "allowed_tool_keys": allowed_tool_keys,
        "file_system_fixed_paths": file_system_fixed_paths,
        "file_system_read_paths": file_system_read_paths,
        "file_system_write_paths": file_system_write_paths,
        "file_system_normalize_workspace_prefix": file_system_normalize_workspace_prefix,
    }

    result_payload: Dict[str, Any] = {
        "task_id": raw.get("task_id"),
        "status": status,
        "runtime": raw.get("runtime", {}),
        "result": agent_result,
        "expected_output_files": expected_output_files,
        "missing_output_files": unresolved_output_files,
        "pending_edit_steps": pending_edit_steps,
        "source_path_issues": source_path_issues,
        "tool_action_issues": tool_action_issues,
        "work_dir": resolved_work_dir,
        "execution_history": execution_history,
        "file_names": file_names,
        "staged_external_files": staged_external_files,
        "allowed_tool_keys": allowed_tool_keys,
        "file_system_fixed_paths": file_system_fixed_paths,
        "file_system_read_paths": file_system_read_paths,
        "file_system_write_paths": file_system_write_paths,
        "file_system_normalize_workspace_prefix": file_system_normalize_workspace_prefix,
    }
    debug_log_dir = ""
    try:
        debug_log_dir = _write_run_log_bundle(
            task_id=str(raw.get("task_id") or ""),
            query=query,
            raw=raw,
            messages=messages,
            agent_result=agent_result,
            execution_history=execution_history,
            result_payload=result_payload,
            output_payload=output_payload,
            resolved_work_dir=resolved_work_dir,
            task_state_dir=ctx.get("task_state_dir"),
        )
    except Exception:
        logger.exception("Failed to write agent_toolkit run log bundle")
    if debug_log_dir:
        output_payload["debug_log_dir"] = debug_log_dir
        result_payload["debug_log_dir"] = debug_log_dir

    # ---- S5: Write session log for multi-agent panel ----
    _write_session_log(
        ctx=ctx,
        query=query,
        status=status,
        message=message,
        agent_result=agent_result,
    )

    consumption_mode = str(packet.context.consumption_mode or "none").strip().lower()
    consumed_block_ids = (
        _read_material_block_usage(
            str(ctx.get("context_usage_path") or ""),
            available_block_ids=list(packet.context.source_block_ids),
        )
        if consumption_mode == "material"
        else list(packet.context.source_block_ids)
        if consumption_mode in {"summary", "full"}
        else []
    )
    task_out = TaskOut(
        success=success,
        summary=message,
        output_text=message,
        source="agent_toolkit",
        steps=execution_history,
        artifacts=TaskArtifacts(
            file_names=expected_output_files,
            structured_data=result_payload,
            block_payloads=[
                BlockArtifact(
                    data=output_payload,
                    data_type="agent_toolkit",
                    source="agent_toolkit",
                    metadata={
                        "task_id": raw.get("task_id"),
                        "debug_log_dir": debug_log_dir,
                        "allowed_tool_keys": allowed_tool_keys,
                    },
                )
            ],
        ),
        lineage=TaskLineage(
            input_block_ids=list(packet.context.source_block_ids),
            consumed_block_ids=consumed_block_ids,
            derived_from_block_ids=consumed_block_ids if success else [],
        ),
        meta={"route": packet.route or "scheduler_toolkit"},
    )
    task_out = record_task_out(task_out, data_manager=data_manager)
    return task_out_to_response(task_out)


def _read_material_block_usage(path: str, *, available_block_ids: Sequence[int]) -> list[int]:
    """Read the durable block receipt without accepting foreign block IDs."""
    if not path:
        return []
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return []
    allowed = {int(item) for item in available_block_ids}
    consumed: list[int] = []
    for item in list(raw.get("consumed_block_ids") or []):
        try:
            block_id = int(item)
        except (TypeError, ValueError):
            continue
        if block_id in allowed and block_id not in consumed:
            consumed.append(block_id)
    return consumed


def _tool_type_from_server(server_name: str) -> str:
    server = str(server_name or "").strip()
    if server in {
        "cli",
        "shell",
        "file_system",
        "chart_generator",
        "image_generator",
        "video_generator",
    }:
        return "local"
    return "local"


def _split_tool_key(tool_key: str) -> tuple[str, str]:
    text = str(tool_key or "")
    if "---" not in text:
        return text, ""
    left, right = text.split("---", 1)
    return left, right


def _safe_parameters(value: Any) -> Dict[str, Any]:
    if isinstance(value, dict):
        return value
    return {}


async def list_tool_catalog(context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    ctx = dict(context or {})
    from server.app.core_tool.agent_toolkit.tools.tool_manager import ToolManager
    catalog_work_dir = _resolve_work_dir(ctx)

    records: dict[str, Dict[str, Any]] = {}
    manager: Optional[ToolManager] = None
    local_collect_errors: list[str] = []
    for _ in range(1):
        try:
            manager = ToolManager(
                work_dir=catalog_work_dir,
                allowed_tool_keys=get_core_tool_keys(),
            )
            await manager.connect()
            local_tools = await manager.get_tools()
            for tool in local_tools:
                tool_key = str(tool.get("tool_name") or "").strip()
                if not tool_key:
                    continue
                server_name, plain_name = _split_tool_key(tool_key)
                record = {
                    "key": tool_key,
                    "server_name": server_name,
                    "tool_name": plain_name or tool_key,
                    "title": f"{server_name} / {plain_name}" if plain_name else tool_key,
                    "type": _tool_type_from_server(server_name),
                    "description": str(tool.get("description") or "").strip(),
                    "parameters": _safe_parameters(tool.get("parameters")),
                    "source": {
                        "origin": "agent_toolkit",
                    },
                }
                record.update(
                    {
                        "display_group": "core",
                        "management_mode": "fixed",
                        "can_global_enable": False,
                        "can_edit_profiles": False,
                        "team_bind_visible": False,
                        "enabled": True,
                    }
                )
                records[tool_key] = record
            break
        except Exception as exc:
            local_collect_errors.append(str(exc))
            continue
        finally:
            if manager is not None:
                try:
                    await manager.cleanup()
                except Exception:
                    pass
                manager = None

    tools = sorted(
        list(records.values()),
        key=lambda x: (
            str(x.get("type") or ""),
            str(x.get("server_name") or ""),
            str(x.get("tool_name") or ""),
        ),
    )
    summary = {
        "total": len(tools),
        "local": sum(1 for x in tools if x.get("type") == "local"),
        "mcp": 0,
        "enabled": len(tools),
        "toggle_tools": 0,
        "profile_tools": 0,
    }
    output: Dict[str, Any] = {
        "tools": tools,
        "core_tool_keys": _get_core_resident_tool_keys(),
        "enabled_tool_keys": _get_core_resident_tool_keys(),
        "summary": summary,
        "servers": [],
    }
    if local_collect_errors:
        output["local_collect_errors"] = local_collect_errors[:3]
    return output


def run_cli(argv=None) -> int:
    from server.app.core_tool.agent_toolkit.cli import run_cli as _run_cli
    return _run_cli(argv)
