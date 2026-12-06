"""Render the evaluation payload as a human-readable markdown report."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Dict, List


def _md_escape(text: Any) -> str:
    return str(text or "").replace("|", "\\|").replace("\n", " ").strip()


def _step_rows(steps: List[Dict[str, Any]]) -> List[str]:
    rows = ["| # | 工具 | 操作 | think | 结果摘要 |", "| --- | --- | --- | --- | --- |"]
    for index, step in enumerate(steps, start=1):
        outcome = _md_escape(str(step.get("outcome") or ""))[:180]
        rows.append(
            "| {idx} | `{tool}` | {op} | {think} | {outcome} |".format(
                idx=index,
                tool=_md_escape(step.get("tool")),
                op=_md_escape(step.get("operation") or "-"),
                think=_md_escape(str(step.get("think") or ""))[:60],
                outcome=outcome,
            )
        )
    return rows


def render(payload: Dict[str, Any], *, seeds: Dict[str, Any] | None = None) -> str:
    summary = payload.get("summary") or {}
    results = payload.get("results") or []
    lines: List[str] = []
    lines.append("# 主管调度评测报告")
    lines.append("")
    lines.append(f"- 生成时间：{payload.get('generated_at') or time.strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append(f"- 隔离数据目录：`{payload.get('state_dir') or ''}`")
    lines.append(
        "- 真实部分：主管提示词、Context Scout、记忆检索、任务包落盘、调度选型、守卫与预算"
    )
    lines.append("- 桩：CLI 进程、toolkit 执行、日程写入 → 立即返回「已完成」，不产生真实文件")
    lines.append("")
    if seeds:
        lines.append("## 记忆种子")
        lines.append("")
        lines.append(f"- 模拟画像：{seeds.get('persona', '')}")
        lines.append(f"- 全局约束 {seeds.get('constraints', 0)} 条、经验卡 {seeds.get('experience', 0)} 条、"
                     f"项目决策 {seeds.get('project', 0)} 条")
        for card in seeds.get("experience_titles") or []:
            lines.append(f"  - 经验卡：{card}")
        lines.append("")

    lines.append("## 总览")
    lines.append("")
    lines.append(
        f"共 {summary.get('total', 0)} 个场景，通过 {summary.get('passed', 0)}，"
        f"失败 {summary.get('failed', 0)}，通过率 {float(summary.get('pass_rate') or 0) * 100:.0f}%，"
        f"软偏差 {summary.get('soft_warnings', 0)} 条，总耗时 {summary.get('total_seconds', 0)} 秒。"
    )
    lines.append("")
    lines.append("| 分组 | 通过 / 总数 |")
    lines.append("| --- | --- |")
    for group, bucket in (summary.get("groups") or {}).items():
        lines.append(f"| {group} | {bucket.get('passed')} / {bucket.get('total')} |")
    lines.append("")
    lines.append("| 场景 | 标题 | 结果 | 轨迹 |")
    lines.append("| --- | --- | --- | --- |")
    for item in results:
        mark = "✅ 通过" if item["passed"] else "❌ 失败"
        lines.append(
            f"| {item['scenario']} | {_md_escape(item['title'])} | {mark} | "
            f"{_md_escape(' > '.join(item.get('trail') or []))} |"
        )
    lines.append("")

    lines.append("## 逐场景明细")
    lines.append("")
    for item in results:
        lines.append(f"### {item['scenario']} · {item['title']}")
        lines.append("")
        if item.get("rationale"):
            lines.append(f"**考察点**：{item['rationale']}")
            lines.append("")
        for turn in item.get("turns") or []:
            lines.append(f"**用户（第 {turn.get('index')} 轮）**：{turn.get('user_input')}")
            lines.append("")
            if turn.get("steps"):
                lines.extend(_step_rows(turn["steps"]))
            else:
                lines.append("（没有执行任何步骤）")
            lines.append("")
            stubs = turn.get("stub_calls") or []
            if stubs:
                called = "、".join(
                    f"{call.get('kind')}·{call.get('provider') or '-'}" for call in stubs
                )
                lines.append(f"桩收到：{called}")
                lines.append("")
            packages = turn.get("packages") or []
            if packages:
                for package in packages:
                    lines.append(
                        f"- 任务包 `{package.get('package_id')}`：{package.get('title')} "
                        f"（scope={package.get('functional_scope') or '-'}；"
                        f"deliverables={len(package.get('deliverables') or [])}；"
                        f"turns={len(package.get('turns') or [])}）"
                    )
                lines.append("")
            lines.append(f"**最终答复**（{turn.get('response_state') or '-'}）：")
            lines.append("")
            lines.append("> " + (str(turn.get("content") or "").replace("\n", "\n> ")))
            lines.append("")
            if turn.get("error"):
                lines.append(f"**异常**：{turn['error']}")
                lines.append("")
        failures = [check for check in item["checks"] if not check["passed"] and check["severity"] == "hard"]
        warnings = [check for check in item["checks"] if not check["passed"] and check["severity"] == "soft"]
        if failures:
            lines.append("**失败项**：")
            for check in failures:
                lines.append(f"- {check['name']}：{check['detail']}")
            lines.append("")
        if warnings:
            lines.append("**偏差提示**：")
            for check in warnings:
                lines.append(f"- {check['name']}：{check['detail']}")
            lines.append("")
        lines.append(f"耗时 {item.get('elapsed')} 秒。")
        lines.append("")

    lines.append("## 怎么用")
    lines.append("")
    lines.append("```bash")
    lines.append("python server/scripts/scheduler_eval/run.py                 # 19 个默认场景")
    lines.append("python server/scripts/scheduler_eval/run.py --all           # 含扩展场景")
    lines.append("python server/scripts/scheduler_eval/run.py --scenario A2   # 单场景")
    lines.append("python server/scripts/scheduler_eval/run.py --repeat 3      # 每场景跑 3 次看稳定性")
    lines.append("python server/scripts/scheduler_eval/run.py --reset         # 重建隔离记忆库")
    lines.append("```")
    lines.append("")
    return "\n".join(lines)


def write(payload: Dict[str, Any], out_dir: Path, *, seeds: Dict[str, Any] | None = None) -> Path:
    path = Path(out_dir) / "report.md"
    path.write_text(render(payload, seeds=seeds), encoding="utf-8")
    return path
