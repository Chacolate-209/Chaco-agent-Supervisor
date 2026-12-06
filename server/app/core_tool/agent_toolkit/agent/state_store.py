import json
import time
import uuid
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class TaskStateStore:
    """
    File-based task state store for resume/rollback.

    One task = one JSON file.
    """

    def __init__(self, base_dir: Union[str, Path] = ".agent_toolkit/state") -> None:
        self.base_dir = Path(base_dir).resolve()
        self.base_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def build_task_id() -> str:
        return f"task_{uuid.uuid4().hex[:12]}"

    def _task_file(self, task_id: str) -> Path:
        return self.base_dir / f"{task_id}.json"

    def create_state(
        self,
        *,
        task_id: str,
        query: str,
        runtime: Dict[str, Any],
        messages: List[Dict[str, Any]],
        meta: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        now = _utc_now()
        return {
            "task_id": task_id,
            "query": query,
            "status": "running",
            "created_at": now,
            "updated_at": now,
            "runtime": deepcopy(runtime),
            "messages": deepcopy(messages),
            "file_state": {},
            "meta": deepcopy(meta or {}),
            "result": None,
            "error": None,
            "checkpoints": [],
        }

    def load(self, task_id: str) -> Optional[Dict[str, Any]]:
        path = self._task_file(task_id)
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def save(self, state: Dict[str, Any]) -> None:
        state["updated_at"] = _utc_now()
        task_id = state["task_id"]
        path = self._task_file(task_id)
        payload = json.dumps(state, ensure_ascii=False, indent=2)
        retries = 5
        base_sleep = 0.05
        last_error: Optional[Exception] = None

        for attempt in range(retries):
            temp_path = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
            try:
                temp_path.write_text(payload, encoding="utf-8")
                temp_path.replace(path)
                return
            except OSError as exc:
                last_error = exc
                winerror = int(getattr(exc, "winerror", 0) or 0)
                errno_code = int(getattr(exc, "errno", 0) or 0)
                retryable = winerror in {5, 32} or errno_code in {13}
                try:
                    if temp_path.exists():
                        temp_path.unlink()
                except Exception:
                    pass
                if not retryable or attempt >= retries - 1:
                    raise
                time.sleep(base_sleep * (2 ** attempt))

        if last_error is not None:
            raise last_error

    def add_checkpoint(
        self,
        state: Dict[str, Any],
        *,
        reason: str,
        checkpoint_id: Optional[str] = None,
        max_checkpoints: Optional[int] = None,
    ) -> Dict[str, Any]:
        checkpoint = {
            "id": checkpoint_id or f"cp_{uuid.uuid4().hex[:8]}",
            "created_at": _utc_now(),
            "reason": reason,
            "runtime": deepcopy(state.get("runtime", {})),
            "messages": deepcopy(state.get("messages", [])),
            "file_state": deepcopy(state.get("file_state", {})),
            "context_layers": deepcopy(state.get("context_layers", {})),
            "compaction": deepcopy(state.get("compaction", {})),
        }
        checkpoints = state.setdefault("checkpoints", [])
        checkpoints.append(checkpoint)
        if max_checkpoints is not None and max_checkpoints > 0:
            overflow = len(checkpoints) - max_checkpoints
            if overflow > 0:
                del checkpoints[:overflow]
        return checkpoint

    def list_checkpoints(self, state: Dict[str, Any]) -> List[Dict[str, Any]]:
        return deepcopy(state.get("checkpoints", []))

    def rollback(
        self,
        state: Dict[str, Any],
        checkpoint: Union[str, int],
    ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        checkpoints = state.get("checkpoints", [])
        if not checkpoints:
            raise ValueError("No checkpoints available for rollback")

        selected: Optional[Dict[str, Any]] = None
        if isinstance(checkpoint, int):
            idx = checkpoint
            if idx < 0:
                idx = len(checkpoints) + idx
            if idx < 0 or idx >= len(checkpoints):
                raise ValueError(f"Checkpoint index out of range: {checkpoint}")
            selected = checkpoints[idx]
        else:
            for item in checkpoints:
                if item.get("id") == checkpoint:
                    selected = item
                    break
            if selected is None:
                raise ValueError(f"Checkpoint id not found: {checkpoint}")

        state["runtime"] = deepcopy(selected.get("runtime", {}))
        state["messages"] = deepcopy(selected.get("messages", []))
        state["file_state"] = deepcopy(selected.get("file_state", {}))
        state["context_layers"] = deepcopy(selected.get("context_layers", {}))
        state["compaction"] = deepcopy(selected.get("compaction", {}))
        state["status"] = "running"
        state["error"] = None
        state["result"] = None
        return state, deepcopy(selected)
