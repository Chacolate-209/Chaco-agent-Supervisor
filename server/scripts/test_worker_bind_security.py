#!/usr/bin/env python3
"""Binding + security checks for helper workers (no live Tailscale required)."""
from __future__ import annotations

import asyncio
import importlib.util
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKER_PROJECT = ROOT / "chaco_worker"
for p in (str(WORKER_PROJECT), str(ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)


def _load_children(tmp: Path):
    gp = types.ModuleType("server.app.core_tool.core.global_params")
    gp.DATA_PATH = str(tmp)
    gp.PROJECT_ROOT = str(ROOT)
    gp.CHACO_DATA_PATH = str(tmp / "chaco")
    gp.CHACO_TEMP_DIR = str(tmp / "chaco" / "temp")
    sys.modules["server.app.core_tool.core.global_params"] = gp
    mod_path = ROOT / "server/app/core_tool/delegate_agent/children.py"
    spec = importlib.util.spec_from_file_location("chaco_children_sec", mod_path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    mod.children_registry_path = lambda: (tmp / "remote_devices" / "workers.json").resolve()
    return mod


def test_bind_and_paths() -> None:
    with tempfile.TemporaryDirectory(prefix="ws-sec-") as tmp:
        children = _load_children(Path(tmp))
        assert children._normalize_child({"host": "169.254.169.254", "token": "x"}) is None
        assert children._normalize_child({"host": "not a host", "token": "x"}) is None
        entry = children._normalize_child({"host": "100.64.0.2", "port": 7100, "token": "secret-token"})
        assert entry and entry["transport"]["base_url"] == "http://100.64.0.2:7100"
        assert entry["auth"]["token"] == "secret-token"

        children.upsert_child(entry)
        listed = children.public_registry()
        assert listed["children"][0]["auth"]["token"] == ""
        assert listed["children"][0]["auth"]["has_token"] is True
        stored = children.get_child(entry["child_id"])
        assert stored["auth"]["token"] == "secret-token"

        children.upsert_child({"host": "100.64.0.2", "port": 7100, "name": "same-box"})
        again = children.load_children_registry()["children"]
        assert len(again) == 1
        assert again[0]["auth"]["token"] == "secret-token"
        assert again[0]["name"] == "same-box"

        dest = children.host_workspace_import_dir("../etc", "../../passwd", "a/../../secret.txt")
        text = dest.resolve().as_posix()
        assert "/worker_uploads/" in text
        assert "passwd" not in text
        assert text.startswith(Path(tmp).resolve().as_posix())
        print("BIND_AND_PATHS_OK")


async def test_worker_auth() -> None:
    from unittest.mock import patch as mock_patch

    from chaco_worker import executor as worker_executor
    from chaco_worker import local_cli
    from chaco_worker.app import create_worker_app
    from chaco_worker.config import WorkerConfig

    with tempfile.TemporaryDirectory(prefix="ws-auth-") as tmp:
        cfg = WorkerConfig(
            host="127.0.0.1",
            port=17333,
            shared_token="bind-token",
            worker_id="sec-worker",
            display_name="sec",
            data_root=Path(tmp) / "worker",
            allow_shell=False,
            allow_cli=False,
        )
        # Executor selection must be explicit: with no local CLI present a
        # signed job is refused instead of silently falling back to something.
        manifest = {
            "protocol": "worker-file/v2",
            "job_id": "wjob-no-cli-0001",
            "task": {"goal": "no cli"},
            "permissions": {"allow_cli": ["codex"]},
            "output_policy": {"max_bytes": 1024},
        }
        with mock_patch.object(local_cli, "detected_binaries", return_value={}):
            selection = worker_executor._select_executor(
                cfg, {"job_manifest": manifest}
            )
        assert selection["cli_id"] == "", selection

        app = create_worker_app(cfg)
        client = app.test_client()
        denied = await client.get("/v1/node-info")
        assert denied.status_code == 401
        wrong = await client.get("/v1/node-info", headers={"Authorization": "Bearer nope"})
        assert wrong.status_code == 401
        ok = await client.get("/v1/node-info", headers={"Authorization": "Bearer bind-token"})
        body = await ok.get_json()
        assert ok.status_code == 200
        assert body["protocol"] == "chaco-worker/v1"
        assert body["caps"]["workspace"] is True
        assert body["caps"]["privileged_tools_require_v2"] is True
        snapshot = await client.get("/v1/panel/snapshot", headers={"Authorization": "Bearer bind-token"})
        snapshot_body = await snapshot.get_json()
        assert snapshot.status_code == 200 and snapshot_body["success"] is True
        assert snapshot_body["master"]["error"] == "master_not_configured"
        invalid_panel = await client.post(
            "/v1/panel/config",
            headers={"Authorization": "Bearer bind-token"},
            json={"master_base_url": "not-a-url", "master_child_id": "sec-worker"},
        )
        assert invalid_panel.status_code == 400
        print("WORKER_AUTH_OK")


def main() -> int:
    test_bind_and_paths()
    asyncio.run(test_worker_auth())
    print("ALL_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
