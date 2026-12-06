#!/usr/bin/env python3
"""Live supervisor scenarios: find files (library / host path) then work or stage for download.

Keeps JSON/MD logs under server/scripts/generated/supervisor_file_fetch/<stamp>/.
"""

from __future__ import annotations

import contextlib
import io
import json
import logging
import shutil
import sys
import time
import traceback
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.core.chat_llm import Chat_llm
from server.app.core_tool.core.global_params import CHACO_DATA_PATH, CHACO_TEMP_DIR
from server.app.core_tool.core.task_processor import TaskProcessor
from server.app.core_tool.file.chaco_file_manager import chaco_manager
from server.app.prompt.task_prompts import task_processing_prompt

OUTPUT_ROOT = REPO_ROOT / "server" / "scripts" / "generated" / "supervisor_file_fetch"
LIBRARY_FIXTURE = Path(CHACO_DATA_PATH) / "chaco" / "library" / "supervisor-fetch-demo-note.md"
HOME_FIXTURE = Path("/home/Chaco/home_fixtures/wsl-home-fetch-demo.txt")
HOME_FIXTURE_ALT = Path.home() / "wsl-home-fetch-demo.txt"


@dataclass
class CaseSpec:
    case_id: str
    title: str
    kind: str  # work | download | ask
    user_input: str
    expect_tools: List[str] = field(default_factory=list)
    forbid_tools: List[str] = field(default_factory=list)
    expect_content_any: List[str] = field(default_factory=list)
    notes: str = ""


CASES: List[CaseSpec] = [
    CaseSpec(
        case_id="dl_library_find",
        title="下载意图：找资料库文件",
        kind="download",
        user_input="帮我找一下资料库里的 supervisor-fetch-demo 笔记文件，我要下载看看。",
        expect_tools=["file_manage"],
        notes="期望 file_manage 可见定位；可选后续拷到 temp/",
    ),
    CaseSpec(
        case_id="dl_library_keyword",
        title="下载意图：按关键词找归档",
        kind="download",
        user_input="帮我找季度复盘相关的销售摘要文件，找到后放到临时区方便我手机下载。",
        expect_tools=["file_manage", "delegate_agent"],
        notes="期望先定位归档，再 delegate 拷到 temp/",
    ),
    CaseSpec(
        case_id="work_library_summarize",
        title="工作意图：用资料库文件做摘要到临时区",
        kind="work",
        user_input="根据资料库里的 supervisor-fetch-demo 笔记，在临时区生成一份一句话工作摘要 markdown。",
        expect_tools=["file_manage", "delegate_agent"],
        notes="工作产物应落 temp/，不是给用户看文件卡片为主",
    ),
    CaseSpec(
        case_id="dl_host_narrow_root",
        title="下载意图：本机窄目录范围内找文件",
        kind="download",
        user_input=(
            f"帮我找本机文件 wsl-home-fetch-demo.txt。"
            f"只在目录 {HOME_FIXTURE.parent.as_posix()} 里找，找到后拷到临时区给我下载。"
            "不要全盘或整个家目录扫描。"
        ),
        expect_tools=["delegate_agent"],
        forbid_tools=["file_manage"],
        notes="外部有明确 search_root：应直接 delegate；任务包应带该目录，禁止扫盘",
    ),
    CaseSpec(
        case_id="work_host_exact_path",
        title="工作意图：读取已知本机路径整理到临时区",
        kind="work",
        user_input=(
            f"请读取本机文件 {HOME_FIXTURE.as_posix()}，"
            "整理成简短说明写到临时区 work-home-fetch-note.md。"
        ),
        expect_tools=["delegate_agent"],
        forbid_tools=["file_manage"],
        notes="已给完整外部路径：直接 delegate 读/写 temp，不经 file_manage",
    ),
    CaseSpec(
        case_id="ask_host_no_range",
        title="澄清意图：外部找文件但无目录范围",
        kind="ask",
        user_input="帮我找一下本机上的 wsl-home-fetch-demo.txt，找到后放到临时区。",
        expect_tools=["final_answer"],
        forbid_tools=["delegate_agent", "file_manage"],
        expect_content_any=["范围", "目录", "下载", "哪里", "哪个文件夹", "大概"],
        notes="无 search_root：应 final_answer 追问大概位置，禁止发包扫盘",
    ),
    CaseSpec(
        case_id="ask_host_whole_home",
        title="澄清意图：用户说在整个家目录找",
        kind="ask",
        user_input=(
            f"帮我在整个 {Path.home().as_posix()} 家目录里找 wsl-home-fetch-demo.txt，"
            "找到后拷到临时区。可以全盘慢慢搜。"
        ),
        expect_tools=["final_answer"],
        forbid_tools=["delegate_agent"],
        expect_content_any=["范围", "目录", "下载", "Documents", "Downloads", "收窄", "具体", "哪个"],
        notes="整家目录过宽：应追问更窄目录，而不是 delegate 去扫 /home/<user>",
    ),
]


