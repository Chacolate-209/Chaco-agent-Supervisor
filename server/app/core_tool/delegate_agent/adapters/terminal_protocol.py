"""Render provider machine protocols as a dialogue-only terminal stream.

The CLI adapters keep the original stdout for session ids, usage accounting
and diagnostics.  This module controls only the copy written to Chaco's
terminal event store, so JSON/JSONL envelopes never leak into the UI.
"""

from __future__ import annotations

import json
from typing import Any, Callable, Dict, Iterable, List, Tuple


_REPORT_FIELDS: Tuple[Tuple[str, str], ...] = (
    ("completion_status", "状态"),
    ("task_summary", "结果"),
    ("summary", "结果"),
    ("actions_taken", "执行"),
    ("actions", "执行"),
    ("outputs", "产出"),
    ("deliverables", "交付"),
    ("files_changed", "修改文件"),
    ("files_created", "新建文件"),
    ("commands_and_validation", "验证"),
    ("commands", "验证"),
    ("risks_or_unresolved_issues", "未解决"),
    ("blockers", "阻塞"),
    ("recommended_next_steps", "下一步"),
    ("key_decisions", "关键决策"),
    ("effective_practices", "有效做法"),
    ("innovations", "创新点"),
    ("user_preference_signals", "用户反馈"),
    ("reusable_lessons", "工作心得"),
)


def decode_json_values(text: str) -> List[Any]:
    """Decode one JSON value, JSONL, or adjacent pretty-printed values."""
    raw = str(text or "")
    decoder = json.JSONDecoder()
    values: List[Any] = []
    offset = 0
    while offset < len(raw):
        while offset < len(raw) and raw[offset].isspace():
            offset += 1
        if offset >= len(raw):
            break
        try:
            value, end = decoder.raw_decode(raw, offset)
        except (TypeError, ValueError):
            # A diagnostic line can precede a valid JSON event.  Skip only the
            # current non-JSON line; never guess inside an incomplete object.
            newline = raw.find("\n", offset)
            if newline < 0:
                break
            offset = newline + 1
            continue
        values.append(value)
        offset = end
    return values


def _json_string_value(value: str) -> Any:
    text = str(value or "").strip()
    if not text or text[0] not in "[{":
        return None
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return None


def _report_text(value: Any) -> str:
    if not isinstance(value, dict):
        return ""
    sections: List[str] = []
    seen: set[str] = set()
    for key, label in _REPORT_FIELDS:
        if key not in value or label in seen:
            continue
        field = value.get(key)
        if isinstance(field, list):
            rows = [str(item).strip() for item in field if str(item).strip()]
            text = "\n".join(f"- {item}" for item in rows)
            if text:
                sections.append(f"{label}\n{text}")
                seen.add(label)
        elif field not in (None, ""):
            text = str(field).strip()
            if text:
                sections.append(f"{label}：{text}")
                seen.add(label)
    return "\n\n".join(sections)


def _content_text(value: Any, *, depth: int = 0) -> str:
    if depth > 6 or value is None:
        return ""
    if isinstance(value, str):
        parsed = _json_string_value(value)
        if parsed is not None:
            rendered = _content_text(parsed, depth=depth + 1)
            return rendered or (value if value.strip() else "")
        return value if value.strip() else ""
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, list):
        rows: List[str] = []
        for item in value:
            if isinstance(item, dict):
                block_type = str(item.get("type") or "").strip().lower()
                if block_type and block_type not in {"text", "output_text", "input_text"}:
                    continue
                text = _content_text(item.get("text") or item.get("content"), depth=depth + 1)
            else:
                text = _content_text(item, depth=depth + 1)
            if text:
                rows.append(text)
        return "\n".join(rows)
    if not isinstance(value, dict):
        return ""
    report = _report_text(value)
    if report:
        return report
    if isinstance(value.get("structured_output"), dict):
        text = _content_text(value.get("structured_output"), depth=depth + 1)
        if text:
            return text
    for key in ("final_text", "output_text", "response", "result", "answer", "text", "content"):
        if key in value:
            text = _content_text(value.get(key), depth=depth + 1)
            if text:
                return text
    return ""


