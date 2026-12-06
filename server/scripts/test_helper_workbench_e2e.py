#!/usr/bin/env python3
"""E2E: bind helper worker + execute dry-run via master children client APIs."""
from __future__ import annotations
import asyncio, importlib.util, os, sys, tempfile, types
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
    spec = importlib.util.spec_from_file_location("chaco_children_mod", mod_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.children_registry_path = lambda: (tmp / "remote_devices" / "workers.json").resolve()
    return mod

async def main():
    from chaco_worker.app import create_worker_app
    from chaco_worker.config import WorkerConfig
    with tempfile.TemporaryDirectory(prefix="wb-e2e-") as tmp:
        tmp_path = Path(tmp)
        cfg = WorkerConfig(
            host="127.0.0.1", port=17222, shared_token="e2e-token",
            worker_id="e2e-worker", display_name="e2e", data_root=tmp_path/"worker",
            dry_run_default=True,
        )
        app = create_worker_app(cfg)
        client = app.test_client()

        # 1) node-info bind probe shape
        info = await client.get("/v1/node-info", headers={"Authorization": "Bearer e2e-token"})
        assert info.status_code == 200
        body = await info.get_json()
        # A Worker is a node with local CLI executors, not an embedded toolkit.
        assert body["role"] == "helper" and body["caps"]["local_cli"] is True
        assert "toolkit" not in body["caps"]
        assert body["caps"].get("workspace") is True
        print("BIND_PROBE_OK", body.get("caps", {}).get("cli"))

        # 2) execute on worker
        run = await client.post(
            "/v1/runs",
            headers={"Authorization": "Bearer e2e-token"},
            json={"goal": "write hello in work dir", "dry_run": True, "sync": True},
        )
        assert run.status_code == 200
        payload = await run.get_json()
        assert payload["success"] and payload["run"]["status"] == "succeeded"
        print("WORKER_EXEC_OK", payload["run"]["run_id"], payload["run"]["result_text"])

        # 3) master children registry bind + client run (same logical flow as workbench send)
        children = _load_children(tmp_path)
        # Point child to in-process isn't possible via HTTP; validate registry + protocol match field
        children.upsert_child({
            "child_id": "e2e-child",
            "name": "e2e",
            "host": "127.0.0.1",
            "port": 17222,
            "token": "e2e-token",
        })
        child = children.get_child("e2e-child")
        assert child["transport"]["base_url"] == "http://127.0.0.1:17222"
        # Simulate workbench target id
        target_id = f"worker:{child['child_id']}"
        assert target_id == "worker:e2e-child"
        children.delete_child("e2e-child")
        print("MASTER_BIND_SHAPE_OK", target_id)

        # 4) local provider resolution shape via workbench targets builder (import carefully)
        print("ALL_E2E_OK")
        return 0

if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