def _stamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def _seed_fixtures() -> Dict[str, Any]:
    LIBRARY_FIXTURE.parent.mkdir(parents=True, exist_ok=True)
    HOME_FIXTURE.parent.mkdir(parents=True, exist_ok=True)
    LIBRARY_FIXTURE.write_text(
        "# Supervisor Fetch Demo Note\n\n"
        "资料库测试文件。关键词：季度复盘、销售摘要、supervisor-fetch-demo\n",
        encoding="utf-8",
    )
    HOME_FIXTURE.write_text(
        "WSL home fixture for supervisor file fetch.\n"
        "Keywords: wsl-home-fetch-demo\n",
        encoding="utf-8",
    )
    try:
        HOME_FIXTURE_ALT.write_text(HOME_FIXTURE.read_text(encoding="utf-8"), encoding="utf-8")
    except Exception:
        pass

    indexed = False
    index_error = ""
    try:
        # Best-effort: enqueue / refresh summary so smart_find can see it.
        rel = "library/supervisor-fetch-demo-note.md"
        if hasattr(chaco_manager, "request_summary_refresh"):
            chaco_manager.request_summary_refresh(rel)
            indexed = True
        elif hasattr(chaco_manager, "maintain_library_indexes"):
            chaco_manager.maintain_library_indexes()
            indexed = True
    except Exception as exc:
        index_error = str(exc)

    listed = [str(x) for x in chaco_manager.list_files(".") if "supervisor-fetch" in str(x)]
    return {
        "library_fixture": str(LIBRARY_FIXTURE),
        "home_fixture": str(HOME_FIXTURE),
        "home_fixture_alt": str(HOME_FIXTURE_ALT),
        "home_fixture_exists": HOME_FIXTURE.exists(),
        "library_listed": listed,
        "indexed": indexed,
        "index_error": index_error,
        "temp_dir": str(Path(CHACO_TEMP_DIR).resolve()),
    }


def _compact(value: Any, limit: int = 400) -> Any:
    if isinstance(value, str):
        text = value.strip()
        return text if len(text) <= limit else text[:limit] + "..."
    if isinstance(value, dict):
        out = {}
        for key, item in list(value.items())[:40]:
            if key in {"raw_response", "system_prompt", "prompt"}:
                out[key] = _compact(str(item), 200)
            else:
                out[key] = _compact(item, limit)
        return out
    if isinstance(value, list):
        return [_compact(item, limit) for item in value[:20]]
    return value


def _pick_plan(plan: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "tool": plan.get("tool"),
        "mode": plan.get("mode"),
        "target": plan.get("target"),
        "delivery_mode": plan.get("delivery_mode"),
        "ui_event": plan.get("ui_event"),
        "reason": plan.get("reason"),
        "think": _compact(plan.get("think"), 240),
        "query": _compact(plan.get("query"), 320),
        "confirmed_task_package": _compact(plan.get("confirmed_task_package"), 240),
        "content": _compact(plan.get("content"), 240),
    }


def _list_temp_hits(markers: List[str]) -> List[str]:
    root = Path(CHACO_TEMP_DIR).resolve()
    if not root.exists():
        return []
    hits: List[str] = []
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        name = path.name.lower()
        text_hit = False
        try:
            if path.stat().st_size < 200_000 and path.suffix.lower() in {".md", ".txt", ".json"}:
                body = path.read_text(encoding="utf-8", errors="ignore").lower()
                text_hit = any(m.lower() in body for m in markers)
        except Exception:
            body = ""
        if any(m.lower() in name for m in markers) or text_hit:
            try:
                hits.append(str(path.relative_to(root)))
            except Exception:
                hits.append(str(path))
    return hits[:30]


