from __future__ import annotations

import os
import queue
import threading
import time
from typing import Any, Dict

from server.app.core_tool.core.message_cache import message_cache_manager

from .cli_events import cli_run_event_store
from .external import run_local_external


def build_local_provider_cache_key(request_id: str) -> str:
    return f"local_provider_{str(request_id or '').strip()}"


class _LocalProviderDispatchQueue:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._stats_lock = threading.Lock()
        self._started = False
        self._threads: list[threading.Thread] = []
        self._max_workers = max(1, int(os.getenv("CHACO_LOCAL_PROVIDER_WORKERS", "1") or "1"))
        self._queue: queue.Queue[dict[str, Any]] = queue.Queue(
            maxsize=max(1, int(os.getenv("CHACO_LOCAL_PROVIDER_QUEUE_SIZE", "12") or "12"))
        )
        self._active_tasks = 0
        self._accepted_total = 0
        self._completed_total = 0
        self._rejected_total = 0
        self._last_submitted_at = 0.0
        self._last_finished_at = 0.0

    def start(self) -> None:
        if self._started:
            return
        with self._lock:
            if self._started:
                return
            for index in range(self._max_workers):
                thread = threading.Thread(
                    target=self._worker_loop,
                    name=f"local-provider-dispatch-{index + 1}",
                    daemon=True,
                )
                thread.start()
                self._threads.append(thread)
            self._started = True

    def submit(
        self,
        *,
        provider_name: str,
        prompt: str,
        providers: Dict[str, Any],
        request_id: str,
        target_name: str = "",
    ) -> Dict[str, Any]:
        self.start()
        normalized_request_id = str(request_id or "").strip()
        normalized_provider_name = str(provider_name or "auto").strip().lower() or "auto"
        cache_key = build_local_provider_cache_key(normalized_request_id)
        task = {
            "provider_name": normalized_provider_name,
            "prompt": str(prompt or ""),
            "providers": {
                str(key): dict(value)
                for key, value in (providers or {}).items()
                if isinstance(value, dict)
            },
            "request_id": normalized_request_id,
            "cache_key": cache_key,
            "target_name": str(target_name or normalized_provider_name).strip() or normalized_provider_name,
            "submitted_at": time.time(),
        }
        task["cli_run_id"] = f"local-{normalized_request_id or int(task['submitted_at'] * 1000)}"
        cli_run_event_store.start(
            task["cli_run_id"],
            scope="intact_delegate",
            provider=normalized_provider_name,
            metadata={"request_id": normalized_request_id},
        )

        message_cache_manager.clear_messages(cache_key)
        message_cache_manager.add_message(
            cache_key,
            {
                "type": "status",
                "status": "task_queued",
                "message": f"任务已加入本机外部智能体队列：{task['target_name']}",
            },
        )
        message_cache_manager.add_message(
            cache_key,
            {
                "type": "cli_terminal",
                "cli_run_id": task["cli_run_id"],
                "cli_provider": normalized_provider_name,
                "channel": "system",
                "text": "• 已进入 CLI 调度队列\n",
            },
        )

        try:
            self._queue.put_nowait(task)
        except queue.Full:
            with self._stats_lock:
                self._rejected_total += 1
            message_cache_manager.add_message(
                cache_key,
                {
                    "type": "status",
                    "status": "task_error",
                    "message": "本机外部智能体队列已满，请稍后再试。",
                },
            )
            return {
                "accepted": False,
                "status": "rejected",
                "error": "queue_full",
                "queued_tasks": self._queue.qsize(),
                "cache_key": cache_key,
                "cli_run_id": task["cli_run_id"],
            }

        with self._stats_lock:
            self._accepted_total += 1
            self._last_submitted_at = task["submitted_at"]
        return {
            "accepted": True,
            "status": "queued",
            "queued_tasks": self._queue.qsize(),
            "cache_key": cache_key,
            "cli_run_id": task["cli_run_id"],
        }

    def _worker_loop(self) -> None:
        while True:
            task = self._queue.get()
            with self._stats_lock:
                self._active_tasks += 1
            try:
                self._run_task(task)
                with self._stats_lock:
                    self._completed_total += 1
                    self._last_finished_at = time.time()
            finally:
                with self._stats_lock:
                    self._active_tasks = max(0, self._active_tasks - 1)
                self._queue.task_done()

    def _run_task(self, task: Dict[str, Any]) -> None:
        cache_key = str(task.get("cache_key") or "").strip()
        provider_name = str(task.get("provider_name") or "auto").strip().lower() or "auto"
        target_name = str(task.get("target_name") or provider_name).strip() or provider_name
        prompt = str(task.get("prompt") or "")
        providers = task.get("providers") if isinstance(task.get("providers"), dict) else {}
        cli_run_id = str(task.get("cli_run_id") or "").strip()

        def forward_output(channel: str, text: str) -> None:
            if not cli_run_id:
                return
            event = cli_run_event_store.append(
                cli_run_id,
                event_type="output",
                channel=channel,
                text=text,
            )
            message_cache_manager.add_message(
                cache_key,
                {
                    "type": "cli_terminal",
                    "cli_run_id": cli_run_id,
                    "cli_provider": provider_name,
                    "channel": event.get("channel") or channel,
                    "text": event.get("text") or "",
                },
            )

        try:
            message_cache_manager.add_message(
                cache_key,
                {
                    "type": "status",
                    "status": "task_start",
                    "message": f"本机外部智能体开始执行：{target_name}",
                },
            )
            if cli_run_id:
                cli_run_event_store.append(
                    cli_run_id,
                    event_type="status",
                    channel="system",
                    text="CLI process started",
                    status="running",
                )
            message_cache_manager.add_message(
                cache_key,
                {
                    "role": "system",
                    "content": f"正在调用本机外部智能体 {target_name}...",
                    "type": "system",
                },
            )

            result_target, raw_result = run_local_external(
                target=provider_name,
                prompt=prompt,
                providers=providers,
                session_state=self._workspace_session_state(provider_name, providers),
                on_output=forward_output,
            )
            final_text = str(raw_result.get("message") or "").strip()

            if raw_result.get("success"):
                if cli_run_id:
                    cli_run_event_store.append(
                        cli_run_id,
                        event_type="status",
                        channel="system",
                        text=final_text or "CLI completed",
                        status="completed",
                    )
                if final_text:
                    message_cache_manager.add_message(
                        cache_key,
                        {
                            "role": "assistant",
                            "content": final_text,
                            "type": "message",
                        },
                    )
                message_cache_manager.add_message(
                    cache_key,
                    {
                        "type": "status",
                        "status": "task_end",
                        "message": f"本机外部智能体执行完成：{result_target}",
                    },
                )
                return

            failure_text = final_text or "本机外部智能体执行失败。"
            if cli_run_id:
                cli_run_event_store.append(
                    cli_run_id,
                    event_type="status",
                    channel="system",
                    text=failure_text,
                    status="failed",
                )
            message_cache_manager.add_message(
                cache_key,
                {
                    "type": "status",
                    "status": "task_error",
                    "message": failure_text,
                },
            )

            message_cache_manager.add_message(
                cache_key,
                {
                    "role": "system",
                    "content": failure_text,
                    "type": "system",
                },
            )
        except Exception as exc:
            if cli_run_id:
                cli_run_event_store.append(
                    cli_run_id,
                    event_type="status",
                    channel="system",
                    text=f"CLI invoke failed: {exc}",
                    status="failed",
                )
            message_cache_manager.add_message(
                cache_key,
                {
                    "type": "status",
                    "status": "task_error",
                    "message": f"本机外部智能体执行异常: {exc}",
                },
            )
            message_cache_manager.add_message(
                cache_key,
                {
                    "role": "system",
                    "content": f"本机外部智能体执行异常: {exc}",
                    "type": "system",
                },
            )

    @staticmethod
    def _workspace_session_state(provider_name: str, providers: Dict[str, Any]) -> Dict[str, Any]:
        """Carry the server-pinned cwd into adapters used by queued UI calls."""
        cfg = providers.get(provider_name) if isinstance(providers.get(provider_name), dict) else {}
        workspace = str(cfg.get("workdir") or "").strip()
        if not workspace or workspace.upper() == "PROJECT":
            return {}
        return {
            "workspace_dir": workspace,
            "provider_workdir": workspace if provider_name == "deepseek_harness" else "",
        }

    def get_stats(self) -> Dict[str, Any]:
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
                "rejected_total": self._rejected_total,
                "last_submitted_at": self._last_submitted_at or None,
                "last_finished_at": self._last_finished_at or None,
            }


local_provider_dispatch_queue = _LocalProviderDispatchQueue()
