from __future__ import annotations

import argparse
import asyncio
import contextlib
import importlib
import importlib.metadata
import io
import json
import os
import platform
import re
import sys
import traceback
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.agent_toolkit.tools.browser_use_tool import BrowserUseTool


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
class BrowserUseCase:
    name: str
    category: str
    description: str
    instruction: str
    start_url: str = ""
    max_steps: int = 8
    headless: bool = True
    expected_signals: List[str] = field(default_factory=list)


def build_cases() -> List[BrowserUseCase]:
    return [
        BrowserUseCase(
            name="specified_taobao_rtx4060",
            category="price_extract",
            description="Given a specific Taobao search page, extract product title and price samples.",
            start_url="https://s.taobao.com/search?q=RTX%204060%20%E6%98%BE%E5%8D%A1",
            instruction=(
                "在当前淘宝搜索结果中，找到 RTX 4060 显卡相关商品，"
                "返回 3 个商品标题和对应价格，并总结一个大致价格区间。"
            ),
            max_steps=10,
            expected_signals=["4060", "价格", "淘宝"],
        ),
        BrowserUseCase(
            name="unspecified_gpu_price_search",
            category="price_search",
            description="Without a start URL, search the web for RTX 4060 prices and return one or more samples.",
            instruction=(
                "通过网页搜索查询 RTX 4060 显卡当前电商价格，"
                "返回至少 2 个价格样本、商品或页面标题，以及来源网址。"
            ),
            max_steps=10,
            expected_signals=["4060", "价格"],
        ),
        BrowserUseCase(
            name="specified_eastmoney_quote",
            category="quote_extract",
            description="Given a specific finance page, extract a stock quote snapshot.",
            start_url="https://quote.eastmoney.com/sh600519.html",
            instruction=(
                "查看当前页面的贵州茅台股票行情，返回最新价、涨跌额、涨跌幅和来源网址。"
            ),
            max_steps=8,
            expected_signals=["贵州茅台", "最新", "涨跌"],
        ),
        BrowserUseCase(
            name="unspecified_market_quote_search",
            category="quote_search",
            description="Without a start URL, find a finance site and return a market quote snapshot.",
            instruction=(
                "通过网页搜索查询上证指数当前行情，"
                "返回最新点位、涨跌幅和来源网址。"
            ),
            max_steps=10,
            expected_signals=["上证指数", "涨跌"],
        ),
        BrowserUseCase(
            name="demo_login_public_credentials",
            category="login",
            description="Use a public demo login page and known demo credentials.",
            start_url="https://the-internet.herokuapp.com/login",
            instruction=(
                "使用公开演示账号登录当前页面。用户名 tomsmith，密码 SuperSecretPassword!。"
                "登录成功后，返回页面上的成功提示文本和当前网址。"
            ),
            max_steps=8,
            expected_signals=["成功", "登录"],
        ),
        BrowserUseCase(
            name="demo_form_submit",
            category="fill_form",
            description="Fill and submit a public demo form page.",
            start_url="https://www.selenium.dev/selenium/web/web-form.html",
            instruction=(
                "填写并提交当前表单：文本框填 BrowserUse Test，密码填 Chaco123!，"
                "文本域填 This is a browser_use form submission test.，日期任选有效值。"
                "提交后返回页面确认文本和当前网址。"
            ),
            max_steps=8,
            expected_signals=["BrowserUse", "submit"],
        ),
    ]


