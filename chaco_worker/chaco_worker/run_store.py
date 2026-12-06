from __future__ import annotations

import json
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional


def _valid_external_run_id(value: str) -> bool:
    """Accept only the v2 master-issued job id shape when caller supplies one."""
    import re

    return bool(re.fullmatch(r"wjob-[A-Za-z0-9][A-Za-z0-9_-]{7,63}", str(value or "")))


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


@dataclass
class RunRecord:
    run_id: str
    status: str = "queued"  # queued|running|succeeded|failed|cancelled
    goal: str = ""
    created_at: str = field(default_factory=_utc_now)
    updated_at: str = field(default_factory=_utc_now)
    started_at: str = ""
    finished_at: str = ""
    workspace: str = ""
    result_text: str = ""
    error: str = ""
    artifacts: List[Dict[str, Any]] = field(default_factory=list)
    meta: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "run_id": self.run_id,
            "status": self.status,
            "goal": self.goal,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "workspace": self.workspace,
            "result_text": self.result_text,
            "error": self.error,
            "artifacts": list(self.artifacts),
            "meta": dict(self.meta),
        }


class RunStore:
    """Filesystem-backed run registry under data/worker/runs/<id>/."""

    def __init__(self, runs_dir: Path):
        self.runs_dir = Path(runs_dir).resolve()
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._runs: Dict[str, RunRecord] = {}

    def create_run(
        self,
        *,
        goal: str,
        meta: Optional[Dict[str, Any]] = None,
        run_id: str = "",
    ) -> RunRecord:
        supplied_id = str(run_id or "").strip()
        if supplied_id and not _valid_external_run_id(supplied_id):
            raise ValueError("invalid external run id")
        run_id = supplied_id or f"wrun-{uuid.uuid4().hex[:16]}"
        root = self.runs_dir / run_id
        if root.exists():
            raise FileExistsError(f"run already exists: {run_id}")
        for name in ("input", "work", "out", "run_memory"):
            (root / name).mkdir(parents=True, exist_ok=True)
        scratch = root / "run_memory" / "scratch.md"
        if not scratch.exists():
            scratch.write_text("# Run scratch\n\n", encoding="utf-8")
        events = root / "run_memory" / "events.jsonl"
        if not events.exists():
            events.write_text("", encoding="utf-8")

        record = RunRecord(
            run_id=run_id,
            goal=str(goal or "").strip(),
            workspace=str(root / "work"),
            meta=dict(meta or {}),
        )
        record.meta["run_root"] = str(root)
        with self._lock:
            self._runs[run_id] = record
            self._persist(record)
        return record

    def get(self, run_id: str) -> Optional[RunRecord]:
        with self._lock:
            record = self._runs.get(run_id)
            if record:
                return record
        return self._load(run_id)

    def list_runs(self, *, limit: int = 50) -> List[Dict[str, Any]]:
        with self._lock:
            items = sorted(self._runs.values(), key=lambda r: r.created_at, reverse=True)
            if not items:
                # Hydrate from disk.  Both local runs (`wrun-`) and
                # master-signed job ids (`wjob-`) live here, so a restarted
                # Worker still shows the job history the panel had before.
                for pattern in ("wrun-*/run.json", "wjob-*/run.json"):
                    for path in sorted(self.runs_dir.glob(pattern), reverse=True):
                        loaded = self._load(path.parent.name)
                        if loaded:
                            items.append(loaded)
                items = sorted(items, key=lambda r: r.created_at, reverse=True)
            return [item.to_dict() for item in items[: max(1, limit)]]

    def update(self, run_id: str, **fields: Any) -> Optional[RunRecord]:
        with self._lock:
            record = self._runs.get(run_id) or self._load(run_id)
            if not record:
                return None
            for key, value in fields.items():
                if hasattr(record, key):
                    setattr(record, key, value)
            record.updated_at = _utc_now()
            self._runs[run_id] = record
            self._persist(record)
            return record

    def append_event(self, run_id: str, event: Dict[str, Any]) -> None:
        record = self.get(run_id)
        if not record:
            return
        root = Path(str(record.meta.get("run_root") or "")).expanduser()
        if not root:
            return
        path = root / "run_memory" / "events.jsonl"
        payload = dict(event)
        payload.setdefault("at", _utc_now())
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False) + "\n")

    def seed_scratch(self, run_id: str, text: str) -> None:
        record = self.get(run_id)
        if not record:
            return
        root = Path(str(record.meta.get("run_root") or "")).expanduser()
        if not root:
            return
        scratch = root / "run_memory" / "scratch.md"
        body = str(text or "").strip()
        if not body:
            return
        existing = scratch.read_text(encoding="utf-8") if scratch.exists() else "# Run scratch\n\n"
        scratch.write_text(existing.rstrip() + "\n\n## Seed\n\n" + body + "\n", encoding="utf-8")

    def _persist(self, record: RunRecord) -> None:
        root = Path(str(record.meta.get("run_root") or (self.runs_dir / record.run_id)))
        root.mkdir(parents=True, exist_ok=True)
        path = root / "run.json"
        path.write_text(json.dumps(record.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def _load(self, run_id: str) -> Optional[RunRecord]:
        path = self.runs_dir / run_id / "run.json"
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return None
        if not isinstance(data, dict):
            return None
        record = RunRecord(
            run_id=str(data.get("run_id") or run_id),
            status=str(data.get("status") or "queued"),
            goal=str(data.get("goal") or ""),
            created_at=str(data.get("created_at") or _utc_now()),
            updated_at=str(data.get("updated_at") or _utc_now()),
            started_at=str(data.get("started_at") or ""),
            finished_at=str(data.get("finished_at") or ""),
            workspace=str(data.get("workspace") or ""),
            result_text=str(data.get("result_text") or ""),
            error=str(data.get("error") or ""),
            artifacts=list(data.get("artifacts") or []) if isinstance(data.get("artifacts"), list) else [],
            meta=dict(data.get("meta") or {}) if isinstance(data.get("meta"), dict) else {},
        )
        with self._lock:
            self._runs[record.run_id] = record
        return record
