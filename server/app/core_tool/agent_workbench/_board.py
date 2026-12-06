from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List


class BoardMixin:
    """Persistent, presentation-only workbench floor layout.

    Runs, schedules and conversations remain canonical in their existing stores;
    this file only remembers which role is shown at each workstation.
    """

    DEFAULT_WORKSTATIONS = (
        ("station-01", "工位", 4, 13),
        ("station-02", "工位", 36, 9),
        ("station-03", "工位", 68, 14),
        ("station-04", "工位", 5, 54),
        ("station-05", "工位", 37, 49),
        ("station-06", "工位", 69, 55),
    )

    @property
    def board_file(self) -> Path:
        return self.data_root / "agent_workbench" / "board.json"

    def get_board(self) -> Dict[str, Any]:
        profiles = {
            str(item.get("id") or "").strip()
            for item in self.list_profiles()
            if str(item.get("id") or "").strip()
        }
        raw = self._read_json(self.board_file, default={})
        raw_version = int(raw.get("version") or 0) if isinstance(raw, dict) else 0
        stored = raw.get("stations") if isinstance(raw, dict) and isinstance(raw.get("stations"), list) else []
        stored_by_id = {
            str(item.get("id") or "").strip(): dict(item)
            for item in stored
            if isinstance(item, dict) and str(item.get("id") or "").strip()
        }
        stations: List[Dict[str, Any]] = []
        assigned_roles: set[str] = set()
        changed = False
        for station_id, label, x, y in self.DEFAULT_WORKSTATIONS:
            source = stored_by_id.get(station_id, {})
            role_id = str(source.get("role_id") or "").strip()
            if role_id not in profiles or role_id in assigned_roles:
                if role_id:
                    changed = True
                role_id = ""
            if role_id:
                assigned_roles.add(role_id)
            stations.append({
                "id": station_id,
                "label": str(source.get("label") or label).strip() if raw_version >= 3 else label,
                "x": self._bounded_number(source.get("x") if raw_version >= 2 else x, x),
                "y": self._bounded_number(source.get("y") if raw_version >= 2 else y, y),
                "role_id": role_id,
            })
        board = {"version": 3, "stations": stations}
        if changed or raw_version < 3 or not self.board_file.exists():
            self._write_board(board)
        return board

    def assign_board_station(self, station_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        station_key = str(station_id or "").strip()
        role_id = str(payload.get("role_id") or "").strip()
        profile_ids = {
            str(item.get("id") or "").strip()
            for item in self.list_profiles()
            if str(item.get("id") or "").strip()
        }
        if role_id and role_id not in profile_ids:
            raise ValueError("角色不存在")
        with self._lock:
            board = self.get_board()
            target = next((item for item in board["stations"] if item["id"] == station_key), None)
            if target is None:
                raise ValueError("工位不存在")
            if role_id:
                for item in board["stations"]:
                    if item["id"] != station_key and item.get("role_id") == role_id:
                        item["role_id"] = ""
            target["role_id"] = role_id
            self._write_board(board)
        return board

    def update_board_layout(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        updates = payload.get("stations") if isinstance(payload.get("stations"), list) else []
        with self._lock:
            board = self.get_board()
            by_id = {item["id"]: item for item in board["stations"]}
            for raw in updates:
                if not isinstance(raw, dict):
                    continue
                item = by_id.get(str(raw.get("id") or "").strip())
                if not item:
                    continue
                item["x"] = self._bounded_number(raw.get("x"), item["x"])
                item["y"] = self._bounded_number(raw.get("y"), item["y"])
            self._write_board(board)
        return board

    def _write_board(self, board: Dict[str, Any]) -> None:
        self.board_file.parent.mkdir(parents=True, exist_ok=True)
        self.board_file.write_text(json.dumps(board, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    @staticmethod
    def _bounded_number(value: Any, fallback: float) -> float:
        try:
            return max(0.0, min(float(value), 88.0))
        except (TypeError, ValueError):
            return float(fallback)