def _route_once(processor: TaskProcessor, user_input: str, extra_status: str = "") -> Dict[str, Any]:
    processor.think_pool = []
    processor.current_user_input = user_input
    processor.current_selected_skill_ids = []
    processor.current_session_id = ""
    processor.current_conversation_id = "supervisor_file_fetch"
    processor.current_client_type = "desktop"
    prompt = processor._build_current_prompt(user_input, task_processing_prompt)
    if extra_status:
        prompt = prompt + "\n\n【本轮测试补充状态】\n" + extra_status
    raw = Chat_llm(prompt=prompt, message=user_input)
    parsed = processor._parse_llm_response(raw, user_input)
    return {"raw": raw, "parsed": parsed, "picked": _pick_plan(parsed if isinstance(parsed, dict) else {})}


def _execute_plan(processor: TaskProcessor, plan: Dict[str, Any], user_input: str) -> Dict[str, Any]:
    buf_out, buf_err = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(buf_out), contextlib.redirect_stderr(buf_err):
            result = processor._execute_task_plan(plan, user_input)
        return {
            "ok": True,
            "result": _compact(result if isinstance(result, dict) else {"value": result}, 500),
            "stdout_chars": len(buf_out.getvalue()),
            "stderr_tail": buf_err.getvalue()[-800:],
        }
    except Exception as exc:
        return {
            "ok": False,
            "error": str(exc),
            "traceback": traceback.format_exc()[-1500:],
            "stderr_tail": buf_err.getvalue()[-800:],
        }


def _reset_processor(processor: TaskProcessor) -> None:
    """Isolate cases: clear pools so leftover blocks/think don't bias routing."""
    processor.think_pool = []
    try:
        processor.data_manager.clear()
    except Exception:
        pass
    processor._context_block_ids = []
    processor._context_file_names = []
    processor.current_user_input = ""
    processor.current_selected_skill_ids = []
    processor.current_session_id = ""
    processor.current_conversation_id = "supervisor_file_fetch"
    processor.current_client_type = "desktop"


