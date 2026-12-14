from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

from server.app.core_tool.core.task_io import (
    BlockArtifact,
    TaskArtifacts,
    TaskLineage,
    TaskNextContext,
    TaskOut,
    ensure_task_in,
    extract_confirmed_task_package,
    normalize_confirmed_task_package,
    record_task_out,
    task_out_to_response,
)

from .config import DelegateAgentConfigStore, schedulable_provider_configs
from .audit import run_audit
from .consultation import run_bidding, run_consultation
from .cli_events import cli_run_event_store
from .run_controller import cli_run_controller
from .result_capsule import attach_result_capsule
from .external import enabled_provider_names, run_local_external
from .local_selection import resolve_local_provider_order
from . import package_matcher
from .agent_threads import (
    MAX_CONCURRENT_CLI_PER_PROVIDER,
    CliProviderConcurrencyLimitError,
    conversation_agent_store,
    normalize_agent_slot,
)
from .local_provider_session import resolve_provider_session_strategy
from .native_session import provider_session_creation_guard, read_self_reported_session
from .providers import LOCAL_CLI_PROVIDERS, normalize_provider_id
from .schedule import (
    TOOLKIT_TARGET,
    normalize_requested_target,
    resolve_executor,
    toolkit_broad_scan_request,
    toolkit_cannot_deliver,
)
from .task_packages import PackageBusyError, stable_task_package_store
from .toolkit_runner import build_toolkit_runtime_context, run_toolkit_executor
from .token_usage import token_usage_manager
from server.app.core_tool.core.global_params import (
    CHACO_DATA_PATH,
    DATA_PATH,
    PROJECT_ROOT,
)
from server.app.core_tool.core.workspace_layout import (
    bind_providers_to_workspace,
    ensure_runtime_workspace,
    ensure_supervisor_materials_dir,
    ensure_supervisor_workspace,
    ensure_workspace,
    same_workspace,
)


#: A queued turn waits for the package FIFO to reach it.  This is deliberately
#: long: the supervisor answer is only produced once the work actually ran.
#: An unanswered question.json falls back to its default after this long.
QUESTION_DEFAULT_TIMEOUT_SECONDS = float(
    str(os.getenv("CHACO_QUESTION_TIMEOUT_SECONDS") or "1800").strip() or 1800
)

QUEUE_DRAIN_TIMEOUT_SECONDS = float(
    str(os.getenv("DELEGATE_QUEUE_DRAIN_TIMEOUT_SECONDS") or "1800").strip() or 1800
)


class ConversationWorkspaceRequired(RuntimeError):
    """Raised when a conversation has no CLI workspace chosen yet."""

    def __init__(self, conversation_id: str = "") -> None:
        self.conversation_id = str(conversation_id or "")
        super().__init__("conversation workspace is not set")


