"""Local CLI runs in the same project workspace must serialize across sessions."""

from __future__ import annotations

import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.delegate_agent import external


class WorkspaceGateTests(unittest.TestCase):
    def _providers(self):
        return {"codex": {"enabled": True}}

    def test_same_workspace_serializes_cli_runs(self):
        with tempfile.TemporaryDirectory() as temp:
            workspace = str(Path(temp) / "project")
            first_started = threading.Event()
            release = threading.Event()
            active = 0
            overlap = False
            started = []
            guard = threading.Lock()

            def runner(*, prompt, provider_cfg, session_state, on_output):
                nonlocal active, overlap
                with guard:
                    if active:
                        overlap = True
                    active += 1
                    started.append(prompt)
                if prompt == "one":
                    first_started.set()
                    self.assertTrue(release.wait(5))
                with guard:
                    active -= 1
                return {"success": True, "message": prompt, "result": {}}

            with patch.object(external, "_RUNNERS", {"codex": runner}):
                with ThreadPoolExecutor(max_workers=2) as pool:
                    first = pool.submit(
                        external.run_local_external,
                        target="codex",
                        prompt="one",
                        providers=self._providers(),
                        session_state={"workspace_dir": workspace},
                    )
                    self.assertTrue(first_started.wait(3))
                    second = pool.submit(
                        external.run_local_external,
                        target="codex",
                        prompt="two",
                        providers=self._providers(),
                        session_state={"workspace_dir": workspace},
                    )
                    time.sleep(0.25)
                    self.assertEqual(started, ["one"])
                    release.set()
                    self.assertEqual(first.result(timeout=5)[0], "codex")
                    self.assertEqual(second.result(timeout=5)[0], "codex")

            self.assertFalse(overlap)
            self.assertEqual(started, ["one", "two"])

    def test_different_workspaces_still_run_in_parallel(self):
        with tempfile.TemporaryDirectory() as temp:
            barrier = threading.Barrier(2, timeout=5)

            def runner(*, prompt, provider_cfg, session_state, on_output):
                barrier.wait()
                return {"success": True, "message": prompt, "result": {}}

            with patch.object(external, "_RUNNERS", {"codex": runner}):
                with ThreadPoolExecutor(max_workers=2) as pool:
                    futures = [
                        pool.submit(
                            external.run_local_external,
                            target="codex",
                            prompt=prompt,
                            providers=self._providers(),
                            session_state={"workspace_dir": str(Path(temp) / prompt)},
                        )
                        for prompt in ("left", "right")
                    ]
                    for future in futures:
                        self.assertEqual(future.result(timeout=10)[0], "codex")

    def test_template_workspace_is_used_when_session_state_has_no_workspace(self):
        with tempfile.TemporaryDirectory() as temp:
            workspace = str(Path(temp) / "project")
            first_started = threading.Event()
            release = threading.Event()
            started = []
            guard = threading.Lock()

            def runner(*, prompt, provider_cfg, session_state, on_output):
                with guard:
                    started.append(prompt)
                if prompt == "one":
                    first_started.set()
                    self.assertTrue(release.wait(5))
                return {"success": True, "message": prompt, "result": {}}

            providers = {
                "codex": {
                    "enabled": True,
                    "templateVars": {"WORKSPACE_DIR": workspace},
                }
            }
            with patch.object(external, "_RUNNERS", {"codex": runner}):
                with ThreadPoolExecutor(max_workers=2) as pool:
                    first = pool.submit(
                        external.run_local_external,
                        target="codex",
                        prompt="one",
                        providers=providers,
                    )
                    self.assertTrue(first_started.wait(3))
                    second = pool.submit(
                        external.run_local_external,
                        target="codex",
                        prompt="two",
                        providers=providers,
                    )
                    time.sleep(0.25)
                    with guard:
                        self.assertEqual(started, ["one"])
                    release.set()
                    first.result(timeout=5)
                    second.result(timeout=5)


if __name__ == "__main__":
    unittest.main(verbosity=2)
