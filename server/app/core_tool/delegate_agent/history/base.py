"""Shared helpers for CLI native history adapters."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional


def normalize_role(role: str | None) -> str:
    raw = str(role or "").strip().lower()
    if raw in {"user", "human"}:
        return "user"
    if raw in {"assistant", "agent", "model", "ai", "bot"}:
        return "assistant"
    if raw in {"system", "developer"}:
        return "system"
    if "tool" in raw:
        return "tool"
    return "assistant" if raw else "system"


def extract_text(content: Any) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: List[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict):
                btype = str(block.get("type") or "")
                if btype in {"text", "input_text", "output_text", "output_text_annotation"}:
                    if block.get("text"):
                        parts.append(str(block["text"]))
                elif btype in {"thinking", "reasoning", "tool_use", "tool_result", "function_call"}:
                    continue
                elif block.get("text"):
                    parts.append(str(block["text"]))
                elif block.get("content"):
                    parts.append(extract_text(block["content"]))
        return "\n".join(part for part in parts if part)
    if isinstance(content, dict):
        if "text" in content:
            return str(content.get("text") or "")
        if "content" in content:
            return extract_text(content.get("content"))
        if isinstance(content.get("message"), str):
            return str(content.get("message") or "")
    return str(content)


def normalize_timestamp(value: Any) -> str:
    if value is None or value == "":
        return ""
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    if isinstance(value, (int, float)):
        ts = float(value)
        if ts > 1e12:
            ts = ts / 1000.0
        try:
            return datetime.fromtimestamp(ts, tz=timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
        except Exception:
            return str(value)
    return str(value)


def read_jsonl(path: Path, *, max_lines: int = 50_000) -> Iterable[Dict[str, Any]]:
    if not path.is_file():
        return
    count = 0
    with path.open("r", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            text = line.strip()
            if not text:
                continue
            count += 1
            if count > max_lines:
                break
            try:
                obj = json.loads(text)
            except Exception:
                continue
            if isinstance(obj, dict):
                yield obj


def session_id_matches_path(session_id: str, path: Path) -> bool:
    sid = str(session_id or "").strip()
    if not sid:
        return False
    name = path.name
    stem = path.stem
    return stem == sid or name == sid or sid in name


def summarize_task_package_text(content: str) -> str:
    text = str(content or "").strip()
    if not text:
        return ""
    markers = (
        "# Confirmed Task Package",
        "External Delegate Task Brief",
        "You are an external delegate agent",
        "## Native session handshake",
    )
    if not any(marker in text[:800] for marker in markers):
        return text
    goal = ""
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.lower().startswith("user_goal:") or stripped.lower().startswith("- user goal"):
            goal = stripped.split(":", 1)[-1].strip()
            break
        if stripped.startswith("## USER TASK") or stripped.startswith("## User Task"):
            continue
    if not goal:
        for line in text.splitlines():
            stripped = line.strip()
            if stripped and not stripped.startswith("#") and not stripped.startswith("- "):
                goal = stripped
                break
    suffix = goal[:180] if goal else "任务包已移交"
    return f"〔Chaco 任务包〕{suffix}"


def history_message(
    *,
    role: str,
    content: str,
    ts: str = "",
    source: str,
    session_id: str = "",
    external_id: str = "",
    raw_type: str = "",
    kind: str = "chat",
) -> Optional[Dict[str, Any]]:
    text = summarize_task_package_text(content)
    if not text.strip():
        return None
    role_n = normalize_role(role)
    kind_n = kind
    if role_n == "tool":
        kind_n = "tool"
    return {
        "id": f"native-{source}-{external_id or abs(hash((role_n, text[:80], ts)))}",
        "role": role_n if role_n != "tool" else "system",
        "text": text.strip(),
        "timestamp": ts,
        "source": f"cli_native:{source}",
        "turn_id": None,
        "kind": kind_n,
        "raw_type": raw_type or None,
        "session_id": session_id or None,
        "external_id": external_id or None,
        "native": True,
    }
