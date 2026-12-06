from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
import json
import os
import subprocess
import sys
import uuid
from datetime import datetime
from pathlib import Path
from threading import Lock
from typing import Any, Dict, List, Tuple

from server.app.core_tool.core.global_params import DATA_PATH, PROJECT_ROOT
from server.app.core_tool.core.task_io import CtxItem, TaskConstraints, TaskContext, TaskIn
from server.app.core_tool.delegate_agent.adapters.claude_cli import run_claude
from server.app.core_tool.delegate_agent.config import DelegateAgentConfigStore
from server.app.core_tool.delegate_agent.service import delegate_agent_service
from server.app.core_tool.delegate_agent.children import submit_child_job
from server.app.core_tool.remote_devices import build_local_device_info, list_remote_workers


TASK_STATUSES = {"pending", "dispatching", "completed", "blocked", "failed"}
TERMINAL_STATUSES = {"completed", "blocked", "failed"}

WORKFLOW_STAGES = [
    "materials",
    "analysis",
    "requirements",
    "design",
    "planning",
    "execution",
    "summary",
]

STAGE_OUTPUTS = {
    "analysis": "outputs/01-materials-analysis.md",
    "requirements": "outputs/02-requirements.md",
    "design": "outputs/03-design.md",
    "planning": "outputs/04-task-plan.md",
    "execution": "outputs/05-execution-report.md",
    "summary": "outputs/07-final-report.md",
}

SUMMARY_OUTPUTS = {
    "aggregation": "outputs/06-aggregation-report.md",
    "final": "outputs/07-final-report.md",
}

STAGE_LABELS = {
    "materials": "资料导入",
    "analysis": "资料分析",
    "requirements": "需求确认",
    "design": "方案设计",
    "planning": "任务拆分",
    "execution": "分发执行",
    "summary": "结果汇总",
}

PLAN_DRAFT_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "assumptions": {"type": "array", "items": {"type": "string"}},
        "subtasks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "temp_id": {"type": "string"},
                    "title": {"type": "string"},
                    "objective": {"type": "string"},
                    "acceptance": {"type": "string"},
                    "target_id": {"type": "string"},
                    "target_kind": {"type": "string"},
                    "provider_name": {"type": "string"},
                    "worker_id": {"type": "string"},
                    "depends_on": {"type": "array", "items": {"type": "string"}},
                    "scope": {"type": "array", "items": {"type": "string"}},
                    "expected_outputs": {"type": "array", "items": {"type": "string"}},
                    "validation": {"type": "array", "items": {"type": "string"}},
                    "parallel_group": {"type": "string"},
                    "risk": {"type": "string"},
                },
                "required": ["title", "objective", "acceptance"],
            },
        },
        "risks": {"type": "array", "items": {"type": "string"}},
        "validation_plan": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["summary", "subtasks"],
}

PLAN_DRAFT_FIELDS = ["summary", "assumptions", "subtasks", "risks", "validation_plan"]

STAGE_DOC_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "content": {"type": "string"},
        "questions": {"type": "array", "items": {"type": "string"}},
        "risks": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["title", "content"],
}

STAGE_DOC_FIELDS = ["title", "content", "questions", "risks"]

DEV_STANDARD_SKILL_DIRS = [
    "data/skills/development-standards/dev-process-standard",
    "data/skills/development-standards/dev-documentation-standard",
]

BACKGROUND_TASK_ACTIVE_STATUSES = {"queued", "running"}


def _now_iso() -> str:
    return datetime.now().astimezone().replace(microsecond=0).isoformat()


def _clean_text(value: Any) -> str:
    return str(value or "").strip()


def _clean_list(value: Any, *, limit: int = 50) -> List[str]:
    if isinstance(value, list):
        items = value
    elif isinstance(value, str):
        items = value.replace("\r", "\n").replace(";", "\n").split("\n")
    else:
        items = []
    result: List[str] = []
    seen = set()
    for item in items:
        text = _clean_text(item)
        if not text or text in seen:
            continue
        seen.add(text)
        result.append(text)
        if len(result) >= limit:
            break
    return result


def _md_cell(value: Any) -> str:
    return _clean_text(value).replace("|", "/").replace("\n", " ")


def _normalize_status(value: Any, *, default: str = "pending") -> str:
    status = _clean_text(value).lower()
    return status if status in TASK_STATUSES else default


def _make_id(prefix: str) -> str:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return f"{prefix}-{stamp}-{uuid.uuid4().hex[:8]}"


def _provider_status(enabled: bool, available: bool) -> str:
    if not enabled:
        return "disabled"
    return "available" if available else "configured"


def _target_unavailable_reason(target: Dict[str, Any]) -> str:
    metadata = target.get("metadata") if isinstance(target.get("metadata"), dict) else {}
    profile = metadata.get("provider_profile") if isinstance(metadata.get("provider_profile"), dict) else {}
    missing_env = _clean_list(profile.get("missing_env") or metadata.get("missing_env"))
    binary = _clean_text(profile.get("binary") or metadata.get("binary"))
    if missing_env:
        return f"目标缺少必需环境变量：{', '.join(missing_env)}"
    if not binary:
        return "目标未配置可执行命令。"
    return "目标当前不可用或未满足运行条件。"


def _compact_skill_profiles(value: Any, *, limit: int = 8) -> List[Dict[str, str]]:
    skills = value if isinstance(value, list) else []
    result: List[Dict[str, str]] = []
    seen = set()
    for item in skills:
        if not isinstance(item, dict):
            continue
        skill_id = _clean_text(item.get("id") or item.get("name"))
        if not skill_id or skill_id in seen:
            continue
        seen.add(skill_id)
        result.append(
            {
                "id": skill_id,
                "name": _clean_text(item.get("name") or skill_id),
                "summary": _clean_text(item.get("summary"))[:160],
            }
        )
        if len(result) >= limit:
            break
    return result


