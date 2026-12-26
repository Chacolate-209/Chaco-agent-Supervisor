"""CLI self-reported native session id (thread folder file) + mtime fallback."""

from __future__ import annotations

import json
import re
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional

from .adapters.session_probe import extract_uuid_session_id
from server.app.core_tool.core.chaco_workspace import native_session_fallback_path

NATIVE_SESSION_FILENAME = "native_session.json"

_SESSION_ID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)

_CREATION_LOCKS_GUARD = threading.Lock()
_CREATION_LOCKS: Dict[str, threading.Lock] = {}


@contextmanager
def provider_session_creation_guard(provider: str, *, native_session_id: str = ""):
    """Serialize unbound launches for one provider.

    Several CLI adapters have a filesystem-mtime fallback for discovering a
    newly created native session.  Two simultaneous first launches could bind
    each other's ids, so only the short-lived *unbound* lifecycle is serialized.
    Already-bound independent sessions remain free to run concurrently.
    """
    if str(native_session_id or "").strip():
        yield
        return
    key = str(provider or "unknown").strip().lower() or "unknown"
    with _CREATION_LOCKS_GUARD:
        lock = _CREATION_LOCKS.setdefault(key, threading.Lock())
    with lock:
        yield


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def thread_native_session_path(thread_dir: Path | str) -> Path:
    return Path(thread_dir) / NATIVE_SESSION_FILENAME


def workspace_native_session_path(workspace_dir: Path | str) -> Path:
    return native_session_fallback_path(workspace_dir)


def _normalize_session_id(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if _SESSION_ID_RE.fullmatch(text):
        return text
    extracted = extract_uuid_session_id(text)
    if extracted:
        return extracted
    # OpenCode / Codex ids are not always UUID.
    cleaned = re.sub(r"[\s\"']+", "", text)
    if 4 <= len(cleaned) <= 200 and re.fullmatch(r"[A-Za-z0-9._:@/-]+", cleaned):
        return cleaned
    return ""


def _read_json_object(path: Path) -> Dict[str, Any] | None:
    try:
        raw = path.read_text(encoding="utf-8", errors="replace").strip()
    except Exception:
        return None
    if not raw:
        return None
    try:
        payload = json.loads(raw)
    except Exception:
        sid = _normalize_session_id(raw.splitlines()[0] if raw else "")
        return {"native_session_id": sid} if sid else None
    return payload if isinstance(payload, dict) else None


def read_reported_session(path: Path | str) -> Dict[str, Any]:
    file_path = Path(path)
    if not file_path.exists() or not file_path.is_file():
        return {}
    payload = _read_json_object(file_path) or {}
    sid = _normalize_session_id(
        payload.get("native_session_id")
        or payload.get("session_id")
        or payload.get("sessionId")
        or payload.get("id")
    )
    if not sid:
        return {}
    return {
        "native_session_id": sid,
        "provider": str(payload.get("provider") or "").strip(),
        "reported_at": str(payload.get("reported_at") or payload.get("reportedAt") or "").strip(),
        "path": str(file_path),
        "source": "cli_self_report",
    }


def candidate_report_paths(
    *,
    thread_dir: Path | str = "",
    workspace_dir: Path | str = "",
    extra_paths: Iterable[Path | str] | None = None,
) -> List[Path]:
    paths: List[Path] = []
    if thread_dir:
        paths.append(thread_native_session_path(thread_dir))
    # Once a dedicated thread directory exists, a workspace-level handshake
    # file is unsafe: multiple instances of the same provider intentionally
    # share the supervisor workspace.  Only use the legacy workspace fallback
    # when no thread-scoped location is available.
    if workspace_dir and not thread_dir:
        paths.append(workspace_native_session_path(workspace_dir))
        paths.append(Path(workspace_dir) / NATIVE_SESSION_FILENAME)
    for item in extra_paths or []:
        if item:
            paths.append(Path(item))
    out: List[Path] = []
    seen: set[str] = set()
    for path in paths:
        key = str(path)
        if key in seen:
            continue
        seen.add(key)
        out.append(path)
    return out


def read_self_reported_session(
    *,
    thread_dir: Path | str = "",
    workspace_dir: Path | str = "",
    extra_paths: Iterable[Path | str] | None = None,
) -> Dict[str, Any]:
    for path in candidate_report_paths(
        thread_dir=thread_dir,
        workspace_dir=workspace_dir,
        extra_paths=extra_paths,
    ):
        found = read_reported_session(path)
        if found.get("native_session_id"):
            return found
    return {}


def capture_native_session_id(
    *,
    existing_id: str = "",
    thread_dir: Path | str = "",
    workspace_dir: Path | str = "",
    stdout: str = "",
    stderr: str = "",
    mtime_fallback: Optional[Callable[[], str]] = None,
) -> Dict[str, Any]:
    """Resolve native session id: self-report file → stdout → mtime probe."""
    reported = read_self_reported_session(thread_dir=thread_dir, workspace_dir=workspace_dir)
    if reported.get("native_session_id"):
        return reported
    existing = _normalize_session_id(existing_id)
    stdout_id = _normalize_session_id(extract_uuid_session_id(f"{stdout or ''}\n{stderr or ''}"))
    if stdout_id:
        return {"native_session_id": stdout_id, "source": "stdout", "path": ""}
    # Directory mtime is last-resort only: never overwrite an already bound id.
    if existing:
        return {"native_session_id": existing, "source": "native", "path": ""}
    if mtime_fallback is not None:
        try:
            probed = _normalize_session_id(mtime_fallback())
        except Exception:
            probed = ""
        if probed:
            return {"native_session_id": probed, "source": "filesystem", "path": ""}
    return {"native_session_id": "", "source": "none", "path": ""}


def handshake_prompt_section(
    *,
    provider: str,
    thread_dir: Path | str,
    workspace_dir: Path | str,
    already_bound: bool = False,
) -> str:
    thread_file = str(thread_native_session_path(thread_dir)) if thread_dir else ""
    workspace_file = str(workspace_native_session_path(workspace_dir)) if workspace_dir else ""
    provider_name = str(provider or "").strip() or "codex"
    if already_bound:
        return "\n".join(
            [
                "## Native session handshake",
                "A native session id is already bound for this Chaco thread. Keep using the same CLI session.",
                "If the bound id is wrong or expired, overwrite the JSON file below with the current session id.",
                f"- Preferred file: `{thread_file or '(thread dir native_session.json)'}`",
                f"- Fallback file: `{workspace_file or '(workspace .chaco/system/native_session.json)'}`",
            ]
        )
    example = {
        "provider": provider_name,
        "native_session_id": "<your current CLI session / conversation id>",
        "reported_at": utc_now(),
    }
    return "\n".join(
        [
            "## Native session handshake (required at the START of this run)",
            "Write your current CLI session/conversation identifier immediately after the session starts.",
            "Do not wait until the task finishes. Chaco binds history from this file.",
            "",
            "Write this UTF-8 JSON object to ONE of these paths (prefer the first):",
            f"1. `{thread_file or 'THREAD_DIR/native_session.json'}`",
            f"2. `{workspace_file or 'WORKSPACE_DIR/.chaco/system/native_session.json'}`",
            "",
            "```json",
            json.dumps(example, ensure_ascii=False, indent=2),
            "```",
            "",
            "Rules:",
            "- `native_session_id` must be the id your CLI uses to resume THIS conversation.",
            "- If the file already exists and still matches this session, leave it unchanged.",
            "- If you resume an older session, keep that same id.",
        ]
    )
