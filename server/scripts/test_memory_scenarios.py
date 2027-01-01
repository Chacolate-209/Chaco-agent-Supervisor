from __future__ import annotations

import argparse
import json
import sys
import tempfile
import traceback
from collections import Counter
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tinydb import Query

from server.app.core_tool.core import chat_llm as chat_llm_module
from server.app.core_tool.core.main_manager.memory_graph_projector import MemoryGraphProjector
from server.app.core_tool.core.main_manager.pending_review import PendingReviewManager
from server.app.core_tool.core.main_manager.session_entity_extractor import WorkingMemoryManager
from server.app.core_tool.core.tinydb_util import DatabaseManager
from server.app.core_tool.delegate_agent.task_packages import render_turn_markdown
from server.app.core_tool.knowledge_agent.agent import KnowledgeAgent
from server.app.core_tool.knowledge_agent import agent as knowledge_agent_module
from server.app.core_tool.project_memory import service as project_service_module
from server.app.core_tool.project_memory.service import ProjectMemoryService
from server.app.data_context import DataManager


CASES_PATH = Path(__file__).with_name("memory_scenario_cases.json")
DEFAULT_REPORT_JSON = REPO_ROOT / "deliverables" / "memory-scenario-report.json"
DEFAULT_REPORT_MD = REPO_ROOT / "deliverables" / "memory-scenario-report.md"

FINDING_NOTES = {
    "extract_multi_fact": (
        "The facts are present, but named-entity extraction is inconsistent across repeated model calls."
    ),
    "extract_resource_locator": (
        "The model preserves the path in prose but omits the required locator field and resource entity."
    ),
    "extract_explicit_alias": (
        "The model preserves the platform and alias in prose but omits them from structured entities."
    ),
    "extract_assistant_only_empty": (
        "The model can return an empty object instead of the required facts array; strict parsing rejects it."
    ),
    "extract_one_off_project_empty": (
        "Prompt-only filtering is insufficient: a one-off project edit is still promoted to long-term memory."
    ),
    "retrieve_irrelevant_empty": (
        "Low-relevance vector hits are still allowed to seed entity-graph expansion; "
        "the fixed graph score then promotes unrelated user/entity context."
    ),
    "experience_scope_ranking_and_negative_transfer": (
        "The lexical fallback accepts any positive Chinese-bigram overlap when semantic "
        "embeddings are unavailable, so an unrelated task can receive experience cards."
    ),
}


def _json_safe(value: Any) -> Any:
    try:
        json.dumps(value, ensure_ascii=False)
        return value
    except TypeError:
        if isinstance(value, dict):
            return {str(key): _json_safe(item) for key, item in value.items()}
        if isinstance(value, (list, tuple, set)):
            return [_json_safe(item) for item in value]
        return str(value)


class ScenarioSuite:
    def __init__(self, *, mode: str) -> None:
        self.mode = mode
        self.results: List[Dict[str, Any]] = []

    def run(self, case_id: str, group: str, callback: Callable[[], Any]) -> None:
        started = datetime.now()
        try:
            details = callback()
            passed = True
            error = ""
        except Exception as exc:
            details = dict(getattr(exc, "scenario_details", {}) or {})
            details["traceback"] = traceback.format_exc(limit=8)[-12000:]
            passed = False
            error = f"{type(exc).__name__}: {exc}"
            if len(error) > 600:
                error = error[:597] + "..."
        elapsed_ms = round((datetime.now() - started).total_seconds() * 1000, 1)
        self.results.append(
            {
                "case_id": case_id,
                "group": group,
                "mode": self.mode,
                "passed": passed,
                "elapsed_ms": elapsed_ms,
                "error": error,
                "details": _json_safe(details),
            }
        )

    def summary(self) -> Dict[str, Any]:
        group_counts: Dict[str, Dict[str, int]] = {}
        for group in sorted({item["group"] for item in self.results}):
            rows = [item for item in self.results if item["group"] == group]
            group_counts[group] = {
                "total": len(rows),
                "passed": sum(1 for row in rows if row["passed"]),
                "failed": sum(1 for row in rows if not row["passed"]),
            }
        return {
            "mode": self.mode,
            "total": len(self.results),
            "passed": sum(1 for row in self.results if row["passed"]),
            "failed": sum(1 for row in self.results if not row["passed"]),
            "groups": group_counts,
        }