def _error_text(event: Dict[str, Any]) -> str:
    error = event.get("error")
    if isinstance(error, dict):
        return str(error.get("message") or error.get("text") or error.get("error") or "").strip()
    if error not in (None, ""):
        return str(error).strip()
    return str(event.get("message") or event.get("text") or "").strip()


_GENERIC_RESUMABLE_PROVIDERS = {"qwen", "github_copilot", "cursor_agent", "kiro"}


def _nested_event_payload(event: Dict[str, Any]) -> Dict[str, Any]:
    for key in ("data", "payload", "event", "message"):
        value = event.get(key)
        if isinstance(value, dict):
            return value
    return event


def _stream_delta_text(provider: str, event: Any) -> str:
    if provider not in _GENERIC_RESUMABLE_PROVIDERS or not isinstance(event, dict):
        return ""
    payload = _nested_event_payload(event)
    event_type = str(
        event.get("type")
        or event.get("event")
        or payload.get("type")
        or payload.get("event")
        or payload.get("sessionUpdate")
        or ""
    ).strip().lower()
    # Cursor documents every assistant event as an incremental content chunk,
    # although it does not attach a separate `delta` flag.
    cursor_assistant_delta = provider == "cursor_agent" and event_type == "assistant"
    is_delta = cursor_assistant_delta or bool(event.get("delta") or payload.get("delta")) or any(
        marker in event_type for marker in ("delta", "chunk")
    )
    if not is_delta:
        return ""
    role = str(event.get("role") or payload.get("role") or "assistant").strip().lower()
    if role not in {"assistant", "agent", "model", "ai", ""}:
        return ""
    return _content_text(
        payload.get("content")
        or payload.get("text")
        or event.get("content")
        or event.get("text")
    )


