from __future__ import annotations

import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.core.main_manager.daily_relation_extractor import DailyRelationExtractor
from server.app.core_tool.core.main_manager.session_entity_extractor import WorkingMemoryManager
from server.app.core_tool.core import tinydb_util
from server.app.core_tool.core.tinydb_util import DatabaseManager
from server.app.core_tool.knowledge_agent.agent import KnowledgeAgent, MemoryQueryPlan
from server.app.core_tool.knowledge_agent import life_data


class _NoopFactVectorStore:
    def upsert_facts(self, facts) -> None:
        return None

    def delete_fact(self, fact_id) -> None:
        return None

    def search_similar_facts(self, query, top_k=10, confidence_threshold=0.35):
        return []


tinydb_util._get_fact_vector_store = lambda: _NoopFactVectorStore()


def test_working_memory_roles() -> None:
    manager = WorkingMemoryManager()
    routine_item = manager._normalize_item(
        {
            "type": "preference",
            "subject": "用户",
            "predicate": "习惯",
            "value": "早餐喝拿铁",
            "text": "用户通常早餐喝拿铁",
        },
        conversation_id="demo",
        date_str="2026-05-12",
        updated_at="2026-05-12T09:00:00",
    )
    if not routine_item:
        raise AssertionError("expected normalized working item")
    if routine_item.get("memory_role") != "routine":
        raise AssertionError(f"expected routine role, got {routine_item!r}")
    if routine_item.get("stability") != "stable":
        raise AssertionError(f"expected stable routine, got {routine_item!r}")
    if routine_item.get("source_type") != "user_message":
        raise AssertionError(f"expected user_message source, got {routine_item!r}")
    if routine_item.get("evidence_level") != "stated":
        raise AssertionError(f"expected stated evidence level, got {routine_item!r}")
    if "早餐喝拿铁" not in routine_item.get("evidence_text", ""):
        raise AssertionError(f"expected evidence text to preserve core statement, got {routine_item!r}")


def test_working_memory_rejects_low_value_operation_request() -> None:
    manager = WorkingMemoryManager()
    item = manager._normalize_item(
        {
            "type": "fact",
            "subject": "用户",
            "predicate": "请求",
            "value": "帮我看一下",
            "text": "用户请求帮助处理当前内容",
        },
        conversation_id="demo",
        date_str="2026-05-12",
        updated_at="2026-05-12T09:00:00",
    )
    if item is not None:
        raise AssertionError(f"expected low-value request to be rejected, got {item!r}")


def test_working_memory_normalizes_self_subject() -> None:
    manager = WorkingMemoryManager()
    item = manager._normalize_item(
        {
            "type": "preference",
            "subject": "我",
            "predicate": "文档偏好",
            "value": "只保留核心内容",
            "text": "我偏好项目文档只保留核心内容",
        },
        conversation_id="demo",
        date_str="2026-05-12",
        updated_at="2026-05-12T09:00:00",
    )
    if not item:
        raise AssertionError("expected normalized working item")
    if item.get("subject") != "用户":
        raise AssertionError(f"expected self subject to normalize to 用户, got {item!r}")


def test_semantic_fact_fields() -> None:
    extractor = DailyRelationExtractor()
    facts = extractor._fallback_facts(
        [
            {
                "type": "fact",
                "subject": "用户",
                "predicate": "不能空腹喝咖啡",
                "value": "早餐前避免美式",
                "text": "用户早餐前不能空腹喝咖啡",
                "memory_role": "constraint",
                "updated_at": "2026-05-12T09:00:00",
            }
        ]
    )
    if facts[0].get("memory_role") != "constraint":
        raise AssertionError(f"expected constraint role, got {facts[0]!r}")
    if facts[0].get("status") != "proposed":
        raise AssertionError(f"expected auto-extracted fact to await confirmation, got {facts[0]!r}")
    if facts[0].get("valid_at") != "2026-05-12T09:00:00":
        raise AssertionError(f"expected valid_at from working item, got {facts[0]!r}")
    if "用户" not in facts[0].get("entity_refs", []):
        raise AssertionError(f"expected subject in entity_refs, got {facts[0]!r}")