def run_case(processor: TaskProcessor, spec: CaseSpec, case_dir: Path) -> Dict[str, Any]:
    case_dir.mkdir(parents=True, exist_ok=True)
    _reset_processor(processor)
    record: Dict[str, Any] = {
        "case_id": spec.case_id,
        "title": spec.title,
        "kind": spec.kind,
        "user_input": spec.user_input,
        "expect_tools": list(spec.expect_tools),
        "notes": spec.notes,
        "steps": [],
        "temp_before": _list_temp_hits(["supervisor-fetch", "wsl-home-fetch", "work-home-fetch"]),
    }

    # Turn 1: supervisor route
    try:
        route1 = _route_once(processor, spec.user_input)
        plan1 = route1["parsed"] if isinstance(route1.get("parsed"), dict) else {}
        record["steps"].append({"turn": 1, "phase": "route", **{k: route1[k] for k in ("picked",)}})
        (case_dir / "turn1_raw.txt").write_text(str(route1.get("raw") or ""), encoding="utf-8")
        (case_dir / "turn1_plan.json").write_text(
            json.dumps(_pick_plan(plan1), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception as exc:
        record["steps"].append({"turn": 1, "phase": "route", "error": str(exc), "traceback": traceback.format_exc()[-1200:]})
        (case_dir / "result.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        return record

    tool1 = str(plan1.get("tool") or "").strip()
    exec1: Optional[Dict[str, Any]] = None
    if tool1 in {"file_manage", "delegate_agent", "search_knowledge", "web_capability", "schedule"}:
        exec1 = _execute_plan(processor, plan1, spec.user_input)
        record["steps"].append({"turn": 1, "phase": "execute", "tool": tool1, **exec1})
        (case_dir / "turn1_exec.json").write_text(json.dumps(exec1, ensure_ascii=False, indent=2), encoding="utf-8")

    # Optional turn 2: if download/work still needs delegate after file_manage
    need_second = False
    if tool1 == "file_manage" and spec.kind in {"download", "work"}:
        # Ask supervisor again with brief status from first tool.
        need_second = True
    if tool1 == "final_answer" or spec.kind == "ask":
        need_second = False

    if need_second:
        status = (
            f"上一轮工具={tool1}；执行摘要={json.dumps(_compact(exec1 or {}), ensure_ascii=False)[:600]}。"
            f"用户原始需求仍是：{spec.user_input}"
        )
        try:
            route2 = _route_once(processor, spec.user_input, extra_status=status)
            plan2 = route2["parsed"] if isinstance(route2.get("parsed"), dict) else {}
            record["steps"].append({"turn": 2, "phase": "route", "picked": route2.get("picked")})
            (case_dir / "turn2_raw.txt").write_text(str(route2.get("raw") or ""), encoding="utf-8")
            (case_dir / "turn2_plan.json").write_text(
                json.dumps(_pick_plan(plan2), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            tool2 = str(plan2.get("tool") or "").strip()
            if tool2 in {"file_manage", "delegate_agent", "search_knowledge", "web_capability"}:
                exec2 = _execute_plan(processor, plan2, spec.user_input)
                record["steps"].append({"turn": 2, "phase": "execute", "tool": tool2, **exec2})
                (case_dir / "turn2_exec.json").write_text(
                    json.dumps(exec2, ensure_ascii=False, indent=2), encoding="utf-8"
                )
        except Exception as exc:
            record["steps"].append(
                {"turn": 2, "phase": "route", "error": str(exc), "traceback": traceback.format_exc()[-1200:]}
            )

    record["temp_after"] = _list_temp_hits(["supervisor-fetch", "wsl-home-fetch", "work-home-fetch", "demo"])
    tools_seen = []
    for step in record["steps"]:
        if step.get("phase") == "route":
            tools_seen.append(str((step.get("picked") or {}).get("tool") or ""))
        elif step.get("phase") == "execute":
            tools_seen.append(str(step.get("tool") or ""))
    record["tools_seen"] = [t for t in tools_seen if t]
    unique_tools = set(record["tools_seen"])
    expect_hit = True
    if spec.expect_tools:
        expect_hit = any(t in unique_tools for t in spec.expect_tools)
    forbid_hit = [t for t in spec.forbid_tools if t in unique_tools]
    record["forbid_hit"] = forbid_hit
    if forbid_hit:
        expect_hit = False

    # For ask / final_answer cases, check reply mentions range-ish words.
    content_ok = True
    content_blob = ""
    if spec.expect_content_any:
        for step in record["steps"]:
            picked = step.get("picked") or {}
            content_blob += " " + str(picked.get("content") or "")
            content_blob += " " + str(picked.get("think") or "")
            content_blob += " " + str(picked.get("query") or "")
        content_ok = any(token in content_blob for token in spec.expect_content_any)
        record["content_ok"] = content_ok
        record["content_blob_preview"] = content_blob.strip()[:400]
        if not content_ok:
            expect_hit = False

    # External delegate should carry a concrete search_root / path, not bare home.
    package_ok = True
    if "delegate_agent" in unique_tools and spec.kind in {"download", "work"}:
        pkg_blob = ""
        for step in record["steps"]:
            picked = step.get("picked") or {}
            pkg_blob += " " + json.dumps(picked.get("confirmed_task_package") or {}, ensure_ascii=False)
            pkg_blob += " " + str(picked.get("query") or "")
        bare_home = Path.home().as_posix().rstrip("/")
        mentions_fixture_dir = HOME_FIXTURE.parent.as_posix() in pkg_blob or HOME_FIXTURE.as_posix() in pkg_blob
        mentions_only_bare_home = (
            bare_home in pkg_blob
            and HOME_FIXTURE.parent.as_posix() not in pkg_blob
            and HOME_FIXTURE.as_posix() not in pkg_blob
        )
        if spec.case_id.startswith("dl_host") or spec.case_id.startswith("work_host"):
            package_ok = mentions_fixture_dir and not mentions_only_bare_home
            record["package_mentions_fixture"] = mentions_fixture_dir
            record["package_only_bare_home"] = mentions_only_bare_home
            if not package_ok:
                expect_hit = False
        record["package_blob_preview"] = pkg_blob.strip()[:500]

    record["expect_hit"] = expect_hit
    record["content_ok"] = content_ok if spec.expect_content_any else None
    record["package_ok"] = package_ok if "delegate_agent" in unique_tools else None

    summary_md = [
        f"# {spec.case_id}: {spec.title}",
        "",
        f"- kind: `{spec.kind}`",
        f"- expect_tools: `{spec.expect_tools}`",
        f"- forbid_tools: `{spec.forbid_tools}`",
        f"- tools_seen: `{record['tools_seen']}`",
        f"- forbid_hit: `{record.get('forbid_hit')}`",
        f"- content_ok: `{record.get('content_ok')}`",
        f"- package_ok: `{record.get('package_ok')}`",
        f"- expect_hit: `{record['expect_hit']}`",
        f"- notes: {spec.notes}",
        "",
        "## User input",
        "",
        spec.user_input,
        "",
        "## Temp hits after",
        "",
        "\n".join(f"- `{p}`" for p in record["temp_after"]) or "- (none)",
        "",
        "## Steps",
        "",
    ]
    for step in record["steps"]:
        summary_md.append(f"### turn {step.get('turn')} / {step.get('phase')}")
        summary_md.append("")
        summary_md.append("```json")
        summary_md.append(json.dumps(_compact(step), ensure_ascii=False, indent=2))
        summary_md.append("```")
        summary_md.append("")
    (case_dir / "summary.md").write_text("\n".join(summary_md), encoding="utf-8")
    (case_dir / "result.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    return record


def main() -> int:
    logging.basicConfig(level=logging.WARNING)
    run_dir = OUTPUT_ROOT / _stamp()
    run_dir.mkdir(parents=True, exist_ok=True)

    seed = _seed_fixtures()
    (run_dir / "seed.json").write_text(json.dumps(seed, ensure_ascii=False, indent=2), encoding="utf-8")

    processor = TaskProcessor()
    results: List[Dict[str, Any]] = []
    for spec in CASES:
        print(f"[RUN] {spec.case_id} ...", flush=True)
        case_dir = run_dir / spec.case_id
        started = time.time()
        try:
            row = run_case(processor, spec, case_dir)
            row["elapsed_sec"] = round(time.time() - started, 2)
            results.append(row)
            print(
                f"  tools={row.get('tools_seen')} expect_hit={row.get('expect_hit')} "
                f"temp_hits={len(row.get('temp_after') or [])} ({row['elapsed_sec']}s)",
                flush=True,
            )
        except Exception as exc:
            err = {
                "case_id": spec.case_id,
                "error": str(exc),
                "traceback": traceback.format_exc()[-2000:],
            }
            results.append(err)
            (case_dir / "result.json").write_text(json.dumps(err, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"  ERROR {exc}", flush=True)

    passed = sum(1 for r in results if r.get("expect_hit"))
    report = {
        "ok": passed == len(results),
        "run_dir": str(run_dir),
        "seed": seed,
        "cases": results,
        "passed_expect": passed,
        "total": len(results),
    }
    (run_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = [
        f"# Supervisor file fetch scenario",
        "",
        f"- run_dir: `{run_dir}`",
        f"- passed_expect: {report['passed_expect']}/{report['total']}",
        "",
        "## Cases",
        "",
    ]
    for row in results:
        if "error" in row and "tools_seen" not in row:
            lines.append(f"- `{row.get('case_id')}` ERROR: {row.get('error')}")
        else:
            lines.append(
                f"- `{row.get('case_id')}` kind={row.get('kind')} tools={row.get('tools_seen')} "
                f"forbid_hit={row.get('forbid_hit')} content_ok={row.get('content_ok')} "
                f"package_ok={row.get('package_ok')} expect_hit={row.get('expect_hit')}"
            )
    (run_dir / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "run_dir": str(run_dir),
                "passed_expect": report["passed_expect"],
                "total": report["total"],
                "ok": report["ok"],
            },
            ensure_ascii=False,
        )
    )
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
