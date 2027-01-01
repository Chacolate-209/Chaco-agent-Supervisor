"""Community state is outside the CLI workspace. Only the service commits replies."""
from __future__ import annotations

import json
import logging
import re
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

from ._base_cli import ask_resident

logger = logging.getLogger("RoleBase")
WEEK = 7 * 86400
ROOMS = (
    "蓝房", "粉房", "月白房", "暖橙房", "花园", "讨论室", "留言板", "信箱",
    "游乐厅", "咖啡吧", "维修间", "风洞室", "烘焙房", "照相馆", "海洋馆",
)


def _text(value, maximum):
    return value.strip()[:maximum] if isinstance(value, str) else ""


def _letter(sender, text, recipient=""):
    return {"id": uuid.uuid4().hex, "sender": sender, "text": text, "to": recipient, "at": int(time.time())}


def _dump(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)


class BaseMixin:
    @property
    def _community_file(self):
        return self.data_root / "agent_workbench" / "community.json"

    def _base_read(self):
        path = self._community_file
        if not path.exists():
            return {
                "enabled": False,
                "clock": "09:00",
                "last_day": "",
                "board": [],
                "mail": {},
                "topics": [],
                "residents": {},
                "queue": [],
            }
        state = json.loads(path.read_text(encoding="utf-8"))
        recent = [m for m in state["board"] if m["at"] > time.time() - WEEK]
        if len(recent) != len(state["board"]):
            state["board"] = recent
            _dump(path, state)
        return state

    def _residents(self):
        with self._lock:
            return {
                str(p["id"]): p
                for p in self._read_agents()
                if isinstance(p, dict) and re.fullmatch(r"[a-zA-Z0-9_-]{1,96}", str(p.get("id") or ""))
            }

    @staticmethod
    def _enqueue(state, profiles, *, daily=False, topic=None):
        for key in profiles:
            if topic and (key not in topic["audience"] or key in topic["answers"]):
                continue
            job = next((j for j in state["queue"] if j["role"] == key), None)
            if not job:
                job = {"role": key, "daily": False, "topics": []}
                state["queue"].append(job)
            if daily:
                job["daily"] = True
            if topic and topic["id"] not in job["topics"]:
                job["topics"].append(topic["id"])

    def base_request(self, payload=None):
        profiles = self._residents()
        with self._base_lock:
            state = self._base_read()
            if payload is not None:
                action = payload.get("action")
                if action in ("post", "mail", "topic"):
                    limit = 1200 if action == "topic" else 300
                    text = _text(payload.get("text"), limit + 1)
                    if not text or len(text) > limit:
                        raise ValueError(f"请填写 1–{limit} 字的内容")
                    if action == "post":
                        state["board"].insert(0, _letter("user", text))
                    elif action == "mail":
                        target = _text(payload.get("to"), 96)
                        if target not in profiles:
                            raise ValueError("收件角色不存在")
                        state["mail"].setdefault(target, []).insert(0, _letter("user", text, target))
                    else:
                        if not profiles:
                            raise ValueError("请先创建角色")
                        topic = {
                            **_letter("user", text),
                            "answers": {},
                            "errors": {},
                            "audience": {k: p.get("name", k) for k, p in profiles.items()},
                        }
                        state["topics"].insert(0, topic)
                        if payload.get("now") is True:
                            self._enqueue(state, profiles, topic=topic)
                elif action == "collect":
                    topic = next((t for t in state["topics"] if t["id"] == payload.get("id")), None)
                    if not topic:
                        raise ValueError("讨论不存在")
                    self._enqueue(state, profiles, topic=topic)
                elif action == "settings":
                    clock = _text(payload.get("clock"), 6)
                    if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", clock):
                        raise ValueError("请输入有效时间")
                    state.update(clock=clock, enabled=payload.get("enabled") is True)
                else:
                    raise ValueError("未知的基地操作")
                _dump(self._community_file, state)
            self._start_base_worker(state)
            # Owner only. Never give a CLI this response or the private store.
            return {
                **state,
                "roles": [
                    {field: p.get(field) for field in ("id", "name", "cli_provider", "schedule", "core_goal")}
                    for p in profiles.values()
                ],
            }

    def tick_base(self, now=None):
        if not self._community_file.exists():
            return
        now = now or datetime.now()
        day = now.date().isoformat()
        with self._base_lock:
            state = self._base_read()
            if state["enabled"] and now.strftime("%H:%M") >= state["clock"] and state["last_day"] != day:
                self._enqueue(state, self._residents(), daily=True)
                state["last_day"] = day
                _dump(self._community_file, state)
            self._start_base_worker(state)

    def _start_base_worker(self, state):
        if not state["queue"] or (self._base_worker and self._base_worker.is_alive()):
            return
        self._base_worker = threading.Thread(target=self._drain_base, name="role-base", daemon=True)
        self._base_worker.start()

    def _drain_base(self):
        # Keep the job on disk during inference. A restart resumes outstanding work.
        stop = getattr(self, "_role_schedule_stop", None)
        while stop is None or not stop.is_set():
            with self._base_lock:
                state = self._base_read()
                if not state["queue"]:
                    self._base_worker = None
                    return
                job = state["queue"][0]
                key = job["role"]
                daily = job["daily"]
                pending = [
                    t
                    for t in reversed(state["topics"])
                    if key in t["audience"]
                    and key not in t["answers"]
                    and (daily or t["id"] in job["topics"])
                ]
                topics = {t["id"]: t["text"] for t in (pending[:5] if daily else pending[:1])}
                mail = (
                    [m for m in reversed(state["mail"].get(key, [])) if not m.get("read")][:6]
                    if daily
                    else []
                )
            profiles = self._residents()
            reply, error = {}, ""
            try:
                if key not in profiles:
                    error = "角色已移除"
                elif daily or topics:
                    with self._role_lock(key):
                        if stop and stop.is_set():
                            return
                        profiles = self._residents()
                        if key in profiles:
                            reply = self._ask_base(profiles, key, topics, mail, state["board"][:4], daily)
            except Exception as exc:
                logger.warning("base role %s failed: %s", key, type(exc).__name__)
                error = str(exc)[:140] if isinstance(exc, ValueError) else "调用失败，请检查角色的 CLI"
            with self._base_lock:
                state = self._base_read()
                # A collection can be requested while a different topic is running.
                current = state["queue"][0]
                current["topics"] = [
                    i
                    for i in current["topics"]
                    if i not in topics
                    and any(t["id"] == i and key not in t["answers"] for t in state["topics"])
                ]
                if daily:
                    current["daily"] = False
                if key not in profiles or not (current["topics"] or current["daily"]):
                    state["queue"].pop(0)
                self._commit_base(state, key, self._residents(), reply, topics, mail, daily, error)
                _dump(self._community_file, state)

    def _ask_base(self, profiles, key, topics, mail, board, daily):
        workspace = self._community_file.parent / "base"
        for role in profiles:
            folder = workspace / role
            if folder.resolve() != workspace.resolve() / role:
                raise ValueError("角色目录无效")
            folder.mkdir(parents=True, exist_ok=True)
        context = {"id": key, "topics": topics}
        if daily:
            context.update(
                roles={k: p.get("name") for k, p in profiles.items()},
                rooms=ROOMS,
                board=board,
                inbox=mail,
                date=datetime.now().date().isoformat(),
            )
        prompt = (Path(__file__).parents[2] / "prompt/skills/base-community/SKILL.md").read_text(
            encoding="utf-8"
        )
        persona = {
            k: _text(profiles[key].get(k), 700)
            for k in ("name", "persona", "duties", "core_goal", "system_prompt", "rules")
        }
        prompt += "\n角色资料：" + json.dumps(persona, ensure_ascii=False)
        prompt += ("\n每日活动" if daily else "\n仅回答讨论，不安排活动、不发信") + "：" + json.dumps(context, ensure_ascii=False)
        raw = ask_resident(profiles[key], prompt, workspace)
        reply = self._parse_json_object(raw)
        if (
            not reply
            or not isinstance(reply.get("answers", {}), dict)
            or not (
                isinstance(reply.get("route"), list)
                or isinstance(reply.get("answers"), dict)
                or isinstance(reply.get("post"), str)
                or isinstance(reply.get("letter"), dict)
            )
        ):
            raise ValueError("未收到有效的基地回复")
        return reply

    @staticmethod
    def _commit_base(state, key, profiles, reply, topics, mail, daily, error):
        if key not in profiles:
            return
        resident = state["residents"].setdefault(key, {})
        answers = reply.get("answers")
        for t in state["topics"]:
            if t["id"] not in topics or key in t["answers"]:
                continue
            text = _text(answers.get(t["id"]), 1800) if isinstance(answers, dict) else ""
            if text:
                t["answers"][key] = _letter(key, text)
                t["errors"].pop(key, None)
            else:
                t["errors"][key] = error or "未收到回答，可以重试"
        resident.update(at=int(time.time()), error=error)
        if not daily or error:
            return
        for m in state["mail"].get(key, []):
            if any(m["id"] == sent["id"] for sent in mail):
                m["read"] = True
        post = _text(reply.get("post"), 300)
        if post:
            state["board"].insert(0, _letter(key, post))
        letter = reply.get("letter")
        if isinstance(letter, dict):
            target = _text(letter.get("to"), 96)
            text = _text(letter.get("text"), 300)
            if target in profiles and target != key and text:
                state["mail"].setdefault(target, []).insert(0, _letter(key, text, target))
        route = reply.get("route")
        resident["route"] = [r for r in route if r in ROOMS][:6] if isinstance(route, list) else []
        resident["day"] = datetime.now().date().isoformat()
