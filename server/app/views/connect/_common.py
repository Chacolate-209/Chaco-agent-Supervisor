"""Shared connect blueprint helpers and state.

Route modules register onto the same Blueprint (mod).
"""

from __future__ import annotations

import asyncio
import uuid
import json
import os
import re
from datetime import datetime
from typing import Any

from quart import Blueprint, Response, request

from server.app.core_tool.core.global_params import DATA_PATH

chat_messages: list[dict[str, Any]] = []

mod = Blueprint("connect", __name__, url_prefix="/api/connect")


def _get_daily_refresh_manager():
    from server.app.core_tool.core.main_manager.DailyRefreshManager import daily_refresh_manager

    return daily_refresh_manager


def record_api_call(func):
    """Compatibility decorator; random API-count proactive chat was retired."""
    if asyncio.iscoroutinefunction(func):

        async def async_wrapper(*args, **kwargs):
            return await func(*args, **kwargs)

        async_wrapper.__name__ = func.__name__
        return async_wrapper

    def wrapper(*args, **kwargs):
        return func(*args, **kwargs)

    wrapper.__name__ = func.__name__
    return wrapper


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _safe_float(value: Any, default: float = 0.0) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value or "").strip()
    if not text:
        return default
    match = re.search(r"-?\d+(?:\.\d+)?", text)
    if not match:
        return default
    try:
        return float(match.group())
    except (TypeError, ValueError):
        return default


def _coerce_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


async def _read_request_payload() -> Any:
    data = await request.get_json(silent=True)
    if data is not None:
        if isinstance(data, str):
            text = data.strip()
            for _ in range(2):
                try:
                    decoded = json.loads(text)
                except json.JSONDecodeError:
                    break
                if isinstance(decoded, str):
                    text = decoded.strip()
                    continue
                return decoded
        return data

    raw = await request.get_data()
    if not raw:
        return None

    text = raw.decode("utf-8", errors="ignore").strip()
    if not text:
        return None

    for _ in range(2):
        try:
            decoded = json.loads(text)
        except json.JSONDecodeError:
            return text
        if isinstance(decoded, str):
            text = decoded.strip()
            continue
        return decoded
    return text


def _read_json_file(path: str, default: Any) -> Any:
    if not os.path.exists(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as file:
            return json.load(file)
    except Exception:
        return default


def _write_json_file(path: str, data: Any) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False, indent=2)


def _extract_balanced_block(text: str, opener: str, closer: str) -> str | None:
    start = text.find(opener)
    if start == -1:
        return None

    in_string = False
    escape = False
    depth = 0
    for index in range(start, len(text)):
        char = text[index]
        if in_string:
            if escape:
                escape = False
                continue
            if char == "\\":
                escape = True
                continue
            if char == '"':
                in_string = False
            continue

        if char == '"':
            in_string = True
            continue
        if char == opener:
            depth += 1
            continue
        if char == closer:
            depth -= 1
            if depth == 0:
                return text[start : index + 1]
    return None


def _iter_json_candidates(text: str) -> list[str]:
    stripped = str(text or "").strip()
    if not stripped:
        return []

    candidates: list[str] = [stripped]
    for match in re.finditer(r"```(?:json)?\s*([\s\S]*?)\s*```", stripped, flags=re.IGNORECASE):
        candidate = match.group(1).strip()
        if candidate:
            candidates.append(candidate)

    array_candidate = _extract_balanced_block(stripped, "[", "]")
    if array_candidate:
        candidates.append(array_candidate)

    object_candidate = _extract_balanced_block(stripped, "{", "}")
    if object_candidate:
        candidates.append(object_candidate)

    deduped: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        if candidate not in seen:
            seen.add(candidate)
            deduped.append(candidate)
    return deduped


def _parse_jsonish(text: Any) -> Any:
    for candidate in _iter_json_candidates(str(text or "")):
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, str) and parsed.strip() != candidate.strip():
            nested = _parse_jsonish(parsed)
            if nested is not None:
                return nested
        return parsed
    return None




def _coerce_event_payload(message: Any) -> dict[str, Any]:
    if isinstance(message, dict):
        return message
    if isinstance(message, str):
        parsed = _parse_jsonish(message)
        if isinstance(parsed, dict):
            return parsed
        return {"type": "message", "data": message}
    return {"type": "message", "data": str(message)}


def _daily_reports_path() -> str:
    return os.path.join(DATA_PATH, "daily_reports.json")




def _schedule_tracking_path() -> str:
    return os.path.join(DATA_PATH, "schedule_tracking.json")


def _append_schedule_tracking_record(record: dict[str, Any]) -> dict[str, Any]:
    records = _read_json_file(_schedule_tracking_path(), [])
    if not isinstance(records, list):
        records = []
    payload = dict(record)
    payload.setdefault("id", uuid.uuid4().hex[:12])
    payload.setdefault("created_at", datetime.now().isoformat())
    records.append(payload)
    _write_json_file(_schedule_tracking_path(), records[-500:])
    return payload


def _daily_report_report_date(report: Any) -> str:
    if not isinstance(report, dict):
        return ""
    return str(report.get("report_date") or report.get("date") or "").strip()


def _daily_report_sort_key(report: Any) -> tuple[str, str, str]:
    if not isinstance(report, dict):
        return ("", "", "")
    return (
        _daily_report_report_date(report),
        str(report.get("generated_at") or "").strip(),
        str(report.get("date") or "").strip(),
    )


def _load_daily_reports() -> list[dict[str, Any]]:
    reports = _read_json_file(_daily_reports_path(), [])
    if not isinstance(reports, list):
        return []
    reports.sort(key=_daily_report_sort_key, reverse=True)
    return reports




async def _event_stream(*, get_message, persist_history: bool = False, heartbeat_every: int, sleep_seconds: float, on_close=None):
    """SSE pump for connect routes.

    ``persist_history`` is retained for call-site compatibility but ignored:
    steward chat history is owned by HistoryManager (SQLite ``chat_history.db``).
    The legacy ``data/chat_history/YYYY-MM-DD.json`` writer has been removed.
    """
    _ = persist_history
    try:
        yield "data: Connected\n\n"
        tick = 0

        while True:
            try:
                message = get_message()
                tick += 1

                if message:
                    payload = _coerce_event_payload(message)
                    yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
                else:
                    if heartbeat_every > 0 and tick % heartbeat_every == 0:
                        yield "data: {\"type\":\"heartbeat\"}\n\n"
                    else:
                        yield "data: {}\n\n"
                await asyncio.sleep(sleep_seconds)
            except GeneratorExit:
                return
            except Exception as exc:
                print(f"SSE loop error: {exc}")
                fallback = {"type": "message", "data": str(exc)}
                yield f"data: {json.dumps(fallback, ensure_ascii=False)}\n\n"
                await asyncio.sleep(sleep_seconds)
    finally:
        if on_close is not None:
            try:
                on_close()
            except Exception as exc:
                print(f"SSE close handler error: {exc}")
def _build_sse_response(generator, *, mobile: bool = False) -> Response:
    response = Response(generator, mimetype="text/event-stream")
    response.headers["Cache-Control"] = "no-cache"
    response.headers["Connection"] = "keep-alive"
    response.headers["X-Accel-Buffering"] = "no"
    if mobile:
        response.headers["Access-Control-Allow-Origin"] = "*"
    return response


def _parse_date(date_str: str) -> datetime:
    return datetime.strptime(date_str, "%Y-%m-%d")