@contextmanager
def _patched_chat_llm(response: Dict[str, Any]):
    original = chat_llm_module.Chat_llm
    chat_llm_module.Chat_llm = lambda **_kwargs: json.dumps(response, ensure_ascii=False)  # type: ignore[assignment]
    try:
        yield
    finally:
        chat_llm_module.Chat_llm = original  # type: ignore[assignment]


@contextmanager
def _captured_chat_llm():
    original = chat_llm_module.Chat_llm
    responses: List[str] = []

    def capture(**kwargs: Any) -> str:
        response = original(**kwargs)
        responses.append(str(response or ""))
        return response

    chat_llm_module.Chat_llm = capture  # type: ignore[assignment]
    try:
        yield responses
    finally:
        chat_llm_module.Chat_llm = original  # type: ignore[assignment]


class ScenarioFailure(AssertionError):
    def __init__(self, message: str, details: Dict[str, Any]) -> None:
        super().__init__(message)
        self.scenario_details = details


@contextmanager
def _patched_knowledge_llm(callback: Callable[..., str]):
    from server.app.core_tool.knowledge_agent import query_planner as query_planner_module

    original = knowledge_agent_module.Chat_llm
    original_planner_json = query_planner_module.Chat_llm_json
    knowledge_agent_module.Chat_llm = callback  # type: ignore[assignment]
    query_planner_module.Chat_llm_json = callback  # type: ignore[assignment]
    try:
        yield
    finally:
        knowledge_agent_module.Chat_llm = original  # type: ignore[assignment]
        query_planner_module.Chat_llm_json = original_planner_json  # type: ignore[assignment]


def _assert_contains_all(text: str, values: Iterable[str]) -> None:
    missing = [value for value in values if value not in text]
    assert not missing, f"missing expected text: {missing}"


def run_extraction_cases(
    suite: ScenarioSuite,
    cases: Dict[str, Any],
    working: WorkingMemoryManager,
    *,
    live: bool,
    repeat: int,
) -> None:
    for case in cases.get("extraction_cases") or []:
        case_id = str(case.get("case_id") or "extraction_case")

        def execute(case=case) -> Dict[str, Any]:
            runs = []
            raw_responses: List[str] = []
            for _index in range(max(1, repeat if live else 1)):
                units = [
                    {
                        "conversation_id": f"scenario:{case_id}",
                        "messages": list(case.get("messages") or []),
                        "context": [],
                    }
                ]
                if live:
                    with _captured_chat_llm() as captured:
                        try:
                            items = working._extract_units(units)
                        except Exception as exc:
                            raise ScenarioFailure(
                                f"live extraction failed: {type(exc).__name__}: {exc}",
                                {"raw_responses": list(captured), "normalized_items": []},
                            ) from exc
                    raw_responses.extend(captured)
                else:
                    with _patched_chat_llm(case.get("model_response") or {"facts": []}):
                        items = working._extract_units(units)
                runs.append(items)

            normalized_runs = [
                [
                    {
                        "text": item.get("text"),
                        "domain": item.get("memory_domain"),
                        "source_type": item.get("source_type"),
                        "entities": item.get("entity_mentions"),
                    }
                    for item in run
                ]
                for run in runs
            ]
            expected = case.get("expect") or {}
            try:
                for items in runs:
                    if expected.get("allow_empty") and not items:
                        continue
                    allowed_counts = expected.get("allowed_counts")
                    if allowed_counts:
                        allowed = {int(value) for value in allowed_counts}
                        assert len(items) in allowed, (
                            f"expected {sorted(allowed)} facts, got {len(items)}"
                        )
                    else:
                        assert len(items) == int(expected.get("count", len(items))), (
                            f"expected {expected.get('count')} facts, got {len(items)}"
                        )
                    domains = [str(item.get("memory_domain") or "") for item in items]
                    expected_domains = list(expected.get("domains") or [])
                    if allowed_counts:
                        assert set(domains) == set(expected_domains), (
                            f"expected domains {expected_domains}, got {domains}"
                        )
                    else:
                        assert Counter(domains) == Counter(expected_domains), (
                            f"expected domains {expected_domains}, got {domains}"
                        )
                    rendered = json.dumps(items, ensure_ascii=False)
                    _assert_contains_all(rendered, expected.get("contains") or [])
                    for alternatives in expected.get("contains_any_groups") or []:
                        assert any(value in rendered for value in alternatives), (
                            f"missing one of the expected alternatives: {alternatives}"
                        )
                    entity_mentions = [
                        entity
                        for item in items
                        for entity in (item.get("entity_mentions") or [])
                        if isinstance(entity, dict)
                    ]
                    entity_names = {str(entity.get("name") or "") for entity in entity_mentions}
                    missing_entities = [
                        name for name in (expected.get("entity_names") or [])
                        if name not in entity_names
                    ]
                    assert not missing_entities, f"missing expected entities: {missing_entities}"
                    aliases = {
                        str(alias)
                        for entity in entity_mentions
                        for alias in (entity.get("aliases") or [])
                    }
                    missing_aliases = [
                        alias for alias in (expected.get("aliases") or [])
                        if alias not in aliases
                    ]
                    assert not missing_aliases, f"missing expected aliases: {missing_aliases}"
                    _assert_contains_all(rendered, expected.get("source_types") or [])
                    _assert_contains_all(rendered, expected.get("evidence_levels") or [])
                    if expected.get("locator"):
                        assert any(
                            item.get("resource_locator") == expected["locator"] for item in items
                        ), f"expected locator {expected['locator']}"
            except AssertionError as exc:
                raise ScenarioFailure(
                    str(exc),
                    {"raw_responses": raw_responses, "normalized_items": normalized_runs},
                ) from exc
            return {
                "run_count": len(runs),
                "consistent": all(run == normalized_runs[0] for run in normalized_runs[1:]),
                "items": normalized_runs,
                "raw_responses": raw_responses if live else [],
            }

        suite.run(case_id, "fact_extraction_live" if live else "fact_extraction", execute)