def test_daily_fallback_does_not_promote_low_value_requests() -> None:
    extractor = DailyRelationExtractor()
    facts = extractor._fallback_facts(
        [
            {
                "type": "fact",
                "subject": "用户",
                "predicate": "请求",
                "value": "帮我看一下",
                "text": "用户请求帮助处理当前内容",
                "memory_role": "fact",
            },
            {
                "type": "preference",
                "subject": "用户",
                "predicate": "文档偏好",
                "value": "只保留核心内容",
                "text": "用户偏好文档只保留核心内容",
                "memory_role": "preference",
            },
        ]
    )
    if len(facts) != 1 or facts[0].get("predicate") != "文档偏好":
        raise AssertionError(f"expected only durable preference to be promoted, got {facts!r}")


def test_memory_packet_assembly() -> None:
    agent = KnowledgeAgent()
    packet = agent._build_memory_packet(
        [
            {
                "source_layer": "structured",
                "item_type": "account",
                "text": "账目：2026-05-12 收入 0.00，支出 38.00，净额 -38.00，共 1 笔。",
                "structured_data": {"memory_role": "structured_life_data", "source": "account"},
                "score": 0.95,
            },
            {
                "source_layer": "semantic",
                "item_type": "fact",
                "text": "用户早餐前不能空腹喝咖啡",
                "structured_data": {"memory_role": "constraint", "predicate": "限制"},
                "score": 0.9,
            },
            {
                "source_layer": "semantic",
                "item_type": "fact",
                "text": "用户通常早餐喝拿铁",
                "structured_data": {"memory_role": "routine", "predicate": "习惯"},
                "score": 0.8,
            },
            {
                "source_layer": "working",
                "item_type": "plan",
                "text": "明早准备燕麦和鸡蛋",
                "structured_data": {"memory_role": "plan", "predicate": "安排"},
                "score": 0.85,
            },
            {
                "source_layer": "episode",
                "item_type": "episode",
                "text": "早餐安排: 确认了明早饮食方案",
                "structured_data": {"topic": "早餐安排"},
                "score": 0.7,
            },
        ],
        plan=MemoryQueryPlan(intent="general_chat"),
    )
    if packet.get("structured_context") != ["账目：2026-05-12 收入 0.00，支出 38.00，净额 -38.00，共 1 笔。"]:
        raise AssertionError(f"unexpected structured packet: {packet!r}")
    if packet.get("hard_constraints") != ["用户早餐前不能空腹喝咖啡"]:
        raise AssertionError(f"unexpected constraints packet: {packet!r}")
    if packet.get("routines") != ["用户通常早餐喝拿铁"]:
        raise AssertionError(f"unexpected routines packet: {packet!r}")
    if packet.get("active_plans") != ["明早准备燕麦和鸡蛋"]:
        raise AssertionError(f"unexpected active plans packet: {packet!r}")
    if packet.get("recent_episodes") != ["早餐安排: 确认了明早饮食方案"]:
        raise AssertionError(f"unexpected recent episodes packet: {packet!r}")


def test_resource_memory_packet_for_external_material_clues() -> None:
    role = DailyRelationExtractor._normalize_memory_role(
        "",
        item_type="fact",
        predicate="资料线索",
        text="用户之前提到 OpenAI 的网页新闻资料",
    )
    if role != "resource":
        raise AssertionError(f"expected external material clue to normalize as resource, got {role!r}")

    agent = KnowledgeAgent()
    item = {
        "source_layer": "semantic",
        "item_type": "fact",
        "text": "用户之前提到 OpenAI 的网页新闻资料",
        "structured_data": {"memory_role": "resource", "predicate": "资料线索"},
        "score": 0.9,
    }
    if agent._memory_packet_section_for_item(item) != "resource_context":
        raise AssertionError(f"expected resource section for external material clue, got {item!r}")

    packet = agent._build_memory_packet([item], plan=MemoryQueryPlan(intent="recent_recall"))
    if packet.get("resource_context") != [item["text"]]:
        raise AssertionError(f"expected external material clue in resource_context, got {packet!r}")


