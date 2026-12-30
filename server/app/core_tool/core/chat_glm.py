import os
import queue
import threading
import time as _time
import uuid
from server.app.core_tool.core.main_manager.memory_identity import normalize_conversation_id
from server.app.core_tool.core.message_cache import message_cache_manager
from server.app.core_tool.core.system_state import system_state
from server.app.core_tool.core.task_processor import task_processor

# TaskProcessor is stateful (think_pool/data_manager). Serialize runs per process.
_task_processor_lock = threading.Lock()
class _TaskProcessorDispatchQueue:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._stats_lock = threading.Lock()
        self._started = False
        self._threads = []
        self._max_workers = max(1, int(os.getenv("CHACO_TASK_PROCESSOR_WORKERS", "1") or "1"))
        self._queue: queue.Queue[dict] = queue.Queue(
            maxsize=max(1, int(os.getenv("CHACO_TASK_PROCESSOR_QUEUE_SIZE", "16") or "16"))
        )
        self._pending = {}
        self._active_tasks = 0
        self._accepted_total = 0
        self._completed_total = 0
        self._failed_total = 0
        self._rejected_total = 0
        self._last_submitted_at = 0.0
        self._last_finished_at = 0.0
        self._last_error = ""

    def start(self) -> None:
        if self._started:
            return
        with self._lock:
            if self._started:
                return
            for index in range(self._max_workers):
                thread = threading.Thread(
                    target=self._worker_loop,
                    name=f"task-processor-dispatch-{index + 1}",
                    daemon=True,
                )
                thread.start()
                self._threads.append(thread)
            self._started = True

    def submit(
        self,
        *,
        user_text: str,
        cache_key: str,
        conversation_id: str | None = None,
        message_meta: dict | None = None,
    ) -> dict:
        self.start()
        request_id = uuid.uuid4().hex
        task = {
            "request_id": request_id,
            "cancel": threading.Event(),
            "user_text": user_text,
            "cache_key": cache_key,
            "conversation_id": conversation_id,
            "message_meta": dict(message_meta or {}),
            "submitted_at": _time.time(),
        }
        try:
            with self._stats_lock:
                self._queue.put_nowait(task)
                self._pending[request_id] = task
        except queue.Full:
            with self._stats_lock:
                self._rejected_total += 1
            return {"accepted": False, "status": "rejected", "error": "queue_full"}
        with self._stats_lock:
            self._accepted_total += 1
            self._last_submitted_at = task["submitted_at"]
        return {
            "accepted": True,
            "request_id": request_id,
            "status": "queued",
            "queued_tasks": self._queue.qsize(),
        }

    def cancel(self, request_id: str, cache_key: str, conversation_id: str) -> bool:
        with self._stats_lock:
            task = self._pending.get(request_id)
            if not task or task["cache_key"] != cache_key or task["conversation_id"] != conversation_id:
                return False
            if task["cancel"].is_set():
                return True
            task["cancel"].set()
            started = task.get("started")
        if not started:
            message_cache_manager.add_message(cache_key, {
                "type": "message", "role": "ai", "response_state": "failed",
                "content": "已取消排队，本轮未开始执行。",
            })
        return True

    def _worker_loop(self) -> None:
        while True:
            task = self._queue.get()
            with self._stats_lock:
                if task["cancel"].is_set():
                    self._pending.pop(task["request_id"], None)
                    self._queue.task_done()
                    continue
                task["started"] = True
                self._active_tasks += 1
            try:
                _run_task_processor(
                    str(task.get("user_text") or ""),
                    str(task.get("cache_key") or ""),
                    task.get("conversation_id"),
                    message_meta=task.get("message_meta"),
                    cancel_event=task["cancel"],
                )
                with self._stats_lock:
                    self._completed_total += 1
                    self._last_finished_at = _time.time()
            except Exception as exc:
                with self._stats_lock:
                    self._failed_total += 1
                    self._last_finished_at = _time.time()
                    self._last_error = str(exc)
            finally:
                with self._stats_lock:
                    self._pending.pop(task["request_id"], None)
                    self._active_tasks = max(0, self._active_tasks - 1)
                self._queue.task_done()

    def get_stats(self) -> dict:
        with self._stats_lock:
            queue_size = self._queue.qsize()
            active_tasks = self._active_tasks
            return {
                "started": self._started,
                "max_workers": self._max_workers,
                "queue_capacity": self._queue.maxsize,
                "queue_size": queue_size,
                "active_tasks": active_tasks,
                "inflight_tasks": queue_size + active_tasks,
                "accepted_total": self._accepted_total,
                "completed_total": self._completed_total,
                "failed_total": self._failed_total,
                "rejected_total": self._rejected_total,
                "last_submitted_at": self._last_submitted_at or None,
                "last_finished_at": self._last_finished_at or None,
                "last_error": self._last_error or None,
            }