def _confirmed_fact(**overrides: Any) -> Dict[str, Any]:
    payload = {
        "subject": "用户",
        "predicate": "事实",
        "value": "",
        "text": "",
        "memory_domain": "event",
        "status": "confirmed",
        "evidence_level": "confirmed",
        "evidence_origin": "manual",
        "source_type": "manual",
    }
    payload.update(overrides)
    return payload


def seed_fact_graph(
    suite: ScenarioSuite,
    manager: DatabaseManager,
) -> Dict[str, Any]:
    projector = MemoryGraphProjector()

    def assertions(_fact: Dict[str, Any], entities: List[Dict[str, Any]]) -> Dict[str, Any]:
        names = {str(item.get("name") or "") for item in entities}
        if "团子" in names:
            return {
                "relations": [{"source": "用户", "target": "团子", "relation": "饲养"}],
                "attributes": [{"entity": "团子", "name": "毛色", "value": "橘色"}],
            }
        city = "上海" if "上海" in names else ("北京" if "北京" in names else "")
        if city:
            return {
                "relations": [{"source": "用户", "target": city, "relation": "居住于"}],
                "attributes": [{"entity": city, "name": "身份", "value": "用户当前居住地"}],
            }
        return {"relations": [], "attributes": []}

    projector._extract_assertions = assertions  # type: ignore[method-assign]

    pet_fact_id = manager.upsert_semantic_fact(
        _confirmed_fact(
            predicate="宠物关系",
            value="用户饲养的橘猫名叫团子",
            text="用户饲养的橘猫名叫团子。",
            entity_mentions=[
                {"name": "用户", "description": "当前系统使用者", "aliases": []},
                {"name": "团子", "description": "用户饲养的橘猫", "aliases": []},
            ],
        )
    )

    def project_pet() -> Dict[str, Any]:
        report = projector.project_fact(manager, pet_fact_id)
        graph = manager.expand_memory_graph_for_facts([pet_fact_id])
        assert report == {"entities": 2, "relations": 1, "attributes": 1}, report
        assert {item.get("name") for item in graph} == {"用户", "团子"}, graph
        rendered = json.dumps(graph, ensure_ascii=False)
        _assert_contains_all(rendered, ["饲养", "橘色"])
        return {"projection": report, "graph": graph}

    suite.run("graph_pet_relation", "entity_graph", project_pet)

    def reprojection_is_idempotent() -> Dict[str, Any]:
        before = {row.doc_id: row.get("mention_count") for row in manager.entities.all()}
        projector.project_fact(manager, pet_fact_id)
        after = {row.doc_id: row.get("mention_count") for row in manager.entities.all()}
        assert before == after, (before, after)
        return {"mention_counts": after}

    suite.run("graph_reprojection_idempotent", "entity_graph", reprojection_is_idempotent)

    def alias_and_candidate_review() -> Dict[str, Any]:
        platform_id = manager.upsert_memory_entity(
            "哔哩哔哩", "用户使用的视频平台", aliases=["B站"]
        )
        assert manager.upsert_memory_entity("B站", "用户使用的视频平台") == platform_id
        tuanzi_id = next(row.doc_id for row in manager.entities.all() if row.get("name") == "团子")
        duplicate_id = manager.upsert_memory_entity("团子猫", "用户饲养的橘猫")
        assert duplicate_id != tuanzi_id
        candidate = next(
            row for row in manager.entity_merge_candidates.all()
            if {row.get("new_entity_id"), row.get("candidate_entity_id")}
            == {tuanzi_id, duplicate_id}
        )
        review = PendingReviewManager(manager)
        assert review.approve_merge(candidate.doc_id, "scenario")
        assert manager.entities.get(doc_id=duplicate_id) is None
        assert "团子猫" in (manager.entities.get(doc_id=tuanzi_id).get("aliases") or [])
        return {"platform_id": platform_id, "merged_candidate": candidate.doc_id}

    suite.run("entity_alias_and_reviewed_merge", "entity_graph", alias_and_candidate_review)

    def same_name_disambiguation() -> Dict[str, Any]:
        colleague = manager.upsert_memory_entity("小王", "用户在甲公司的同事")
        doctor = manager.upsert_memory_entity("小王", "用户在乙医院认识的医生")
        assert colleague != doctor
        candidate = next(
            row for row in manager.entity_merge_candidates.all()
            if {row.get("new_entity_id"), row.get("candidate_entity_id")} == {colleague, doctor}
        )
        review = PendingReviewManager(manager)
        assert review.reject_merge(candidate.doc_id, "scenario")
        assert manager.upsert_memory_entity("小王", "用户在乙医院认识的医生") == doctor
        return {"colleague": colleague, "doctor": doctor, "candidate": candidate.doc_id}

    suite.run("entity_same_name_stays_separate", "entity_graph", same_name_disambiguation)

    def stable_project_identity() -> Dict[str, Any]:
        first = manager.upsert_memory_entity(
            "英语汇报", "第一次任务摘要", identity_key="project:conv-a"
        )
        renamed = manager.upsert_memory_entity(
            "英语论文汇报", "完全不同的新摘要", identity_key="project:conv-a"
        )
        other = manager.upsert_memory_entity(
            "英语论文汇报", "另一个项目", identity_key="project:conv-b"
        )
        assert first == renamed
        assert other != first
        assert manager.merge_memory_entities(first, other) is False
        return {"stable_id": first, "other_project_id": other}

    suite.run("entity_project_stable_identity", "entity_graph", stable_project_identity)

    city_fact_id = manager.upsert_semantic_fact(
        _confirmed_fact(
            predicate="居住地",
            value="北京",
            text="用户现在居住在北京。",
            entity_mentions=[
                {"name": "用户", "description": "当前系统使用者"},
                {"name": "北京", "description": "用户原先记录的居住地"},
            ],
        )
    )
    projector.project_fact(manager, city_fact_id)

    def edit_reprojects_without_stale_graph() -> Dict[str, Any]:
        updated = manager.update_semantic_fact(
            city_fact_id,
            {"text": "用户现在居住在上海。", "subject": "用户", "predicate": "居住地", "value": "上海"},
        )
        assert updated and updated.get("projection_status") == "pending", updated
        assert manager.expand_memory_graph_for_facts([city_fact_id]) == []
        projector._extract_entity_mentions = lambda _fact, _previous: {  # type: ignore[method-assign]
            "subject": "用户",
            "predicate": "居住地",
            "value": "上海",
            "entities": [
                {"name": "用户", "description": "当前系统使用者", "aliases": []},
                {"name": "上海", "description": "用户当前居住地", "aliases": []},
            ],
        }
        projector.project_fact(manager, city_fact_id)
        graph = manager.expand_memory_graph_for_facts([city_fact_id])
        rendered = json.dumps(graph, ensure_ascii=False)
        assert "上海" in rendered and "北京" not in rendered, rendered
        return {"revision": manager.memory_facts.get(doc_id=city_fact_id).get("revision"), "graph": graph}

    suite.run("graph_fact_edit_replaces_entities", "entity_graph", edit_reprojects_without_stale_graph)

    return {
        "projector": projector,
        "pet_fact_id": pet_fact_id,
        "city_fact_id": city_fact_id,
    }