def test_low_quality_result_filtering() -> None:
    filtered = KnowledgeAgent._filter_low_quality_results(
        [
            {
                "source_layer": "semantic",
                "item_type": "fact",
                "text": "用户请求帮助处理当前内容",
                "structured_data": {
                    "predicate": "请求",
                    "value": "帮我看一下",
                    "memory_role": "fact",
                },
                "score": 0.8,
            },
            {
                "source_layer": "semantic",
                "item_type": "fact",
                "text": "用户偏好文档只保留核心内容",
                "structured_data": {
                    "predicate": "文档偏好",
                    "value": "只保留核心内容",
                    "memory_role": "preference",
                },
                "score": 0.7,
            },
        ]
    )
    if len(filtered) != 1 or filtered[0].get("text") != "用户偏好文档只保留核心内容":
        raise AssertionError(f"expected low-quality semantic result to be filtered, got {filtered!r}")


def test_semantic_fact_roundtrip() -> None:
    temp_db_name = f"test_memory_quality_{uuid.uuid4().hex}.json"
    temp_db = DatabaseManager(db_file=temp_db_name, vector_sync_enabled=False)
    try:
        inserted = temp_db.upsert_semantic_fact(
            {
                "subject": "用户",
                "predicate": "早餐限制",
                "value": "不能空腹喝咖啡",
                "text": "用户早餐前不能空腹喝咖啡",
                "fact_type": "fact",
                "memory_role": "constraint",
                "status": "confirmed",
                "valid_at": "2026-05-12T09:00:00",
                "source_type": "user_message",
                "source_ref": "conversation:demo|episode:ep-1",
                "source_episode_ids": ["ep-1"],
                "evidence_text": "我早餐前不能空腹喝咖啡",
                "evidence_level": "confirmed",
                "entity_refs": ["用户", "咖啡"],
            }
        )
        if not inserted:
            raise AssertionError("semantic fact insert failed")

        rows = temp_db.query_semantic_facts("空腹喝咖啡", top_k=3)
        target = next((row for row in rows if row.get("predicate") == "早餐限制"), None)
        if not target:
            raise AssertionError(f"expected inserted semantic fact, got {rows!r}")
        if target.get("memory_role") != "constraint":
            raise AssertionError(f"expected constraint role in semantic row, got {target!r}")
        if target.get("status") != "confirmed":
            raise AssertionError(f"expected confirmed semantic row, got {target!r}")
        if target.get("valid_at") != "2026-05-12T09:00:00":
            raise AssertionError(f"expected valid_at roundtrip, got {target!r}")
        if target.get("source_type") != "user_message":
            raise AssertionError(f"expected semantic source_type, got {target!r}")
        if target.get("source_episode_ids") != ["ep-1"]:
            raise AssertionError(f"expected episode provenance, got {target!r}")
        if target.get("evidence_level") != "confirmed":
            raise AssertionError(f"expected confirmed evidence level, got {target!r}")
        if target.get("evidence_text") != "我早餐前不能空腹喝咖啡":
            raise AssertionError(f"expected evidence text roundtrip, got {target!r}")
    finally:
        try:
            temp_db.db.close()
        except Exception:
            pass
        db_path = Path(temp_db.db_file)
        if db_path.exists():
            db_path.unlink()


