import os
import queue
import threading
import time as _time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from server.app.core_tool.core.chat_llm import Chat_llm
from server.app.core_tool.core.main_manager.MoodSystem import mood_system
from server.app.core_tool.core.main_manager.history_manager import history_manager
from server.app.core_tool.core.main_manager.memory_identity import (
    get_memory_owner_session_id,
    normalize_conversation_id,
)
from server.app.core_tool.core.message_cache import message_cache_manager
from server.app.core_tool.core.system_state import system_state
from server.app.core_tool.core.task_processor import task_processor
from server.app.prompt.main_prompt import get_basic_chat_prompt_text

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
        task = {
            "user_text": user_text,
            "cache_key": cache_key,
            "conversation_id": conversation_id,
            "message_meta": dict(message_meta or {}),
            "submitted_at": _time.time(),
        }
        try:
            self._queue.put_nowait(task)
        except queue.Full:
            with self._stats_lock:
                self._rejected_total += 1
            return {"accepted": False, "status": "rejected", "error": "queue_full"}
        with self._stats_lock:
            self._accepted_total += 1
            self._last_submitted_at = task["submitted_at"]
        return {
            "accepted": True,
            "status": "queued",
            "queued_tasks": self._queue.qsize(),
        }

    def _worker_loop(self) -> None:
        while True:
            task = self._queue.get()
            with self._stats_lock:
                self._active_tasks += 1
            try:
                _run_task_processor(
                    str(task.get("user_text") or ""),
                    str(task.get("cache_key") or ""),
                    task.get("conversation_id"),
                    message_meta=task.get("message_meta"),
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
    type=0,
    client_type=None,
    client_id=None,
    conversation_id=None,
    message_meta=None,
):
    if client_id is None:
        client_id = str(uuid.uuid4())
    if client_type is None:
        client_type = "web"
    try:
        normalized_type = int(type or 0)
    except (TypeError, ValueError):
        normalized_type = 0
    effective_type = normalized_type
    task_status = ""
    task_error = ""
    normalized_conversation_id = normalize_conversation_id(conversation_id)
    cache_key = f"{client_type}_{client_id}"
    message_cache_manager.add_message(
        cache_key,
        {"role": "user", "content": say_text, "type": "message"},
    )

    content = ""
    memory_refs = []
    if effective_type == 0:
        system_state.activate("running")
        direct_result = Create_Content(
            say_text,
            cache_key=cache_key,
            conversation_id=normalized_conversation_id,
            return_details=True,
        )
        if isinstance(direct_result, dict):
            content = str(direct_result.get("content") or "")
            memory_refs = list(direct_result.get("memory_refs") or [])
        else:
            content = str(direct_result or "")
        system_state.deactivate("running")
        system_state.activate("output")
        message_cache_manager.add_message(
            cache_key,
            {
                "role": "assistant",
                "content": content,
                "type": "message",
                "memory_refs": memory_refs,
            },
        )

        def _clear_chat_output() -> None:
            _time.sleep(3.6)
            system_state.deactivate("output")

        threading.Thread(target=_clear_chat_output, daemon=True).start()
    else:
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

    if content:
        history_manager.add_dialogue(
            say_text,
            content,
            session_id=get_memory_owner_session_id(),
            client_type=client_type,
            conversation_id=normalized_conversation_id,
            memory_refs=memory_refs,
        )

    response = {
        "content": content,
        "client_id": client_id,
        "client_type": client_type,
        "conversation_id": normalized_conversation_id,
        "memory_refs": memory_refs,
    }
    if effective_type != 0:
        response["task_status"] = task_status or "unknown"
        if task_error:
            response["task_error"] = task_error
    return response


def send_message_to_floating_window(
    say_text,
    client_type="floating_window",
    *,
    chat_mode=1,
    conversation_id=None,
):
    try:
        normalized_chat_mode = int(chat_mode or 0)
    except (TypeError, ValueError):
        normalized_chat_mode = 0

    result = give_chat(
        say_text,
        type=normalized_chat_mode,
        client_type=client_type,
        client_id="0",
        conversation_id=conversation_id,
    )

    if normalized_chat_mode != 0 and str(result.get("task_status") or "").strip() == "rejected":
        return {
            "status": "error",
            "message": "任务队列繁忙，请稍后重试",
            "client_type": client_type,
            "chat_mode": normalized_chat_mode,
            "task_status": result.get("task_status", "rejected"),
            "task_error": result.get("task_error", ""),
            "conversation_id": result.get("conversation_id"),
        }

    response = {
        "status": "success",
        "message": "消息已发送" if normalized_chat_mode == 0 else "任务已加入处理队列",
        "client_type": client_type,
        "chat_mode": normalized_chat_mode,
        "client_id": result.get("client_id", "0"),
        "conversation_id": result.get("conversation_id"),
        "content": result.get("content", ""),
    }
    if normalized_chat_mode != 0:
        response["task_status"] = result.get("task_status", "queued")
        if result.get("task_error"):
            response["task_error"] = result.get("task_error")
    return response


