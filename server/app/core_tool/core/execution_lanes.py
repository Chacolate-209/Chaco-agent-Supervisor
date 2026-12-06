from __future__ import annotations

import asyncio
import os
import queue
import threading
import time
from concurrent.futures import Future
from functools import partial
from typing import Any, Callable, TypeVar

T = TypeVar("T")


class RejectedExecutionError(RuntimeError):
    def __init__(self, lane_name: str, error_code: str, stats: dict[str, Any] | None = None) -> None:
        self.lane_name = str(lane_name or "").strip() or "unknown"
        self.error_code = str(error_code or "").strip() or "rejected"
        self.stats = dict(stats or {})
        super().__init__(f"{self.lane_name}:{self.error_code}")


class _ExecutionLane:
    def __init__(self, *, lane_name: str, max_workers: int, max_queue_size: int) -> None:
        self.lane_name = str(lane_name or "").strip() or "lane"
        self.max_workers = max(1, int(max_workers))
        self.max_queue_size = max(1, int(max_queue_size))
        self._start_lock = threading.Lock()
        self._stats_lock = threading.Lock()
        self._started = False
        self._threads: list[threading.Thread] = []
        self._queue: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=self.max_queue_size)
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
        with self._start_lock:
            if self._started:
                return
            for index in range(self.max_workers):
                thread = threading.Thread(
                    target=self._worker_loop,
                    name=f"{self.lane_name}-lane-{index + 1}",
                    daemon=True,
                )
                thread.start()
                self._threads.append(thread)
            self._started = True

    def submit(self, func: Callable[..., T], *args: Any, **kwargs: Any) -> Future[T]:
        self.start()
        future: Future[T] = Future()
        task = {
            "future": future,
            "call": partial(func, *args, **kwargs),
            "submitted_at": time.time(),
        }

        try:
            self._queue.put_nowait(task)
        except queue.Full as exc:
            with self._stats_lock:
                self._rejected_total += 1
                self._last_error = "queue_full"
            raise RejectedExecutionError(
                self.lane_name,
                "queue_full",
                self.get_stats(),
            ) from exc

        with self._stats_lock:
            self._accepted_total += 1
            self._last_submitted_at = task["submitted_at"]
        return future

    def _worker_loop(self) -> None:
        while True:
            task = self._queue.get()
            future = task.get("future")
            call = task.get("call")
            with self._stats_lock:
                self._active_tasks += 1
            try:
                if future.cancelled():
                    continue
                result = call()
                if not future.cancelled():
                    future.set_result(result)
                with self._stats_lock:
                    self._completed_total += 1
                    self._last_finished_at = time.time()
            except Exception as exc:
                if future is not None and not future.cancelled():
                    future.set_exception(exc)
                with self._stats_lock:
                    self._failed_total += 1
                    self._last_finished_at = time.time()
                    self._last_error = str(exc)
            finally:
                with self._stats_lock:
                    self._active_tasks = max(0, self._active_tasks - 1)
                self._queue.task_done()

    def get_stats(self) -> dict[str, Any]:
        with self._stats_lock:
            queue_size = self._queue.qsize()
            active_tasks = self._active_tasks
            return {
                "lane": self.lane_name,
                "started": self._started,
                "max_workers": self.max_workers,
                "queue_capacity": self.max_queue_size,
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


_INTERACTIVE_LANE = _ExecutionLane(
    lane_name="interactive",
    max_workers=max(2, int(os.getenv("CHACO_INTERACTIVE_EXECUTOR_WORKERS", "4") or "4")),
    max_queue_size=max(1, int(os.getenv("CHACO_INTERACTIVE_EXECUTOR_QUEUE_SIZE", "32") or "32")),
)

_CONTROL_LANE = _ExecutionLane(
    lane_name="control",
    max_workers=max(1, int(os.getenv("CHACO_CONTROL_EXECUTOR_WORKERS", "2") or "2")),
    max_queue_size=max(1, int(os.getenv("CHACO_CONTROL_EXECUTOR_QUEUE_SIZE", "24") or "24")),
)

_WORKBENCH_LANE = _ExecutionLane(
    lane_name="workbench",
    max_workers=max(1, int(os.getenv("CHACO_WORKBENCH_EXECUTOR_WORKERS", "2") or "2")),
    max_queue_size=max(1, int(os.getenv("CHACO_WORKBENCH_EXECUTOR_QUEUE_SIZE", "24") or "24")),
)

_LOCAL_TOOLKIT_LANE = _ExecutionLane(
    lane_name="local_toolkit",
    max_workers=max(2, int(os.getenv("CHACO_LOCAL_TOOLKIT_EXECUTOR_WORKERS", "2") or "2")),
    max_queue_size=max(1, int(os.getenv("CHACO_LOCAL_TOOLKIT_EXECUTOR_QUEUE_SIZE", "24") or "24")),
)

_LOCAL_TOOLKIT_CHILD_LANE = _ExecutionLane(
    lane_name="local_toolkit_child",
    max_workers=max(2, int(os.getenv("CHACO_LOCAL_TOOLKIT_CHILD_EXECUTOR_WORKERS", "4") or "4")),
    max_queue_size=max(1, int(os.getenv("CHACO_LOCAL_TOOLKIT_CHILD_EXECUTOR_QUEUE_SIZE", "32") or "32")),
)

_LOCAL_TOOLKIT_SUBTASK_LANE = _ExecutionLane(
    lane_name="local_toolkit_subtask",
    max_workers=max(2, int(os.getenv("CHACO_LOCAL_TOOLKIT_SUBTASK_EXECUTOR_WORKERS", "4") or "4")),
    max_queue_size=max(1, int(os.getenv("CHACO_LOCAL_TOOLKIT_SUBTASK_EXECUTOR_QUEUE_SIZE", "32") or "32")),
)


def build_rejected_execution_payload(
    exc: RejectedExecutionError,
    *,
    message: str | None = None,
) -> dict[str, Any]:
    default_message = "服务器当前较忙，请稍后重试。"
    if exc.lane_name == "interactive":
        default_message = "当前交互请求较多，请稍后重试。"
    elif exc.lane_name == "control":
        default_message = "当前控制任务较多，请稍后重试。"
    elif exc.lane_name == "workbench":
        default_message = "当前智能体工作台任务较多，请稍后重试。"
    return {
        "error": "server_busy",
        "message": str(message or default_message),
        "lane": exc.lane_name,
        "error_code": exc.error_code,
        "lane_stats": exc.stats or {},
    }


async def _run_in_lane(
    lane: _ExecutionLane,
    func: Callable[..., T],
    *args: Any,
    **kwargs: Any,
) -> T:
    future = lane.submit(func, *args, **kwargs)
    return await asyncio.wrap_future(future)


async def run_interactive_call(func: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    return await _run_in_lane(_INTERACTIVE_LANE, func, *args, **kwargs)


async def run_control_call(func: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    return await _run_in_lane(_CONTROL_LANE, func, *args, **kwargs)


async def run_workbench_call(func: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    return await _run_in_lane(_WORKBENCH_LANE, func, *args, **kwargs)


async def run_local_toolkit_call(func: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    return await _run_in_lane(_LOCAL_TOOLKIT_LANE, func, *args, **kwargs)


async def run_local_toolkit_child_call(func: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    return await _run_in_lane(_LOCAL_TOOLKIT_CHILD_LANE, func, *args, **kwargs)


async def run_local_toolkit_subtask_call(func: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    return await _run_in_lane(_LOCAL_TOOLKIT_SUBTASK_LANE, func, *args, **kwargs)


def submit_control_call(func: Callable[..., T], *args: Any, **kwargs: Any) -> Future[T]:
    return _CONTROL_LANE.submit(func, *args, **kwargs)


def submit_workbench_call(func: Callable[..., T], *args: Any, **kwargs: Any) -> Future[T]:
    return _WORKBENCH_LANE.submit(func, *args, **kwargs)


def get_execution_lane_stats() -> dict[str, Any]:
    return {
        "interactive": _INTERACTIVE_LANE.get_stats(),
        "control": _CONTROL_LANE.get_stats(),
        "workbench": _WORKBENCH_LANE.get_stats(),
        "local_toolkit": _LOCAL_TOOLKIT_LANE.get_stats(),
        "local_toolkit_child": _LOCAL_TOOLKIT_CHILD_LANE.get_stats(),
        "local_toolkit_subtask": _LOCAL_TOOLKIT_SUBTASK_LANE.get_stats(),
    }
