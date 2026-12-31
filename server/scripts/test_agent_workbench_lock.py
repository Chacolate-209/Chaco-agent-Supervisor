from __future__ import annotations

import threading
import time
import unittest

from server.app.core_tool.agent_workbench._runs import RunMixin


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


class AgentWorkbenchLockTest(unittest.TestCase):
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
