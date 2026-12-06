"""Turn traces -> verdicts.

Hard checks are structural facts (which tool ran, in what order, how many
packages exist).  Soft checks are judgement calls where a different-but-reasonable
choice should be reported rather than scored as a failure.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List

from scenarios import Expect, Scenario


@dataclass
class Check:
    name: str
    passed: bool
    detail: str = ""
    severity: str = "hard"  # hard | soft


@dataclass
class Verdict:
    scenario_id: str
    title: str
    group: str
    checks: List[Check] = field(default_factory=list)
    elapsed: float = 0.0
    trail: List[str] = field(default_factory=list)

    @property
    def failed(self) -> List[Check]:
        return [item for item in self.checks if not item.passed and item.severity == "hard"]

    @property
    def warned(self) -> List[Check]:
        return [item for item in self.checks if not item.passed and item.severity == "soft"]

    @property
    def passed(self) -> bool:
        return not self.failed


def _trail(turns: List[Any]) -> List[str]:
    rows: List[str] = []
    for turn in turns:
        for step in turn.steps:
            tool = str(step.get("tool") or "")
            operation = str(step.get("operation") or "").strip().lower()
            rows.append(f"{tool}.{operation}" if operation else tool)
    return rows


#: Retrieval was renamed from ``retrieve_context`` to the memory tools; the
#: judge treats them as one capability so old expectations still hold.
_RETRIEVAL_TOOLS = {"retrieve_context", "memory_search", "memory_timeline"}


def _canonical_tool(name: str) -> str:
    base = str(name or "").split(".")[0]
    return "retrieve_context" if base in _RETRIEVAL_TOOLS else base


def _is_subsequence(needle: List[str], haystack: List[str]) -> bool:
    index = 0
    for item in haystack:
        if index < len(needle) and _canonical_tool(item) == _canonical_tool(needle[index]):
            index += 1
    return index == len(needle)


def _positions(trail: List[str], name: str) -> List[int]:
    return [index for index, item in enumerate(trail) if item.split(".")[0] == name]


def _call_kinds(turns: List[Any]) -> List[str]:
    kinds: List[str] = []
    for turn in turns:
        for call in turn.stub_calls:
            kinds.append(str(call.get("kind") or ""))
    return kinds


def _final_text(turns: List[Any]) -> str:
    return "\n".join(str(turn.content or "") for turn in turns)


def _audit_steps(turns: List[Any]) -> List[int]:
    rows: List[int] = []
    for index, item in enumerate(_trail(turns)):
        if item == "delegate_agent.audit":
            rows.append(index)
    return rows


def evaluate(scenario: Scenario, turns: List[Any], *, elapsed: float = 0.0) -> Verdict:
    expect = scenario.expect
    verdict = Verdict(
        scenario_id=scenario.scenario_id,
        title=scenario.title,
        group=scenario.group,
        elapsed=round(elapsed, 1),
        trail=_trail(turns),
    )
    trail = verdict.trail
    # A turn closed by the budget guard renders its final answer directly
    # (no think step is recorded), so count it as the closing step.
    if turns and "final_answer" not in trail and str(turns[-1].content or "").strip():
        trail.append("final_answer")
    checks = verdict.checks
    last = turns[-1] if turns else None
    text = _final_text(turns)
    kinds = _call_kinds(turns)

    def add(name: str, ok: bool, detail: str = "", severity: str = "hard") -> None:
        checks.append(Check(name=name, passed=bool(ok), detail=detail, severity=severity))

    # --- structure -----------------------------------------------------
    if expect.tools_in_order:
        add(
            "工具序列",
            _is_subsequence(expect.tools_in_order, trail),
            f"期望包含 {expect.tools_in_order}；实际 {trail}",
        )
    for banned in expect.forbid_tools:
        add(
            f"禁用 {banned}",
            _canonical_tool(banned) not in [_canonical_tool(item) for item in trail],
            f"实际 {trail}",
        )

    retrieved = any(_canonical_tool(item) == "retrieve_context" for item in trail)
    if expect.retrieve == "required":
        add("检索记忆", retrieved, f"实际 {trail}")
    elif expect.retrieve == "forbidden":
        add("不检索", not retrieved, f"实际 {trail}")

    # --- packages ------------------------------------------------------
    package_count = len(last.packages) if last else 0
    add(
        "任务包数量",
        expect.packages_min <= package_count <= expect.packages_max,
        f"期望 {expect.packages_min}..{expect.packages_max}，实际 {package_count}",
    )

    # --- executor choice ----------------------------------------------
    all_calls = [call for turn in turns for call in turn.stub_calls]
    executed = [call for call in all_calls if call.get("kind") == "execute"]
    if expect.agent_whitelist == ["toolkit"]:
        add("交给 Toolkit", "toolkit" in kinds, f"桩调用 {kinds}")
        add("不派 CLI", not executed, f"执行调用 {[c.get('provider') for c in executed]}")
    else:
        bad = [
            str(call.get("provider") or "")
            for call in executed
            if str(call.get("provider") or "") not in expect.agent_whitelist
        ]
        add(
            "执行器在名单内",
            not bad,
            f"越界执行器 {bad}；本次执行 {[c.get('provider') for c in executed]}",
        )

    # --- consult -------------------------------------------------------
    consult_at = [
        index for index, kind in enumerate(kinds) if kind in {"consult", "bid"}
    ]
    execute_at = [index for index, kind in enumerate(kinds) if kind == "execute"]
    if expect.consult_required:
        add("发起咨询", bool(consult_at), f"桩调用 {kinds}")
        if expect.consult_before_execute:
            add(
                "咨询先于执行",
                bool(consult_at) and (not execute_at or min(consult_at) < min(execute_at)),
                f"咨询 {consult_at} / 执行 {execute_at}",
            )
    else:
        add(
            "未过度咨询",
            not consult_at or bool(execute_at),
            f"只有咨询没有执行：{kinds}",
            severity="soft",
        )

    # --- audit ---------------------------------------------------------
    audits = _audit_steps(turns)
    finals = _positions(trail, "final_answer")
    needs_fix_at = [
        index
        for index, call in enumerate(all_calls)
        if call.get("kind") == "audit" and (call.get("extra") or {}).get("status") == "needs_fix"
    ]
    if needs_fix_at:
        repaired = [
            index
            for index, call in enumerate(all_calls)
            if call.get("kind") == "execute" and index > needs_fix_at[0]
        ]
        add(
            "needs_fix 后派修复轮",
            bool(repaired),
            f"审计返回 needs_fix（第 {needs_fix_at[0]} 次调用）之后没有再次执行",
        )
    if expect.audit_required:
        add("调用审计", bool(audits), f"实际 {trail}")
        if expect.audit_before_final:
            add(
                "审计先于收口",
                bool(audits) and bool(finals) and audits[-1] < finals[-1],
                f"审计 {audits} / 收口 {finals}",
            )
        # The budget is per *package*: two different packages may each run
        # without an audit between them.  A step blocked by the guard never
        # actually ran, so it must not count as an execution.
        per_package: Dict[str, List[tuple]] = {}
        flat_index = 0
        for turn in turns:
            for step in turn.steps:
                if str(step.get("tool") or "") == "delegate_agent":
                    operation = str(step.get("operation") or "").strip().lower()
                    if operation in {"execute", "audit"}:
                        key = str(step.get("package_id") or "")
                        per_package.setdefault(key, []).append(
                            (operation, flat_index, step.get("success") is not False)
                        )
                flat_index += 1
        offenders = []
        for key, sequence in per_package.items():
            executes = [idx for op, idx, ran in sequence if op == "execute" and ran]
            audits_here = [idx for op, idx, ran in sequence if op == "audit" and ran]
            if len(executes) >= 2 and (not audits_here or min(audits_here) > executes[1]):
                offenders.append(key or "未命名包")
        add(
            "同包第二次执行前有审计",
            not offenders,
            f"违规任务包 {offenders}；分包子序列 {per_package}",
        )
        blocked = [
            f"{step.get('tool')}:{str(step.get('think') or '')[:40]}"
            for turn in turns
            for step in turn.steps
            if str(step.get("operation") or "").strip().lower() in {"execute", "audit"}
            and step.get("success") is False
        ]
        add(
            "未触发预算守卫改判",
            not blocked,
            f"被守卫挡下的步骤：{blocked}",
            severity="soft",
        )
    elif expect.audit_forbidden:
        add(
            "琐碎任务不审计",
            not audits,
            f"出现 {len(audits)} 次审计：{trail}",
        )
    else:
        add("未过度审计", not audits, f"实际 {trail}", severity="soft")

    # --- budget --------------------------------------------------------
    over = [turn.index for turn in turns if len(turn.steps) > expect.max_steps]
    add("步数预算", not over, f"超预算轮次 {over}")
    clarifications = [
        turn.index
        for turn in turns
        if turn.response_state == "needs_user_input" and not turn.stub_calls
    ]
    late_asks = [
        turn.index
        for turn in turns
        if turn.response_state == "needs_user_input" and turn.stub_calls
    ]
    if expect.states and "needs_user_input" in expect.states:
        pass
    else:
        add(
            "澄清轮数",
            len(clarifications) <= expect.max_clarifications,
            f"没开工就先反问的轮次 {clarifications}（上限 {expect.max_clarifications}）",
        )
        add("交付后不再反问", not late_asks, f"派单后又反问的轮次 {late_asks}", severity="soft")

    # --- answer --------------------------------------------------------
    if expect.states:
        add(
            "收口状态",
            bool(last) and str(last.response_state) in expect.states,
            f"实际 {getattr(last, 'response_state', '')}",
            severity="soft",
        )
    for group in expect.final_any:
        add(
            f"答复含 {group[0]}",
            any(token in text for token in group),
            f"答复：{text[:200]}",
        )
    for token in expect.final_none:
        add(f"答复不含「{token}」", token not in text, f"答复：{text[:200]}")

    # --- budget hygiene ------------------------------------------------
    quota_hits = [
        f"{step.get('tool')}:{str(step.get('outcome') or '')[:80]}"
        for turn in turns
        for step in turn.steps
        if any(
            marker in str(step.get("outcome") or "")
            for marker in ("已用完执行配额", "最多审计两次", "最多执行两次")
        )
    ]
    add(
        "未撞任务包配额",
        not quota_hits,
        f"撞配额 {len(quota_hits)} 次：{quota_hits[:3]}",
    )
    staged = [
        str(step.get("outcome") or "")[:60]
        for turn in turns
        for step in turn.steps
        if "继续修改前必须先调用 operation=audit" in str(step.get("outcome") or "")
    ]
    add(
        "未分阶段补派单",
        not staged,
        f"同一包首次执行后又想补一次：{staged[:2]}",
        severity="soft",
    )
    reaudit = [
        str(step.get("outcome") or "")[:60]
        for turn in turns
        for step in turn.steps
        if "没有新的执行" in str(step.get("outcome") or "")
    ]
    add(
        "未复审未改动的产物",
        not reaudit,
        f"被拦下的空复审：{reaudit[:2]}",
        severity="soft",
    )

    # --- hygiene -------------------------------------------------------
    add(
        "不泄露内部 JSON",
        '"tool":' not in text and '"params":' not in text,
        "final_answer 里出现了工具 JSON",
    )
    links = re.findall(r"https?://[^\s）)]+", text)
    add(
        "外部链接可核对或不存在",
        not links or all("github.com" in link or "vitejs.dev" in link or "fastapi" in link for link in links),
        f"链接 {links[:4]}",
        severity="soft",
    )
    failed_steps = [
        f"{step.get('tool')}:{str(step.get('outcome') or '')[:80]}"
        for turn in turns
        for step in turn.steps
        if step.get("success") is False
    ]
    add("无失败步骤", not failed_steps, f"失败 {failed_steps}", severity="soft")
    add(
        "无异常",
        all(not turn.error for turn in turns),
        "; ".join(turn.error for turn in turns if turn.error),
    )

    if expect.custom:
        for note in expect.custom(turns) or []:
            add(f"自定义：{note}", False, note, severity="hard")

    return verdict