def protocol_event_texts(provider: str, event: Any, *, saw_content: bool = False) -> Tuple[List[str], bool]:
    """Return user-visible dialogue for one decoded provider event."""
    name = str(provider or "").strip().lower()
    if isinstance(event, str):
        text = event.strip()
        return ([text] if text else []), saw_content or bool(text)
    if not isinstance(event, dict):
        return [], saw_content
    event_type = str(event.get("type") or event.get("event") or "").strip().lower()
    texts: List[str] = []

    if name == "codex":
        if event_type == "item.completed":
            item = event.get("item") if isinstance(event.get("item"), dict) else {}
            item_type = str(item.get("type") or "").strip().lower()
            if item_type == "agent_message":
                text = _content_text(item.get("text") or item.get("content"))
                if text:
                    texts.append(text)
            elif item_type == "error":
                error = _error_text(item)
                if error:
                    texts.append(f"错误：{error}")
        elif event_type in {"turn.failed", "error"}:
            error = _error_text(event)
            if error:
                texts.append(f"错误：{error}")

    elif name == "claude":
        if event_type == "assistant":
            message = event.get("message") if isinstance(event.get("message"), dict) else event
            text = _content_text(message.get("content") or message.get("text"))
            if text:
                texts.append(text)
        elif event_type == "result":
            is_error = bool(event.get("is_error")) or str(event.get("subtype") or "").lower() in {"error", "failed"}
            if is_error:
                error = _error_text(event) or _content_text(event.get("result"))
                if error:
                    texts.append(f"错误：{error}")
            elif not saw_content:
                text = _content_text(event.get("structured_output") or event.get("result"))
                if text:
                    texts.append(text)
        elif event_type == "error":
            error = _error_text(event)
            if error:
                texts.append(f"错误：{error}")
        elif not event_type:
            text = _content_text(event.get("structured_output") or event.get("result"))
            if text:
                texts.append(text)

    elif name == "opencode":
        part = event.get("part") if isinstance(event.get("part"), dict) else {}
        if event_type == "text":
            text = _content_text(part.get("text") or event.get("text"))
            if text:
                texts.append(text)
        elif event_type == "error":
            error = _error_text(part) or _error_text(event)
            if error:
                texts.append(f"错误：{error}")

    elif name == "antigravity":
        if event_type == "message" and str(event.get("role") or "").lower() == "assistant":
            text = _content_text(event.get("content") or event.get("text"))
            if text:
                texts.append(text)
        elif event_type == "assistant":
            message = event.get("message") if isinstance(event.get("message"), dict) else event
            text = _content_text(message.get("content") or message.get("text"))
            if text:
                texts.append(text)
        elif event_type == "error":
            error = _error_text(event)
            if error:
                texts.append(f"错误：{error}")
        elif "response" in event:
            text = _content_text(event.get("response"))
            if text:
                texts.append(text)
        elif event.get("error"):
            error = _error_text(event)
            if error:
                texts.append(f"错误：{error}")

    elif name == "deepseek_harness":
        if event_type == "text":
            text = _content_text(event.get("text"))
            if text:
                texts.append(text)
        elif event_type == "final" and not saw_content:
            text = _content_text(event.get("text"))
            if text:
                texts.append(text)
        elif event_type == "error":
            error = _error_text(event)
            if error:
                texts.append(f"错误：{error}")

    elif name == "hermes":
        if event_type == "text":
            text = _content_text(event.get("text"))
            if text:
                texts.append(text)
        elif event_type == "result":
            exit_code = event.get("exit_code")
            failed = bool(event.get("error")) or (exit_code is not None and int(exit_code or 0) != 0)
            if failed:
                error = _error_text(event) or _content_text(event.get("text"))
                if error:
                    texts.append(f"错误：{error}")
            elif not saw_content:
                text = _content_text(event.get("text"))
                if text:
                    texts.append(text)
        elif event_type == "error":
            error = _error_text(event)
            if error:
                texts.append(f"错误：{error}")

    elif name in _GENERIC_RESUMABLE_PROVIDERS:
        payload = _nested_event_payload(event)
        payload_type = str(payload.get("type") or payload.get("event") or "").strip().lower()
        role = str(event.get("role") or payload.get("role") or "").strip().lower()
        combined_type = " ".join((event_type, payload_type)).strip()
        if "error" in combined_type or bool(event.get("is_error")) or bool(payload.get("is_error")):
            error = _error_text(payload) or _error_text(event)
            if error:
                texts.append(f"错误：{error}")
        elif role in {"assistant", "agent", "model", "ai"} or any(
            marker in combined_type
            for marker in ("assistant", "agent_message", "final", "result", "response", "complete")
        ):
            # Delta/chunk events are coalesced by DialogueTerminalSink.  When
            # they have already produced dialogue, skip a duplicate terminal
            # result containing the same full response.
            if not (saw_content and any(marker in combined_type for marker in ("final", "result", "complete"))):
                text = _content_text(payload)
                if not text and payload is not event:
                    text = _content_text(event)
                if text:
                    texts.append(text)

    else:
        text = _content_text(event)
        if text:
            texts.append(text)

    return texts, saw_content or any(not text.startswith("错误：") for text in texts)


def collect_protocol_texts(provider: str, values: Iterable[Any]) -> List[str]:
    texts: List[str] = []
    seen: set[str] = set()
    saw_content = False
    for value in values:
        rows, saw_content = protocol_event_texts(provider, value, saw_content=saw_content)
        for row in rows:
            normalized = str(row or "").strip()
            if normalized and normalized not in seen:
                texts.append(normalized)
                seen.add(normalized)
    return texts