def test_semantic_fact_self_subject_dedupes_aliases() -> None:
    temp_db_name = f"test_memory_identity_{uuid.uuid4().hex}.json"
    temp_db = DatabaseManager(db_file=temp_db_name, vector_sync_enabled=False)
    try:
        first = temp_db.upsert_semantic_fact(
            {
                "subject": "我",
                "predicate": "文档偏好",
                "value": "只保留核心内容",
                "text": "我偏好文档只保留核心内容",
                "fact_type": "fact",
                "memory_role": "preference",
            }
        )
        second = temp_db.upsert_semantic_fact(
            {
                "subject": "用户",
                "predicate": "文档偏好",
                "value": "只保留核心内容",
                "text": "用户偏好文档只保留核心内容",
                "fact_type": "fact",
                "memory_role": "preference",
            }
        )
        if not first or not second:
            raise AssertionError("semantic fact insert failed")
        rows = temp_db.list_semantic_facts(limit=10)
        targets = [row for row in rows if row.get("predicate") == "文档偏好"]
        if len(targets) != 1:
            raise AssertionError(f"expected one deduped self fact, got {targets!r}")
        if targets[0].get("subject") != "用户":
            raise AssertionError(f"expected canonical subject 用户, got {targets[0]!r}")
        if not str(targets[0].get("normalized_key") or "").startswith("用户|"):
            raise AssertionError(f"expected canonical normalized key, got {targets[0]!r}")
    finally:
        try:
            temp_db.db.close()
        except Exception:
            pass
        db_path = Path(temp_db.db_file)
        if db_path.exists():
            db_path.unlink()


def test_semantic_fact_conflict_resolution() -> None:
    temp_db_name = f"test_memory_conflict_{uuid.uuid4().hex}.json"
    temp_db = DatabaseManager(db_file=temp_db_name, vector_sync_enabled=False)
    try:
        older = (datetime.now() - timedelta(days=5)).isoformat()
        newer = datetime.now().isoformat()
        temp_db.upsert_semantic_fact(
            {
                "subject": "用户",
                "predicate": "早餐时间",
                "value": "7点",
                "text": "用户早餐通常在7点",
                "fact_type": "fact",
                "memory_role": "routine",
                "valid_at": older,
                "status": "proposed",
            }
        )
        temp_db.upsert_semantic_fact(
            {
                "subject": "用户",
                "predicate": "早餐时间",
                "value": "8点",
                "text": "用户现在早餐通常在8点",
                "fact_type": "fact",
                "memory_role": "routine",
                "valid_at": newer,
                "status": "confirmed",
            }
        )

        facts = temp_db.list_semantic_facts(limit=20)
        breakfast_rows = [row for row in facts if row.get("predicate") == "早餐时间"]
        if len(breakfast_rows) != 1:
            raise AssertionError(f"expected one effective breakfast slot, got {breakfast_rows!r}")
        if breakfast_rows[0].get("value") != "8点":
            raise AssertionError(f"expected newer breakfast slot to win, got {breakfast_rows[0]!r}")
    finally:
        try:
            temp_db.db.close()
        except Exception:
            pass
        db_path = Path(temp_db.db_file)
        if db_path.exists():
            db_path.unlink()


def test_semantic_temporary_expiry() -> None:
    temp_db_name = f"test_memory_expiry_{uuid.uuid4().hex}.json"
    temp_db = DatabaseManager(db_file=temp_db_name, vector_sync_enabled=False)
    try:
        stale = (datetime.now() - timedelta(days=10)).isoformat()
        temp_db.upsert_semantic_fact(
            {
                "subject": "用户",
                "predicate": "身体状态",
                "value": "最近嗓子疼",
                "text": "用户最近嗓子疼",
                "fact_type": "fact",
                "memory_role": "temporary_state",
                "valid_at": stale,
                "status": "proposed",
            }
        )
        rows = temp_db.query_semantic_facts("嗓子疼", top_k=5)
        if rows:
            raise AssertionError(f"expected expired temporary state to be filtered, got {rows!r}")
    finally:
        try:
            temp_db.db.close()
        except Exception:
            pass
        db_path = Path(temp_db.db_file)
        if db_path.exists():
            db_path.unlink()


