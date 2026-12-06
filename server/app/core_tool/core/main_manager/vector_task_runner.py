from __future__ import annotations

import logging
import os
import queue
import threading
import time
import uuid
from collections import OrderedDict
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


class VectorTaskRunner:
    """Run heavy vector-related write tasks outside request threads."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._started = False
        self._threads: List[threading.Thread] = []
        self._max_workers = max(1, int(os.getenv("CHACO_VECTOR_TASK_WORKERS", "1") or "1"))
        self._queue: queue.Queue[Dict[str, Any]] = queue.Queue(
            maxsize=max(1, int(os.getenv("CHACO_VECTOR_TASK_QUEUE_SIZE", "256") or "256"))
        )
        self._status_limit = max(32, int(os.getenv("CHACO_VECTOR_TASK_STATUS_LIMIT", "512") or "512"))
        self._statuses: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
        self._status_lock = threading.Lock()

    def start(self) -> None:
        if self._started:
            return
        with self._lock:
            if self._started:
                return
            for index in range(self._max_workers):
                thread = threading.Thread(
                    target=self._worker_loop,
                    name=f"vector-task-runner-{index + 1}",
                    daemon=True,
                )
                thread.start()
                self._threads.append(thread)
            self._started = True
            logger.info("Vector task runner started with %s worker(s)", self._max_workers)

    def _remember_status(self, task_id: str, payload: Dict[str, Any]) -> None:
        with self._status_lock:
            self._statuses[task_id] = dict(payload)
            self._statuses.move_to_end(task_id)
            while len(self._statuses) > self._status_limit:
                self._statuses.popitem(last=False)

    def _mark_status(self, task_id: str, **updates: Any) -> None:
        with self._status_lock:
            current = dict(self._statuses.get(task_id) or {})
            current.update(updates)
            self._statuses[task_id] = current
            self._statuses.move_to_end(task_id)

    def get_status(self, task_id: str) -> Optional[Dict[str, Any]]:
        with self._status_lock:
            status = self._statuses.get(str(task_id or "").strip())
            return dict(status) if isinstance(status, dict) else None

    def _submit(self, task_type: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        self.start()
        task_id = uuid.uuid4().hex
        task = {
            "task_id": task_id,
            "task_type": str(task_type or "").strip(),
            "payload": dict(payload or {}),
            "submitted_at": time.time(),
        }
        try:
            self._queue.put_nowait(task)
        except queue.Full:
            logger.warning("Vector task queue is full, reject task type=%s", task_type)
            self._remember_status(
                task_id,
                {
                    "task_id": task_id,
                    "task_type": task_type,
                    "status": "rejected",
                    "error": "queue_full",
                    "submitted_at": task["submitted_at"],
                },
            )
            return {"accepted": False, "task_id": task_id, "status": "rejected", "error": "queue_full"}

        self._remember_status(
            task_id,
            {
                "task_id": task_id,
                "task_type": task_type,
                "status": "queued",
                "submitted_at": task["submitted_at"],
            },
        )
        return {"accepted": True, "task_id": task_id, "status": "queued"}

    def submit_file_summary_refresh(self, file_path: str, *, force_refresh: bool = False) -> Dict[str, Any]:
        file_path = str(file_path or "").strip().replace("\\", "/")
        if not file_path:
            return {"accepted": False, "status": "rejected", "error": "missing_file_path"}
        return self._submit(
            "file_summary_refresh",
            {
                "file_path": file_path,
                "force_refresh": bool(force_refresh),
            },
        )

    def submit_file_summary_delete(self, file_paths: List[str]) -> Dict[str, Any]:
        normalized = list(
            dict.fromkeys(
                str(value or "").strip().replace("\\", "/")
                for value in (file_paths or [])
                if str(value or "").strip()
            )
        )
        if not normalized:
            return {"accepted": False, "status": "rejected", "error": "missing_file_paths"}
        return self._submit("file_summary_delete", {"file_paths": normalized[:500]})

    def submit_knowledge_base_documents(self, kb_id: str, documents: List[Dict[str, Any]]) -> Dict[str, Any]:
        from server.app.runtime import is_knowledge_base_enabled

        if not is_knowledge_base_enabled():
            return {"accepted": False, "status": "disabled", "error": "knowledge_base_disabled"}
        kb_id = str(kb_id or "").strip()
        safe_documents = [dict(item) for item in (documents or []) if isinstance(item, dict)]
        if not kb_id:
            return {"accepted": False, "status": "rejected", "error": "missing_kb_id"}
        if not safe_documents:
            return {"accepted": False, "status": "rejected", "error": "missing_documents"}
        return self._submit(
            "knowledge_base_documents",
            {
                "kb_id": kb_id,
                "documents": safe_documents,
            },
        )

    def submit_entity_vector_refresh(self, entity_doc_id: Any) -> Dict[str, Any]:
        try:
            normalized_id = int(entity_doc_id)
        except Exception:
            return {"accepted": False, "status": "rejected", "error": "invalid_entity_doc_id"}
        if normalized_id <= 0:
            return {"accepted": False, "status": "rejected", "error": "invalid_entity_doc_id"}
        return self._submit(
            "entity_vector_refresh",
            {
                "entity_doc_id": normalized_id,
            },
        )

    def _worker_loop(self) -> None:
        while True:
            task = self._queue.get()
            task_id = str(task.get("task_id") or "").strip()
            task_type = str(task.get("task_type") or "").strip()
            started_at = time.time()
            self._mark_status(task_id, status="running", started_at=started_at)
            try:
                self._run_task(task_type, dict(task.get("payload") or {}))
                self._mark_status(
                    task_id,
                    status="completed",
                    finished_at=time.time(),
                    duration_ms=int((time.time() - started_at) * 1000),
                )
            except Exception as exc:
                logger.exception("Vector background task failed: type=%s", task_type)
                self._mark_status(
                    task_id,
                    status="failed",
                    error=str(exc),
                    finished_at=time.time(),
                    duration_ms=int((time.time() - started_at) * 1000),
                )
            finally:
                self._queue.task_done()

    def _run_task(self, task_type: str, payload: Dict[str, Any]) -> None:
        if task_type == "file_summary_refresh":
            from server.app.core_tool.file.chaco_file_manager import chaco_manager

            chaco_manager._ensure_file_summary_record(
                str(payload.get("file_path") or "").strip(),
                force_refresh=bool(payload.get("force_refresh")),
            )
            return

        if task_type == "file_summary_delete":
            from server.app.core_tool.core.main_manager.vector_store import file_vector_store
            from server.app.core_tool.file.chaco_file_manager import chaco_manager
            from server.app.core_tool.file.file_summary_manager import file_summary_manager

            for file_path in payload.get("file_paths") or []:
                normalized = str(file_path or "").strip().replace("\\", "/")
                if not normalized:
                    continue
                # A user may restore a trashed file before this queued task runs.
                # In that case the restored summary/index must win the race.
                if file_summary_manager.get_summary(normalized):
                    continue
                try:
                    abs_path, _ = chaco_manager.normalize_path(normalized)
                    if abs_path.exists():
                        continue
                except Exception:
                    pass
                file_vector_store.delete_file_summary(normalized)
            return

        if task_type == "knowledge_base_documents":
            from server.app.core_tool.core.main_manager.vector_store import knowledge_base_store

            kb_id = str(payload.get("kb_id") or "").strip()
            documents = [dict(item) for item in (payload.get("documents") or []) if isinstance(item, dict)]
            if not knowledge_base_store.add_documents(kb_id, documents):
                raise RuntimeError(f"failed_to_add_documents:{kb_id}")
            return

        if task_type == "entity_vector_refresh":
            from server.app.core_tool.core.tinydb_util import db_manager

            entity_doc_id = int(payload.get("entity_doc_id"))
            db_manager.update_entity_vector_after_attribute_change(entity_doc_id)
            return

        raise ValueError(f"unsupported_task_type:{task_type}")


vector_task_runner = VectorTaskRunner()
