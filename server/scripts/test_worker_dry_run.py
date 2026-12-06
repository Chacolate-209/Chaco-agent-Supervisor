#!/usr/bin/env python3
"""Smoke: worker run store + dry executor + children registry helpers."""

from __future__ import annotations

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
    spec = importlib.util.spec_from_file_location("chaco_children_mod", mod_path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    mod.children_registry_path = lambda: (tmp / "remote_devices" / "workers.json").resolve()
    return mod


def main() -> int:
    from chaco_worker.config import WorkerConfig
    from chaco_worker.executor import execute_run
    from chaco_worker.run_store import RunStore

    with tempfile.TemporaryDirectory(prefix="chaco-worker-smoke-") as tmp:
        data_root = Path(tmp) / "worker"
        cfg = WorkerConfig(
            host="127.0.0.1",
            port=17100,
            shared_token="smoke-token",
            worker_id="worker-smoke",
            display_name="smoke",
            data_root=data_root,
            dry_run_default=True,
        )
        store = RunStore(cfg.runs_dir)
        record = store.create_run(goal="smoke goal", meta={"test": True})
        result = execute_run(
            store=store,
            config=cfg,
            run_id=record.run_id,
            payload={"dry_run": True, "goal": "smoke goal", "context": {"scratch_seed": "hello"}},
        )
        assert result.get("success"), result
        latest = store.get(record.run_id)
        assert latest and latest.status == "succeeded", latest
        scratch = Path(latest.meta["run_root"]) / "run_memory" / "scratch.md"
        assert scratch.is_file() and "hello" in scratch.read_text(encoding="utf-8")
        print("WORKER_DRY_RUN_OK", latest.run_id)

        children_api = _load_children(Path(tmp))
        children_api.upsert_child(
            {
                "child_id": "child-smoke",
                "name": "smoke-child",
                "host": "100.64.0.2",
                "port": 7100,
                "token": "smoke-token",
            }
        )
        child = children_api.get_child("child-smoke")
        assert child and "100.64.0.2" in child["transport"]["base_url"]
        approved = Path(tmp) / "chaco" / "temp" / "worker-input.txt"
        approved.parent.mkdir(parents=True, exist_ok=True)
        approved.write_text("master-controlled input", encoding="utf-8")
        package = children_api.build_child_job_manifest(
            "child-smoke",
            goal="inspect the input",
            input_files=[{"source_path": str(approved), "path": "brief/input.txt"}],
        )
        assert package["manifest"]["protocol"] == "worker-file/v2", package
        assert package["manifest"]["inputs"][0]["path"] == "brief/input.txt", package
        children_api.delete_child("child-smoke")
        print("CHILDREN_REGISTRY_OK", child["transport"]["base_url"], package["manifest"]["job_id"])

    print("ALL_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