def Create_Content(
    user_input,
    cache_key="create_content_default",
    conversation_id=None,
    *,
    return_details=False,
):
    """Unified chat entrypoint using memory_brief + recent shared conversation."""
    _t_total = _time.time()
    _timings = {}

    del cache_key

    owner_session_id = get_memory_owner_session_id()
    conversation_id = normalize_conversation_id(conversation_id)
    date_str = datetime.now().strftime("%Y-%m-%d")
    mood_state = mood_system.get_current_state()
    mood_info = mood_state.get("mood_state", {})
    mood_prompt = mood_info.get("prompt", "")
    mood_category = mood_state.get("mood_category", "calm")
    mood_examples = [
        str(item or "").strip()
        for item in (mood_info.get("examples") or [])
        if str(item or "").strip()
    ][:2]
    mood_example_text = (
        "\n- 语气参考（只学习表达倾向，不要逐句照抄）："
        + "；".join(mood_examples)
        if mood_examples
        else ""
    )

    from server.app.core_tool.core.main_manager.session_entity_extractor import (
        session_entity_extractor,
    )

    session_entity_extractor.add_user_message(conversation_id, user_input)

    def _task_memory_brief():
        t0 = _time.time()
        try:
            from server.app.core_tool.knowledge_agent.service import (
                run_text as run_knowledge_text,
            )

            result = run_knowledge_text(
                user_input,
                top_k=8,
                session_id=owner_session_id,
                conversation_id=conversation_id,
            )
        except Exception as exc:
            print(f"Create_Content memory brief failed: {exc}")
            result = {
                "success": False,
                "message": "",
                "result": {
                    "summary": "",
                    "memory_brief": "",
                    "results_count": 0,
                },
            }
        _timings["memory_brief"] = round(_time.time() - t0, 3)
        return result

    def _task_history_fetch():
        t0 = _time.time()
        turns = max(6, min(15, int(os.getenv("CHACO_HISTORY_TURNS", "12"))))
        result = history_manager.get_recent_dialogues(
            limit=turns,
            session_id=owner_session_id,
            conversation_id=conversation_id,
        )
        _timings["recent_history"] = round(_time.time() - t0, 3)
        return result

    _t_parallel = _time.time()
    with ThreadPoolExecutor(max_workers=2) as executor:
        future_memory = executor.submit(_task_memory_brief)
        future_history = executor.submit(_task_history_fetch)
        memory_result = future_memory.result()
        recent_dialogues = future_history.result()
    _timings["parallel_total"] = round(_time.time() - _t_parallel, 3)

    result_payload = memory_result.get("result") or {}
    memory_brief = str(result_payload.get("memory_brief") or "").strip()
    injected_memory_items = [
        item
        for item in (result_payload.get("retrieved_items") or [])
        if isinstance(item, dict)
        and str(item.get("text") or "").strip()
        and str(item.get("text") or "").strip() in memory_brief
    ]
    memory_refs = task_processor._normalize_memory_reference_items(injected_memory_items)
    memory_ref = ""
    if memory_brief:
        memory_ref = f"""
**Memory Brief**
{memory_brief}
"""

    try:
        from server.app.core_tool.core.main_manager.conversation_memory import (
            conversation_memory_store,
        )

        conversation_memory = conversation_memory_store.render_context(conversation_id)
    except Exception:
        conversation_memory = ""
    conversation_memory_ref = f"\n{conversation_memory}\n" if conversation_memory else ""

    full_prompt = f"""当前时间: {date_str}
**当前心理状态:**
- 心情状态: {mood_info.get('name', '平静')}
- 状态描述: {mood_prompt}{mood_example_text}
{get_basic_chat_prompt_text()}
{memory_ref}
{conversation_memory_ref}
"""

    process_stickers = None
    try:
        from server.app.core_tool.core.sticker_processor import (
            build_sticker_prompt,
            process_stickers as _process_stickers,
        )

        process_stickers = _process_stickers
        sticker_hint = build_sticker_prompt(mood_category)
        if sticker_hint:
            full_prompt += sticker_hint
    except Exception:
        process_stickers = None

    full_history = ""
    if recent_dialogues:
        # Same hard cap as the supervisor path: keep the newest turns that fit
        # the char budget, never overflow the model window.
        budget = max(600, int(os.getenv("CHACO_HISTORY_BUDGET_CHARS", "3000")))
        kept = []
        used = 0
        for dialogue in reversed(recent_dialogues):
            text = str(dialogue or "")
            if kept and used + len(text) > budget:
                break
            kept.append(text)
            used += len(text)
        kept.reverse()
        full_history += "\n最近会话参考:\n"
        for dialogue in kept:
            full_history += f"{dialogue}\n"

    _t_llm = _time.time()
    content = Chat_llm(message=user_input, prompt=full_prompt, history=full_history)
    _timings["llm_generate"] = round(_time.time() - _t_llm, 3)

    if process_stickers is not None:
        try:
            content = process_stickers(content, mood_category=mood_category)
        except Exception:
            pass

    try:
        session_entity_extractor.add_assistant_message(conversation_id, content)
    except Exception:
        pass

    _timings["total"] = round(_time.time() - _t_total, 3)
    print(f"\n[Create_Content timing] input: {str(user_input)[:30]}...")
    for step, cost in _timings.items():
        print(f"  {step}: {cost}s")
    print()

    if return_details:
        return {
            "content": content,
            "memory_refs": memory_refs,
        }
    return content
