"""Independent calendar runner and post-execution schedule manager.

The scheduler is a background caller of the existing ``task_processor``; it is
not a second supervisor entry point.  It owns four triggers only:

1. one daily analysis;
2. a due calendar entry;
3. the post-execution judgement of a planned wake;
4. startup compensation for triggers missed while the process was down.

It also runs a cheap lease check on every tick so a run whose owning process
died can never stay ``running`` forever.
"""

from __future__ import annotations

import difflib
import json
import logging
import os
import re
import threading
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from server.app.core_tool.core.global_params import DATA_PATH

from .memory_identity import get_memory_owner_session_id
from .schedule_context import build_schedule_context
from .schedule_manager import schedule_manager
from .schedule_time_parser import schedule_now

logger = logging.getLogger(__name__)

_STATE_PATH = Path(DATA_PATH) / "schedule_scheduler_state.json"

_POST_RUN_PROMPT = """你是独立日程管理器，正在审核一次计划唤醒的执行结果。
你只决定后续控制，不重做主管的任务。只输出 JSON 对象：
{"outcome":"done|need_user|blocked|nothing_changed",
 "user_message":"要告诉用户的一句话，可为空",
 "continue_now":"同一次唤醒里必须紧接着做的下一步；不需要就留空",
 "next":{"goal":"未来复查什么","at":"YYYY-MM-DD HH:MM:SS","why":"到那时为什么会不一样","confidence":0.0} | null,
 "reason":"简短原因"}

规则：
1. 结果需要用户确认、包含失败/阻塞、或产生了用户应知道的交付物时，outcome=need_user 或 blocked，并写 user_message。
2. 只是后台检查且一切正常、用户没有要求回执时 outcome=done，user_message 留空。
3. 只有当"到那时会出现现在没有的新信息/新状态"时才给 next；next.why 必须具体说明会出现什么新东西，写不出就设 null。
4. 这次检查什么也没变（没有新文件、没有新对话、没有新日程、没有新记忆）时 outcome=nothing_changed，且不要给 next。
5. continue_now 仅用于这一步明显没做完、必须立刻接着做的情况；不得重复已经执行过的目标，不得为了显得主动而制造后续。
6. 不得扩张原任务范围；不得替用户安排他没有要求的事。
"""

_WAKE_ENVELOPE_NOTE = """这次唤醒的目标（唯一）：{goal}
"""

_DAILY_PROMPT = """你是独立日程管理器。根据今天行动表、相关记忆、最近对话和已有日程，判断今天是否需要安排少量主动动作。
只输出 JSON 对象：{"actions":[...]}
每个 action 只能是：
- {"type":"plan_wake","at":"YYYY-MM-DD HH:MM:SS","goal":"到点要判断或处理什么","conversation_id":"可空"}
- {"type":"run_task","query":"现在需要主管完成的明确事项","conversation_id":"可空"}
- {"type":"send_message","message":"确有必要现在告诉用户的简短信息","conversation_id":"可空"}
没有必要时返回 {"actions":[]}。
最多 3 个动作；不要重复已有日程；不要因为用户暂时没说话而联系；不要从模糊信息推导外部副作用；未获明确授权时只计划复查或询问，不自动修改、发送、删除外部内容。
"""


def _json_object(raw: Any) -> Dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    text = str(raw or "").strip()
    if not text:
        return {}
    try:
        value = json.loads(text)
        return value if isinstance(value, dict) else {}
    except Exception:
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            try:
                value = json.loads(text[start : end + 1])
                return value if isinstance(value, dict) else {}
            except Exception:
                return {}
    return {}


def _read_json(path: Path, default: Any) -> Any:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value
    except Exception:
        return default


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _parse_iso(value: Any) -> Optional[datetime]:
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        return None


def _normalize_goal(text: Any) -> str:
    raw = str(text or "").strip().lower()
    return re.sub(r"[\s，,。.!！?？、；;：:（）()\"'“”‘’\-—~～·]+", "", raw)