def collect_dependency_checks() -> Dict[str, Any]:
    checks: Dict[str, Any] = {
        "python_executable": sys.executable,
        "python_version": sys.version,
        "platform": platform.platform(),
        "env": {
            "BROWSER_AUTOMATION_LLM_PROVIDER": os.getenv("BROWSER_AUTOMATION_LLM_PROVIDER", ""),
            "BROWSER_AUTOMATION_LLM_MODEL": os.getenv("BROWSER_AUTOMATION_LLM_MODEL", ""),
        },
    }

    for package_name in ("browser-use", "playwright", "openai"):
        try:
            checks[f"{package_name}_version"] = importlib.metadata.version(package_name)
        except Exception as exc:
            checks[f"{package_name}_version"] = f"missing: {exc}"

    try:
        browser_use_module = importlib.import_module("browser_use")
        checks["browser_use_module"] = getattr(browser_use_module, "__file__", "")
        checks["browser_use_import_ok"] = True
    except Exception as exc:
        checks["browser_use_module"] = ""
        checks["browser_use_import_ok"] = False
        checks["browser_use_import_error"] = str(exc)

    try:
        from browser_use import Agent, Browser

        checks["browser_use_agent_available"] = Agent is not None
        checks["browser_use_browser_available"] = Browser is not None
    except Exception as exc:
        checks["browser_use_agent_available"] = False
        checks["browser_use_browser_available"] = False
        checks["browser_use_symbol_error"] = str(exc)

    return checks


def evaluate_case(case: BrowserUseCase, parsed: Optional[Dict[str, Any]], raw_output: str) -> Dict[str, Any]:
    reasons: List[str] = []
    warnings: List[str] = []

    if parsed is None:
        reasons.append("tool output is not valid JSON")
        return {
            "pass": False,
            "reasons": reasons,
            "warnings": warnings,
            "signal_hits": [],
            "has_number": bool(re.search(r"\d", raw_output or "")),
        }

    success = bool(parsed.get("success"))
    content = str(parsed.get("content") or "")
    urls = parsed.get("urls") if isinstance(parsed.get("urls"), list) else []
    lower_content = content.lower()

    if not success:
        reasons.append("tool reported failure")
    if not content.strip():
        reasons.append("content is empty")
    if not urls:
        warnings.append("urls is empty")

    signal_hits = [signal for signal in case.expected_signals if signal.lower() in lower_content]
    has_number = bool(re.search(r"\d", content))

    if case.category in {"price_extract", "price_search", "quote_extract", "quote_search"} and not has_number:
        reasons.append("content does not contain obvious numeric data")

    if case.category == "login":
        if "success" not in lower_content and "successful" not in lower_content and "成功" not in content:
            warnings.append("login success wording not detected in content")

    if case.category == "fill_form":
        if "received" not in lower_content and "submit" not in lower_content and "提交" not in content:
            warnings.append("submission wording not detected in content")

    return {
        "pass": len(reasons) == 0,
        "reasons": reasons,
        "warnings": warnings,
        "signal_hits": signal_hits,
        "has_number": has_number,
    }


async def run_case(
    *,
    tool: BrowserUseTool,
    case: BrowserUseCase,
    case_dir: Path,
) -> Dict[str, Any]:
    case_dir.mkdir(parents=True, exist_ok=True)

    tool_args = {
        "instruction": case.instruction,
        "max_steps": case.max_steps,
        "headless": case.headless,
    }
    if case.start_url:
        tool_args["start_url"] = case.start_url

    stdout_buffer = io.StringIO()
    stderr_buffer = io.StringIO()
    started_at = now_utc_iso()
    raw_output = ""
    exception_text = ""

    try:
        with contextlib.redirect_stdout(stdout_buffer), contextlib.redirect_stderr(stderr_buffer):
            raw_output = await tool.call_tool("browser_use", tool_name="run", tool_args=tool_args)
    except Exception:
        exception_text = traceback.format_exc()

    finished_at = now_utc_iso()
    parsed = safe_json_loads(raw_output) if raw_output else None
    evaluation = evaluate_case(case, parsed, raw_output)

    report = {
        "case": asdict(case),
        "started_at": started_at,
        "finished_at": finished_at,
        "tool_args": tool_args,
        "raw_output": raw_output,
        "parsed_output": parsed,
        "evaluation": evaluation,
        "captured_stdout": stdout_buffer.getvalue(),
        "captured_stderr": stderr_buffer.getvalue(),
        "exception_traceback": exception_text,
    }
    (case_dir / f"{case.name}.json").write_text(safe_json_dumps(report), encoding="utf-8")
    return report


