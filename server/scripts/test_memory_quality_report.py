from __future__ import annotations

import argparse
import json
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.core.main_manager.daily_relation_extractor import DailyRelationExtractor
from server.app.core_tool.core.main_manager.session_entity_extractor import WorkingMemoryManager
from server.app.core_tool.core.tinydb_util import DatabaseManager
from server.app.core_tool.knowledge_agent.agent import KnowledgeAgent, MemoryQueryPlan


OUTPUT_ROOT = REPO_ROOT / "server" / "scripts" / "generated" / "memory_quality_report"
DEFAULT_CASES_FILE = REPO_ROOT / "server" / "scripts" / "memory_quality_cases.json"


def sample_candidates() -> List[Dict[str, Any]]:
    return [
        {
            "case_id": "stable_preference",
            "input": {
                "type": "preference",
                "subject": "用户",
                "predicate": "文档偏好",
                "value": "只保留核心内容",
                "text": "用户偏好文档只保留核心内容",
                "evidence_text": "我希望每个文档只保留核心内容",
                "evidence_level": "confirmed",
            },
        },
        {
            "case_id": "hard_constraint",
            "input": {
                "type": "fact",
                "subject": "用户",
                "predicate": "开发约束",
                "value": "模块按功能拆分，UI 单独成部分",
                "text": "用户要求模块按功能拆分，如有可视化 UI 则单独作为一个部分",
                "memory_role": "constraint",
                "stability": "stable",
                "evidence_text": "模块主要依照设计的功能拆分，如有可视化UI界面，单独作为一个部分",
                "evidence_level": "confirmed",
            },
        },
        {
            "case_id": "active_plan",
            "input": {
                "type": "plan",
                "subject": "用户",
                "predicate": "后续计划",
                "value": "补真实对话样例和质量报告",
                "text": "后续需要补真实对话样例和记忆质量报告",
                "evidence_text": "下一步比较适合做真实对话样例和一个记忆质量报告",
                "evidence_level": "stated",
            },
        },
        {
            "case_id": "resource_context",
            "input": {
                "type": "fact",
                "subject": "项目资料",
                "predicate": "资料位置",
                "value": "开发规范 skills 位于 data/skills/development-standards",
                "text": "开发规范 skills 兜底副本位于 data/skills/development-standards",
                "memory_role": "resource",
                "stability": "stable",
                "evidence_text": "把这个skills规范放大我们的data文件夹下，并把位置也提示在prompt内",
                "evidence_level": "stated",
            },
        },
        {
            "case_id": "low_value_request",
            "input": {
                "type": "fact",
                "subject": "用户",
                "predicate": "请求",
                "value": "帮我看一下",
                "text": "用户请求帮助处理当前内容",
            },
        },
        {
            "case_id": "weak_inference",
            "input": {
                "type": "fact",
                "subject": "用户",
                "predicate": "可能偏好",
                "value": "可能更喜欢极简界面",
                "text": "用户可能更喜欢极简界面",
                "memory_role": "preference",
                "stability": "stable",
                "evidence_text": "从多次 UI 修改意见间接推断",
                "evidence_level": "weak",
            },
        },
    ]


def default_case_payload() -> Dict[str, Any]:
    return {
        "version": 1,
        "conversation_id": "quality-report-demo",
        "cases": sample_candidates(),
        "queries": [
            {"query": "文档 核心内容 偏好"},
            {"query": "模块 功能拆分 UI"},
            {"query": "skills data 文件夹"},
            {"query": "用户请求帮助", "expect_result_count": 0},
        ],
    }


def load_case_payload(path: Path | None) -> Dict[str, Any]:
    if path and path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            cases = data.get("cases")
            queries = data.get("queries")
            if isinstance(cases, list) and isinstance(queries, list):
                return data
    return default_case_payload()


def normalize_working_items(case_payload: Dict[str, Any]) -> Dict[str, Any]:
    manager = WorkingMemoryManager()
    now = datetime.now().isoformat()
    conversation_id = str(case_payload.get("conversation_id") or "quality-report-demo")
    accepted: List[Dict[str, Any]] = []
    rejected: List[Dict[str, Any]] = []
    for candidate in case_payload.get("cases") or []:
        normalized = manager._normalize_item(
            candidate["input"],
            conversation_id=conversation_id,
            date_str=now[:10],
            updated_at=now,
        )
        if normalized:
            accepted.append(
                {
                    "case_id": candidate["case_id"],
                    "item": normalized,
                }
            )
        else:
            rejected.append(candidate)
    return {
        "accepted": accepted,
        "rejected": rejected,
    }


