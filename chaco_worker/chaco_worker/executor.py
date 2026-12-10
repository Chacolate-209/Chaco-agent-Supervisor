"""Execute one Worker task.

The Worker is a node, not an agent runtime: it prepares a sandbox directory and
hands the task to a local coding CLI the device owner installed.  The CLI owns
its model credentials; this module owns the job boundary, the timeout, the
artifact collection and the run record.
"""

from __future__ import annotations

import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from chaco_worker import local_cli, panel_store
from chaco_worker.config import WorkerConfig
from chaco_worker.job_manifest import sha256_file
from chaco_worker.run_store import RunStore
from chaco_worker.workspace import copy_into_zone, ensure_workspace, workspace_root


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


_WORKSPACE_HINT = (
    "这是 Worker 本机任务。共享工作区中的其他目录只读；只可写当前 CLI 的专属工作目录"
    "以及明确给出的 output_dir。需要引用其他资料时可以读取，但不要原地修改。"
)


def _collect_artifacts(out_dir: Path) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    if not out_dir.is_dir():
        return items
    for path in sorted(out_dir.rglob("*")):
        if not path.is_file():
            continue
        try:
            rel = path.relative_to(out_dir).as_posix()
            size = path.stat().st_size
        except Exception:
            continue
        items.append({"path": rel, "size": size, "name": path.name, "sha256": sha256_file(path)})
    return items


def _publish_run_to_temp(config: WorkerConfig, run_id: str, out_dir: Path) -> None:
    if not out_dir.is_dir():
        return
    for path in sorted(out_dir.rglob("*")):
        if not path.is_file():
            continue
        try:
            rel = path.relative_to(out_dir).as_posix()
        except ValueError:
            rel = path.name
        try:
            copy_into_zone(
                config.data_root,
                "temp",
                f"runs/{run_id}/{rel}",
                path,
                overwrite=True,
            )
        except Exception:
            continue


def _check_output_limit(artifacts: List[Dict[str, Any]], payload: Dict[str, Any]) -> None:
    manifest = payload.get("job_manifest") if isinstance(payload.get("job_manifest"), dict) else {}
    policy = manifest.get("output_policy") if isinstance(manifest.get("output_policy"), dict) else {}
    try:
        limit = int(policy.get("max_bytes") or 0)
    except (TypeError, ValueError):
        limit = 0
    if limit and sum(int(item.get("size") or 0) for item in artifacts) > limit:
        raise ValueError("job output exceeds manifest max_bytes")


def _master_cli_enabled(config: WorkerConfig) -> bool:
    """Owner consent for master-issued CLI work.

    The panel toggle wins when present so the device owner does not have to
    restart the service with an environment variable.  The environment value
    stays the default for headless/installed deployments.
    """
    saved = panel_store.load_panel_config(config.data_root).get("allow_master_cli")
    if isinstance(saved, bool):
        return saved
    return bool(config.allow_cli)


def _requested_cli_ids(payload: Dict[str, Any]) -> List[str]:
    context = payload.get("context") if isinstance(payload.get("context"), dict) else {}
    manifest = payload.get("job_manifest") if isinstance(payload.get("job_manifest"), dict) else {}
    permissions = manifest.get("permissions") if isinstance(manifest.get("permissions"), dict) else {}
    requested: List[str] = []
    explicit = str(payload.get("cli_id") or context.get("cli_id") or "").strip()
    if explicit:
        requested.append(explicit)
    for item in permissions.get("allow_cli") or []:
        text = str(item or "").strip()
        if text:
            requested.append(text)
    return requested


