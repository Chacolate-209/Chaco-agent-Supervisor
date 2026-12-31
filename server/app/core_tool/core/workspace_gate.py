"""Process-local execution gates keyed by project workspace.

Different conversations may point at the same project folder.  The supervisor
turns themselves can run in parallel, but local CLIs must not write into the
same project folder at the same time.  The gate is deliberately keyed by the
resolved workspace path, not by conversation id, and is held only around the
CLI process so unrelated conversations remain parallel.
"""

from __future__ import annotations

import os
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator


_LOCKS_GUARD = threading.Lock()
_LOCKS: dict[str, threading.RLock] = {}


def workspace_gate_key(workspace_dir: Any) -> str:
    text = str(workspace_dir or "").strip()
    if not text:
        return ""
    try:
        resolved = Path(text).expanduser().resolve()
    except (OSError, RuntimeError, ValueError):
        return ""
    return os.path.normcase(str(resolved))


def _lock_for(key: str) -> threading.RLock:
    with _LOCKS_GUARD:
        lock = _LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _LOCKS[key] = lock
        return lock


@contextmanager
def workspace_run_gate(workspace_dir: Any) -> Iterator[bool]:
    """Serialize CLI execution for one project workspace across conversations."""
    key = workspace_gate_key(workspace_dir)
    if not key:
        yield False
        return
    lock = _lock_for(key)
    lock.acquire()
    try:
        yield True
    finally:
        lock.release()
