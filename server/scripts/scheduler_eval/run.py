#!/usr/bin/env python3
"""Scheduler evaluation entry point.

Real supervisor model, real prompts/scout/memory/packages, stubbed executors.

    python server/scripts/scheduler_eval/run.py
    python server/scripts/scheduler_eval/run.py --all --repeat 2
    python server/scripts/scheduler_eval/run.py --scenario A2 --keep-prompts
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import env_setup  # noqa: E402  (must run before any server.app import)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Chaco 主管调度评测")
    parser.add_argument("--scenario", action="append", default=[], help="只跑指定场景，可重复")
    parser.add_argument("--all", action="store_true", help="包含默认关闭的扩展场景")
    parser.add_argument("--repeat", type=int, default=1, help="每个场景重复次数（看稳定性）")
    parser.add_argument("--reset", action="store_true", help="重建隔离数据目录并重新写入记忆种子")
    parser.add_argument("--no-seed", action="store_true", help="不重写记忆种子（沿用已有库）")
    parser.add_argument("--out", default="", help="报告输出目录")
    parser.add_argument("--quiet", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    state = env_setup.prepare(reset=args.reset)

    import report
    import runner
    import scenarios as scenario_defs
    import seeds

    # The embedding model is not downloadable in this environment; its retries
    # are noise for a scheduler evaluation (retrieval falls back to lexical).
    for noisy in (
        "server.app.core_tool.core.tinydb_util",
        "server.app.core_tool.core.source_eval",
        "server.app.core_tool.core.main_manager.resource_manager",
        "server.app.core_tool.project_memory.service",
    ):
        logging.getLogger(noisy).setLevel(logging.CRITICAL)

    if not args.no_seed:
        counts = seeds.seed(verbose=not args.quiet)
        seeds.write_scheduler_config()
    else:
        counts = {"facts": 0, "constraints": len(seeds.CONSTRAINTS),
                  "experience": len(seeds.EXPERIENCE), "project": len(seeds.PROJECT)}

    if args.scenario:
        selected = [scenario_defs.by_id(item) for item in args.scenario]
    elif args.all:
        selected = list(scenario_defs.SCENARIOS)
    else:
        selected = scenario_defs.default_scenarios()

    out_dir = Path(args.out).resolve() if args.out else (
        Path(state) / "runs" / time.strftime("%Y%m%d-%H%M%S")
    )
    print(f"[eval] state={state}")
    print(f"[eval] scenarios={[item.scenario_id for item in selected]} repeat={args.repeat}")
    print(f"[eval] out={out_dir}")

    outcome = runner.run_matrix(
        selected,
        state=state,
        repeat=max(1, args.repeat),
        out_dir=out_dir,
        verbose=not args.quiet,
    )
    seed_info = {
        "persona": f"{seeds.PERSONA['name']}｜{seeds.PERSONA['role']}｜{seeds.PERSONA['stack']}",
        "constraints": counts["constraints"],
        "experience": counts["experience"],
        "project": counts["project"],
        "experience_titles": [item["predicate"] for item in seeds.EXPERIENCE],
    }
    path = report.write(outcome["payload"], out_dir, seeds=seed_info)
    summary = outcome["payload"]["summary"]
    print(
        f"\n[eval] {summary['passed']}/{summary['total']} passed "
        f"({summary['pass_rate'] * 100:.0f}%), soft warnings {summary['soft_warnings']}, "
        f"{summary['total_seconds']}s"
    )
    print(f"[eval] report: {path}")
    return 0 if summary["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
