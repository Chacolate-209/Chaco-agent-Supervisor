"""Append-only run log for schedules and planned wakes.

The scheduler writes here; the schedule page, the wake context builder and the
post-run judge read from here.  Before this module the file existed but had no
reader, so a wake's rounds and decisions were only visible by opening JSON by
hand.

Rows are kept in one bounded list.  Reading never mutates the file.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from server.app.core_tool.core.global_params import DATA_PATH

RUNS_PATH = Path(DATA_PATH) / "schedule_runs.json"
_MAX_ROWS = 800

_lock = threading.RLock()


def _read() -> List[dict]:
    try:
        payload = json.loads(RUNS_PATH.read_text(encoding="utf-8"))
    except Exception:
        return []
    return [row for row in payload if isinstance(row, dict)] if isinstance(payload, list) else []


def _write(rows: List[dict]) -> None:
    RUNS_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = RUNS_PATH.with_suffix(RUNS_PATH.suffix + ".tmp")
    tmp.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, RUNS_PATH)


def append(record: Dict[str, Any]) -> None:
    if not isinstance(record, dict) or not record:
        return
    with _lock:
        rows = _read()
        rows.append(record)
        _write(rows[-_MAX_ROWS:])


def list_runs(
    *,
    limit: int = 50,
    chain_id: str = "",
    schedule_id: str = "",
    schedule_run_id: str = "",
    types: Optional[List[str]] = None,
) -> List[dict]:
    """Return the newest ``limit`` rows (oldest first) matching the filters."""
    wanted_chain = str(chain_id or "").strip()
    wanted_schedule = str(schedule_id or "").strip()
    wanted_run = str(schedule_run_id or "").strip()
    wanted_types = {str(item) for item in (types or []) if str(item).strip()}
    with _lock:
        rows = _read()
    result: List[dict] = []
    for row in rows:
        if wanted_chain:
            row_chain = str(row.get("wake_chain_id") or "")
            # Legacy rows predate the chain field; for a root wake the chain id
            # is the schedule id, so they still belong to the same chain.
            if row_chain != wanted_chain and not (
                not row_chain and str(row.get("schedule_id") or "") == wanted_chain
            ):
                continue
        if wanted_run and str(row.get("schedule_run_id") or "") != wanted_run:
            continue
        if wanted_schedule and str(row.get("schedule_id") or "") != wanted_schedule:
            continue
        if wanted_types and str(row.get("type") or "") not in wanted_types:
            continue
        result.append(row)
    if limit and limit > 0:
        result = result[-int(limit):]
    return result


def chain_id_for(schedule_id: str) -> str:
    """Resolve a schedule id to its wake chain id ('' when it is not a wake)."""
    wanted = str(schedule_id or "").strip()
    if not wanted:
        return ""
    with _lock:
        rows = _read()
    for row in reversed(rows):
        if str(row.get("schedule_id") or "") != wanted:
            continue
        chain = str(row.get("wake_chain_id") or "").strip()
        if chain:
            return chain
    return ""


def runs_for_schedule(schedule_id: str, *, limit: int = 60) -> List[dict]:
    """All runs of the wake chain that ``schedule_id`` belongs to."""
    chain = chain_id_for(schedule_id)
    if chain:
        return list_runs(limit=limit, chain_id=chain)
    return list_runs(limit=limit, schedule_id=str(schedule_id or "").strip())


def last_wake_run(*, chain_id: str = "", schedule_id: str = "") -> Optional[dict]:
    """The most recent finished wake of a chain (the 'last time' snapshot)."""
    chain = str(chain_id or "").strip() or chain_id_for(schedule_id)
    if not chain:
        return None
    rows = list_runs(limit=200, chain_id=chain, types=["wake", "wake_failed"])
    return rows[-1] if rows else None


def consecutive_nochange(chain_id: str) -> int:
    """How many wakes in a row ended without any change worth acting on."""
    chain = str(chain_id or "").strip()
    if not chain:
        return 0
    rows = list_runs(limit=200, chain_id=chain, types=["wake", "wake_failed"])
    streak = 0
    for row in reversed(rows):
        outcome = str(((row.get("decision") or {}) if isinstance(row.get("decision"), dict) else {}).get("outcome") or "")
        if outcome == "nothing_changed":
            streak += 1
            continue
        break
    return streak


def chain_summary(chain_id: str) -> Dict[str, Any]:
    """Small aggregate used by the UI and by the next wake's context."""
    chain = str(chain_id or "").strip()
    if not chain:
        return {"chain_id": "", "runs": 0, "last_outcome": "", "last_at": ""}
    rows = list_runs(limit=200, chain_id=chain, types=["wake", "wake_failed"])
    last = rows[-1] if rows else {}
    decision = last.get("decision") if isinstance(last.get("decision"), dict) else {}
    return {
        "chain_id": chain,
        "runs": len(rows),
        "last_outcome": str(decision.get("outcome") or last.get("error") or ""),
        "last_at": str(last.get("at") or ""),
    }