def seed_retrieval_facts(manager: DatabaseManager) -> None:
    facts = [
        _confirmed_fact(
            predicate="学术汇报要求",
            value="使用纯白背景并至少包含一张数据图表",
            text="用户要求学术汇报使用纯白背景，并至少包含一张数据图表。",
            memory_domain="preference",
        ),
        _confirmed_fact(
            predicate="开发约束",
            value="模块按功能拆分，UI单独成部分",
            text="用户要求模块按功能拆分，如有UI则单独作为一个部分。",
            memory_domain="preference",
        ),
        _confirmed_fact(
            subject="记忆系统设计文档",
            predicate="资料位置",
            value="C:/work/docs/memory-system.md",
            text="记忆系统设计文档位于 C:/work/docs/memory-system.md。",
            memory_domain="resource",
            resource_locator="C:/work/docs/memory-system.md",
            entity_mentions=[{"name": "记忆系统设计文档", "description": "系统架构文档"}],
        ),
    ]
    for fact in facts:
        manager.upsert_semantic_fact(fact)
    ignored = manager.upsert_semantic_fact(
        _confirmed_fact(
            predicate="错误偏好",
            value="深色背景是默认选择",
            text="深色背景是默认选择。",
            memory_domain="preference",
        )
    )
    manager.update_semantic_fact(ignored, {"status": "ignored"})


