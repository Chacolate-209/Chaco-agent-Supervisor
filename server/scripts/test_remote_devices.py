from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server.app.core_tool import remote_devices
from server.app.core_tool.distributed_dev import service as distributed_dev


def main() -> int:
    config = {
        "device": {
            "deviceId": "main-box",
            "displayName": "Main Box",
            "purpose": "coding",
            "tags": ["main"],
        },
        "providers": {
            "codex": {
                "enabled": True,
                "timeoutSec": 300,
                "workdir": "PROJECT",
                "requiredEnv": [],
                "skillsScanEnabled": False,
            },
            "claude": {"enabled": False},
        },
    }
    workers = {
        "children": [
            {
                "child_id": "worker-a",
                "name": "Worker A",
                "enabled": True,
                "transport": {"base_url": "http://100.64.0.2:7100"},
                "auth": {"token": "secret", "token_env": "CHACO_WORKER_SHARED_TOKEN"},
                "caps": {"local_cli": True, "executors": ["codex"], "cli": ["codex"]},
            }
        ]
    }
    installs = {
        "codex": {"binary_available": True, "binary": "codex", "binary_path": "codex"},
        "claude": {"binary_available": False, "binary": "claude", "binary_path": ""},
    }
    with (
        patch.object(remote_devices, "load_children_registry", return_value=workers),
        patch.object(remote_devices, "detect_cli_installs", return_value=installs),
    ):
        inventory = remote_devices.build_workbench_inventory(config, selected_target="worker:worker-a")

    targets = {item["target_id"]: item for item in inventory["targets"]}
    assert targets["local-codex"]["target_kind"] == "local_provider"
    assert targets["worker:worker-a"]["target_kind"] == "remote_worker"
    assert targets["worker:worker-a"]["selected"] is True
    assert inventory["remote_workers"][0]["caps"]["local_cli"] is True

    normalized = remote_devices.normalize_device_config(
        {
            "deviceId": "renamed",
            "displayName": "Renamed",
            "advertiseUrl": "http://should-not-survive",
            "allowInbound": True,
        }
    )
    assert normalized["deviceId"] == "renamed"
    assert "advertiseUrl" not in normalized
    assert "allowInbound" not in normalized

    resolved = remote_devices.resolve_local_provider(config, "local-codex")
    assert resolved["provider_name"] == "codex"
    assert remote_devices.resolve_local_provider(config, "local-claude") == {}

    distributed_service = object.__new__(distributed_dev.DistributedDevService)
    worker_target = {
        "target_id": "worker:worker-a",
        "target_kind": "remote_worker",
        "worker_id": "worker-a",
        "enabled": True,
        "available": True,
        "capabilities": {"cli": ["codex"]},
    }
    worker_response = {
        "success": True,
        "response": {
            "run": {
                "status": "completed",
                "result_text": "worker complete",
                "artifacts": [{"path": "result.txt"}],
            }
        },
    }
    with patch.object(distributed_dev, "submit_child_job", return_value=worker_response) as submit:
        run_result = distributed_service._run_target(
            {"job_id": "job-a", "subtask_id": "task-a", "worker_id": "worker-a"},
            worker_target,
            "Implement the change",
        )
    assert run_result["success"] is True
    assert run_result["message"] == "worker complete"
    assert run_result["result"]["worker_id"] == "worker-a"
    submit.assert_called_once_with(
        "worker-a",
        goal="Implement the change",
        input_files=[],
        context={"source": "distributed_dev", "job_id": "job-a", "subtask_id": "task-a"},
        allow_shell=True,
        allow_cli=["codex"],
        sync=True,
    )
    print("REMOTE_DEVICES_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
