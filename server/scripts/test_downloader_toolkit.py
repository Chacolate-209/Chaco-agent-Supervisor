from __future__ import annotations

import argparse
import importlib.util
import json
import subprocess
import sys
import traceback
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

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
class TestCase:
    name: str
    description: str
    task: str
    tool_args: Dict[str, Any]
    scenario: str = "resource_only"
    theme: str = ""
    requires_yt_dlp: bool = False
class OneToolCallLLM:
    """Deterministic local stub: first call tool, second return final text."""
    def __init__(self, *, tool_name: str, tool_args: Dict[str, Any], final_message: str) -> None:
        self.tool_name = str(tool_name)
        self.tool_args = dict(tool_args)
        self.final_message = str(final_message)
        self._tool_called = False

    def generate(self, messages: Any, tools: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        tools = tools or []
        if not tools:
            return {
                "role": "assistant",
                "content": '{"estimated_steps": 2, "reason": "single tool call + summary"}',
                "tool_calls": [],
            }

        if not self._tool_called:
            available = {
                str(item.get("tool_name") or "").strip()
                for item in tools
                if isinstance(item, dict)
            }
            if self.tool_name not in available:
                return {
                    "role": "assistant",
                    "content": f"Tool not available: {self.tool_name}",
                    "tool_calls": [],
                }
            self._tool_called = True
            return {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": "dl_call_1",
                        "type": "function",
                        "function": {
                            "name": self.tool_name,
                            "arguments": json.dumps(self.tool_args, ensure_ascii=False),
                        },
                    }
                ],
            }

        return {
            "role": "assistant",
            "content": self.final_message,
            "tool_calls": [],
        }


