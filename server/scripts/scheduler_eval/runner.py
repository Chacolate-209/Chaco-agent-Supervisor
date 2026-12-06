"""Drive the scenario matrix: one isolated conversation per case."""

from __future__ import annotations

import json
import shutil
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List, Optional

import judge
import scenarios as scenario_defs
import stubs
from harness import ScenarioSession
from env_setup import state_paths


def _clean_scenario_state(state: Path, scenario_id: str) -> None:
    data = state_paths(state)["data"]
    workspace = state_paths(state)["workspaces"] / scenario_id
    shutil.rmtree(workspace, ignore_errors=True)
    shutil.rmtree(data / "conversations" / f"eval-{scenario_id}", ignore_errors=True)


def _serialize_turns(turns: List[Any], *, prompt_limit: int = 24000) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for turn in turns:
        rows.append(
            {
                "index": turn.index,
                "user_input": turn.user_input,
                "elapsed": turn.elapsed,
                "response_state": turn.response_state,
                "content": turn.content,
                "steps": [
                    {
                        "tool": step.get("tool"),
                        "operation": step.get("operation"),
                        "success": step.get("success"),
                        "think": step.get("think"),
                        "query": str(step.get("query") or "")[:400],
                        "outcome": str(step.get("outcome") or "")[:1200],
                        "package_id": step.get("package_id"),
                    }
                    for step in turn.steps
                ],
                "stub_calls": turn.stub_calls,
                "packages": turn.packages,
                "prompts": [prompt[:prompt_limit] for prompt in turn.prompts],
                "error": turn.error,
            }
        )
    return rows


def run_one(
    scenario: scenario_defs.Scenario,
    *,
    state: Path,
    attempt: int = 1,
) -> Dict[str, Any]:
    _clean_scenario_state(state, scenario.scenario_id)
    stub_state = stubs.StubState()
    for status in scenario.audit_statuses:
        stub_state.audit_statuses.append(status)

    session = ScenarioSession(scenario_id=scenario.scenario_id, state=state)
    if scenario.materials:
        session.materials(scenario.materials)
    else:
        session.materials({})
    for relative, content in (scenario.workspace_files or {}).items():
        target = session.workspace / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    started = time.time()
    pending_answers = list(scenario.user_answers)
    queue = list(scenario.user_turns)
    with stubs.patch_set(stub_state):
        while queue:
            text = queue.pop(0)
            record = session.run_turn(text, index=len(session.turns) + 1, stub_state=stub_state)
            if record.response_state == "needs_user_input" and pending_answers:
                queue.append(pending_answers.pop(0))

    verdict = judge.evaluate(scenario, session.turns, elapsed=time.time() - started)
    return {
        "scenario": scenario.scenario_id,
        "attempt": attempt,
        "title": scenario.title,
        "group": scenario.group,
        "rationale": scenario.rationale,
        "elapsed": verdict.elapsed,
        "passed": verdict.passed,
        "checks": [asdict(check) for check in verdict.checks],
        "trail": verdict.trail,
        "turns": _serialize_turns(session.turns),
        "workspace": str(session.workspace),
    }


def run_matrix(
    scenario_list: List[scenario_defs.Scenario],
    *,
    state: Path,
    repeat: int = 1,
    out_dir: Optional[Path] = None,
    verbose: bool = True,
) -> Dict[str, Any]:
    out_dir = out_dir or (Path(state) / "runs" / time.strftime("%Y%m%d-%H%M%S"))
    trace_dir = out_dir / "trace"
    trace_dir.mkdir(parents=True, exist_ok=True)

    results: List[Dict[str, Any]] = []
    total_cases = len(scenario_list) * repeat
    progress_path = out_dir / "progress.json"

    def write_progress(done: Dict[str, Any] | None, status: str, current: str) -> None:
        """A run takes minutes and may be piped; keep progress readable on disk."""
        payload_progress = {
            "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "status": status,
            "current": current,
            "done": len(results),
            "total": total_cases,
            "last": done or {},
        }
        try:
            progress_path.write_text(
                json.dumps(payload_progress, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except Exception:
            pass

    for scenario in scenario_list:
        for attempt in range(1, repeat + 1):
            current = f"{scenario.scenario_id}-{attempt}"
            write_progress(None, "running", current)
            if verbose:
                print(f"[case] {scenario.scenario_id} {scenario.title} (attempt {attempt}) ...", flush=True)
            result = run_one(scenario, state=state, attempt=attempt)
            results.append(result)
            trace_path = trace_dir / f"{scenario.scenario_id}-{attempt}.json"
            trace_path.write_text(
                json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            if verbose:
                state_text = "PASS" if result["passed"] else "FAIL"
                failures = [item["name"] for item in result["checks"] if not item["passed"] and item["severity"] == "hard"]
                warnings = [item["name"] for item in result["checks"] if not item["passed"] and item["severity"] == "soft"]
                line = f"  -> {state_text} {result['elapsed']}s  trail={' > '.join(result['trail'])}"
                if failures:
                    line += f"\n     失败：{'；'.join(failures)}"
                if warnings:
                    line += f"\n     偏差：{'；'.join(warnings)}"
                print(line, flush=True)
            write_progress(
                {
                    "scenario": result["scenario"],
                    "attempt": attempt,
                    "passed": result["passed"],
                    "trail": result["trail"],
                },
                "running",
                current,
            )

    summary = build_summary(results)
    payload = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "state_dir": str(state),
        "results": results,
        "summary": summary,
    }
    (out_dir / "results.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    write_progress(None, "finished", "")
    return {"out_dir": out_dir, "payload": payload}


def build_summary(results: List[Dict[str, Any]]) -> Dict[str, Any]:
    total = len(results)
    passed = sum(1 for item in results if item["passed"])
    groups: Dict[str, Dict[str, int]] = {}
    for item in results:
        bucket = groups.setdefault(item["group"], {"total": 0, "passed": 0})
        bucket["total"] += 1
        bucket["passed"] += 1 if item["passed"] else 0
    soft = sum(
        1
        for item in results
        for check in item["checks"]
        if not check["passed"] and check["severity"] == "soft"
    )
    return {
        "total": total,
        "passed": passed,
        "failed": total - passed,
        "pass_rate": round(passed / total, 3) if total else 0.0,
        "soft_warnings": soft,
        "groups": groups,
        "total_seconds": round(sum(float(item["elapsed"]) for item in results), 1),
    }
