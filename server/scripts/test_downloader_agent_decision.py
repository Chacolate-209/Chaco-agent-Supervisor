from __future__ import annotations

import argparse
import json
import mimetypes
import re
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.agent_toolkit.api import run_task_sync


def now_utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def safe_json_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2, default=str)


def safe_json_loads(text: str) -> Optional[Dict[str, Any]]:
    try:
        loaded = json.loads(text)
    except Exception:
        return None
    return loaded if isinstance(loaded, dict) else None


@dataclass
class AgentDecisionCase:
    name: str
    scenario: str
    theme: str
    task: str
    include_sites: List[str]
    strict_sites: bool = True
    expected_min_image: int = 1
    expected_min_video: int = 1


def build_cases(theme: str) -> List[AgentDecisionCase]:
    topic = str(theme or "").strip() or "机器人视觉"
    return [
        AgentDecisionCase(
            name="site_specific",
            scenario="site_specific",
            theme=topic,
            include_sites=["pixabay.com", "pexels.com", "samplelib.com", "bilibili.com"],
            task=(
                f"主题：{topic}。请先做网络搜索，只在指定网站范围内寻找可公开下载资源，"
                "然后下载至少 1 张图片和 1 段公开视频到本地。"
                "最后只输出来源链接和本地路径。"
            ),
        ),
        AgentDecisionCase(
            name="resource_only",
            scenario="resource_only",
            theme=topic,
            include_sites=["pixabay.com", "pexels.com", "samplelib.com", "bilibili.com", "youtube.com", "vimeo.com"],
            task=(
                f"主题：{topic}。请通过网络搜索找到可公开下载的素材，并下载至少 1 张相关图片和 1 段相关视频到本地。"
                "最后只输出来源链接和本地路径。"
            ),
        ),
    ]


def build_context(*, case: AgentDecisionCase, run_dir: Path, max_chat_round: int) -> Dict[str, Any]:
    workspace_dir = run_dir / "workspace" / case.name
    task_state_dir = run_dir / "task_state" / case.name
    workspace_dir.mkdir(parents=True, exist_ok=True)
    task_state_dir.mkdir(parents=True, exist_ok=True)

    return {
        "work_dir": str(workspace_dir),
        "task_state_dir": str(task_state_dir),
        "tool_ids": ["site_scoped_search---run", "downloader---download"],
        "allowed_tool_keys": [
            "site_scoped_search---run",
            "downloader---download",
            "file_system---*",
        ],
        "tool_bindings": {
            "site_scoped_search---run": {
                "config": {
                    "profile_id": "default",
                    "include_sites": list(case.include_sites),
                    "exclude_sites": [
                        "zhihu.com",
                        "zhuanlan.zhihu.com",
                        "csdn.net",
                        "weixin.sogou.com",
                        "juejin.cn",
                    ],
                    "strict_sites": bool(case.strict_sites),
                    "max_sites": 20,
                    "time_range": "month",
                    "max_results": 12,
                    "language": "zh-CN",
                    "engines": "baidu,360search",
                    "allow_runtime_override": True,
                }
            }
        },
        "enforce_non_core_tool_permissions": True,
        "max_chat_round": int(max_chat_round),
        "file_system_normalize_workspace_prefix": True,
    }


def _extract_task_state(task_state_file: Path) -> Dict[str, Any]:
    if not task_state_file.exists():
        return {"found": False, "error": f"state file not found: {task_state_file}"}
    try:
        payload = json.loads(task_state_file.read_text(encoding="utf-8"))
    except Exception as exc:
        return {"found": False, "error": f"read state failed: {exc}"}
    return {"found": True, "payload": payload}