class ScheduleScheduler:
    def __init__(self) -> None:
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._start_lock = threading.Lock()
        self._state_lock = threading.RLock()
        self._active_runs: set[str] = set()
        self._daily_claim: Optional[Dict[str, Any]] = None
        #: Identifies the owning process so a later process can tell a live
        #: run from one whose owner died.
        self.boot_id = uuid.uuid4().hex
        self.poll_seconds = max(2.0, float(os.getenv("CHACO_SCHEDULE_POLL_SECONDS", "10")))
        self.daily_hour = max(0, min(23, int(os.getenv("CHACO_SCHEDULE_DAILY_HOUR", "7"))))
        #: Total supervisor rounds per planned wake, including the first one.
        #: Capped hard at 3: the design allows 2-3 rounds, never more.
        self.max_rounds = max(
            1,
            min(3, int(os.getenv("CHACO_SCHEDULE_MAX_ROUNDS", "3"))),
        )
        self.daily_max_attempts = max(
            1,
            min(3, int(os.getenv("CHACO_SCHEDULE_DAILY_MAX_ATTEMPTS", "2"))),
        )
        self.daily_retry_minutes = max(
            1,
            int(os.getenv("CHACO_SCHEDULE_DAILY_RETRY_MINUTES", "10")),
        )
        self.daily_running_ttl_minutes = max(
            5,
            int(os.getenv("CHACO_SCHEDULE_DAILY_RUNNING_TTL_MINUTES", "30")),
        )
        self.run_lease_minutes = max(
            2,
            int(os.getenv("CHACO_SCHEDULE_RUN_LEASE_MINUTES", "30")),
        )
        self.heartbeat_seconds = max(
            5,
            int(os.getenv("CHACO_SCHEDULE_HEARTBEAT_SECONDS", "30")),
        )
        #: A wake that fired while the process was down still runs if it is not
        #: too old; beyond this it is expired with a visible notice.
        self.late_grace_hours = max(
            1,
            int(os.getenv("CHACO_SCHEDULE_LATE_GRACE_HOURS", "72")),
        )
        #: A chain may not extend itself past this depth.
        self.max_chain_depth = max(
            1,
            min(20, int(os.getenv("CHACO_SCHEDULE_MAX_DEPTH", "5"))),
        )
        #: A future wake must be at least this far out (no "1 minute later").
        self.min_lead_minutes = max(
            5,
            int(os.getenv("CHACO_SCHEDULE_MIN_LEAD_MINUTES", "10")),
        )
        #: Inside the quiet window a future wake is pushed to its end.
        self.quiet_start_hour = max(0, min(23, int(os.getenv("CHACO_SCHEDULE_QUIET_START", "23"))))
        self.quiet_end_hour = max(0, min(23, int(os.getenv("CHACO_SCHEDULE_QUIET_END", "7"))))
        #: Consecutive no-change wakes after which a chain stops itself.
        self.max_nochange_runs = max(
            1,
            min(10, int(os.getenv("CHACO_SCHEDULE_MAX_NOCHANGE", "2"))),
        )
        self.state_path = _STATE_PATH

    def start(self) -> None:
        with self._start_lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(
                target=self._loop,
                name="chaco-schedule-manager",
                daemon=True,
            )
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread and thread.is_alive():
            thread.join(timeout=2.0)
        self._thread = None

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:
                logger.exception("schedule manager tick failed")
            self._stop.wait(self.poll_seconds)

    # ------------------------------------------------------------------ tick

    def tick(self) -> None:
        self._reap_stale_runs()
        self._maybe_start_daily_analysis()
        now = schedule_now()
        for item in schedule_manager.list_all():
            if item.get("status") != schedule_manager.STATUS_PENDING:
                continue
            when = schedule_manager._parse_datetime(item.get("date"))
            if when is None or when > now:
                continue
            overdue = now - when
            is_wake = item.get("kind") == "wake" or item.get("action") == "agent"
            grace = (
                timedelta(hours=self.late_grace_hours)
                if is_wake
                else timedelta(hours=24)
            )
            if overdue > grace:
                # A repeating entry missed during downtime must not be parked
                # in the past: roll it to its next future occurrence first.
                if item.get("repeat_type") != "none" and not item.get("rolled_over_at"):
                    try:
                        schedule_manager.create_next_repeat(item)
                        schedule_manager.mark_rolled_over(str(item.get("id") or ""))
                    except Exception:
                        logger.warning("repeat rollover failed for %s", item.get("id"), exc_info=True)
                schedule_manager.mark_expired(str(item.get("id") or ""))
                # A missed wake used to disappear silently; say so instead.
                if is_wake:
                    self._notify_missed(item, overdue)
                continue
            late_minutes = int(overdue.total_seconds() // 60)
            if late_minutes < 5:
                late_minutes = 0
            if is_wake:
                self._claim_and_start_wake(item, late_minutes=late_minutes)
            else:
                if late_minutes:
                    item = {**item, "late_by_minutes": late_minutes}
                self._deliver_calendar_item(item)

    def _notify_missed(self, item: Dict[str, Any], overdue: timedelta) -> None:
        """Tell the user about a wake that never ran, exactly once."""
        affair = str(item.get("affairs") or "计划唤醒").strip()
        hours = max(1, int(overdue.total_seconds() // 3600))
        message = (
            f"这次计划唤醒没有执行：{affair}\n"
            f"原定 {str(item.get('date') or '')[:16]}，程序当时没有运行，"
            f"已经过去 {hours} 小时，不再自动补做。"
        )
        self._publish(
            message,
            event_type="schedule_agent_result",
            schedule=item,
            conversation_id=str(item.get("origin_conversation_id") or ""),
            schedule_run_id=str(item.get("run_id") or ""),
        )
        self._append_run(
            {
                "type": "wake_missed",
                "schedule_id": item.get("id"),
                "schedule_run_id": str(item.get("run_id") or ""),
                "wake_chain_id": str(item.get("wake_chain_id") or item.get("id") or ""),
                "wake_depth": int(item.get("wake_depth") or 0),
                "at": schedule_now().isoformat(),
                "reason": "missed_downtime",
                "hours_late": hours,
            }
        )

    def _reap_stale_runs(self) -> None:
        """Mark orphaned/expired runs failed once, and say so exactly once."""
        try:
            reaped = schedule_manager.recover_stale_running(
                boot_id=self.boot_id,
                lease_minutes=self.run_lease_minutes,
            )
        except Exception:
            logger.warning("stale run recovery failed", exc_info=True)
            return
        for row in reaped or []:
            affair = str(row.get("affairs") or "计划唤醒").strip()
            reason = str(row.get("execution_error") or "").strip()
            self._append_run(
                {
                    "type": "wake_interrupted",
                    "schedule_id": row.get("id"),
                    "schedule_run_id": row.get("run_id"),
                    "at": schedule_now().isoformat(),
                    "reason": reason,
                }
            )
            self._publish(
                f"计划唤醒执行中断，未自动重试：{affair}\n{reason}".strip(),
                event_type="schedule_agent_result",
                schedule=row,
                conversation_id=str(row.get("origin_conversation_id") or ""),
                schedule_run_id=str(row.get("run_id") or ""),
            )

    # ------------------------------------------------------- daily analysis

    def _maybe_start_daily_analysis(self) -> None:
        now = schedule_now()
        if now.hour < self.daily_hour:
            return
        today = now.date().isoformat()
        with self._state_lock:
            state = _read_json(self.state_path, {})
            daily = dict(state.get("daily") or {})
            if str(daily.get("date") or "") != today:
                daily = {"date": today, "status": "idle", "attempts": 0}
            status = str(daily.get("status") or "idle")
            legacy_done = str(state.get("last_daily_analysis") or "") == today

            if status == "succeeded" or (status == "idle" and legacy_done):
                if status != "succeeded":
                    daily.update({"status": "succeeded", "finished_at": now.isoformat()})
                    state["daily"] = daily
                    _write_json(self.state_path, state)
                return

            if status == "running":
                started = _parse_iso(daily.get("started_at"))
                if started is not None and now - started < timedelta(
                    minutes=self.daily_running_ttl_minutes
                ):
                    return
                # The process that claimed today's analysis never finished it.
                daily["status"] = "failed"
                daily["execution_error"] = "daily_analysis_interrupted"

            if daily.get("status") == "failed":
                if int(daily.get("attempts") or 0) >= self.daily_max_attempts:
                    return
                retry_at = _parse_iso(daily.get("next_retry_at"))
                if retry_at is not None and now < retry_at:
                    return

            daily["attempts"] = int(daily.get("attempts") or 0) + 1
            daily["status"] = "running"
            daily["started_at"] = now.isoformat()
            daily["next_retry_at"] = None
            daily.pop("finished_at", None)
            daily.pop("execution_error", None)
            state["daily"] = daily
            _write_json(self.state_path, state)
            self._daily_claim = dict(daily)

        threading.Thread(
            target=self.run_daily_analysis,
            name=f"schedule-daily-{today}",
            daemon=True,
        ).start()

    def _finish_daily_analysis(
        self,
        claim: Optional[Dict[str, Any]],
        *,
        success: bool,
        error: str = "",
    ) -> None:
        if not claim:
            return
        gave_up = False
        with self._state_lock:
            state = _read_json(self.state_path, {})
            daily = dict(state.get("daily") or {})
            if str(daily.get("date") or "") != str(claim.get("date") or ""):
                return
            now = schedule_now()
            attempts = int(daily.get("attempts") or claim.get("attempts") or 1)
            if success:
                daily.update(
                    {
                        "status": "succeeded",
                        "finished_at": now.isoformat(),
                        "next_retry_at": None,
                    }
                )
                state["last_daily_analysis"] = daily["date"]
            else:
                daily.update(
                    {
                        "status": "failed",
                        "finished_at": now.isoformat(),
                        "last_error": str(error or "")[:800],
                    }
                )
                if attempts < self.daily_max_attempts:
                    daily["next_retry_at"] = (
                        now + timedelta(minutes=self.daily_retry_minutes * attempts)
                    ).isoformat()
                else:
                    gave_up = True
            state["daily"] = daily
            _write_json(self.state_path, state)
        self._daily_claim = None
        if gave_up:
            # The old behaviour failed silently and the module looked dead for
            # a whole day; the user is told once when the retries are spent.
            self._publish(
                f"今天的自动日程分析没有跑成：{str(error or '未知原因')[:300]}\n"
                "今天不会再自动安排计划唤醒。",
                event_type="schedule_proactive",
            )

    def run_daily_analysis(self) -> Dict[str, Any]:
        claim = self._daily_claim
        context = build_schedule_context()
        payload: Dict[str, Any] = {}
        raw: Any = ""
        error = ""
        try:
            from server.app.core_tool.core.chat_llm import Chat_llm_json

            raw = Chat_llm_json(
                message=json.dumps(context, ensure_ascii=False),
                prompt=_DAILY_PROMPT,
                flag=0,
            )
            payload = _json_object(raw)
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            logger.warning("daily schedule analysis failed: %s", exc)
            payload = {}

        if not isinstance(payload.get("actions"), list):
            # The LLM helper reports failures as text (it does not raise), so
            # the reason must be captured here or it is lost for the day.
            detail = error or str(raw or "").strip()[:800] or "empty_response"
            logger.warning("daily schedule analysis unusable: %s", detail[:300])
            self._finish_daily_analysis(claim, success=False, error=detail)
            self._append_run(
                {
                    "type": "daily_analysis_failed",
                    "at": schedule_now().isoformat(),
                    "error": detail[:800],
                }
            )
            return {
                "success": False,
                "actions": [],
                "error": "daily_analysis_failed",
                "detail": detail[:300],
            }

        accepted = self._apply_daily_actions(payload.get("actions") or [])
        self._finish_daily_analysis(claim, success=True)
        self._append_run(
            {"type": "daily_analysis", "at": schedule_now().isoformat(), "actions": accepted}
        )
        return {"success": True, "actions": accepted}

    def _apply_daily_actions(self, actions: List[Any]) -> List[Dict[str, Any]]:
        accepted: List[Dict[str, Any]] = []
        for action in list(actions or [])[:3]:
            if not isinstance(action, dict):
                continue
            action_type = str(action.get("type") or "").strip().lower()
            if action_type == "plan_wake":
                created = self._create_planned_wake(action)
                if created:
                    accepted.append({"type": action_type, "schedule_id": created.get("id")})
            elif action_type == "run_task" and str(action.get("query") or "").strip():
                pseudo = {
                    "id": f"daily-{uuid.uuid4().hex[:10]}",
                    "kind": "wake",
                    "affairs": str(action.get("query") or "").strip(),
                    "agent_task": str(action.get("query") or "").strip(),
                    "origin_conversation_id": str(action.get("conversation_id") or "").strip(),
                    "source": "daily_analysis",
                    "run_id": f"daily-{uuid.uuid4().hex[:12]}",
                }
                threading.Thread(
                    target=self._execute_wake, args=(pseudo, False), daemon=True
                ).start()
                accepted.append({"type": action_type, "run_id": pseudo["id"]})
            elif action_type == "send_message" and str(action.get("message") or "").strip():
                self._publish(
                    str(action.get("message") or "").strip(),
                    event_type="schedule_proactive",
                    conversation_id=str(action.get("conversation_id") or "").strip(),
                )
                accepted.append({"type": action_type})
        return accepted

    def _create_planned_wake(self, action: Dict[str, Any]) -> Optional[dict]:
        when = schedule_manager._parse_datetime(str(action.get("at") or ""))
        goal = str(action.get("goal") or "").strip()
        if when is None or not goal:
            return None
        # No "wake me up in one minute": a planned wake needs lead time.
        if when <= schedule_now() + timedelta(minutes=self.min_lead_minutes):
            return None
        when, shifted = self._quiet_shift(when)
        # Similar goal/time duplicates are skipped; daily analysis is idempotent.
        pending_wakes = [
            str(row.get("agent_task") or row.get("affairs") or "")
            for row in schedule_manager.list_all()
            if row.get("status") == schedule_manager.STATUS_PENDING
            and (row.get("kind") == "wake" or row.get("action") == "agent")
        ][-20:]
        if pending_wakes and self._is_repeat_goal(goal, pending_wakes):
            return None
        why = str(action.get("why") or action.get("reason") or "").strip()[:500]
        if not why:
            why = "每日分析判断到点时会出现新信息"
        if shifted:
            why = f"{why}（已避开安静时段）"
        return schedule_manager.add(
            affairs=goal,
            date=when.strftime("%Y-%m-%d %H:%M:%S"),
            action="agent",
            agent_target="task_processor",
            agent_task=goal,
            source="schedule_manager",
            origin_conversation_id=str(action.get("conversation_id") or "").strip() or None,
            wake_why=why,
            wake_mode=(
                "report"
                if str(action.get("wake_mode") or action.get("mode") or "").strip().lower()
                == "report"
                else "execute"
            ),
        )

    # ------------------------------------------------------ ordinary entries

    def _deliver_calendar_item(self, item: Dict[str, Any]) -> None:
        schedule_id = str(item.get("id") or "")
        run_id = f"schedule-{uuid.uuid4().hex[:10]}"
        claimed = schedule_manager.mark_running(
            schedule_id, run_id=run_id, boot_id=self.boot_id
        )
        if not claimed:
            return
        affair = str(claimed.get("affairs") or "日程").strip()
        message = f"日程到了：{affair}"
        try:
            from server.app.core_tool.core.chat_llm import Chat_llm
            from server.app.prompt.report_prompt import schedule_prompt

            # Schedule pushes are proactive messages in the assistant's own
            # voice, so the configured persona has to come along; otherwise the
            # reminder reads like a generic notification.
            persona = ""
            try:
                from server.app.prompt.main_prompt import get_proactive_chat_prompt_text

                persona = str(get_proactive_chat_prompt_text() or "").strip()
            except Exception:
                persona = ""
            composed = f"{persona}\n\n{schedule_prompt}".strip() if persona else schedule_prompt

            generated = str(
                Chat_llm(f"时间：{claimed.get('date')}，事务：{affair}", composed) or ""
            ).strip()
            if generated and "API密钥未配置" not in generated and "LLM服务调用失败" not in generated:
                message = generated
        except Exception:
            pass
        self._publish(
            message,
            event_type="schedule_reminder",
            schedule=claimed,
            schedule_run_id=run_id,
        )
        if claimed.get("repeat_type") != "none":
            schedule_manager.create_next_repeat(claimed)
        schedule_manager.mark_completed(schedule_id, execution_result=message)
        self._append_run(
            {
                "type": "reminder",
                "schedule_id": schedule_id,
                "schedule_run_id": run_id,
                "at": schedule_now().isoformat(),
                "content": message[:2000],
            }
        )

    # --------------------------------------------------------- planned wake

    def _claim_and_start_wake(self, item: Dict[str, Any], *, late_minutes: int = 0) -> None:
        schedule_id = str(item.get("id") or "")
        with self._state_lock:
            if schedule_id in self._active_runs:
                return
        run_id = f"wake-{uuid.uuid4().hex[:12]}"
        claimed = schedule_manager.mark_running(
            schedule_id, run_id=run_id, boot_id=self.boot_id
        )
        if not claimed:
            return
        with self._state_lock:
            self._active_runs.add(schedule_id)
        if claimed.get("repeat_type") != "none" and not claimed.get("rolled_over_at"):
            schedule_manager.create_next_repeat(claimed)
            schedule_manager.mark_rolled_over(schedule_id)
        threading.Thread(
            target=self._execute_wake,
            args=(claimed, True, late_minutes),
            name=f"schedule-wake-{schedule_id}",
            daemon=True,
        ).start()

    def _heartbeat_loop(self, schedule_id: str, stop: threading.Event) -> None:
        while not stop.wait(self.heartbeat_seconds):
            try:
                schedule_manager.heartbeat(schedule_id, boot_id=self.boot_id)
            except Exception:
                logger.debug("schedule heartbeat failed", exc_info=True)

    def _execute_wake(
        self,
        item: Dict[str, Any],
        persisted: bool = True,
        late_minutes: int = 0,
    ) -> None:
        schedule_id = str(item.get("id") or "")
        run_id = str(item.get("run_id") or f"wake-{uuid.uuid4().hex[:12]}")
        chain_id = str(item.get("wake_chain_id") or schedule_id)
        depth = int(item.get("wake_depth") or 0)
        origin_conversation_id = str(item.get("origin_conversation_id") or "").strip()
        goal = str(item.get("agent_task") or item.get("affairs") or "").strip()
        stop_heartbeat = threading.Event()
        if persisted:
            threading.Thread(
                target=self._heartbeat_loop,
                args=(schedule_id, stop_heartbeat),
                name=f"schedule-heartbeat-{schedule_id}",
                daemon=True,
            ).start()
        try:
            context = build_schedule_context(item)
            executed_goals = [goal]
            previous_results: List[Dict[str, Any]] = []
            followups = 0
            dropped = ""

            mode = self._resolve_wake_mode(item)
            if mode == "report":
                result = self._compose_wake_report(item, context)
            else:
                query = self._build_supervisor_query(
                    item, context, late_minutes=late_minutes
                )
                result = self._run_supervisor(
                    query, context_conversation_id=origin_conversation_id
                )
            final_result = result
            self._append_round(run_id, schedule_id, chain_id, depth, 1, goal, result)
            decision = self._post_run_decision(
                item,
                context,
                result,
                round_index=0,
                previous_results=previous_results,
            )
            self._append_decision(
                run_id, schedule_id, 1, decision, chain_id=chain_id, depth=depth
            )

            while mode != "report":
                cont = str(decision.get("continue_now") or "").strip()
                if not cont:
                    break
                if self._is_repeat_goal(cont, executed_goals):
                    dropped = "duplicate_goal"
                    break
                if followups + 1 >= self.max_rounds:
                    # Rounds exhausted while the manager still wanted to
                    # continue: stop and report instead of dropping the work.
                    dropped = "round_budget_exhausted"
                    break
                followups += 1
                executed_goals.append(cont)
                previous_results.append(
                    {
                        "round": followups,
                        "content": str(final_result.get("content") or "")[:1500],
                        "outcome": str(decision.get("outcome") or ""),
                    }
                )
                result = self._run_supervisor(
                    f"这是同一次计划唤醒的第 {followups + 1} 步。上一轮结果：\n"
                    f"{str(final_result.get('content') or '')[:4000]}\n\n下一步：{cont}",
                    context_conversation_id=origin_conversation_id,
                )
                final_result = result
                self._append_round(
                    run_id, schedule_id, chain_id, depth, followups + 1, cont, result
                )
                decision = self._post_run_decision(
                    item,
                    context,
                    result,
                    round_index=followups,
                    previous_results=previous_results,
                )
                self._append_decision(
                    run_id,
                    schedule_id,
                    followups + 1,
                    decision,
                    chain_id=chain_id,
                    depth=depth,
                )

            if dropped:
                decision = {
                    **decision,
                    "continue_now": "",
                    "reason": str(decision.get("reason") or "") or dropped,
                    "dropped_continuation": dropped,
                }

            nochange_streak = self._chain_nochange(chain_id)
            created, next_reason = self._dispatch_next_wake(
                item,
                decision,
                executed_goals=executed_goals,
                chain_id=chain_id,
                depth=depth,
                nochange_streak=nochange_streak,
                mode=mode,
            )
            if decision.get("next") and created is None and next_reason:
                decision["next_dropped"] = next_reason

            outcome = str(decision.get("outcome") or "")
            failed = str(final_result.get("response_state") or "") == "failed"
            final_text = str(final_result.get("content") or "").strip()
            user_message = str(decision.get("user_message") or "").strip()
            visible: List[str] = []
            if user_message:
                visible.append(user_message)
            elif outcome in {"need_user", "blocked"} or dropped or mode == "report":
                # A report-only wake exists to say something: its composed text
                # is the deliverable, even when the judge has nothing to add.
                visible.append(final_text)
            if failed and not any(visible):
                # A hard failure must never be silent just because it has no prose.
                visible.append("计划唤醒执行失败：主管没有返回可用结果。")
            if created:
                why = str((decision.get("next") or {}).get("why") or "").strip()
                line = f"下次复查：{str(created.get('date') or '')[:16]}"
                if why:
                    line += f"（{why}）"
                visible.append(line)
            message = "\n".join(part for part in visible if part).strip()
            if message:
                self._publish(
                    message,
                    event_type="schedule_agent_result",
                    schedule=item,
                    conversation_id=origin_conversation_id,
                    schedule_run_id=run_id,
                )

            if persisted:
                if failed:
                    # A supervisor that reports failure is a failed wake, not a
                    # completed one with an apologetic message.
                    schedule_manager.mark_failed(
                        schedule_id,
                        f"主管执行失败：{final_text[:500]}",
                        execution_result=final_text,
                    )
                else:
                    schedule_manager.mark_completed(schedule_id, execution_result=final_text)
            self._append_run(
                {
                    "type": "wake",
                    "schedule_id": schedule_id,
                    "schedule_run_id": run_id,
                    "wake_chain_id": chain_id,
                    "wake_depth": depth,
                    "wake_mode": mode,
                    "late_by_minutes": late_minutes,
                    "at": schedule_now().isoformat(),
                    "outcome": outcome,
                    "decision": decision,
                    "next_wake": (
                        {"id": created.get("id"), "date": created.get("date")}
                        if created
                        else None
                    ),
                    "result": {
                        "content": final_text[:2000],
                        "response_state": final_result.get("response_state"),
                    },
                    "followups": followups,
                }
            )
        except Exception as exc:
            logger.exception("planned wake failed: %s", schedule_id)
            if persisted:
                schedule_manager.mark_failed(schedule_id, str(exc))
            self._publish(
                f"计划唤醒执行失败：{exc}",
                event_type="schedule_agent_result",
                schedule=item,
                conversation_id=origin_conversation_id,
                schedule_run_id=run_id,
            )
            self._append_run(
                {
                    "type": "wake_failed",
                    "schedule_id": schedule_id,
                    "schedule_run_id": run_id,
                    "wake_chain_id": chain_id,
                    "wake_depth": depth,
                    "at": schedule_now().isoformat(),
                    "error": str(exc)[:2000],
                }
            )
        finally:
            stop_heartbeat.set()
            with self._state_lock:
                self._active_runs.discard(schedule_id)

    def _append_round(
        self,
        run_id: str,
        schedule_id: str,
        chain_id: str,
        depth: int,
        round_index: int,
        query: str,
        result: Dict[str, Any],
    ) -> None:
        self._append_run(
            {
                "type": "wake_round",
                "schedule_id": schedule_id,
                "schedule_run_id": run_id,
                "wake_chain_id": chain_id,
                "wake_depth": depth,
                "round": round_index,
                "query": str(query or "")[:2000],
                "response_state": result.get("response_state"),
                "content": str(result.get("content") or "")[:2000],
                "at": schedule_now().isoformat(),
            }
        )

    def _append_decision(
        self,
        run_id: str,
        schedule_id: str,
        round_index: int,
        decision: Dict[str, Any],
        *,
        chain_id: str = "",
        depth: int = 0,
    ) -> None:
        self._append_run(
            {
                "type": "wake_decision",
                "schedule_id": schedule_id,
                "schedule_run_id": run_id,
                "wake_chain_id": chain_id or schedule_id,
                "wake_depth": depth,
                "round": round_index,
                "decision": decision,
                "at": schedule_now().isoformat(),
            }
        )

    @staticmethod
    def _chain_nochange(chain_id: str) -> int:
        try:
            from .schedule_runs import consecutive_nochange

            return consecutive_nochange(chain_id)
        except Exception:
            return 0

    @staticmethod
    def _is_repeat_goal(candidate: str, executed: List[str]) -> bool:
        """A continue must never re-run an objective this wake already ran."""
        target = _normalize_goal(candidate)
        if not target:
            return True
        for previous in executed:
            baseline = _normalize_goal(previous)
            if not baseline:
                continue
            if target == baseline:
                return True
            if len(target) >= 8 and len(baseline) >= 8:
                if target in baseline or baseline in target:
                    return True
                if difflib.SequenceMatcher(None, target, baseline).ratio() >= 0.9:
                    return True
        return False

    @staticmethod
    def _build_supervisor_query(
        item: Dict[str, Any],
        context: Dict[str, Any],
        *,
        late_minutes: int = 0,
    ) -> str:
        goal = str(item.get("agent_task") or item.get("affairs") or "").strip()
        depth = int(item.get("wake_depth") or 0)
        parts = [
            "按计划唤醒处理下面的事项。先依据提供的最新上下文判断当前还需要做什么；"
            "需要使用记忆或日程时正常调用相应模块，其他工作按主管规则交给调度器。"
            "不要因为这是后台触发就扩大原目标。",
        ]
        if late_minutes >= 5:
            parts.append(
                f"注意：这次唤醒比计划晚了约 {late_minutes} 分钟（程序当时没有运行）。"
                "先判断原目标现在是否仍然成立；已经不成立就直接说明，不要为了补做而扩大范围。"
            )
        parts.append(_WAKE_ENVELOPE_NOTE.format(goal=goal))
        parts.append(f"这是这条唤醒链的第 {depth + 1} 次。")
        parts.append(f"计划目标：{goal}")
        # The supervisor prompt already auto-injects the home note, compressed
        # context, push log and recent history for the current conversation.
        # Keep them out of this JSON so an execute wake does not receive the
        # same material twice with different truncation limits.
        query_context = dict(context)
        default_conversation = dict(query_context.get("default_conversation") or {})
        for key in ("memory", "compressed_context", "pushes", "recent"):
            default_conversation.pop(key, None)
        if default_conversation:
            query_context["default_conversation"] = default_conversation
        else:
            query_context.pop("default_conversation", None)
        parts.append(f"最新上下文：{json.dumps(query_context, ensure_ascii=False)}")
        return "\n\n".join(parts)

    @staticmethod
    def _compose_wake_report(
        item: Dict[str, Any], context: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Report-only wake: no task, just tell the user what matters now."""
        from server.app.core_tool.core.chat_llm import Chat_llm

        goal = str(item.get("agent_task") or item.get("affairs") or "").strip()
        payload = {
            "这次唤醒要汇报的目标": goal,
            "现在": context.get("now"),
            "默认会话笔记（主管 AI 维护，不代表用户确认）": (
                context.get("default_conversation") or {}
            ).get("memory") or "",
            "较早对话压缩摘要": (context.get("default_conversation") or {}).get("compressed_context") or "",
            "主页最近推送记录（系统记录，不代表用户确认）": (
                context.get("default_conversation") or {}
            ).get("pushes") or "",
            "默认会话最近对话": (context.get("default_conversation") or {}).get("recent") or [],
            "上次唤醒": context.get("last_run"),
            "日程": {
                "今天": context.get("today_timeline") or [],
                "待触发": context.get("pending_today") or [],
            },
            "自上次以来的变化": context.get("since_last_run") or {},
        }
        prompt = (
            "你是助手的主动汇报。只根据给出的事实，用 1-3 句中文说明现在值得用户知道的事。"
            "有变化就说变化，没有变化就直说没有新情况；不要编造，不要罗列过程，不要用 Markdown 标题。"
        )
        try:
            text = str(
                Chat_llm(json.dumps(payload, ensure_ascii=False), prompt, flag=1) or ""
            ).strip()
        except Exception as exc:
            logger.warning("wake report generation failed: %s", exc)
            text = ""
        if not text or "LLM服务调用失败" in text or "API密钥未配置" in text:
            return {
                "success": False,
                "content": "计划唤醒汇报生成失败。",
                "response_state": "failed",
            }
        return {"success": True, "content": text, "response_state": "completed"}

    @staticmethod
    def _run_supervisor(query: str, *, context_conversation_id: str = "") -> Dict[str, Any]:
        from server.app.core_tool.core.chat_glm import task_processor_dispatch_queue
        from server.app.core_tool.core.task_processor import TaskProcessor

        # A planned wake is not a separate agent: it runs as the home
        # conversation, so its history and its memory are the same ones the
        # user sees.  `client_type=system` lets the UI label the turn.
        from .memory_identity import SHARED_CONVERSATION_ID

        cache_key = f"schedule_manager_{uuid.uuid4().hex[:16]}"
        def wake():
            return TaskProcessor().process_task(
                query,
                cache_key=cache_key,
                conversation_id=SHARED_CONVERSATION_ID,
                context_conversation_id=context_conversation_id
                or SHARED_CONVERSATION_ID,
                # The run must not impersonate the user in the transcript: it
                # reads the home conversation's context and memory, and only
                # what it chooses to push is written back (as an assistant
                # message, by _publish).
                persist_history=False,
                persist_blocks=False,
                client_type="system",
            )

        result = task_processor_dispatch_queue.run_scheduled(SHARED_CONVERSATION_ID, wake)
        if isinstance(result, dict):
            return result
        return {"success": False, "content": "主管没有返回可用结果。", "response_state": "failed"}

    @staticmethod
    def _post_run_decision(
        item: Dict[str, Any],
        context: Dict[str, Any],
        result: Dict[str, Any],
        *,
        round_index: int,
        previous_results: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        state = str(result.get("response_state") or "").strip().lower()
        if state in {"needs_user_input", "failed"}:
            return {
                "outcome": "need_user" if state == "needs_user_input" else "blocked",
                "user_message": str(result.get("content") or "").strip(),
                "continue_now": "",
                "next": None,
                "reason": state,
            }
        review = {
            "original_schedule": item,
            "context": context,
            "supervisor_result": result,
            "round": round_index + 1,
            "previous_results": list(previous_results or [])[-2:],
        }
        payload: Dict[str, Any] = {}
        try:
            from server.app.core_tool.core.chat_llm import Chat_llm_json

            raw = Chat_llm_json(
                message=json.dumps(review, ensure_ascii=False),
                prompt=_POST_RUN_PROMPT,
                flag=0,
            )
            payload = _json_object(raw)
        except Exception:
            payload = {}
        return ScheduleScheduler._normalize_decision(payload)

    @staticmethod
    def _normalize_decision(payload: Dict[str, Any]) -> Dict[str, Any]:
        """Validate one judgement; the judge has exactly one output shape."""
        decision = dict(payload or {})
        if not decision:
            # Never lose a useful result when the small judge is unavailable.
            return {
                "outcome": "need_user",
                "user_message": "",
                "continue_now": "",
                "next": None,
                "reason": "post_run_judge_unavailable",
            }

        outcome = str(decision.get("outcome") or "").strip().lower()
        if outcome not in {"done", "need_user", "blocked", "nothing_changed"}:
            outcome = "need_user"
        cont = str(decision.get("continue_now") or "").strip()[:4000]
        nxt = decision.get("next") if isinstance(decision.get("next"), dict) else None
        if nxt is not None:
            try:
                confidence = float(nxt.get("confidence") or 0.5)
            except (TypeError, ValueError):
                confidence = 0.5
            nxt = {
                "goal": str(nxt.get("goal") or "").strip()[:2000],
                "at": str(nxt.get("at") or "").strip()[:40],
                "why": str(nxt.get("why") or "").strip()[:500],
                "confidence": max(0.0, min(1.0, confidence)),
            }

        return {
            "outcome": outcome,
            "user_message": str(decision.get("user_message") or "").strip()[:2000],
            "continue_now": cont,
            "next": nxt,
            "reason": str(decision.get("reason") or "").strip()[:500],
        }

    _REPORT_MARKERS = (
        "只看",
        "只汇报",
        "只报告",
        "只检查",
        "不要动手",
        "别动手",
        "不要执行",
        "别执行",
        "不要操作",
        "别操作",
    )

    @classmethod
    def _resolve_wake_mode(cls, item: Dict[str, Any]) -> str:
        """One user-facing wake type; ``report`` is only an internal cheap path.

        A stored ``report`` is still honoured (internal callers / old records),
        and a goal that explicitly says "just look" skips the supervisor.
        """
        if str(item.get("wake_mode") or "").strip().lower() == "report":
            return "report"
        goal = str(item.get("agent_task") or item.get("affairs") or "").strip().lower()
        if any(marker in goal for marker in cls._REPORT_MARKERS):
            return "report"
        return "execute"

    def _quiet_shift(self, when: datetime) -> tuple[datetime, bool]:
        """Move a wake out of the quiet window instead of pinging at 3am."""
        start, end = self.quiet_start_hour, self.quiet_end_hour
        if start == end:
            return when, False
        in_quiet = when.hour >= start or when.hour < end
        if not in_quiet:
            return when, False
        if when.hour >= start:
            shifted = (when + timedelta(days=1)).replace(
                hour=end, minute=0, second=0, microsecond=0
            )
        else:
            shifted = when.replace(hour=end, minute=0, second=0, microsecond=0)
        return shifted, True

    def _dispatch_next_wake(
        self,
        item: Dict[str, Any],
        decision: Dict[str, Any],
        *,
        executed_goals: List[str],
        chain_id: str,
        depth: int,
        nochange_streak: int,
        mode: str,
    ) -> tuple[Optional[dict], str]:
        """Turn "set another wake" into a real record, or refuse with a reason."""
        nxt = decision.get("next")
        if not isinstance(nxt, dict):
            return None, ""
        goal = str(nxt.get("goal") or "").strip()
        why = str(nxt.get("why") or "").strip()
        when = schedule_manager._parse_datetime(str(nxt.get("at") or ""))
        if not goal or not why:
            return None, "next_missing_goal_or_why"
        if when is None:
            return None, "next_bad_time"
        if when <= schedule_now() + timedelta(minutes=self.min_lead_minutes):
            return None, "next_too_soon"
        if depth + 1 > self.max_chain_depth:
            return None, "chain_depth_exceeded"
        if self._is_repeat_goal(goal, executed_goals):
            return None, "duplicate_executed_goal"
        pending_wakes = [
            str(row.get("agent_task") or row.get("affairs") or "")
            for row in schedule_manager.list_all()
            if row.get("status") == schedule_manager.STATUS_PENDING
            and (row.get("kind") == "wake" or row.get("action") == "agent")
        ][-20:]
        if pending_wakes and self._is_repeat_goal(goal, pending_wakes):
            return None, "duplicate_pending_wake"
        if (
            str(decision.get("outcome") or "") == "nothing_changed"
            and nochange_streak + 1 >= self.max_nochange_runs
        ):
            return None, "no_change_limit"

        when, shifted = self._quiet_shift(when)
        created = schedule_manager.add(
            affairs=goal,
            date=when.strftime("%Y-%m-%d %H:%M:%S"),
            action="agent",
            agent_target="task_processor",
            agent_task=goal,
            source="schedule_followup",
            origin_conversation_id=str(item.get("origin_conversation_id") or "").strip() or None,
            wake_chain_id=chain_id,
            wake_depth=depth + 1,
            wake_why=why + ("（已避开安静时段）" if shifted else ""),
            wake_mode=mode,
        )
        return created, ""

    # -------------------------------------------------------------- publish

    @staticmethod
    def _publish(
        content: str,
        *,
        event_type: str,
        schedule: Optional[Dict[str, Any]] = None,
        conversation_id: str = "",
        schedule_run_id: str = "",
    ) -> None:
        text = str(content or "").strip()
        if not text:
            return
        item = dict(schedule or {})
        target = str(conversation_id or item.get("origin_conversation_id") or "").strip()
        payload = {
            "type": event_type,
            "data": text,
            "affair": item.get("affairs"),
            "date": item.get("date"),
            "schedule_id": item.get("id"),
            "schedule_run_id": str(schedule_run_id or item.get("run_id") or ""),
            "conversation_id": target,
        }
        try:
            from server.app.core_tool.core.main_manager.DailyRefreshManager import daily_refresh_manager

            # Desktop: a dedicated queue rendered by the global notice bar, so
            # it works on every page and can be filtered by conversation.
            daily_refresh_manager.put_schedule_notice(json.dumps(payload, ensure_ascii=False))
            # Mobile: unchanged channel (notification service pops it).
            daily_refresh_manager.put_message(json.dumps(payload, ensure_ascii=False), type=2)
        except Exception:
            logger.warning("schedule push failed", exc_info=True)
        try:
            # What was pushed is recorded separately from the model-maintained
            # shared note, so a later save of that note cannot erase it.
            from .wake_push_log import wake_push_log
            from .memory_identity import SHARED_CONVERSATION_ID

            wake_push_log.append(SHARED_CONVERSATION_ID, text[:120])
        except Exception:
            logger.warning("schedule push memory write failed", exc_info=True)
        if target:
            try:
                from .history_manager import history_manager

                history_manager.add_dialogue(
                    "",
                    text,
                    session_id=get_memory_owner_session_id(),
                    client_type="system",
                    conversation_id=target,
                )
            except Exception:
                logger.warning("schedule message history write failed", exc_info=True)

    def _append_run(self, record: Dict[str, Any]) -> None:
        """Single writer for the run log; readers live in ``schedule_runs``."""
        with self._state_lock:
            from .schedule_runs import append as append_run_row

            append_run_row(record)


schedule_scheduler = ScheduleScheduler()


def start_schedule_scheduler() -> None:
    schedule_scheduler.start()


def stop_schedule_scheduler() -> None:
    schedule_scheduler.stop()
