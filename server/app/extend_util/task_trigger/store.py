from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from server.app.core_tool.core.global_params import DATA_PATH


class TaskTriggerStore:
    def __init__(self) -> None:
        self.root = Path(DATA_PATH).resolve() / "task_trigger"
        self.triggers_file = self.root / "triggers.json"
        self.events_file = self.root / "events.json"
        self.deliveries_file = self.root / "deliveries.json"
        self.scheduler_state_file = self.root / "scheduler_state.json"

    def list_triggers(self) -> List[Dict[str, Any]]:
        data = self._read_json(self.triggers_file, default=[])
        return data if isinstance(data, list) else []

    def write_triggers(self, items: List[Dict[str, Any]]) -> None:
        self._write_json(self.triggers_file, items)

    def list_events(self) -> List[Dict[str, Any]]:
        data = self._read_json(self.events_file, default=[])
        return data if isinstance(data, list) else []

    def write_events(self, items: List[Dict[str, Any]]) -> None:
        self._write_json(self.events_file, items)

    def list_deliveries(self) -> List[Dict[str, Any]]:
        data = self._read_json(self.deliveries_file, default=[])
        return data if isinstance(data, list) else []

    def write_deliveries(self, items: List[Dict[str, Any]]) -> None:
        self._write_json(self.deliveries_file, items)

    def get_scheduler_state(self) -> Dict[str, Any]:
        data = self._read_json(self.scheduler_state_file, default={})
        return data if isinstance(data, dict) else {}

    def write_scheduler_state(self, state: Dict[str, Any]) -> None:
        self._write_json(self.scheduler_state_file, state)

    def _read_json(self, path: Path, *, default: Any) -> Any:
        try:
            if not path.exists():
                return default
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return default

    def _write_json(self, path: Path, value: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
