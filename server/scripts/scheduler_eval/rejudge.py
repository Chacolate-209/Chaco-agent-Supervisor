#!/usr/bin/env python3
"""Re-judge a finished run from its traces — no model calls.

Useful when only the judging rules changed (an anchor was too literal, a new
check was added): the recorded decisions stay the same, so re-scoring is free.

    python server/scripts/scheduler_eval/rejudge.py <run_dir> [--write-report]
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))


def _turn_from_trace(row: dict) -> SimpleNamespace:
    return SimpleNamespace(
        index=int(row.get("index") or 0),
        user_input=str(row.get("user_input") or ""),
        steps=list(row.get("steps") or []),
        content=str(row.get("content") or ""),
        response_state=str(row.get("response_state") or ""),
        stub_calls=list(row.get("stub_calls") or []),
        packages=list(row.get("packages") or []),
        elapsed=float(row.get("elapsed") or 0.0),
        error=str(row.get("error") or ""),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="按当前判定规则重算一次已完成跑批")
    parser.add_argument("run_dir", help="包含 trace/ 与 results.json 的目录")
    parser.add_argument("--write-report", action="store_true", help="同时重写 report.md")
    args = parser.parse_args(argv)

    import judge
    import report
    import scenarios as scenario_defs

    run_dir = Path(args.run_dir).resolve()
    trace_dir = run_dir / "trace"
    if not trace_dir.is_dir():
        raise SystemExit(f"no trace dir: {trace_dir}")

    results = []
    for path in sorted(trace_dir.glob("*.json")):
        trace = json.loads(path.read_text(encoding="utf-8"))
        scenario_id = str(trace.get("scenario") or path.stem.split("-")[0])
        scenario = scenario_defs.by_id(scenario_id)
        turns = [_turn_from_trace(row) for row in trace.get("turns") or []]
        # A provider outage is not a scheduling decision: keep it out of scoring.
        infra_error = any(
            "LLM服务调用失败" in str(turn.content) or "APIConnectionError" in str(turn.content)
            for turn in turns
        )
        verdict = judge.evaluate(scenario, turns, elapsed=float(trace.get("elapsed") or 0.0))
        results.append(
            {
                "scenario": scenario.scenario_id,
                "attempt": int(trace.get("attempt") or 1),
                "title": scenario.title,
                "group": scenario.group,
                "rationale": scenario.rationale,
                "elapsed": verdict.elapsed,
                "passed": verdict.passed,
                "checks": [check.__dict__ for check in verdict.checks],
                "trail": verdict.trail,
                "turns": trace.get("turns") or [],
                "workspace": trace.get("workspace") or "",
                "infra_error": infra_error and not verdict.passed,
            }
        )

    results.sort(key=lambda item: (item["scenario"], item["attempt"]))
    import runner

    skipped = [item for item in results if item.get("infra_error")]
    if skipped:
        print(f"排除 {len(skipped)} 个环境失败用例：{[i['scenario'] for i in skipped]}")
    results = [item for item in results if not item.get("infra_error")]
    summary = runner.build_summary(results)
    payload = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "state_dir": str(run_dir.parent.parent),
        "rejudged_from": str(run_dir),
        "results": results,
        "summary": summary,
    }
    out = run_dir / "results_rejudged.json"
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"{summary['passed']}/{summary['total']} passed ({summary['pass_rate'] * 100:.0f}%)")
    for item in results:
        fails = [c["name"] for c in item["checks"] if not c["passed"] and c["severity"] == "hard"]
        print(f"  {'PASS' if item['passed'] else 'FAIL'} {item['scenario']:<3} {' > '.join(item['trail'])}")
        if fails:
            print(f"       失败：{fails}")

    if args.write_report:
        import seeds

        seed_info = {
            "persona": f"{seeds.PERSONA['name']}｜{seeds.PERSONA['role']}｜{seeds.PERSONA['stack']}",
            "constraints": len(seeds.CONSTRAINTS),
            "experience": len(seeds.EXPERIENCE),
            "project": len(seeds.PROJECT),
            "experience_titles": [item["predicate"] for item in seeds.EXPERIENCE],
        }
        path = report.write(payload, run_dir, seeds=seed_info)
        print(f"report: {path}")
    print(f"json: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