def run_retrieval_cases(
    suite: ScenarioSuite,
    cases: Dict[str, Any],
    manager: DatabaseManager,
    working: WorkingMemoryManager,
) -> None:
    seed_retrieval_facts(manager)
    agent = KnowledgeAgent(memory_db=manager, working_memory=working)
    for case in cases.get("retrieval_cases") or []:
        case_id = str(case.get("case_id") or "retrieval_case")

        def execute(case=case) -> Dict[str, Any]:
            result = agent.run_text_only(
                str(case.get("query") or ""),
                top_k=5,
                intent_hint="fact_recall",
                session_id="memory-scenario",
            )
            payload = result.get("result") or {}
            rendered = json.dumps(payload, ensure_ascii=False)
            expected = list(case.get("expect_any") or [])
            if expected:
                assert any(value in rendered for value in expected), (expected, rendered)
            forbidden = [value for value in (case.get("forbid") or []) if value in rendered]
            assert not forbidden, f"forbidden memory leaked: {forbidden}"
            if case.get("expect_count_max") is not None:
                result_count = int(payload.get("results_count") or 0)
                assert result_count <= int(case["expect_count_max"]), {
                    "results_count": result_count,
                    "retrieved": [
                        {
                            "layer": item.get("source_layer"),
                            "score": item.get("score"),
                            "text": str(item.get("text") or "")[:180],
                        }
                        for item in (payload.get("retrieved_items") or [])
                    ],
                }
            return {
                "query": case.get("query"),
                "success": result.get("success"),
                "results_count": payload.get("results_count"),
                "retrieved_texts": [
                    item.get("text") for item in (payload.get("retrieved_items") or [])
                ],
                "entities": payload.get("entities"),
                "related_entities": payload.get("related_entities"),
            }

        suite.run(case_id, "knowledge_retrieval", execute)

    def knowledge_block_pipeline() -> Dict[str, Any]:
        def fake_llm(*_args: Any, **kwargs: Any) -> str:
            prompt = str(kwargs.get("prompt") or "")
            if "长期事实检索的查询规划器" in prompt:
                return json.dumps(
                    {
                        "subqueries": [
                            {
                                "query": "学术汇报背景要求是什么？",
                                "domains": ["preference"],
                                "subcategories": ["constraint"],
                            },
                            {
                                "query": "学术汇报需要什么数据图表？",
                                "domains": ["preference"],
                                "subcategories": ["constraint"],
                            },
                        ]
                    },
                    ensure_ascii=False,
                )
            if "记忆检索问题分解器" in prompt:
                return json.dumps(
                    {"subqueries": ["学术汇报背景要求是什么？", "学术汇报需要什么数据图表？"]},
                    ensure_ascii=False,
                )
            if "最终重排序与资料块编辑器" in prompt:
                match = __import__("re").search(r"候选记忆：(\[[\s\S]*?\])\n\n规则", prompt)
                rows = json.loads(match.group(1)) if match else []
                keep = [
                    int(row["id"]) for row in rows
                    if any(token in str(row.get("text") or "") for token in ("纯白背景", "数据图表"))
                ]
                return json.dumps(
                    {
                        "keep": keep,
                        "summary": "学术汇报应使用纯白背景，并至少包含一张数据图表。" if keep else "",
                    },
                    ensure_ascii=False,
                )
            return ""

        data_manager = DataManager(llm=None)
        with _patched_knowledge_llm(fake_llm):
            result = agent.run_sync(
                "学术汇报的背景和图表有什么要求？",
                data_manager=data_manager,
                session_id="memory-scenario",
                conversation_id="memory-scenario",
                intent_hint="fact_recall",
            )
        blocks = data_manager.get_all_blocks()
        assert result.get("success") is True, result
        assert len(blocks) == 1, [block.to_dict() for block in blocks]
        payload = blocks[0].data if isinstance(blocks[0].data, dict) else {}
        assert payload.get("subqueries") == [
            "学术汇报背景要求是什么？",
            "学术汇报需要什么数据图表？",
        ], payload
        assert "纯白背景" in str(payload.get("material_summary") or ""), payload
        assert "retrieved_items" not in payload, payload
        assert "量子" not in json.dumps(payload, ensure_ascii=False), payload
        assert payload.get("usage_rules"), payload
        return {
            "block_summary": blocks[0].summary,
            "block_payload": payload,
            "result_count": (result.get("result") or {}).get("results_count"),
        }

    suite.run("knowledge_multi_query_rerank_block", "knowledge_retrieval", knowledge_block_pipeline)


