import os
from collections import deque
from concurrent.futures import Future
from contextlib import contextmanager
import threading
import time as _time
import uuid
from server.app.core_tool.core.main_manager.memory_identity import normalize_conversation_id
from server.app.core_tool.core.message_cache import chat_message_scope, message_cache_manager
from server.app.core_tool.core.system_state import system_state
from server.app.core_tool.core.task_processor import TaskProcessor


class _TaskProcessorDispatchQueue:
    """Pick the oldest runnable request. A busy conversation never occupies a waiting worker."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._ready = threading.Condition()
        self._started = False
        self._threads = []
        self._max_workers = max(1, int(os.getenv("CHACO_TASK_PROCESSOR_WORKERS") or "4"))
        self._capacity = max(1, int(os.getenv("CHACO_TASK_PROCESSOR_QUEUE_SIZE") or "16"))
        self._queue = deque()
        self._busy = set()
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
        self, *, user_text: str, cache_key: str, conversation_id: str | None = None,
        message_meta: dict | None = None, request_id: str | None = None,
    ) -> dict:
        self.start()
        request_id = request_id or uuid.uuid4().hex
        task = {
            "request_id": request_id, "cancel": threading.Event(),
            "user_text": user_text, "cache_key": cache_key,
            "conversation_id": normalize_conversation_id(conversation_id),
            "message_meta": dict(message_meta or {}),
        }
        with self._ready:
            if self._queued_count() >= self._capacity:
                self._rejected_total += 1
                return {"accepted": False, "status": "rejected", "error": "queue_full"}
            self._queue.append(task)
            self._pending[request_id] = task
            self._accepted_total += 1
            self._last_submitted_at = _time.time()
            self._ready.notify_all()
            return {"accepted": True, "request_id": request_id, "status": "queued",
                    "queued_tasks": self._queued_count()}

    def _queued_count(self):
        return len(self._pending) - self._active_tasks

    def run_scheduled(self, conversation_id: str, callback):
        """Join the same FIFO as home chat without consuming a public queue slot."""
        self.start()
        result = Future()
        with self._ready:
            self._queue.append({"conversation_id": normalize_conversation_id(conversation_id),
                                "wake": callback, "future": result})
            self._ready.notify_all()
        return result.result()

    @contextmanager
    def reserve_idle(self, conversation_id):
        """Do not let a context reset race a running or already queued turn."""
        cid = normalize_conversation_id(conversation_id)
        with self._ready:
            idle = cid not in self._busy and not any(t["conversation_id"] == cid for t in self._queue)
            if idle:
                self._busy.add(cid)
        try:
            yield idle
        finally:
            if idle:
                with self._ready:
                    self._busy.remove(cid)
                    self._ready.notify_all()

    def is_pending(self, request_id: str, cache_key: str, conversation_id: str) -> bool:
        cid = normalize_conversation_id(conversation_id)
        with self._ready:
            task = self._pending.get(request_id)
            return bool(task and task["cache_key"] == cache_key and task["conversation_id"] == cid)

    def cancel(self, request_id: str, cache_key: str, conversation_id: str) -> bool:
        cid = normalize_conversation_id(conversation_id)
        with self._ready:
            task = self._pending.get(request_id)
            if not task or task["cache_key"] != cache_key or task["conversation_id"] != cid:
                return False
            task["cancel"].set()
            if task.get("started"):
                return True
            self._queue.remove(task)
            self._pending.pop(request_id)
            self._ready.notify_all()
        with chat_message_scope(cache_key, cid, request_id):
            message_cache_manager.add_message(cache_key, {
                "type": "message", "role": "ai", "response_state": "failed",
                "content": "已取消排队，本轮未开始执行。",
            })
        return True

    def _take(self):
        with self._ready:
            while True:
                for index, task in enumerate(self._queue):
                    cid = task["conversation_id"]
                    if cid in self._busy:
                        continue
                    del self._queue[index]
                    self._busy.add(cid)
                    if "wake" not in task:
                        task["started"] = True
                        self._active_tasks += 1
                    return task
                self._ready.wait()

    def _worker_loop(self) -> None:
        while True:
            task = self._take()
            cid = task["conversation_id"]
            error = None
            try:
                if "wake" in task:
                    task["future"].set_result(task["wake"]())
                else:
                    with chat_message_scope(task["cache_key"], cid, task["request_id"]):
                        _run_task_processor(
                            task["user_text"], task["cache_key"], cid,
                            message_meta=task["message_meta"], cancel_event=task["cancel"],
                        )
            except Exception as exc:
                error = str(exc)
                if "wake" in task:
                    task["future"].set_exception(exc)
            finally:
                with self._ready:
                    self._busy.remove(cid)
                    if "wake" not in task:
                        self._pending.pop(task["request_id"])
                        self._active_tasks -= 1
                        self._last_finished_at = _time.time()
                        if error is None:
                            self._completed_total += 1
                        else:
                            self._failed_total += 1
                            self._last_error = error
                    self._ready.notify_all()

    def get_stats(self) -> dict:
        with self._ready:
            queue_size = self._queued_count()
            active_tasks = self._active_tasks
            return {
                "started": self._started,
                "max_workers": self._max_workers,
                "queue_capacity": self._capacity,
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
    output = False
    try:
        system_state.activate("running")
        try:
            message_cache_manager.add_message(
                cache_key,
                {"type": "status", "status": "task_start"},
            )
        except Exception:
            pass
        TaskProcessor().process_task(
            user_text, cache_key=cache_key, conversation_id=conversation_id,
            message_meta=message_meta, cancel_event=cancel_event,
        )
        output = True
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
                    "type": "error",
                    "step": 0,
                },
            )
        except Exception:
            pass
        raise
    finally:
        system_state.deactivate("running")
        if output:
            timer = threading.Timer(3.6, system_state.deactivate, args=("output",))
            timer.daemon = True
            timer.start()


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
    request_id = uuid.uuid4().hex
    with chat_message_scope(cache_key, normalized_conversation_id, request_id):
        return _submit_chat(say_text, client_type, client_id, normalized_conversation_id,
                            message_meta, cache_key, request_id)


def _submit_chat(say_text, client_type, client_id, normalized_conversation_id,
                 message_meta, cache_key, request_id):
    message_cache_manager.add_message(
        cache_key,
        {"role": "user", "content": say_text, "type": "message"},
    )
    message_cache_manager.add_message(
        cache_key,
        {"role": "system", "content": "正在规划任务...", "type": "system"},
    )

    submit_result = task_processor_dispatch_queue.submit(
        request_id=request_id,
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