async def main_async(args: argparse.Namespace) -> int:
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    run_dir = Path(args.output_root).resolve() / f"run-{timestamp}"
    case_dir = run_dir / "cases"
    run_dir.mkdir(parents=True, exist_ok=True)
    case_dir.mkdir(parents=True, exist_ok=True)

    env_info = {
        "started_at": now_utc_iso(),
        "repo_root": str(REPO_ROOT),
        "run_dir": str(run_dir),
        "python_executable": sys.executable,
        "python_version": sys.version,
        "platform": platform.platform(),
        "selected_cases": args.cases or [],
    }
    (run_dir / "env_info.json").write_text(safe_json_dumps(env_info), encoding="utf-8")
    (run_dir / "dependency_checks.json").write_text(
        safe_json_dumps(collect_dependency_checks()),
        encoding="utf-8",
    )

    selected = {item.strip() for item in (args.cases or []) if item.strip()}
    cases = [case for case in build_cases() if not selected or case.name in selected]
    (run_dir / "cases_manifest.json").write_text(
        safe_json_dumps([asdict(case) for case in cases]),
        encoding="utf-8",
    )

    tool = BrowserUseTool(
        SimpleNamespace(
            output_dir=str(run_dir / "tool_output"),
            tools=SimpleNamespace(),
        )
    )

    reports: List[Dict[str, Any]] = []
    for case in cases:
        print(f"[RUN] {case.name}", flush=True)
        report = await run_case(tool=tool, case=case, case_dir=case_dir)
        reports.append(report)
        passed = bool(((report.get("evaluation") or {}).get("pass")))
        print(f"[DONE] {case.name} pass={passed}", flush=True)

    summary = {
        "ok": all(bool((item.get("evaluation") or {}).get("pass")) for item in reports),
        "total_cases": len(reports),
        "passed_cases": len([item for item in reports if bool((item.get("evaluation") or {}).get("pass"))]),
        "failed_cases": len([item for item in reports if not bool((item.get("evaluation") or {}).get("pass"))]),
        "run_dir": str(run_dir),
        "cases": [
            {
                "name": (item.get("case") or {}).get("name"),
                "category": (item.get("case") or {}).get("category"),
                "pass": bool((item.get("evaluation") or {}).get("pass")),
                "reasons": (item.get("evaluation") or {}).get("reasons") or [],
                "warnings": (item.get("evaluation") or {}).get("warnings") or [],
                "content": ((item.get("parsed_output") or {}).get("content") if isinstance(item.get("parsed_output"), dict) else ""),
                "urls": ((item.get("parsed_output") or {}).get("urls") if isinstance(item.get("parsed_output"), dict) else []),
            }
            for item in reports
        ],
    }
    (run_dir / "summary.json").write_text(safe_json_dumps(summary), encoding="utf-8")

    lines = [
        "# Browser Use Tool Test Summary",
        f"- OK: {summary['ok']}",
        f"- Total: {summary['total_cases']}",
        f"- Passed: {summary['passed_cases']}",
        f"- Failed: {summary['failed_cases']}",
        f"- Run Dir: {summary['run_dir']}",
        "",
        "## Cases",
    ]
    for item in summary["cases"]:
        lines.append(f"- {item['name']}: pass={item['pass']}")
        if item["reasons"]:
            lines.append(f"  reasons: {'; '.join(item['reasons'])}")
        if item["warnings"]:
            lines.append(f"  warnings: {'; '.join(item['warnings'])}")
        if item["content"]:
            lines.append(f"  content: {item['content']}")
        if item["urls"]:
            lines.append(f"  urls: {', '.join([str(x) for x in item['urls']])}")
    (run_dir / "summary.md").write_text("\n".join(lines), encoding="utf-8")

    print(f"[SUMMARY] ok={summary['ok']} run_dir={run_dir}", flush=True)
    return 0 if summary["ok"] else 1


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run real-site browser_use tool capability tests.")
    parser.add_argument(
        "--output-root",
        default=str(REPO_ROOT / "server" / "scripts" / "browser_use_test_runs"),
        help="Directory used to store test outputs.",
    )
    parser.add_argument(
        "--cases",
        nargs="*",
        default=[],
        help="Optional subset of case names to run.",
    )
    return parser.parse_args()


def main() -> int:
    return asyncio.run(main_async(parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