def _task_record(
    *,
    project_id: str,
    task_id: str,
    status: str = "completed",
    scope: str = "英文学术汇报材料制作",
) -> Dict[str, Any]:
    return {
        "conversation_id": project_id,
        "task_id": task_id,
        "title": f"学术汇报任务 {task_id}",
        "project_title": f"项目 {project_id}",
        "user_goal": "制作英文学术汇报PPT和讲稿",
        "status": status,
        "agent_slot_id": "scenario-agent",
        "thread_id": f"thread-{task_id}",
        "created_at": "2026-11-18T01:00:00Z",
        "updated_at": "2026-11-18T02:00:00Z",
        "confirmed_task_package": {
            "title": f"学术汇报任务 {task_id}",
            "user_goal": "制作英文学术汇报PPT和讲稿",
            "functional_scope": scope,
            "constraints": ["纯白背景", "至少一张数据图表"],
        },
        "disk": {},
        "artifacts": {},
    }


def _task_result(practice: str) -> Dict[str, Any]:
    return {
        "success": True,
        "result": {
            "report": {
                "task_summary": "PPT与讲稿已经完成并经过检查。",
                "effective_practices": [practice],
                "risks_or_unresolved_issues": ["模拟数据必须在图注中明确标为模拟实验结果。"],
                "user_preference_signals": ["用户本次要求使用纯白背景。"],
                "recommended_next_steps": ["之后可补充真实用户实验。"],
                "deliverables": ["report.pptx", "speech.md"],
            }
        },
    }


