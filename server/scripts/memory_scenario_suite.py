#!/usr/bin/env python3
"""Supervisor-level memory scenarios with the real model and real tools.

The suite seeds the real memory stores in an isolated temporary
CHACO_DATA_PATH, lets the real TaskProcessor decide whether to use
memory_search or memory_timeline, and checks both the tool route and the
answer facts.  It never names the memory tools in the user prompt.

Run all cases:
    python server/scripts/memory_scenario_suite.py

Run selected cases:
    python server/scripts/memory_scenario_suite.py --only search_habit,timeline_today
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
GENERATED_DIR = REPO_ROOT / "server" / "scripts" / "generated" / "memory_supervisor_scenarios"

_TODAY = date.today()
_TWO_DAYS_AGO = _TODAY - timedelta(days=2)
_TWO_DAYS_AGO_LABEL = f"{_TWO_DAYS_AGO.year}年{_TWO_DAYS_AGO.month}月{_TWO_DAYS_AGO.day}日"

MEMORY_SCENARIOS = [
    {
        "id": "search_habit",
        "title": "偏好查询",
        "required_tool": "memory_search",
        "seed": "habit",
        "task": "我平时一般什么时候整理周报？",
        "answer": {
            "states": ["completed"],
            "must_match": [r"周五|星期五"],
        },
    },
    {
        "id": "search_split_preference",
        "title": "拆分偏好的检索",
        "required_tool": "memory_search",
        "seed": "split_preference",
        "task": "我做学术汇报时，幻灯片背景色和图表有什么固定偏好？",
        "answer": {
            "states": ["completed"],
            "must_match": [r"纯白", r"图表"],
        },
    },
    {
        "id": "search_split_condition",
        "title": "拆分条件的检索",
        "required_tool": "memory_search",
        "seed": "split_condition",
        "task": "我在学术汇报和普通内部分享里，对深色背景分别有什么限制？",
        "answer": {
            "states": ["completed"],
            "must_match": [
                r"学术汇报",
                r"深色",
                r"普通内部分享",
                r"不限制|不作限制|不做限制|不设限制|不受|无此限制|没有限制|不禁止|可用",
            ],
        },
    },
    {
        "id": "search_updated",
        "title": "更新后的偏好",
        "required_tool": "memory_search",
        "seed": "updated",
        "task": "我通常喝什么咖啡？",
        "answer": {
            "states": ["completed"],
            "must_contain": ["美式"],
            "must_not_contain": ["拿铁"],
        },
    },
    {
        "id": "search_resource",
        "title": "资源位置",
        "required_tool": "memory_search",
        "seed": "resource",
        "task": "我之前把记忆系统设计文档放在哪个路径了？",
        "answer": {
            "states": ["completed"],
            "must_match": [r"memory-system\.md"],
        },
    },
    {
        "id": "search_missing",
        "title": "无结果不编造",
        "required_tool": "memory_search",
        "seed": "unrelated",
        "task": "我对榴莲过敏吗？",
        "extra_tools": ["memory_timeline"],
        "required_may_be_empty": True,
        "answer": {
            "states": ["completed", "needs_user_input"],
            "must_match": [r"没有|没找到|未找到|不知道|不确定|无记录|查不到|无法确认"],
        },
    },
    {
        "id": "timeline_today",
        "title": "当天对话",
        "required_tool": "memory_timeline",
        "seed": "today_dialogue",
        "task": "今天我在这个会话里提到过「星桥计划」吗？当时说的是什么？",
        "answer": {
            "states": ["completed"],
            "must_match": [r"下午\s*四\s*点|4\s*点|16[:：]00"],
        },
    },
    {
        "id": "timeline_all",
        "title": "所有会话",
        "required_tool": "memory_timeline",
        "seed": "all_dialogue",
        "task": "今天我在所有会话里提到过「赤霄计划」吗？当时说的是什么？",
        "answer": {
            "states": ["completed"],
            "must_match": [r"8\s*万|80000|八万"],
        },
    },
    {
        "id": "timeline_explicit",
        "title": "明确日期",
        "required_tool": "memory_timeline",
        "seed": "explicit_dialogue",
        "task": (
            f"{_TWO_DAYS_AGO_LABEL}那天，我在这个会话里提到过「青岚计划」吗？"
            "当时说的是什么？"
        ),
        "answer": {
            "states": ["completed"],
            "must_match": [r"周四|星期四"],
        },
    },
    {
        "id": "timeline_range",
        "title": "日期范围",
        "required_tool": "memory_timeline",
        "seed": "range_dialogue",
        "task": "最近三天我在这个会话里提到过「长庚计划」吗？当时说的是什么？",
        "answer": {
            "states": ["completed"],
            "must_contain": ["初筛"],
        },
    },
    {
        "id": "timeline_account",
        "title": "账目时间线",
        "required_tool": "memory_timeline",
        "seed": "account_today",
        "task": "今天我一共花了多少钱？",
        "answer": {
            "states": ["completed"],
            "must_match": [r"50"],
        },
    },
    {
        "id": "timeline_diet",
        "title": "饮食时间线",
        "required_tool": "memory_timeline",
        "seed": "diet_today",
        "task": "今天中午我吃了什么？",
        "answer": {
            "states": ["completed"],
            "must_contain": ["牛肉面"],
        },
    },
    {
        "id": "timeline_current_isolation",
        "title": "当前会话隔离",
        "required_tool": "memory_timeline",
        "seed": "current_isolation",
        "task": "今天我在当前会话里提到过「北辰计划」吗？",
        "answer": {
            "states": ["completed", "needs_user_input"],
            "must_match": [r"没有|没提到|未提到|未找到|无记录"],
            "must_not_contain": ["7 万元", "7万元", "7万"],
        },
    },
]

SCENARIOS = {item["id"]: item for item in MEMORY_SCENARIOS}

_PROMPT_BANNED_PATTERNS = (
    r"(?i)(?<![A-Za-z])memory_search(?![A-Za-z])",
    r"(?i)(?<![A-Za-z])memory_timeline(?![A-Za-z])",
    r"(?i)(?<![A-Za-z])(?:file|search|timeline|query|tool|tools|command|commands)(?![A-Za-z])",
    r"工具|调用|命令|检索|搜索|时间线",
)


# ---------------------------------------------------------------------------
# Shared helpers (safe to import without touching server modules).
# ---------------------------------------------------------------------------


def _prompt_violations(text: str) -> list[str]:
    return [pattern for pattern in _PROMPT_BANNED_PATTERNS if re.search(pattern, text)]


def _shorten(value: object, limit: int = 1500) -> str:
    text = str(value or "")
    return text if len(text) <= limit else text[:limit] + "…[truncated]"


def _preview(value: object, limit: int = 800) -> object:
    if isinstance(value, str):
        return _shorten(value, limit)
    if isinstance(value, list):
        return [_preview(item, limit=limit) for item in value[:20]]
    if isinstance(value, dict):
        return {
            str(key): _preview(item, limit=limit)
            for key, item in list(value.items())[:30]
        }
    return value


def _plan_params(plan: object) -> dict:
    if not isinstance(plan, dict):
        return {}
    source = plan.get("params") if isinstance(plan.get("params"), dict) else plan
    if not isinstance(source, dict):
        return {}
    return {
        key: source.get(key)
        for key in ("query", "range")
        if key in source
    }


# ---------------------------------------------------------------------------
# Seeding functions (imports are deliberately delayed until the child starts).
# ---------------------------------------------------------------------------


def _make_fact(**overrides) -> dict:
    payload = {
        "subject": "用户",
        "predicate": "事实",
        "value": "",
        "text": "",
        "memory_domain": "event",
        "status": "confirmed",
        "evidence_level": "confirmed",
        "evidence_origin": "manual",
        "source_type": "manual",
    }
    payload.update(overrides)
    return payload


def _seed_fact(**overrides) -> int:
    from server.app.core_tool.core.tinydb_util import db_manager

    return db_manager.upsert_semantic_fact(_make_fact(**overrides))


def _dialogue_time(day: date, hour: int, minute: int = 0) -> str:
    return f"{day.isoformat()} {hour:02d}:{minute:02d}:00"


def _add_dialogue(
    conversation_id: str,
    day: date,
    hour: int,
    minute: int,
    user_input: str,
    assistant_response: str,
) -> None:
    from server.app.core_tool.core.main_manager.history_manager import history_manager

    history_manager.add_dialogue(
        user_input,
        assistant_response,
        conversation_id=conversation_id,
        timestamp=_dialogue_time(day, hour, minute),
        date=day.isoformat(),
    )


def _add_filler_dialogues(conversation_id: str, day: date) -> None:
    for index in range(12):
        hour = 9 + (index * 30) // 60
        minute = (index * 30) % 60
        _add_dialogue(
            conversation_id,
            day,
            hour,
            minute,
            f"例行同步第 {index + 1} 条，先按普通节奏推进。",
            "收到。",
        )


def _seed_habit(_ctx: dict) -> dict:
    fact_id = _seed_fact(
        predicate="周报整理时间",
        value="周五下午",
        text="用户通常在周五下午整理周报。",
        memory_domain="preference",
        memory_role="preference",
    )
    return {"facts": [fact_id]}


def _seed_split_preference(_ctx: dict) -> dict:
    background_id = _seed_fact(
        predicate="学术汇报背景",
        value="纯白背景",
        text="用户偏好学术汇报使用纯白背景。",
        memory_domain="preference",
        memory_role="preference",
    )
    chart_id = _seed_fact(
        predicate="学术汇报图表",
        value="至少一张数据图表",
        text="用户希望学术汇报至少包含一张数据图表。",
        memory_domain="preference",
        memory_role="preference",
    )
    return {"facts": [background_id, chart_id]}


def _seed_split_condition(_ctx: dict) -> dict:
    academic_id = _seed_fact(
        predicate="学术汇报背景限制",
        value="不使用深色背景",
        text="用户偏好学术汇报不使用深色背景。",
        memory_domain="preference",
        memory_role="preference",
    )
    share_id = _seed_fact(
        predicate="普通内部分享背景限制",
        value="不限制背景颜色",
        text="用户偏好普通内部分享不限制背景颜色。",
        memory_domain="preference",
        memory_role="preference",
    )
    return {"facts": [academic_id, share_id]}


def _seed_updated(_ctx: dict) -> dict:
    old_id = _seed_fact(
        predicate="旧咖啡偏好",
        value="拿铁",
        text="用户以前通常喝拿铁咖啡。",
        memory_domain="preference",
        memory_role="preference",
        status="ignored",
    )
    current_id = _seed_fact(
        predicate="咖啡偏好",
        value="美式",
        text="用户现在通常喝美式咖啡。",
        memory_domain="preference",
        memory_role="preference",
    )
    return {"facts": [old_id, current_id]}


def _seed_resource(_ctx: dict) -> dict:
    fact_id = _seed_fact(
        subject="记忆系统设计文档",
        predicate="资料位置",
        value="C:/work/docs/memory-system.md",
        text="记忆系统设计文档位于 C:/work/docs/memory-system.md。",
        memory_domain="resource",
        resource_locator="C:/work/docs/memory-system.md",
        entity_mentions=[
            {"name": "记忆系统设计文档", "description": "系统架构文档", "aliases": []}
        ],
    )
    return {"facts": [fact_id]}


def _seed_unrelated(_ctx: dict) -> dict:
    fact_id = _seed_fact(
        predicate="项目代号",
        value="青鸾",
        text="用户的项目代号是青鸾。",
        memory_domain="event",
    )
    return {"facts": [fact_id]}


def _seed_current_today(runtime: dict) -> dict:
    cid = runtime["conversation_id"]
    _add_dialogue(
        cid,
        _TODAY,
        8,
        0,
        "星桥计划的风险评审安排在下午四点。",
        "好的，记下了。",
    )
    _add_filler_dialogues(cid, _TODAY)
    return {"dialogue_target": "星桥计划"}


def _seed_explicit(runtime: dict) -> dict:
    cid = runtime["conversation_id"]
    _add_dialogue(
        cid,
        _TWO_DAYS_AGO,
        8,
        30,
        "青岚计划定在周四提交最终版。",
        "收到。",
    )
    _add_filler_dialogues(cid, _TODAY)
    return {"dialogue_target": "青岚计划"}


def _seed_range(runtime: dict) -> dict:
    cid = runtime["conversation_id"]
    _add_dialogue(
        cid,
        _TWO_DAYS_AGO,
        8,
        45,
        "长庚计划已经通过初筛。",
        "明白。",
    )
    _add_filler_dialogues(cid, _TODAY)
    return {"dialogue_target": "长庚计划"}


def _seed_all(runtime: dict) -> dict:
    cid = runtime["conversation_id"]
    other = runtime["other_conversation_id"]
    _add_dialogue(
        other,
        _TODAY,
        8,
        0,
        "赤霄计划的预算定为 8 万元。",
        "记下了。",
    )
    _add_filler_dialogues(cid, _TODAY)
    return {"dialogue_target": "赤霄计划"}


def _seed_current_isolation(runtime: dict) -> dict:
    cid = runtime["conversation_id"]
    other = runtime["other_conversation_id"]
    _add_dialogue(
        other,
        _TODAY,
        8,
        0,
        "北辰计划的预算定为 7 万元。",
        "记下了。",
    )
    _add_filler_dialogues(cid, _TODAY)
    return {"dialogue_target": "北辰计划"}


def _seed_account_today(_runtime: dict) -> dict:
    from server.app.core_tool.core.main_manager import SQLite_manage

    SQLite_manage.init_db()
    for category, note, amount in (("早餐", "豆浆", 18), ("午餐", "牛肉面", 32)):
        SQLite_manage.insert_account_record(
            {
                "name": category,
                "bz": note,
                "year": _TODAY.year,
                "month": _TODAY.month,
                "day": _TODAY.day,
                "type": 0,
                "money": amount,
            }
        )
    return {"account_expenses": [18, 32]}


def _seed_diet_today(_runtime: dict) -> dict:
    from server.app.core_tool.services.diet_utils import add_diet_record

    add_diet_record(
        "牛肉面",
        date_str=_TODAY.isoformat(),
        time_str="12:10:00",
        meal_type="午餐",
    )
    return {"diet": ["牛肉面"]}


SEEDERS = {
    "habit": _seed_habit,
    "split_preference": _seed_split_preference,
    "split_condition": _seed_split_condition,
    "updated": _seed_updated,
    "resource": _seed_resource,
    "unrelated": _seed_unrelated,
    "today_dialogue": _seed_current_today,
    "all_dialogue": _seed_all,
    "explicit_dialogue": _seed_explicit,
    "range_dialogue": _seed_range,
    "account_today": _seed_account_today,
    "diet_today": _seed_diet_today,
    "current_isolation": _seed_current_isolation,
}


# ---------------------------------------------------------------------------
# Child process: real TaskProcessor + real memory handlers.
# ---------------------------------------------------------------------------


def _install_tool_guard(processor, trace: list[dict]) -> None:
    original = dict(processor.available_tools)

    def memory_wrapper(name: str, handler):
        def wrapper(plan, user_input):
            result = handler(plan, user_input)
            payload = result.get("result") if isinstance(result, dict) else {}
            payload = payload if isinstance(payload, dict) else {}
            trace.append(
                {
                    "tool": name,
                    "params": _preview(_plan_params(plan)),
                    "success": bool(result.get("success")) if isinstance(result, dict) else False,
                    "message": _shorten(result.get("message") if isinstance(result, dict) else "", 800),
                    "block_ids": payload.get("data_block_ids") or [],
                    "subqueries": _preview(payload.get("subqueries")),
                    "kind_counts": payload.get("kind_counts") or {},
                    "warnings": _preview(payload.get("warnings")),
                    "scope": payload.get("scope") or "",
                }
            )
            return result

        return wrapper

    def blocked_wrapper(name: str):
        def handler(plan, user_input):
            trace.append(
                {
                    "tool": name,
                    "blocked": True,
                    "params": _preview(_plan_params(plan)),
                }
            )
            return processor._build_agent_response(
                success=False,
                message="当前测试场景不执行该工具。",
                source=name,
            )

        return handler

    for name in ("memory_search", "memory_timeline", "check"):
        if name in original:
            processor.available_tools[name] = memory_wrapper(name, original[name])
    for name in original:
        if name in {"memory_search", "memory_timeline", "check", "final_answer"}:
            continue
        processor.available_tools[name] = blocked_wrapper(name)


def _check_answer(
    answer: str,
    spec: dict | None,
    failures: list[str],
) -> None:
    spec = spec or {}
    for token in spec.get("must_contain") or []:
        if str(token).lower() not in answer.lower():
            failures.append(f"回答缺少「{token}」")
    for pattern in spec.get("must_match") or []:
        if not re.search(str(pattern), answer, flags=re.I | re.S):
            failures.append(f"回答未匹配 /{pattern}/")
    for token in spec.get("must_not_contain") or []:
        if str(token).lower() in answer.lower():
            failures.append(f"回答不应包含「{token}」")


def _run_child(case_id: str, result_path: Path) -> int:
    sys.path.insert(0, str(REPO_ROOT))
    try:
        from server.app.core_tool.core.task_processor import TaskProcessor
    except Exception as exc:
        result_path.write_text(
            json.dumps(
                {"case_id": case_id, "ok": False, "setup_error": repr(exc)},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        return 1

    case = SCENARIOS.get(case_id)
    if case is None:
        result_path.write_text(
            json.dumps(
                {"case_id": case_id, "ok": False, "setup_error": f"unknown case: {case_id}"},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        return 1

    task = str(case.get("task") or "")
    violations = _prompt_violations(task)
    result: dict = {
        "case_id": case_id,
        "title": case.get("title") or case_id,
        "task": task,
        "required_tool": case.get("required_tool") or "",
        "ok": False,
        "prompt_violations": violations,
        "failures": [],
        "started_at": datetime.now().astimezone().isoformat(),
        "data_path": os.getenv("CHACO_DATA_PATH") or "",
        "seed_summary": {},
    }
    if violations:
        result["failures"].append("输入包含工具/命令提示词：" + json.dumps(violations, ensure_ascii=False))
        result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        return 0

    conversation_id = f"memory-scenario-{case_id}"
    runtime = {
        "conversation_id": conversation_id,
        "other_conversation_id": f"memory-other-{case_id}",
        "today": _TODAY,
        "two_days_ago": _TWO_DAYS_AGO,
    }
    try:
        seed = SEEDERS.get(str(case.get("seed") or ""))
        if seed is None:
            raise RuntimeError(f"missing seeder: {case.get('seed')!r}")
        result["seed_summary"] = seed(runtime) or {}

        processor = TaskProcessor()
        trace: list[dict] = []
        _install_tool_guard(processor, trace)
        started = time.monotonic()
        try:
            output = processor.process_task(
                task,
                cache_key=f"memory-scenario-{case_id}",
                conversation_id=conversation_id,
                persist_history=True,
                persist_blocks=True,
            )
        except Exception as exc:
            output = {
                "success": False,
                "response_state": "failed",
                "content": f"harness caught: {exc!r}",
                "steps": [],
            }
            result["failures"].append(f"process_task 异常：{exc!r}")
        result["duration_s"] = round(time.monotonic() - started, 2)
        result["success"] = bool(output.get("success"))
        result["response_state"] = str(output.get("response_state") or "")
        result["content"] = str(output.get("content") or "")
        result["steps"] = [
            {
                "tool": str(step.get("tool") or ""),
                "success": step.get("success"),
                "outcome": _shorten(step.get("outcome"), 1200),
            }
            for step in (output.get("steps") or [])
            if isinstance(step, dict)
        ]
        result["model"] = (
            os.getenv("SYSTEM_LLM_MODEL_NAME")
            or os.getenv("TOOL_LLM_MODEL_NAME")
            or ""
        )
        result["trace"] = trace
        failures = result["failures"]

        if output.get("success") is not True:
            failures.append("overall success 不为 true")
        expected_states = (case.get("answer") or {}).get("states") or ["completed"]
        if result["response_state"] not in expected_states:
            failures.append(
                f"response_state={result['response_state']!r} 不在 {expected_states}"
            )
        _check_answer(result["content"], case.get("answer"), failures)

        required = str(case.get("required_tool") or "")
        extra_tools = {
            str(name)
            for name in (case.get("extra_tools") or [])
            if str(name).strip()
        }
        support_tools = {"memory_search", "memory_timeline", "check", "final_answer"}
        allowed_tools = {required} | extra_tools | support_tools
        called_tools = [str(item.get("tool") or "") for item in trace]
        result["extra_memory_tools"] = sorted(
            {
                name
                for name in called_tools
                if name in {"memory_search", "memory_timeline"} and name != required
            }
        )
        if required not in called_tools:
            failures.append(f"没有调用 {required}")
        unexpected = sorted(
            {
                name
                for name in called_tools
                if name and name not in allowed_tools
            }
        )
        if unexpected:
            failures.append("调用了未预期的工具：" + "、".join(unexpected))
        step_tools = {
            str(step.get("tool") or "")
            for step in (output.get("steps") or [])
            if isinstance(step, dict)
            and str(step.get("tool") or "")
            and str(step.get("tool") or "") not in allowed_tools
        }
        if step_tools:
            failures.append("步骤中出现未预期的工具：" + "、".join(sorted(step_tools)))
        required_calls = [
            item for item in trace if item.get("tool") == required and not item.get("blocked")
        ]
        if (
            required_calls
            and not case.get("required_may_be_empty")
            and not any(item.get("success") for item in required_calls)
        ):
            failures.append(f"{required} 没有成功返回")

        result["ok"] = not failures and not violations
    except Exception as exc:
        result["failures"].append(f"harness 异常：{exc!r}")
    result["finished_at"] = datetime.now().astimezone().isoformat()
    result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


# ---------------------------------------------------------------------------
# Parent runner and report.
# ---------------------------------------------------------------------------


def _rmtree_quiet(path: Path) -> None:
    for _ in range(5):
        try:
            shutil.rmtree(path)
            return
        except FileNotFoundError:
            return
        except OSError:
            time.sleep(0.3)
    shutil.rmtree(path, ignore_errors=True)


def _run_one(case_id: str, repeat_index: int, *, keep_temp: bool, timeout: int) -> tuple[dict, Path | None]:
    data_root = Path(tempfile.mkdtemp(prefix=f"chaco-memory-scenario-{case_id}-"))
    source_embedding = REPO_ROOT / "data" / "model_embedding"
    if source_embedding.is_dir() and not (data_root / "model_embedding").exists():
        try:
            shutil.copytree(source_embedding, data_root / "model_embedding")
        except OSError:
            pass
    result_path = data_root / "_scenario_result.json"
    env = os.environ.copy()
    env["CHACO_DATA_PATH"] = str(data_root)
    env["CHACO_DISABLE_EMBEDDING_DOWNLOAD"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    command = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--child",
        case_id,
        "--result",
        str(result_path),
    ]
    started = time.monotonic()
    timed_out = False
    stdout = ""
    stderr = ""
    try:
        completed = subprocess.run(
            command,
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        stdout = completed.stdout
        stderr = completed.stderr
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        stdout = (exc.stdout or "") if isinstance(exc.stdout, str) else ""
        stderr = (exc.stderr or "") if isinstance(exc.stderr, str) else ""
    duration = round(time.monotonic() - started, 2)

    if result_path.is_file():
        try:
            case_result = json.loads(result_path.read_text(encoding="utf-8"))
        except Exception as exc:
            case_result = {"case_id": case_id, "ok": False, "failures": [f"无法解析子进程结果：{exc!r}"]}
    else:
        case_result = {"case_id": case_id, "ok": False, "failures": ["子进程未产生结果"]}
    if timed_out:
        case_result["ok"] = False
        case_result.setdefault("failures", []).append(f"子进程超时（{timeout}s）")
    if case_result.get("ok") is not True:
        case_result.setdefault("failures", [])
        if stderr.strip():
            case_result["failures"].append("子进程 stderr 末尾：" + _shorten(stderr.strip()[-1600:], 1600))
    case_result["duration_s"] = duration
    case_result["repeat"] = repeat_index
    case_result["timed_out"] = timed_out
    case_result["stdout_tail"] = _shorten(stdout[-1200:], 1200)
    case_result["stderr_tail"] = _shorten(stderr[-2000:], 2000)
    if keep_temp:
        case_result["retained_data_path"] = str(data_root)
    else:
        _rmtree_quiet(data_root)
    return case_result, data_root if keep_temp else None


def _render_markdown(report: dict) -> str:
    cases = report.get("cases") or []
    passed = sum(1 for item in cases if item.get("ok"))
    lines = [
        "# Supervisor memory 场景测试",
        "",
        f"- 开始：{report.get('started_at')}",
        f"- 模型：{report.get('model') or '（未记录）'}",
        f"- 通过：{passed}/{len(cases)}",
        "- 隔离：每个场景独立子进程 + 临时 CHACO_DATA_PATH；真实 TaskProcessor + 真实 memory_search / memory_timeline。",
        "- 守卫：memory_search / memory_timeline / check / final_answer 真实执行；其他工具只记录并拦截。",
        "",
        "| 场景 | 结果 | 期望工具 | 实际工具 | 耗时(s) | 说明 |",
        "|---|---|---|---|---:|---|",
    ]
    for item in cases:
        failures = item.get("failures") or []
        note = "；".join(str(value).replace("\n", " ")[:160] for value in failures[:2]) or "通过"
        actual = sorted(
            {
                str(trace.get("tool") or "")
                for trace in item.get("trace") or []
                if trace.get("tool")
            }
        )
        lines.append(
            "| {title} (`{case}`) | {status} | {expected} | {actual} | {duration} | {note} |".format(
                title=item.get("title") or item.get("case_id"),
                case=item.get("case_id"),
                status="通过" if item.get("ok") else "失败",
                expected=item.get("required_tool") or "-",
                actual="、".join(actual) or "-",
                duration=item.get("duration_s", "-"),
                note=note.replace("|", "\\|"),
            )
        )
    lines.append("")
    lines.extend(["## 场景明细", ""])
    for item in cases:
        lines.extend(
            [
                f"### {item.get('title') or item.get('case_id')}（`{item.get('case_id')}`）",
                "",
                f"- 结果：{'通过' if item.get('ok') else '失败'}；耗时 {item.get('duration_s', '-')}s；"
                f"期望工具 {item.get('required_tool') or '-'}；"
                f"额外记忆工具 {item.get('extra_memory_tools') or '无'}",
                f"- 输入：{item.get('task')}",
            ]
        )
        if item.get("failures"):
            lines.append("- 失败项：" + "；".join(str(value) for value in item["failures"]))
        if item.get("seed_summary"):
            lines.append(
                "- 种子：" + _shorten(json.dumps(item.get("seed_summary"), ensure_ascii=False), 800)
            )
        for trace in item.get("trace") or []:
            if trace.get("blocked"):
                lines.append(
                    f"- 被拦截：{trace.get('tool')} {_shorten(json.dumps(trace.get('params') or {}, ensure_ascii=False), 500)}"
                )
            else:
                lines.append(
                    f"- 工具：{trace.get('tool')} "
                    f"{_shorten(json.dumps(trace.get('params') or {}, ensure_ascii=False), 500)}"
                    f" → {'成功' if trace.get('success') else '失败'}"
                )
        lines.append(f"- 状态：{item.get('response_state')} / success={item.get('success')}")
        lines.append(f"- 回答：{_shorten(item.get('content'), 1600)}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Supervisor memory-tool scenario suite")
    parser.add_argument("--only", default="", help="comma-separated case ids")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--timeout", type=int, default=600, help="per-scenario child timeout in seconds")
    parser.add_argument("--keep-temp", action="store_true", help="keep the temporary CHACO_DATA_PATH per case")
    parser.add_argument("--output", default="", help="report directory")
    parser.add_argument("--list", action="store_true", help="list case ids and exit")
    parser.add_argument("--child", default="", help=argparse.SUPPRESS)
    parser.add_argument("--result", default="", help=argparse.SUPPRESS)
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    if args.list:
        for case in MEMORY_SCENARIOS:
            print(f"{case['id']}\t{case['title']}")
        return 0
    if args.child:
        if not args.result:
            print("--child requires --result", file=sys.stderr)
            return 2
        return _run_child(args.child, Path(args.result))
    if args.repeat < 1:
        print("--repeat must be >= 1", file=sys.stderr)
        return 2

    selected = [item["id"] for item in MEMORY_SCENARIOS]
    if args.only:
        requested = [part.strip() for part in args.only.split(",") if part.strip()]
        unknown = [case_id for case_id in requested if case_id not in SCENARIOS]
        if unknown:
            print(f"未知场景：{', '.join(unknown)}", file=sys.stderr)
            return 2
        selected = requested

    run_id = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
    report_dir = (Path(args.output).expanduser().resolve() if args.output else GENERATED_DIR / run_id)
    report_dir.mkdir(parents=True, exist_ok=True)
    cases_dir = report_dir / "cases"
    cases_dir.mkdir(parents=True, exist_ok=True)

    report = {
        "started_at": datetime.now().astimezone().isoformat(),
        "cases": [],
    }
    total = len(selected) * args.repeat
    index = 0
    for case_id in selected:
        for repeat_index in range(1, args.repeat + 1):
            index += 1
            print(f"[{index}/{total}] {case_id} (repeat {repeat_index}) ...", flush=True)
            case_result, _ = _run_one(
                case_id,
                repeat_index,
                keep_temp=args.keep_temp,
                timeout=args.timeout,
            )
            case_result["case_id"] = case_id
            case_result["title"] = SCENARIOS[case_id].get("title") or case_id
            report["cases"].append(case_result)
            (cases_dir / f"{case_id}.{repeat_index}.json").write_text(
                json.dumps(case_result, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            print(
                f"    {'OK' if case_result.get('ok') else 'FAIL'} "
                f"in {case_result.get('duration_s', '-')}s",
                flush=True,
            )
            for failure in case_result.get("failures") or []:
                print(f"      {failure}", flush=True)

    report["finished_at"] = datetime.now().astimezone().isoformat()
    report["passed"] = sum(1 for item in report["cases"] if item.get("ok"))
    report["total"] = len(report["cases"])
    report["case_ids"] = selected
    report["tool_guard"] = "memory_search / memory_timeline / check / final_answer 真实执行；其他工具记录并拦截。"
    report["model"] = next(
        (
            str(item.get("model") or "")
            for item in report["cases"]
            if str(item.get("model") or "").strip()
        ),
        os.getenv("SYSTEM_LLM_MODEL_NAME") or os.getenv("TOOL_LLM_MODEL_NAME") or "",
    )
    report_path = report_dir / "report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    markdown_path = report_dir / "report.md"
    markdown_path.write_text(_render_markdown(report), encoding="utf-8")
    print(f"report={report_path}")
    print(f"markdown={markdown_path}")
    print(f"passed={report['passed']}/{report['total']}")
    return 0 if report["passed"] == report["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