def _select_executor(config: WorkerConfig, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Pick the CLI that will run this task, plus the candidates we tried."""
    requested = _requested_cli_ids(payload)
    ordered = local_cli.resolve_executor_order(
        requested,
        default_cli=panel_store.default_cli(config.data_root),
    )
    return {
        "cli_id": ordered[0] if ordered else "",
        "candidates": ordered,
        "requested": requested,
    }


def execute_run(
    *,
    store: RunStore,
    config: WorkerConfig,
    run_id: str,
    payload: Dict[str, Any],
) -> Dict[str, Any]:
    """Execute one worker run through a local CLI (dry_run skips the CLI)."""
    record = store.get(run_id)
    if not record:
        return {"success": False, "error": "run_not_found"}

    dry_run = bool(payload.get("dry_run", config.dry_run_default))
    context_block = payload.get("context") if isinstance(payload.get("context"), dict) else {}
    scratch_seed = str(context_block.get("scratch_seed") or "").strip()
    if scratch_seed:
        store.seed_scratch(run_id, scratch_seed)

    store.update(run_id, status="running", started_at=_utc_now())
    store.append_event(run_id, {"type": "run_started", "dry_run": dry_run})

    run_root = Path(str(record.meta.get("run_root") or "")).expanduser()
    ws = ensure_workspace(config.data_root)
    sandboxed = bool(payload.get("job_manifest"))
    # A signed job gets a disposable sandbox: input/ work/ out/ are the only
    # paths the CLI should touch, and the CLI's own workspace root is that
    # directory.  A panel-started local run uses the shared Worker workspace.
    work_dir = run_root if sandboxed else Path(ws["root"])
    out_dir = run_root / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    (run_root / "work").mkdir(parents=True, exist_ok=True)

    try:
        if dry_run:
            note = (run_root / "work" / "dry_run.txt") if sandboxed else (work_dir / "temp" / "dry_run.txt")
            note.parent.mkdir(parents=True, exist_ok=True)
            note.write_text(
                f"dry_run ok\ngoal={record.goal}\nworker={config.worker_id}\n",
                encoding="utf-8",
            )
            (out_dir / "summary.md").write_text(
                f"# Dry run\n\nGoal: {record.goal}\n\nWorker accepted the job.\n",
                encoding="utf-8",
            )
            artifacts = _collect_artifacts(out_dir)
            _check_output_limit(artifacts, payload)
            if not sandboxed:
                _publish_run_to_temp(config, run_id, out_dir)
            store.update(
                run_id,
                status="succeeded",
                finished_at=_utc_now(),
                result_text="dry_run succeeded",
                artifacts=artifacts,
                error="",
                workspace=str(work_dir),
            )
            store.append_event(run_id, {"type": "run_finished", "status": "succeeded"})
            return {"success": True, "run": store.get(run_id).to_dict() if store.get(run_id) else {}}

        # Only a locally permitted node may run master-issued CLI work.  The
        # panel's own "run here" action is an owner action and bypasses this.
        if sandboxed and not _master_cli_enabled(config):
            raise RuntimeError("本机未允许主系统调用 CLI 执行任务（可在面板 Agent 页开启）")

        selection = _select_executor(config, payload)
        cli_id = str(selection.get("cli_id") or "")
        if not cli_id:
            raise RuntimeError("没有可用的本机 CLI；请安装 dsh / codex / claude 之一，或在面板选择执行器")
        if not sandboxed:
            work_dir = Path(ws["root"]) / "temp" / "cli" / cli_id
            work_dir.mkdir(parents=True, exist_ok=True)
            (work_dir / "inbox").mkdir(exist_ok=True)

        task_input = payload.get("task_input")
        if not isinstance(task_input, dict):
            task_input = {
                "goal": record.goal,
                "run_id": run_id,
                "output_dir": str(out_dir),
            }
        else:
            task_input = dict(task_input)
        task_input.setdefault("workspace_root", str(Path(ws["root"])))
        if sandboxed:
            task_input.setdefault("input_dir", str(run_root / "input"))
            task_input.setdefault("work_dir", str(run_root / "work"))
        else:
            task_input.setdefault("work_dir", str(work_dir))
            task_input.setdefault("shared_storage_readonly", str(Path(ws["root"]) / "storage"))
        task_input.setdefault("output_dir", str(out_dir))

        goal_text = record.goal or str(payload.get("goal") or "worker task")
        if sandboxed:
            goal_text = (
                "这是主系统签发的受控 Worker 任务。可只读查看本机内容；任何需要修改的文件必须先复制到 "
                f"{run_root / 'work'}，只能写入 work/ 或 out/。输入文件在 {run_root / 'input'}；"
                f"最终需要交付的文件只能写入 {out_dir}。\n\n{goal_text}"
            )
        elif _WORKSPACE_HINT not in goal_text:
            goal_text = (
                f"{_WORKSPACE_HINT}\n"
                f"当前 CLI 专属工作目录：{work_dir}\n"
                f"共享只读根目录：{Path(ws['root'])}\n"
                f"最终交付目录：{out_dir}\n\n{goal_text}"
            )

        result = local_cli.run_task(
            run_id=run_id,
            cli_id=cli_id,
            prompt=goal_text,
            work_dir=work_dir,
            timeout_sec=config.default_timeout_sec,
        )

        success = bool(result.get("success"))
        message = str(result.get("text") or "").strip()
        error_text = str(result.get("error") or "").strip()
        artifacts = _collect_artifacts(out_dir)
        _check_output_limit(artifacts, payload)
        if not sandboxed:
            _publish_run_to_temp(config, run_id, out_dir)
        store.update(
            run_id,
            status="succeeded" if success else "failed",
            finished_at=_utc_now(),
            result_text=(message if success else (error_text or message or "cli_failed"))[:12000],
            error="" if success else (error_text or message or "cli_failed")[:4000],
            artifacts=artifacts,
            workspace=str(work_dir),
            meta={
                **dict(record.meta),
                "executor": "local_cli",
                "cli_id": cli_id,
                "cli_candidates": list(selection.get("candidates") or []),
                "command": list(result.get("command") or []),
                "returncode": result.get("returncode"),
                "duration_ms": result.get("duration_ms"),
                "cli_session_id": result.get("session_id") or "",
                "timed_out": bool(result.get("timed_out")),
                "origin": "master_job" if sandboxed else "local_panel",
                "permissions": {
                    "write_scope": "job_sandbox" if sandboxed else "worker_workspace",
                    "cli_sandbox": "workspace-write",
                },
            },
        )
        store.append_event(
            run_id,
            {
                "type": "run_finished",
                "status": "succeeded" if success else "failed",
                "cli_id": cli_id,
            },
        )
        latest = store.get(run_id)
        return {"success": success, "run": latest.to_dict() if latest else {}, "cli": result}
    except Exception as exc:
        err = f"{exc}\n{traceback.format_exc()}"
        store.update(
            run_id,
            status="failed",
            finished_at=_utc_now(),
            error=str(exc),
            result_text="",
        )
        store.append_event(run_id, {"type": "run_failed", "error": str(exc)})
        return {"success": False, "error": str(exc), "detail": err}