def test_semantic_evidence_level_merge_and_ranking() -> None:
    temp_db_name = f"test_memory_evidence_{uuid.uuid4().hex}.json"
    temp_db = DatabaseManager(db_file=temp_db_name, vector_sync_enabled=False)
    try:
        temp_db.upsert_semantic_fact(
            {
                "subject": "用户",
                "predicate": "文档偏好",
                "value": "只保留核心内容",
                "text": "用户偏好文档只保留核心内容",
                "fact_type": "fact",
                "memory_role": "preference",
                "source_type": "inferred",
                "evidence_text": "从上下文推测用户想要简洁文档",
                "evidence_level": "weak",
            }
        )
        temp_db.upsert_semantic_fact(
            {
                "subject": "用户",
                "predicate": "文档偏好",
                "value": "只保留核心内容",
                "text": "用户明确偏好文档只保留核心内容",
                "fact_type": "fact",
                "memory_role": "preference",
                "source_type": "user_message",
                "evidence_text": "我希望每个文档只保留核心内容",
                "evidence_level": "confirmed",
            }
        )
        rows = temp_db.query_semantic_facts("文档 核心内容", top_k=5)
        target = next((row for row in rows if row.get("predicate") == "文档偏好"), None)
        if not target:
            raise AssertionError(f"expected merged semantic fact, got {rows!r}")
        if target.get("evidence_level") != "confirmed":
            raise AssertionError(f"expected stronger evidence level to win, got {target!r}")
        if target.get("source_type") != "user_message":
            raise AssertionError(f"expected stronger source to be retained, got {target!r}")
    finally:
        try:
            temp_db.db.close()
        except Exception:
            pass
        db_path = Path(temp_db.db_file)
        if db_path.exists():
            db_path.unlink()


def test_fixed_semantic_retrieval_cases() -> None:
    temp_db_name = f"test_memory_fixed_cases_{uuid.uuid4().hex}.json"
    temp_db = DatabaseManager(db_file=temp_db_name, vector_sync_enabled=False)
    try:
        now = datetime.now().isoformat()
        facts = [
            {
                "subject": "用户",
                "predicate": "文档偏好",
                "value": "只保留核心内容",
                "text": "用户偏好项目文档只保留核心内容",
                "fact_type": "fact",
                "memory_role": "preference",
                "valid_at": now,
                "entity_refs": ["用户", "项目文档"],
            },
            {
                "subject": "用户",
                "predicate": "明日计划",
                "value": "整理 memory_facts 测试",
                "text": "用户明天计划整理 memory_facts 测试",
                "fact_type": "plan",
                "memory_role": "plan",
                "valid_at": now,
                "entity_refs": ["用户", "memory_facts"],
            },
            {
                "subject": "用户",
                "predicate": "饮食限制",
                "value": "不能空腹喝咖啡",
                "text": "用户早餐前不能空腹喝咖啡",
                "fact_type": "fact",
                "memory_role": "constraint",
                "valid_at": now,
                "entity_refs": ["用户", "咖啡"],
            },
            {
                "subject": "张三",
                "predicate": "关系",
                "value": "用户的后端联调同事",
                "text": "张三是用户的同事，负责后端联调",
                "fact_type": "fact",
                "memory_role": "person_context",
                "valid_at": now,
                "entity_refs": ["张三", "用户"],
            },
            {
                "subject": "用户",
                "predicate": "身体状态",
                "value": "最近嗓子疼",
                "text": "用户最近嗓子疼",
                "fact_type": "fact",
                "memory_role": "temporary_state",
                "valid_at": now,
                "entity_refs": ["用户"],
            },
            {
                "subject": "用户",
                "predicate": "早餐时间",
                "value": "7点",
                "text": "用户早餐通常在7点",
                "fact_type": "fact",
                "memory_role": "routine",
                "valid_at": (datetime.now() - timedelta(days=2)).isoformat(),
                "entity_refs": ["用户", "早餐"],
            },
            {
                "subject": "用户",
                "predicate": "早餐时间",
                "value": "8点",
                "text": "用户现在早餐通常在8点",
                "fact_type": "fact",
                "memory_role": "routine",
                "status": "confirmed",
                "valid_at": now,
                "entity_refs": ["用户", "早餐"],
            },
        ]
        temp_db.upsert_semantic_facts(facts)

        cases = [
            ("偏好", "项目文档怎么写", "文档偏好", "只保留核心内容"),
            ("计划", "明天要整理什么", "明日计划", "memory_facts 测试"),
            ("约束", "早餐前咖啡可以吗", "饮食限制", "不能空腹喝咖啡"),
            ("临时状态", "用户现在嗓子怎么样", "身体状态", "最近嗓子疼"),
            ("冲突覆盖", "早餐通常几点", "早餐时间", "8点"),
        ]
        for name, query, expected_predicate, expected_value in cases:
            rows = temp_db.query_semantic_facts(query, top_k=5)
            target = next((row for row in rows if row.get("predicate") == expected_predicate), None)
            if not target:
                raise AssertionError(f"{name}: expected predicate {expected_predicate}, got {rows!r}")
            if expected_value not in str(target.get("value") or ""):
                raise AssertionError(f"{name}: expected value {expected_value}, got {target!r}")

        linked = temp_db.query_semantic_facts_by_entity_refs(["张三"], query_text="同事 后端", top_k=3)
        if not linked or linked[0].get("predicate") != "关系":
            raise AssertionError(f"人物关系: expected entity_refs lookup for 张三, got {linked!r}")

        active_breakfast = [
            row for row in temp_db.list_semantic_facts(limit=20)
            if row.get("predicate") == "早餐时间"
        ]
        if len(active_breakfast) != 1 or active_breakfast[0].get("value") != "8点":
            raise AssertionError(f"冲突覆盖: expected only newer breakfast fact, got {active_breakfast!r}")
    finally:
        try:
            temp_db.db.close()
        except Exception:
            pass
        db_path = Path(temp_db.db_file)
        if db_path.exists():
            db_path.unlink()