def _is_relative_to(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except Exception:
        return False


def _open_local_path(target: Path) -> None:
    resolved = target.resolve()
    if os.name == "nt":
        os.startfile(str(resolved))
        return
    if sys.platform == "darwin":
        subprocess.Popen(["open", str(resolved)])
        return
    subprocess.Popen(["xdg-open", str(resolved)])


def _reveal_local_path(target: Path) -> None:
    resolved = target.resolve()
    if os.name == "nt":
        if resolved.is_file():
            subprocess.Popen(["explorer.exe", f"/select,{resolved}"])
            return
        os.startfile(str(resolved))
        return
    if sys.platform == "darwin":
        if resolved.is_file():
            subprocess.Popen(["open", "-R", str(resolved)])
            return
        subprocess.Popen(["open", str(resolved)])
        return
    reveal_target = resolved.parent if resolved.is_file() else resolved
    subprocess.Popen(["xdg-open", str(reveal_target)])


class DistributedDevService:
    def __init__(self, root: Path | str | None = None) -> None:
        self.root = Path(root or (Path(DATA_PATH).resolve() / "distributed_dev")).resolve()
        self.jobs_root = self.root / "jobs"
        self.jobs_root.mkdir(parents=True, exist_ok=True)
        self.config_store = DelegateAgentConfigStore()
        self._background_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="distributed-dev")
        self._background_tasks: Dict[str, Dict[str, Any]] = {}
        self._background_futures: Dict[str, Future] = {}
        self._background_lock = Lock()

    def build_inventory(self) -> Dict[str, Any]:
        config = self.config_store.load()
        local_node = build_local_device_info(config).to_dict()
        workers = list_remote_workers()
        targets: List[Dict[str, Any]] = []
        hosts: List[Dict[str, Any]] = []

        local_provider_targets = self._build_local_provider_targets(config, local_node)
        targets.extend(local_provider_targets)
        hosts.append(
            {
                "host_id": "local",
                "host_kind": "local",
                "name": _clean_text(local_node.get("display_name") or "本机"),
                "site_name": _clean_text(local_node.get("site_name")),
                "enabled": True,
                "available": True,
                "summary": _clean_text(local_node.get("provider_summary") or local_node.get("system_summary")),
                "node": local_node,
                "agents": local_provider_targets,
            }
        )

        for worker in workers:
            host, host_targets = self._build_remote_worker_host(worker)
            hosts.append(host)
            targets.extend(host_targets)

        targets.sort(
            key=lambda item: (
                0 if item.get("target_kind") == "local_provider" else 1,
                0 if item.get("enabled") is not False else 1,
                _clean_text(item.get("host_name")),
                _clean_text(item.get("name")),
            )
        )
        return {
            "success": True,
            "collected_at": _now_iso(),
            "local_device": local_node,
            "remote_worker_count": len(workers),
            "targets": targets,
            "hosts": hosts,
        }

    def list_jobs(self) -> List[Dict[str, Any]]:
        jobs: List[Dict[str, Any]] = []
        for item in self.jobs_root.iterdir():
            if item.is_dir():
                job_path = item / "job.json"
            elif item.suffix.lower() == ".json":
                job_path = item
            else:
                continue
            if not job_path.exists():
                continue
            try:
                job = json.loads(job_path.read_text(encoding="utf-8"))
            except Exception:
                continue
            if isinstance(job, dict):
                jobs.append(self._job_summary(job))
        jobs.sort(key=lambda item: _clean_text(item.get("updated_at")), reverse=True)
        return jobs

    def create_job(self, payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
        raw = payload if isinstance(payload, dict) else {}
        job_id = _make_id("ddjob")
        now = _now_iso()
        inventory = self.build_inventory()
        job = {
            "version": 1,
            "job_id": job_id,
            "title": _clean_text(raw.get("title")) or "分布式开发任务",
            "goal": _clean_text(raw.get("goal")),
            "context_summary": _clean_text(raw.get("context_summary") or raw.get("contextSummary")),
            "plan_summary": _clean_text(raw.get("plan_summary") or raw.get("planSummary")),
            "status": "draft",
            "workflow_stage": "materials",
            "stage_artifacts": self._initial_stage_artifacts(),
            "standard_skills": self._standard_skill_refs(),
            "created_at": now,
            "updated_at": now,
            "inventory_snapshot": self._compact_inventory(inventory),
            "plan_drafts": [],
            "latest_plan_draft_id": "",
            "subtasks": [],
            "result_aggregation": {},
            "review_report": {},
            "final_report": {},
            "events": [
                {
                    "time": now,
                    "type": "job_created",
                    "message": "创建分布式开发任务",
                }
            ],
        }
        self._ensure_job_workspace(job_id)
        self._save_job(job)
        return job

    def get_job_workspace(self, job_id: str) -> Dict[str, Any] | None:
        job = self.get_job(job_id)
        if job is None:
            return None
        self._ensure_job_workspace(job_id)
        return {
            "success": True,
            "job_id": job_id,
            "root": str(self._job_dir(job_id)),
            "materials": str(self._job_dir(job_id) / "materials"),
            "outputs": str(self._job_dir(job_id) / "outputs"),
            "tasks": str(self._job_dir(job_id) / "tasks"),
            "files": self._list_job_files(job_id),
        }

    def read_job_file(self, job_id: str, rel_path: str) -> Dict[str, Any] | None:
        job = self.get_job(job_id)
        if job is None:
            return None
        path = self._resolve_job_relative_path(job_id, rel_path, must_exist=True)
        if not path.is_file():
            raise ValueError("path must be file")
        text = path.read_text(encoding="utf-8", errors="replace")
        return {
            "success": True,
            "path": self._relative_to_job(job_id, path),
            "content": text,
        }

    def open_job_path(self, job_id: str, rel_path: str = "") -> Dict[str, Any] | None:
        job = self.get_job(job_id)
        if job is None:
            return None
        path = self._resolve_job_relative_path(job_id, rel_path or ".", must_exist=True)
        _open_local_path(path)
        return {"success": True, "opened": self._relative_to_job(job_id, path), "absolute_path": str(path)}

    def reveal_job_path(self, job_id: str, rel_path: str = "") -> Dict[str, Any] | None:
        job = self.get_job(job_id)
        if job is None:
            return None
        path = self._resolve_job_relative_path(job_id, rel_path or ".", must_exist=True)
        _reveal_local_path(path)
        return {"success": True, "revealed": self._relative_to_job(job_id, path), "absolute_path": str(path)}

    def confirm_stage(self, job_id: str, stage: str) -> Dict[str, Any] | None:
        job = self.get_job(job_id)
        if job is None:
            return None
        normalized_stage = self._normalize_stage(stage)
        self._ensure_current_stage(job, normalized_stage)
        self._ensure_stage_can_confirm(job, normalized_stage)
        self._mark_stage_artifact(job, normalized_stage, status="confirmed")
        current_index = WORKFLOW_STAGES.index(normalized_stage)
        if current_index + 1 < len(WORKFLOW_STAGES):
            job["workflow_stage"] = WORKFLOW_STAGES[current_index + 1]
        self._touch(job, "stage_confirmed", f"确认阶段：{STAGE_LABELS.get(normalized_stage, normalized_stage)}")
        self._save_job(job)
        return job

    def generate_stage_artifact(
        self,
        job_id: str,
        stage: str,
        payload: Dict[str, Any] | None = None,
    ) -> Tuple[Dict[str, Any] | None, Dict[str, Any] | None]:
        job = self.get_job(job_id)
        if job is None:
            return None, None
        normalized_stage = self._normalize_stage(stage)
        self._ensure_current_stage(job, normalized_stage)
        raw = payload if isinstance(payload, dict) else {}
        if normalized_stage == "materials":
            self._mark_stage_artifact(job, "materials", status="pending_confirm")
            self._touch(job, "stage_materials_ready", "资料目录已准备")
            self._save_job(job)
            return job, job.get("stage_artifacts", {}).get("materials")
        if normalized_stage == "planning":
            job, draft = self.create_plan_draft(job_id, raw)
            return job, {"stage": "planning", "draft": draft, "artifact": (job or {}).get("stage_artifacts", {}).get("planning")}
        if normalized_stage == "execution":
            self._ensure_execution_can_confirm(job)
            path = self._write_stage_output(job_id, "execution", self._render_execution_report_markdown(job))
            self._mark_stage_artifact(
                job,
                "execution",
                status="pending_confirm",
                path=self._relative_to_job(job_id, path),
            )
            self._touch(job, "stage_execution_review", "执行结果已整理，等待确认")
            self._save_job(job)
            return job, job.get("stage_artifacts", {}).get("execution")
        if normalized_stage == "summary":
            job, artifact = self._generate_summary_stage_step(job, raw)
            return job, artifact

        prompt = self._build_stage_doc_prompt(job, normalized_stage, raw)
        provider_cfg = self._get_planner_provider_cfg()
        if provider_cfg is None:
            content = self._fallback_stage_content(job, normalized_stage, "规划 provider 未配置或未启用。")
            raw_result = {"success": False, "message": "规划 provider 未配置或未启用。"}
            report: Dict[str, Any] = {"content": content, "risks": ["规划 provider 未配置或未启用。"]}
        else:
            raw_result = run_claude(
                prompt=prompt,
                provider_cfg=provider_cfg,
                result_schema=STAGE_DOC_SCHEMA,
                report_fields=STAGE_DOC_FIELDS,
            )
            result_payload = raw_result.get("result") if isinstance(raw_result.get("result"), dict) else {}
            report = result_payload.get("report") if isinstance(result_payload.get("report"), dict) else {}
            content = _clean_text(report.get("content")) or self._fallback_stage_content(job, normalized_stage, raw_result.get("message"))

        final_content = self._format_stage_markdown(normalized_stage, report, content)
        path = self._write_stage_output(job_id, normalized_stage, final_content)
        self._mark_stage_artifact(
            job,
            normalized_stage,
            status="pending_confirm",
            raw_result=raw_result,
            path=self._relative_to_job(job_id, path),
        )
        self._touch(job, "stage_artifact_generated", f"生成阶段产物：{STAGE_LABELS.get(normalized_stage, normalized_stage)}")
        self._save_job(job)
        return job, job.get("stage_artifacts", {}).get(normalized_stage)

    def revise_stage_artifact(
        self,
        job_id: str,
        stage: str,
        payload: Dict[str, Any] | None = None,
    ) -> Tuple[Dict[str, Any] | None, Dict[str, Any] | None]:
        raw = payload if isinstance(payload, dict) else {}
        instruction = _clean_text(raw.get("instruction") or raw.get("message") or raw.get("comment"))
        if not instruction:
            raise ValueError("missing instruction")
        return self.generate_stage_artifact(job_id, stage, {"instruction": instruction, "mode": "revise"})

    def start_stage_artifact_task(
        self,
        job_id: str,
        stage: str,
        payload: Dict[str, Any] | None = None,
        *,
        mode: str = "generate",
    ) -> Dict[str, Any] | None:
        job = self.get_job(job_id)
        if job is None:
            return None
        normalized_stage = self._normalize_stage(stage)
        self._ensure_current_stage(job, normalized_stage)
        raw = dict(payload or {})
        normalized_mode = "revise" if mode == "revise" else "generate"
        if normalized_mode == "revise":
            instruction = _clean_text(raw.get("instruction") or raw.get("message") or raw.get("comment"))
            if not instruction:
                raise ValueError("missing instruction")
            raw = {"instruction": instruction, "mode": "revise"}

        return self._start_background_task(
            job_id=job_id,
            kind=f"stage_{normalized_mode}",
            metadata={"stage": normalized_stage},
            runner=lambda: self._run_stage_artifact_background_task(job_id, normalized_stage, raw, normalized_mode),
        )

    def start_plan_draft_task(self, job_id: str, payload: Dict[str, Any] | None = None) -> Dict[str, Any] | None:
        job = self.get_job(job_id)
        if job is None:
            return None
        self._ensure_current_stage(job, "planning")
        raw = dict(payload or {})
        return self._start_background_task(
            job_id=job_id,
            kind="plan_draft",
            metadata={"stage": "planning"},
            runner=lambda: self._run_plan_draft_background_task(job_id, raw),
        )

    def start_subtask_dispatch_task(
        self,
        job_id: str,
        subtask_id: str,
        payload: Dict[str, Any] | None = None,
    ) -> Dict[str, Any] | None:
        job = self.get_job(job_id)
        if job is None:
            return None
        subtask = self._find_subtask(job, subtask_id)
        if subtask is None:
            raise ValueError("subtask not found")
        raw = dict(payload or {})
        return self._start_background_task(
            job_id=job_id,
            kind="subtask_dispatch",
            metadata={"stage": self._normalize_existing_stage(job.get("workflow_stage")), "subtask_id": subtask_id},
            runner=lambda: self._run_subtask_dispatch_background_task(job_id, subtask_id, raw),
        )

    def start_batch_dispatch_task(self, job_id: str, payload: Dict[str, Any] | None = None) -> Dict[str, Any] | None:
        job = self.get_job(job_id)
        if job is None:
            return None
        self._ensure_current_stage(job, "execution")
        raw = dict(payload or {})
        return self._start_background_task(
            job_id=job_id,
            kind="subtask_dispatch_batch",
            metadata={"stage": "execution"},
            runner=lambda: self._run_batch_dispatch_background_task(job_id, raw),
        )

    def get_background_task(self, task_id: str) -> Dict[str, Any] | None:
        with self._background_lock:
            task = self._background_tasks.get(_clean_text(task_id))
            return dict(task) if isinstance(task, dict) else None

    def list_background_tasks(self, job_id: str | None = None) -> List[Dict[str, Any]]:
        wanted_job_id = _clean_text(job_id)
        with self._background_lock:
            tasks = [
                dict(task)
                for task in self._background_tasks.values()
                if isinstance(task, dict) and (not wanted_job_id or _clean_text(task.get("job_id")) == wanted_job_id)
            ]
        tasks.sort(key=lambda item: _clean_text(item.get("created_at")), reverse=True)
        return tasks

    def _run_stage_artifact_background_task(
        self,
        job_id: str,
        stage: str,
        payload: Dict[str, Any],
        mode: str,
    ) -> Dict[str, Any]:
        if mode == "revise":
            job, artifact = self.revise_stage_artifact(job_id, stage, payload)
        else:
            job, artifact = self.generate_stage_artifact(job_id, stage, payload)
        if job is None:
            raise ValueError("job not found")
        return {"job": job, "artifact": artifact}

    def _run_plan_draft_background_task(self, job_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        job, draft = self.create_plan_draft(job_id, payload)
        if job is None:
            raise ValueError("job not found")
        return {"job": job, "draft": draft}

    def _run_subtask_dispatch_background_task(self, job_id: str, subtask_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        job, subtask, result = self.dispatch_subtask(job_id, subtask_id, payload)
        if job is None:
            raise ValueError("job not found")
        if subtask is None:
            raise ValueError("subtask not found")
        return {"job": job, "subtask": subtask, "result": result}

    def _run_batch_dispatch_background_task(self, job_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        job, summary = self.dispatch_ready_subtasks(job_id, payload)
        if job is None:
            raise ValueError("job not found")
        return {"job": job, "batch": summary}

    def _generate_summary_stage_step(
        self,
        job: Dict[str, Any],
        payload: Dict[str, Any],
    ) -> Tuple[Dict[str, Any], Dict[str, Any] | None]:
        self._ensure_execution_can_confirm(job)
        result_aggregation = job.get("result_aggregation") if isinstance(job.get("result_aggregation"), dict) else {}

        if not result_aggregation:
            aggregation = self._build_result_aggregation(job)
            job["result_aggregation"] = aggregation
            path = self._write_output_file(
                job["job_id"],
                SUMMARY_OUTPUTS["aggregation"],
                self._render_aggregation_report_markdown(aggregation),
            )
            self._mark_stage_artifact(
                job,
                "summary",
                status="aggregation_ready",
                path=self._relative_to_job(job["job_id"], path),
            )
            self._touch(job, "result_aggregation_generated", "已生成多主机结果汇总，下一步生成最终报告")
            self._save_job(job)
            return job, job.get("stage_artifacts", {}).get("summary")

        final_report = self._build_final_report(job, result_aggregation)
        job["final_report"] = final_report
        path = self._write_output_file(
            job["job_id"],
            SUMMARY_OUTPUTS["final"],
            self._render_final_report_markdown(job, final_report),
        )
        self._mark_stage_artifact(
            job,
            "summary",
            status="pending_confirm",
            path=self._relative_to_job(job["job_id"], path),
        )
        self._touch(job, "final_report_generated", "已生成最终报告，等待确认")
        self._save_job(job)
        return job, job.get("stage_artifacts", {}).get("summary")

    def _start_background_task(
        self,
        *,
        job_id: str,
        kind: str,
        metadata: Dict[str, Any],
        runner,
    ) -> Dict[str, Any]:
        task_id = _make_id("ddbg")
        now = _now_iso()
        with self._background_lock:
            active = self._find_active_background_task_locked(job_id)
            if active is not None:
                raise ValueError(f"job already has running background task: {active.get('task_id')}")
            task = {
                "task_id": task_id,
                "kind": kind,
                "job_id": job_id,
                "status": "queued",
                "created_at": now,
                "updated_at": now,
                "started_at": "",
                "finished_at": "",
                "metadata": dict(metadata or {}),
                "result": {},
                "error": "",
            }
            self._background_tasks[task_id] = task

        future = self._background_executor.submit(self._execute_background_task, task_id, runner)
        with self._background_lock:
            self._background_futures[task_id] = future
            return dict(self._background_tasks[task_id])

    def _execute_background_task(self, task_id: str, runner) -> None:
        self._update_background_task(task_id, status="running", started_at=_now_iso())
        try:
            result = runner()
        except Exception as exc:
            self._update_background_task(
                task_id,
                status="failed",
                finished_at=_now_iso(),
                error=str(exc),
            )
            return
        self._update_background_task(
            task_id,
            status="completed",
            finished_at=_now_iso(),
            result=result if isinstance(result, dict) else {"value": result},
        )

    def _update_background_task(self, task_id: str, **updates: Any) -> None:
        with self._background_lock:
            task = self._background_tasks.get(task_id)
            if not isinstance(task, dict):
                return
            task.update(updates)
            task["updated_at"] = _now_iso()

    def _find_active_background_task_locked(self, job_id: str) -> Dict[str, Any] | None:
        wanted = _clean_text(job_id)
        for task in self._background_tasks.values():
            if not isinstance(task, dict):
                continue
            if _clean_text(task.get("job_id")) == wanted and _clean_text(task.get("status")) in BACKGROUND_TASK_ACTIVE_STATUSES:
                return task
        return None

    def create_plan_draft(
        self,
        job_id: str,
        payload: Dict[str, Any] | None = None,
    ) -> Tuple[Dict[str, Any] | None, Dict[str, Any] | None]:
        job = self.get_job(job_id)
        if job is None:
            return None, None
        self._ensure_current_stage(job, "planning")
        raw = payload if isinstance(payload, dict) else {}
        inventory = self.build_inventory()
        provider_name = _clean_text(raw.get("provider_name") or raw.get("providerName") or "claude").lower() or "claude"
        if provider_name != "claude":
            provider_name = "claude"
        prompt = self._build_plan_draft_prompt(job, inventory, raw)
        providers = self.config_store.load().get("providers")
        providers = providers if isinstance(providers, dict) else {}
        provider_cfg = providers.get(provider_name)
        if not isinstance(provider_cfg, dict) or provider_cfg.get("enabled") is False:
            draft = self._make_blocked_plan_draft(
                provider_name=provider_name,
                message="规划 provider 未配置或未启用。",
                inventory=inventory,
            )
        else:
            raw_result = run_claude(
                prompt=prompt,
                provider_cfg=provider_cfg,
                result_schema=PLAN_DRAFT_SCHEMA,
                report_fields=PLAN_DRAFT_FIELDS,
            )
            draft = self._normalize_plan_draft(
                raw_result.get("result", {}).get("report") if isinstance(raw_result.get("result"), dict) else {},
                provider_name=provider_name,
                raw_result=raw_result,
                inventory=inventory,
            )

        drafts = job.get("plan_drafts")
        if not isinstance(drafts, list):
            drafts = []
            job["plan_drafts"] = drafts
        drafts.append(draft)
        job["latest_plan_draft_id"] = draft["draft_id"]
        if draft.get("summary"):
            job["plan_summary"] = draft["summary"]
        task_plan_content = self._render_task_plan_markdown(draft)
        self._write_stage_output(job["job_id"], "planning", task_plan_content)
        self._mark_stage_artifact(job, "planning", status="pending_confirm")
        self._touch(job, "plan_draft_created", f"生成拆任务草案：{draft['draft_id']}")
        self._save_job(job)
        return job, draft

    def get_plan_draft(self, job_id: str, draft_id: str) -> Tuple[Dict[str, Any] | None, Dict[str, Any] | None]:
        job = self.get_job(job_id)
        if job is None:
            return None, None
        return job, self._find_plan_draft(job, draft_id)

    def apply_plan_draft(
        self,
        job_id: str,
        draft_id: str,
        payload: Dict[str, Any] | None = None,
    ) -> Tuple[Dict[str, Any] | None, Dict[str, Any] | None, List[Dict[str, Any]]]:
        job = self.get_job(job_id)
        if job is None:
            return None, None, []
        self._ensure_current_stage(job, "planning")
        draft = self._find_plan_draft(job, draft_id)
        if draft is None:
            return job, None, []
        raw = payload if isinstance(payload, dict) else {}
        selected = set(_clean_list(raw.get("selected_temp_ids") or raw.get("selectedTempIds"), limit=200))
        overwrite = bool(raw.get("overwrite_existing") or raw.get("overwriteExisting"))
        if overwrite:
            job["subtasks"] = []

        draft_subtasks = [item for item in list(draft.get("subtasks") or []) if isinstance(item, dict)]
        if not draft_subtasks:
            raise ValueError("task plan draft has no subtasks")
        if selected:
            selected_found = {
                _clean_text(item.get("temp_id"))
                for item in draft_subtasks
                if _clean_text(item.get("temp_id")) in selected
            }
            if not selected_found:
                raise ValueError("selected subtasks do not exist in task plan draft")

        created: List[Dict[str, Any]] = []
        for item in draft_subtasks:
            temp_id = _clean_text(item.get("temp_id"))
            if selected and temp_id not in selected:
                continue
            subtask = self._normalize_subtask(
                {
                    "job_id": job_id,
                    "title": item.get("title"),
                    "objective": item.get("objective"),
                    "acceptance": item.get("acceptance"),
                    "target_id": item.get("target_id"),
                    "target_kind": item.get("target_kind"),
                    "provider_name": item.get("provider_name"),
                    "worker_id": item.get("worker_id"),
                    "status": "pending",
                    "planning": {
                        "draft_id": draft.get("draft_id"),
                        "temp_id": temp_id,
                        "depends_on": _clean_list(item.get("depends_on"), limit=30),
                        "scope": _clean_list(item.get("scope"), limit=30),
                        "expected_outputs": _clean_list(item.get("expected_outputs"), limit=30),
                        "validation": _clean_list(item.get("validation"), limit=30),
                        "parallel_group": _clean_text(item.get("parallel_group")),
                        "risk": _clean_text(item.get("risk")),
                    },
                },
                subtask_id=_make_id("ddsub"),
            )
            job["subtasks"].append(subtask)
            created.append(subtask)

        if not created:
            raise ValueError("no subtasks selected to apply")

        draft["applied_at"] = _now_iso()
        draft["applied_subtask_ids"] = [item["subtask_id"] for item in created]
        job["workflow_stage"] = "execution"
        self._mark_stage_artifact(job, "planning", status="confirmed")
        self._refresh_job_status(job)
        self._touch(job, "plan_draft_applied", f"应用拆任务草案：{draft_id}，新增 {len(created)} 项")
        self._save_job(job)
        return job, draft, created

    def get_job(self, job_id: str) -> Dict[str, Any] | None:
        path = self._job_path(job_id)
        if not path.exists():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return None
        return self._normalize_job(payload) if isinstance(payload, dict) else None

    def update_job(self, job_id: str, payload: Dict[str, Any] | None = None) -> Dict[str, Any] | None:
        job = self.get_job(job_id)
        if job is None:
            return None
        raw = payload if isinstance(payload, dict) else {}
        for key in ("title", "goal", "context_summary", "plan_summary"):
            camel = "".join([key.split("_")[0], *[part.capitalize() for part in key.split("_")[1:]]])
            if key in raw or camel in raw:
                job[key] = _clean_text(raw.get(key) if key in raw else raw.get(camel))
        if raw.get("refresh_inventory"):
            job["inventory_snapshot"] = self._compact_inventory(self.build_inventory())
        self._touch(job, "job_updated", "更新任务信息")
        self._save_job(job)
        return job

    def add_subtask(self, job_id: str, payload: Dict[str, Any] | None = None) -> Tuple[Dict[str, Any] | None, Dict[str, Any] | None]:
        job = self.get_job(job_id)
        if job is None:
            return None, None
        subtask = self._normalize_subtask({**(payload or {}), "job_id": job_id}, subtask_id=_make_id("ddsub"))
        job["subtasks"].append(subtask)
        self._refresh_job_status(job)
        self._touch(job, "subtask_added", f"新增子任务：{subtask['title']}")
        self._save_job(job)
        return job, subtask

    def update_subtask(
        self,
        job_id: str,
        subtask_id: str,
        payload: Dict[str, Any] | None = None,
    ) -> Tuple[Dict[str, Any] | None, Dict[str, Any] | None]:
        job = self.get_job(job_id)
        if job is None:
            return None, None
        subtask = self._find_subtask(job, subtask_id)
        if subtask is None:
            return job, None
        normalized = self._normalize_subtask({**subtask, **(payload or {}), "job_id": job_id}, subtask_id=subtask["subtask_id"])
        subtask.clear()
        subtask.update(normalized)
        self._refresh_job_status(job)
        self._touch(job, "subtask_updated", f"更新子任务：{subtask['title']}")
        self._save_job(job)
        return job, subtask

    def record_subtask_result(
        self,
        job_id: str,
        subtask_id: str,
        payload: Dict[str, Any] | None = None,
    ) -> Tuple[Dict[str, Any] | None, Dict[str, Any] | None]:
        job = self.get_job(job_id)
        if job is None:
            return None, None
        subtask = self._find_subtask(job, subtask_id)
        if subtask is None:
            return job, None
        result = self._normalize_result(payload or {})
        subtask["status"] = result["completion_status"]
        subtask["result"] = result
        subtask["completed_at"] = _now_iso() if result["completion_status"] == "completed" else ""
        subtask["updated_at"] = _now_iso()
        self._write_subtask_result_file(job["job_id"], subtask)
        self._clear_summary_state(job)
        self._refresh_job_status(job)
        self._touch(job, "subtask_result_recorded", f"记录子任务结果：{subtask['title']}")
        self._save_job(job)
        return job, subtask

    def dispatch_subtask(
        self,
        job_id: str,
        subtask_id: str,
        payload: Dict[str, Any] | None = None,
    ) -> Tuple[Dict[str, Any] | None, Dict[str, Any] | None, Dict[str, Any] | None]:
        job = self.get_job(job_id)
        if job is None:
            return None, None, None
        subtask = self._find_subtask(job, subtask_id)
        if subtask is None:
            return job, None, None

        raw = payload if isinstance(payload, dict) else {}
        if raw:
            updated = self._normalize_subtask({**subtask, **raw, "job_id": job_id}, subtask_id=subtask["subtask_id"])
            subtask.clear()
            subtask.update(updated)

        subtask["status"] = "dispatching"
        subtask["dispatched_at"] = _now_iso()
        subtask["updated_at"] = _now_iso()
        self._refresh_job_status(job)
        self._save_job(job)

        inventory = self.build_inventory()
        target = self._resolve_target(subtask, inventory)
        prompt = self._build_dispatch_prompt(job, subtask, target, inventory)
        raw_result = self._run_target(subtask, target, prompt)
        result = self._normalize_result_from_raw(raw_result)
        subtask["status"] = result["completion_status"]
        subtask["result"] = result
        subtask["dispatch"] = {
            "target": target,
            "raw_result": raw_result,
            "finished_at": _now_iso(),
        }
        if result["completion_status"] == "completed":
            subtask["completed_at"] = _now_iso()
        subtask["updated_at"] = _now_iso()
        self._write_subtask_result_file(job["job_id"], subtask)
        self._clear_summary_state(job)
        self._refresh_job_status(job)
        self._touch(job, "subtask_dispatched", f"分发子任务：{subtask['title']} -> {target.get('target_id') or 'unknown'}")
        self._save_job(job)
        return job, subtask, result

    def dispatch_ready_subtasks(
        self,
        job_id: str,
        payload: Dict[str, Any] | None = None,
    ) -> Tuple[Dict[str, Any] | None, Dict[str, Any]]:
        job = self.get_job(job_id)
        if job is None:
            return None, {}
        self._ensure_current_stage(job, "execution")
        raw = payload if isinstance(payload, dict) else {}
        selected = set(_clean_list(raw.get("subtask_ids") or raw.get("subtaskIds"), limit=200))
        retry_blocked = bool(raw.get("retry_blocked") or raw.get("retryBlocked"))
        try:
            max_tasks = int(raw.get("max_tasks") or raw.get("maxTasks") or 20)
        except Exception:
            max_tasks = 20
        max_tasks = max(1, min(max_tasks, 50))

        started_at = _now_iso()
        dispatched: List[Dict[str, Any]] = []
        skipped: List[Dict[str, Any]] = []
        dispatched_ids = set()
        while len(dispatched) < max_tasks:
            job = self.get_job(job_id)
            if job is None:
                return None, {}
            candidates, current_skipped = self._batch_dispatch_candidates(job, selected, retry_blocked)
            candidates = [
                item
                for item in candidates
                if _clean_text(item.get("subtask_id")) not in dispatched_ids
            ]
            if not candidates:
                skipped = current_skipped
                break
            for candidate in candidates:
                if len(dispatched) >= max_tasks:
                    break
                candidate_id = _clean_text(candidate.get("subtask_id"))
                if not candidate_id:
                    continue
                job, subtask, result = self.dispatch_subtask(job_id, candidate_id, {})
                if job is None or subtask is None:
                    continue
                dispatched_ids.add(candidate_id)
                dispatched.append(
                    {
                        "subtask_id": candidate_id,
                        "title": subtask.get("title"),
                        "target_id": subtask.get("target_id"),
                        "status": (result or {}).get("completion_status") or subtask.get("status"),
                        "summary": (result or {}).get("summary"),
                    }
                )
            if not candidates:
                break

        job = self.get_job(job_id)
        if job is None:
            return None, {}
        _, skipped = self._batch_dispatch_candidates(job, selected, retry_blocked)
        summary = {
            "started_at": started_at,
            "finished_at": _now_iso(),
            "dispatched_count": len(dispatched),
            "skipped_count": len(skipped),
            "max_tasks": max_tasks,
            "retry_blocked": retry_blocked,
            "dispatched": dispatched,
            "skipped": skipped,
        }
        self._touch(job, "subtask_batch_dispatched", f"批量分发子任务：{len(dispatched)} 项，跳过 {len(skipped)} 项")
        self._save_job(job)
        return job, summary

    def _build_local_provider_targets(self, config: Dict[str, Any], local_node: Dict[str, Any]) -> List[Dict[str, Any]]:
        providers = config.get("providers") if isinstance(config.get("providers"), dict) else {}
        profiles = [item for item in local_node.get("provider_profiles") or [] if isinstance(item, dict)]
        profile_by_name = {_clean_text(item.get("name")).lower(): item for item in profiles}
        targets: List[Dict[str, Any]] = []
        for provider_name, provider_cfg in providers.items():
            if not isinstance(provider_cfg, dict):
                continue
            name = _clean_text(provider_name).lower()
            profile = profile_by_name.get(name, {})
            enabled = provider_cfg.get("enabled") is not False
            available = bool(profile.get("available"))
            skills = _compact_skill_profiles(profile.get("skills"))
            targets.append(
                {
                    "target_id": f"local-{name}",
                    "target_kind": "local_provider",
                    "host_id": "local",
                    "host_kind": "local",
                    "host_name": _clean_text(local_node.get("display_name") or local_node.get("register_name") or "本机"),
                    "provider_name": name,
                    "agent_name": name,
                    "name": name,
                    "enabled": enabled,
                    "available": available,
                    "status": _provider_status(enabled, available),
                    "summary": _clean_text(local_node.get("provider_summary") or local_node.get("system_summary")),
                    "skills": skills,
                    "skill_count": int(profile.get("skill_count") or len(skills)),
                    "skill_summary": _clean_text(profile.get("skill_summary")),
                    "capabilities": {
                        "accepts_code_tasks": True,
                        "accepts_text_tasks": True,
                        "supports_workspace": True,
                    },
                    "metadata": {
                        "provider_profile": profile,
                        "workdir": _clean_text(provider_cfg.get("workdir")),
                        "binary": _clean_text(profile.get("binary")),
                        "required_env": _clean_list(profile.get("required_env")),
                        "missing_env": _clean_list(profile.get("missing_env")),
                    },
                }
            )
        return targets

    def _build_remote_worker_host(self, worker: Dict[str, Any]) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
        worker_id = _clean_text(worker.get("child_id"))
        enabled = worker.get("enabled") is not False
        host_name = _clean_text(worker.get("name") or worker_id)
        caps = worker.get("caps") if isinstance(worker.get("caps"), dict) else {}
        cli = _clean_list(caps.get("cli"))
        summary = "远程 Worker"
        if cli:
            summary += f" · CLI: {', '.join(cli)}"
        target = {
            "target_id": f"worker:{worker_id}",
            "target_kind": "remote_worker",
            "host_id": worker_id,
            "host_kind": "remote_worker",
            "host_name": host_name,
            "worker_id": worker_id,
            "provider_name": "",
            "agent_name": "worker",
            "name": host_name,
            "enabled": enabled,
            "available": enabled,
            "status": "available" if enabled else "disabled",
            "summary": summary,
            "skills": [],
            "skill_count": 0,
            "skill_summary": "",
            "capabilities": caps,
            "metadata": {
                "last_probe": worker.get("last_probe") if isinstance(worker.get("last_probe"), dict) else {},
            },
            "transport": worker.get("transport") if isinstance(worker.get("transport"), dict) else {},
        }
        host = {
            "host_id": worker_id,
            "host_kind": "remote_worker",
            "name": host_name,
            "site_name": _clean_text((worker.get("transport") or {}).get("base_url")),
            "enabled": enabled,
            "available": enabled,
            "summary": summary,
            "worker": worker,
            "agents": [target],
        }
        return host, [target]

    def _resolve_target(self, subtask: Dict[str, Any], inventory: Dict[str, Any]) -> Dict[str, Any]:
        target_id = _clean_text(subtask.get("target_id"))
        target_kind = _clean_text(subtask.get("target_kind"))
        worker_id = _clean_text(subtask.get("worker_id"))
        provider_name = _clean_text(subtask.get("provider_name")).lower()

        for target in inventory.get("targets") or []:
            if not isinstance(target, dict):
                continue
            if target_id and _clean_text(target.get("target_id")) == target_id:
                return dict(target)
            if target_kind == "local_provider" and provider_name and _clean_text(target.get("target_id")) == f"local-{provider_name}":
                return dict(target)
            if target_kind == "remote_worker" and worker_id and _clean_text(target.get("target_id")) == f"worker:{worker_id}":
                return dict(target)

        if target_id:
            return {
                "target_id": target_id,
                "target_kind": target_kind or ("local_provider" if target_id.startswith("local-") else "remote_worker"),
                "worker_id": worker_id,
                "provider_name": provider_name,
                "enabled": False,
                "available": False,
                "status": "missing",
            }
        return {
            "target_id": "",
            "target_kind": "",
            "worker_id": worker_id,
            "provider_name": provider_name,
            "enabled": False,
            "available": False,
            "status": "missing",
        }

    def _batch_dispatch_candidates(
        self,
        job: Dict[str, Any],
        selected: set,
        retry_blocked: bool,
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        eligible_statuses = {"pending"}
        if retry_blocked:
            eligible_statuses.update({"blocked", "failed"})
        candidates: List[Dict[str, Any]] = []
        skipped: List[Dict[str, Any]] = []
        subtasks = [item for item in list(job.get("subtasks") or []) if isinstance(item, dict)]
        for item in subtasks:
            if selected and not self._subtask_selected(item, selected):
                continue
            status = _clean_text(item.get("status"))
            if status not in eligible_statuses:
                continue
            title = _clean_text(item.get("title")) or _clean_text(item.get("subtask_id")) or "未命名子任务"
            if not _clean_text(item.get("target_id")):
                skipped.append(
                    {
                        "subtask_id": item.get("subtask_id"),
                        "title": title,
                        "status": status,
                        "reason": "未配置分发目标",
                    }
                )
                continue
            dependency_states = self._dependency_states(job, item)
            not_ready = [dep for dep in dependency_states if dep.get("status") != "completed"]
            if not_ready:
                skipped.append(
                    {
                        "subtask_id": item.get("subtask_id"),
                        "title": title,
                        "status": status,
                        "reason": "依赖未完成",
                        "dependencies": not_ready,
                    }
                )
                continue
            candidates.append(item)
        candidates.sort(
            key=lambda item: (
                _clean_text((item.get("planning") if isinstance(item.get("planning"), dict) else {}).get("parallel_group")),
                _clean_text(item.get("created_at")),
                _clean_text(item.get("title")),
            )
        )
        return candidates, skipped

    def _subtask_selected(self, subtask: Dict[str, Any], selected: set) -> bool:
        planning = subtask.get("planning") if isinstance(subtask.get("planning"), dict) else {}
        identifiers = {
            _clean_text(subtask.get("subtask_id")),
            _clean_text(planning.get("temp_id")),
            _clean_text(subtask.get("title")),
        }
        return bool(selected.intersection({item for item in identifiers if item}))

    def _dependency_states(self, job: Dict[str, Any], subtask: Dict[str, Any]) -> List[Dict[str, Any]]:
        planning = subtask.get("planning") if isinstance(subtask.get("planning"), dict) else {}
        dependencies = _clean_list(planning.get("depends_on") or subtask.get("depends_on"), limit=50)
        if not dependencies:
            return []
        by_key: Dict[str, Dict[str, Any]] = {}
        for item in list(job.get("subtasks") or []):
            if not isinstance(item, dict):
                continue
            item_planning = item.get("planning") if isinstance(item.get("planning"), dict) else {}
            for key in (
                _clean_text(item.get("subtask_id")),
                _clean_text(item_planning.get("temp_id")),
                _clean_text(item.get("title")),
            ):
                if key:
                    by_key[key] = item
        states: List[Dict[str, Any]] = []
        for dependency in dependencies:
            target = by_key.get(dependency)
            if not target:
                states.append({"dependency": dependency, "status": "missing", "title": ""})
                continue
            states.append(
                {
                    "dependency": dependency,
                    "status": _clean_text(target.get("status")) or "unknown",
                    "title": _clean_text(target.get("title")),
                    "subtask_id": _clean_text(target.get("subtask_id")),
                }
            )
        return states

    def _run_target(self, subtask: Dict[str, Any], target: Dict[str, Any], prompt: str) -> Dict[str, Any]:
        target_kind = _clean_text(target.get("target_kind"))
        if target.get("enabled") is False:
            return {
                "success": False,
                "message": "目标当前不可用或未启用。",
                "source": "distributed_dev",
                "result": {
                    "failure_kind": "target_unavailable",
                    "failure_summary": "目标当前不可用或未启用。",
                    "target": target,
                },
            }
        if target.get("available") is False:
            reason = _target_unavailable_reason(target)
            return {
                "success": False,
                "message": reason,
                "source": "distributed_dev",
                "result": {
                    "failure_kind": "target_unavailable",
                    "failure_summary": reason,
                    "target": target,
                },
            }

        if target_kind == "local_provider":
            request = self._build_delegate_request_for_target(subtask, target)
            task_input = self._build_delegate_task_input_for_subtask(subtask, target, prompt)
            response = delegate_agent_service.run_sync(
                task=prompt,
                task_input=task_input,
                request=request,
                context=task_input.runtime_context,
            )
            raw = self._unwrap_delegate_response_for_result(response)
            raw["distributed_dev_target"] = {
                "target_id": target.get("target_id"),
                "target_kind": target_kind,
                "provider_name": target.get("provider_name") or subtask.get("provider_name"),
            }
            raw["delegate_agent_response"] = response
            return raw

        if target_kind == "remote_worker":
            worker_id = _clean_text(target.get("worker_id") or subtask.get("worker_id"))
            caps = target.get("capabilities") if isinstance(target.get("capabilities"), dict) else {}
            result = submit_child_job(
                worker_id,
                goal=prompt,
                input_files=[],
                context={
                    "source": "distributed_dev",
                    "job_id": _clean_text(subtask.get("job_id")),
                    "subtask_id": _clean_text(subtask.get("subtask_id")),
                },
                allow_shell=True,
                allow_cli=_clean_list(caps.get("cli")),
                sync=True,
            )
            body = result.get("response") if isinstance(result.get("response"), dict) else {}
            run = body.get("run") or body.get("job") or {}
            status = _clean_text(run.get("status")).lower()
            ok = bool(result.get("success")) and status not in {"failed", "cancelled"}
            final_text = _clean_text(run.get("result_text") or run.get("error") or result.get("error"))
            return {
                "success": ok,
                "message": final_text or ("远程 Worker 已完成" if ok else "远程 Worker 执行失败"),
                "source": "distributed_dev",
                "result": {
                    "completion_status": "completed" if ok else "failed",
                    "remote_worker_response": result,
                    "worker_id": worker_id,
                    "artifacts": list(run.get("artifacts") or []),
                },
            }

        return {
            "success": False,
            "message": "子任务没有可分发目标。",
            "source": "distributed_dev",
            "result": {
                "failure_kind": "target_missing",
                "failure_summary": "子任务没有可分发目标。",
                "target": target,
            },
        }

    def _build_delegate_request_for_target(
        self,
        subtask: Dict[str, Any],
        target: Dict[str, Any],
    ) -> Dict[str, Any]:
        provider_name = _clean_text(target.get("provider_name") or subtask.get("provider_name"))
        return {
            "mode": "local_external",
            "target": provider_name or "auto",
            "reason": "distributed_dev_subtask",
        }

    def _build_delegate_task_input_for_subtask(
        self,
        subtask: Dict[str, Any],
        target: Dict[str, Any],
        prompt: str,
    ) -> TaskIn:
        job_id = _clean_text(subtask.get("job_id"))
        task_id = _clean_text(subtask.get("subtask_id")) or _make_id("ddsub")
        provider_name = _clean_text(target.get("provider_name") or subtask.get("provider_name"))
        worker_id = _clean_text(target.get("worker_id") or subtask.get("worker_id"))
        context_text = self._build_delegate_subtask_context(job_id, subtask, target)
        file_names = self._collect_delegate_subtask_files(job_id, subtask)
        job_dir = self._job_dir(job_id) if job_id else Path(PROJECT_ROOT).resolve()
        return TaskIn(
            task_id=task_id,
            route="delegate_agent",
            query=prompt,
            goal=context_text,
            context=TaskContext(
                items=[
                    CtxItem(
                        id=f"{task_id}-distributed-dev-context",
                        kind="distributed_dev_subtask_context",
                        title="Distributed-dev subtask context",
                        content=context_text,
                        source="distributed_dev",
                    )
                ],
                file_names=file_names,
            ),
            constraints=TaskConstraints.from_dict(
                {
                    "work_dir": str(job_dir),
                    "network_enabled": True,
                    "read_only": False,
                }
            ),
            runtime_context={
                "source": "distributed_dev",
                "job_id": job_id,
                "subtask_id": task_id,
                "target_id": target.get("target_id"),
                "target_kind": target.get("target_kind"),
                "provider_name": provider_name,
                "worker_id": worker_id,
                "job_workspace": str(job_dir),
                "job_materials_dir": str(job_dir / "materials") if job_id else "",
                "job_outputs_dir": str(job_dir / "outputs") if job_id else "",
                "job_tasks_dir": str(job_dir / "tasks") if job_id else "",
            },
            meta={
                "route": "distributed_dev_delegate",
                "distributed_dev": True,
                "job_id": job_id,
                "subtask_id": task_id,
                "target_provider": provider_name,
                "worker_id": worker_id,
            },
        )

    def _build_delegate_subtask_context(
        self,
        job_id: str,
        subtask: Dict[str, Any],
        target: Dict[str, Any],
    ) -> str:
        job = self.get_job(job_id) if job_id else None
        planning = subtask.get("planning") if isinstance(subtask.get("planning"), dict) else {}
        parts = [
            "## Distributed-dev Context",
            f"- Job ID: {job_id}",
            f"- Job title: {(job or {}).get('title') or ''}",
            f"- Job goal: {(job or {}).get('goal') or ''}",
            f"- Context summary: {(job or {}).get('context_summary') or ''}",
            f"- Plan summary: {(job or {}).get('plan_summary') or ''}",
            "",
            "## Subtask",
            f"- Subtask ID: {subtask.get('subtask_id') or ''}",
            f"- Title: {subtask.get('title') or ''}",
            f"- Objective: {subtask.get('objective') or ''}",
            f"- Acceptance: {subtask.get('acceptance') or ''}",
            f"- Target: {target.get('target_id') or ''}",
            f"- Scope: {', '.join(_clean_list(planning.get('scope'), limit=20))}",
            f"- Expected outputs: {', '.join(_clean_list(planning.get('expected_outputs'), limit=20))}",
            f"- Validation: {', '.join(_clean_list(planning.get('validation'), limit=20))}",
            "",
            "## Workspace Rules",
            "- The supervisor has prepared a delegate task package for this subtask.",
            "- Read task_brief.md and task_request.json before changing files.",
            "- Write generated deliverables to the delegate workspace unless the task explicitly requires modifying project files.",
            "- If you modify project files, list exact paths and validation commands in the final report.",
        ]
        if job:
            prior_outputs = self._read_prior_stage_outputs(job, "execution")
            if prior_outputs:
                parts.extend(["", "## Confirmed Stage Outputs", prior_outputs[:16000]])
        return "\n".join(parts).strip()

    def _collect_delegate_subtask_files(self, job_id: str, subtask: Dict[str, Any]) -> List[str]:
        if not job_id:
            return []
        job_dir = self._job_dir(job_id)
        paths: List[Path] = []
        job_path = self._job_path(job_id)
        if job_path.exists():
            paths.append(job_path)
        for rel in list(STAGE_OUTPUTS.values()) + list(SUMMARY_OUTPUTS.values()):
            if not rel:
                continue
            path = (job_dir / rel).resolve()
            if path.exists() and path.is_file():
                paths.append(path)
        materials_dir = job_dir / "materials"
        if materials_dir.exists():
            for path in sorted(materials_dir.rglob("*")):
                if path.is_file() and self._should_include_delegate_material(path):
                    paths.append(path)
                    if len(paths) >= 80:
                        break
        result_path = _clean_text(subtask.get("result_path"))
        if result_path:
            path = (job_dir / result_path).resolve()
            if path.exists() and path.is_file():
                paths.append(path)
        seen = set()
        out: List[str] = []
        for path in paths:
            text = str(path.resolve())
            if text in seen:
                continue
            seen.add(text)
            out.append(text)
        return out

    @staticmethod
    def _should_include_delegate_material(path: Path) -> bool:
        if not path.is_file():
            return False
        if path.stat().st_size > 2 * 1024 * 1024:
            return False
        return path.suffix.lower() in {
            ".md",
            ".markdown",
            ".txt",
            ".json",
            ".yaml",
            ".yml",
            ".csv",
            ".tsv",
            ".html",
            ".css",
            ".js",
            ".ts",
            ".py",
            ".vue",
        }

    @staticmethod
    def _unwrap_delegate_response_for_result(response: Dict[str, Any]) -> Dict[str, Any]:
        payload = response.get("result") if isinstance(response.get("result"), dict) else {}
        delegate_payload = payload.get("delegate_result") if isinstance(payload.get("delegate_result"), dict) else {}
        if delegate_payload:
            report = payload.get("delegate_report") if isinstance(payload.get("delegate_report"), dict) else {}
            if report and not isinstance(delegate_payload.get("report"), dict):
                delegate_payload = dict(delegate_payload)
                delegate_payload["report"] = report
            return {
                "success": bool(response.get("success")),
                "message": response.get("message"),
                "source": response.get("source") or "delegate_agent",
                "steps": response.get("steps") if isinstance(response.get("steps"), list) else [],
                "result": delegate_payload,
            }
        return {
            "success": bool(response.get("success")),
            "message": response.get("message"),
            "source": response.get("source") or "delegate_agent",
            "steps": response.get("steps") if isinstance(response.get("steps"), list) else [],
            "result": {
                "report": payload.get("delegate_report") if isinstance(payload.get("delegate_report"), dict) else {},
                "delegate_response": payload,
                "task_package": payload.get("task_package") if isinstance(payload.get("task_package"), dict) else {},
            },
        }

    def _build_dispatch_prompt(
        self,
        job: Dict[str, Any],
        subtask: Dict[str, Any],
        target: Dict[str, Any],
        inventory: Dict[str, Any],
    ) -> str:
        standard_instruction = self._build_dev_standard_instruction()
        prior_outputs = self._read_prior_stage_outputs(job, "execution")
        return "\n".join(
            [
                "你是分布式开发调度中的子任务执行智能体。",
                "请一次性完整处理当前子任务；不要扩大范围；遇到无法继续的问题要明确返回 blocked 或 failed。",
                "你的目标不是一次性完成整个工程，而是尽量完整完成当前模块或功能切片，并让 demo 能逐步成型。",
                "开发过程必须遵守开发流程规范和开发文档规范；实现代码时优先使用 Codex/Coding Agent 的本地技能机制。",
                standard_instruction,
                "",
                "【总任务】",
                f"标题：{job.get('title') or ''}",
                f"目标：{job.get('goal') or ''}",
                f"资料摘要：{job.get('context_summary') or ''}",
                f"计划摘要：{job.get('plan_summary') or ''}",
                "",
                "【当前子任务】",
                f"子任务ID：{subtask.get('subtask_id') or ''}",
                f"标题：{subtask.get('title') or ''}",
                f"目标：{subtask.get('objective') or ''}",
                f"验收标准：{subtask.get('acceptance') or ''}",
                f"目标：{target.get('target_id') or ''} / {target.get('name') or ''}",
                "",
                "【已确认阶段产物】",
                prior_outputs[:16000],
                "",
                "【可用主机和智能体清单】",
                json.dumps(
                    self._compact_inventory(inventory),
                    ensure_ascii=False,
                    indent=2,
                    default=str,
                )[:12000],
                "",
                "【返回格式】",
                "请在最终回复中使用以下字段，内容保持简洁：",
                "completion_status: completed / blocked / failed",
                "summary: 本子任务完成情况",
                "outputs: 产物、patch、文件路径或可直接使用的结果",
                "files_changed: 修改过的文件",
                "files_created: 新增文件",
                "commands: 执行过的命令和验证结果",
                "blockers: 阻塞原因或需要主机二次调度的问题",
                "recommended_next_steps: 建议下一步",
            ]
        )

    def _build_plan_draft_prompt(self, job: Dict[str, Any], inventory: Dict[str, Any], payload: Dict[str, Any]) -> str:
        existing_subtasks = [
            {
                "title": item.get("title"),
                "objective": item.get("objective"),
                "target_id": item.get("target_id"),
                "status": item.get("status"),
            }
            for item in list(job.get("subtasks") or [])
            if isinstance(item, dict)
        ]
        standard_instruction = self._build_dev_standard_instruction()
        prior_outputs = self._read_prior_stage_outputs(job, "planning")
        return "\n".join(
            [
                "你是分布式软件开发任务规划智能体。",
                "只生成可编辑的拆任务草案，不要执行任何子任务，不要修改文件。",
                "不要调用工具，不要读写磁盘，不要尝试创建文件；只根据提示中提供的信息返回结构化草案。",
                "目标是快速识别产品意图，拆分模块，并尽量让后续编码智能体建立可运行的软件 demo。",
                "拆分必须围绕产品功能模块、用户流程、数据流和可演示能力，不要按外部文件夹或技术层机械拆分。",
                "必须基于给定 inventory 中存在的 target_id 分配目标；不确定时优先选择本机可用 provider，并在 risks 中说明。",
                "每个子任务必须能由一个智能体一次完整完成，并包含明确验收标准。",
                "每个编码子任务都要尽量包含：功能目标、demo 可见结果、涉及模块、预期文件、文档同步、验证方式。",
                "有依赖的任务写入 depends_on；可并行的任务使用相同 parallel_group。",
                "每个涉及代码的子任务都要要求执行智能体先使用开发流程规范和开发文档规范，至少同步必要 doc/ 文档。",
                standard_instruction,
                "",
                "【任务】",
                f"标题：{job.get('title') or ''}",
                f"目标：{job.get('goal') or ''}",
                f"资料摘要：{job.get('context_summary') or ''}",
                f"计划摘要：{job.get('plan_summary') or ''}",
                f"补充要求：{_clean_text(payload.get('instruction') or payload.get('extra_instruction') or payload.get('extraInstruction'))}",
                "",
                "【已有子任务】",
                json.dumps(existing_subtasks, ensure_ascii=False, indent=2, default=str)[:8000],
                "",
                "【已确认阶段产物】",
                prior_outputs[:9000],
                "",
                "【可用主机和智能体清单】",
                json.dumps(self._compact_inventory(inventory), ensure_ascii=False, indent=2, default=str)[:12000],
                "",
                "【草案要求】",
                "summary: 一句话说明拆分策略",
                "assumptions: 只列关键假设",
                "subtasks: 每项包含 temp_id/title/objective/acceptance/target_id/target_kind/provider_name/worker_id/depends_on/scope/expected_outputs/validation/parallel_group/risk",
                "expected_outputs: 必须覆盖代码或 demo 产物、必要文档、验证结果",
                "validation: 写明可执行命令、构建、接口烟测或人工验收方式",
                "risks: 只列影响执行的风险",
                "validation_plan: 最终整体验证计划",
            ]
        )

    def _build_stage_doc_prompt(self, job: Dict[str, Any], stage: str, payload: Dict[str, Any]) -> str:
        instruction = _clean_text(payload.get("instruction") or payload.get("extra_instruction") or payload.get("extraInstruction"))
        mode = _clean_text(payload.get("mode"))
        current_content = ""
        output_rel = STAGE_OUTPUTS.get(stage, "")
        if output_rel:
            try:
                current_content = self._resolve_job_relative_path(job["job_id"], output_rel, must_exist=True).read_text(encoding="utf-8", errors="replace")
            except Exception:
                current_content = ""
        prior_outputs = self._read_prior_stage_outputs(job, stage)
        materials = self._summarize_materials(job["job_id"])
        standard_instruction = self._build_dev_standard_instruction()
        return "\n".join(
            [
                "你是软件开发流程工作台的阶段文档生成智能体。",
                "只生成当前阶段文档内容，不要执行代码，不要修改项目源码。",
                "不要调用工具，不要读写磁盘，不要尝试创建文件；只根据提示中提供的信息返回结构化阶段文档。",
                "内容必须简洁，保留核心信息，避免长篇解释。",
                "当前阶段文档必须遵守开发流程规范和开发文档规范。",
                standard_instruction,
                f"当前阶段：{STAGE_LABELS.get(stage, stage)}",
                f"模式：{'根据修改意见重写' if mode == 'revise' else '首次生成或重新生成'}",
                "",
                "【项目】",
                f"标题：{job.get('title') or ''}",
                f"目标：{job.get('goal') or ''}",
                f"资料摘要：{job.get('context_summary') or ''}",
                f"计划摘要：{job.get('plan_summary') or ''}",
                "",
                "【资料文件】",
                materials[:8000],
                "",
                "【前序阶段产物】",
                prior_outputs[:12000],
                "",
                "【当前已有内容】",
                current_content[:12000],
                "",
                "【用户修改意见】",
                instruction,
                "",
                "【写作格式要求】",
                self._stage_prompt_requirements(stage),
                "",
                "返回 content 字段时直接给 Markdown 正文。",
            ]
        )

    def _stage_prompt_requirements(self, stage: str) -> str:
        templates = {
            "analysis": "产品意图；目标用户；核心场景；资料清单；相关功能模块；已知约束；缺失信息；风险；进入需求阶段前需确认的问题。",
            "requirements": "产品目标；demo 范围；不做什么；核心用户流程；输入输出；约束；验收标准；待确认问题。",
            "design": "功能模块划分；demo 结构；数据结构；接口；前端交互；状态流；错误处理；兼容影响；验证方式。",
            "summary": "完成内容；子任务结果；产物；验证；遗留问题；建议下一步。",
        }
        return templates.get(stage, "只写核心结论、风险和下一步。")

    def _build_dev_standard_instruction(self) -> str:
        base = self._dev_standard_base_dir()
        project_root = Path(PROJECT_ROOT)
        abs_paths = [str((project_root / rel).resolve()) for rel in DEV_STANDARD_SKILL_DIRS]
        return "\n".join(
            [
                "【开发规范 Skills】",
                "优先使用已加载或可用的 dev-process-standard 与 dev-documentation-standard skills。",
                "如果当前智能体环境没有导入这些 skills，请读取下列 SKILL.md 后再继续：",
                f"- 仓库相对目录：{base}",
                *[f"- 调度端参考路径：{path}" for path in abs_paths],
                "跨主机执行时不要硬编码调度端盘符；应先在当前仓库根目录下查找 data/skills/development-standards/。",
                "找不到时再根据调度端参考路径判断用户需要的规范内容，至少遵守：阶段确认、模块按功能拆分、doc/ 文档简洁同步、每次有意义修改更新 change-log。",
            ]
        )

    def _dev_standard_base_dir(self) -> str:
        return "data/skills/development-standards"

    def _format_stage_markdown(self, stage: str, report: Dict[str, Any], content: str) -> str:
        title = _clean_text(report.get("title")) or STAGE_LABELS.get(stage, stage)
        questions = _clean_list(report.get("questions"), limit=30)
        risks = _clean_list(report.get("risks"), limit=30)
        parts = [f"# {title}", "", _clean_text(content)]
        if questions:
            parts.extend(["", "## 待确认问题", "", *[f"- {item}" for item in questions]])
        if risks:
            parts.extend(["", "## 风险", "", *[f"- {item}" for item in risks]])
        return "\n".join(parts).strip() + "\n"

    def _fallback_stage_content(self, job: Dict[str, Any], stage: str, message: Any) -> str:
        return "\n".join(
            [
                f"生成阶段：{STAGE_LABELS.get(stage, stage)}",
                f"项目目标：{job.get('goal') or ''}",
                f"结果：{_clean_text(message) or '未生成内容'}",
            ]
        )

    def _read_prior_stage_outputs(self, job: Dict[str, Any], stage: str) -> str:
        current_index = WORKFLOW_STAGES.index(stage) if stage in WORKFLOW_STAGES else len(WORKFLOW_STAGES)
        parts: List[str] = []
        for prior in WORKFLOW_STAGES[:current_index]:
            rel = STAGE_OUTPUTS.get(prior)
            if not rel:
                continue
            try:
                text = self._resolve_job_relative_path(job["job_id"], rel, must_exist=True).read_text(encoding="utf-8", errors="replace")
            except Exception:
                continue
            if text.strip():
                parts.append(f"## {STAGE_LABELS.get(prior, prior)}\n{text.strip()}")
        return "\n\n".join(parts)

    def _summarize_materials(self, job_id: str) -> str:
        materials_dir = self._job_dir(job_id) / "materials"
        if not materials_dir.exists():
            return "materials/ 为空。"
        rows = []
        inline_parts = []
        inline_budget = 20000
        text_suffixes = {".md", ".markdown", ".txt", ".json", ".yaml", ".yml", ".csv", ".tsv", ".html", ".css", ".js", ".ts", ".py"}
        for item in sorted(materials_dir.rglob("*")):
            if item.is_file():
                rel = self._relative_to_job(job_id, item)
                rows.append(f"- {rel} ({item.stat().st_size} bytes)")
                if item.suffix.lower() in text_suffixes and item.stat().st_size <= 200000 and inline_budget > 0:
                    try:
                        content = item.read_text(encoding="utf-8", errors="replace").strip()
                    except Exception:
                        content = ""
                    if content:
                        clipped = content[:inline_budget]
                        inline_budget -= len(clipped)
                        inline_parts.extend(["", f"### {rel}", "", clipped])
                if len(rows) >= 120:
                    break
        if not rows:
            return "materials/ 为空。"
        parts = ["## 文件清单", "", *rows]
        if inline_parts:
            parts.extend(["", "## 小型文本资料正文", *inline_parts])
        return "\n".join(parts)

    def _make_blocked_plan_draft(
        self,
        *,
        provider_name: str,
        message: str,
        inventory: Dict[str, Any],
    ) -> Dict[str, Any]:
        return self._normalize_plan_draft(
            {
                "summary": message,
                "risks": [message],
                "subtasks": [],
                "validation_plan": [],
            },
            provider_name=provider_name,
            raw_result={
                "success": False,
                "message": message,
                "source": "distributed_dev",
                "result": {"failure_kind": "planner_unavailable"},
            },
            inventory=inventory,
        )

    def _normalize_plan_draft(
        self,
        payload: Dict[str, Any] | None,
        *,
        provider_name: str,
        raw_result: Dict[str, Any],
        inventory: Dict[str, Any],
    ) -> Dict[str, Any]:
        raw = payload if isinstance(payload, dict) else {}
        targets = {
            _clean_text(item.get("target_id")): item
            for item in list(inventory.get("targets") or [])
            if isinstance(item, dict) and _clean_text(item.get("target_id"))
        }
        subtasks: List[Dict[str, Any]] = []
        for index, item in enumerate(list(raw.get("subtasks") or []), start=1):
            if not isinstance(item, dict):
                continue
            target_id = _clean_text(item.get("target_id") or item.get("targetId"))
            target = targets.get(target_id) if target_id else None
            if not target:
                target = self._choose_default_plan_target(targets)
                target_id = _clean_text(target.get("target_id")) if target else ""
            target_kind = _clean_text(item.get("target_kind") or item.get("targetKind") or (target or {}).get("target_kind"))
            provider_name_value = _clean_text(item.get("provider_name") or item.get("providerName") or (target or {}).get("provider_name")).lower()
            worker_id = _clean_text(item.get("worker_id") or item.get("workerId") or (target or {}).get("worker_id"))
            temp_id = _clean_text(item.get("temp_id") or item.get("tempId")) or f"T{index}"
            subtasks.append(
                {
                    "temp_id": temp_id,
                    "title": _clean_text(item.get("title")) or f"子任务 {index}",
                    "objective": _clean_text(item.get("objective") or item.get("goal")),
                    "acceptance": _clean_text(item.get("acceptance") or item.get("acceptance_criteria") or item.get("acceptanceCriteria")),
                    "target_id": target_id,
                    "target_kind": target_kind,
                    "provider_name": provider_name_value,
                    "worker_id": worker_id,
                    "depends_on": _clean_list(item.get("depends_on") or item.get("dependsOn"), limit=30),
                    "scope": _clean_list(item.get("scope"), limit=30),
                    "expected_outputs": _clean_list(item.get("expected_outputs") or item.get("expectedOutputs"), limit=30),
                    "validation": _clean_list(item.get("validation"), limit=30),
                    "parallel_group": _clean_text(item.get("parallel_group") or item.get("parallelGroup")),
                    "risk": _clean_text(item.get("risk")),
                }
            )
        return {
            "draft_id": _make_id("ddplan"),
            "created_at": _now_iso(),
            "source_provider": provider_name,
            "status": "ready" if subtasks else "blocked",
            "summary": _clean_text(raw.get("summary") or raw_result.get("message")),
            "assumptions": _clean_list(raw.get("assumptions"), limit=30),
            "subtasks": subtasks,
            "risks": _clean_list(raw.get("risks"), limit=30),
            "validation_plan": _clean_list(raw.get("validation_plan") or raw.get("validationPlan"), limit=30),
            "inventory_snapshot": self._compact_inventory(inventory),
            "raw_result": raw_result,
            "applied_at": "",
            "applied_subtask_ids": [],
        }

    def _choose_default_plan_target(self, targets: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
        for item in targets.values():
            if item.get("target_kind") == "local_provider" and item.get("available") is not False and item.get("enabled") is not False:
                return item
        for item in targets.values():
            if item.get("available") is not False and item.get("enabled") is not False:
                return item
        return {}

    def _normalize_result_from_raw(self, raw_result: Dict[str, Any]) -> Dict[str, Any]:
        raw = raw_result if isinstance(raw_result, dict) else {}
        result_payload = raw.get("result") if isinstance(raw.get("result"), dict) else {}
        remote_response = result_payload.get("remote_response") if isinstance(result_payload.get("remote_response"), dict) else {}
        remote_result = remote_response.get("result") if isinstance(remote_response.get("result"), dict) else {}
        report = result_payload.get("report") if isinstance(result_payload.get("report"), dict) else {}
        delegate_response = result_payload.get("delegate_response") if isinstance(result_payload.get("delegate_response"), dict) else {}
        delegate_report = result_payload.get("delegate_report") if isinstance(result_payload.get("delegate_report"), dict) else {}
        parsed_json = result_payload.get("parsed_json") if isinstance(result_payload.get("parsed_json"), dict) else {}
        if not report and isinstance(parsed_json, dict):
            report = parsed_json
        if not report and isinstance(remote_result.get("report"), dict):
            report = remote_result.get("report") or {}
        if not report and delegate_report:
            report = delegate_report
        if not report and isinstance(delegate_response.get("delegate_report"), dict):
            report = delegate_response.get("delegate_report") or {}

        completion = _clean_text(
            report.get("completion_status")
            or remote_result.get("completion_status")
            or result_payload.get("completion_status")
            or delegate_response.get("completion_status")
        ).lower()
        if completion == "partial":
            completion = "blocked"
        if completion not in TERMINAL_STATUSES:
            if raw.get("success"):
                completion = "completed"
            else:
                failure_kind = _clean_text(result_payload.get("failure_kind") or remote_result.get("failure_kind")).lower()
                if failure_kind in {"target_unavailable", "target_config_error"} or result_payload.get("missing_env"):
                    completion = "blocked"
                else:
                    completion = "failed"

        return self._normalize_result(
            {
                "completion_status": completion,
                "summary": report.get("task_summary") or report.get("summary") or raw.get("message") or remote_response.get("message"),
                "outputs": report.get("outputs") or report.get("deliverables") or remote_result.get("outputs"),
                "files_changed": report.get("files_changed") or remote_result.get("files_changed"),
                "files_created": report.get("files_created") or remote_result.get("files_created"),
                "commands": report.get("commands_and_validation") or report.get("commands") or remote_result.get("commands"),
                "blockers": report.get("risks_or_unresolved_issues") or report.get("blockers") or result_payload.get("failure_summary") or remote_result.get("failure_summary"),
                "recommended_next_steps": report.get("recommended_next_steps") or remote_result.get("recommended_next_steps"),
            }
        )

    def _normalize_result(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        status = _clean_text(payload.get("completion_status") or payload.get("status")).lower()
        if status == "partial":
            status = "blocked"
        if status not in TERMINAL_STATUSES:
            status = "completed" if status in {"done", "success"} else "failed"
        blockers = _clean_list(payload.get("blockers") or payload.get("problems"), limit=30)
        return {
            "completion_status": status,
            "summary": _clean_text(payload.get("summary") or payload.get("task_summary")),
            "outputs": _clean_list(payload.get("outputs") or payload.get("deliverables"), limit=50),
            "files_changed": _clean_list(payload.get("files_changed") or payload.get("filesChanged"), limit=80),
            "files_created": _clean_list(payload.get("files_created") or payload.get("filesCreated"), limit=80),
            "commands": _clean_list(payload.get("commands") or payload.get("commands_and_validation"), limit=80),
            "blockers": blockers,
            "recommended_next_steps": _clean_list(payload.get("recommended_next_steps") or payload.get("next_steps"), limit=30),
            "recorded_at": _now_iso(),
        }

    def _get_planner_provider_cfg(self) -> Dict[str, Any] | None:
        providers = self.config_store.load().get("providers")
        providers = providers if isinstance(providers, dict) else {}
        cfg = providers.get("claude")
        if isinstance(cfg, dict) and cfg.get("enabled") is not False:
            return cfg
        return None

    def _normalize_stage(self, value: Any) -> str:
        stage = _clean_text(value).lower()
        if stage not in WORKFLOW_STAGES:
            raise ValueError(f"unknown stage: {stage or value}")
        return stage

    def _ensure_current_stage(self, job: Dict[str, Any], stage: str) -> None:
        current = self._normalize_existing_stage(job.get("workflow_stage"))
        if stage != current:
            label = STAGE_LABELS.get(current, current)
            raise ValueError(f"只能处理当前阶段：{label}")

    def _ensure_stage_can_confirm(self, job: Dict[str, Any], stage: str) -> None:
        if stage == "materials":
            return
        if stage == "planning":
            raise ValueError("任务拆分阶段请先应用任务计划，应用后会进入分发执行阶段。")
        if stage == "execution":
            self._ensure_execution_can_confirm(job)
            artifacts = job.get("stage_artifacts") if isinstance(job.get("stage_artifacts"), dict) else {}
            item = artifacts.get(stage) if isinstance(artifacts.get(stage), dict) else {}
            if _clean_text(item.get("status")) != "pending_confirm":
                raise ValueError("执行结果尚未整理，不能确认。")
            rel_path = _clean_text(item.get("path"))
            if rel_path:
                self._resolve_job_relative_path(job["job_id"], rel_path, must_exist=True)
            return
        artifacts = job.get("stage_artifacts") if isinstance(job.get("stage_artifacts"), dict) else {}
        item = artifacts.get(stage) if isinstance(artifacts.get(stage), dict) else {}
        if _clean_text(item.get("status")) != "pending_confirm":
            raise ValueError("当前阶段产物尚未生成，不能确认。")
        rel_path = _clean_text(item.get("path"))
        if rel_path:
            self._resolve_job_relative_path(job["job_id"], rel_path, must_exist=True)

    def _ensure_execution_can_confirm(self, job: Dict[str, Any]) -> None:
        subtasks = [item for item in list(job.get("subtasks") or []) if isinstance(item, dict)]
        if not subtasks:
            raise ValueError("执行阶段还没有正式子任务，不能确认。")
        unfinished = [item for item in subtasks if _clean_text(item.get("status")) not in TERMINAL_STATUSES]
        if unfinished:
            raise ValueError("仍有子任务未返回 completed/blocked/failed，不能确认执行阶段。")

    def _initial_stage_artifacts(self) -> Dict[str, Dict[str, Any]]:
        result: Dict[str, Dict[str, Any]] = {}
        for stage in WORKFLOW_STAGES:
            result[stage] = {
                "stage": stage,
                "label": STAGE_LABELS.get(stage, stage),
                "status": "not_started",
                "path": STAGE_OUTPUTS.get(stage, ""),
                "confirmed_at": "",
                "updated_at": "",
            }
        result["materials"]["status"] = "pending_confirm"
        return result

    def _merge_stage_artifacts(self, raw: Any) -> Dict[str, Dict[str, Any]]:
        result = self._initial_stage_artifacts()
        if isinstance(raw, dict):
            for stage, value in raw.items():
                if stage not in result or not isinstance(value, dict):
                    continue
                result[stage].update(value)
                result[stage]["stage"] = stage
                result[stage]["label"] = STAGE_LABELS.get(stage, stage)
                result[stage]["path"] = _clean_text(result[stage].get("path")) or STAGE_OUTPUTS.get(stage, "")
        return result

    def _mark_stage_artifact(
        self,
        job: Dict[str, Any],
        stage: str,
        *,
        status: str,
        path: str | None = None,
        raw_result: Dict[str, Any] | None = None,
    ) -> None:
        artifacts = job.get("stage_artifacts")
        if not isinstance(artifacts, dict):
            artifacts = self._initial_stage_artifacts()
            job["stage_artifacts"] = artifacts
        item = artifacts.get(stage)
        if not isinstance(item, dict):
            item = {"stage": stage, "label": STAGE_LABELS.get(stage, stage)}
            artifacts[stage] = item
        item["status"] = status
        item["updated_at"] = _now_iso()
        if path is not None:
            item["path"] = path
        elif stage in STAGE_OUTPUTS:
            item["path"] = STAGE_OUTPUTS[stage]
        if status == "confirmed":
            item["confirmed_at"] = _now_iso()
        if raw_result is not None:
            item["raw_result"] = raw_result

    def _clear_summary_state(self, job: Dict[str, Any]) -> None:
        job["result_aggregation"] = {}
        job["review_report"] = {}
        job["final_report"] = {}
        artifacts = job.get("stage_artifacts") if isinstance(job.get("stage_artifacts"), dict) else {}
        item = artifacts.get("summary") if isinstance(artifacts.get("summary"), dict) else None
        if item and _clean_text(item.get("status")) != "confirmed":
            item["status"] = "not_started"
            item["path"] = STAGE_OUTPUTS.get("summary", "")
            item["updated_at"] = _now_iso()
            item["confirmed_at"] = ""
            item.pop("raw_result", None)

    def _write_stage_output(self, job_id: str, stage: str, content: str) -> Path:
        rel = STAGE_OUTPUTS.get(stage)
        if not rel:
            raise ValueError(f"stage has no output file: {stage}")
        return self._write_output_file(job_id, rel, content)

    def _write_output_file(self, job_id: str, rel_path: str, content: str) -> Path:
        path = self._resolve_job_relative_path(job_id, rel_path, must_exist=False)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(str(content or ""), encoding="utf-8")
        return path

    def _write_subtask_result_file(self, job_id: str, subtask: Dict[str, Any]) -> Path | None:
        subtask_id = _clean_text(subtask.get("subtask_id"))
        if not subtask_id:
            return None
        rel = f"tasks/{subtask_id}/result.json"
        path = self._resolve_job_relative_path(job_id, rel, must_exist=False)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "job_id": subtask.get("job_id") or job_id,
            "subtask_id": subtask_id,
            "title": subtask.get("title"),
            "status": subtask.get("status"),
            "target_id": subtask.get("target_id"),
            "target_kind": subtask.get("target_kind"),
            "provider_name": subtask.get("provider_name"),
            "worker_id": subtask.get("worker_id"),
            "result": subtask.get("result") if isinstance(subtask.get("result"), dict) else {},
            "dispatch": subtask.get("dispatch") if isinstance(subtask.get("dispatch"), dict) else {},
            "updated_at": _now_iso(),
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        subtask["result_path"] = rel
        return path

    def _render_task_plan_markdown(self, draft: Dict[str, Any]) -> str:
        lines = ["# 任务拆分计划", "", _clean_text(draft.get("summary"))]
        subtasks = [item for item in list(draft.get("subtasks") or []) if isinstance(item, dict)]
        if subtasks:
            lines.extend(["", "## 子任务", ""])
            for item in subtasks:
                lines.extend(
                    [
                        f"### {item.get('temp_id') or ''} {item.get('title') or ''}".strip(),
                        f"- 目标：{item.get('objective') or ''}",
                        f"- 验收：{item.get('acceptance') or ''}",
                        f"- 分配：{item.get('target_id') or ''}",
                        f"- 依赖：{', '.join(_clean_list(item.get('depends_on'))) or '无'}",
                        f"- 范围：{', '.join(_clean_list(item.get('scope'))) or '未限定'}",
                        f"- 验证：{', '.join(_clean_list(item.get('validation'))) or '未指定'}",
                        f"- 风险：{item.get('risk') or '无'}",
                        "",
                    ]
                )
        risks = _clean_list(draft.get("risks"), limit=30)
        if risks:
            lines.extend(["## 风险", "", *[f"- {item}" for item in risks], ""])
        validation = _clean_list(draft.get("validation_plan"), limit=30)
        if validation:
            lines.extend(["## 总体验证", "", *[f"- {item}" for item in validation], ""])
        return "\n".join(lines).strip() + "\n"

    def _render_execution_report_markdown(self, job: Dict[str, Any]) -> str:
        lines = ["# 执行结果整理", ""]
        subtasks = [item for item in list(job.get("subtasks") or []) if isinstance(item, dict)]
        completed = len([item for item in subtasks if item.get("status") == "completed"])
        blocked = len([item for item in subtasks if item.get("status") in {"blocked", "failed"}])
        lines.extend(
            [
                f"- 子任务总数：{len(subtasks)}",
                f"- 已完成：{completed}",
                f"- 需处理：{blocked}",
                "",
                "## 子任务结果",
                "",
            ]
        )
        for item in subtasks:
            result = item.get("result") if isinstance(item.get("result"), dict) else {}
            outputs = _clean_list(result.get("outputs"), limit=20)
            files_changed = _clean_list(result.get("files_changed") or result.get("filesChanged"), limit=20)
            blockers = _clean_list(result.get("blockers"), limit=20)
            lines.extend(
                [
                    f"### {item.get('title') or item.get('subtask_id') or '未命名子任务'}",
                    f"- 状态：{item.get('status') or 'unknown'}",
                    f"- 目标：{item.get('target_id') or '未分配'}",
                    f"- 摘要：{result.get('summary') or ''}",
                    f"- 产物：{', '.join(outputs) if outputs else '无'}",
                    f"- 修改文件：{', '.join(files_changed) if files_changed else '无'}",
                    f"- 问题：{', '.join(blockers) if blockers else '无'}",
                    "",
                ]
            )
        return "\n".join(lines).strip() + "\n"

    def _build_result_aggregation(self, job: Dict[str, Any]) -> Dict[str, Any]:
        subtasks = [item for item in list(job.get("subtasks") or []) if isinstance(item, dict)]
        status_counts = {status: 0 for status in sorted(TERMINAL_STATUSES)}
        completion_matrix: List[Dict[str, Any]] = []
        artifacts: List[Dict[str, Any]] = []
        file_writers: Dict[str, List[str]] = {}
        validation_gaps: List[str] = []
        blockers: List[Dict[str, Any]] = []
        redispatch_candidates: List[Dict[str, Any]] = []
        task_result_files: List[str] = []

        for item in subtasks:
            result = item.get("result") if isinstance(item.get("result"), dict) else {}
            if result:
                self._write_subtask_result_file(job["job_id"], item)
            result_path = _clean_text(item.get("result_path"))
            if result_path:
                task_result_files.append(result_path)

            status = _clean_text(item.get("status")) or _clean_text(result.get("completion_status")) or "unknown"
            if status in status_counts:
                status_counts[status] += 1
            title = _clean_text(item.get("title")) or _clean_text(item.get("subtask_id")) or "未命名子任务"
            outputs = _clean_list(result.get("outputs"), limit=30)
            files_changed = _clean_list(result.get("files_changed") or result.get("filesChanged"), limit=50)
            files_created = _clean_list(result.get("files_created") or result.get("filesCreated"), limit=50)
            commands = _clean_list(result.get("commands"), limit=50)
            blocker_list = _clean_list(result.get("blockers"), limit=30)
            next_steps = _clean_list(result.get("recommended_next_steps") or result.get("next_steps"), limit=30)

            completion_matrix.append(
                {
                    "subtask_id": item.get("subtask_id"),
                    "title": title,
                    "target_id": item.get("target_id"),
                    "target_kind": item.get("target_kind"),
                    "status": status,
                    "summary": result.get("summary"),
                    "outputs": outputs,
                    "files_changed": files_changed,
                    "files_created": files_created,
                    "commands": commands,
                    "blockers": blocker_list,
                    "recommended_next_steps": next_steps,
                    "result_path": result_path,
                }
            )

            for output in outputs:
                artifacts.append({"kind": "output", "path": output, "subtask_id": item.get("subtask_id"), "title": title})
            for file_path in files_changed:
                artifacts.append({"kind": "changed", "path": file_path, "subtask_id": item.get("subtask_id"), "title": title})
                file_writers.setdefault(file_path, []).append(_clean_text(item.get("subtask_id")) or title)
            for file_path in files_created:
                artifacts.append({"kind": "created", "path": file_path, "subtask_id": item.get("subtask_id"), "title": title})
                file_writers.setdefault(file_path, []).append(_clean_text(item.get("subtask_id")) or title)

            if status in {"blocked", "failed"}:
                blockers.append(
                    {
                        "subtask_id": item.get("subtask_id"),
                        "title": title,
                        "status": status,
                        "blockers": blocker_list or [_clean_text(result.get("summary")) or "未说明阻塞原因"],
                    }
                )
                redispatch_candidates.append(
                    {
                        "subtask_id": item.get("subtask_id"),
                        "title": title,
                        "reason": "; ".join(blocker_list) or _clean_text(result.get("summary")) or status,
                        "recommended_next_steps": next_steps or ["重新明确资料、目标或执行环境后再分发"],
                    }
                )
            if not commands:
                validation_gaps.append(f"{title}: 未登记验证命令或验证结果")
            if status == "completed" and not outputs and not files_changed and not files_created:
                validation_gaps.append(f"{title}: 已完成但未登记产物或文件变更")

        conflicts = [
            {"path": path, "subtasks": writers}
            for path, writers in sorted(file_writers.items())
            if len(set(writers)) > 1
        ]
        stage_outputs: List[str] = []
        seen_outputs = set()
        for rel in list(STAGE_OUTPUTS.values()) + list(SUMMARY_OUTPUTS.values()):
            if not rel or rel in seen_outputs:
                continue
            seen_outputs.add(rel)
            try:
                self._resolve_job_relative_path(job["job_id"], rel, must_exist=True)
            except Exception:
                continue
            stage_outputs.append(rel)

        validation_gaps = _clean_list(validation_gaps, limit=120)
        summary = (
            f"子任务 {len(subtasks)} 项，完成 {status_counts.get('completed', 0)} 项，"
            f"阻塞 {status_counts.get('blocked', 0)} 项，失败 {status_counts.get('failed', 0)} 项。"
        )
        return {
            "generated_at": _now_iso(),
            "summary": summary,
            "status_counts": status_counts,
            "completion_matrix": completion_matrix,
            "artifacts": artifacts[:200],
            "conflicts": conflicts,
            "validation_gaps": validation_gaps,
            "blockers": blockers,
            "redispatch_candidates": redispatch_candidates,
            "review_input_scope": {
                "stage_outputs": stage_outputs,
                "task_result_files": _clean_list(task_result_files, limit=200),
            },
        }

    def _render_aggregation_report_markdown(self, aggregation: Dict[str, Any]) -> str:
        lines = ["# 多主机结果汇总", "", _clean_text(aggregation.get("summary"))]
        matrix = [item for item in list(aggregation.get("completion_matrix") or []) if isinstance(item, dict)]
        if matrix:
            lines.extend(["", "## 完成矩阵", "", "| 子任务 | 目标 | 状态 | 产物 | 验证 |", "| --- | --- | --- | --- | --- |"])
            for item in matrix:
                outputs = ", ".join(_clean_list(item.get("outputs"), limit=8)) or "无"
                commands = ", ".join(_clean_list(item.get("commands"), limit=5)) or "未登记"
                lines.append(
                    "| "
                    + " | ".join(
                        [
                            _md_cell(item.get("title") or item.get("subtask_id")),
                            _md_cell(item.get("target_id") or "未分配"),
                            _md_cell(item.get("status")),
                            _md_cell(outputs),
                            _md_cell(commands),
                        ]
                    )
                    + " |"
                )
        artifacts = [item for item in list(aggregation.get("artifacts") or []) if isinstance(item, dict)]
        if artifacts:
            lines.extend(["", "## 产物与文件", ""])
            for item in artifacts[:80]:
                lines.append(f"- {_clean_text(item.get('kind'))}: {_clean_text(item.get('path'))} ({_clean_text(item.get('title'))})")
        conflicts = [item for item in list(aggregation.get("conflicts") or []) if isinstance(item, dict)]
        lines.extend(["", "## 冲突", ""])
        if conflicts:
            for item in conflicts:
                lines.append(f"- {_clean_text(item.get('path'))}: {', '.join(_clean_list(item.get('subtasks'), limit=20))}")
        else:
            lines.append("- 未发现多个子任务登记同一文件的冲突。")
        validation_gaps = _clean_list(aggregation.get("validation_gaps"), limit=120)
        lines.extend(["", "## 验证缺口", ""])
        lines.extend([f"- {item}" for item in validation_gaps] or ["- 未发现已登记的验证缺口。"])
        blockers = [item for item in list(aggregation.get("blockers") or []) if isinstance(item, dict)]
        lines.extend(["", "## 阻塞与失败", ""])
        if blockers:
            for item in blockers:
                reason = "; ".join(_clean_list(item.get("blockers"), limit=10))
                lines.append(f"- {_clean_text(item.get('title'))} [{_clean_text(item.get('status'))}]: {reason}")
        else:
            lines.append("- 无 blocked/failed 子任务。")
        redispatch = [item for item in list(aggregation.get("redispatch_candidates") or []) if isinstance(item, dict)]
        lines.extend(["", "## 二次调度建议", ""])
        if redispatch:
            for item in redispatch:
                steps = "; ".join(_clean_list(item.get("recommended_next_steps"), limit=10))
                lines.append(f"- {_clean_text(item.get('title'))}: {steps}")
        else:
            lines.append("- 暂无必须二次调度的子任务。")
        return "\n".join(lines).strip() + "\n"

    def _build_final_report(
        self,
        job: Dict[str, Any],
        aggregation: Dict[str, Any],
    ) -> Dict[str, Any]:
        status_counts = aggregation.get("status_counts") if isinstance(aggregation.get("status_counts"), dict) else {}
        blocked_count = int(status_counts.get("blocked") or 0)
        failed_count = int(status_counts.get("failed") or 0)
        validation_gaps = _clean_list(aggregation.get("validation_gaps"), limit=200)
        blockers = [item for item in list(aggregation.get("blockers") or []) if isinstance(item, dict)]
        conflicts = [item for item in list(aggregation.get("conflicts") or []) if isinstance(item, dict)]
        if failed_count:
            overall_status = "not_ready"
        elif blocked_count or validation_gaps or conflicts:
            overall_status = "demo_with_gaps"
        else:
            overall_status = "demo_ready"
        next_tasks = _clean_list(
            [
                _clean_text(item.get("title") or item.get("reason"))
                for item in list(aggregation.get("redispatch_candidates") or [])
                if isinstance(item, dict)
            ],
            limit=100,
        )
        gap_count = len(validation_gaps) + len(blockers) + len(conflicts)
        return {
            "generated_at": _now_iso(),
            "overall_status": overall_status,
            "execution_summary": aggregation.get("summary"),
            "demo_readiness": "不建议演示" if failed_count else ("有条件演示" if gap_count else "可演示"),
            "completed_count": int(status_counts.get("completed") or 0),
            "blocked_count": blocked_count,
            "failed_count": failed_count,
            "gap_count": gap_count,
            "validation_gap_count": len(validation_gaps),
            "next_tasks": next_tasks,
        }

    def _render_final_report_markdown(self, job: Dict[str, Any], final_report: Dict[str, Any]) -> str:
        aggregation = job.get("result_aggregation") if isinstance(job.get("result_aggregation"), dict) else {}
        blockers = [item for item in list(aggregation.get("blockers") or []) if isinstance(item, dict)]
        conflicts = [item for item in list(aggregation.get("conflicts") or []) if isinstance(item, dict)]
        validation_gaps = _clean_list(aggregation.get("validation_gaps"), limit=120)
        lines = [
            "# 最终报告",
            "",
            "## 项目",
            "",
            f"- 标题：{job.get('title') or ''}",
            f"- 目标：{job.get('goal') or ''}",
            f"- 总体状态：{final_report.get('overall_status') or ''}",
            f"- Demo 状态：{final_report.get('demo_readiness') or ''}",
            "",
            "## 执行结论",
            "",
            f"- {final_report.get('execution_summary') or aggregation.get('summary') or ''}",
            f"- 已完成：{final_report.get('completed_count')}",
            f"- 阻塞：{final_report.get('blocked_count')}",
            f"- 失败：{final_report.get('failed_count')}",
            "",
            "## 风险与缺口",
            "",
            f"- 缺口总数：{final_report.get('gap_count')}",
            f"- 验证缺口数：{final_report.get('validation_gap_count')}",
            "",
            "## 产物",
            "",
            f"- {SUMMARY_OUTPUTS['aggregation']}",
            f"- {SUMMARY_OUTPUTS['final']}",
        ]
        if blockers:
            lines.extend(["", "### 阻塞与失败", ""])
            for item in blockers:
                reason = "; ".join(_clean_list(item.get("blockers"), limit=10))
                lines.append(f"- {_clean_text(item.get('title'))} [{_clean_text(item.get('status'))}]: {reason}")
        if conflicts:
            lines.extend(["", "### 文件冲突", ""])
            for item in conflicts:
                lines.append(f"- {_clean_text(item.get('path'))}: {', '.join(_clean_list(item.get('subtasks'), limit=20))}")
        if validation_gaps:
            lines.extend(["", "### 验证缺口", ""])
            lines.extend([f"- {item}" for item in validation_gaps])
        next_tasks = _clean_list(final_report.get("next_tasks"), limit=100)
        lines.extend(["", "## 后续任务", ""])
        lines.extend([f"- {item}" for item in next_tasks] or ["- 暂无。"])
        return "\n".join(lines).strip() + "\n"

    def _read_subtask_result_snapshots(self, job: Dict[str, Any]) -> str:
        parts: List[str] = []
        for item in list(job.get("subtasks") or []):
            if not isinstance(item, dict):
                continue
            rel = _clean_text(item.get("result_path"))
            content = ""
            if rel:
                try:
                    content = self._resolve_job_relative_path(job["job_id"], rel, must_exist=True).read_text(
                        encoding="utf-8",
                        errors="replace",
                    )
                except Exception:
                    content = ""
            if not content:
                content = json.dumps(
                    {
                        "subtask_id": item.get("subtask_id"),
                        "title": item.get("title"),
                        "status": item.get("status"),
                        "target_id": item.get("target_id"),
                        "result": item.get("result") if isinstance(item.get("result"), dict) else {},
                    },
                    ensure_ascii=False,
                    indent=2,
                    default=str,
                )
            parts.append(f"## {item.get('title') or item.get('subtask_id')}\n{content}")
        return "\n\n".join(parts)

    def _normalize_subtask(self, payload: Dict[str, Any], *, subtask_id: str) -> Dict[str, Any]:
        raw = payload if isinstance(payload, dict) else {}
        target_id = _clean_text(raw.get("target_id") or raw.get("targetId"))
        target_kind = _clean_text(raw.get("target_kind") or raw.get("targetKind"))
        provider_name = _clean_text(raw.get("provider_name") or raw.get("providerName")).lower()
        worker_id = _clean_text(raw.get("worker_id") or raw.get("workerId"))
        if target_id.startswith("local-") and not target_kind:
            target_kind = "local_provider"
            provider_name = provider_name or target_id[6:]
        elif target_id.startswith("worker:") and not target_kind:
            target_kind = "remote_worker"
            worker_id = worker_id or target_id.split(":", 1)[1]

        return {
            "job_id": _clean_text(raw.get("job_id") or raw.get("jobId")),
            "subtask_id": subtask_id,
            "title": _clean_text(raw.get("title")) or "未命名子任务",
            "objective": _clean_text(raw.get("objective") or raw.get("goal")),
            "acceptance": _clean_text(raw.get("acceptance") or raw.get("acceptance_criteria") or raw.get("acceptanceCriteria")),
            "target_id": target_id,
            "target_kind": target_kind,
            "provider_name": provider_name,
            "worker_id": worker_id,
            "status": _normalize_status(raw.get("status")),
            "created_at": _clean_text(raw.get("created_at")) or _now_iso(),
            "updated_at": _now_iso(),
            "dispatched_at": _clean_text(raw.get("dispatched_at")),
            "completed_at": _clean_text(raw.get("completed_at")),
            "result": raw.get("result") if isinstance(raw.get("result"), dict) else {},
            "result_path": _clean_text(raw.get("result_path") or raw.get("resultPath")),
            "dispatch": raw.get("dispatch") if isinstance(raw.get("dispatch"), dict) else {},
            "planning": raw.get("planning") if isinstance(raw.get("planning"), dict) else {},
        }

    def _normalize_job(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        raw = payload if isinstance(payload, dict) else {}
        job = {
            "version": int(raw.get("version") or 1),
            "job_id": _clean_text(raw.get("job_id") or raw.get("jobId")),
            "title": _clean_text(raw.get("title")) or "分布式开发任务",
            "goal": _clean_text(raw.get("goal")),
            "context_summary": _clean_text(raw.get("context_summary") or raw.get("contextSummary")),
            "plan_summary": _clean_text(raw.get("plan_summary") or raw.get("planSummary")),
            "status": _clean_text(raw.get("status")) or "draft",
            "workflow_stage": self._normalize_existing_stage(raw.get("workflow_stage") or raw.get("workflowStage")),
            "stage_artifacts": self._merge_stage_artifacts(raw.get("stage_artifacts") or raw.get("stageArtifacts")),
            "standard_skills": self._normalize_standard_skill_refs(raw.get("standard_skills") or raw.get("standardSkills")),
            "created_at": _clean_text(raw.get("created_at")) or _now_iso(),
            "updated_at": _clean_text(raw.get("updated_at")) or _now_iso(),
            "inventory_snapshot": raw.get("inventory_snapshot") if isinstance(raw.get("inventory_snapshot"), dict) else {},
            "plan_drafts": [self._normalize_existing_plan_draft(item) for item in list(raw.get("plan_drafts") or []) if isinstance(item, dict)],
            "latest_plan_draft_id": _clean_text(raw.get("latest_plan_draft_id") or raw.get("latestPlanDraftId")),
            "subtasks": [],
            "result_aggregation": raw.get("result_aggregation") if isinstance(raw.get("result_aggregation"), dict) else {},
            "review_report": raw.get("review_report") if isinstance(raw.get("review_report"), dict) else {},
            "final_report": raw.get("final_report") if isinstance(raw.get("final_report"), dict) else {},
            "events": [item for item in list(raw.get("events") or []) if isinstance(item, dict)],
        }
        for item in list(raw.get("subtasks") or []):
            if isinstance(item, dict):
                job["subtasks"].append(
                    self._normalize_subtask(
                        {**item, "job_id": job["job_id"]},
                        subtask_id=_clean_text(item.get("subtask_id")) or _make_id("ddsub"),
                    )
                )
        self._refresh_job_status(job)
        return job

    def _normalize_existing_stage(self, value: Any) -> str:
        stage = _clean_text(value).lower()
        return stage if stage in WORKFLOW_STAGES else "materials"

    def _standard_skill_refs(self) -> Dict[str, Any]:
        base = self._dev_standard_base_dir()
        project_root = Path(PROJECT_ROOT)
        return {
            "base_dir": base,
            "skills": [
                {
                    "name": "dev-process-standard",
                    "relative_path": f"{base}/dev-process-standard/SKILL.md",
                    "dispatcher_path": str((project_root / base / "dev-process-standard" / "SKILL.md").resolve()),
                },
                {
                    "name": "dev-documentation-standard",
                    "relative_path": f"{base}/dev-documentation-standard/SKILL.md",
                    "dispatcher_path": str((project_root / base / "dev-documentation-standard" / "SKILL.md").resolve()),
                },
            ],
        }

    def _normalize_standard_skill_refs(self, raw: Any) -> Dict[str, Any]:
        refs = self._standard_skill_refs()
        if not isinstance(raw, dict):
            return refs
        if _clean_text(raw.get("base_dir")):
            refs["base_dir"] = _clean_text(raw.get("base_dir"))
        raw_skills = raw.get("skills")
        if isinstance(raw_skills, list) and raw_skills:
            skills = []
            for item in raw_skills:
                if not isinstance(item, dict):
                    continue
                name = _clean_text(item.get("name"))
                relative_path = _clean_text(item.get("relative_path") or item.get("relativePath"))
                dispatcher_path = _clean_text(item.get("dispatcher_path") or item.get("dispatcherPath"))
                if name and relative_path:
                    skills.append({"name": name, "relative_path": relative_path, "dispatcher_path": dispatcher_path})
            if skills:
                refs["skills"] = skills
        return refs

    def _normalize_existing_plan_draft(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        raw = payload if isinstance(payload, dict) else {}
        subtasks = []
        for index, item in enumerate(list(raw.get("subtasks") or []), start=1):
            if not isinstance(item, dict):
                continue
            subtasks.append(
                {
                    "temp_id": _clean_text(item.get("temp_id") or item.get("tempId")) or f"T{index}",
                    "title": _clean_text(item.get("title")) or f"子任务 {index}",
                    "objective": _clean_text(item.get("objective") or item.get("goal")),
                    "acceptance": _clean_text(item.get("acceptance") or item.get("acceptance_criteria") or item.get("acceptanceCriteria")),
                    "target_id": _clean_text(item.get("target_id") or item.get("targetId")),
                    "target_kind": _clean_text(item.get("target_kind") or item.get("targetKind")),
                    "provider_name": _clean_text(item.get("provider_name") or item.get("providerName")).lower(),
                    "worker_id": _clean_text(item.get("worker_id") or item.get("workerId")),
                    "depends_on": _clean_list(item.get("depends_on") or item.get("dependsOn"), limit=30),
                    "scope": _clean_list(item.get("scope"), limit=30),
                    "expected_outputs": _clean_list(item.get("expected_outputs") or item.get("expectedOutputs"), limit=30),
                    "validation": _clean_list(item.get("validation"), limit=30),
                    "parallel_group": _clean_text(item.get("parallel_group") or item.get("parallelGroup")),
                    "risk": _clean_text(item.get("risk")),
                }
            )
        return {
            "draft_id": _clean_text(raw.get("draft_id") or raw.get("draftId")) or _make_id("ddplan"),
            "created_at": _clean_text(raw.get("created_at") or raw.get("createdAt")) or _now_iso(),
            "source_provider": _clean_text(raw.get("source_provider") or raw.get("sourceProvider")),
            "status": _clean_text(raw.get("status")) or ("ready" if subtasks else "blocked"),
            "summary": _clean_text(raw.get("summary")),
            "assumptions": _clean_list(raw.get("assumptions"), limit=30),
            "subtasks": subtasks,
            "risks": _clean_list(raw.get("risks"), limit=30),
            "validation_plan": _clean_list(raw.get("validation_plan") or raw.get("validationPlan"), limit=30),
            "inventory_snapshot": raw.get("inventory_snapshot") if isinstance(raw.get("inventory_snapshot"), dict) else {},
            "raw_result": raw.get("raw_result") if isinstance(raw.get("raw_result"), dict) else {},
            "applied_at": _clean_text(raw.get("applied_at") or raw.get("appliedAt")),
            "applied_subtask_ids": _clean_list(raw.get("applied_subtask_ids") or raw.get("appliedSubtaskIds"), limit=200),
        }

    def _job_summary(self, job: Dict[str, Any]) -> Dict[str, Any]:
        normalized = self._normalize_job(job)
        subtasks = normalized.get("subtasks") or []
        return {
            "job_id": normalized["job_id"],
            "title": normalized["title"],
            "goal": normalized["goal"],
            "status": normalized["status"],
            "created_at": normalized["created_at"],
            "updated_at": normalized["updated_at"],
            "subtask_count": len(subtasks),
            "completed_count": len([item for item in subtasks if item.get("status") == "completed"]),
            "blocked_count": len([item for item in subtasks if item.get("status") in {"blocked", "failed"}]),
        }

    def _compact_inventory(self, inventory: Dict[str, Any]) -> Dict[str, Any]:
        hosts = []
        for host in list(inventory.get("hosts") or []):
            if not isinstance(host, dict):
                continue
            hosts.append(
                {
                    "host_id": host.get("host_id"),
                    "host_kind": host.get("host_kind"),
                    "name": host.get("name"),
                    "enabled": host.get("enabled"),
                    "summary": host.get("summary"),
                    "agents": [
                        {
                            "target_id": agent.get("target_id"),
                            "target_kind": agent.get("target_kind"),
                            "name": agent.get("name"),
                            "provider_name": agent.get("provider_name"),
                            "status": agent.get("status"),
                            "available": agent.get("available"),
                            "skill_count": agent.get("skill_count") or 0,
                            "skill_summary": agent.get("skill_summary") or "",
                            "skills": _compact_skill_profiles(agent.get("skills"), limit=5),
                        }
                        for agent in list(host.get("agents") or [])
                        if isinstance(agent, dict)
                    ],
                }
            )
        return {
            "collected_at": inventory.get("collected_at") or _now_iso(),
            "hosts": hosts,
            "target_count": len(list(inventory.get("targets") or [])),
        }

    def _refresh_job_status(self, job: Dict[str, Any]) -> None:
        subtasks = [item for item in list(job.get("subtasks") or []) if isinstance(item, dict)]
        if not subtasks:
            job["status"] = "planned" if _clean_text(job.get("plan_summary")) else "draft"
            return
        statuses = {_clean_text(item.get("status")) for item in subtasks}
        if statuses and statuses.issubset({"completed"}):
            job["status"] = "completed"
        elif statuses.intersection({"blocked", "failed"}):
            job["status"] = "blocked"
        elif statuses.intersection({"dispatching"}):
            job["status"] = "dispatching"
        else:
            job["status"] = "planned"

    def _touch(self, job: Dict[str, Any], event_type: str, message: str) -> None:
        now = _now_iso()
        job["updated_at"] = now
        events = job.get("events")
        if not isinstance(events, list):
            events = []
            job["events"] = events
        events.append({"time": now, "type": event_type, "message": message})
        if len(events) > 100:
            del events[:-100]

    def _find_subtask(self, job: Dict[str, Any], subtask_id: str) -> Dict[str, Any] | None:
        wanted = _clean_text(subtask_id)
        for item in list(job.get("subtasks") or []):
            if isinstance(item, dict) and _clean_text(item.get("subtask_id")) == wanted:
                return item
        return None

    def _find_plan_draft(self, job: Dict[str, Any], draft_id: str) -> Dict[str, Any] | None:
        wanted = _clean_text(draft_id)
        for item in list(job.get("plan_drafts") or []):
            if isinstance(item, dict) and _clean_text(item.get("draft_id")) == wanted:
                return item
        return None

    def _job_dir(self, job_id: str) -> Path:
        safe = "".join(ch for ch in _clean_text(job_id) if ch.isalnum() or ch in {"-", "_"})
        return (self.jobs_root / safe).resolve()

    def _job_path(self, job_id: str) -> Path:
        return self._job_dir(job_id) / "job.json"

    def _ensure_job_workspace(self, job_id: str) -> None:
        job_dir = self._job_dir(job_id)
        for rel in ("materials", "outputs", "tasks"):
            (job_dir / rel).mkdir(parents=True, exist_ok=True)

    def _resolve_job_relative_path(self, job_id: str, rel_path: str, *, must_exist: bool) -> Path:
        job_dir = self._job_dir(job_id)
        self._ensure_job_workspace(job_id)
        raw = _clean_text(rel_path).replace("\\", "/").lstrip("/")
        target = (job_dir / (raw or ".")).resolve()
        if not _is_relative_to(target, job_dir):
            raise ValueError("path escapes job directory")
        if must_exist and not target.exists():
            raise ValueError("path not found")
        return target

    def _relative_to_job(self, job_id: str, path: Path) -> str:
        job_dir = self._job_dir(job_id)
        try:
            return path.resolve().relative_to(job_dir).as_posix()
        except Exception:
            return ""

    def _list_job_files(self, job_id: str) -> List[Dict[str, Any]]:
        job_dir = self._job_dir(job_id)
        self._ensure_job_workspace(job_id)
        files: List[Dict[str, Any]] = []
        for path in sorted(job_dir.rglob("*")):
            if path == job_dir:
                continue
            rel = self._relative_to_job(job_id, path)
            if not rel:
                continue
            files.append(
                {
                    "path": rel,
                    "name": path.name,
                    "kind": "directory" if path.is_dir() else "file",
                    "size": path.stat().st_size if path.is_file() else 0,
                    "updated_at": datetime.fromtimestamp(path.stat().st_mtime).astimezone().replace(microsecond=0).isoformat(),
                }
            )
            if len(files) >= 500:
                break
        return files

    def _save_job(self, job: Dict[str, Any]) -> None:
        normalized = self._normalize_job(job)
        if not normalized["job_id"]:
            raise ValueError("job_id is required")
        job_dir = self._job_dir(normalized["job_id"])
        self._ensure_job_workspace(normalized["job_id"])
        self._job_path(normalized["job_id"]).write_text(
            json.dumps(normalized, ensure_ascii=False, indent=2, default=str),
            encoding="utf-8",
        )


distributed_dev_service = DistributedDevService()
