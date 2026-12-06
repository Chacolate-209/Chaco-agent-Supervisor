from __future__ import annotations

"""Password-confirmed, short-lived tickets for file downloads."""

import base64
import hashlib
import hmac
import json
import time
from threading import Lock
from typing import Any, Dict

from server.app.security.local_password import verify_download_password
from server.app.security.signing import get_signing_secret


DOWNLOAD_TICKET_TTL_SECONDS = 180
DOWNLOAD_PASSWORD_WINDOW_SECONDS = 300
DOWNLOAD_PASSWORD_MAX_ATTEMPTS = 5
_ATTEMPT_LOCK = Lock()
_FAILED_ATTEMPTS: Dict[str, list[float]] = {}


def verify_login_password(password: str) -> bool:
    candidate = str(password or "")
    if not candidate:
        return False
    return verify_download_password(candidate)


def verify_login_password_attempt(password: str, client_key: str) -> tuple[bool, int]:
    """Rate-limited password confirmation shared by every download surface."""
    key = str(client_key or "unknown")[:160]
    now = time.time()
    cutoff = now - DOWNLOAD_PASSWORD_WINDOW_SECONDS
    with _ATTEMPT_LOCK:
        attempts = [value for value in _FAILED_ATTEMPTS.get(key, []) if value >= cutoff]
        _FAILED_ATTEMPTS[key] = attempts
        if len(attempts) >= DOWNLOAD_PASSWORD_MAX_ATTEMPTS:
            retry_after = max(1, int(DOWNLOAD_PASSWORD_WINDOW_SECONDS - (now - attempts[0])))
            return False, retry_after
    valid = verify_login_password(password)
    with _ATTEMPT_LOCK:
        if valid:
            _FAILED_ATTEMPTS.pop(key, None)
        else:
            _FAILED_ATTEMPTS.setdefault(key, []).append(now)
    return valid, 0


def _b64encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _b64decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * ((4 - len(value) % 4) % 4))


def issue_download_ticket(path: str, *, ttl_seconds: int = DOWNLOAD_TICKET_TTL_SECONDS) -> str:
    now = int(time.time())
    payload: Dict[str, Any] = {
        "purpose": "warehouse_download",
        "path": str(path or "").replace("\\", "/").strip("/"),
        "iat": now,
        "exp": now + max(30, min(int(ttl_seconds), 600)),
    }
    body = _b64encode(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    signature = hmac.new(get_signing_secret().encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest()
    return f"{body}.{_b64encode(signature)}"


def verify_download_ticket(ticket: str, path: str) -> bool:
    body, sep, supplied = str(ticket or "").partition(".")
    if not sep or not body or not supplied:
        return False
    expected = hmac.new(get_signing_secret().encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest()
    try:
        if not hmac.compare_digest(expected, _b64decode(supplied)):
            return False
        payload = json.loads(_b64decode(body).decode("utf-8"))
    except Exception:
        return False
    normalized = str(path or "").replace("\\", "/").strip("/")
    return bool(
        isinstance(payload, dict)
        and payload.get("purpose") == "warehouse_download"
        and hmac.compare_digest(
            str(payload.get("path") or "").encode("utf-8"),
            normalized.encode("utf-8"),
        )
        and int(payload.get("exp") or 0) >= int(time.time())
    )