def test_memory_fact_vector_rebuild_uses_tinydb_rows() -> None:
    temp_db_name = f"test_memory_rebuild_{uuid.uuid4().hex}.json"
    temp_db = DatabaseManager(db_file=temp_db_name, vector_sync_enabled=False)
    try:
        temp_db.upsert_semantic_fact(
            {
                "subject": "用户",
                "predicate": "文档偏好",
                "value": "只保留核心内容",
                "text": "用户偏好文档只保留核心内容",
                "fact_type": "fact",
                "memory_role": "preference",
                "status": "proposed",
            }
        )
        temp_db.upsert_semantic_fact(
            {
                "subject": "用户",
                "predicate": "旧早餐时间",
                "value": "6点",
                "text": "用户过去早餐在6点",
                "fact_type": "fact",
                "memory_role": "routine",
                "status": "ignored",
            }
        )
        result = temp_db.rebuild_memory_fact_vectors(batch_size=1)
        if result.get("rebuilt") != 1:
            raise AssertionError(f"expected one active fact rebuilt, got {result!r}")
        if result.get("deleted") != 1:
            raise AssertionError(f"expected one inactive vector delete, got {result!r}")
        if result.get("errors"):
            raise AssertionError(f"expected no rebuild errors, got {result!r}")
    finally:
        try:
            temp_db.db.close()
        except Exception:
            pass
        db_path = Path(temp_db.db_file)
        if db_path.exists():
            db_path.unlink()


def test_working_temporary_expiry() -> None:
    stale = (datetime.now() - timedelta(days=4)).isoformat()
    if not KnowledgeAgent._is_expired_working_item(
        {
            "memory_role": "temporary_state",
            "stability": "temporary",
            "updated_at": stale,
        }
    ):
        raise AssertionError("expected stale temporary working item to expire")