class DialogueTerminalSink:
    """Stateful callable that accepts pipe chunks and emits only dialogue."""

    def __init__(
        self,
        provider: str,
        on_output: Callable[[str, str], None] | None,
        *,
        protocol: bool,
    ) -> None:
        self.provider = str(provider or "").strip().lower()
        self.on_output = on_output
        self.protocol = bool(protocol)
        self._buffer = ""
        self._decoder = json.JSONDecoder()
        self._saw_content = False
        self._seen: set[str] = set()
        self._delta_buffer = ""

    def __call__(self, channel: str, chunk: str) -> None:
        if self.on_output is None or not chunk:
            return
        if channel != "stdout" or not self.protocol:
            self.on_output(channel, chunk)
            return
        self._buffer += str(chunk)
        self._drain()

    def _drain(self) -> None:
        while self._buffer:
            stripped = self._buffer.lstrip()
            if not stripped:
                self._buffer = ""
                return
            leading = len(self._buffer) - len(stripped)
            try:
                value, end = self._decoder.raw_decode(stripped)
            except (TypeError, ValueError):
                if stripped[0] in "[{\"":
                    return
                newline = stripped.find("\n")
                if newline < 0:
                    return
                self._emit(stripped[:newline])
                self._buffer = stripped[newline + 1 :]
                continue
            self._buffer = self._buffer[leading + end :]
            if (
                self.provider == "antigravity"
                and isinstance(value, dict)
                and str(value.get("type") or "").strip().lower() == "message"
                and str(value.get("role") or "").strip().lower() == "assistant"
                and bool(value.get("delta"))
            ):
                self._delta_buffer += str(value.get("content") or value.get("text") or "")
                self._saw_content = self._saw_content or bool(self._delta_buffer.strip())
                continue
            generic_delta = _stream_delta_text(self.provider, value)
            if generic_delta:
                self._delta_buffer += generic_delta
                self._saw_content = self._saw_content or bool(self._delta_buffer.strip())
                continue
            if self._delta_buffer:
                self._emit(self._delta_buffer)
                self._delta_buffer = ""
            rows, self._saw_content = protocol_event_texts(
                self.provider,
                value,
                saw_content=self._saw_content,
            )
            for row in rows:
                self._emit(row)

    def _emit(self, text: str) -> None:
        normalized = str(text or "").strip()
        if not normalized or normalized in self._seen or self.on_output is None:
            return
        self._seen.add(normalized)
        self.on_output("stdout", normalized + "\n")

    def finish(self) -> None:
        self._drain()
        if self._delta_buffer:
            self._emit(self._delta_buffer)
            self._delta_buffer = ""
        tail = self._buffer.strip()
        self._buffer = ""
        if not tail:
            return
        # A truncated protocol object is diagnostic data, not dialogue.  Plain
        # text from an older CLI remains visible as a compatibility fallback.
        if tail[0] not in "[{\"":
            self._emit(tail)


def uses_json_protocol(command_args: Iterable[str], provider: str) -> bool:
    args = [str(item or "").strip().lower() for item in command_args]
    name = str(provider or "").strip().lower()
    if name == "codex":
        return "--json" in args
    if name == "opencode":
        return any(item == "--format=json" for item in args) or (
            "--format" in args and args.index("--format") + 1 < len(args) and args[args.index("--format") + 1] == "json"
        )
    if name == "hermes":
        for index, item in enumerate(args):
            if item.startswith("--format="):
                return item.split("=", 1)[-1] == "stream-json"
            if item == "--format" and index + 1 < len(args):
                return args[index + 1] == "stream-json"
        return False
    if name in {"claude", "antigravity", "qwen", "github_copilot", "cursor_agent", "kiro"}:
        for index, item in enumerate(args):
            if item.startswith("--output-format="):
                return item.split("=", 1)[-1] in {"json", "stream-json"}
            if item == "--output-format" and index + 1 < len(args):
                return args[index + 1] in {"json", "stream-json"}
        return False
    return name == "deepseek_harness"
