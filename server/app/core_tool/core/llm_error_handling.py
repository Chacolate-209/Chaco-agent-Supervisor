import logging
import os
import time
from pathlib import Path
from typing import Any, Callable

from server.app.runtime import get_log_dir


def _get_logger() -> logging.Logger:
    logger = logging.getLogger("server")
    formatter = logging.Formatter("[%(levelname)s:%(name)s] %(message)s")
    log_path = Path(get_log_dir()) / "agent_toolkit.log"

    has_file_handler = False
    for handler in logger.handlers:
        if isinstance(handler, logging.FileHandler):
            try:
                if Path(handler.baseFilename).resolve() == log_path.resolve():
                    has_file_handler = True
            except Exception:
                continue

    if not logger.handlers:
        stream_handler = logging.StreamHandler()
        stream_handler.setFormatter(formatter)
        stream_handler.setLevel(logging.INFO)
        logger.addHandler(stream_handler)

    if not has_file_handler:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(log_path, mode="a", encoding="utf-8")
        file_handler.setFormatter(formatter)
        file_handler.setLevel(logging.INFO)
        logger.addHandler(file_handler)

    if logger.level == logging.NOTSET:
        logger.setLevel(logging.INFO)
    return logger


logger = _get_logger()

_RETRYABLE_STATUS_CODES = {408, 409, 429, 500, 502, 503, 504}
_RETRYABLE_CLASS_NAMES = {
    "APIConnectionError",
    "APITimeoutError",
    "Timeout",
    "TimeoutError",
    "ConnectError",
    "ConnectionError",
    "ReadTimeout",
    "WriteTimeout",
    "PoolTimeout",
    "RemoteProtocolError",
}


def resolve_retry_attempts(*env_keys: str, default: int = 2) -> int:
    for key in env_keys:
        text = str(os.getenv(key, "")).strip()
        if not text:
            continue
        try:
            return max(1, int(text))
        except Exception:
            continue
    return max(1, int(default))


def resolve_retry_delay_seconds(*env_keys: str, default: float = 1.5) -> float:
    for key in env_keys:
        text = str(os.getenv(key, "")).strip()
        if not text:
            continue
        try:
            return max(0.1, float(text))
        except Exception:
            continue
    return max(0.1, float(default))


def _safe_text(value: Any) -> str:
    try:
        return str(value or "").strip()
    except Exception:
        return ""


def _extract_status_code(exc: BaseException) -> int | None:
    for candidate in (
        getattr(exc, "status_code", None),
        getattr(getattr(exc, "response", None), "status_code", None),
    ):
        try:
            if candidate is not None:
                return int(candidate)
        except Exception:
            continue
    return None


def format_llm_exception(exc: BaseException) -> str:
    parts: list[str] = []
    message = _safe_text(exc)
    exc_name = exc.__class__.__name__
    if message:
        parts.append(message)
    else:
        parts.append(exc_name)
    if exc_name and exc_name.lower() not in message.lower():
        parts.append(f"type={exc_name}")

    status_code = _extract_status_code(exc)
    if status_code is not None:
        parts.append(f"status={status_code}")

    request_id = _safe_text(getattr(exc, "request_id", None))
    if request_id:
        parts.append(f"request_id={request_id}")

    cause = getattr(exc, "__cause__", None) or getattr(exc, "__context__", None)
    if cause is not None:
        cause_text = _safe_text(cause)
        cause_name = cause.__class__.__name__
        if cause_text:
            parts.append(f"cause={cause_name}: {cause_text}")
        elif cause_name:
            parts.append(f"cause={cause_name}")

    return " | ".join([item for item in parts if item])


def is_retryable_llm_exception(exc: BaseException) -> bool:
    status_code = _extract_status_code(exc)
    if status_code in _RETRYABLE_STATUS_CODES:
        return True

    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        name = current.__class__.__name__
        if name in _RETRYABLE_CLASS_NAMES:
            return True
        text = _safe_text(current).lower()
        if any(
            marker in text
            for marker in (
                "connection error",
                "connection aborted",
                "connection reset",
                "temporarily unavailable",
                "timed out",
                "timeout",
                "dns",
                "name or service not known",
                "getaddrinfo failed",
                "server disconnected",
                "remote protocol error",
            )
        ):
            return True
        current = getattr(current, "__cause__", None) or getattr(current, "__context__", None)
    return False


def run_llm_request(
    operation: Callable[[], Any],
    *,
    scope: str,
    provider: str,
    model: str,
    attempts: int,
    delay_seconds: float,
) -> Any:
    max_attempts = max(1, int(attempts))
    base_delay = max(0.1, float(delay_seconds))
    for attempt in range(1, max_attempts + 1):
        try:
            return operation()
        except Exception as exc:
            retryable = attempt < max_attempts and is_retryable_llm_exception(exc)
            logger.warning(
                "LLM call failed: scope=%s provider=%s model=%s attempt=%s/%s retryable=%s detail=%s",
                scope,
                provider,
                model,
                attempt,
                max_attempts,
                retryable,
                format_llm_exception(exc),
            )
            if not retryable:
                raise
            time.sleep(base_delay * attempt)
