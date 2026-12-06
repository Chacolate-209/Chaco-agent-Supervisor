"""Message utility functions extracted from LLMAgent.

These are standalone helpers that don't depend on agent state.
They operate on Message / ToolCall / raw LLM output objects.
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Set

from server.app.core_tool.agent_toolkit.common.types import Message, ToolCall

# ---- Query / text extraction ----

def extract_query(messages: List[Message], fallback: str = "") -> str:
    """Extract the user query from a list of messages."""
    for message in reversed(messages):
        if message.role == "user":
            text = message_text(message)
            if text.strip():
                return text.strip()
    return (str(fallback or "")).strip()


def message_text(message: Optional[Message]) -> str:
    """Extract plain text from a Message, handling list content."""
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
        return "\n".join(part for part in parts if part).strip()
    return str(content or "").strip()


def message_payload_char_count(message: Message) -> int:
    """Count characters in message payload for size estimation."""
    text = message_text(message)
    count = len(text)
    for call in list(getattr(message, "tool_calls", []) or []):
        if isinstance(call, dict):
            count += len(json.dumps(call, ensure_ascii=False, default=str))
    return count


# ---- Synthetic message detection ----

def is_context_summary_message(message: Optional[Message]) -> bool:
    if message is None:
        return False
    return str(getattr(message, "content", "") or "").startswith("[context-summary]")


def is_context_boundary_message(message: Optional[Message]) -> bool:
    if message is None:
        return False
    return str(getattr(message, "content", "") or "").startswith("[context-boundary]")


def is_context_attachment_message(message: Optional[Message]) -> bool:
    if message is None:
        return False
    return str(getattr(message, "content", "") or "").startswith("[context-attachment]")


def is_context_synthetic_message(message: Optional[Message]) -> bool:
    if message is None:
        return False
    content = str(getattr(message, "content", "") or "")
    return (
        content.startswith("[context-summary]")
        or content.startswith("[context-boundary]")
        or content.startswith("[context-attachment]")
    )


# ---- Intent / fingerprint helpers ----

def normalize_intent_tokens(text: str) -> List[str]:
    """Tokenize text for intent comparison (dedup tool call detection)."""
    source = str(text or "").strip().lower()
    tokens: List[str] = re.findall(r"[a-zA-Z0-9_一-鿿]+", source)
    return sorted(set(t for t in tokens if len(t) >= 2))


def normalize_intent_path(value: Any) -> str:
    return str(value or "").strip().replace("\\", "/").lower()


def coerce_intent_int(value: Any, default: int = 0) -> int:
    try:
        return max(0, int(value))
    except Exception:
        return default


def parse_tool_call_args(call: ToolCall) -> Dict[str, Any]:
    raw = call.get("arguments", {})
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            pass
    return {}


def normalize_tool_arguments(arguments: Any) -> str:
    if isinstance(arguments, str):
        return arguments.strip()
    try:
        return json.dumps(arguments, ensure_ascii=False, sort_keys=True)
    except Exception:
        return str(arguments or "").strip()


def normalize_url_values(values: Any) -> List[str]:
    if not values:
        return []
    if isinstance(values, str):
        return [values.strip()] if values.strip() else []
    if isinstance(values, (list, tuple, set)):
        return [str(v).strip() for v in values if str(v).strip()]
    return []


# ---- Tool name helpers ----

def used_tool_names(*, messages: List[Message]) -> Set[str]:
    names: Set[str] = set()
    for msg in messages:
        for call in list(getattr(msg, "tool_calls", []) or []):
            if isinstance(call, dict):
                name = str(call.get("tool_name") or "").strip()
                if name:
                    names.add(name)
    return names


def text_contains_any(text: str, tokens: set) -> bool:
    lower = (text or "").lower()
    return any(t.lower() in lower for t in tokens)


# ---- JSON/parsing helpers ----

def sanitize_json_string_controls(text: str) -> str:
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


def extract_first_json_object(text: str) -> Optional[Dict[str, Any]]:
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
            payload = json.loads(sanitize_json_string_controls(raw_json))
        except Exception:
            return None
    return payload if isinstance(payload, dict) else None


def looks_like_raw_tool_arguments(text: str) -> bool:
    stripped = (text or "").strip()
    if not stripped:
        return False
    try:
        json.loads(stripped)
        return True
    except Exception:
        return False


def find_tool_name_mention(content: str, tools: List[Dict[str, Any]]) -> str:
    lower = content.lower()
    for tool in tools:
        name = str(tool.get("tool_name") or "").strip()
        if not name:
            continue
        if name.lower() in lower:
            return name
        short = name.split("---")[-1]
        if short and short != name and short.lower() in lower:
            return name
    return ""


def extract_first_fenced_block(text: str) -> str:
    match = re.search(r"```[\s\S]*?```", text or "")
    if match:
        inner = match.group(0).strip()
        inner = re.sub(r"^```\w*\s*", "", inner)
        inner = re.sub(r"\s*```$", "", inner)
        return inner.strip()
    return ""


def is_successful_tool_message(message: Optional[Message]) -> bool:
    if message is None or message.role != "tool":
        return False
    meta = getattr(message, "metadata", None) or {}
    result_status = str(meta.get("result_status") or "").strip()
    if result_status:
        return result_status == "success"
    content = str(getattr(message, "content", "") or "")
    return bool(re.search(r'"ok"\s*:\s*true', content))