def run_experience_cases(suite: ScenarioSuite, db_path: Path) -> None:
    service = ProjectMemoryService(db_path)
    practice = "先用结构化大纲限定四分钟内容，再用一张带图注的数据图表支撑核心结论。"
    record_a = _task_record(project_id="project-a", task_id="task-a")
    service.sync_task_record(record_a, result=_task_result(practice), project_event=False)

    def auto_active_and_correction() -> Dict[str, Any]:
        graph = service.graph("project-a")
        assert graph and graph["nodes"], graph
        assert all(node["review_status"] == "kept" for node in graph["nodes"])
        initial = service.retrieve_related_task_experience(
            "英文学术汇报 数据图表", sync_index=False, limit=5
        )
        assert initial, initial
        risk = next(node for node in graph["nodes"] if node["node_type"] == "risk")
        service.review_node(risk["node_id"], {"action": "ignore"})
        without_risk = service.retrieve_related_task_experience(
            "英文学术汇报 数据图表", sync_index=False, limit=5
        )
        assert all(item["node_id"] != risk["node_id"] for item in without_risk)
        service.review_node(risk["node_id"], {"action": "keep"})
        return {
            "node_types": sorted({node["node_type"] for node in graph["nodes"]}),
            "initial_card_count": len(initial),
            "ignored_card_count": len(without_risk),
        }

    suite.run("experience_auto_active_and_user_correction", "experience_cards", auto_active_and_correction)

    graph = service.graph("project-a")
    practice_node = next(node for node in graph["nodes"] if node["node_type"] == "effective_practice")
    risk_node = next(node for node in graph["nodes"] if node["node_type"] == "risk")
    preference_node = next(node for node in graph["nodes"] if node["node_type"] == "user_preference")
    service.review_node(practice_node["node_id"], {"action": "keep"})
    service.review_node(risk_node["node_id"], {"action": "keep"})
    service.review_node(preference_node["node_id"], {"action": "keep"})

    def card_generation() -> Dict[str, Any]:
        index = service.functional_index()
        detail = service.functional_domain(index["domains"][0]["domain_id"])
        cards = detail["cards"]
        assert len(cards) == 2, cards
        assert {card["card_kind"] for card in cards} == {"effective_practice", "risk"}
        assert all(len(card["title"]) <= 40 for card in cards)
        assert all(len(card["applicable_when"]) <= 80 for card in cards)
        assert all(len(card["recommended_practice"]) <= 180 for card in cards)
        assert all(len(card["risk_boundary"]) <= 80 for card in cards)
        return {"cards": cards}

    suite.run("experience_active_card_generation", "experience_cards", card_generation)

    record_b = _task_record(project_id="project-b", task_id="task-b")
    service.sync_task_record(record_b, result=_task_result(practice), project_event=False)
    graph_b = service.graph("project-b")
    practice_b = next(node for node in graph_b["nodes"] if node["node_type"] == "effective_practice")
    service.review_node(practice_b["node_id"], {"action": "keep"})

    record_running = _task_record(project_id="project-c", task_id="task-running", status="running")
    service.sync_task_record(record_running, result=_task_result("使用学术会议模板组织结果章节。"), project_event=False)
    graph_running = service.graph("project-c")
    running_node = next(node for node in graph_running["nodes"] if node["node_type"] == "effective_practice")
    service.review_node(running_node["node_id"], {"action": "keep"})

    original_semantic = project_service_module._semantic_experience_scores
    project_service_module._semantic_experience_scores = lambda _query, rows: [None] * len(rows)  # type: ignore[assignment]
    try:
        related = service.retrieve_related_task_experience(
            "英文学术汇报 PPT 数据图表 四分钟",
            exclude_task_id="new-task",
            project_id="project-a",
            project_profile=record_a["confirmed_task_package"],
            sync_index=False,
            limit=5,
        )
        current_task = service.retrieve_related_task_experience(
            "英文学术汇报 PPT 数据图表 四分钟",
            current_task_id="task-a",
            project_id="project-a",
            project_profile=record_a["confirmed_task_package"],
            sync_index=False,
            limit=5,
        )
        irrelevant = service.retrieve_related_task_experience(
            "修复Python数据库事务死锁",
            exclude_task_id="new-task",
            sync_index=False,
            limit=5,
        )
    finally:
        project_service_module._semantic_experience_scores = original_semantic  # type: ignore[assignment]

    def experience_ranking() -> Dict[str, Any]:
        assert related, related
        # Non-continuation recall keeps cross-project experience ahead of
        # current-project history; current-project guardrails are delivered
        # separately. A continuation still puts current_task first.
        assert related[0]["experience_scope"] == "cross_project", related
        assert any(item["experience_scope"] == "cross_project" for item in related), related
        assert all(item["task_id"] != "task-running" for item in related), related
        assert current_task and current_task[0]["experience_scope"] == "current_task", current_task
        assert irrelevant == [], [
            {
                "task_id": item.get("task_id"),
                "score": item.get("score"),
                "match_signals": item.get("match_signals"),
                "title": (item.get("experience_card") or {}).get("title"),
            }
            for item in irrelevant
        ]
        assert all(
            int(item["experience_card"].get("support_count") or 0) >= 1 for item in related
        )
        return {
            "ranked": related,
            "current_task_first": current_task[0],
            "irrelevant_count": len(irrelevant),
        }

    suite.run("experience_scope_ranking_and_negative_transfer", "experience_retrieval", experience_ranking)

    semantic_related = service.retrieve_related_task_experience(
        "英文学术汇报 PPT 数据图表 四分钟",
        exclude_task_id="new-task",
        project_id="project-a",
        project_profile=record_a["confirmed_task_package"],
        sync_index=False,
        limit=5,
    )
    semantic_irrelevant = service.retrieve_related_task_experience(
        "修复Python数据库事务死锁",
        exclude_task_id="new-task",
        sync_index=False,
        limit=5,
    )

    def semantic_experience_ranking() -> Dict[str, Any]:
        assert semantic_related, semantic_related
        assert semantic_related[0]["experience_scope"] == "cross_project", semantic_related
        assert all(item["task_id"] != "task-running" for item in semantic_related), semantic_related
        assert semantic_irrelevant == [], [
            {
                "task_id": item.get("task_id"),
                "score": item.get("score"),
                "match_signals": item.get("match_signals"),
            }
            for item in semantic_irrelevant
        ]
        return {
            "ranked": semantic_related,
            "irrelevant_count": len(semantic_irrelevant),
        }

    suite.run(
        "experience_semantic_ranking_and_negative_transfer",
        "experience_retrieval",
        semantic_experience_ranking,
    )

    def prompt_application() -> Dict[str, Any]:
        prompt = render_turn_markdown(
            package_id="new-task",
            turn_id="turn-1",
            query="制作新的英文学术汇报",
            generated_at="2026-11-18T10:00:00+08:00",
            related_task_experience=related,
        )
        assert "项目功能经验卡" in prompt
        assert practice in prompt
        assert "本项目历史做法" in prompt
        assert "跨项目经验" in prompt
        assert "不能覆盖本轮任务或用户的明确要求" in prompt
        return {"prompt_excerpt": prompt[-1800:], "injected_cards": min(3, len(related))}

    suite.run("experience_cards_render_into_task_prompt", "experience_application", prompt_application)


