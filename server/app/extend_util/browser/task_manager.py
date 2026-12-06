import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, Optional

from server.app.extend_util.browser.browser_agent import BrowserUseAgent


class BrowserUseTaskManager:
    def __init__(self, *, agent: Optional[BrowserUseAgent] = None, max_workers: int = 1) -> None:
        self.agent = agent or BrowserUseAgent()
        self.executor = ThreadPoolExecutor(max_workers=max_workers)
        self.tasks: Dict[str, Dict[str, Any]] = {}
        self.lock = threading.Lock()
        self.data_lock = threading.Lock()

    def submit_task(self, task: Dict[str, Any], data_manager: Optional[Any]) -> str:
        task_id = self._generate_task_id()
        payload = dict(task)
        payload["task_id"] = task_id
        with self.lock:
            self.tasks[task_id] = {
                "status": "queued",
                "submitted_at": time.time(),
                "error": None,
                "result": None,
            }
        self.executor.submit(self._run_task, task_id, payload, data_manager)
        return task_id

    def get_status(self, task_id: str) -> Dict[str, Any]:
        with self.lock:
            return dict(self.tasks.get(task_id, {"status": "unknown"}))

    def _run_task(self, task_id: str, task: Dict[str, Any], data_manager: Optional[Any]) -> None:
        with self.lock:
            self.tasks[task_id]["status"] = "running"
            self.tasks[task_id]["started_at"] = time.time()
        try:
            result = self.agent.run(task, data_manager, self.data_lock)
            with self.lock:
                self.tasks[task_id]["status"] = "completed"
                self.tasks[task_id]["finished_at"] = time.time()
                self.tasks[task_id]["result"] = result
        except Exception as exc:
            with self.lock:
                self.tasks[task_id]["status"] = "failed"
                self.tasks[task_id]["finished_at"] = time.time()
                self.tasks[task_id]["error"] = str(exc)
            self.agent._add_block(
                data_manager,
                self.data_lock,
                data={
                    "task_id": task_id,
                    "error": str(exc),
                    "timestamp": time.time(),
                },
                data_type="browser_use.error",
                source="browser_use.task_manager",
                metadata={"task_id": task_id},
            )

    def _generate_task_id(self) -> str:
        return f"browseruse-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"


browser_use_task_manager = BrowserUseTaskManager()