task_processor_dispatch_queue = _TaskProcessorDispatchQueue()


def get_task_processor_dispatch_stats() -> dict:
    return task_processor_dispatch_queue.get_stats()


def _handle_task_submission_rejected(cache_key: str, error_code: str) -> None:
    message = "当前任务队列繁忙，请稍后重试。"
    if str(error_code or "").strip() == "queue_full":
        message = "任务队列已满，请稍后再试。"
    try:
        message_cache_manager.add_message(
            cache_key,
            {
                "type": "status",
                "status": "task_error",
                "message": message,
                "error_code": error_code,
            },
        )
        message_cache_manager.add_message(
            cache_key,
            {
                "role": "ai",
                "content": message,
                "type": "system",
                "step": 0,
            },
        )
    except Exception:
        pass

def _run_task_processor(
    user_text: str,
    cache_key: str,
    conversation_id: str | None = None,
    message_meta: dict | None = None,
    cancel_event: threading.Event | None = None,
) -> None:
    try:
        system_state.activate("running")
        try:
            message_cache_manager.add_message(
                cache_key,
                {"type": "status", "status": "task_start"},
            )
        except Exception:
            pass
        with _task_processor_lock:
            task_processor.process_task(
                user_text,
                cache_key=cache_key,
                conversation_id=conversation_id,
                message_meta=message_meta,
                cancel_event=cancel_event,
            )
        system_state.activate("output")
        try:
            message_cache_manager.add_message(
                cache_key,
                {"type": "status", "status": "task_end"},
            )
        except Exception:
            pass
    except Exception as exc:
        try:
            message_cache_manager.add_message(
                cache_key,
                {
                    "type": "status",
                    "status": "task_error",
                    "message": str(exc),
                },
            )
            message_cache_manager.add_message(
                cache_key,
                {
                    "role": "ai",
                    "content": f"错误: 任务执行失败: {exc}",
                    "type": "system",
                    "step": 0,
                },
            )
        except Exception:
            pass
    finally:
        def _clear_output() -> None:
            _time.sleep(3.6)
            system_state.deactivate("output")
            system_state.deactivate("running")

        threading.Thread(target=_clear_output, daemon=True).start()
def give_chat(
    say_text,
    client_type=None,
    client_id=None,
    conversation_id=None,
    message_meta=None,
):
    """Submit every conversation message to the task processor queue."""
    if client_id is None:
        client_id = str(uuid.uuid4())
    if client_type is None:
        client_type = "web"
    normalized_conversation_id = normalize_conversation_id(conversation_id)
    cache_key = f"{client_type}_{client_id}"
    message_cache_manager.add_message(
        cache_key,
        {"role": "user", "content": say_text, "type": "message"},
    )
    message_cache_manager.add_message(
        cache_key,
        {"role": "system", "content": "正在规划任务...", "type": "system"},
    )

    submit_result = task_processor_dispatch_queue.submit(
        user_text=say_text,
        cache_key=cache_key,
        conversation_id=normalized_conversation_id,
        message_meta=message_meta,
    )
    task_status = str(submit_result.get("status") or "")
    task_error = str(submit_result.get("error") or "")
    if submit_result.get("accepted"):
        try:
            message_cache_manager.add_message(
                cache_key,
                {
                    "type": "status",
                    "status": "task_queued",
                    "queued_tasks": submit_result.get("queued_tasks"),
                },
            )
        except Exception:
            pass
    else:
        _handle_task_submission_rejected(cache_key, task_error)

    response = {
        "content": "",
        "client_id": client_id,
        "client_type": client_type,
        "conversation_id": normalized_conversation_id,
        "memory_refs": [],
        "task_status": task_status or "unknown",
        "request_id": submit_result.get("request_id"),
    }
    if task_error:
        response["task_error"] = task_error
    return response