def run_cmd(cmd: List[str]) -> Dict[str, Any]:
    started = now_utc_iso()
    cp = subprocess.run(cmd, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    return {
        "started_at": started,
        "finished_at": now_utc_iso(),
        "returncode": cp.returncode,
        "command": cmd,
        "stdout": cp.stdout,
        "stderr": cp.stderr,
    }


def ensure_dependency(
    *,
    module_name: str,
    package_name: str,
    install_missing: bool,
    pip_log: List[Dict[str, Any]],
) -> Dict[str, Any]:
    found = importlib.util.find_spec(module_name) is not None
    result: Dict[str, Any] = {
        "module": module_name,
        "package": package_name,
        "available": bool(found),
        "install_attempted": False,
        "install_ok": bool(found),
    }
    if found or not install_missing:
        return result

    install_result = run_cmd([sys.executable, "-m", "pip", "install", package_name])
    pip_log.append(install_result)
    result["install_attempted"] = True
    result["install_returncode"] = int(install_result.get("returncode") or 0)
    found_after = importlib.util.find_spec(module_name) is not None
    result["available"] = bool(found_after)
    result["install_ok"] = bool(found_after)
    if not found_after:
        result["install_error"] = (
            str(install_result.get("stderr") or "").strip()
            or str(install_result.get("stdout") or "").strip()
        )[:2000]
    return result


def extract_tool_payload_from_state(task_state_file: Path) -> Dict[str, Any]:
    if not task_state_file.exists():
        return {"found": False, "error": f"state file not found: {task_state_file}"}

    try:
        state = json.loads(task_state_file.read_text(encoding="utf-8"))
    except Exception as exc:
        return {"found": False, "error": f"read state failed: {exc}"}

    messages = state.get("messages") if isinstance(state.get("messages"), list) else []
    tool_messages = [
        msg
        for msg in messages
        if isinstance(msg, dict)
        and str(msg.get("role") or "") == "tool"
        and str(msg.get("name") or "") == "downloader---download"
    ]
    if not tool_messages:
        return {"found": False, "error": "no downloader tool message in state"}

    raw_content = str(tool_messages[-1].get("content") or "")
    parsed = safe_json_loads(raw_content)
    return {
        "found": True,
        "raw_content": raw_content,
        "parsed": parsed,
        "message_count": len(tool_messages),
    }


def collect_downloaded_files(tool_payload: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if not isinstance(tool_payload, dict):
        return []
    results = tool_payload.get("results")
    if not isinstance(results, list):
        return []

    out: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for item in results:
        if not isinstance(item, dict):
            continue
        path_value = str(item.get("path") or "").strip()
        if path_value and path_value not in seen:
            seen.add(path_value)
            p = Path(path_value)
            out.append(
                {
                    "path": path_value,
                    "exists": p.exists(),
                    "size_bytes": (p.stat().st_size if p.exists() and p.is_file() else 0),
                }
            )
        downloaded = item.get("downloaded")
        if isinstance(downloaded, list):
            for raw in downloaded:
                path_text = str(raw or "").strip()
                if not path_text or path_text in seen:
                    continue
                seen.add(path_text)
                p = Path(path_text)
                out.append(
                    {
                        "path": path_text,
                        "exists": p.exists(),
                        "size_bytes": (p.stat().st_size if p.exists() and p.is_file() else 0),
                    }
                )
    return out


def evaluate_case(
    *,
    case: TestCase,
    run_result: Dict[str, Any],
    tool_payload: Optional[Dict[str, Any]],
    files: List[Dict[str, Any]],
) -> Dict[str, Any]:
    success_flag = bool(run_result.get("success"))
    result_block = run_result.get("result") if isinstance(run_result.get("result"), dict) else {}
    status = str(result_block.get("status") or "")

    ok = bool(success_flag and status == "completed")
    reasons: List[str] = []
    if not success_flag:
        reasons.append("run_task_sync.success=false")
    if status != "completed":
        reasons.append(f"agent_status={status or 'unknown'}")

    parsed = tool_payload if isinstance(tool_payload, dict) else {}
    if not parsed:
        ok = False
        reasons.append("no tool payload parsed")
    else:
        if not bool(parsed.get("success")):
            ok = False
            reasons.append("downloader success=false")

    existing_files = [x for x in files if bool(x.get("exists"))]
    if not existing_files:
        ok = False
        reasons.append("no downloaded file found on disk")

    return {
        "pass": ok,
        "reasons": reasons,
        "existing_file_count": len(existing_files),
        "downloaded_file_count": len(files),
        "case_requires_yt_dlp": case.requires_yt_dlp,
    }


def _host_label(url: str) -> str:
    try:
        host = str(urlparse(str(url)).netloc or "").strip().lower()
    except Exception:
        host = ""
    if host.startswith("www."):
        host = host[4:]
    return host or "指定站点"


def _task_text(*, theme: str, scenario: str, resource: str, site: str = "") -> str:
    topic = str(theme or "").strip() or "AI 行业观察"
    site_text = str(site or "").strip() or "指定站点"
    if scenario == "site_specific":
        if resource == "image":
            return f"主题：{topic}。请从 {site_text} 获取 1 张配图并下载到本地，返回文件路径。"
        if resource == "video":
            return f"主题：{topic}。请从 {site_text} 获取 1 段公开视频并下载到本地，返回文件路径。"
        if resource == "extract_image":
            return f"主题：{topic}。请在 {site_text} 页面提取并下载图片资源，返回路径。"
    if resource == "image":
        return f"主题：{topic}。需要 1 张可用配图，请下载到本地并返回路径。"
    if resource == "video":
        return f"主题：{topic}。需要 1 段可用视频，请下载到本地并返回路径。"
    if resource == "extract_image":
        return f"主题：{topic}。请从公开网页提取并下载图片资源，返回路径。"
    return f"主题：{topic}。请完成资源下载并返回本地路径。"


def build_cases(args: argparse.Namespace) -> List[TestCase]:
    theme = str(args.theme or "").strip() or "AI 行业观察"
    mode = str(args.case_mode or "mixed").strip().lower()
    max_count = int(args.max_count)
    cases: List[TestCase] = []

    if mode in {"mixed", "site_only"}:
        cases.extend(
            [
                TestCase(
                    name="site_image_direct",
                    description="Site-specific image download.",
                    task=_task_text(
                        theme=theme,
                        scenario="site_specific",
                        resource="image",
                        site=_host_label(str(args.site_image_url)),
                    ),
                    tool_args={"urls": [str(args.site_image_url)], "file_type": "image"},
                    scenario="site_specific",
                    theme=theme,
                ),
                TestCase(
                    name="site_video_direct",
                    description="Site-specific video download.",
                    task=_task_text(
                        theme=theme,
                        scenario="site_specific",
                        resource="video",
                        site=_host_label(str(args.site_video_url)),
                    ),
                    tool_args={"urls": [str(args.site_video_url)], "file_type": "video"},
                    scenario="site_specific",
                    theme=theme,
                ),
                TestCase(
                    name="site_extract_from_page_images",
                    description="Site-specific page image extraction.",
                    task=_task_text(
                        theme=theme,
                        scenario="site_specific",
                        resource="extract_image",
                        site=_host_label(str(args.site_page_url)),
                    ),
                    tool_args={
                        "urls": [str(args.site_page_url)],
                        "extract_from_page": True,
                        "file_type": "image",
                        "max_count": max_count,
                    },
                    scenario="site_specific",
                    theme=theme,
                ),
            ]
        )

    if mode in {"mixed", "requirement_only"}:
        cases.extend(
            [
                TestCase(
                    name="req_image_direct",
                    description="Requirement-only image download.",
                    task=_task_text(theme=theme, scenario="resource_only", resource="image"),
                    tool_args={"urls": [str(args.image_url)], "file_type": "image"},
                    scenario="resource_only",
                    theme=theme,
                ),
                TestCase(
                    name="req_video_direct",
                    description="Requirement-only video download.",
                    task=_task_text(theme=theme, scenario="resource_only", resource="video"),
                    tool_args={"urls": [str(args.video_url)], "file_type": "video"},
                    scenario="resource_only",
                    theme=theme,
                ),
                TestCase(
                    name="req_extract_from_page_images",
                    description="Requirement-only page image extraction.",
                    task=_task_text(theme=theme, scenario="resource_only", resource="extract_image"),
                    tool_args={
                        "urls": [str(args.page_url)],
                        "extract_from_page": True,
                        "file_type": "image",
                        "max_count": max_count,
                    },
                    scenario="resource_only",
                    theme=theme,
                ),
            ]
        )

    if not bool(args.skip_platform_video):
        if mode == "site_only":
            platform_scenario = "site_specific"
            platform_site = _host_label(str(args.site_platform_video_url))
            platform_url = str(args.site_platform_video_url)
        else:
            platform_scenario = "resource_only"
            platform_site = ""
            platform_url = str(args.platform_video_url)
        cases.append(
            TestCase(
                name="video_platform_yt_dlp",
                description="Platform video download via yt-dlp path.",
                task=_task_text(
                    theme=theme,
                    scenario=platform_scenario,
                    resource="video",
                    site=platform_site,
                ),
                tool_args={"urls": [platform_url], "file_type": "auto"},
                scenario=platform_scenario,
                theme=theme,
                requires_yt_dlp=True,
            )
        )

    return cases


def main() -> int:
    parser = argparse.ArgumentParser(description="AgentToolkit downloader tool integration test runner.")
    parser.add_argument(
        "--output-root",
        default=str(REPO_ROOT / "server" / "scripts" / "downloader_toolkit_test_runs"),
        help="Directory to keep test run artifacts.",
    )
    parser.add_argument("--install-missing", action="store_true", help="Install missing deps via pip.")
    parser.add_argument(
        "--theme",
        default="AI 行业观察",
        help="Theme text used in task prompts.",
    )
    parser.add_argument(
        "--case-mode",
        default="mixed",
        choices=["mixed", "site_only", "requirement_only"],
        help="Task mode: mixed / site_only / requirement_only.",
    )
    parser.add_argument(
        "--site-image-url",
        default="https://www.python.org/static/img/python-logo.png",
        help="Site-specific direct image URL.",
    )
    parser.add_argument(
        "--site-video-url",
        default="https://samplelib.com/lib/preview/mp4/sample-5s.mp4",
        help="Site-specific direct video URL.",
    )
    parser.add_argument(
        "--site-page-url",
        default="https://www.python.org/",
        help="Site-specific page URL for extract_from_page case.",
    )
    parser.add_argument(
        "--site-platform-video-url",
        default="https://www.bilibili.com/video/BV1GJ411x7h7/",
        help="Site-specific platform video URL for yt-dlp case.",
    )
    parser.add_argument(
        "--image-url",
        default="https://raw.githubusercontent.com/github/explore/main/topics/python/python.png",
        help="Requirement-only direct image URL.",
    )
    parser.add_argument(
        "--video-url",
        default="https://samplelib.com/lib/preview/mp4/sample-5s.mp4",
        help="Requirement-only direct video URL.",
    )
    parser.add_argument(
        "--page-url",
        default="https://www.python.org/",
        help="Requirement-only page URL for extract_from_page case.",
    )
    parser.add_argument(
        "--platform-video-url",
        default="https://www.bilibili.com/video/BV1GJ411x7h7/",
        help="Requirement-only platform video URL for yt-dlp case.",
    )
    parser.add_argument("--skip-platform-video", action="store_true", help="Skip yt-dlp platform test case.")
    parser.add_argument("--max-count", type=int, default=2, help="max_count for extract_from_page mode.")
    args = parser.parse_args()

    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    run_dir = Path(args.output_root).resolve() / f"run-{ts}"
    workspace_dir = run_dir / "workspace"
    task_state_dir = run_dir / "task_state"
    case_dir = run_dir / "cases"
    run_dir.mkdir(parents=True, exist_ok=True)
    workspace_dir.mkdir(parents=True, exist_ok=True)
    task_state_dir.mkdir(parents=True, exist_ok=True)
    case_dir.mkdir(parents=True, exist_ok=True)

    pip_log: List[Dict[str, Any]] = []
    deps = {
        "requests": ensure_dependency(
            module_name="requests",
            package_name="requests",
            install_missing=bool(args.install_missing),
            pip_log=pip_log,
        ),
        "beautifulsoup4": ensure_dependency(
            module_name="bs4",
            package_name="beautifulsoup4",
            install_missing=bool(args.install_missing),
            pip_log=pip_log,
        ),
        "yt-dlp": ensure_dependency(
            module_name="yt_dlp",
            package_name="yt-dlp",
            install_missing=bool(args.install_missing),
            pip_log=pip_log,
        ),
    }

    env_info = {
        "started_at": now_utc_iso(),
        "python_executable": sys.executable,
        "python_version": sys.version,
        "repo_root": str(REPO_ROOT),
        "run_dir": str(run_dir),
        "workspace_dir": str(workspace_dir),
        "task_state_dir": str(task_state_dir),
        "theme": args.theme,
        "case_mode": args.case_mode,
    }
    (run_dir / "env_info.json").write_text(safe_json_dumps(env_info), encoding="utf-8")
    (run_dir / "dependency_checks.json").write_text(safe_json_dumps(deps), encoding="utf-8")
    (run_dir / "pip_install_log.json").write_text(safe_json_dumps(pip_log), encoding="utf-8")

    base_context = {
        "work_dir": str(workspace_dir),
        "task_state_dir": str(task_state_dir),
        "allowed_tool_keys": ["downloader---download"],
        "enforce_non_core_tool_permissions": True,
        "max_chat_round": 4,
    }
    (run_dir / "base_context.json").write_text(safe_json_dumps(base_context), encoding="utf-8")

    cases = build_cases(args)
    case_reports: List[Dict[str, Any]] = []
    (run_dir / "cases_manifest.json").write_text(
        safe_json_dumps([asdict(case) for case in cases]),
        encoding="utf-8",
    )

    for case in cases:
        started_at = now_utc_iso()
        llm = OneToolCallLLM(
            tool_name="downloader---download",
            tool_args=case.tool_args,
            final_message=f"{case.name} done",
        )

        run_result: Dict[str, Any]
        error_text = ""
        try:
            run_result = run_task_sync(
                case.task,
                context=base_context,
                data_manager=None,
                llm=llm,
            )
        except Exception:
            run_result = {
                "success": False,
                "message": "run_task_sync exception",
                "source": "agent_toolkit",
                "result": {},
                "steps": [],
            }
            error_text = traceback.format_exc()

        result_block = run_result.get("result") if isinstance(run_result.get("result"), dict) else {}
        task_id = str(result_block.get("task_id") or "").strip()
        state_file = task_state_dir / f"{task_id}.json" if task_id else Path("")
        extracted = extract_tool_payload_from_state(state_file) if task_id else {"found": False, "error": "no task_id"}
        parsed_tool_payload = extracted.get("parsed") if isinstance(extracted.get("parsed"), dict) else None
        files = collect_downloaded_files(parsed_tool_payload)
        evaluation = evaluate_case(
            case=case,
            run_result=run_result,
            tool_payload=parsed_tool_payload,
            files=files,
        )

        report = {
            "case": asdict(case),
            "started_at": started_at,
            "finished_at": now_utc_iso(),
            "task_id": task_id,
            "state_file": str(state_file) if task_id else "",
            "run_result": run_result,
            "tool_payload_extract": extracted,
            "downloaded_files": files,
            "evaluation": evaluation,
            "exception_traceback": error_text,
        }
        case_reports.append(report)
        (case_dir / f"{case.name}.json").write_text(safe_json_dumps(report), encoding="utf-8")

    passed = [r for r in case_reports if bool((r.get("evaluation") or {}).get("pass"))]
    failed = [r for r in case_reports if not bool((r.get("evaluation") or {}).get("pass"))]

    summary = {
        "ok": len(failed) == 0,
        "total_cases": len(case_reports),
        "passed_cases": len(passed),
        "failed_cases": len(failed),
        "run_dir": str(run_dir),
        "dependency_checks": deps,
        "cases": [
            {
                "name": (item.get("case") or {}).get("name"),
                "scenario": (item.get("case") or {}).get("scenario"),
                "pass": bool((item.get("evaluation") or {}).get("pass")),
                "reasons": (item.get("evaluation") or {}).get("reasons") or [],
                "task_id": item.get("task_id"),
            }
            for item in case_reports
        ],
    }

    (run_dir / "summary.json").write_text(safe_json_dumps(summary), encoding="utf-8")
    lines = [
        "# Downloader Toolkit Test Summary",
        f"- OK: {summary['ok']}",
        f"- Total: {summary['total_cases']}",
        f"- Passed: {summary['passed_cases']}",
        f"- Failed: {summary['failed_cases']}",
        "",
        "## Cases",
    ]
    for item in summary["cases"]:
        lines.append(
            f"- {item['name']} [{item['scenario']}]: pass={item['pass']} reasons={item['reasons']}"
        )
    (run_dir / "summary.md").write_text("\n".join(lines), encoding="utf-8")

    print(str(run_dir))
    print(safe_json_dumps(summary))
    return 0 if summary["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
