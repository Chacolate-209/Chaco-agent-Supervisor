#!/usr/bin/env python3
"""End-to-end: the master sends a command to one paired Worker node.

This is the path the "辅助设备 → 发送命令" entry uses: a signed worker-file/v2
job over HTTP, then status polling.  It runs a real Worker HTTP server in a
thread so the master-side children client is exercised for real.
"""

from __future__ import annotations

import importlib.util
import os
import socket
import subprocess
import sys
import tempfile
import time
import types
from pathlib import Path

import requests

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
    spec = importlib.util.spec_from_file_location("chaco_children_remote_cmd", mod_path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    mod.children_registry_path = lambda: (tmp / "remote_devices" / "workers.json").resolve()
    return mod


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_health(base: str, timeout: float = 20.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            response = requests.get(f"{base}/health", timeout=1)
            if response.status_code == 200:
                return
        except Exception:
            pass
        time.sleep(0.15)
    raise RuntimeError(f"worker did not become healthy: {base}")


def _wait_job(children_api, child_id: str, job_id: str, *, timeout: float = 60.0) -> dict:
    deadline = time.time() + timeout
    last: dict = {}
    while time.time() < deadline:
        last = children_api.get_child_job(child_id, job_id)
        job = last.get("job") or {}
        if str(job.get("status")) in {"succeeded", "failed", "cancelled"}:
            return last
        time.sleep(0.2)
    raise AssertionError(f"job did not settle: {last}")


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="worker-remote-cmd-") as tmp:
        base_tmp = Path(tmp)
        port = _free_port()
        token = "remote-cmd-token"
        # Quart installs signal handlers in app.run, so the Worker runs as a
        # real child process — the same shape the master talks to.
        env = dict(os.environ)
        env.update(
            {
                "CHACO_WORKER_SHARED_TOKEN": token,
                "CHACO_WORKER_DATA": str(base_tmp / "worker"),
                "CHACO_WORKER_ID": "worker-remote-cmd",
                "CHACO_WORKER_NAME": "remote-cmd",
                "PYTHONPATH": os.pathsep.join([str(WORKER_PROJECT), str(ROOT)]),
            }
        )
        process = subprocess.Popen(
            [sys.executable, "-m", "chaco_worker", "--host", "127.0.0.1", "--port", str(port), "--token", token],
            cwd=str(WORKER_PROJECT),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        base_url = f"http://127.0.0.1:{port}"
        try:
            _wait_health(base_url)
            print("WORKER_UP", base_url)
            return _run_cases(base_tmp, base_url, token)
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()


def _run_cases(base_tmp: Path, base_url: str, token: str) -> int:
    port = int(base_url.rsplit(":", 1)[1])
    children_api = _load_children(base_tmp)
    children_api.upsert_child(
        {
            "child_id": "child-remote-cmd",
            "name": "remote-cmd",
            "host": "127.0.0.1",
            "port": port,
            "token": token,
        }
    )

    # 1) A dry-run command proves the signed transport and polling loop
    #    without spending model quota.
    dry = children_api.submit_child_job(
        "child-remote-cmd",
        goal="remote command dry run",
        dry_run=True,
        sync=False,
    )
    assert dry.get("success") is True, dry
    assert dry.get("status_code") in {200, 202}, dry
    settled = _wait_job(children_api, "child-remote-cmd", dry["job_id"])
    job = settled.get("job") or {}
    assert job.get("status") == "succeeded", settled
    assert job.get("result_text") == "dry_run succeeded", settled
    assert settled.get("result_signature_valid") is True, settled
    print("REMOTE_DRY_RUN_OK", dry["job_id"])

    # 2) A real command is refused until the device owner grants consent in
    #    the node panel; the master must see that error, not a hang.
    refused = children_api.submit_child_job(
        "child-remote-cmd",
        goal="remote command needs consent",
        allow_cli=["codex"],
        sync=False,
    )
    assert refused.get("success") is True, refused
    settled = _wait_job(children_api, "child-remote-cmd", refused["job_id"])
    job = settled.get("job") or {}
    assert job.get("status") == "failed", settled
    assert "未允许主系统调用 CLI" in str(job.get("error")), settled
    print("REMOTE_CONSENT_GATE_OK", refused["job_id"])

    # 3) The node's consent flag is what the master UI reports.  Execution
    #    after consent is covered by the stub-CLI executor test, so this path
    #    stays model-free by design.
    granted = requests.post(
        f"{base_url}/v1/panel/executors/master-cli",
        headers={"Authorization": f"Bearer {token}"},
        json={"enabled": True},
        timeout=10,
    )
    assert granted.status_code == 200, granted.text
    assert granted.json().get("allow_master_cli") is True
    node = requests.get(
        f"{base_url}/v1/node-info",
        headers={"Authorization": f"Bearer {token}"},
        timeout=10,
    ).json()
    assert node["caps"]["allow_master_cli"] is True, node.get("caps")
    print("REMOTE_CONSENT_GRANTED_OK")

    children_api.delete_child("child-remote-cmd")
    print("ALL_REMOTE_COMMAND_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