def test_life_data_search_formats_structured_materials() -> None:
    original_collector = life_data.collect_time_event_materials

    def fake_collect(start_date: str, end_date: str):
        return {
            "account": {
                "summary": {
                    "total_income": 0,
                    "total_expense": 38,
                    "net_amount": -38,
                    "record_count": 1,
                },
                "daily_stats": [
                    {"date": start_date, "income": 0, "expense": 38, "net": -38, "record_count": 1}
                ],
                "records_by_date": {
                    start_date: [
                        {
                            "id": 1,
                            "category": "餐饮",
                            "note": "早餐",
                            "time": start_date,
                            "type": 0,
                            "direction": "expense",
                            "amount": 38,
                        }
                    ]
                },
                "category_stats": {
                    "expense": [{"category": "餐饮", "amount": 38}],
                    "income": [],
                },
            },
            "schedule": {"summary": {}, "active_items": [], "history_items": [], "items_by_date": {}},
            "diet": {"summary": {}, "items_by_date": {}},
            "location": {"summary": {}, "items_by_date": {}},
            "daily_timeline": [],
        }

    life_data.collect_time_event_materials = fake_collect
    try:
        result = life_data.search_life_data("昨天早餐花了多少钱", time_scope="yesterday", top_k=5)
        if result.get("sources") != ["account"]:
            raise AssertionError(f"expected account source, got {result!r}")
        texts = [item.get("text") or "" for item in result.get("items") or []]
        if not any("支出 38.00" in text for text in texts):
            raise AssertionError(f"expected account summary, got {texts!r}")
        if not any("账目明细" in text and "餐饮" in text for text in texts):
            raise AssertionError(f"expected account record detail, got {texts!r}")
    finally:
        life_data.collect_time_event_materials = original_collector


def test_life_data_search_formats_schedule_tracking() -> None:
    original_collector = life_data.collect_time_event_materials

    def fake_collect(start_date: str, end_date: str):
        return {
            "account": {"summary": {}, "daily_stats": [], "records_by_date": {}, "category_stats": {}},
            "schedule": {
                "summary": {
                    "pending": 0,
                    "completed": 0,
                    "cancelled": 0,
                    "expired": 0,
                    "tracked": 1,
                    "total": 1,
                    "completion_rate": 0,
                },
                "active_items": [],
                "history_items": [],
                "tracking_items": [
                    {
                        "id": "track-1",
                        "affairs": "复盘记忆系统清理",
                        "status": "tracked",
                        "date": f"{start_date}T21:00:00",
                        "completed_at": f"{start_date}T21:00:00",
                        "duration": 45,
                        "note": "删除旧图谱冗余",
                    }
                ],
                "items_by_date": {},
            },
            "diet": {"summary": {}, "items_by_date": {}},
            "location": {"summary": {}, "items_by_date": {}},
            "daily_timeline": [],
        }

    life_data.collect_time_event_materials = fake_collect
    try:
        result = life_data.search_life_data("昨天日程跟踪记录", time_scope="yesterday", top_k=5)
        texts = [item.get("text") or "" for item in result.get("items") or []]
        if not any("日程跟踪" in text and "复盘记忆系统清理" in text for text in texts):
            raise AssertionError(f"expected schedule tracking detail, got {texts!r}")
    finally:
        life_data.collect_time_event_materials = original_collector


def main() -> None:
    test_working_memory_roles()
    test_working_memory_rejects_low_value_operation_request()
    test_working_memory_normalizes_self_subject()
    test_semantic_fact_fields()
    test_daily_fallback_does_not_promote_low_value_requests()
    test_memory_packet_assembly()
    test_resource_memory_packet_for_external_material_clues()
    test_low_quality_result_filtering()
    test_semantic_fact_roundtrip()
    test_semantic_fact_self_subject_dedupes_aliases()
    test_semantic_fact_conflict_resolution()
    test_semantic_temporary_expiry()
    test_semantic_evidence_level_merge_and_ranking()
    test_fixed_semantic_retrieval_cases()
    test_memory_fact_vector_rebuild_uses_tinydb_rows()
    test_working_temporary_expiry()
    test_life_data_search_formats_structured_materials()
    test_life_data_search_formats_schedule_tracking()
    print("memory quality packet tests passed")


if __name__ == "__main__":
    main()
