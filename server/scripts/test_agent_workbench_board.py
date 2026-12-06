from __future__ import annotations

import tempfile
import threading
import time
import unittest
from pathlib import Path

from server.app.core_tool.agent_workbench._board import BoardMixin
from server.app.core_tool.agent_workbench._runs import RunMixin
from server.app.core_tool.agent_workbench._util import UtilMixin


class _BoardHarness(BoardMixin, UtilMixin):
    def __init__(self, root: str) -> None:
        self.data_root = Path(root)
        self._lock = threading.Lock()
        self._profiles = [{"id": "role-a"}, {"id": "role-b"}]

    def list_profiles(self):
        return list(self._profiles)


class _RunLockHarness(RunMixin):
    def __init__(self) -> None:
        self._role_run_locks = {}
        self._role_run_locks_guard = threading.Lock()
        self._active = {}
        self.overlap = []

    def get_run(self, run_id: str):
        return {"run_id": run_id, "agent_id": run_id.split("-")[0]}

    def _execute_run_serial(self, run_id: str):
        role_id = run_id.split("-")[0]
        self._active[role_id] = self._active.get(role_id, 0) + 1
        if self._active[role_id] > 1:
            self.overlap.append(role_id)
        time.sleep(0.04)
        self._active[role_id] -= 1
        return {"run_id": run_id}


class AgentWorkbenchBoardTest(unittest.TestCase):
    def test_board_assignment_moves_a_role_between_stations(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            service = _BoardHarness(root)
            self.assertEqual(len(service.get_board()["stations"]), 6)
            service.assign_board_station("station-01", {"role_id": "role-a"})
            board = service.assign_board_station("station-02", {"role_id": "role-a"})
            self.assertEqual(board["stations"][0]["role_id"], "")
            self.assertEqual(board["stations"][1]["role_id"], "role-a")

    def test_unknown_role_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            service = _BoardHarness(root)
            with self.assertRaises(ValueError):
                service.assign_board_station("station-01", {"role_id": "missing"})

    def test_same_role_runs_are_serialized(self) -> None:
        service = _RunLockHarness()
        threads = [
            threading.Thread(target=service._execute_run, args=(run_id,))
            for run_id in ("alpha-1", "alpha-2", "beta-1")
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(service.overlap, [])


if __name__ == "__main__":
    unittest.main()
