"""Per-turn progress and cancellation. No state is shared between conversations."""
from __future__ import annotations

import hashlib
import json
import os
import shlex
import threading
import time
from contextvars import ContextVar, copy_context
from queue import Empty, Queue

current_turn: ContextVar[SupervisorTurn | None] = ContextVar("supervisor_turn", default=None)


class TurnStopped(Exception):
    pass


def _seconds(key: str, fallback: int) -> int:
    try:
        return max(1, int(os.getenv(key) or fallback))
    except ValueError:
        return fallback


def _digest(value) -> bytes:
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(text.encode()).digest()


class SupervisorTurn:
    def __init__(self, cancel: threading.Event | None = None):
        self.cancel = cancel or threading.Event()
        self.started = time.monotonic()
        self.budget = _seconds("CHACO_SUPERVISOR_TIMEOUT_SECONDS", 900)
        self.deadline = self.started + self.budget
        self.wall_deadline = self.deadline + _seconds("CHACO_SUPERVISOR_CLI_WAIT_SECONDS", 3600)
        self.waiting = False
        self.calls = set()
        self.evidence = set()
        self.revisions = {}
        self.streak = 0

    def stopped(self):
        now = time.monotonic()
        return self.cancel.is_set() or now >= self.wall_deadline or (not self.waiting and now >= self.deadline)

    def check(self):
        if self.cancel.is_set():
            raise TurnStopped("已停止本轮任务。已完成的操作会保留。")
        if self.stopped():
            raise TurnStopped("本轮处理超时，已停止继续调用。请核对已完成的操作。")

    def hint(self):
        remaining = int(min(self.wall_deadline, self.deadline) - time.monotonic())
        if remaining <= self.budget / 4:
            return f"本轮可用时间约剩 {max(0, remaining)} 秒，优先汇报已有结果和未完成项。"
        return ""

    def model_call(self, function, **kwargs):
        """A stalled HTTP retry must not hold the shared supervisor lock.
        Only the stateless model request runs off-thread. Late replies are discarded.
        """
        self.check()
        out = Queue(maxsize=1)

        def request():
            try:
                out.put((True, function(**kwargs)))
            except Exception as exc:
                out.put((False, exc))

        threading.Thread(target=copy_context().run, args=(request,), daemon=True,
                         name="supervisor-model").start()
        while True:
            self.check()
            try:
                ok, value = out.get(timeout=0.2)
            except Empty:
                continue
            self.check()
            if not ok:
                raise value
            return value

    def run_tool(self, handler, plan, user_input):
        self.check()
        wait = plan["tool"] == "delegate_agent" or (
            plan["tool"] == "role_builder" and plan.get("operation") == "author")
        before = time.monotonic()
        self.waiting = wait
        try:
            return handler(plan, user_input)
        finally:
            if wait:
                self.deadline += time.monotonic() - before
            self.waiting = False

    def signature(self, plan, conversation_id):
        tool = plan.get("tool")
        params = plan.get("params") or {}
        operation = params.get("operation")
        version = None
        if tool == "file":
            from .supervisor_fs import get_cwd, READ_COMMANDS, _resolve
            command = params.get("command", "")
            if params.get("commands") is not None:
                from .supervisor_fs import normalize_file_batch

                version = [self.revisions.get("file", 0)]
                try:
                    entries = normalize_file_batch(params.get("commands"))
                    normalized_entries = []
                    for entry in entries:
                        try:
                            tokens = shlex.split(entry["command"])
                        except ValueError:
                            tokens = []
                        normalized_entry = {"command": tokens}
                        for key in ("content", "old_text", "new_text"):
                            if key in entry:
                                normalized_entry[key] = entry[key]
                        normalized_entries.append(normalized_entry)
                        if tokens and tokens[0] in READ_COMMANDS:
                            # Changes made externally can also make a second read useful.
                            if tokens[0] in {"head", "tail", "cat", "stat", "extract"}:
                                try:
                                    path = _resolve(conversation_id, tokens[-1])[2]
                                    stat = path.stat()
                                    version.extend([stat.st_size, stat.st_mtime_ns])
                                except (OSError, ValueError, RuntimeError):
                                    pass
                    params = {**params, "commands": normalized_entries}
                except (OSError, ValueError, RuntimeError):
                    pass
                version = [get_cwd(conversation_id), version]
            else:
                try:
                    tokens = shlex.split(command)
                    if tokens and tokens[0] in READ_COMMANDS:
                        version = [self.revisions.get("file", 0)]
                        # Changes made externally can also make a second read useful.
                        if tokens[0] in {"head", "tail", "cat", "stat", "extract"}:
                            path = _resolve(conversation_id, tokens[-1])[2]
                            stat = path.stat()
                            version.extend([stat.st_size, stat.st_mtime_ns])
                    params = {**params, "command": tokens}
                except (OSError, ValueError, RuntimeError):
                    pass
                version = [get_cwd(conversation_id), version]
        elif tool in {"schedule", "meeting"} and operation == "read":
            version = self.revisions.get(tool, 0)
        elif tool == "delegate_agent" and operation == "audit":
            version = self.revisions.get(params.get("package_id"), 0)
        return _digest([tool, params, version, plan.get("protocol_error")])

    def observe(self, plan, result, manager, previously_open):
        tool = plan.get("tool")
        params = plan.get("params") or {}
        operation = params.get("operation")
        payload = result.get("result") or {}
        if not isinstance(payload, dict):
            payload = {}
        progress = False
        if result.get("success") and not payload.get("duplicate_blocked"):
            message = result.get("message") or result.get("content") or ""
            evidence = []
            if tool == "file":
                if payload.get("batch"):
                    for item in payload.get("results") or []:
                        if not isinstance(item, dict) or not item.get("success"):
                            continue
                        item_command = str(item.get("command") or "")
                        verb = item_command.strip().partition(" ")[0].lower()
                        if item.get("read_result"):
                            block_id = item.get("block_id")
                            block = manager.get_block(block_id) if block_id else None
                            evidence.append(block.data if block is not None else item.get("message"))
                        elif verb not in {"cd", "pwd"} and item.get("changed", True):
                            self.revisions["file"] = self.revisions.get("file", 0) + 1
                            evidence.append([item_command, item.get("message")])
                        elif verb in {"cd", "pwd"}:
                            evidence.append(item.get("message"))
                elif payload.get("read_result"):
                    evidence.append(payload.get("output"))
                else:
                    verb = str(params.get("command") or "").strip().partition(" ")[0].lower()
                    if verb not in {"cd", "pwd"} and payload.get("changed", True):
                        self.revisions["file"] = self.revisions.get("file", 0) + 1
                        evidence.append([message, params.get("content"), params.get("new_text")])
                    elif verb in {"cd", "pwd"}:
                        evidence.append(message)
            elif tool in {"memory_search", "memory_timeline", "check"}:
                for bid in payload.get("data_block_ids") or []:
                    block = manager.get_block(bid)
                    if not block or block.metadata.get("internal_log"):
                        continue
                    if tool == "check" and bid in previously_open:
                        continue
                    evidence.append(block.data)
            elif tool == "delegate_agent":
                pid = payload.get("package_id") or result.get("package_id") or params.get("package_id")
                if operation == "execute" and pid:
                    self.revisions[pid] = self.revisions.get(pid, 0) + 1
                evidence.append([operation, pid, payload.get("status"), payload.get("result_capsule") or message])
            elif tool == "library":
                if operation == "plan":
                    # The random approval code is not evidence of progress;
                    # the same proposed operations must count as the same plan.
                    evidence.append([operation, payload.get("preview") or []])
                else:
                    evidence.append([operation, payload])
            else:
                if tool in {"schedule", "meeting"} and operation != "read":
                    self.revisions[tool] = self.revisions.get(tool, 0) + 1
                evidence.append(payload.get("draft_context") or message)
            for item in evidence:
                if not item:
                    continue
                key = _digest([tool, item])
                if key not in self.evidence:
                    progress = True
                    self.evidence.add(key)
        self.streak = 0 if progress else self.streak + 1
