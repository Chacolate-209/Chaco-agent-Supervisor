#!/usr/bin/env python3
"""Local-CLI executor tests for the companion Worker.

The Worker no longer embeds the main system's agent toolkit: a task is handed
to a locally installed CLI.  These tests cover the three output parsers, one
end-to-end signed job through a stub CLI, and the timeout path, without needing
a real model or API key.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
WORKER_PROJECT = ROOT / "chaco_worker"
if str(WORKER_PROJECT) not in sys.path:
    sys.path.insert(0, str(WORKER_PROJECT))

from chaco_worker import executor, local_cli, panel_store  # noqa: E402
from chaco_worker.config import WorkerConfig  # noqa: E402
from chaco_worker.run_store import RunStore  # noqa: E402


STUB_CLI = '''
import json, sys, time
from pathlib import Path

mode = sys.argv[1] if len(sys.argv) > 1 else "ok"
goal = sys.stdin.read()
if mode == "sleep":
    time.sleep(30)
    sys.exit(0)
out = Path("out")
out.mkdir(parents=True, exist_ok=True)
(out / "report.md").write_text("# stub\\n\\n" + goal, encoding="utf-8")
print(json.dumps({"type": "session", "sessionId": "session-stub"}))
print(json.dumps({"type": "final", "text": "stub finished", "reason": {"kind": "completed"}}))
'''


def _parse_ok() -> None:
    dsh = local_cli._parse_dsh(
        "\n".join(
            [
                json.dumps({"type": "session", "sessionId": "session-1"}),
                json.dumps({"type": "status", "phase": "turn_end", "reason": {"kind": "completed"}}),
                json.dumps({"type": "final", "text": "hello there", "reason": {"kind": "completed"}}),
            ]
        ),
        "",
    )
    assert dsh["text"] == "hello there", dsh
    assert dsh["completed"] is True, dsh
    assert dsh["session_id"] == "session-1", dsh

    failed = local_cli._parse_dsh(
        json.dumps(
            {
                "type": "status",
                "phase": "turn_end",
                "reason": {"kind": "error", "error": {"message": "no api key"}},
            }
        ),
        "",
    )
    assert failed["completed"] is False, failed
    assert "no api key" in failed["text"], failed

    codex = local_cli._parse_codex(
        "\n".join(
            [
                json.dumps({"type": "thread.started", "thread_id": "t-1"}),
                json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "codex says hi"}}),
                json.dumps({"type": "turn.completed", "usage": {}}),
            ]
        ),
        "",
    )
    assert codex["completed"] is True and codex["text"] == "codex says hi", codex
    assert codex["session_id"] == "t-1", codex

    claude = local_cli._parse_claude(
        "\n".join(
            [
                json.dumps({"type": "system", "subtype": "init", "session_id": "c-1"}),
                json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "claude hi"}]}}),
                json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "claude hi"}),
            ]
        ),
        "",
    )
    assert claude["completed"] is True and claude["text"] == "claude hi", claude
    print("PARSERS_OK")


def _stub_setup(tmp: Path) -> Path:
    tmp.mkdir(parents=True, exist_ok=True)
    stub = tmp / "stub_cli.py"
    stub.write_text(STUB_CLI, encoding="utf-8")
    return stub


def _install_stub(stub: Path, mode: str = "ok"):
    return [
        patch.object(local_cli, "detected_binaries", return_value={"deepseek_harness": sys.executable}),
        patch.dict(
            local_cli._BUILDERS,
            {"deepseek_harness": lambda binary: ([binary, str(stub), mode], "stdin")},
        ),
    ]


def _run_task_ok(tmp: Path) -> None:
    stub = _stub_setup(tmp)
    job_dir = tmp / "job"
    patches = _install_stub(stub)
    with patches[0], patches[1]:
        result = local_cli.run_task(
            run_id="wrun-testrun0001",
            cli_id="dsh",
            prompt="hi",
            work_dir=job_dir,
            timeout_sec=60,
        )
    assert result["success"] is True, result
    assert result["text"] == "stub finished", result
    # ``dsh`` is accepted as a friendly alias for the canonical executor id.
    assert result["cli_id"] == "deepseek_harness", result
    assert (job_dir / "out" / "report.md").is_file()
    print("RUN_TASK_OK")


def _signed_job_end_to_end(tmp: Path) -> None:
    stub = _stub_setup(tmp)
    data_root = tmp / "worker-data"
    store = RunStore(data_root / "runs")
    cfg = WorkerConfig(
        shared_token="token",
        worker_id="worker-local-cli-test",
        data_root=data_root,
        allow_cli=True,
    )
    manifest = {
        "protocol": "worker-file/v2",
        "job_id": "wjob-testsigned0001",
        "task": {"goal": "整理材料并给出结论"},
        "permissions": {"allow_shell": False, "allow_cli": ["dsh"]},
        "output_policy": {"max_bytes": 1024 * 1024},
    }
    record = store.create_run(
        goal="整理材料并给出结论",
        run_id=manifest["job_id"],
        meta={"job_manifest": manifest},
    )
    patches = _install_stub(stub)
    with patches[0], patches[1]:
        result = executor.execute_run(
            store=store,
            config=cfg,
            run_id=record.run_id,
            payload={"goal": record.goal, "job_manifest": manifest},
        )
    assert result["success"] is True, result
    run = store.get(record.run_id)
    assert run is not None
    assert run.status == "succeeded", run.to_dict()
    assert run.meta["executor"] == "local_cli", run.meta
    assert run.meta["cli_id"] == "deepseek_harness", run.meta
    assert run.meta["origin"] == "master_job", run.meta
    assert [item["path"] for item in run.artifacts] == ["report.md"], run.artifacts
    # The signed job must run inside its own sandbox root.
    assert run.workspace.endswith(manifest["job_id"]), run.workspace
    print("SIGNED_JOB_OK", run.run_id, run.meta["cli_id"])


def _signed_job_requires_consent(tmp: Path) -> None:
    stub = _stub_setup(tmp)
    data_root = tmp / "consent-data"
    store = RunStore(data_root / "runs")
    cfg = WorkerConfig(
        shared_token="token",
        worker_id="worker-consent-test",
        data_root=data_root,
        allow_cli=False,
    )
    manifest = {
        "protocol": "worker-file/v2",
        "job_id": "wjob-testconsent001",
        "task": {"goal": "blocked"},
        "permissions": {"allow_cli": ["dsh"]},
        "output_policy": {"max_bytes": 1024},
    }
    record = store.create_run(goal="blocked", run_id=manifest["job_id"], meta={"job_manifest": manifest})
    patches = _install_stub(stub)
    with patches[0], patches[1]:
        result = executor.execute_run(
            store=store,
            config=cfg,
            run_id=record.run_id,
            payload={"goal": "blocked", "job_manifest": manifest},
        )
    assert result["success"] is False, result
    assert "未允许主系统调用 CLI" in str(result.get("error")), result
    # Owner consent in the panel file overrides the environment default.
    panel_store.save_panel_config(data_root, {"allow_master_cli": True})
    assert executor._master_cli_enabled(cfg) is True
    print("CONSENT_GATE_OK")


def _timeout_kills_cli(tmp: Path) -> None:
    stub = _stub_setup(tmp)
    job_dir = tmp / "slow-job"
    patches = _install_stub(stub, "sleep")
    with patches[0], patches[1]:
        result = local_cli.run_task(
            run_id="wrun-testtimeout01",
            cli_id="dsh",
            prompt="slow",
            work_dir=job_dir,
            timeout_sec=2,
        )
    assert result["success"] is False, result
    assert result.get("timed_out") is True, result
    print("TIMEOUT_OK")


def _executor_list() -> None:
    with patch.object(local_cli, "detect_local_clis") as detected:
        detected.return_value = [
            {"id": "deepseek_harness", "name": "dsh", "binary": "C:/dsh.cmd", "available": True},
            {"id": "gemini", "name": "gemini", "binary": "C:/gemini.exe", "available": True},
        ]
        rows = local_cli.describe_executors(default_cli="dsh")
    by_id = {row["id"]: row for row in rows}
    assert by_id["deepseek_harness"]["executable"] is True, by_id
    assert by_id["deepseek_harness"]["default"] is True, by_id
    # A discovered CLI without a headless spec stays terminal-only.
    assert by_id["gemini"]["executable"] is False, by_id
    assert by_id["gemini"]["status"].startswith("仅可打开终端"), by_id
    print("EXECUTOR_LIST_OK")


def main() -> int:
    _parse_ok()
    _executor_list()
    with tempfile.TemporaryDirectory(prefix="worker-local-cli-") as tmp:
        base = Path(tmp)
        _run_task_ok(base / "run")
        _signed_job_end_to_end(base / "signed")
        _signed_job_requires_consent(base / "consent")
        _timeout_kills_cli(base / "timeout")
    print("ALL_LOCAL_CLI_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