def _markdown_report(payload: Dict[str, Any]) -> str:
    summary = payload["summary"]
    lines = [
        "# Memory Scenario Test Report",
        "",
        f"- Generated: {payload['generated_at']}",
        f"- Mode: `{summary['mode']}`",
        f"- Result: **{summary['passed']}/{summary['total']} passed**, {summary['failed']} failed",
        "",
        "## Group summary",
        "",
        "| Group | Passed | Failed | Total |",
        "|---|---:|---:|---:|",
    ]
    for group, counts in summary["groups"].items():
        lines.append(f"| {group} | {counts['passed']} | {counts['failed']} | {counts['total']} |")
    failed_rows = [row for row in payload["results"] if not row["passed"]]
    if failed_rows:
        lines.extend(["", "## Baseline findings", ""])
        for row in failed_rows:
            note = FINDING_NOTES.get(row["case_id"], "The expected behavior was not met; inspect the JSON report.")
            lines.append(f"- `{row['case_id']}`: {note}")
    lines.extend(["", "## Cases", ""])
    for row in payload["results"]:
        marker = "PASS" if row["passed"] else "FAIL"
        lines.append(f"### {marker} — {row['case_id']}")
        lines.append("")
        lines.append(f"- Group: `{row['group']}`")
        lines.append(f"- Time: {row['elapsed_ms']} ms")
        if row.get("error"):
            lines.append(f"- Error: `{row['error']}`")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def write_reports(suite: ScenarioSuite, json_path: Path, md_path: Path) -> Dict[str, Any]:
    payload = {
        "schema_version": 1,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "summary": suite.summary(),
        "results": suite.results,
    }
    json_path.parent.mkdir(parents=True, exist_ok=True)
    md_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(_markdown_report(payload), encoding="utf-8")
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description="Run isolated memory-system scenario tests.")
    parser.add_argument("--mode", choices=("deterministic", "live", "all"), default="deterministic")
    parser.add_argument("--repeat", type=int, default=3, help="Live extraction repetitions per case.")
    parser.add_argument("--cases", type=Path, default=CASES_PATH)
    parser.add_argument("--report-json", type=Path, default=DEFAULT_REPORT_JSON)
    parser.add_argument("--report-md", type=Path, default=DEFAULT_REPORT_MD)
    args = parser.parse_args()

    cases = json.loads(args.cases.read_text(encoding="utf-8"))
    suite = ScenarioSuite(mode=args.mode)
    with tempfile.TemporaryDirectory(prefix="chaco-memory-scenarios-", ignore_cleanup_errors=True) as folder:
        root = Path(folder)
        working = WorkingMemoryManager(storage_dir=str(root / "working-memory"))
        manager = DatabaseManager(str(root / "memory.json"), vector_sync_enabled=False)
        try:
            if args.mode in {"deterministic", "all"}:
                run_extraction_cases(suite, cases, working, live=False, repeat=1)
                seed_fact_graph(suite, manager)
                run_retrieval_cases(suite, cases, manager, working)
                run_experience_cases(suite, root / "project-memory.db")
            if args.mode in {"live", "all"}:
                run_extraction_cases(
                    suite,
                    cases,
                    working,
                    live=True,
                    repeat=max(1, min(args.repeat, 5)),
                )
        finally:
            manager.db.close()

    payload = write_reports(suite, args.report_json, args.report_md)
    summary = payload["summary"]
    print(
        f"memory scenario suite: {summary['passed']}/{summary['total']} passed, "
        f"{summary['failed']} failed"
    )
    print(f"JSON report: {args.report_json}")
    print(f"Markdown report: {args.report_md}")
    return 1 if summary["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
