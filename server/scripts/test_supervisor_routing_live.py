"""Live first-step tool-choice smoke for the current supervisor prompt.

This calls the configured system model (``SYSTEM_LLM_*``) with only the static
routing prompt, then checks the single JSON decision it returns.  It does not
execute tools, touch conversation data, or prove multi-step behaviour.  Use it
as a quick usability check after changing the prompt or tool contracts.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, List


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.core.chat_llm import Chat_llm_json
from server.app.prompt.supervisor_prompt_v2 import render_task_processing_prompt


BASE_TOOLS = [
    "memory_search",
    "memory_timeline",
    "file",
    "meeting",
    "check",
    "delegate_agent",
    "role_builder",
    "schedule",
    "final_answer",
]
HOME_TOOLS = [*BASE_TOOLS, "library"]


CASES: List[Dict[str, Any]] = [
    {
        "id": "memory_search",
        "task": "我以前对晨间写作有什么偏好？",
        "expect": {"tool": "memory_search"},
    },
    {
        "id": "memory_timeline",
        "task": "我上周说过哪些关于账号迁移的安排？",
        "expect": {"tool": "memory_timeline"},
    },
    {
        "id": "file_read",
        "task": "读一下 work/notes.md 的内容。",
        "expect": {"tool": "file"},
    },
    {
        "id": "schedule",
        "task": "明早 9 点提醒我给客户发周报。",
        "expect": {"tool": "schedule"},
    },
    {
        "id": "consult",
        "task": "我们有一个内部周报自动生成工具项目，技术路线还没定。请你先找几个 CLI 讨论一下技术方案和分工，不要开始执行。",
        "expect": {"tool": "delegate_agent", "operation": "consult"},
    },
    {
        "id": "execute_codex",
        "task": "调用 codex 帮我审查 src/app.js 并给我修改建议。",
        "expect": {"tool": "delegate_agent", "operation": "execute", "agent": "codex"},
    },
    {
        "id": "role_begin",
        "task": "帮我设计一个新的 Workbench 角色。",
        "expect": {"tool": "role_builder", "operation": "begin"},
    },
    {
        "id": "library_trash",
        "task": "看看文件库回收站里有什么。",
        "expect": {"tool": "library", "operation": "trash"},
        "home": True,
    },
    {
        "id": "library_plan",
        "task": "把 library/旧报告.pdf 移到 library/报告/，先给我方案。",
        "expect": {"tool": "library", "operation": "plan", "action": "move"},
        "home": True,
    },
    {
        "id": "missing_info",
        "task": "这个 Python 脚本报错了，帮我修一下并说明原因。",
        "expect": {"tool": "final_answer", "response_state": "needs_user_input"},
    },
    {
        "id": "file_batch",
        "task": "一次帮我读 work/a.md 和 work/b.md，再搜一下 work 里哪些文件提到 TODO。",
        "expect": {"tool": "file", "commands_min": 2},
    },
]


def parse_decision(raw: Any) -> Dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    text = str(raw or "").strip()
    try:
        data = json.loads(text)
    except Exception:
        return {"_parse_error": text[:400]}
    return data if isinstance(data, dict) else {"_parse_error": text[:400]}


def matches(data: Dict[str, Any], expect: Dict[str, Any]) -> bool:
    for key, value in expect.items():
        if key == "action":
            actions = data.get("actions")
            if not isinstance(actions, list) or not any(
                isinstance(item, dict) and str(item.get("action") or "") == value
                for item in actions
            ):
                return False
        elif key == "commands_min":
            commands = data.get("commands")
            if not isinstance(commands, list) or len(commands) < int(value):
                return False
        elif str(data.get(key) or "") != str(value or ""):
            return False
    return True


def main() -> int:
    summary = []
    passed = 0
    for case in CASES:
        tools = HOME_TOOLS if case.get("home") else BASE_TOOLS
        prompt = render_task_processing_prompt(tools, library_manager=bool(case.get("home")))
        raw = ""
        data: Dict[str, Any] = {}
        ok = False
        for attempt in range(3):
            raw = Chat_llm_json(message=case["task"], prompt=prompt)
            data = parse_decision(raw)
            ok = not data.get("_parse_error") and matches(data, case["expect"])
            if ok:
                break
            if attempt < 2:
                time.sleep(0.4)
        passed += int(ok)
        keep = {
            key: data.get(key)
            for key in ("tool", "operation", "kind", "agent", "response_state")
            if data.get(key) not in (None, "")
        }
        if data.get("actions"):
            keep["actions"] = len(data.get("actions") or [])
        if data.get("commands"):
            keep["commands"] = len(data.get("commands") or [])
        summary.append(
            {
                "id": case["id"],
                "task": case["task"],
                "expect": case["expect"],
                "actual": keep if not data.get("_parse_error") else data["_parse_error"],
                "raw": str(raw)[:600],
                "ok": ok,
            }
        )
        print(json.dumps({"id": case["id"], "ok": ok, **keep}, ensure_ascii=False))
    print(json.dumps({"passed": passed, "total": len(summary)}, ensure_ascii=False))
    if passed != len(summary):
        print(json.dumps({"failures": [item for item in summary if not item["ok"]]}, ensure_ascii=False, indent=2))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