def _extract_tool_traces(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    traces: List[Dict[str, Any]] = []
    for idx, msg in enumerate(messages):
        if not isinstance(msg, dict):
            continue
        if str(msg.get("role") or "") != "tool":
            continue
        traces.append(
            {
                "index": idx,
                "tool": str(msg.get("name") or ""),
                "content": str(msg.get("content") or ""),
            }
        )
    return traces


def _classify_file(path: Path) -> str:
    mime, _ = mimetypes.guess_type(str(path))
    ext = path.suffix.lower()
    if (mime and mime.startswith("image/")) or ext in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"}:
        return "image"
    if (mime and mime.startswith("video/")) or ext in {".mp4", ".webm", ".mkv", ".avi", ".mov"}:
        return "video"
    if (mime and mime.startswith("text/")) or ext in {".html", ".htm"}:
        return "html"
    return "other"


def _collect_downloaded_files(work_dir: Path) -> List[Dict[str, Any]]:
    download_root = work_dir / "downloads"
    if not download_root.exists():
        return []

    out: List[Dict[str, Any]] = []
    for p in sorted(download_root.rglob("*")):
        if not p.is_file():
            continue
        mime, _ = mimetypes.guess_type(str(p))
        out.append(
            {
                "path": str(p),
                "name": p.name,
                "size_bytes": p.stat().st_size,
                "mime": mime or "",
                "kind": _classify_file(p),
            }
        )
    return out


def _parse_search_trace(content: str) -> Dict[str, Any]:
    text = str(content or "")
    selected_sites: List[str] = []

    for pattern in (
        r"入选站点\s*[:：]\s*(.+)",
        r"selected\s+sites\s*[:：]\s*(.+)",
    ):
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match:
            raw = match.group(1)
            selected_sites = [x.strip().lower() for x in re.split(r"[,，]", raw) if x.strip()]
            break

    urls = re.findall(r"https?://[^\s)\]]+", text)
    dedup_urls: List[str] = []
    seen: set[str] = set()
    for u in urls:
        if u in seen:
            continue
        seen.add(u)
        dedup_urls.append(u)

    return {
        "selected_sites": selected_sites,
        "candidate_urls": dedup_urls,
    }


def _parse_downloader_trace(content: str) -> Optional[Dict[str, Any]]:
    parsed = safe_json_loads(str(content or "").strip())
    if isinstance(parsed, dict):
        return parsed
    return None


def _find_failure_points(
    *,
    case: AgentDecisionCase,
    tool_traces: List[Dict[str, Any]],
    downloaded_files: List[Dict[str, Any]],
    expected_min_image: int,
    expected_min_video: int,
) -> List[Dict[str, Any]]:
    failures: List[Dict[str, Any]] = []

    search_traces = [t for t in tool_traces if t.get("tool") == "site_scoped_search---run"]
    download_traces = [t for t in tool_traces if t.get("tool") == "downloader---download"]

    if not search_traces:
        failures.append({"stage": "search", "reason": "agent did not call site_scoped_search---run"})
    if not download_traces:
        failures.append({"stage": "download", "reason": "agent did not call downloader---download"})

    first_search_idx = search_traces[0]["index"] if search_traces else 10**9
    first_download_idx = download_traces[0]["index"] if download_traces else 10**9

    if first_download_idx < first_search_idx:
        failures.append(
            {
                "stage": "planner",
                "reason": "agent called downloader before search",
                "detail": {
                    "first_download_index": first_download_idx,
                    "first_search_index": first_search_idx,
                },
            }
        )

    if search_traces:
        parsed_search = _parse_search_trace(str(search_traces[-1].get("content") or ""))
        selected_sites = parsed_search.get("selected_sites") or []
        if selected_sites:
            selected_set = {str(x).lower() for x in selected_sites}
            required_set = {str(x).lower() for x in case.include_sites}
            unexpected = sorted(selected_set - required_set)
            if unexpected:
                failures.append(
                    {
                        "stage": "search_scope",
                        "reason": "search selected sites outside requested include_sites",
                        "detail": {
                            "unexpected_sites": unexpected,
                            "selected_sites": sorted(selected_set),
                            "requested_sites": sorted(required_set),
                        },
                    }
                )

    for trace in download_traces:
        parsed = _parse_downloader_trace(str(trace.get("content") or ""))
        if not isinstance(parsed, dict):
            continue

        if parsed.get("success") is False:
            failures.append(
                {
                    "stage": "download",
                    "reason": "downloader returned success=false",
                    "detail": parsed,
                }
            )
            continue

        results = parsed.get("results") if isinstance(parsed.get("results"), list) else []
        for item in results:
            if not isinstance(item, dict):
                continue
            if not bool(item.get("success")):
                message = str(item.get("message") or "")
                if "403" in message or "forbidden" in message.lower():
                    failures.append(
                        {
                            "stage": "download_forbidden",
                            "reason": "candidate URL denied by remote server",
                            "detail": {
                                "url": str(item.get("url") or ""),
                                "message": message,
                            },
                        }
                    )

            content_type = str(item.get("content_type") or "").lower()
            output_path = str(item.get("path") or "")
            if content_type.startswith("text/html"):
                failures.append(
                    {
                        "stage": "url_selection",
                        "reason": "downloaded HTML page instead of media file",
                        "detail": {
                            "url": str(item.get("url") or ""),
                            "path": output_path,
                            "content_type": content_type,
                        },
                    }
                )
            elif output_path.lower().endswith(".bin") and not content_type.startswith("video/"):
                failures.append(
                    {
                        "stage": "url_selection",
                        "reason": "downloaded generic .bin file with non-video content type",
                        "detail": {
                            "url": str(item.get("url") or ""),
                            "path": output_path,
                            "content_type": content_type,
                        },
                    }
                )

    image_count = len([x for x in downloaded_files if x.get("kind") == "image"])
    video_count = len([x for x in downloaded_files if x.get("kind") == "video"])
    if image_count < expected_min_image or video_count < expected_min_video:
        failures.append(
            {
                "stage": "result_check",
                "reason": "downloaded resources do not meet minimum requirement",
                "expected": {"image": expected_min_image, "video": expected_min_video},
                "actual": {"image": image_count, "video": video_count},
            }
        )

    # De-duplicate by stable key to keep summary readable.
    dedup: List[Dict[str, Any]] = []
    seen_keys: set[str] = set()
    for item in failures:
        key = json.dumps(item, ensure_ascii=False, sort_keys=True, default=str)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        dedup.append(item)
    return dedup


def _run_case(*, case: AgentDecisionCase, run_dir: Path, max_chat_round: int) -> Dict[str, Any]:
    context = build_context(case=case, run_dir=run_dir, max_chat_round=max_chat_round)
    started = now_utc_iso()
    exception_text = ""

    try:
        run_result = run_task_sync(
            case.task,
            context=context,
            data_manager=None,
            llm=None,
        )
    except Exception as exc:
        run_result = {
            "success": False,
            "message": f"run_task_sync exception: {exc}",
            "source": "agent_toolkit",
            "result": {},
            "steps": [],
        }
        exception_text = str(exc)

    result_block = run_result.get("result") if isinstance(run_result.get("result"), dict) else {}
    task_id = str(result_block.get("task_id") or "").strip()
    task_state_dir = Path(str(context["task_state_dir"]))
    task_state_file = task_state_dir / f"{task_id}.json" if task_id else Path("")
    state_data = _extract_task_state(task_state_file) if task_id else {"found": False, "error": "missing task_id"}

    payload = state_data.get("payload") if isinstance(state_data.get("payload"), dict) else {}
    messages = payload.get("messages") if isinstance(payload.get("messages"), list) else []
    tool_traces = _extract_tool_traces(messages)
    downloaded_files = _collect_downloaded_files(Path(str(context["work_dir"])))
    failure_points = _find_failure_points(
        case=case,
        tool_traces=tool_traces,
        downloaded_files=downloaded_files,
        expected_min_image=case.expected_min_image,
        expected_min_video=case.expected_min_video,
    )

    case_ok = len(failure_points) == 0
    report = {
        "case": asdict(case),
        "started_at": started,
        "finished_at": now_utc_iso(),
        "ok": case_ok,
        "failure_points": failure_points,
        "task_id": task_id,
        "task_state_file": str(task_state_file) if task_id else "",
        "context": context,
        "run_result": run_result,
        "tool_traces": tool_traces,
        "downloaded_files": downloaded_files,
        "exception": exception_text,
    }
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Agent-decision downloader test (search + download).")
    parser.add_argument("--theme", default="机器人视觉", help="Task theme.")
    parser.add_argument("--max-chat-round", type=int, default=10, help="Max chat rounds for each case.")
    parser.add_argument(
        "--output-root",
        default=str(REPO_ROOT / "server" / "scripts" / "downloader_agent_decision_runs"),
        help="Result output root.",
    )
    args = parser.parse_args()

    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    run_dir = Path(args.output_root).resolve() / f"run-{ts}"
    run_dir.mkdir(parents=True, exist_ok=True)

    env = {
        "started_at": now_utc_iso(),
        "python_executable": sys.executable,
        "python_version": sys.version,
        "theme": args.theme,
        "max_chat_round": args.max_chat_round,
        "run_dir": str(run_dir),
    }
    (run_dir / "env.json").write_text(safe_json_dumps(env), encoding="utf-8")

    reports: List[Dict[str, Any]] = []
    for case in build_cases(str(args.theme)):
        report = _run_case(case=case, run_dir=run_dir, max_chat_round=int(args.max_chat_round))
        reports.append(report)
        (run_dir / f"{case.name}.json").write_text(safe_json_dumps(report), encoding="utf-8")

    failed = [x for x in reports if not bool(x.get("ok"))]
    summary = {
        "ok": len(failed) == 0,
        "total_cases": len(reports),
        "passed_cases": len(reports) - len(failed),
        "failed_cases": len(failed),
        "run_dir": str(run_dir),
        "cases": [
            {
                "name": (x.get("case") or {}).get("name"),
                "scenario": (x.get("case") or {}).get("scenario"),
                "ok": bool(x.get("ok")),
                "failure_points": x.get("failure_points") or [],
                "task_id": x.get("task_id"),
            }
            for x in reports
        ],
    }
    (run_dir / "summary.json").write_text(safe_json_dumps(summary), encoding="utf-8")
    print(str(run_dir))
    print(safe_json_dumps(summary))
    return 0 if summary["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