class DelegateAgentService:
    def __init__(self) -> None:
        self.config_store = DelegateAgentConfigStore()
        self._queue_lock = threading.RLock()
        self._queue_workers: set[str] = set()
        self._queue_recovery_started = False

    @staticmethod
    def _resolve_material_source_path(raw_path: Any, *, workspace: Path | None = None) -> Path | None:
        """Resolve a supervisor material reference to a real local file.

        File-library results use paths relative to ``data/chaco`` (for
        example ``library/report.md``), while project inputs may be relative
        to the repository.  The scheduler owns this boundary and resolves it
        before opening the task package; external CLIs never receive an
        ambiguous warehouse-relative path.
        """
        value = str(raw_path or "").strip()
        if not value:
            return None
        from server.app.core_tool.core.supervisor_library import is_library_reference, resolve_library_file

        if is_library_reference(value):
            try:
                return resolve_library_file(value, workspace)
            except (OSError, ValueError, RuntimeError):
                return None
        source = Path(value).expanduser()
        if source.is_absolute():
            try:
                resolved = source.resolve()
            except (OSError, RuntimeError, ValueError):
                return None
            return resolved if resolved.is_file() else None

        normalized = value.replace("\\", "/").lstrip("./")
        if normalized.startswith("current_work/"):
            normalized = "temp/" + normalized[len("current_work/") :]
        first = normalized.split("/", 1)[0].lower()
        candidates: List[Path] = []
        if normalized.startswith("materials/"):
            candidates.append(ensure_supervisor_materials_dir() / normalized[len("materials/") :])
        if first in {"library", "notes", "source_hub", "weekly_reports", "temp"}:
            candidates.append(Path(CHACO_DATA_PATH) / normalized)
        if workspace is not None:
            try:
                candidate = (workspace / value).resolve()
                if candidate.is_relative_to(workspace.resolve()):
                    candidates.append(candidate)
            except (OSError, ValueError, RuntimeError):
                pass
        candidates.extend(
            [
                Path(PROJECT_ROOT) / normalized,
                Path(DATA_PATH) / normalized,
                Path(CHACO_DATA_PATH) / normalized,
            ]
        )
        seen: set[str] = set()
        for candidate in candidates:
            try:
                resolved = candidate.resolve()
            except (OSError, RuntimeError, ValueError):
                continue
            key = str(resolved).casefold()
            if key in seen:
                continue
            seen.add(key)
            if resolved.is_file():
                return resolved
        return None

    def run_sync(
        self,
        *,
        task: str,
        task_input: Dict[str, Any] | Any,
        request: Dict[str, Any] | None = None,
        context: Dict[str, Any] | None = None,
        data_manager: Any = None,
    ) -> Dict[str, Any]:
        request_payload = dict(request or {})
        runtime_context = dict(context or {})
        operation = str(request_payload.get("operation") or "execute").strip().lower()
        if operation not in {"execute", "consult", "audit"}:
            return {
                "success": False,
                "message": f"Unsupported delegate_agent operation: {operation}",
                "steps": [],
                "source": "delegate_agent",
                "result": {"allowed_operations": ["execute", "consult", "audit"]},
            }
        request_payload["operation"] = operation
        if operation == "consult":
            packet = ensure_task_in(task_input, route="delegate_agent", query=task)
            confirmed_package = extract_confirmed_task_package(packet) or {}
            context_guardrails: List[str] = []
            for raw_item in list(getattr(packet.context, "items", []) or []):
                item = raw_item.to_dict() if hasattr(raw_item, "to_dict") else dict(raw_item or {}) if isinstance(raw_item, dict) else {}
                if str(item.get("kind") or "") == "scoped_context_guardrails":
                    context_guardrails.extend(
                        line.strip()
                        for line in str(item.get("content") or "").splitlines()
                        if line.strip()
                    )
            if not confirmed_package:
                raw_package = request_payload.get("confirmed_task_package")
                if isinstance(raw_package, dict):
                    confirmed_package = dict(raw_package)
            if not confirmed_package:
                raw_package = runtime_context.get("confirmed_task_package")
                if isinstance(raw_package, dict):
                    confirmed_package = dict(raw_package)
            config = self.config_store.load()
            providers = schedulable_provider_configs(config)
            requested_consultant = normalize_provider_id(request_payload.get("agent") or "")
            requested_mode = str(request_payload.get("consult_kind") or "plan").strip().lower()
            capability_mode = requested_mode == "capability"
            if requested_consultant:
                runtime_context["consultant_provider"] = requested_consultant
                # Explicit consultant = one second opinion over the whole roster.
                runner = run_consultation
                consult_kind = "capability" if capability_mode else "advice"
            else:
                # No consultant named: let several enabled CLIs answer for
                # themselves when there is a real choice; otherwise one advisor.
                runner = run_bidding if len(providers) > 1 else run_consultation
                consult_kind = "capability" if capability_mode else "bid"
            consult_request = {
                **request_payload,
                "operation": "consult",
                "consult_kind": consult_kind,
            }
            if runner is run_bidding:
                return run_bidding(
                    task=str(task or packet.query or "").strip(),
                    request=consult_request,
                    context=runtime_context,
                    providers=providers,
                    confirmed_task_package=confirmed_package,
                    current_context_guardrails=context_guardrails,
                    consult_kind=consult_kind,
                )
            return run_consultation(
                task=str(task or packet.query or "").strip(),
                request=consult_request,
                context=runtime_context,
                providers=providers,
                confirmed_task_package=confirmed_package,
                current_context_guardrails=context_guardrails,
            )

        if operation == "audit":
            packet = ensure_task_in(task_input, route="delegate_agent", query=task)
            config = self.config_store.load()
            providers = config.get("providers") if isinstance(config.get("providers"), dict) else {}
            policy = config.get("policy") if isinstance(config.get("policy"), dict) else {}
            runtime_context.setdefault(
                "auditor_provider",
                str(policy.get("auditProvider") or "codex").strip().lower(),
            )
            return run_audit(
                task=str(task or packet.query or "").strip(),
                request=request_payload,
                context=runtime_context,
                providers=providers,
                audit_target=request_payload.get("audit_target") if isinstance(request_payload.get("audit_target"), dict) else {},
            )

        # Supervisor-facing keys stop here.  Executor choice, provider order,
        # retries and session reuse belong exclusively to this middle layer.
        scheduler_request: Dict[str, Any] = {
            "operation": "execute",
            "mode": "local_external",
            "target": "auto",
            "reason": "scheduler_dispatch",
        }
        if str(request_payload.get("agent") or "").strip():
            scheduler_request["agent"] = str(request_payload.get("agent") or "").strip()
        if str(request_payload.get("package_id") or "").strip():
            scheduler_request["package_id"] = str(request_payload.get("package_id")).strip()
        elif isinstance(request_payload.get("package"), dict):
            scheduler_request["package"] = dict(request_payload.get("package") or {})
        return self._run_or_enqueue_sync(
            task=task,
            task_input=task_input,
            request=scheduler_request,
            context=runtime_context,
            data_manager=data_manager,
        )

    @staticmethod
    def _queue_task_input(task_input: Any) -> Dict[str, Any]:
        if hasattr(task_input, "to_dict"):
            value = task_input.to_dict()
        elif isinstance(task_input, dict):
            value = dict(task_input)
        else:
            value = {"query": str(getattr(task_input, "query", "") or "")}
        # Queue payloads are persisted; normalize custom values while retaining
        # the structured TaskIn fields used by ensure_task_in.
        return json.loads(json.dumps(value, ensure_ascii=False, default=str))

    def _run_or_enqueue_sync(
        self,
        *,
        task: str,
        task_input: Dict[str, Any] | Any,
        request: Dict[str, Any] | None = None,
        context: Dict[str, Any] | None = None,
        data_manager: Any = None,
    ) -> Dict[str, Any]:
        request_payload = dict(request or {})
        runtime_context = dict(context or {})
        self._ensure_queue_recovery_started()
        package_id = str(request_payload.get("package_id") or runtime_context.get("package_id") or "").strip()
        packet = ensure_task_in(task_input, route="delegate_agent", query=task)
        conversation_id = self._resolve_conversation_id(packet, runtime_context, request_payload)
        conversation_workspace = str(
            conversation_agent_store.ensure_conversation_workspace(conversation_id).get(
                "workspace_dir"
            )
            or ""
        )
        workspace_dir = ensure_workspace(
            conversation_workspace
            or str(runtime_context.get("collaboration_workspace") or runtime_context.get("work_dir") or "").strip()
            or str(ensure_runtime_workspace("unassigned"))
        )
        completed_normally = False
        try:
            result = self._run_single_sync(
                task=task,
                task_input=task_input,
                request=request_payload,
                context=runtime_context,
                data_manager=data_manager,
            )
            completed_normally = True
            return result
        except ConversationWorkspaceRequired:
            return {
                "success": False,
                "message": (
                    "这个会话还没有设置 CLI 工作区。请先在前端为当前会话选择一个工作目录"
                    "（和普通 agent 会话一样选文件夹），再派活。"
                ),
                "source": "delegate_agent.workspace",
                "result": {
                    "status": "workspace_required",
                    "conversation_id": conversation_id,
                },
            }
        except PackageBusyError:
            if not package_id:
                raise
            receipt = stable_task_package_store.enqueue_request(
                workspace_dir=workspace_dir,
                package_id=package_id,
                conversation_id=conversation_id,
                payload={
                    "task": str(task or ""),
                    "task_input": self._queue_task_input(task_input),
                    "request": request_payload,
                    "context": runtime_context,
                },
            )
            self._ensure_queue_recovery_started()
            # The caller waits for its own turn instead of being told "queued":
            # a package is advanced in FIFO order and the supervisor answers only
            # once this turn has actually run.  The TUI shows the CLI transcript
            # while we wait, so a long wait is visible rather than a hang.
            return self._drain_queued_request(
                workspace_dir=str(workspace_dir),
                package_id=package_id,
                queue_id=str(receipt.get("queue_id") or ""),
                receipt=receipt,
            )
        finally:
            if completed_normally and package_id:
                self._start_package_queue_worker(
                    workspace_dir=str(workspace_dir),
                    package_id=package_id,
                )

    def _start_package_queue_worker(self, *, workspace_dir: str, package_id: str) -> None:
        key = f"{Path(workspace_dir).resolve()}::{package_id}"
        with self._queue_lock:
            if key in self._queue_workers:
                return
            self._queue_workers.add(key)

        def _drain() -> None:
            try:
                idle_checks = 0
                while True:
                    claim = stable_task_package_store.claim_next_queued_request(
                        workspace_dir=workspace_dir,
                        package_id=package_id,
                    )
                    if not claim:
                        metadata = stable_task_package_store.load_package(workspace_dir, package_id)
                        queue_depth = int(metadata.get("queue_depth") or 0) if metadata else 0
                        active = str(metadata.get("active_turn_id") or "").strip() if metadata else ""
                        if queue_depth and active:
                            time.sleep(0.5)
                            continue
                        idle_checks += 1
                        if idle_checks < 2 and queue_depth:
                            time.sleep(0.2)
                            continue
                        return
                    idle_checks = 0
                    queue_id = str(claim.get("queue_id") or "")
                    payload = claim.get("payload") if isinstance(claim.get("payload"), dict) else {}
                    queued_request = dict(payload.get("request") or {})
                    queued_request["package_id"] = package_id
                    queued_request["_queue_id"] = queue_id
                    try:
                        outcome = self._run_single_sync(
                            task=str(payload.get("task") or ""),
                            task_input=dict(payload.get("task_input") or {}),
                            request=queued_request,
                            context=dict(payload.get("context") or {}),
                            data_manager=None,
                        )
                    except Exception as exc:
                        stable_task_package_store.mark_queued_request(
                            workspace_dir=workspace_dir,
                            package_id=package_id,
                            queue_id=queue_id,
                            status="failed",
                            message=str(exc),
                            notify=True,
                        )
                    else:
                        stable_task_package_store.mark_queued_request(
                            workspace_dir=workspace_dir,
                            package_id=package_id,
                            queue_id=queue_id,
                            status="completed",
                            message=str((outcome or {}).get("message") or "").strip(),
                            # Nobody is waiting: leave a one-shot notice for the
                            # next supervisor turn instead of completing silently.
                            notify=True,
                        )
            finally:
                with self._queue_lock:
                    self._queue_workers.discard(key)

        threading.Thread(
            target=_drain,
            name=f"chaco-package-queue-{package_id[-12:]}",
            daemon=True,
        ).start()

    def _queued_request_row(
        self,
        workspace_dir: str,
        package_id: str,
        queue_id: str,
    ) -> Dict[str, Any]:
        metadata = stable_task_package_store.load_package(workspace_dir, package_id) or {}
        for item in metadata.get("queue") or []:
            if not isinstance(item, dict):
                continue
            if str(item.get("queue_id") or "").strip() == str(queue_id or "").strip():
                return dict(item)
        return {}

    def _drain_queued_request(
        self,
        *,
        workspace_dir: str,
        package_id: str,
        queue_id: str,
        receipt: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Advance the package FIFO until this request has actually run."""
        deadline = time.monotonic() + QUEUE_DRAIN_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            claim = stable_task_package_store.claim_next_queued_request(
                workspace_dir=workspace_dir,
                package_id=package_id,
            )
            if not claim:
                row = self._queued_request_row(workspace_dir, package_id, queue_id)
                status = str(row.get("status") or "").strip().lower()
                if status in {"completed", "failed", "cancelled"}:
                    break
                time.sleep(0.2)
                continue
            claimed_id = str(claim.get("queue_id") or "").strip()
            payload = claim.get("payload") if isinstance(claim.get("payload"), dict) else {}
            queued_request = dict(payload.get("request") or {})
            queued_request["package_id"] = package_id
            queued_request["_queue_id"] = claimed_id
            try:
                outcome = self._run_single_sync(
                    task=str(payload.get("task") or ""),
                    task_input=dict(payload.get("task_input") or {}),
                    request=queued_request,
                    context=dict(payload.get("context") or {}),
                    data_manager=None,
                )
            except Exception as exc:
                stable_task_package_store.mark_queued_request(
                    workspace_dir=workspace_dir,
                    package_id=package_id,
                    queue_id=claimed_id,
                    status="failed",
                    message=str(exc),
                )
                if claimed_id == queue_id:
                    return {
                        "success": False,
                        "message": f"任务包队列执行失败：{exc}",
                        "source": "delegate_agent.queue",
                        "package_id": package_id,
                        "result": {"status": "failed", "queue_id": queue_id, "error": str(exc)},
                    }
                continue
            summary = str((outcome or {}).get("message") or "").strip()
            stable_task_package_store.mark_queued_request(
                workspace_dir=workspace_dir,
                package_id=package_id,
                queue_id=claimed_id,
                status="completed",
                message=summary,
            )
            if claimed_id == queue_id:
                response = dict(outcome) if isinstance(outcome, dict) else {"success": True, "message": summary}
                nested = response.get("result") if isinstance(response.get("result"), dict) else {}
                response["result"] = {**nested, "queue_id": queue_id, "queue_wait_seconds": 0}
                return response

        row = self._queued_request_row(workspace_dir, package_id, queue_id)
        status = str(row.get("status") or "").strip().lower()
        if status == "completed":
            # Another drainer (background worker) ran our request while we waited.
            message = str(row.get("message") or "").strip() or "任务包队列已执行完成。"
            return {
                "success": True,
                "message": message,
                "source": "delegate_agent.queue",
                "package_id": package_id,
                "result": {"status": "completed", "queue_id": queue_id, "drained_by": "worker"},
            }
        if status == "failed":
            message = str(row.get("message") or "").strip() or "任务包队列执行失败。"
            return {
                "success": False,
                "message": message,
                "source": "delegate_agent.queue",
                "package_id": package_id,
                "result": {"status": "failed", "queue_id": queue_id},
            }
        if status == "cancelled":
            return {
                "success": False,
                "message": "排队中的任务已随任务包一起取消。",
                "source": "delegate_agent.queue",
                "package_id": package_id,
                "result": {"status": "cancelled", "queue_id": queue_id},
            }
        # Timed out (or another drainer owns it): hand the work to the background
        # worker so it still completes, and report the queue state honestly.
        self._start_package_queue_worker(workspace_dir=workspace_dir, package_id=package_id)
        return {
            "success": True,
            "message": (
                f"已加入任务包队列：{package_id}，当前排队位置 {receipt.get('position')}。"
                f"等待 {int(QUEUE_DRAIN_TIMEOUT_SECONDS)} 秒仍未完成，会在后台继续执行。"
            ),
            "source": "delegate_agent.queue",
            "steps": [{"tool": "delegate_agent", "status": "queued"}],
            "package_id": package_id,
            "result": {"status": "queued", **receipt},
        }

    def resume_pending_queues(self) -> int:
        """Start a worker for every package whose queue survived a restart.

        Called from the app startup hook; safe to call repeatedly (each package
        worker is de-duplicated by ``_queue_workers``).  Returns the number of
        packages that had pending work.
        """
        try:
            workspaces: set[Path] = set()
            # Every conversation with a chosen CLI workspace owns its packages
            # under <workspace>/_tasks.
            try:
                for conversation_dir in conversation_agent_store.root.iterdir():
                    if not conversation_dir.is_dir():
                        continue
                    settings = conversation_agent_store.get_conversation_settings(
                        conversation_dir.name
                    )
                    workspace_text = str(settings.get("workspace_dir") or "").strip()
                    if workspace_text:
                        workspaces.add(Path(workspace_text).expanduser().resolve())
            except Exception:
                pass
            # Legacy packages created before the workspace move.
            workspaces.add(ensure_supervisor_workspace())

            resumed = 0
            for workspace in workspaces:
                tasks_root = workspace / "_tasks"
                if not tasks_root.is_dir():
                    continue
                for package_dir in tasks_root.iterdir():
                    if not package_dir.is_dir() or package_dir.name.startswith("."):
                        continue
                    metadata = stable_task_package_store.load_package(workspace, package_dir.name)
                    if not metadata:
                        continue
                    if str(metadata.get("lifecycle_status") or "active") != "active":
                        continue
                    if int(metadata.get("queue_depth") or 0) <= 0:
                        continue
                    self._start_package_queue_worker(
                        workspace_dir=str(workspace),
                        package_id=package_dir.name,
                    )
                    resumed += 1
            return resumed
        except Exception:
            return 0

    def _question_workspaces(self) -> set[Path]:
        workspaces: set[Path] = set()
        try:
            for conversation_dir in conversation_agent_store.root.iterdir():
                if not conversation_dir.is_dir():
                    continue
                settings = conversation_agent_store.get_conversation_settings(
                    conversation_dir.name
                )
                workspace_text = str(settings.get("workspace_dir") or "").strip()
                if workspace_text:
                    workspaces.add(Path(workspace_text).expanduser().resolve())
        except Exception:
            pass
        workspaces.add(ensure_supervisor_workspace())
        return workspaces

    def resume_expired_questions(self, *, limit: int = 5) -> int:
        """Continue packages whose question waited past the timeout, using the default.

        The supervisor normally answers first; this is the fallback for a
        question nobody picked up, so a package never parks forever.
        """
        resumed = 0
        now = time.time()
        for workspace in self._question_workspaces():
            tasks_root = workspace / "_tasks"
            if not tasks_root.is_dir():
                continue
            for package_dir in tasks_root.iterdir():
                if resumed >= limit:
                    return resumed
                if not package_dir.is_dir() or package_dir.name.startswith("."):
                    continue
                question_path = package_dir / "question.json"
                if not question_path.is_file():
                    continue
                try:
                    if now - question_path.stat().st_mtime < QUESTION_DEFAULT_TIMEOUT_SECONDS:
                        continue
                except OSError:
                    continue
                question = stable_task_package_store.read_package_question(
                    str(workspace), package_dir.name
                )
                if not question:
                    continue
                metadata = stable_task_package_store.load_package(str(workspace), package_dir.name)
                conversation_id = str((metadata or {}).get("conversation_id") or "").strip()
                if not conversation_id:
                    continue
                if str((metadata or {}).get("runtime_status") or "").strip().lower() in {"running", "starting", "queued"}:
                    continue
                decision = str(question.get("default") or "").strip() or "按你建议的默认方案继续"
                task_text = (
                    f"回答你上一轮的问题「{str(question.get('question') or '').strip()[:200]}」：{decision}"
                )
                try:
                    self.run_sync(
                        task=task_text,
                        task_input={},
                        request={"operation": "execute", "package_id": package_dir.name},
                        context={"conversation_id": conversation_id},
                        data_manager=None,
                    )
                    resumed += 1
                except Exception:
                    continue
        return resumed

    def start_question_watchdog(self) -> None:
        """One daemon that applies defaults to abandoned questions."""
        with self._queue_lock:
            if getattr(self, "_question_watchdog_started", False):
                return
            self._question_watchdog_started = True

        def _loop() -> None:
            while True:
                try:
                    self.resume_expired_questions()
                except Exception:
                    pass
                time.sleep(120)

        threading.Thread(target=_loop, name="chaco-question-watchdog", daemon=True).start()

    def _ensure_queue_recovery_started(self) -> None:
        """Fallback resume for callers that never went through app startup."""
        with self._queue_lock:
            if self._queue_recovery_started:
                return
            self._queue_recovery_started = True

        def _scan() -> None:
            self.resume_pending_queues()

        threading.Thread(target=_scan, name="chaco-queue-recovery", daemon=True).start()

    def run_cli_subtask_sync(
        self,
        *,
        objective: str,
        acceptance: str,
        delegation_reason: str,
        provider: str = "auto",
        expected_read_paths: List[str] | None = None,
        expected_write_paths: List[str] | None = None,
        package_id: str = "",
        parent_context: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        """Run one non-recursive CLI sub-task for a collaboration steward."""
        objective = str(objective or "").strip()
        acceptance = str(acceptance or "").strip()
        delegation_reason = str(delegation_reason or "").strip()
        if not objective or not acceptance or not delegation_reason:
            return {"success": False, "message": "objective, acceptance and delegation_reason are required"}

        cfg = self.config_store.load()
        providers = schedulable_provider_configs(cfg)
        requested_provider = normalize_provider_id(provider or "auto") or "auto"
        parent = dict(parent_context or {})
        allowed_providers = [
            normalize_provider_id(item)
            for item in (parent.get("collaboration_allowed_providers") or [])
            if str(item or "").strip()
        ]
        if requested_provider != "auto" and allowed_providers and requested_provider not in allowed_providers:
            return {
                "success": False,
                "message": f"Provider {requested_provider} is outside this collaboration scope.",
                "result": {"allowed_providers": allowed_providers},
            }
        if requested_provider == "auto":
            try:
                from .cli_install import apply_configured_binaries, detect_cli_installs

                provider_status = apply_configured_binaries(detect_cli_installs(), providers)
            except Exception:
                provider_status = {}
            selection_text = "\n".join(
                part
                for part in (
                    objective,
                    f"Acceptance: {acceptance}" if acceptance else "",
                    f"Delegation reason: {delegation_reason}" if delegation_reason else "",
                )
                if part
            )
            order, _ = resolve_local_provider_order(
                task_text=selection_text,
                providers=providers,
                brief_items=self._load_scheduler_brief_items(),
                requested_target="auto",
                provider_status=provider_status,
            )
            if not order:
                return {"success": False, "message": "No enabled local CLI provider is available."}
            if allowed_providers:
                order = [item for item in order if item in allowed_providers]
            if not order:
                return {"success": False, "message": "No allowed local CLI provider is available."}
            requested_provider = order[0]

        conversation_id = str(parent.get("conversation_id") or parent.get("system_conversation_id") or "").strip()
        task_id = f"collab-cli-{uuid.uuid4().hex[:12]}"
        execution_objective = (
            f"You are already running as the selected `{requested_provider}` CLI agent. "
            "Complete the bounded objective directly with your own available tools. "
            "Do not launch another agent CLI from inside this task. "
            "Reply in the same language as the objective and keep the final answer human-readable; "
            "do not expose protocol JSON unless the objective explicitly requests it.\n\n"
            f"Objective:\n{objective}"
        )
        inherited_usage_path = str(
            parent.get("collaboration_context_usage_path")
            or parent.get("context_usage_path")
            or ""
        ).strip()
        if inherited_usage_path:
            execution_objective += (
                "\n\nIf you actually use inherited data-block material, merge its block ID "
                f"into consumed_block_ids in this receipt before returning: {inherited_usage_path}"
            )
        package = {
            "title": objective[:120],
            "user_goal": objective,
            "requirements": [f"Delegation reason: {delegation_reason}"],
            "deliverables": ["CLI sub-task result and any declared workspace artifacts"],
            "success_criteria": [acceptance],
            "constraints": [
                "This is a bounded sub-task. Do not create or delegate further sub-tasks.",
                "The selected CLI is already running; do not invoke any agent CLI recursively.",
            ],
            "open_questions": [],
            "materials": [
                {"path": str(path), "summary": "Supervisor data-block material"}
                for path in list(parent.get("collaboration_context_material_paths") or [])
                if str(path or "").strip()
            ]
            + (
                [{"path": inherited_usage_path, "summary": "Data-block consumption receipt"}]
                if inherited_usage_path
                else []
            ),
        }
        inherited_material_paths = [
            str(path)
            for path in list(parent.get("collaboration_context_material_paths") or [])
            if str(path or "").strip()
        ]
        runtime_context = {
            "conversation_id": conversation_id,
            "system_conversation_id": conversation_id,
            "execution_strategy": "cli_subtask",
            "collaboration_parent": True,
            "file_system_read_paths": list(
                dict.fromkeys(
                    list(expected_read_paths or [])
                    + inherited_material_paths
                    + ([inherited_usage_path] if inherited_usage_path else [])
                )
            ),
            "file_system_write_paths": list(
                dict.fromkeys(
                    list(expected_write_paths or [])
                    + ([inherited_usage_path] if inherited_usage_path else [])
                )
            ),
            "confirmed_task_package": package,
            "caller_profile": str(parent.get("caller_profile") or "collaboration_worker"),
            "work_dir": str(parent.get("collaboration_workspace") or parent.get("work_dir") or "").strip(),
        }
        task_input = {
            "task_id": task_id,
            "route": "delegate_agent",
            "query": execution_objective,
            "goal": objective,
            "runtime_context": runtime_context,
            "meta": {"conversation_id": conversation_id, "collaboration_parent": True},
        }
        try:
            return self._run_or_enqueue_sync(
                task=execution_objective,
                task_input=task_input,
                request={
                    "mode": "local_external",
                    "target": requested_provider,
                    "reason": "collaboration_cli_subtask",
                    "execution_strategy": "cli_subtask",
                    "package_id": str(package_id or "").strip(),
                },
                context=runtime_context,
                data_manager=None,
            )
        except CliProviderConcurrencyLimitError as exc:
            return {
                "success": False,
                "message": str(exc),
                "source": "delegate_agent.concurrency_limit",
                "result": {
                    "status": "provider_concurrency_limit",
                    "provider": requested_provider,
                    "max_concurrent": MAX_CONCURRENT_CLI_PER_PROVIDER,
                },
            }

    @staticmethod
    def _toolkit_direct_payload(request_payload: Dict[str, Any]) -> bool:
        """Whether a toolkit call is a one-shot file operation, not a package.

        Toolkit is a lightweight file utility.  Only a bare query (or a
        metadata-only package with no executable contract) may take the direct
        path; anything with requirements/deliverables belongs to a CLI.
        """
        if str(request_payload.get("package_id") or "").strip():
            return False
        package = request_payload.get("package")
        if not isinstance(package, dict) or not package:
            return True
        contract_keys = (
            "requirements",
            "deliverables",
            "success_criteria",
            "constraints",
            "materials",
            "functional_scope",
            "background",
            "open_questions",
        )
        for key in contract_keys:
            value = package.get(key)
            if isinstance(value, (list, tuple, set)) and any(str(item or "").strip() for item in value):
                return False
            if isinstance(value, str) and value.strip():
                return False
        return True

    def _run_toolkit_direct(
        self,
        *,
        task: str,
        task_input: Any,
        runtime_context: Dict[str, Any],
        data_manager: Any,
        selection_meta: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Run a single lightweight file operation without a package or session."""
        context = build_toolkit_runtime_context(base_context=runtime_context)
        context["work_dir"] = str(ensure_supervisor_materials_dir())
        context["file_system_read_paths"] = ["."]
        context["file_system_write_paths"] = ["."]
        context["suppress_agent_thread_log"] = True
        context["direct_toolkit"] = True
        # A single material operation plus verification, or a short sequence of
        # read / collect / rename / archive steps.  The toolkit loop still blocks
        # identical repeated calls and bounded execution, so this does not turn
        # into the old inventory loop.
        context["max_steps"] = 12
        selection_meta = dict(selection_meta or {})
        selection_meta.update(
            {
                "executor": "toolkit",
                "selected_target": "toolkit",
                "source": "toolkit_direct",
                "selection_reason": "toolkit 单次文件操作：不建任务包、不占执行会话",
            }
        )
        try:
            result = run_toolkit_executor(
                task=str(task or "").strip(),
                task_input=task_input,
                context=context,
                data_manager=data_manager,
                selection_meta=selection_meta,
            )
        except Exception as exc:
            return {
                "success": False,
                "message": f"toolkit 直接操作失败：{exc}",
                "steps": [],
                "source": "delegate_agent.toolkit_direct",
                "result": {
                    "executor": "toolkit",
                    "direct": True,
                    "package_created": False,
                    "selection_meta": selection_meta,
                },
            }
        if not isinstance(result, dict):
            result = {"success": False, "message": "toolkit 返回非对象", "steps": [], "result": {}}
        out = dict(result)
        payload = out.get("result") if isinstance(out.get("result"), dict) else {}
        payload = dict(payload)
        payload.update(
            {
                "executor": "toolkit",
                "direct": True,
                "package_created": False,
                "selection_meta": selection_meta,
            }
        )
        out["result"] = payload
        out.setdefault("source", "delegate_agent.toolkit_direct")
        return out

    def _run_single_sync(
        self,
        *,
        task: str,
        task_input: Dict[str, Any] | Any,
        request: Dict[str, Any] | None = None,
        context: Dict[str, Any] | None = None,
        data_manager: Any = None,
    ) -> Dict[str, Any]:
        packet = ensure_task_in(task_input, route="delegate_agent", query=task)
        cfg = self.config_store.load()
        request_payload = dict(request or {})
        runtime_context = dict(context or {})
        mode = str(request_payload.get("mode") or "local_external").strip().lower() or "local_external"
        configured_providers = schedulable_provider_configs(cfg)
        # The supervisor may name one agent.  It never names a session; a stale or
        # disabled name degrades to auto selection instead of failing the turn.
        requested_target, agent_note = self._resolve_requested_agent(
            request_payload,
            configured_providers,
        )
        reason = str(request_payload.get("reason") or "").strip() or "delegated_task"

        # Toolkit is a fourth scheduler option, but a direct one: no task
        # package, no executor thread/session, no package queue.  A page or
        # code-delivery package is routed to CLI selection before toolkit is
        # considered.
        request_package = (
            request_payload.get("package")
            if isinstance(request_payload.get("package"), dict)
            else {}
        )
        toolkit_direct = (
            bool(request_payload.get("toolkit_direct"))
            or self._toolkit_direct_payload(request_payload)
            or (not str(request_payload.get("package_id") or "").strip()
                and not toolkit_cannot_deliver(request_package))
        )
        if requested_target == TOOLKIT_TARGET and toolkit_broad_scan_request(str(task or "")):
            toolkit_direct = False
        if requested_target == TOOLKIT_TARGET and not toolkit_direct:
            requested_target = "auto"
            agent_note = (
                f"{agent_note}；toolkit 不接收任务包，已改由 CLI 能力选择器派单"
                if agent_note
                else "toolkit 不接收任务包，已改由 CLI 能力选择器派单"
            )
        if requested_target == TOOLKIT_TARGET and toolkit_direct:
            return self._run_toolkit_direct(
                task=str(task or packet.query or "").strip(),
                task_input=task_input,
                runtime_context=runtime_context,
                data_manager=data_manager,
                selection_meta={
                    "source": "toolkit_direct",
                    "executor": "toolkit",
                    "requested_target": requested_target,
                    "selected_target": "toolkit",
                    "selection_reason": "toolkit 单次文件操作：不建任务包、不占执行会话",
                    "resolved_order": [TOOLKIT_TARGET],
                    "scores": [],
                },
            )

        task_package = self._prepare_delegate_task_package(
            task=str(task or packet.query or "").strip(),
            task_input=packet,
            mode=mode,
            target=requested_target,
            reason=reason,
            request_payload=request_payload,
            runtime_context=runtime_context,
            data_manager=data_manager,
        )
        context_materials = [
            item
            for item in list(task_package.get("context_materials") or [])
            if isinstance(item, dict) and str(item.get("dest") or "").strip()
        ]
        context_material_paths = [str(item.get("dest")) for item in context_materials]
        if context_material_paths:
            runtime_context["context_manifest_path"] = str(
                task_package.get("context_manifest_path") or ""
            )
            runtime_context["context_material_paths"] = list(context_material_paths)
            runtime_context["context_material_block_ids"] = [
                int(item.get("block_id"))
                for item in context_materials
                if item.get("block_id") is not None
            ]
            runtime_context["context_usage_path"] = str(
                task_package.get("context_usage_path") or ""
            )

        selection_meta: Dict[str, Any] = {
            "source": "unset",
            "executor": "",
            "requested_target": requested_target or "auto",
            "agent_note": agent_note,
            "resolved_order": [],
            "selected_target": "",
            "selected_capability_id": None,
            "selection_reason": "",
            "scores": [],
        }
        if task_package.get("reference_turn_id"):
            selection_meta["reference_turn_id"] = str(task_package.get("reference_turn_id") or "")
            selection_meta["reference_match"] = dict(task_package.get("reference_meta") or {})
        bind: Dict[str, Any] = {}
        resolved_target = ""
        raw_result: Dict[str, Any] = {}

        if mode != "local_external":
            raw_result = {
                "success": False,
                "message": f"unsupported delegate mode: {mode}",
                "source": "delegate_agent",
            }
            resolved_target = requested_target or "auto"
            selection_meta["selection_reason"] = "unsupported delegate mode"
        else:
            providers = configured_providers
            providers = self._providers_with_task_package_vars(providers, task_package)
            # Confirmed package is the primary handoff contract for auto selection.
            confirmed_pkg: Dict[str, Any] = {}
            try:
                from server.app.core_tool.core.task_io import extract_confirmed_task_package

                confirmed_pkg = extract_confirmed_task_package(packet) or {}
            except Exception:
                confirmed_pkg = {}
            if not confirmed_pkg and isinstance(runtime_context, dict):
                raw_pkg = runtime_context.get("confirmed_task_package")
                if isinstance(raw_pkg, dict):
                    confirmed_pkg = dict(raw_pkg)
            if not confirmed_pkg and isinstance(request_payload, dict):
                raw_pkg = request_payload.get("confirmed_task_package")
                if isinstance(raw_pkg, dict):
                    confirmed_pkg = dict(raw_pkg)
            if not confirmed_pkg and isinstance(task_package.get("confirmed_task_package"), dict):
                confirmed_pkg = dict(task_package.get("confirmed_task_package") or {})

            task_text = " ".join(
                part
                for part in (
                    str(task or "").strip(),
                    str(getattr(packet, "query", "") or "").strip(),
                    str(getattr(packet, "goal", "") or "").strip(),
                )
                if part
            )
            allowed_provider_names = set(configured_providers)
            brief_items = []
            for item in self._load_scheduler_brief_items():
                ref = item.get("ref") if isinstance(item.get("ref"), dict) else {}
                target = normalize_provider_id(ref.get("target") or "")
                if str(item.get("kind") or "") == "toolkit_runtime" or target in allowed_provider_names:
                    brief_items.append(item)
            executor_kind, selection_meta = resolve_executor(
                task_text=task_text,
                requested_target=requested_target,
                brief_items=brief_items,
                task_package=confirmed_pkg or None,
            )
            selection_meta = dict(selection_meta or {})
            if confirmed_pkg:
                selection_meta["task_package_goal"] = str(confirmed_pkg.get("user_goal") or "")[:200]

            conversation_id = self._resolve_conversation_id(packet, runtime_context, request_payload)
            # The package is stable across scheduler calls; records are keyed
            # by the incremental turn so A -> B -> A can reuse one package.
            task_id = str(task_package.get("turn_id") or "").strip()
            if not task_id:
                task_id = str(getattr(packet, "task_id", "") or "").strip() or f"task-{datetime.now().strftime('%Y%m%d%H%M%S')}"

            if executor_kind == "toolkit":
                selection_meta["executor"] = "toolkit"
                selection_meta["selected_target"] = "toolkit"
                bind = self._open_thread_and_package(
                    conversation_id=conversation_id,
                    task_id=task_id,
                    executor="toolkit",
                    target="toolkit",
                    confirmed_pkg=confirmed_pkg,
                    disk_package=task_package,
                    selection_meta=selection_meta,
                )
                # Local toolkit path: keep the toolkit result shape as pass-through.
                toolkit_context = build_toolkit_runtime_context(
                    base_context=runtime_context,
                )
                if context_material_paths:
                    toolkit_context["context_manifest_path"] = str(
                        task_package.get("context_manifest_path") or ""
                    )
                    toolkit_context["context_material_paths"] = list(context_material_paths)
                    toolkit_context["collaboration_context_material_paths"] = list(
                        context_material_paths
                    )
                    toolkit_context["context_usage_path"] = str(
                        task_package.get("context_usage_path") or ""
                    )
                    toolkit_context["collaboration_context_usage_path"] = str(
                        task_package.get("context_usage_path") or ""
                    )
                caller_profile = str(runtime_context.get("caller_profile") or "").strip()
                caller_workspace = str(runtime_context.get("work_dir") or "").strip()
                if caller_profile == "workbench_role" and caller_workspace:
                    toolkit_context["work_dir"] = caller_workspace
                    toolkit_context["file_system_read_paths"] = list(
                        runtime_context.get("file_system_read_paths") or ["*"]
                    )
                    toolkit_context["file_system_write_paths"] = list(
                        runtime_context.get("file_system_write_paths") or ["work", "results"]
                    )
                else:
                    # Toolkit only organizes the supervisor's fixed material
                    # library. Selected files reach a CLI through the task package,
                    # which is created in that conversation's project workspace.
                    toolkit_context["work_dir"] = str(ensure_supervisor_materials_dir())
                    toolkit_context["file_system_read_paths"] = ["."]
                    toolkit_context["file_system_write_paths"] = ["."]
                # DelegateAgentService owns the fixed thread/package log.  The
                # generic toolkit integration also has an optional session-log
                # hook; suppress it here to avoid duplicate user/assistant rows.
                toolkit_context["suppress_agent_thread_log"] = True
                try:
                    cap = getattr(packet, "capability", None)
                    if cap is not None:
                        allowed = list(toolkit_context.get("allowed_tool_keys") or [])
                        if hasattr(cap, "allowed_tool_keys"):
                            packet.capability.allowed_tool_keys = allowed  # type: ignore[attr-defined]
                except Exception:
                    pass
                agent_prompt = self._agent_facing_task_prompt(
                    task=str(task or packet.query or "").strip(),
                    confirmed_pkg=confirmed_pkg,
                    disk_package=task_package,
                    task_id=task_id,
                )
                # Toolkit and external CLIs share the same durable material
                # handoff.  Keep only summaries inline; source content lives in
                # the files listed by CURRENT_TURN.md.
                packet.query = agent_prompt
                packet.context.consumption_mode = "material"
                packet.context.file_names = list(
                    dict.fromkeys(
                        list(packet.context.file_names)
                        + (
                            [str(task_package.get("context_manifest_path"))]
                            if task_package.get("context_manifest_path")
                            else []
                        )
                        + (
                            [str(task_package.get("context_usage_path"))]
                            if task_package.get("context_usage_path")
                            else []
                        )
                        + context_material_paths
                    )
                )
                for item in packet.context.items:
                    if getattr(item, "kind", "") == "data_block":
                        item.content = ""
                        item.delivery = "material"
                slot = str(bind.get("agent_slot_id") or "toolkit.local")
                toolkit_run_id = f"toolkit-{uuid.uuid4().hex}"
                conversation_agent_store.update_thread_status(conversation_id, slot, "running")
                conversation_agent_store.update_cli_run_id(conversation_id, slot, toolkit_run_id, task_id=task_id)
                cli_run_event_store.start(
                    toolkit_run_id,
                    scope="workbench_orchestrator" if caller_profile == "workbench_role" else "intact_toolkit",
                    provider="toolkit",
                    metadata={
                        "conversation_id": conversation_id,
                        "agent_slot_id": slot,
                        "agent_id": str(runtime_context.get("agent_id") or ""),
                    },
                )
                cli_run_event_store.append(
                    toolkit_run_id,
                    event_type="status",
                    channel="system",
                    text="Toolkit started",
                    status="running",
                )
                try:
                    toolkit_result = run_toolkit_executor(
                        task=agent_prompt,
                        task_input=packet,
                        context=toolkit_context,
                        data_manager=data_manager,
                        selection_meta=selection_meta,
                    )
                    for step in list((toolkit_result or {}).get("steps") or [])[-80:]:
                        if isinstance(step, str):
                            step_text = step
                        else:
                            step_text = json.dumps(step, ensure_ascii=False, default=str)
                        if step_text.strip():
                            cli_run_event_store.append(
                                toolkit_run_id,
                                event_type="output",
                                channel="tool",
                                text=step_text[:5000],
                                status="running",
                            )
                    cli_run_event_store.append(
                        toolkit_run_id,
                        event_type="status",
                        channel="system",
                        text=str((toolkit_result or {}).get("message") or "Toolkit completed")[:5000],
                        status="completed" if (toolkit_result or {}).get("success") else "failed",
                    )
                except Exception as exc:
                    cli_run_event_store.append(
                        toolkit_run_id,
                        event_type="status",
                        channel="system",
                        text=f"Toolkit failed: {exc}",
                        status="failed",
                    )
                    self._finalize_stable_turn(
                        disk_package=task_package,
                        status="failed",
                        result_payload={"success": False, "message": str(exc)},
                        files=[],
                    )
                    raise
                finally:
                    conversation_agent_store.update_thread_status(conversation_id, slot, "active")
                toolkit_result = self._finalize_executor_result(
                    result=toolkit_result if isinstance(toolkit_result, dict) else {},
                    selection_meta=selection_meta,
                    bind=bind,
                    conversation_id=conversation_id,
                    success_default=True,
                )
                return toolkit_result

            # The task files carry the full contract.  The per-call prompt is
            # deliberately only a pointer to the protocol and current turn.
            prompt = self._agent_facing_task_prompt(
                task=str(task or packet.query or "").strip(),
                confirmed_pkg=confirmed_pkg,
                disk_package=task_package,
                task_id=task_id,
            )
            skill_prompt = str(request_payload.get("skill_prompt") or "").strip()
            if skill_prompt:
                prompt = f"{prompt}\n\n{skill_prompt}"
            cli_order = selection_meta.get("cli_target_order")
            if not isinstance(cli_order, list) or not cli_order:
                order, cli_meta = resolve_local_provider_order(
                    task_text=task_text,
                    providers=providers,
                    brief_items=[i for i in brief_items if str(i.get("kind") or "") == "cli_agent"],
                    requested_target=requested_target if requested_target != TOOLKIT_TARGET else "auto",
                )
                cli_order = order
                if not selection_meta.get("selection_reason"):
                    selection_meta = dict(cli_meta)

            try:
                resolved_target, raw_result, bind = self._run_cli_fixed_thread(
                    conversation_id=conversation_id,
                    task_id=task_id,
                    requested_target=requested_target,
                    prompt=prompt,
                    providers=providers,
                    cli_order=cli_order if isinstance(cli_order, list) else None,
                    confirmed_pkg=confirmed_pkg,
                    disk_package=task_package,
                    selection_meta=selection_meta,
                )
            except CliProviderConcurrencyLimitError as exc:
                resolved_target = requested_target or "auto"
                bind = {}
                raw_result = {
                    "success": False,
                    "message": str(exc),
                    "source": "delegate_agent.concurrency_limit",
                    "result": {
                        "status": "provider_concurrency_limit",
                        "provider": resolved_target,
                        "max_concurrent": MAX_CONCURRENT_CLI_PER_PROVIDER,
                    },
                }
                selection_meta = dict(selection_meta or {})
                selection_meta["selection_reason"] = "provider concurrency limit reached"
            selection_meta = dict(selection_meta or {})
            selection_meta["executor"] = "cli"
            if resolved_target:
                selection_meta["selected_target"] = resolved_target
            if isinstance(bind, dict) and bind.get("shared_instance"):
                selection_meta["shared_instance"] = True
            if not selection_meta.get("selection_reason"):
                selection_meta["selection_reason"] = f"ran target={resolved_target or requested_target}"

        if not bind:
            raw_result = self._with_execution_digest(
                raw_result,
                selection_meta=selection_meta,
                bind=None,
            )
            self._finalize_stable_turn(
                disk_package=task_package,
                status="completed" if raw_result.get("success") else "failed",
                result_payload=raw_result,
                files=[],
            )
        task_out = self._build_task_out(
            packet=packet,
            request_payload=request_payload,
            mode=mode,
            requested_target=requested_target,
            resolved_target=resolved_target,
            reason=reason,
            raw_result=raw_result,
            task_package=task_package,
            selection_meta=selection_meta,
        )
        recorded = record_task_out(task_out, data_manager=data_manager)
        response = task_out_to_response(recorded)
        if isinstance(response, dict):
            if selection_meta:
                response["selection_meta"] = dict(selection_meta)
                response["selection_summary"] = format_selection_summary(selection_meta)
                msg = str(response.get("message") or "").strip()
                summary_line = format_selection_summary(selection_meta)
                if summary_line and summary_line not in msg:
                    response["message"] = f"{summary_line}\n{msg}".strip() if msg else summary_line
            if bind:
                response = self._attach_schedule_index_fields(response, bind)
        return response

    @staticmethod
    def _resolve_conversation_id(packet: Any, runtime_context: Dict[str, Any], request_payload: Dict[str, Any]) -> str:
        for source in (
            getattr(packet, "meta", None) if not isinstance(packet, dict) else packet.get("meta"),
            runtime_context,
            request_payload,
            getattr(packet, "runtime_context", None) if not isinstance(packet, dict) else packet.get("runtime_context"),
        ):
            if not isinstance(source, dict):
                continue
            for key in ("conversation_id", "system_conversation_id", "conversationId"):
                val = str(source.get(key) or "").strip()
                if val:
                    return val
        return "default"

    def _open_thread_and_package(
        self,
        *,
        conversation_id: str,
        task_id: str,
        executor: str,
        target: str,
        confirmed_pkg: Dict[str, Any],
        disk_package: Dict[str, Any],
        selection_meta: Dict[str, Any],
        replace_binding: bool = False,
    ) -> Dict[str, Any]:
        base_slot, kind, provider = normalize_agent_slot(executor=executor, target=target)
        reused = False
        reused_reference_session = False
        binding: Dict[str, Any] = {}
        if kind == "cli":
            # The supervisor selects a provider, never a concrete session.  For
            # continuity, reuse the session that handled the most similar prior
            # turn in this package when it is idle; otherwise reserve a fresh or
            # pooled instance.  A package is never permanently owned by one CLI.
            history = [
                dict(item)
                for item in (disk_package.get("executor_history") or [])
                if isinstance(item, dict)
                and str(item.get("provider_name") or "").strip().lower() == provider
            ]
            reference_turn_id = str(disk_package.get("reference_turn_id") or "").strip()
            preferred = next(
                (
                    item
                    for item in reversed(history)
                    if reference_turn_id and str(item.get("turn_id") or "") == reference_turn_id
                ),
                history[-1] if history else None,
            )
            thread = None
            created = False
            if preferred:
                preferred_slot = str(preferred.get("agent_slot_id") or "").strip()
                previous_thread = conversation_agent_store.get_thread(conversation_id, preferred_slot) or {}
                try:
                    if str(previous_thread.get("last_package_id") or "") != str(disk_package.get("package_id") or ""):
                        raise RuntimeError("原槽位已切换到其他任务包")
                    thread = conversation_agent_store.reserve_cli_thread(
                        conversation_id,
                        preferred_slot,
                        max_concurrent=MAX_CONCURRENT_CLI_PER_PROVIDER,
                    )
                    reused_reference_session = True
                except (FileNotFoundError, RuntimeError, CliProviderConcurrencyLimitError):
                    thread = None
            try:
                if thread is None:
                    thread, reused = conversation_agent_store.acquire_cli_thread(
                        conversation_id=conversation_id,
                        provider_name=provider,
                        max_concurrent=MAX_CONCURRENT_CLI_PER_PROVIDER,
                        initial_status="running",
                    )
            except CliProviderConcurrencyLimitError as exc:
                self._finalize_stable_turn(
                    disk_package=disk_package,
                    status="failed",
                    result_payload={"success": False, "message": str(exc)},
                    files=[],
                )
                raise
            created = False if reused_reference_session else not reused
            slot = str(thread.get("agent_slot_id") or "")
            try:
                binding = stable_task_package_store.bind_executor(
                    workspace_dir=str(disk_package.get("workspace_dir") or ""),
                    package_id=str(disk_package.get("package_id") or task_id),
                    conversation_id=conversation_id,
                    agent_slot_id=slot,
                    thread_id=str(thread.get("thread_id") or ""),
                    provider_name=provider,
                    replace=replace_binding,
                    turn_id=str(disk_package.get("turn_id") or task_id),
                    query=str(disk_package.get("turn_query") or ""),
                    kind=kind,
                )
            except Exception:
                conversation_agent_store.update_thread_status(conversation_id, slot, "failed")
                raise
            disk_package["current_binding"] = dict(binding)
            disk_package["executor_history"] = list(disk_package.get("executor_history") or []) + [dict(binding)]
        else:
            slot = base_slot
            thread, created = conversation_agent_store.get_or_create_thread(
                conversation_id=conversation_id,
                agent_slot_id=slot,
                kind=kind,
                provider_name=provider,
                display_name=provider or slot,
            )
            binding = stable_task_package_store.bind_executor(
                workspace_dir=str(disk_package.get("workspace_dir") or ""),
                package_id=str(disk_package.get("package_id") or task_id),
                conversation_id=conversation_id,
                agent_slot_id=slot,
                thread_id=str(thread.get("thread_id") or ""),
                provider_name=provider,
                turn_id=str(disk_package.get("turn_id") or task_id),
                query=str(disk_package.get("turn_query") or ""),
                kind=kind,
            )
            disk_package["current_binding"] = dict(binding)
        if kind == "cli":
            from .interactive_terminal import interactive_terminal_manager

            if interactive_terminal_manager.is_interactive(conversation_id, slot):
                conversation_agent_store.update_thread_status(conversation_id, slot, "active")
                self._finalize_stable_turn(
                    disk_package=disk_package,
                    status="failed",
                    result_payload={"success": False, "message": "agent is in interactive TUI"},
                    files=[],
                )
                raise RuntimeError("该智能体正在原生 TUI 中交互，请退出终端后再进行后台调度")
        try:
            record = conversation_agent_store.create_task_package_record(
                conversation_id=conversation_id,
                task_id=task_id,
                package_id=str(disk_package.get("package_id") or task_id),
                turn_id=str(disk_package.get("turn_id") or task_id),
                agent_slot_id=slot,
                thread_id=str(thread.get("thread_id") or ""),
                confirmed_task_package=confirmed_pkg,
                disk_package=disk_package,
                selection_meta=selection_meta,
                status="running",
            )
        except Exception:
            if kind == "cli":
                conversation_agent_store.update_thread_status(conversation_id, slot, "active")
            raise
        goal = str((confirmed_pkg or {}).get("user_goal") or "").strip() or task_id
        turn_query = str(disk_package.get("turn_query") or "").strip()
        # Log for the agent thread (and for panel context load).
        user_msg = conversation_agent_store.append_message(
            conversation_id=conversation_id,
            agent_slot_id=slot,
            role="user",
            text=(turn_query or goal)[:4000],
            turn_id=str(disk_package.get("turn_id") or task_id),
            source="scheduler",
            metadata={"audience": "scheduled_agent"},
        )
        return {
            "conversation_id": conversation_id,
            "agent_slot_id": slot,
            "agent_instance_id": slot,
            "kind": kind,
            "provider_name": provider,
            "thread": thread,
            "thread_created": created,
            "shared_instance": bool(reused),
            "reference_session_reused": bool(reused_reference_session),
            "package_id": str(disk_package.get("package_id") or task_id),
            "turn_id": str(disk_package.get("turn_id") or task_id),
            "disk_package": dict(disk_package),
            "task_record": record,
            "from_msg_id": (user_msg or {}).get("id"),
            "native_session_id": str(thread.get("native_session_id") or ""),
        }

    def _agent_facing_task_prompt(
        self,
        *,
        task: str,
        confirmed_pkg: Dict[str, Any],
        disk_package: Dict[str, Any],
        task_id: str,
    ) -> str:
        """Build a thin invocation; durable context lives in package files."""
        disk = disk_package if isinstance(disk_package, dict) else {}
        package_id = str(disk.get("package_id") or task_id).strip()
        turn_id = str(disk.get("turn_id") or task_id).strip()
        protocol_path = str(disk.get("protocol_skill_path") or "").strip()
        task_path = str(disk.get("task_path") or "").strip()
        current_turn_path = str(disk.get("current_turn_path") or "").strip()
        node_review_path = str(disk.get("node_review_path") or "").strip()
        context_manifest_path = str(disk.get("context_manifest_path") or "").strip()
        context_usage_path = str(disk.get("context_usage_path") or "").strip()
        progress_path = str(disk.get("progress_path") or "").strip()
        experience_cards = disk.get("related_task_experience")
        experience_cards = experience_cards if isinstance(experience_cards, list) else []
        reference_turn = disk.get("reference_turn") if isinstance(disk.get("reference_turn"), dict) else {}
        project_capture = self._project_capture_enabled_for_package(disk)
        workspace_dir = str(disk.get("workspace_dir") or "").strip()
        task_dir = str(disk.get("task_dir") or "").strip()
        lines = [
            "遵循 Chaco 调度执行协议并完成当前轮次。",
            f"协议 Skill：{protocol_path}",
            f"任务包：{package_id}",
            *(
                [f"工作区根目录：{workspace_dir}（其他任务包的产物可读、可引用）"]
                if workspace_dir
                else []
            ),
            *(
                [f"写入范围：只允许在 {task_dir} 内新建或修改文件；不要改动其他任务包的产物。"]
                if task_dir
                else []
            ),
            f"当前轮次：{turn_id}",
            f"当前增量：{current_turn_path}",
            f"完整任务：{task_path}",
            *(
                [f"节点审核：{node_review_path}"]
                if project_capture
                else ["本轮未开启项目收录：不要写 node_review.json，也不要生成项目结点。"]
            ),
            f"进展记录：{progress_path or '-'}",
            f"资料块清单：{context_manifest_path or '-'}",
            "每轮读取 TASK.md 的当前状态与当前增量；以本包的产物、待修项和待决策为准。",
            "长任务有可恢复进展时才写检查点；短任务直接回执。",
        ]
        if experience_cards:
            lines.extend(
                [
                    "已审核经验卡（本轮上下文；只在适用时参考，不覆盖当前任务与用户要求）：",
                ]
            )
            for item in experience_cards[:3]:
                if not isinstance(item, dict):
                    continue
                card = item.get("experience_card") if isinstance(item.get("experience_card"), dict) else {}
                practice = str(card.get("recommended_practice") or item.get("content") or "").strip()[:180]
                if not practice:
                    continue
                card_id = str(item.get("node_id") or item.get("card_id") or item.get("task_id") or "").strip()
                title = str(card.get("title") or "已审核经验").strip()[:60]
                applicable = str(card.get("applicable_when") or "").strip()[:80]
                source_label = str(item.get("source_label") or "跨项目经验").strip()
                entry = (
                    f"- [{source_label} / {card_id}] {title}：{practice}"
                    if card_id else f"- [{source_label}] {title}：{practice}"
                )
                if applicable:
                    entry += f"（适用：{applicable}）"
                lines.append(entry)
        lines.append("完成后直接返回自然语言结果、验证情况和真实产物路径。")
        if reference_turn:
            lines.insert(
                -1,
                f"本轮参照轮次：{reference_turn.get('turn_id')}（相似度 {reference_turn.get('score')}），"
                f"先判断它是否仍然适用，不要重复它已完成的步骤。",
            )
        if task and not current_turn_path:
            lines.extend(["", "本轮任务：", str(task).strip()])
        return "\n".join(lines).strip()

    @staticmethod
    def _project_capture_enabled_for_package(disk_package: Dict[str, Any]) -> bool:
        cid = str((disk_package or {}).get("conversation_id") or "").strip()
        if not cid:
            return True
        try:
            from server.app.core_tool.delegate_agent.agent_threads import (
                conversation_agent_store,
            )

            return conversation_agent_store.get_project_capture(cid)
        except Exception:
            return False

    @staticmethod
    def _with_execution_digest(
        result: Dict[str, Any],
        *,
        selection_meta: Dict[str, Any],
        bind: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        """Attach bounded scheduler evidence without turning logs into memory.

        The digest is evidence for the node-review gate, not a graph node by
        itself.  It captures why an executor was selected and the observable
        outcome while intentionally omitting prompts, tool traces and session
        internals.
        """
        out = dict(result or {})
        payload = out.get("result") if isinstance(out.get("result"), dict) else {}
        payload = dict(payload)
        if isinstance(payload.get("execution_digest"), dict):
            out["result"] = payload
            return out
        selection = selection_meta if isinstance(selection_meta, dict) else {}
        report = payload.get("report") if isinstance(payload.get("report"), dict) else {}
        completed = str(report.get("completion_status") or payload.get("status") or "").strip()[:48]
        verification: List[str] = []
        for key in ("effective_practices", "deliverables", "risks_or_unresolved_issues"):
            values = report.get(key) if isinstance(report.get(key), list) else []
            verification.extend(str(item or "").replace("\n", " ").strip()[:120] for item in values[:2])
        digest = {
            "schema_version": 1,
            "dispatch": {
                "executor": str(selection.get("executor") or "")[:48],
                "selected_target": str(selection.get("selected_target") or "")[:80],
                "selection_basis": str(selection.get("selection_reason") or "")[:240],
                "selection_source": str(selection.get("source") or "")[:80],
                "selected_capability_id": str(selection.get("selected_capability_id") or "")[:120],
            },
            "outcome": {
                "success": bool(out.get("success")),
                "status": completed,
                "summary": str(out.get("message") or "").replace("\n", " ").strip()[:400],
                "verification": [item for item in verification if item][:4],
            },
        }
        if isinstance(bind, dict):
            digest["dispatch"]["agent_slot_id"] = str(bind.get("agent_slot_id") or "")[:120]
        payload["execution_digest"] = digest
        out["result"] = payload
        return out

    @staticmethod
    def _ensure_node_review_result(result: Dict[str, Any], disk_package: Dict[str, Any]) -> Dict[str, Any]:
        disk = disk_package if isinstance(disk_package, dict) else {}
        if not DelegateAgentService._project_capture_enabled_for_package(disk):
            return dict(result or {})
        try:
            from server.app.core_tool.project_memory.node_review import ensure_node_review

            return ensure_node_review(
                dict(result or {}),
                node_review_path=str(disk.get("node_review_path") or ""),
                task_path=str(disk.get("task_path") or ""),
                current_turn_path=str(disk.get("current_turn_path") or ""),
                work_notes_path=str(disk.get("work_notes_path") or ""),
            )
        except Exception as exc:
            out = dict(result or {})
            payload = out.get("result") if isinstance(out.get("result"), dict) else {}
            payload = dict(payload)
            payload["node_review"] = {"status": "supplement_failed", "error": str(exc)[:500]}
            out["result"] = payload
            return out

    @staticmethod
    def _discover_workspace_artifacts(
        *,
        workspace_dir: str,
        since: float,
    ) -> List[str]:
        """Recover files a timed-out CLI actually wrote before it was killed."""
        root = Path(str(workspace_dir or "")).expanduser()
        if not root.is_dir():
            return []
        skip = {"_tasks", ".git", "node_modules", "__pycache__", "skills"}
        found: List[str] = []
        try:
            for path in root.rglob("*"):
                if not path.is_file():
                    continue
                if any(part in skip for part in path.relative_to(root).parts):
                    continue
                try:
                    if path.stat().st_mtime < float(since) - 2.0:
                        continue
                except OSError:
                    continue
                found.append(str(path))
                if len(found) >= 80:
                    break
        except OSError:
            return found
        return found

    @staticmethod
    def _discover_package_artifacts(*, task_dir: str, since: float) -> List[str]:
        """Files a package wrote inside its own directory (the only writable area)."""
        root = Path(str(task_dir or "")).expanduser()
        if not root.is_dir():
            return []
        skip = {"turns", "skills", "__pycache__", ".git", "node_modules"}
        found: List[str] = []
        try:
            for path in root.rglob("*"):
                if not path.is_file():
                    continue
                if any(part in skip for part in path.relative_to(root).parts):
                    continue
                try:
                    if path.stat().st_mtime < float(since) - 2.0:
                        continue
                except OSError:
                    continue
                found.append(str(path))
                if len(found) >= 80:
                    break
        except OSError:
            return found
        return found

    def _run_cli_fixed_thread(
        self,
        *,
        conversation_id: str,
        task_id: str,
        requested_target: str,
        prompt: str,
        providers: Dict[str, Any],
        cli_order: List[str] | None,
        confirmed_pkg: Dict[str, Any],
        disk_package: Dict[str, Any],
        selection_meta: Dict[str, Any],
    ) -> tuple[str, Dict[str, Any], Dict[str, Any]]:
        if requested_target not in {"auto", TOOLKIT_TARGET, ""}:
            ordered = [normalize_provider_id(requested_target)]
        elif cli_order:
            ordered = [normalize_provider_id(x) for x in cli_order if str(x).strip()]
        else:
            ordered = [
                name
                for name in LOCAL_CLI_PROVIDERS
                if isinstance(providers.get(name), dict) and providers[name].get("enabled") is not False
            ]

        last_result: Dict[str, Any] | None = None
        last_target = requested_target or "auto"
        last_bind: Dict[str, Any] = {}

        for idx, provider_name in enumerate(ordered):
            # One package id per attempt so fallbacks do not overwrite the first slot record.
            attempt_task_id = task_id if idx == 0 else f"{task_id}-{provider_name}"
            bind = self._open_thread_and_package(
                conversation_id=conversation_id,
                task_id=attempt_task_id,
                executor="cli",
                target=provider_name,
                confirmed_pkg=confirmed_pkg,
                disk_package=disk_package,
                selection_meta={**selection_meta, "selected_target": provider_name, "executor": "cli"},
                replace_binding=bool(idx > 0 and not disk_package.get("is_continuation")),
            )
            thread = bind.get("thread") if isinstance(bind.get("thread"), dict) else {}
            slot = str(bind.get("agent_slot_id") or "")
            cfg = providers.get(provider_name) if isinstance(providers.get(provider_name), dict) else {}
            strategy = resolve_provider_session_strategy(provider_name, cfg)
            thread_dir = conversation_agent_store.agent_dir(conversation_id, slot)
            workspace_dir = str(disk_package.get("workspace_dir") or "")
            previous_workspace_dir = str(thread.get("workspace_dir") or "").strip()
            workspace_migrated = bool(previous_workspace_dir) and not same_workspace(
                previous_workspace_dir,
                workspace_dir,
            )
            conversation_agent_store.update_workspace_dir(conversation_id, slot, workspace_dir)
            reported = read_self_reported_session(thread_dir=thread_dir, workspace_dir=workspace_dir)
            if reported.get("native_session_id"):
                conversation_agent_store.update_native_session_id(
                    conversation_id,
                    slot,
                    str(reported.get("native_session_id")),
                    source=str(reported.get("source") or "cli_self_report"),
                )
                thread = conversation_agent_store.get_thread(conversation_id, slot) or thread
            native_id = str(thread.get("native_session_id") or "").strip()
            # A native id is retained for audit/history import even when this
            # provider is configured for history backfill.  Do not accidentally
            # turn that retained id into an interactive CLI resume on later
            # scheduled runs.
            # Native CLI sessions can be bound to cwd (DSH is strict here).
            # Do not resume a pre-migration session in the new shared root;
            # start once and replace its native id instead.
            use_native_session = (
                bool(native_id)
                and strategy == "native_resume"
                and not workspace_migrated
            )
            active_native_id = native_id if use_native_session else ""
            providers = self._providers_with_thread_vars(
                providers,
                thread_dir=str(thread_dir),
                workspace_dir=workspace_dir,
            )
            session_state = {
                "native_session_id": active_native_id,
                "thread_id": str(thread.get("thread_id") or ""),
                "conversation_id": conversation_id,
                "agent_slot_id": slot,
                "strategy": strategy,
                "thread_dir": str(thread_dir),
                "workspace_dir": workspace_dir,
                # DSH binds native sessions to cwd. Every Intact executor uses
                # the same supervisor workspace, so resume remains stable.
                "provider_workdir": workspace_dir if provider_name == "deepseek_harness" else "",
            }
            conversation_agent_store.update_thread_status(conversation_id, slot, "running")
            cli_run_id = f"scheduled-{uuid.uuid4().hex}"
            conversation_agent_store.update_cli_run_id(conversation_id, slot, cli_run_id, task_id=attempt_task_id)
            cli_run_controller.create(
                cli_run_id,
                scope="intact_delegate",
                provider=provider_name,
                metadata={
                    "conversation_id": conversation_id,
                    "agent_slot_id": slot,
                    "package_id": str(bind.get("package_id") or ""),
                    "turn_id": str(bind.get("turn_id") or attempt_task_id),
                },
            )
            cli_run_event_store.start(
                cli_run_id,
                scope="intact_delegate",
                provider=provider_name,
                metadata={"conversation_id": conversation_id, "agent_slot_id": slot},
            )
            # Adapters capture the native session id from their machine stream.
            # Do not repeat a long self-report handshake in every task prompt.
            handshake = ""
            # Prompt history policy:
            # - With a native-resume strategy: rely on CLI resume; do NOT paste thread messages into prompt
            #   (avoids double context; thread log remains for UI only, never supervisor chat history).
            # - With history_backfill: inject short agent-thread history, even
            #   if an earlier run recorded a native id for audit purposes.
            # Supervisor conversation history is never read or written here.
            effective_prompt = f"{handshake}\n\n{prompt}".strip()
            if strategy == "history_backfill":
                package_turns = {
                    str(row.get("turn_id") or "")
                    for row in disk_package.get("executor_history") or []
                    if isinstance(row, dict)
                }
                history = conversation_agent_store.list_messages(
                    conversation_id, slot, limit=48
                )
                relevant_history = [
                    item for item in history
                    if str(item.get("turn_id") or "") in package_turns
                    and str(item.get("turn_id") or "") != attempt_task_id
                ][-12:]
                if relevant_history:
                    hist_lines = [
                        "## Prior turns in this agent thread only (not supervisor chat)",
                        "",
                    ]
                    for item in relevant_history:
                        role = "User" if item.get("role") == "user" else "Assistant"
                        hist_lines.append(f"{role}: {str(item.get('text') or '')[:1200]}")
                    hist_lines.extend(["", "## Current task package", prompt])
                    effective_prompt = "\n".join(hist_lines)

            run_started_at = time.time()
            try:
                cli_run_controller.start_attempt(cli_run_id)
                with provider_session_creation_guard(
                    provider_name,
                    native_session_id=active_native_id,
                ):
                    with cli_run_controller.bind(cli_run_id):
                        resolved, raw = run_local_external(
                            target=provider_name,
                            prompt=effective_prompt,
                            providers=providers,
                            session_state=session_state,
                            on_output=cli_run_event_store.sink(cli_run_id),
                        )
            except Exception as exc:
                conversation_agent_store.update_thread_status(conversation_id, slot, "failed")
                token_usage_manager.record_result(
                    result={"message": str(exc)},
                    run_id=cli_run_id,
                    source="intact",
                    provider=provider_name,
                    model=str(cfg.get("model") or cfg.get("modelName") or ""),
                    agent_id=slot,
                    conversation_id=conversation_id,
                )
                cli_run_event_store.append(
                    cli_run_id,
                    event_type="status",
                    channel="system",
                    text=f"CLI invoke failed: {exc}",
                    status="failed",
                )
                cli_run_controller.update(
                    cli_run_id,
                    status="failed",
                    failure_code="invoke_exception",
                    blocker={"kind": "invoke_exception", "message": str(exc)[:1000]},
                )
                self._finalize_stable_turn(
                    disk_package=disk_package,
                    status="failed",
                    result_payload={"success": False, "message": str(exc)},
                    files=[],
                )
                raise
            raw = dict(raw or {})
            raw_result_payload = raw.get("result") if isinstance(raw.get("result"), dict) else {}
            raw_result_payload = dict(raw_result_payload)
            typed_status = str(raw_result_payload.get("status") or "").strip().lower()
            if typed_status in {"blocked_by_policy", "permission_denied"} or raw_result_payload.get("policy_reason"):
                cli_run_event_store.lifecycle(
                    cli_run_id,
                    "approval_required",
                    text="CLI 权限策略拒绝了本次操作；无人值守模式不会自动放宽权限。",
                    status="running",
                    extra={"policy_reason": raw_result_payload.get("policy_reason")},
                )
            if not list(raw_result_payload.get("file_names") or []):
                discovered = self._discover_workspace_artifacts(
                    workspace_dir=workspace_dir,
                    since=run_started_at,
                )
                package_discovered = self._discover_package_artifacts(
                    task_dir=str(disk_package.get("task_dir") or ""),
                    since=run_started_at,
                )
                for item in package_discovered:
                    if item not in discovered:
                        discovered.append(item)
                if discovered:
                    raw_result_payload["file_names"] = discovered
                    raw_result_payload["artifacts_discovered_after_run"] = True
                    base_message = str(raw.get("message") or "").strip()
                    suffix = "；工作区已发现本轮产物：" + "；".join(discovered[:8])
                    raw["message"] = (base_message + suffix).strip("；")
            raw["result"] = raw_result_payload
            # A question file parks only this unit of work: the turn still
            # counts as completed, the supervisor decides in the next turn.
            pending_question = stable_task_package_store.read_package_question(
                workspace_dir,
                str(disk_package.get("package_id") or task_id),
            )
            incoming_question = disk_package.get("pending_question") or {}
            if pending_question.get("version") == incoming_question.get("version"):
                pending_question = {}
            if pending_question:
                raw_result_payload["pending_question"] = pending_question
                raw_result_payload["status"] = "waiting_decision"
                raw["result"] = raw_result_payload
                question_text = str(pending_question.get("question") or "").strip()
                base_message = str(raw.get("message") or "").strip()
                raw["message"] = (
                    f"等待主管决定：{question_text}" + (f"\n{base_message}" if base_message else "")
                ).strip()
            invalid_session_reason = self._native_session_invalid_reason(raw) if use_native_session else ""
            if invalid_session_reason:
                conversation_agent_store.invalidate_native_session(
                    conversation_id,
                    slot,
                    reason=invalid_session_reason,
                )
                invalid_payload = raw.get("result") if isinstance(raw.get("result"), dict) else {}
                invalid_payload = dict(invalid_payload)
                invalid_payload["native_session_invalidated"] = True
                invalid_payload["native_session_reset_reason"] = invalid_session_reason
                raw["result"] = invalid_payload
                bind["native_session_id"] = ""
            interruption_reason = self._transient_cli_interruption_reason(raw)
            if interruption_reason and not invalid_session_reason:
                initial_message = str(raw.get("message") or "").strip()
                initial_payload = raw.get("result") if isinstance(raw.get("result"), dict) else {}
                initial_payload = dict(initial_payload)
                resumable_id = str(initial_payload.get("session_id") or active_native_id or "").strip()
                if strategy == "native_resume" and resumable_id:
                    cli_run_controller.update(
                        cli_run_id,
                        status="recovering",
                        interruption_recovery_count=int(
                            cli_run_controller.get(cli_run_id).get("interruption_recovery_count") or 0
                        ) + 1,
                    )
                    cli_run_event_store.append(
                        cli_run_id,
                        event_type="status",
                        channel="system",
                        text="检测到 CLI 执行中断；正在同一会话内尝试恢复一次。",
                        status="running",
                        extra={"recovery": "transient_interruption", "reason": interruption_reason},
                    )
                    retry_state = dict(session_state)
                    retry_state["native_session_id"] = resumable_id
                    retry_prompt = self._build_interruption_recovery_prompt(
                        package_id=str(disk_package.get("package_id") or ""),
                        turn_id=str(disk_package.get("turn_id") or ""),
                    )
                    try:
                        with provider_session_creation_guard(provider_name, native_session_id=resumable_id):
                            cli_run_controller.start_attempt(cli_run_id, status="recovering")
                            with cli_run_controller.bind(cli_run_id):
                                retry_resolved, retry_raw = run_local_external(
                                    target=provider_name,
                                    prompt=retry_prompt,
                                    providers=providers,
                                    session_state=retry_state,
                                    on_output=cli_run_event_store.sink(cli_run_id),
                                )
                        retry_raw = dict(retry_raw or {})
                        retry_payload = retry_raw.get("result") if isinstance(retry_raw.get("result"), dict) else {}
                        retry_payload = dict(retry_payload)
                        retry_payload["session_id"] = str(retry_payload.get("session_id") or resumable_id)
                        file_names = list(initial_payload.get("file_names") or [])
                        file_names.extend(str(name) for name in (retry_payload.get("file_names") or []) if str(name))
                        file_names.extend(
                            self._discover_workspace_artifacts(
                                workspace_dir=workspace_dir,
                                since=run_started_at,
                            )
                        )
                        retry_payload["file_names"] = list(dict.fromkeys(file_names))
                        retry_payload["interruption_recovery"] = {
                            "attempted": True,
                            "reason": interruption_reason,
                            "native_session_id": resumable_id,
                            "initial_message": initial_message[:1200],
                            "initial_returncode": initial_payload.get("returncode"),
                        }
                        retry_raw["result"] = retry_payload
                        if not retry_raw.get("success"):
                            retry_raw["message"] = (
                                str(retry_raw.get("message") or "CLI 恢复未完成").strip()
                                + "\n已在原 CLI 会话中恢复一次，但仍未完成；任务包和进展已保留，没有切换到新智能体会话。"
                            ).strip()
                        resolved = retry_resolved or resolved
                        raw = retry_raw
                    except Exception as exc:
                        initial_payload["interruption_recovery"] = {
                            "attempted": True,
                            "reason": interruption_reason,
                            "native_session_id": resumable_id,
                            "recovery_error": str(exc)[:1000],
                        }
                        raw["result"] = initial_payload
                        raw["message"] = (
                            initial_message
                            + f"\n同一 CLI 会话自动恢复失败：{exc}。任务包与本机进展已保留，可用原会话继续。"
                        ).strip()
                else:
                    initial_payload["interruption_recovery"] = {
                        "attempted": False,
                        "reason": interruption_reason,
                        "native_session_id": resumable_id,
                        "manual_resume_required": bool(resumable_id),
                    }
                    raw["result"] = initial_payload
                    if resumable_id:
                        raw["message"] = (
                            initial_message
                            + "\n当前 CLI 不支持本次任务的原生会话恢复；任务包和进展已保留，请在原智能体会话中续做。"
                        ).strip()
                    else:
                        raw["message"] = (
                            initial_message
                            + "\n本次执行没有可恢复的 CLI 会话 ID；任务包和进展已保留，系统未切换到新智能体会话以避免重复执行。"
                        ).strip()
            continuation_reason = self._unattended_continuation_reason(
                raw,
                confirmed_pkg=confirmed_pkg,
            )
            if continuation_reason:
                initial_message = str(raw.get("message") or "").strip()
                cli_run_controller.update(
                    cli_run_id,
                    status="continuing",
                    auto_continuation_count=int(
                        cli_run_controller.get(cli_run_id).get("auto_continuation_count") or 0
                    ) + 1,
                    blocker={"kind": "question_required", "reason": continuation_reason},
                )
                cli_run_event_store.lifecycle(
                    cli_run_id,
                    "question_required",
                    text="执行智能体要求确认或补充信息，正在按已确认任务自动续跑一次。",
                    status="continuing",
                    extra={"reason": continuation_reason},
                )
                cli_run_event_store.append(
                    cli_run_id,
                    event_type="status",
                    channel="system",
                    text="检测到执行智能体把已确认任务退回询问；自动续跑一次。",
                    status="running",
                    extra={"recovery": "unattended_continuation"},
                )
                first_payload = raw.get("result") if isinstance(raw.get("result"), dict) else {}
                if strategy == "native_resume":
                    retry_session_id = str(first_payload.get("session_id") or active_native_id).strip()
                    if retry_session_id:
                        session_state["native_session_id"] = retry_session_id
                retry_prompt = self._build_unattended_continuation_prompt(
                    original_prompt=effective_prompt,
                    previous_response=initial_message,
                    reason=continuation_reason,
                )
                cli_run_controller.start_attempt(cli_run_id, status="continuing")
                with cli_run_controller.bind(cli_run_id):
                    retry_resolved, retry_raw = run_local_external(
                        target=provider_name,
                        prompt=retry_prompt,
                        providers=providers,
                        session_state=session_state,
                        on_output=cli_run_event_store.sink(cli_run_id),
                    )
                retry_raw = dict(retry_raw or {})
                retry_payload = (
                    retry_raw.get("result")
                    if isinstance(retry_raw.get("result"), dict)
                    else {}
                )
                retry_payload = dict(retry_payload)
                retry_payload["auto_continuation"] = {
                    "attempted": True,
                    "reason": continuation_reason,
                    "initial_message": initial_message[:2000],
                }
                repeated_reason = self._unattended_continuation_reason(
                    retry_raw,
                    confirmed_pkg=confirmed_pkg,
                )
                if repeated_reason:
                    retry_payload["status"] = "needs_user_input"
                    retry_payload["auto_continuation"]["exhausted"] = True
                    retry_payload["auto_continuation"]["repeated_reason"] = repeated_reason
                    retry_raw["success"] = False
                    retry_raw["message"] = (
                        "执行智能体在自动续跑后仍要求补充信息；主管需要重新确认任务缺口。\n"
                        + str(retry_raw.get("message") or "").strip()
                    ).strip()
                retry_raw["result"] = retry_payload
                resolved = retry_resolved or resolved
                raw = retry_raw

            # A UI/operator steer request is deliberately consumed only at a
            # provider turn boundary.  Local coding CLIs are started headless;
            # writing arbitrary text into their stdin would reintroduce the
            # confirmation deadlocks this scheduler is meant to avoid.
            queued_instruction = cli_run_controller.take_instruction(cli_run_id)
            if queued_instruction and not cli_run_controller.is_cancel_requested(cli_run_id):
                instruction_text = str(queued_instruction.get("text") or "").strip()
                if instruction_text:
                    current_payload = raw.get("result") if isinstance(raw.get("result"), dict) else {}
                    if strategy == "native_resume":
                        instruction_session_id = str(
                            current_payload.get("session_id") or session_state.get("native_session_id") or active_native_id
                        ).strip()
                        if instruction_session_id:
                            session_state["native_session_id"] = instruction_session_id
                    cli_run_controller.start_attempt(cli_run_id, status="continuing")
                    cli_run_event_store.lifecycle(
                        cli_run_id,
                        "status",
                        text="已接收运行中指令，正在同一任务线程继续。",
                        status="continuing",
                        extra={"instruction_id": queued_instruction.get("id")},
                    )
                    steer_prompt = (
                        "Continue the current task in the same workspace and session. "
                        "Apply this new operator instruction without repeating completed work:\n\n"
                        + instruction_text
                    )
                    with cli_run_controller.bind(cli_run_id):
                        steer_resolved, steer_raw = run_local_external(
                            target=provider_name,
                            prompt=steer_prompt,
                            providers=providers,
                            session_state=session_state,
                            on_output=cli_run_event_store.sink(cli_run_id),
                        )
                    resolved = steer_resolved or resolved
                    raw = dict(steer_raw or {})
                    steer_payload = raw.get("result") if isinstance(raw.get("result"), dict) else {}
                    steer_payload = dict(steer_payload)
                    steer_payload["operator_instruction"] = {
                        "id": queued_instruction.get("id"),
                        "kind": queued_instruction.get("kind"),
                        "applied": True,
                    }
                    raw["result"] = steer_payload
            conversation_agent_store.update_thread_status(
                conversation_id,
                slot,
                "completed" if raw.get("success") else "failed",
            )
            token_usage_manager.record_result(
                result=raw,
                run_id=cli_run_id,
                source="intact",
                provider=resolved or provider_name,
                model=str(
                    cfg.get("model")
                    or cfg.get("modelName")
                    or ((raw.get("result") or {}).get("model") if isinstance(raw.get("result"), dict) else "")
                    or ""
                ),
                agent_id=slot,
                conversation_id=conversation_id,
            )
            cli_run_controller.update(cli_run_id, status="running")
            cli_run_event_store.append(
                cli_run_id,
                event_type="status",
                channel="system",
                text="CLI 已返回，正在核对会话与任务结果。",
                status="running",
            )
            payload = raw.get("result") if isinstance(raw.get("result"), dict) else {}
            payload = dict(payload)
            new_native = "" if invalid_session_reason else str(payload.get("session_id") or "").strip()
            if not new_native and not invalid_session_reason:
                late = read_self_reported_session(thread_dir=thread_dir, workspace_dir=workspace_dir)
                new_native = str(late.get("native_session_id") or "").strip()
                if new_native and not payload.get("session_id_source"):
                    payload["session_id_source"] = str(late.get("source") or "cli_self_report")
            if (
                strategy == "native_resume"
                and raw.get("success")
                and not (new_native or active_native_id)
            ):
                raw["success"] = False
                raw["message"] = (
                    f"{provider_name} 本轮执行完成，但未取得可恢复的原生会话 ID；"
                    "为避免下一轮误建新会话，已将本轮标记为失败。"
                )
                payload["status"] = "session_binding_failed"
                payload["session_binding_error"] = True
                conversation_agent_store.update_thread_status(conversation_id, slot, "failed")
                cli_run_event_store.append(
                    cli_run_id,
                    event_type="status",
                    channel="system",
                    text=str(raw["message"]),
                    # The final lifecycle event below carries the terminal
                    # state together with the compact result capsule.
                    status="running",
                )
            if new_native:
                conversation_agent_store.update_native_session_id(
                    conversation_id,
                    slot,
                    new_native,
                    source=str(payload.get("session_id_source") or "cli_self_report"),
                )
                bind["native_session_id"] = new_native
            raw = self._with_execution_digest(raw, selection_meta=selection_meta, bind=bind)
            raw = self._ensure_node_review_result(raw, disk_package)
            payload = raw.get("result") if isinstance(raw.get("result"), dict) else {}
            payload = dict(payload)
            payload["thread_id"] = str(thread.get("thread_id") or "")
            payload["package_id"] = str(bind.get("package_id") or "")
            payload["turn_id"] = str(bind.get("turn_id") or attempt_task_id)
            payload["agent_slot_id"] = bind.get("agent_slot_id")
            payload["agent_instance_id"] = bind.get("agent_slot_id")
            payload["cli_run_id"] = cli_run_id
            raw["result"] = payload
            raw = attach_result_capsule(raw, run_id=cli_run_id)
            payload = raw.get("result") if isinstance(raw.get("result"), dict) else {}
            payload = dict(payload)
            assistant_text = str(raw.get("message") or "").strip()
            to_msg = None
            if assistant_text:
                to_msg = conversation_agent_store.append_message(
                    conversation_id=conversation_id,
                    agent_slot_id=slot,
                    role="assistant",
                    text=assistant_text[:6000],
                    turn_id=str(bind.get("turn_id") or attempt_task_id),
                    source="scheduler",
                )
            conversation_agent_store.finalize_task_package(
                conversation_id=conversation_id,
                task_id=attempt_task_id,
                status="completed" if raw.get("success") else "failed",
                from_msg_id=str(bind.get("from_msg_id") or ""),
                to_msg_id=str((to_msg or {}).get("id") or ""),
                native_session_id=str(bind.get("native_session_id") or new_native or ""),
                result_payload=raw,
            )
            self._finalize_stable_turn(
                disk_package=disk_package,
                status="completed" if raw.get("success") else "failed",
                result_payload=raw,
                files=list(payload.get("file_names") or []),
            )
            raw["result"] = payload
            cancelled = bool(payload.get("cancelled")) or int(payload.get("returncode") or 0) == -4
            final_status = "cancelled" if cancelled else ("completed" if raw.get("success") else "failed")
            capsule = payload.get("result_capsule") if isinstance(payload.get("result_capsule"), dict) else {}
            blocker = None
            if not raw.get("success"):
                blocker_kind = "cancelled" if cancelled else str(payload.get("status") or "execution_failed")
                blocker = {
                    "kind": blocker_kind,
                    "message": str(raw.get("message") or "")[:1000],
                }
            cli_run_controller.update(
                cli_run_id,
                status=final_status,
                failure_code="" if raw.get("success") else str((blocker or {}).get("kind") or "execution_failed"),
                blocker=blocker,
                result_capsule=capsule,
            )
            cli_run_event_store.lifecycle(
                cli_run_id,
                "final" if raw.get("success") else "error",
                text=str(raw.get("message") or ("CLI completed" if raw.get("success") else "CLI failed")),
                status=final_status,
                extra={"result_capsule": capsule},
            )
            last_result = raw
            last_target = resolved or provider_name
            last_bind = bind
            if raw.get("success"):
                return last_target, raw, bind
            if isinstance(payload.get("interruption_recovery"), dict):
                # Never silently switch to a fresh CLI session after an
                # interruption; that can duplicate work and lose conversation context.
                return last_target, raw, bind
            if payload.get("missing_env") or int(payload.get("returncode") or 0) == -1:
                continue
            msg = str(raw.get("message") or "").lower()
            if "invoke failed" in msg or "disabled" in msg or "not configured" in msg:
                continue
            return last_target, raw, bind

        return (
            last_target,
            last_result
            or {
                "success": False,
                "message": "No enabled external provider is available.",
                "steps": [],
                "source": "delegate_agent.external",
                "result": {},
            },
            last_bind,
        )

    @staticmethod
    def _native_session_invalid_reason(result: Dict[str, Any]) -> str:
        payload = result.get("result") if isinstance(result.get("result"), dict) else {}
        text = "\n".join(
            str(value or "")
            for value in (
                result.get("message"),
                payload.get("stderr"),
                payload.get("stdout"),
            )
        ).lower()
        markers = (
            "session not found",
            "session does not exist",
            "unknown session",
            "invalid session id",
            "invalid session_id",
            "conversation not found",
            "no conversation found",
            "resume target not found",
            "找不到会话",
            "会话不存在",
            "无效的会话",
        )
        return next((marker for marker in markers if marker in text), "")

    @staticmethod
    def _transient_cli_interruption_reason(result: Dict[str, Any]) -> str:
        """Classify only timeout/network interruptions as eligible for one resume."""
        if not isinstance(result, dict) or result.get("success"):
            return ""
        payload = result.get("result") if isinstance(result.get("result"), dict) else {}
        if payload.get("missing_env") or payload.get("blocked_machine_prompt") or payload.get("policy_reason"):
            return ""
        text = "\n".join(
            str(value or "")
            for value in (result.get("message"), payload.get("stdout"), payload.get("stderr"))
        ).lower()
        if "invoke failed" in text or "not found" in text or "unrecognized_model" in text:
            return ""
        markers = (
            ("timeout", "cli_timeout"),
            ("timed out", "cli_timeout"),
            ("stream disconnected", "stream_disconnect"),
            ("transport error", "transport_error"),
            ("network error", "network_error"),
            ("connection reset", "connection_reset"),
            ("broken pipe", "broken_pipe"),
            ("reconnecting...", "stream_reconnect_exhausted"),
        )
        for marker, reason in markers:
            if marker in text:
                return reason
        try:
            if int(payload.get("returncode")) == -1:
                # run_cli reserves -1 for timeout/process termination; launch
                # failures are excluded above by their explicit diagnostic.
                return "cli_timeout_or_termination"
        except (TypeError, ValueError):
            pass
        return ""

    @staticmethod
    def _build_interruption_recovery_prompt(
        *,
        package_id: str,
        turn_id: str,
    ) -> str:
        return "\n".join(
            [
                "本轮 CLI 进程因暂时性连接中断或超时而停止；这是同一原生会话的一次恢复。",
                f"任务包：{package_id}",
                f"当前轮次：{turn_id}",
                "请先读取本轮 CURRENT_TURN.md、任务包 TASK.md（若上下文不确定）和本轮进展记录，并检查工作区现有文件与产物。",
                "保留已完成的修改和有效产物，只补做未完成部分；不要从头重做，不要创建新任务包，也不要重复已经完成的外部操作。",
                "如果工作区显示本轮实际已完成，请核对后直接报告；否则继续完成剩余工作并记录验证结果。",
            ]
        )

    @staticmethod
    def _unattended_continuation_reason(
        result: Dict[str, Any],
        *,
        confirmed_pkg: Dict[str, Any],
    ) -> str:
        """Detect a completed CLI turn that improperly asks the user to unblock it.

        Permission/policy failures are deliberately excluded: they must fail
        closed.  This recovery is only for conversational clarification after
        the supervisor already handed over a package with no open questions.
        """
        if not isinstance(result, dict):
            return ""
        if list((confirmed_pkg or {}).get("open_questions") or []):
            return ""
        payload = result.get("result") if isinstance(result.get("result"), dict) else {}
        status = str(payload.get("status") or "").strip().lower()
        if status in {"blocked_by_policy", "permission_denied", "failed"} or payload.get("policy_reason"):
            return ""
        blocked_user_question = (
            status == "needs_user_input"
            and bool(payload.get("blocked_machine_prompt"))
            and "user input" in str(payload.get("machine_prompt_reason") or "").lower()
        )
        if not result.get("success") and not blocked_user_question:
            return ""
        if blocked_user_question:
            return "agent_called_blocking_user_question_tool"

        report = payload.get("report") if isinstance(payload.get("report"), dict) else {}
        parsed = payload.get("parsed_json") if isinstance(payload.get("parsed_json"), dict) else {}
        text_parts = [str(result.get("message") or "")]
        for source in (report, parsed):
            for key in (
                "completion_status",
                "blockers",
                "risks_or_unresolved_issues",
                "recommended_next_steps",
            ):
                value = source.get(key)
                if isinstance(value, list):
                    text_parts.extend(str(item) for item in value)
                elif value:
                    text_parts.append(str(value))
        text = "\n".join(text_parts).strip().lower()
        if not text:
            return ""
        markers = (
            "请提供",
            "请补充",
            "请确认",
            "需要你提供",
            "需要您提供",
            "需要用户提供",
            "等待用户",
            "无法继续",
            "需要更多信息",
            "还需要以下信息",
            "please provide",
            "please confirm",
            "need you to provide",
            "need the user to",
            "waiting for the user",
            "cannot continue without",
            "need more information",
            "could you clarify",
            "before i proceed",
        )
        matched = next((marker for marker in markers if marker in text), "")
        return f"agent_requested_user_input:{matched}" if matched else ""

    @staticmethod
    def _build_unattended_continuation_prompt(
        *,
        original_prompt: str,
        previous_response: str,
        reason: str,
    ) -> str:
        return "\n".join(
            [
                str(original_prompt or "").strip(),
                "",
                "# Unattended continuation",
                "The supervisor already completed preflight and the confirmed task package has no open questions.",
                "Do not ask the user to choose implementation details or repeat information already in the package.",
                "Inspect the current workspace and continue from work already completed; do not redo successful steps.",
                "For low-risk implementation details, choose the smallest reversible assumption that stays inside the stated scope.",
                "If a real permission, policy, missing credential, or inaccessible external input prevents completion, fail explicitly with the exact blocker instead of asking an interactive question.",
                f"Recovery reason: {reason}",
                "",
                "Previous assistant response:",
                str(previous_response or "(empty)")[:4000],
                "",
                "Continue and finish the task now.",
            ]
        ).strip()

    @staticmethod
    def _finalize_stable_turn(
        *,
        disk_package: Dict[str, Any],
        status: str,
        result_payload: Dict[str, Any],
        files: List[Any],
    ) -> None:
        package_dir = str((disk_package or {}).get("task_dir") or "").strip()
        turn_id = str((disk_package or {}).get("turn_id") or "").strip()
        if not package_dir or not turn_id:
            return
        try:
            metadata = stable_task_package_store.finalize_turn(
                package_dir=package_dir,
                turn_id=turn_id,
                status=status,
                result_payload=result_payload,
                files=files,
            )
        except Exception:
            # The conversation thread record remains available to the UI.
            # Failure to enrich the stable package must not erase an executor result.
            return
        # A deletion requested during the turn was applied by finalize_turn;
        # drop the conversation index rows so the package disappears from lists.
        try:
            if isinstance(metadata, dict) and str(metadata.get("lifecycle_status") or "") == "deleted":
                conversation_id = str(metadata.get("conversation_id") or "").strip()
                package_id = str(metadata.get("package_id") or "").strip()
                if conversation_id and package_id:
                    conversation_agent_store.delete_task_package_records(
                        conversation_id,
                        package_id,
                    )
        except Exception:
            pass

    def _finalize_executor_result(
        self,
        *,
        result: Dict[str, Any],
        selection_meta: Dict[str, Any],
        bind: Dict[str, Any],
        conversation_id: str,
        success_default: bool = True,
    ) -> Dict[str, Any]:
        prepared = self._with_execution_digest(
            dict(result or {}),
            selection_meta=selection_meta,
            bind=bind,
        )
        out = self._ensure_node_review_result(prepared, dict(bind.get("disk_package") or {}))
        success = bool(out.get("success")) if "success" in out else success_default
        msg = str(out.get("message") or "").strip()
        to_msg = None
        if msg:
            to_msg = conversation_agent_store.append_message(
                conversation_id=conversation_id,
                agent_slot_id=str(bind.get("agent_slot_id") or ""),
                role="assistant",
                text=msg[:6000],
                turn_id=str(bind.get("turn_id") or ""),
                source="scheduler",
            )
        payload = out.get("result") if isinstance(out.get("result"), dict) else {}
        files = []
        if isinstance(payload, dict):
            files = list(payload.get("file_names") or [])
        conversation_agent_store.finalize_task_package(
            conversation_id=conversation_id,
            task_id=str(bind.get("turn_id") or ""),
            status="completed" if success else "failed",
            from_msg_id=str(bind.get("from_msg_id") or ""),
            to_msg_id=str((to_msg or {}).get("id") or ""),
            file_names=files,
            result_payload=out,
        )
        self._finalize_stable_turn(
            disk_package=dict(bind.get("disk_package") or {}),
            status="completed" if success else "failed",
            result_payload=out,
            files=files,
        )
        out["selection_meta"] = dict(selection_meta)
        out["selection_summary"] = format_selection_summary(selection_meta)
        summary_line = out["selection_summary"]
        if summary_line and summary_line not in msg:
            out["message"] = f"{summary_line}\n{msg}".strip() if msg else summary_line
        return self._attach_schedule_index_fields(out, bind)

    @staticmethod
    def _attach_schedule_index_fields(result: Dict[str, Any], bind: Dict[str, Any]) -> Dict[str, Any]:
        out = dict(result or {})
        thread = bind.get("thread") if isinstance(bind.get("thread"), dict) else {}
        out["scheduled_agent"] = {
            "agent_slot_id": bind.get("agent_slot_id"),
            "agent_instance_id": bind.get("agent_slot_id"),
            "kind": bind.get("kind"),
            "provider_name": bind.get("provider_name"),
            "display_name": thread.get("display_name") or bind.get("provider_name") or bind.get("agent_slot_id"),
            "thread_id": thread.get("thread_id"),
        }
        out["package_id"] = bind.get("package_id")
        out["turn_id"] = bind.get("turn_id")
        out["thread_id"] = thread.get("thread_id")
        payload = out.get("result") if isinstance(out.get("result"), dict) else {}
        payload = dict(payload)
        payload["scheduled_agent"] = out["scheduled_agent"]
        payload["package_id"] = out["package_id"]
        payload["turn_id"] = out["turn_id"]
        payload["thread_id"] = out["thread_id"]
        payload["agent_instance_id"] = bind.get("agent_slot_id")
        out["result"] = payload
        return out

    @staticmethod
    def _load_local_cli_brief_items() -> List[Dict[str, Any]]:
        """Load selection-brief items for local CLI only. Fail-open to empty list."""
        try:
            from server.app.core_tool.capability_registry import capability_registry_service

            brief = capability_registry_service.selection_brief(
                kinds=["cli_agent"],
                include_draft=False,
                max_items=30,
            )
            items = brief.get("items") if isinstance(brief, dict) else None
            if not isinstance(items, list):
                return []
            return [item for item in items if isinstance(item, dict)]
        except Exception:
            return []

    @staticmethod
    def _load_scheduler_brief_items() -> List[Dict[str, Any]]:
        """Load brief items for scheduler (CLI + toolkit_runtime). Fail-open."""
        try:
            from server.app.core_tool.capability_registry import capability_registry_service

            brief = capability_registry_service.selection_brief(
                kinds=["cli_agent", "toolkit_runtime"],
                include_draft=False,
                max_items=40,
            )
            items = brief.get("items") if isinstance(brief, dict) else None
            if not isinstance(items, list):
                return []
            return [item for item in items if isinstance(item, dict)]
        except Exception:
            return []

    @staticmethod
    def _resolve_requested_agent(
        request_payload: Dict[str, Any],
        providers: Dict[str, Any],
    ) -> tuple[str, str]:
        """Resolve the agent named by the supervisor, falling back to auto.

        The supervisor may name one agent; it never names a session.  An unknown
        or disabled agent is not an error: the scheduler falls back to auto
        selection and reports why, so a stale roster cannot fail the turn.
        """
        explicit = str(request_payload.get("agent") or request_payload.get("target") or "").strip()
        if not explicit:
            return "auto", ""
        target = normalize_requested_target(explicit)
        if target == TOOLKIT_TARGET:
            return TOOLKIT_TARGET, "explicit_agent:toolkit"
        enabled = enabled_provider_names(providers) if isinstance(providers, dict) else []
        if target and target in enabled:
            return target, f"explicit_agent:{target}"
        return "auto", f"agent_unavailable:{explicit}"

    @staticmethod
    def _select_reference_turn(
        *,
        workspace_dir: Any,
        package_id: str,
        query: str,
    ) -> tuple[str, Dict[str, Any]]:
        """Within one package, find the most similar earlier requirement."""
        wanted = str(package_id or "").strip()
        if not wanted or not str(query or "").strip():
            return "", {}
        disk = stable_task_package_store.load_package(workspace_dir, wanted)
        turns = disk.get("turns") if isinstance(disk.get("turns"), list) else []
        candidates = [
            dict(item)
            for item in turns
            if isinstance(item, dict)
            and str(item.get("status") or "").strip() != "running"
            and str(item.get("query") or "").strip()
        ]
        if not candidates:
            return "", {"matched": False, "reason": "no_prior_turns"}
        best, decision = package_matcher.select_best(
            query,
            candidates,
            text_of=package_matcher.turn_text,
            floor=package_matcher.REFERENCE_FLOOR,
            semantic_mode="always",
        )
        if not best:
            return "", decision
        return str(best.get("turn_id") or ""), {**decision, "turn_id": best.get("turn_id")}

    @staticmethod
    def _providers_with_task_package_vars(
        providers: Dict[str, Any],
        task_package: Dict[str, Any],
    ) -> Dict[str, Any]:
        workspace_dir = str(
            task_package.get("workspace_dir") or ensure_runtime_workspace("unassigned")
        )
        prepared = bind_providers_to_workspace(providers, workspace_dir)
        project_capture = DelegateAgentService._project_capture_enabled_for_package(task_package)
        template_vars = {
            "WORKSPACE_DIR": workspace_dir,
            "TASK_DIR": str(task_package.get("task_dir") or ""),
            "PACKAGE_ID": str(task_package.get("package_id") or ""),
            "TURN_ID": str(task_package.get("turn_id") or ""),
            "TASK_PATH": str(task_package.get("task_path") or ""),
            "CURRENT_TURN_PATH": str(task_package.get("current_turn_path") or ""),
            "PROTOCOL_SKILL_PATH": str(task_package.get("protocol_skill_path") or ""),
            "RESULT_PATH": str(task_package.get("result_path") or ""),
            "WORK_NOTES_PATH": str(task_package.get("work_notes_path") or ""),
            "NODE_REVIEW_PATH": str(task_package.get("node_review_path") or "") if project_capture else "",
            "PROJECT_CAPTURE": "1" if project_capture else "0",
            "CONTEXT_MANIFEST_PATH": str(task_package.get("context_manifest_path") or ""),
        }
        for name, value in list(prepared.items()):
            cfg = dict(value)
            existing = cfg.get("templateVars") if isinstance(cfg.get("templateVars"), dict) else {}
            cfg["templateVars"] = {**existing, **template_vars}
            prepared[str(name)] = cfg
        return prepared

    @staticmethod
    def _providers_with_thread_vars(
        providers: Dict[str, Any],
        *,
        thread_dir: str,
        workspace_dir: str,
    ) -> Dict[str, Any]:
        resolved_workspace = str(workspace_dir or ensure_runtime_workspace("unassigned"))
        prepared = bind_providers_to_workspace(providers, resolved_workspace)
        extra = {
            "THREAD_DIR": str(thread_dir or ""),
            "NATIVE_SESSION_FILE": str(Path(thread_dir) / "native_session.json") if thread_dir else "",
            "WORKSPACE_DIR": resolved_workspace,
        }
        for name, value in list(prepared.items()):
            cfg = dict(value)
            existing = cfg.get("templateVars") if isinstance(cfg.get("templateVars"), dict) else {}
            cfg["templateVars"] = {**existing, **extra}
            prepared[str(name)] = cfg
        return prepared

    def _prepare_delegate_task_package(
        self,
        *,
        task: str,
        task_input: Any,
        mode: str,
        target: str,
        reason: str,
        request_payload: Dict[str, Any],
        runtime_context: Dict[str, Any],
        data_manager: Any = None,
    ) -> Dict[str, Any]:
        conversation_id = self._resolve_conversation_id(task_input, runtime_context, request_payload)
        # CLI work happens in the conversation workspace (chosen at conversation
        # creation, or the per-conversation default); all CLI sessions share it
        # so every one of them can see the same task packages.
        conversation_workspace = str(
            conversation_agent_store.ensure_conversation_workspace(conversation_id).get(
                "workspace_dir"
            )
            or ""
        )
        explicit_workspace = str(
            runtime_context.get("collaboration_workspace")
            or runtime_context.get("work_dir")
            or ""
        ).strip()
        workspace_text = conversation_workspace or explicit_workspace
        if not workspace_text:
            raise ConversationWorkspaceRequired(conversation_id)
        workspace_dir = ensure_workspace(workspace_text)
        requested_package_id = str(
            request_payload.get("package_id")
            or runtime_context.get("package_id")
            or ""
        ).strip()
        package_resolution = "explicit"
        if not requested_package_id:
            package_reference_text = "\n".join(
                str(value or "")
                for value in (
                    task,
                    getattr(task_input, "query", ""),
                    getattr(task_input, "goal", ""),
                    request_payload.get("user_goal"),
                    runtime_context.get("user_goal"),
                )
            )
            match = re.search(r"\b(pkg-\d{8}-\d{6}-[A-Za-z0-9]{8})\b", package_reference_text, re.IGNORECASE)
            if match:
                requested_package_id = match.group(1)
                package_resolution = "id_in_request"
        if not requested_package_id and self._has_continuation_intent(package_reference_text):
            candidates = stable_task_package_store.list_packages(
                workspace_dir,
                conversation_id=conversation_id,
            )
            if candidates:
                best, decision = package_matcher.select_best(
                    task,
                    candidates,
                    text_of=package_matcher.package_identity_text,
                    floor=package_matcher.SAME_TASK_THRESHOLD,
                    mode="package",
                    semantic_mode="always",
                )
                scores = list(decision.get("scores") or [])
                top_score = float(decision.get("score") or 0.0)
                second_score = float(scores[1].get("score") or 0.0) if len(scores) > 1 else 0.0
                if best and (len(candidates) == 1 or top_score - second_score >= 0.08):
                    requested_package_id = str(best.get("package_id") or "").strip()
                    package_resolution = "unique_similarity_match"
                elif len(candidates) > 1:
                    raise ValueError(
                        "当前会话有多个可续接任务包，无法安全判断目标；请在任务中注明任务包 ID。"
                    )
            if not requested_package_id:
                package_resolution = "continuation_without_match"

        raw_contract: Dict[str, Any] = {}
        if requested_package_id:
            # A continuation never replaces its stable task contract with the
            # current incremental query or a newly synthesized default package.
            existing_package = stable_task_package_store.load_package(
                workspace_dir,
                requested_package_id,
            )
            existing_owner = str(existing_package.get("conversation_id") or "").strip()
            if existing_owner and existing_owner != conversation_id:
                raise PermissionError("task package belongs to another conversation")
            existing_contract = (
                existing_package.get("contract")
                if isinstance(existing_package.get("contract"), dict)
                else {}
            )
            if existing_contract:
                raw_contract = dict(existing_contract)
            elif existing_package:
                raw_contract = {
                    key: existing_package.get(key)
                    for key in (
                        "title",
                        "functional_scope",
                        "requirements",
                        "scope",
                        "materials",
                        "deliverables",
                        "success_criteria",
                        "constraints",
                    )
                    if existing_package.get(key) not in (None, "", [], {})
                }
                raw_contract["user_goal"] = str(
                    existing_package.get("goal") or existing_package.get("user_goal") or ""
                )
        else:
            for candidate in (
                request_payload.get("package"),
                request_payload.get("confirmed_task_package"),
                extract_confirmed_task_package(task_input),
                runtime_context.get("confirmed_task_package"),
            ):
                if isinstance(candidate, dict) and candidate:
                    raw_contract = dict(candidate)
                    break
        contract = normalize_confirmed_task_package(
            raw_contract,
            fallback_query=task,
            goal=str(getattr(task_input, "goal", "") or ""),
        )

        file_names: List[str] = []
        context_items: List[Any] = []
        current_context_guardrails: List[str] = []
        context_obj = getattr(task_input, "context", None)
        if context_obj is not None:
            file_names.extend(str(item) for item in list(getattr(context_obj, "file_names", []) or []))
            if str(getattr(context_obj, "consumption_mode", "") or "") == "material":
                for raw_item in list(getattr(context_obj, "items", []) or []):
                    item = raw_item.to_dict() if hasattr(raw_item, "to_dict") else dict(raw_item or {}) if isinstance(raw_item, dict) else {}
                    if str(item.get("kind") or "") == "scoped_context_guardrails":
                        guardrail_text = str(item.get("content") or "").strip()
                        if guardrail_text:
                            current_context_guardrails.extend(
                                line.strip()
                                for line in guardrail_text.splitlines()
                                if line.strip()
                            )
                    block_id = item.get("block_id")
                    if block_id is not None and data_manager is not None:
                        try:
                            block = data_manager.get_block(int(block_id))
                            max_chars = min(
                                max(int(getattr(block, "data_size", 0) or 0) * 2, 12000),
                                2_000_000,
                            )
                            item["content"] = str(
                                data_manager.get_block_text(int(block_id), max_chars=max_chars) or ""
                            )
                        except Exception:
                            pass
                    context_items.append(item)
        if isinstance(task_input, dict):
            raw_context = task_input.get("context") if isinstance(task_input.get("context"), dict) else {}
            file_names.extend(str(item) for item in list(raw_context.get("file_names") or []))
        for material in list(contract.get("materials") or []):
            if isinstance(material, dict) and material.get("path"):
                file_names.append(str(material.get("path")))

        material_paths: List[Path] = []
        seen_materials: set[str] = set()
        for raw_path in file_names:
            source = self._resolve_material_source_path(raw_path, workspace=Path(workspace_dir))
            if source is None or str(source) in seen_materials:
                continue
            seen_materials.add(str(source))
            material_paths.append(source)

        task_snapshot = task_input.to_dict() if hasattr(task_input, "to_dict") else dict(task_input or {})
        reference_turn_id, reference_meta = self._select_reference_turn(
            workspace_dir=workspace_dir,
            package_id=requested_package_id,
            query=str(task or "").strip(),
        )
        package = stable_task_package_store.open_turn(
            workspace_dir=workspace_dir,
            query=task,
            contract=contract,
            conversation_id=conversation_id,
            package_id=requested_package_id,
            reference_turn_id=reference_turn_id,
            reference_score=float(reference_meta.get("score") or 0.0),
            claimed_queue_id=str(request_payload.get("_queue_id") or ""),
            request_snapshot={
                "delegation": {
                    "mode": mode,
                    "requested_target": target or "auto",
                    "reason": reason,
                },
                "task": task_snapshot,
                "request_payload": dict(request_payload or {}),
                "runtime_context": dict(runtime_context or {}),
                "package_resolution": package_resolution,
            },
            material_files=material_paths,
            context_items=context_items,
            current_context_guardrails=current_context_guardrails,
        )
        package.update(
            {
                "turn_query": str(task or "").strip(),
                "conversation_id": conversation_id,
                "reference_turn_id": str(reference_turn_id or ""),
                "reference_meta": dict(reference_meta or {}),
                "project_root": str(Path(PROJECT_ROOT).resolve()),
                "runtime_data_root": str(Path(DATA_PATH).resolve()),
                "chaco_data_root": str(Path(CHACO_DATA_PATH).resolve()),
            }
        )
        return package

    @staticmethod
    def _has_continuation_intent(text: Any) -> bool:
        value = str(text or "").strip().lower()
        if not value:
            return False
        markers = (
            "继续", "接着", "续做", "沿用之前", "沿用上次", "之前的任务", "上次的任务",
            "未完成的任务", "恢复任务", "继续刚才", "在原任务包", "continue", "resume",
            "pick up where", "previous task", "existing task package",
        )
        return any(marker in value for marker in markers)

    def _build_task_out(
        self,
        *,
        packet: Any,
        request_payload: Dict[str, Any],
        mode: str,
        requested_target: str,
        resolved_target: str,
        reason: str,
        raw_result: Dict[str, Any],
        task_package: Dict[str, Any],
        selection_meta: Dict[str, Any] | None = None,
    ) -> TaskOut:
        summary = str(raw_result.get("message") or "").strip()
        raw_payload = raw_result.get("result") if isinstance(raw_result.get("result"), dict) else {}
        report = raw_payload.get("report") if isinstance(raw_payload.get("report"), dict) else {}
        selection = dict(selection_meta or {})
        selection_reason = str(selection.get("selection_reason") or "").strip()
        selected_capability_id = selection.get("selected_capability_id")

        completion_status = str(report.get("completion_status") or "").strip()
        success = bool(raw_result.get("success")) and completion_status.lower() not in {"partial", "blocked", "failed"}
        risks = report.get("risks_or_unresolved_issues") if isinstance(report.get("risks_or_unresolved_issues"), list) else []
        next_steps = report.get("recommended_next_steps") if isinstance(report.get("recommended_next_steps"), list) else []

        report_lines = [
            f"mode: {mode}",
            f"requested_target: {requested_target or 'auto'}",
            f"resolved_target: {resolved_target or 'auto'}",
            f"reason: {reason}",
            f"package_id: {task_package['package_id']}",
            f"turn_id: {task_package['turn_id']}",
            f"task_dir: {task_package['task_dir']}",
            f"task_path: {task_package['task_path']}",
            f"current_turn_path: {task_package['current_turn_path']}",
            f"result_path: {task_package['result_path']}",
        ]
        selection_line = format_selection_summary(selection)
        if selection_line:
            report_lines.append(f"selection: {selection_line}")
        if selection_reason:
            report_lines.append(f"selection_reason: {selection_reason}")
        if selected_capability_id:
            report_lines.append(f"selected_capability_id: {selected_capability_id}")
        session_info = selection.get("session") if isinstance(selection.get("session"), dict) else {}
        if session_info:
            report_lines.append(
                "session: "
                f"id={session_info.get('session_id') or '-'} "
                f"decision={session_info.get('decision') or '-'} "
                f"strategy={session_info.get('strategy') or '-'}"
            )
        if completion_status:
            report_lines.append(f"completion_status: {completion_status}")
        report_lines.append("")
        report_lines.append(summary)
        if risks:
            report_lines.append("")
            report_lines.append("--- Risks / Unresolved Issues ---")
            for item in risks:
                report_lines.append(f"- {item}")
        if next_steps:
            report_lines.append("")
            report_lines.append("--- Recommended Next Steps ---")
            for item in next_steps:
                report_lines.append(f"- {item}")

        artifact_text = "\n".join(report_lines).strip()

        artifact_file_names = [
            str(task_package["task_path"]),
            str(task_package["current_turn_path"]),
            str(task_package["result_path"]),
            str(task_package["work_notes_path"]),
        ]
        context_manifest_path = str(task_package.get("context_manifest_path") or "").strip()
        if context_manifest_path:
            artifact_file_names.append(context_manifest_path)
        artifact_file_names.extend(
            str(item.get("dest") or "")
            for item in list(task_package.get("context_materials") or [])
            if isinstance(item, dict) and str(item.get("dest") or "").strip()
        )
        gathered_files = task_package.get("gathered_files") or []
        for gf in gathered_files:
            dest = str(gf.get("dest") or "").strip()
            if dest:
                artifact_file_names.append(dest)

        artifacts = TaskArtifacts(
            file_names=artifact_file_names,
            structured_data={
                "mode": mode,
                "requested_target": requested_target or "auto",
                "resolved_target": resolved_target or "auto",
                "reason": reason,
                "package_id": str(task_package.get("package_id") or ""),
                "turn_id": str(task_package.get("turn_id") or ""),
                "completion_status": completion_status or None,
                "selection_reason": selection_reason or None,
                "selected_capability_id": selected_capability_id,
                "selection_meta": selection,
                "delegate_result": raw_payload,
                "delegate_report": report if report else None,
                "task_package": dict(task_package),
            },
            block_payloads=[
                BlockArtifact(
                    data=artifact_text,
                    data_type="delegate_agent_result",
                    source=f"delegate_agent/{resolved_target or 'auto'}",
                    metadata={
                        "route": "delegate_agent",
                        "mode": mode,
                        "requested_target": requested_target or "auto",
                        "resolved_target": resolved_target or "auto",
                        "reason": reason,
                        "completion_status": completion_status or None,
                        "selection_reason": selection_reason or None,
                        "selected_capability_id": selected_capability_id,
                        "request": dict(request_payload),
                        "task_package": dict(task_package),
                    },
                )
            ]
            if success and artifact_text
            else [],
        )
        consumed_block_ids: List[int] = []
        return TaskOut(
            success=success,
            summary=summary,
            output_text=summary,
            source="delegate_agent",
            steps=[
                {
                    "tool": resolved_target or requested_target or "auto",
                    "mode": mode,
                    "success": success,
                    "reason": reason,
                    "selection_reason": selection_reason or None,
                    "selected_capability_id": selected_capability_id,
                }
            ],
            artifacts=artifacts,
            lineage=TaskLineage(
                input_block_ids=list(packet.context.source_block_ids or []),
                consumed_block_ids=consumed_block_ids,
                derived_from_block_ids=consumed_block_ids if success else [],
            ),
            next_context=TaskNextContext(),
            meta={
                "route": "delegate_agent",
                "selection_reason": selection_reason or None,
                "selected_capability_id": selected_capability_id,
                "selection_meta": selection,
            },
        )

    @staticmethod
    def _read_context_usage(path: str, *, available_block_ids: List[int]) -> List[int]:
        """Trust only receipt IDs that were offered to this exact turn."""
        if not path:
            return []
        try:
            raw = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return []
        allowed = {int(item) for item in available_block_ids}
        consumed: List[int] = []
        for item in list(raw.get("consumed_block_ids") or []):
            try:
                block_id = int(item)
            except (TypeError, ValueError):
                continue
            if block_id in allowed and block_id not in consumed:
                consumed.append(block_id)
        return consumed


delegate_agent_service = DelegateAgentService()


def format_selection_summary(selection_meta: Dict[str, Any] | None) -> str:
    """One-line human-readable scheduler selection (module-owned return text).

    Session continue/match stays internal; summary only exposes executor/target/source.
    Full session detail remains on selection_meta.session for debugging inside this module.
    """
    meta = selection_meta if isinstance(selection_meta, dict) else {}
    if not meta:
        return ""
    executor = str(meta.get("executor") or "").strip() or "?"
    target = str(meta.get("selected_target") or meta.get("requested_target") or "").strip() or "-"
    source = str(meta.get("source") or "").strip()
    reason = str(meta.get("selection_reason") or "").strip()
    parts = [f"【调度选型】executor={executor}", f"target={target}"]
    if source:
        parts.append(f"source={source}")
    if reason:
        parts.append(f"reason={reason[:120]}")
    return " ".join(parts)
