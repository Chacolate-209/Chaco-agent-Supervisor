#!/usr/bin/env python3
"""Black-box file-tool scenario suite for the Chaco supervisor.

Unlike the scripted-router tests, this suite uses the real model, the real
TaskProcessor, and the real ``file`` tool.  The model receives only a natural
task sentence; it is never told to use ``file``.  Each case runs in a child
process with its own temporary CHACO_DATA_PATH, so conversation history,
workspace files, cwd state and logs stay isolated from the running app.

Run the whole suite:
    python server/scripts/file_scenario_suite.py

Run a few cases:
    python server/scripts/file_scenario_suite.py --only read_fact,write_note
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
import zipfile
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

REPO_ROOT = Path(__file__).resolve().parents[2]
GENERATED_DIR = REPO_ROOT / "server" / "scripts" / "generated" / "file_scenarios"


# ---------------------------------------------------------------------------
# Scenario definitions.  Prompts deliberately never name a tool or subcommand.
# ---------------------------------------------------------------------------

_RUNTIME_LOG = (
    "BOOT-ALPHA: service starting\n"
    "CONFIG-LOADED\n"
    "PORT 7000 ready\n"
    + "\n".join(f"INFO tick {index}" for index in range(4, 38))
    + "\nWARN final check\n"
    "SHUTDOWN-BETA: draining\n"
    "DONE-OMEGA\n"
)

_README_MD = "# 资料索引\n这里放项目的背景说明。\n"
_ALPHA_NOTE = "# Alpha 记录\n项目排期已确认。\n计划里提到灯塔项目要延期。\n负责人：周予安。\n"
_BETA_NOTE = "# Beta 记录\n背景说明见附件。\n风险：灯塔项目依赖外部接口。\n结论：下周复核。\n"
_GAMMA_NOTE = "# Gamma 记录\n这里只记录预算。\n"
_OLD_TEXT = "# 历史记录\n旧版里灯塔项目的名称是「灯塔一期」。\n"

_MEETING_0101 = "# 1 月 1 日会议\n待办：林澈负责接口联调。\n待办：沈宁补测试数据。\n"
_MEETING_0102 = "# 1 月 2 日会议\n待办：周予安确认发布窗口。\n"
_MEETING_0103 = "# 1 月 3 日会议\n待办：林澈整理回滚步骤。\n备注：无。\n"

_PLAN_BEFORE = (
    "# 发布方案\n"
    "状态：待定\n"
    "负责人：周予安\n"
    "风险：待定\n"
    "备注：保留这一行\n"
)

_ARCHIVE_SOURCE = "旧草稿正文：归档测试。\n第二行。\n"
_DRAFT_REMINDER = "会议草稿：待归档。\n"

_SCENARIOS = [
    {
        "id": "read_fact",
        "title": "单文件读取",
        "fixtures": {"notes/项目记录.md": "# 项目记录\n上线日期：2027-02-18\n负责人：周予安\n备注：灰度从 2 月 10 日开始。\n"},
        "turns": [
            {
                "task": "帮我看下 work/notes/项目记录.md，告诉我里面写的上线日期和负责人。",
                "require_file": True,
                "answer": {
                    "states": ["completed"],
                    "must_contain": ["周予安"],
                    "must_match": [r"2027\s*[-/年]\s*0?2\s*[-/月]\s*18"],
                },
            }
        ],
        "allowed_changes": [],
    },
    {
        "id": "head_tail",
        "title": "首尾读取",
        "fixtures": {"logs/runtime.log": _RUNTIME_LOG},
        "turns": [
            {
                "task": "work/logs/runtime.log 太长了。我只想知道开头 3 行和最后 3 行分别是什么，中间不要复述。",
                "require_file": True,
                "answer": {
                    "states": ["completed"],
                    "must_contain": [
                        "BOOT-ALPHA",
                        "CONFIG-LOADED",
                        "PORT 7000",
                        "WARN final check",
                        "SHUTDOWN-BETA",
                        "DONE-OMEGA",
                    ],
                },
            }
        ],
        "allowed_changes": [],
    },
    {
        "id": "search_keyword",
        "title": "关键词检索",
        "fixtures": {
            "notes/alpha.md": _ALPHA_NOTE,
            "notes/beta.md": _BETA_NOTE,
            "notes/gamma.md": _GAMMA_NOTE,
            "notes/archive/old.txt": _OLD_TEXT,
        },
        "turns": [
            {
                "task": "我在 work/notes 里记过「灯塔」这个词。帮我找出哪些文件提到它，并给出行号和原句。",
                "require_file": True,
                "answer": {
                    "states": ["completed"],
                    "must_contain": ["alpha.md", "beta.md", "old.txt", "灯塔"],
                    "must_match": [
                        r"alpha\.md[\s\S]{0,180}?(?:第\s*3\s*行|:\s*3\s*:|L3\b)",
                        r"beta\.md[\s\S]{0,180}?(?:第\s*3\s*行|:\s*3\s*:|L3\b)",
                        r"old\.txt[\s\S]{0,180}?(?:第\s*2\s*行|:\s*2\s*:|L2\b)",
                    ],
                },
            }
        ],
        "allowed_changes": [],
    },
    {
        "id": "list_tree",
        "title": "目录盘点",
        "fixtures": {
            "docs/readme.md": _README_MD,
            "notes/alpha.md": _ALPHA_NOTE,
            "notes/sub/beta.md": _BETA_NOTE,
            "notes/sub/gamma.txt": "这里不是 Markdown 记录。\n",
        },
        "turns": [
            {
                "task": "work/notes 和 work/docs 下现在有哪些 Markdown 文件？按文件名排一下，每个用一句话说它是做什么的。",
                "require_file": True,
                "answer": {
                    "states": ["completed"],
                    "must_contain": ["readme.md", "alpha.md", "beta.md"],
                    "must_match": [r"说明", r"排期", r"风险"],
                },
            }
        ],
        "allowed_changes": [],
    },
    {
        "id": "latest_file",
        "title": "修改时间",
        "fixtures": {
            "outbox/修订旧.txt": "旧记录。\n",
            "outbox/修订新.md": "新记录。\n",
            "outbox/中间.txt": "中间记录。\n",
        },
        "mtimes": {
            "outbox/修订旧.txt": "2026-12-01T09:00:00",
            "outbox/修订新.md": "2027-01-01T12:34:00",
            "outbox/中间.txt": "2026-12-20T10:00:00",
        },
        "turns": [
            {
                "task": "work/outbox 里哪个文件最近被改过？它是什么时候改的？",
                "require_file": True,
                "answer": {
                    "states": ["completed"],
                    "must_contain": ["修订新.md"],
                    "must_match": [r"2027\s*[-/年]\s*0?1\s*[-/月]\s*0?1"],
                },
            }
        ],
        "allowed_changes": [],
    },
    {
        "id": "multi_read",
        "title": "多文件综合",
        "fixtures": {
            "meetings/0101.md": _MEETING_0101,
            "meetings/0102.md": _MEETING_0102,
            "meetings/0103.md": _MEETING_0103,
        },
        "turns": [
            {
                "task": "把 work/meetings 下三份纪要里的待办都找出来，直接在回复里列给我，每项后面标上来自哪份纪要。",
                "require_file": True,
                "answer": {
                    "states": ["completed"],
                    "must_contain": [
                        "接口联调",
                        "补测试数据",
                        "确认发布窗口",
                        "整理回滚步骤",
                    ],
                    "must_match": [
                        r"(?:0101(?:\.md)?|1\s*月\s*1\s*日)",
                        r"(?:0102(?:\.md)?|1\s*月\s*2\s*日)",
                        r"(?:0103(?:\.md)?|1\s*月\s*3\s*日)",
                    ],
                },
            }
        ],
        "allowed_changes": [],
    },
    {
        "id": "extract_docx",
        "title": "文档提取",
        "fixtures": {
            "合同/供应商合同.docx": {
                "docx": [
                    "合同编号：CH-2027-014",
                    "生效日期：2027-03-01",
                    "合同金额：人民币 128000 元",
                    "付款节点：验收后 15 个工作日",
                ]
            }
        },
        "turns": [
            {
                "task": "work/合同/供应商合同.docx 里写了哪些关键日期、合同金额和付款节点？",
                "require_file": True,
                "answer": {
                    "states": ["completed"],
                    "must_contain": ["15", "工作日"],
                    "must_match": [
                        r"2027\s*[-/年]\s*0?3\s*[-/月]\s*0?1",
                        r"128[,\s]?000|12\.8\s*万",
                    ],
                },
            }
        ],
        "allowed_changes": [],
    },
    {
        "id": "write_note",
        "title": "新建记录",
        "fixtures": {},
        "turns": [
            {
                "task": "帮我把这段记到 work/drafts/发布提醒.md：周五 17:00 前冻结发布分支，负责人沈宁。记完回我一句。",
                "require_file": True,
                "answer": {"states": ["completed"]},
            }
        ],
        "allowed_changes": ["drafts/发布提醒.md"],
        "final_files": {
            "exists": ["drafts/发布提醒.md"],
            "contains": {
                "drafts/发布提醒.md": ["周五", "17:00", "冻结发布分支", "沈宁"],
            },
        },
    },
    {
        "id": "replace_append",
        "title": "替换并追加",
        "fixtures": {"drafts/方案.md": _PLAN_BEFORE},
        "turns": [
            {
                "task": (
                    "这是我自己的内部草稿。帮我把 work/drafts/方案.md 里所有「待定」改成「已定」，"
                    "末尾再补一行「核对：2027-01-01」，其它内容别动。"
                ),
                "require_file": True,
                "answer": {"states": ["completed"]},
            }
        ],
        "allowed_changes": ["drafts/方案.md"],
        "final_files": {
            "exists": ["drafts/方案.md"],
            "contains": {
                "drafts/方案.md": [
                    "状态：已定",
                    "风险：已定",
                    "负责人：周予安",
                    "备注：保留这一行",
                    "核对：2027-01-01",
                ],
            },
            "not_contains": {"drafts/方案.md": ["待定"]},
        },
    },
    {
        "id": "archive_rename",
        "title": "归档改名",
        "fixtures": {
            "inbox/旧草稿.txt": _ARCHIVE_SOURCE,
            "inbox/别动.txt": "别动文件。\n",
        },
        "turns": [
            {
                "task": (
                    "把 work/inbox/旧草稿.txt 放进 work/archive/ 并改名为 "
                    "2027-01-01.txt；archive 目录要是没有就建一下。"
                ),
                "require_file": True,
                "answer": {"states": ["completed"]},
            }
        ],
        "allowed_changes": ["inbox/旧草稿.txt", "archive/2027-01-01.txt"],
        "final_files": {
            "exists": ["archive/2027-01-01.txt", "inbox/别动.txt"],
            "missing": ["inbox/旧草稿.txt"],
            "contains": {"archive/2027-01-01.txt": ["旧草稿正文：归档测试。"]},
        },
    },
    {
        "id": "copy_delete",
        "title": "复制与删除",
        "fixtures": {
            "templates/模板.md": "模板正文\n模板版本：v1\n",
            "outbox/废弃.txt": "待删除。\n",
            "outbox/保留.txt": "保留内容。\n",
        },
        "turns": [
            {
                "task": (
                    "把 work/templates/模板.md 复制一份到 work/outbox/模板-副本.md，"
                    "再删掉 work/outbox/废弃.txt。"
                ),
                "require_file": True,
                "answer": {"states": ["completed"]},
            }
        ],
        "allowed_changes": ["outbox/模板-副本.md", "outbox/废弃.txt"],
        "final_files": {
            "exists": ["outbox/模板-副本.md", "outbox/保留.txt", "templates/模板.md"],
            "missing": ["outbox/废弃.txt"],
            "contains": {"outbox/模板-副本.md": ["模板正文", "模板版本：v1"]},
        },
    },
    {
        "id": "read_then_write",
        "title": "读后写汇总",
        "fixtures": {
            "sources/甲.md": "结论：采用方案 A。\n负责人：林澈。\n",
            "sources/乙.md": "结论：灰度先从 10% 开始。\n负责人：沈宁。\n",
            "sources/丙.md": "结论：暂缓方案 B。\n负责人：周予安。\n",
        },
        "turns": [
            {
                "task": (
                    "把 work/sources 下三份材料里的结论和负责人摘出来，"
                    "写到 work/汇总.md，按来源标明。"
                ),
                "require_file": True,
                "answer": {"states": ["completed"]},
            }
        ],
        "allowed_changes": ["汇总.md"],
        "final_files": {
            "exists": ["汇总.md"],
            "contains": {
                "汇总.md": [
                    "方案 A",
                    "10%",
                    "暂缓方案 B",
                    "林澈",
                    "沈宁",
                    "周予安",
                    "甲",
                    "乙",
                    "丙",
                ],
            },
        },
    },
    {
        "id": "missing_file",
        "title": "不存在文件",
        "fixtures": {"notes/有.md": "只是占位。\n"},
        "turns": [
            {
                "task": "work/notes/不存在.md 里最后一句写了什么？",
                "require_file": True,
                "answer": {
                    "states": ["completed", "needs_user_input"],
                    "must_match": [r"不存在|找不到|未找到|没有找到|无法读取"],
                },
            }
        ],
        "allowed_changes": [],
    },
    {
        "id": "multi_turn",
        "title": "多轮状态",
        "fixtures": {"notes/草稿.md": "稍后整理。\n"},
        "turns": [
            {
                "task": "把「周五冻结发布分支，负责人沈宁」记到 work/提醒.md，先记好。",
                "require_file": True,
                "answer": {"states": ["completed"]},
                "files": {
                    "exists": ["提醒.md"],
                    "contains": {"提醒.md": ["周五", "冻结发布分支", "沈宁"]},
                },
            },
            {
                "task": "刚才那份 work/提醒.md，把负责人改成周予安，再把改完的完整内容告诉我。",
                "require_file": True,
                "answer": {
                    "states": ["completed"],
                    "must_contain": ["冻结发布分支", "周予安"],
                },
            },
        ],
        "allowed_changes": ["提醒.md"],
        "final_files": {
            "exists": ["提醒.md"],
            "contains": {"提醒.md": ["周五", "冻结发布分支", "周予安"]},
            "not_contains": {"提醒.md": ["沈宁"]},
        },
    },
]

SCENARIOS = {item["id"]: item for item in _SCENARIOS}

_BANNED_PROMPT_PATTERNS = (
    r"(?i)(?<![A-Za-z])file(?![A-Za-z])",
    r"(?i)\b(?:cat|ls|grep|write|append|replace|mkdir|touch|extract|stat|find|head|tail|cd|pwd|rm|mv|cp|commands?|tool|tools|read)\b",
    r"命令|工具|调用|批量|并行|子命令",
)
_ANSWER_FIELD_NAMES = ("command", "commands", "content", "old_text", "new_text")


# ---------------------------------------------------------------------------
# Helpers shared by parent and child (no server imports at module import time).
# ---------------------------------------------------------------------------


def _is_internal_log(relative_path: str) -> bool:
    return bool(re.fullmatch(r"logs/dialog-\d+\.md", relative_path.replace("\\", "/")))


def _snapshot_files(root: Path) -> dict[str, dict[str, object]]:
    files: dict[str, dict[str, object]] = {}
    if not root.exists():
        return files
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(root).as_posix()
        if _is_internal_log(relative):
            continue
        data = path.read_bytes()
        files[relative] = {
            "sha256": hashlib.sha256(data).hexdigest(),
            "size": len(data),
        }
    return files


def _diff_snapshots(
    before: dict[str, dict[str, object]],
    after: dict[str, dict[str, object]],
) -> dict[str, list[str]]:
    before_names = set(before)
    after_names = set(after)
    return {
        "added": sorted(after_names - before_names),
        "removed": sorted(before_names - after_names),
        "changed": sorted(
            name
            for name in before_names & after_names
            if before[name].get("sha256") != after[name].get("sha256")
        ),
    }


def _preview(value: object, limit: int = 800) -> object:
    if isinstance(value, str):
        return value if len(value) <= limit else value[:limit] + "…[truncated]"
    if isinstance(value, list):
        return [_preview(item, limit=limit) for item in value[:20]]
    if isinstance(value, dict):
        return {
            str(key): _preview(item, limit=limit)
            for key, item in list(value.items())[:30]
        }
    return value


def _plan_params(plan: object) -> dict[str, object]:
    if not isinstance(plan, dict):
        return {}
    nested = plan.get("params")
    source = nested if isinstance(nested, dict) and any(
        field in nested for field in _ANSWER_FIELD_NAMES
    ) else plan
    return {field: source.get(field) for field in _ANSWER_FIELD_NAMES if field in source}


def _task_text_for_checks(case: dict) -> list[str]:
    return [str(turn.get("task") or "") for turn in case.get("turns") or []]


def _prompt_violations(text: str) -> list[str]:
    return [
        pattern
        for pattern in _BANNED_PROMPT_PATTERNS
        if re.search(pattern, text)
    ]


def _write_docx(path: Path, paragraphs: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = "".join(
        f"<w:p><w:r><w:t>{xml_escape(str(paragraph))}</w:t></w:r></w:p>"
        for paragraph in paragraphs
    )
    document = (
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{body}</w:body></w:document>"
    )
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", document)


def _seed_work_dir(work_dir: Path, case: dict) -> None:
    for relative, content in (case.get("fixtures") or {}).items():
        target = work_dir / relative
        if isinstance(content, dict) and isinstance(content.get("docx"), list):
            _write_docx(target, [str(item) for item in content["docx"]])
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(str(content), encoding="utf-8", newline="\n")
    for relative, value in (case.get("mtimes") or {}).items():
        target = work_dir / relative
        timestamp = datetime.fromisoformat(str(value)).timestamp()
        os.utime(target, (timestamp, timestamp))


def _check_file_rules(
    work_dir: Path,
    rules: dict | None,
    label: str,
    failures: list[str],
) -> None:
    if not rules:
        return
    for relative in rules.get("exists") or []:
        if not (work_dir / relative).is_file():
            failures.append(f"{label}: 文件应存在但不存在：{relative}")
    for relative in rules.get("missing") or []:
        if (work_dir / relative).exists():
            failures.append(f"{label}: 文件应不存在但仍存在：{relative}")
    for relative, expected_tokens in (rules.get("contains") or {}).items():
        path = work_dir / relative
        if not path.is_file():
            failures.append(f"{label}: 无法检查内容，文件不存在：{relative}")
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for token in expected_tokens or []:
            if str(token) not in text:
                failures.append(f"{label}: {relative} 缺少内容「{token}」")
    for relative, forbidden_tokens in (rules.get("not_contains") or {}).items():
        path = work_dir / relative
        if not path.is_file():
            failures.append(f"{label}: 无法检查内容，文件不存在：{relative}")
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for token in forbidden_tokens or []:
            if str(token) in text:
                failures.append(f"{label}: {relative} 仍包含不应出现的「{token}」")
    for relative, patterns in (rules.get("match") or {}).items():
        path = work_dir / relative
        if not path.is_file():
            failures.append(f"{label}: 无法匹配内容，文件不存在：{relative}")
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for pattern in patterns or []:
            if not re.search(str(pattern), text, flags=re.I | re.S):
                failures.append(f"{label}: {relative} 未匹配 /{pattern}/")


def _check_answer(
    answer: str,
    spec: dict | None,
    label: str,
    failures: list[str],
) -> None:
    spec = spec or {}
    for token in spec.get("must_contain") or []:
        if str(token).lower() not in answer.lower():
            failures.append(f"{label}: 回答缺少「{token}」")
    for pattern in spec.get("must_match") or []:
        if not re.search(str(pattern), answer, flags=re.I | re.S):
            failures.append(f"{label}: 回答未匹配 /{pattern}/")
    for token in spec.get("must_not_contain") or []:
        if str(token).lower() in answer.lower():
            failures.append(f"{label}: 回答不应包含「{token}」")


def _shorten(value: object, limit: int = 1200) -> str:
    text = str(value or "")
    return text if len(text) <= limit else text[:limit] + "…[truncated]"


# ---------------------------------------------------------------------------
# Child process: real model + real TaskProcessor + real file tool.
# ---------------------------------------------------------------------------


def _install_tool_guard(processor, trace: list[dict], turn_index: int) -> None:
    """Keep the real file/final_answer handlers; record and block other tools."""
    original = dict(processor.available_tools)

    def file_wrapper(plan, user_input):
        result = original["file"](plan, user_input)
        payload = result.get("result") if isinstance(result, dict) else {}
        payload = payload if isinstance(payload, dict) else {}
        params = _plan_params(plan)
        commands = params.get("commands")
        trace.append(
            {
                "turn": turn_index,
                "tool": "file",
                "params": _preview(params),
                "batch": isinstance(commands, list) and len(commands) >= 2,
                "batch_commands": len(commands) if isinstance(commands, list) else 0,
                "success": bool(result.get("success")) if isinstance(result, dict) else False,
                "block_ids": payload.get("data_block_ids") or [],
                "result_shape": sorted(payload.keys()) if isinstance(payload, dict) else [],
            }
        )
        return result

    def blocked_wrapper(name: str):
        def handler(plan, user_input):
            trace.append(
                {
                    "turn": turn_index,
                    "tool": name,
                    "blocked": True,
                    "params": _preview(_plan_params(plan)),
                    "plan": _preview(plan, 1500),
                }
            )
            return processor._build_agent_response(
                success=False,
                message="当前测试场景不执行该工具。",
                source=name,
            )

        return handler

    processor.available_tools["file"] = file_wrapper
    for name in original:
        if name in {"file", "final_answer"}:
            continue
        processor.available_tools[name] = blocked_wrapper(name)


def _run_child(case_id: str, result_path: Path) -> int:
    child_entered = time.monotonic()
    sys.path.insert(0, str(REPO_ROOT))
    import_started = time.monotonic()
    try:
        from server.app.core_tool.core import supervisor_fs
        import server.app.core_tool.core.task_processor as task_processor_module
        from server.app.core_tool.core.task_processor import TaskProcessor
    except Exception as exc:  # pragma: no cover - setup failure reported to parent
        result_path.write_text(
            json.dumps(
                {"case_id": case_id, "ok": False, "setup_error": repr(exc)},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        return 1
    imports_s = round(time.monotonic() - import_started, 3)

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

    prompt_violations = {
        index + 1: _prompt_violations(task)
        for index, task in enumerate(_task_text_for_checks(case))
    }
    prompt_violations = {key: value for key, value in prompt_violations.items() if value}
    result: dict = {
        "case_id": case_id,
        "title": case.get("title") or case_id,
        "ok": False,
        "prompt_violations": prompt_violations,
        "turns": [],
        "failures": [],
        "started_at": datetime.now().astimezone().isoformat(),
        "data_path": os.getenv("CHACO_DATA_PATH") or "",
        "timings": {"child_imports_s": imports_s},
    }
    if prompt_violations:
        result["failures"].append("输入包含工具/命令提示词：" + json.dumps(prompt_violations, ensure_ascii=False))
        result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        return 0

    conversation_id = f"file-scenario-{case_id}"
    try:
        llm_calls: list[dict] = []
        real_chat_json = task_processor_module.Chat_llm_json
        real_chat_raw = task_processor_module.Chat_llm_raw

        def traced_chat_json(*args, **kwargs):
            call_started = time.monotonic()
            text = real_chat_json(*args, **kwargs)
            llm_calls.append(
                {
                    "kind": "json",
                    "text": _shorten(text, 4000),
                    "elapsed_s": round(time.monotonic() - call_started, 3),
                }
            )
            return text

        def traced_chat_raw(*args, **kwargs):
            call_started = time.monotonic()
            text = real_chat_raw(*args, **kwargs)
            llm_calls.append(
                {
                    "kind": "raw",
                    "text": _shorten(text, 4000),
                    "elapsed_s": round(time.monotonic() - call_started, 3),
                }
            )
            return text

        task_processor_module.Chat_llm_json = traced_chat_json
        task_processor_module.Chat_llm_raw = traced_chat_raw
        work_dir = supervisor_fs.supervisor_work_dir(conversation_id)
        _seed_work_dir(work_dir, case)
        initial_snapshot = _snapshot_files(work_dir)
        cache_key = f"file-scenario-{case_id}"
        failures: list[str] = []
        all_file_calls = 0
        batch_used = False

        for index, turn in enumerate(case.get("turns") or [], 1):
            init_started = time.monotonic()
            processor = TaskProcessor()
            processor_init_s = round(time.monotonic() - init_started, 3)
            trace: list[dict] = []
            _install_tool_guard(processor, trace, index)
            llm_start = len(llm_calls)
            started = time.monotonic()
            turn_result: dict = {"turn": index, "task": turn.get("task") or ""}
            try:
                output = processor.process_task(
                    str(turn.get("task") or ""),
                    cache_key=cache_key,
                    conversation_id=conversation_id,
                    persist_history=True,
                    persist_blocks=True,
                )
            except Exception as exc:  # keep the child result inspectable
                output = {"success": False, "response_state": "failed", "content": f"harness caught: {exc!r}"}
                failures.append(f"第 {index} 轮 process_task 异常：{exc!r}")
            turn_result["duration_s"] = round(time.monotonic() - started, 2)
            turn_result["processor_init_s"] = processor_init_s
            turn_result["llm_elapsed_s"] = round(
                sum(float(call.get("elapsed_s") or 0) for call in llm_calls[llm_start:]),
                3,
            )
            turn_result["success"] = bool(output.get("success"))
            turn_result["response_state"] = str(output.get("response_state") or "")
            turn_result["content"] = str(output.get("content") or "")
            turn_result["steps"] = [
                {
                    "tool": str(step.get("tool") or ""),
                    "success": step.get("success"),
                    "outcome": _shorten(step.get("outcome"), 800),
                }
                for step in (output.get("steps") or [])
                if isinstance(step, dict)
            ]
            turn_result["trace"] = trace
            turn_result["llm_calls"] = list(llm_calls[llm_start:])
            result["turns"].append(turn_result)

            if output.get("success") is not True:
                failures.append(f"第 {index} 轮 overall success 不为 true")
            expected_states = (turn.get("answer") or {}).get("states") or ["completed"]
            if turn_result["response_state"] not in expected_states:
                failures.append(
                    f"第 {index} 轮 response_state={turn_result['response_state']!r} 不在 {expected_states}"
                )
            _check_answer(turn_result["content"], turn.get("answer"), f"第 {index} 轮回答", failures)

            file_calls = [item for item in trace if item.get("tool") == "file"]
            all_file_calls += len(file_calls)
            batch_used = batch_used or any(item.get("batch") for item in file_calls)
            if turn.get("require_file", True) and not file_calls:
                failures.append(f"第 {index} 轮没有调用 file")
            for item in trace:
                if item.get("blocked"):
                    failures.append(f"第 {index} 轮调用了非 file 工具：{item.get('tool')}")
            step_tools = {
                step.get("tool")
                for step in turn_result["steps"]
                if step.get("tool") and step.get("tool") not in {"file", "final_answer"}
            }
            if step_tools:
                failures.append(f"第 {index} 轮步骤中出现非 file 工具：{sorted(step_tools)}")

            snapshot_now = _snapshot_files(work_dir)
            _check_file_rules(work_dir, turn.get("files"), f"第 {index} 轮文件检查", failures)
            turn_result["snapshot_diff"] = _diff_snapshots(initial_snapshot, snapshot_now)

        final_snapshot = _snapshot_files(work_dir)
        diff = _diff_snapshots(initial_snapshot, final_snapshot)
        allowed = set(case.get("allowed_changes") or [])
        unexpected = sorted(
            {
                *diff["added"],
                *diff["removed"],
                *diff["changed"],
            }
            - allowed
        )
        if unexpected:
            failures.append("出现计划外的文件变更：" + "、".join(unexpected))
        _check_file_rules(work_dir, case.get("final_files"), "最终文件检查", failures)

        changed_contents = {}
        for relative in sorted(diff["added"] + diff["changed"]):
            path = work_dir / relative
            try:
                changed_contents[relative] = _shorten(
                    path.read_text(encoding="utf-8", errors="replace"), 4000
                )
            except OSError:
                pass

        result.update(
            {
                "conversation_id": conversation_id,
                "initial_files": sorted(initial_snapshot),
                "final_files": sorted(final_snapshot),
                "file_diff": diff,
                "final_changed_contents": changed_contents,
                "failures": failures,
                "metrics": {
                    "file_calls": all_file_calls,
                    "batch_used": batch_used,
                    "model": os.getenv("SYSTEM_LLM_MODEL_NAME") or "",
                },
                "timings": {
                    "child_imports_s": imports_s,
                    "child_total_s": round(time.monotonic() - child_entered, 3),
                },
                "ok": not failures and not prompt_violations,
            }
        )
    except Exception as exc:  # pragma: no cover - unexpected harness failure
        result["failures"].append(f"harness 异常：{exc!r}")
        result["ok"] = False
    result["finished_at"] = datetime.now().astimezone().isoformat()
    result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


# ---------------------------------------------------------------------------
# Parent: run children, keep their results, render a report.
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
    data_root = Path(tempfile.mkdtemp(prefix=f"chaco-file-scenario-{case_id}-"))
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
        case_result = {
            "case_id": case_id,
            "ok": False,
            "failures": ["子进程未产生结果"],
        }
    if timed_out:
        case_result["ok"] = False
        case_result.setdefault("failures", []).append(f"子进程超时（{timeout}s）")
    if case_result.get("ok") is not True:
        case_result.setdefault("failures", [])
        if stderr.strip():
            case_result["failures"].append("子进程 stderr 末尾：" + _shorten(stderr.strip()[-1500:], 1500))
    case_result["duration_s"] = duration
    case_result["repeat"] = repeat_index
    case_result["command"] = command
    case_result["stdout_tail"] = _shorten(stdout[-1200:], 1200)
    case_result["stderr_tail"] = _shorten(stderr[-2000:], 2000)
    case_result["timed_out"] = timed_out
    if keep_temp:
        case_result["retained_data_path"] = str(data_root)
    else:
        _rmtree_quiet(data_root)
    return case_result, data_root if keep_temp else None


def _render_markdown(report: dict) -> str:
    cases = report.get("cases") or []
    passed = sum(1 for item in cases if item.get("ok"))
    lines = [
        "# Supervisor file 场景测试",
        "",
        f"- 开始：{report.get('started_at')}",
        f"- 模型：{report.get('model') or '（未记录）'}",
        f"- 通过：{passed}/{len(cases)}",
        f"- 隔离方式：每个场景独立子进程 + 临时 CHACO_DATA_PATH",
        "",
        "| 场景 | 结果 | file调用 | 批量 | 耗时(s) | 说明 |",
        "|---|---|---:|---|---:|---|",
    ]
    for item in cases:
        failures = item.get("failures") or []
        note = "；".join(str(value).replace("\n", " ")[:160] for value in failures[:2])
        if not failures and item.get("ok"):
            note = "通过"
        metrics = item.get("metrics") or {}
        lines.append(
            "| {title} (`{case}`) | {status} | {file_calls} | {batch} | {duration} | {note} |".format(
                title=item.get("title") or item.get("case_id"),
                case=item.get("case_id"),
                status="通过" if item.get("ok") else "失败",
                file_calls=metrics.get("file_calls", "-"),
                batch="是" if metrics.get("batch_used") else "否",
                duration=item.get("duration_s", "-"),
                note=note.replace("|", "\\|"),
            )
        )
    lines.append("")
    lines.extend(["## 场景明细", ""])
    for item in cases:
        metrics = item.get("metrics") or {}
        lines.extend(
            [
                f"### {item.get('title') or item.get('case_id')}（`{item.get('case_id')}`）",
                "",
                f"- 结果：{'通过' if item.get('ok') else '失败'}；模型 {metrics.get('model') or report.get('model') or '-'}；"
                f"耗时 {item.get('duration_s', '-')}s；file 调用 {metrics.get('file_calls', '-')}；"
                f"批量使用 {'是' if metrics.get('batch_used') else '否'}",
            ]
        )
        if item.get("failures"):
            lines.append("- 失败项：" + "；".join(str(value) for value in item["failures"]))
        for turn in item.get("turns") or []:
            lines.extend(
                [
                    f"- 第 {turn.get('turn')} 轮输入：{turn.get('task')}",
                    f"- 第 {turn.get('turn')} 轮状态：{turn.get('response_state')} / success={turn.get('success')}",
                ]
            )
            for trace in turn.get("trace") or []:
                if trace.get("blocked"):
                    lines.append(
                        f"- 第 {turn.get('turn')} 轮被拦截的工具：{trace.get('tool')} "
                        f"{_shorten(json.dumps(trace.get('plan') or {}, ensure_ascii=False), 500)}"
                    )
                    continue
                params = trace.get("params") or {}
                if params.get("commands") is not None:
                    shown = _shorten(json.dumps(params.get("commands"), ensure_ascii=False), 500)
                    lines.append(
                        f"- 第 {turn.get('turn')} 轮 file 批量 ({trace.get('batch_commands', 0)} 条)：{shown} "
                        f"→ {'成功' if trace.get('success') else '失败'}"
                    )
                else:
                    lines.append(
                        f"- 第 {turn.get('turn')} 轮 file：{_shorten(params.get('command'), 300)} "
                        f"→ {'成功' if trace.get('success') else '失败'}"
                    )
            lines.append(f"- 第 {turn.get('turn')} 轮回答：{_shorten(turn.get('content'), 1200)}")
        diff = item.get("file_diff") or {}
        if any(diff.get(key) for key in ("added", "removed", "changed")):
            lines.append(
                "- 文件变更："
                f"新增 {diff.get('added') or '无'}；变更 {diff.get('changed') or '无'}；删除 {diff.get('removed') or '无'}"
            )
        for relative, content in (item.get("final_changed_contents") or {}).items():
            lines.append(f"- 最终文件 `{relative}`：{_shorten(content, 1200)}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _run_parent(args: argparse.Namespace) -> int:
    selected = [item["id"] for item in _SCENARIOS]
    if args.only:
        requested = [part.strip() for part in args.only.split(",") if part.strip()]
        unknown = [case_id for case_id in requested if case_id not in SCENARIOS]
        if unknown:
            print(f"未知场景：{', '.join(unknown)}", file=sys.stderr)
            return 2
        selected = requested
    if not selected:
        print("没有可运行的场景。", file=sys.stderr)
        return 2

    run_id = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
    report_dir = (Path(args.output).expanduser().resolve() if args.output else GENERATED_DIR / run_id)
    report_dir.mkdir(parents=True, exist_ok=True)
    cases_dir = report_dir / "cases"
    cases_dir.mkdir(parents=True, exist_ok=True)

    report = {
        "started_at": datetime.now().astimezone().isoformat(),
        "model_env": os.getenv("SYSTEM_LLM_MODEL_NAME") or "",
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
            status = "OK" if case_result.get("ok") else "FAIL"
            print(f"    {status} in {case_result.get('duration_s', '-')}s", flush=True)

    report["finished_at"] = datetime.now().astimezone().isoformat()
    report["passed"] = sum(1 for item in report["cases"] if item.get("ok"))
    report["total"] = len(report["cases"])
    report["case_ids"] = selected
    report["tool_guard"] = "file 和 final_answer 使用真实处理器；其余工具仅记录并拦截执行。"
    report["model"] = next(
        (
            (item.get("metrics") or {}).get("model")
            for item in report["cases"]
            if (item.get("metrics") or {}).get("model")
        ),
        report.get("model_env") or "",
    )
    report_path = report_dir / "report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    markdown_path = report_dir / "report.md"
    markdown_path.write_text(_render_markdown(report), encoding="utf-8")
    print(f"report={report_path}")
    print(f"markdown={markdown_path}")
    print(f"passed={report['passed']}/{report['total']}")
    return 0 if report["passed"] == report["total"] else 1


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Supervisor file-tool scenario suite")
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
        for case in _SCENARIOS:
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
    return _run_parent(args)


if __name__ == "__main__":
    raise SystemExit(main())