def run_dialogue_extraction(case_payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    manager = WorkingMemoryManager()
    extracted_reports: List[Dict[str, Any]] = []
    for case in case_payload.get("dialogue_cases") or []:
        messages = [
            {
                "role": str(item.get("role") or "user"),
                "text": str(item.get("text") or ""),
            }
            for item in (case.get("messages") or [])
            if str(item.get("text") or "").strip()
        ]
        if not messages:
            continue
        try:
            extracted = manager._extract_items(
                messages,
                str(case.get("case_id") or "dialogue-quality-case"),
            )
            error = ""
        except Exception as exc:
            extracted = []
            error = str(exc)
        extracted_reports.append(
            {
                "case_id": case.get("case_id") or "",
                "expected_hint": case.get("expected_hint") or "",
                "messages": messages,
                "extracted": extracted,
                "error": error,
            }
        )
    return extracted_reports


def promote_semantic_facts(working_items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    extractor = DailyRelationExtractor()
    return extractor._fallback_facts([entry["item"] for entry in working_items])


def seed_temp_db(facts: List[Dict[str, Any]]) -> tuple[DatabaseManager, Path]:
    temp_db_name = f"test_memory_quality_report_{uuid.uuid4().hex}.json"
    temp_db = DatabaseManager(db_file=temp_db_name, vector_sync_enabled=False)
    for fact in facts:
        temp_db.upsert_semantic_fact(fact)
    return temp_db, Path(temp_db.db_file)


def run_queries(temp_db: DatabaseManager, queries: List[str]) -> List[Dict[str, Any]]:
    agent = KnowledgeAgent()
    query_reports: List[Dict[str, Any]] = []
    for query in queries:
        rows = temp_db.query_semantic_facts(query, top_k=8)
        retrieved = [
            {
                "source_layer": "semantic",
                "item_type": row.get("fact_type") or "fact",
                "text": row.get("text") or "",
                "structured_data": row,
                "score": row.get("score") or 0.0,
            }
            for row in rows
        ]
        filtered = agent._filter_low_quality_results(retrieved)
        packet = agent._build_memory_packet(
            filtered,
            plan=MemoryQueryPlan(intent="general_chat"),
        )
        query_reports.append(
            {
                "query": query,
                "raw_results": rows,
                "filtered_results": filtered,
                "filtered_out": max(0, len(retrieved) - len(filtered)),
                "memory_packet": packet,
            }
        )
    return query_reports


def build_quality_summary(
    working: Dict[str, Any],
    semantic_facts: List[Dict[str, Any]],
    query_reports: List[Dict[str, Any]],
    expectation_results: List[Dict[str, Any]],
    dialogue_extraction: List[Dict[str, Any]],
) -> Dict[str, Any]:
    facts_missing_evidence = [
        fact
        for fact in semantic_facts
        if not str(fact.get("evidence_text") or "").strip()
    ]
    weak_facts = [
        fact
        for fact in semantic_facts
        if str(fact.get("evidence_level") or "").strip().lower() in {"weak", "inferred"}
    ]
    packet_section_counts: Dict[str, int] = {}
    for report in query_reports:
        packet = report.get("memory_packet") or {}
        for section, values in packet.items():
            if isinstance(values, list) and values:
                packet_section_counts[section] = packet_section_counts.get(section, 0) + len(values)

    return {
        "working_accepted": len(working["accepted"]),
        "working_rejected": len(working["rejected"]),
        "semantic_facts": len(semantic_facts),
        "facts_missing_evidence": len(facts_missing_evidence),
        "weak_or_inferred_facts": len(weak_facts),
        "query_count": len(query_reports),
        "query_filtered_out": sum(int(report.get("filtered_out") or 0) for report in query_reports),
        "packet_section_counts": packet_section_counts,
        "expectations_total": len(expectation_results),
        "expectations_failed": sum(1 for item in expectation_results if not item.get("passed")),
        "dialogue_cases": len(dialogue_extraction),
        "dialogue_extraction_errors": sum(1 for item in dialogue_extraction if item.get("error")),
    }


def text_contains_any(text: str, needles: List[str]) -> bool:
    return any(str(needle or "").strip() and str(needle) in text for needle in needles)


def evaluate_expectations(
    case_payload: Dict[str, Any],
    working: Dict[str, Any],
    semantic_facts: List[Dict[str, Any]],
    query_reports: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    results: List[Dict[str, Any]] = []
    accepted_ids = {entry.get("case_id") for entry in working.get("accepted") or []}
    rejected_ids = {entry.get("case_id") for entry in working.get("rejected") or []}
    semantic_text = "\n".join(str(fact.get("text") or "") for fact in semantic_facts)
    packet_text_by_query = {
        str(report.get("query") or ""): json.dumps(
            report.get("memory_packet") or {},
            ensure_ascii=False,
            default=str,
        )
        for report in query_reports
    }
    filtered_text_by_query = {
        str(report.get("query") or ""): "\n".join(
            str(item.get("text") or "")
            for item in report.get("filtered_results") or []
            if isinstance(item, dict)
        )
        for report in query_reports
    }

    for case in case_payload.get("cases") or []:
        case_id = str(case.get("case_id") or "")
        expect = case.get("expect") if isinstance(case.get("expect"), dict) else {}
        if not expect:
            continue
        checks: List[Dict[str, Any]] = []
        working_expect = str(expect.get("working") or "").strip()
        if working_expect:
            passed = (
                (working_expect == "accepted" and case_id in accepted_ids)
                or (working_expect == "rejected" and case_id in rejected_ids)
            )
            checks.append({"name": "working", "passed": passed, "expected": working_expect})
        semantic_expect = str(expect.get("semantic") or "").strip()
        if semantic_expect:
            input_text = str((case.get("input") or {}).get("text") or "")
            promoted = bool(input_text and input_text in semantic_text)
            passed = (
                (semantic_expect == "promoted" and promoted)
                or (semantic_expect == "not_promoted" and not promoted)
            )
            checks.append({"name": "semantic", "passed": passed, "expected": semantic_expect})
        sections = [str(item) for item in (expect.get("sections") or []) if str(item).strip()]
        if sections:
            input_text = str((case.get("input") or {}).get("text") or "")
            section_pass = True
            for section in sections:
                section_text = "\n".join(
                    packet_text
                    for packet_text in packet_text_by_query.values()
                    if section in packet_text
                )
                if input_text and input_text not in section_text:
                    section_pass = False
            checks.append({"name": "sections", "passed": section_pass, "expected": sections})
        evidence_level = str(expect.get("evidence_level") or "").strip()
        if evidence_level:
            matched = [
                fact
                for fact in semantic_facts
                if str((case.get("input") or {}).get("text") or "") == str(fact.get("text") or "")
            ]
            passed = bool(matched and matched[0].get("evidence_level") == evidence_level)
            checks.append({"name": "evidence_level", "passed": passed, "expected": evidence_level})
        if checks:
            results.append(
                {
                    "kind": "case",
                    "id": case_id,
                    "passed": all(item.get("passed") for item in checks),
                    "checks": checks,
                }
            )

    for query_case in case_payload.get("queries") or []:
        query = str(query_case.get("query") or "")
        if not query:
            continue
        report = next((item for item in query_reports if item.get("query") == query), None)
        if not report:
            results.append({"kind": "query", "id": query, "passed": False, "checks": [{"name": "exists", "passed": False}]})
            continue
        checks: List[Dict[str, Any]] = []
        filtered_text = filtered_text_by_query.get(query, "")
        expect_contains = [str(item) for item in (query_case.get("expect_contains") or []) if str(item).strip()]
        if expect_contains:
            passed = all(text_contains_any(filtered_text, [needle]) for needle in expect_contains)
            checks.append({"name": "expect_contains", "passed": passed, "expected": expect_contains})
        expect_not_contains = [str(item) for item in (query_case.get("expect_not_contains") or []) if str(item).strip()]
        if expect_not_contains:
            passed = not text_contains_any(filtered_text, expect_not_contains)
            checks.append({"name": "expect_not_contains", "passed": passed, "expected": expect_not_contains})
        if "expect_result_count" in query_case:
            expected_count = int(query_case.get("expect_result_count") or 0)
            actual_count = len(report.get("filtered_results") or [])
            checks.append(
                {
                    "name": "expect_result_count",
                    "passed": actual_count == expected_count,
                    "expected": expected_count,
                    "actual": actual_count,
                }
            )
        if checks:
            results.append(
                {
                    "kind": "query",
                    "id": query,
                    "passed": all(item.get("passed") for item in checks),
                    "checks": checks,
                }
            )
    return results


def render_fact_line(fact: Dict[str, Any]) -> str:
    evidence = str(fact.get("evidence_text") or "").strip()
    evidence_level = str(fact.get("evidence_level") or "").strip() or "-"
    source_type = str(fact.get("source_type") or "").strip() or "-"
    return (
        f"- {fact.get('text') or fact.get('value') or ''} "
        f"`role={fact.get('memory_role') or '-'}` "
        f"`evidence={evidence_level}` "
        f"`source={source_type}`"
        + (f"\n  证据：{evidence}" if evidence else "")
    )


def render_markdown(payload: Dict[str, Any]) -> str:
    lines: List[str] = [
        "# Memory Quality Report",
        "",
        "## Summary",
        "",
    ]
    summary = payload["summary"]
    for key, value in summary.items():
        lines.append(f"- {key}: {value}")

    lines.extend(["", "## Working Memory", ""])
    lines.append("### Accepted")
    for entry in payload["working"]["accepted"]:
        lines.append(render_fact_line(entry["item"]))
    lines.append("")
    lines.append("### Rejected")
    for entry in payload["working"]["rejected"]:
        raw = entry["input"]
        lines.append(f"- {entry['case_id']}: {raw.get('text') or raw.get('value') or ''}")

    lines.extend(["", "## Semantic Facts", ""])
    for fact in payload["semantic_facts"]:
        lines.append(render_fact_line(fact))

    lines.extend(["", "## Query Reports", ""])
    for report in payload["queries"]:
        lines.append(f"### {report['query']}")
        lines.append(f"- raw_results: {len(report['raw_results'])}")
        lines.append(f"- filtered_results: {len(report['filtered_results'])}")
        lines.append(f"- filtered_out: {report['filtered_out']}")
        packet = report["memory_packet"]
        for section, values in packet.items():
            if isinstance(values, list) and values:
                lines.append(f"- {section}: {'；'.join(str(item) for item in values[:3])}")
        lines.append("")
    lines.extend(["", "## Expectations", ""])
    for result in payload.get("expectations") or []:
        status = "PASS" if result.get("passed") else "FAIL"
        lines.append(f"- {status} {result.get('kind')} `{result.get('id')}`")
        for check in result.get("checks") or []:
            check_status = "PASS" if check.get("passed") else "FAIL"
            lines.append(f"  - {check_status} {check.get('name')}: expected={check.get('expected')}")
    lines.extend(["", "## Dialogue Extraction", ""])
    dialogue_reports = payload.get("dialogue_extraction") or []
    if not dialogue_reports:
        lines.append("- not run")
    for report in dialogue_reports:
        lines.append(f"### {report.get('case_id')}")
        if report.get("expected_hint"):
            lines.append(f"- expected_hint: {report.get('expected_hint')}")
        if report.get("error"):
            lines.append(f"- error: {report.get('error')}")
        lines.append(f"- extracted_count: {len(report.get('extracted') or [])}")
        for item in report.get("extracted") or []:
            lines.append(render_fact_line(item))
    return "\n".join(lines).strip() + "\n"


def write_report(output_dir: Path, payload: Dict[str, Any]) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "report.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    (output_dir / "report.md").write_text(render_markdown(payload), encoding="utf-8")


def run_report(output_dir: Path, cases_file: Path | None, *, include_dialogue_extraction: bool = False) -> Dict[str, Any]:
    case_payload = load_case_payload(cases_file)
    working = normalize_working_items(case_payload)
    dialogue_extraction = run_dialogue_extraction(case_payload) if include_dialogue_extraction else []
    semantic_facts = promote_semantic_facts(working["accepted"])
    temp_db, db_path = seed_temp_db(semantic_facts)
    try:
        queries = [str(item.get("query") or "") for item in case_payload.get("queries") or [] if str(item.get("query") or "").strip()]
        query_reports = run_queries(temp_db, queries)
        expectation_results = evaluate_expectations(case_payload, working, semantic_facts, query_reports)
        payload = {
            "cases_file": str(cases_file or ""),
            "summary": build_quality_summary(
                working,
                semantic_facts,
                query_reports,
                expectation_results,
                dialogue_extraction,
            ),
            "working": working,
            "semantic_facts": semantic_facts,
            "queries": query_reports,
            "expectations": expectation_results,
            "dialogue_extraction": dialogue_extraction,
        }
        write_report(output_dir, payload)
        return payload
    finally:
        try:
            temp_db.db.close()
        except Exception:
            pass
        if db_path.exists():
            db_path.unlink()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate a synthetic memory quality report without reading real memory data."
    )
    parser.add_argument("--output-dir", type=Path, default=OUTPUT_ROOT)
    parser.add_argument("--cases-file", type=Path, default=DEFAULT_CASES_FILE)
    parser.add_argument(
        "--include-dialogue-extraction",
        action="store_true",
        help="Call the live working-memory extractor for dialogue_cases. This may invoke the local model.",
    )
    args = parser.parse_args()
    payload = run_report(
        args.output_dir,
        args.cases_file,
        include_dialogue_extraction=args.include_dialogue_extraction,
    )
    print(f"memory quality report written: {args.output_dir}")
    print(json.dumps(payload["summary"], ensure_ascii=False, indent=2))
    if payload["summary"].get("expectations_failed"):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
