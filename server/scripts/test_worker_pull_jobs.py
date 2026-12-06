"""Worker 外连拉取：主系统本地 job 队列、认领、结果回传与产物读取。"""

from __future__ import annotations

import hashlib
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.delegate_agent import children as children_api


def assert_true(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _manifest(job_id: str, input_path: Path) -> dict:
    return {
        "protocol": "worker-file/v2",
        "job_id": job_id,
        "issued_at": "2026-12-01T00:00:00Z",
        "expires_at": "2027-01-01T00:00:00Z",
        "task": {"goal": "检查项目"},
        "inputs": [
            {
                "field": "input_0",
                "path": "code.txt",
                "size": input_path.stat().st_size,
                "sha256": _sha(input_path),
            }
        ],
        "permissions": {"read_scope": "computer_readonly", "write_scope": "job_sandbox", "allow_shell": False, "allow_cli": []},
        "output_policy": {"max_bytes": 1024 * 1024},
    }


def main() -> int:
    fake_child = {"child_id": "worker-1", "name": "测试机", "enabled": True, "auth": {"token": "test-token"}}
    with tempfile.TemporaryDirectory() as temp_dir:
        root = Path(temp_dir)
        data_root = root / "data"
        input_file = root / "code.txt"
        input_file.write_text("print('hi')\n", encoding="utf-8")
        manifest = _manifest("wjob-test-1", input_file)
        signature = children_api._sign_manifest(manifest, "test-token")

        with (
            patch.object(children_api, "DATA_PATH", str(data_root)),
            patch.object(children_api, "get_child", return_value=dict(fake_child)),
        ):
            queued = children_api.enqueue_child_job(
                "worker-1",
                manifest=manifest,
                signature=signature,
                inputs=[
                    {
                        "field": "input_0",
                        "path": "code.txt",
                        "size": input_file.stat().st_size,
                        "sha256": _sha(input_file),
                        "source": input_file,
                    }
                ],
            )
            assert_true(queued.get("status") == "queued", f"job was not queued: {queued}")

            claimed = children_api.claim_child_job("worker-1")
            job = claimed.get("job") or {}
            assert_true(job.get("job_id") == "wjob-test-1", f"claim failed: {claimed}")
            assert_true(job.get("signature") == signature, "manifest signature changed")
            input_path = children_api.child_job_input_file("worker-1", "wjob-test-1", "input_0")
            assert_true(input_path is not None and input_path.read_text(encoding="utf-8") == "print('hi')\n", "input was not mirrored")

            # a second claim while leased returns nothing
            assert_true(children_api.claim_child_job("worker-1").get("job") is None, "leased job was claimed twice")

            out = root / "out.txt"
            out.write_text("done\n", encoding="utf-8")
            result_manifest = {
                "protocol": "worker-file/v2",
                "job_id": "wjob-test-1",
                "status": "succeeded",
                "result_text": "检查完成",
                "artifacts": [{"path": "out.txt", "size": out.stat().st_size, "sha256": _sha(out)}],
            }
            result_sig = children_api._sign_manifest(result_manifest, "test-token")
            recorded = children_api.record_child_job_result(
                "worker-1",
                "wjob-test-1",
                result_manifest=result_manifest,
                result_signature=result_sig,
                artifacts=[{"field": "artifact_0", "path": "out.txt", "size": out.stat().st_size, "source": out}],
            )
            assert_true(recorded.get("success") and recorded.get("status") == "succeeded", f"result not stored: {recorded}")

            state = children_api.get_child_job("worker-1", "wjob-test-1")
            assert_true(state.get("response", {}).get("job", {}).get("status") == "succeeded", f"state wrong: {state}")
            downloaded = children_api.download_child_job_output("worker-1", "wjob-test-1", "out.txt")
            assert_true(downloaded.get("success"), f"artifact download failed: {downloaded}")
            assert_true(Path(downloaded["path"]).read_text(encoding="utf-8") == "done\n", "artifact content mismatch")

    print("worker pull job tests passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
