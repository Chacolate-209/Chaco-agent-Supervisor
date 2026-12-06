#!/usr/bin/env python3
"""Contract smoke test for signed, sandboxed Worker file jobs."""

from __future__ import annotations

import asyncio
import io
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from werkzeug.datastructures import FileStorage

ROOT = Path(__file__).resolve().parents[2]
WORKER_PROJECT = ROOT / "chaco_worker"
for path in (str(WORKER_PROJECT), str(ROOT)):
    if path not in sys.path:
        sys.path.insert(0, path)


async def main() -> int:
    from chaco_worker.app import create_worker_app
    from chaco_worker.config import WorkerConfig
    from chaco_worker.job_manifest import JOB_PROTOCOL, sha256_file, sign_manifest

    with tempfile.TemporaryDirectory(prefix="chaco-worker-v2-") as tmp:
        data_root = Path(tmp) / "worker"
        source = Path(tmp) / "brief.txt"
        source.write_text("brief", encoding="utf-8")
        manifest = {
            "protocol": JOB_PROTOCOL,
            "job_id": "wjob-contract-test-01",
            "issued_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat().replace("+00:00", "Z"),
            "task": {"goal": "summarize the supplied brief"},
            "inputs": [{"field": "input_0", "path": "source/brief.txt", "size": source.stat().st_size, "sha256": sha256_file(source)}],
            "permissions": {"read_scope": "computer_readonly", "write_scope": "job_sandbox", "allow_shell": False, "allow_cli": []},
            "output_policy": {"max_bytes": 1024 * 1024},
        }
        token = "contract-token"
        app = create_worker_app(WorkerConfig(data_root=data_root, shared_token=token, dry_run_default=True))
        client = app.test_client()
        response = await client.post(
            "/v2/jobs",
            headers={"Authorization": f"Bearer {token}"},
            form={"manifest": __import__("json").dumps(manifest), "signature": sign_manifest(manifest, token), "sync": "1", "dry_run": "1"},
            files={"input_0": FileStorage(stream=io.BytesIO(source.read_bytes()), filename="brief.txt")},
        )
        body = await response.get_json()
        assert response.status_code == 200 and body.get("success"), body
        job = body["run"]
        root = Path(job["meta"]["run_root"])
        assert (root / "input" / "source" / "brief.txt").read_text(encoding="utf-8") == "brief"
        assert (root / "out" / "summary.md").is_file()
        assert not (data_root / "workspace" / "temp" / "runs" / manifest["job_id"]).exists()
        state = await client.get(f"/v2/jobs/{manifest['job_id']}", headers={"Authorization": f"Bearer {token}"})
        state_body = await state.get_json()
        assert state_body.get("result_manifest", {}).get("artifacts"), state_body
        print("WORKER_FILE_V2_OK", manifest["job_id"])
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
