from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tinydb import Query

from server.app.core_tool.core.main_manager import memory_graph_projector as graph_module
from server.app.core_tool.core.main_manager.memory_graph_projector import MemoryGraphProjector
from server.app.core_tool.core.main_manager.pending_review import PendingReviewManager
from server.app.core_tool.core.tinydb_util import DatabaseManager


def assert_entity_resolution(manager: DatabaseManager, projector: MemoryGraphProjector) -> None:
    def add_fact(name, description, text):
        return manager.upsert_semantic_fact({
            "subject": name,
            "predicate": "提到",
            "value": text,
            "text": text,
            "memory_domain": "event",
            "status": "confirmed",
            "evidence_origin": "manual",
            "entity_mentions": [{"name": name, "description": description}],
        })

    def links(fact_id):
        return manager.fact_entity_links.search(Query().fact_id == fact_id)

    original = add_fact("林远", "晨星实验室唯一的值班负责人", "林远担任晨星实验室唯一的值班负责人。")
    projector.project_fact(manager, original)
    original_id = links(original)[0]["entity_id"]
    # A stable project identity is excluded even if its description is closer.
    manager.upsert_memory_entity(
        "晨星项目", "晨星实验室唯一的值班负责人", identity_key="project:identity-test",
    )
    variant_text = "小林是晨星实验室唯一的值班负责人，负责周末交接。"
    variant = add_fact("小林", "晨星实验室唯一的值班负责人", variant_text)

    def match(**kwargs):
        prompt = kwargs["prompt"]
        assert "林远" in prompt and "晨星项目" not in prompt
        return json.dumps({
            "candidate": 1,
            "evidence": variant_text,
        }, ensure_ascii=False)

    with patch.object(graph_module, "Chat_llm", side_effect=match) as model:
        projector.project_fact(manager, variant)
        projector.project_fact(manager, variant)
        assert model.call_count == 1
    assert links(variant)[0]["entity_id"] == original_id
    assert links(variant)[0]["surface_name"] == "小林"
    assert "小林" not in manager.entities.get(doc_id=original_id).get("aliases", [])

    ambiguous = add_fact("林远", "", "林远发来了一份资料。")
    with patch.object(graph_module, "Chat_llm", return_value=(
        '{"candidate":1,"evidence":"林远"}'
    )) as model:
        projector.project_fact(manager, ambiguous)
        assert model.call_count == 1
    assert links(ambiguous)[0]["entity_id"] != original_id

    unrelated = add_fact("小黎", "黑石实验室值班负责人", "小黎在黑石实验室值班。")
    with (
        patch.object(manager, "vector_sync_enabled", True),
        patch("server.app.core_tool.core.tinydb_util._get_vector_store") as vector_store,
        patch.object(graph_module, "Chat_llm", side_effect=RuntimeError("model unavailable")) as model,
    ):
        vector_store.return_value.search_similar_entities.return_value = [(str(original_id), "林远", 0.93)]
        projector.project_fact(manager, unrelated)
        vector_store.return_value.search_similar_entities.assert_called_once()
        assert model.call_count == 1
    assert links(unrelated)[0]["entity_id"] != original_id

    with patch.object(graph_module, "Chat_llm", return_value='{"candidate":1,"evidence":"星河阅读器"}'):
        product_id = manager.upsert_memory_entity("星河阅读器", "星河阅读器基础款")
        resolved = projector._resolve_entity_candidate(
            {"text": "星河阅读器 Pro 是另一款产品。"},
            {"name": "星河阅读器 Pro", "description": "星河阅读器的专业款"},
            [manager.entities.get(doc_id=product_id)],
        )
        assert resolved is None


def main() -> None:
    captured = {}
    original_chat_llm = graph_module.Chat_llm
    graph_module.Chat_llm = lambda **kwargs: (  # type: ignore[assignment]
        captured.setdefault("prompt", kwargs.get("prompt") or "")
        and '{"relations":[],"attributes":[]}'
    )
    try:
        MemoryGraphProjector._extract_assertions(
            {"text": "用户饲养团子", "evidence_text": "我养了一只叫团子的猫"},
            [{"name": "用户", "description": "系统使用者"}, {"name": "团子", "description": "橘猫"}],
        )
    finally:
        graph_module.Chat_llm = original_chat_llm
    if "用户饲养团子" not in captured.get("prompt", "") or "橘猫" not in captured.get("prompt", ""):
        raise AssertionError("graph assertion prompt omitted the fact or entity payload")

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp_dir:
        manager = DatabaseManager(
            str(Path(temp_dir) / "fact_graph.json"),
            vector_sync_enabled=False,
        )
        fact_id = manager.upsert_semantic_fact(
            {
                "subject": "用户",
                "predicate": "宠物关系",
                "value": "用户饲养的橘猫名叫团子",
                "text": "用户饲养的橘猫名叫团子。",
                "memory_domain": "event",
                "status": "confirmed",
                "evidence_level": "confirmed",
                "evidence_origin": "manual",
                "entity_mentions": [
                    {"name": "用户", "description": "当前系统使用者", "role": "subject"},
                    {"name": "团子", "description": "用户饲养的橘猫", "role": "object"},
                ],
            }
        )
        projector = MemoryGraphProjector()
        projector._extract_assertions = lambda _fact, _names: {  # type: ignore[method-assign]
            "relations": [
                {"source": "用户", "target": "团子", "relation": "饲养", "evidence": "用户饲养"}
            ],
            "attributes": [
                {"entity": "团子", "name": "毛色", "value": "橘色", "evidence": "橘猫"}
            ],
        }
        report = projector.project_fact(manager, fact_id)
        if report != {"entities": 2, "relations": 1, "attributes": 1}:
            raise AssertionError(f"unexpected projection report: {report!r}")
        if len(manager.fact_entity_links.all()) != 2:
            raise AssertionError("fact/entity links were not created")
        relation = manager.relationships.all()[0]
        if relation.get("source_fact_ids") != [fact_id]:
            raise AssertionError(f"relation provenance missing: {relation!r}")
        graph = manager.expand_memory_graph(["用户"])
        if not graph or graph[0].get("related_entities", [{}])[0].get("name") != "团子":
            raise AssertionError(f"one-hop graph expansion failed: {graph!r}")
        fact_graph = manager.expand_memory_graph_for_facts([fact_id])
        if {row.get("name") for row in fact_graph} != {"用户", "团子"}:
            raise AssertionError(f"fact-linked graph expansion failed: {fact_graph!r}")

        mention_counts = {
            row.get("name"): row.get("mention_count") for row in manager.entities.all()
        }
        projector.project_fact(manager, fact_id)
        repeated_counts = {
            row.get("name"): row.get("mention_count") for row in manager.entities.all()
        }
        if repeated_counts != mention_counts:
            raise AssertionError("reprojection inflated entity mention counts")

        tuanzi_id = next(row.doc_id for row in manager.entities.all() if row.get("name") == "团子")
        alias_id = manager.upsert_memory_entity("团子猫", "用户饲养的橘猫")
        if alias_id == tuanzi_id:
            raise AssertionError("fuzzy entity names must not auto-merge")
        if not manager.entity_merge_candidates.all():
            raise AssertionError("fuzzy entity names did not create a possible_same_as candidate")
        review_manager = PendingReviewManager(manager)
        alias_candidate = next(
            row for row in manager.entity_merge_candidates.all()
            if {row.get("new_entity_id"), row.get("candidate_entity_id")}
            == {tuanzi_id, alias_id}
        )
        if not review_manager.approve_merge(alias_candidate.doc_id, reviewed_by="test"):
            raise AssertionError("pending candidate could not be approved")
        if manager.entities.get(doc_id=alias_id):
            raise AssertionError("approved duplicate entity was not merged")
        merged_candidate = manager.entity_merge_candidates.get(doc_id=alias_candidate.doc_id)
        if not merged_candidate or merged_candidate.get("status") != "merged":
            raise AssertionError("approved candidate did not retain a merge audit row")
        tuanzi = manager.entities.get(doc_id=tuanzi_id)
        if "团子猫" not in (tuanzi.get("aliases") or []):
            raise AssertionError("merged entity name was not retained as an alias")
        first_same_name = manager.upsert_memory_entity("小王", "用户在甲公司的同事")
        second_same_name = manager.upsert_memory_entity("小王", "用户在乙医院认识的医生")
        if first_same_name == second_same_name:
            raise AssertionError("ambiguous same-name entities must stay separate")
        same_name_candidate = next(
            (
                row for row in manager.entity_merge_candidates.all()
                if {row.get("new_entity_id"), row.get("candidate_entity_id")}
                == {first_same_name, second_same_name}
            ),
            None,
        )
        if not same_name_candidate or same_name_candidate.get("status") != "pending":
            raise AssertionError("ambiguous same-name entities did not create a review candidate")
        if not review_manager.reject_merge(same_name_candidate.doc_id, reviewed_by="test"):
            raise AssertionError("same-name candidate could not be rejected")
        if manager.entity_merge_candidates.get(doc_id=same_name_candidate.doc_id).get("status") != "rejected":
            raise AssertionError("rejected candidate status was not retained")
        repeated_doctor = manager.upsert_memory_entity("小王", "用户在乙医院认识的医生")
        if repeated_doctor != second_same_name:
            raise AssertionError("a repeated ambiguous mention did not resolve to its matching entity")
        platform_id = manager.upsert_memory_entity(
            "哔哩哔哩",
            "用户使用的视频平台",
            aliases=["B站"],
        )
        if manager.upsert_memory_entity("B站", "用户使用的视频平台") != platform_id:
            raise AssertionError("an explicitly recorded alias did not resolve to its entity")
        project_entity = manager.upsert_memory_entity(
            "英语汇报",
            "第一次汇报项目",
            identity_key="project:conversation-a",
        )
        renamed_project = manager.upsert_memory_entity(
            "英语论文汇报",
            "后续更新后的项目摘要",
            identity_key="project:conversation-a",
        )
        if renamed_project != project_entity:
            raise AssertionError("a stable project identity was split after a title/summary change")
        if manager.entities.get(doc_id=project_entity).get("name") != "英语论文汇报":
            raise AssertionError("stable entity identity did not accept its updated display name")
        other_project = manager.upsert_memory_entity(
            "英语论文汇报",
            "另一个同名项目",
            identity_key="project:conversation-b",
        )
        if other_project == project_entity:
            raise AssertionError("different stable project identities were merged by display name")
        if manager.merge_memory_entities(project_entity, other_project):
            raise AssertionError("different stable project identities allowed an explicit merge")

        manager.update_semantic_fact(fact_id, {"status": "ignored"})
        projector.project_fact(manager, fact_id)
        if manager.fact_entity_links.all() or manager.relationships.all() or manager.attributes.all():
            raise AssertionError("inactive fact left graph assertions behind")
        if any(row.get("name") == "团子" for row in manager.entities.all()):
            raise AssertionError("orphan fact-managed entity was not garbage-collected")

        preference_id = manager.upsert_semantic_fact(
            {
                "subject": "用户",
                "predicate": "事实：用户要求报告都用中文",
                "value": "用户要求以后报告都用中文",
                "text": "用户要求以后报告都用中文。",
                "memory_domain": "preference",
                "status": "confirmed",
                "evidence_level": "confirmed",
                "evidence_origin": "manual",
                "entity_mentions": [
                    {"name": "用户", "description": "当前系统使用者"},
                    {"name": "项目 A", "description": "不应进入偏好实体图"},
                ],
            }
        )
        preference_row = manager.memory_facts.get(doc_id=preference_id)
        if preference_row.get("projection_mode") != "disabled":
            raise AssertionError(f"preference projection should be disabled: {preference_row!r}")
        report = projector.project_fact(manager, preference_id)
        if report != {"entities": 0, "relations": 0, "attributes": 0}:
            raise AssertionError(f"preference should not project graph: {report!r}")
        if manager.fact_entity_links.search(Query().fact_id == preference_id):
            raise AssertionError("preference fact created graph links")

        # A relation may point at an entity that is not repeated in the source
        # fact's mention list; GC must keep that target alive.
        relation_fact = manager.upsert_semantic_fact(
            {
                "subject": "用户",
                "predicate": "执行项目",
                "value": "关系目标测试",
                "text": "执行了项目「关系目标测试」",
                "memory_domain": "event",
                "status": "confirmed",
                "evidence_level": "confirmed",
                "evidence_origin": "manual",
            }
        )
        source_id = manager.upsert_memory_entity("关系源", "source")
        target_id = manager.upsert_memory_entity("关系目标", "target")
        manager.replace_fact_graph_projection(
            relation_fact,
            links=[{"entity_id": source_id, "mention_name": "关系源"}],
            attributes=[],
            relationships=[
                {
                    "source_id": source_id,
                    "target_id": target_id,
                    "relation_type": "相关于",
                    "category": "other",
                }
            ],
        )
        manager.garbage_collect_memory_graph()
        if not manager.entities.get(doc_id=target_id):
            raise AssertionError("relation target was incorrectly garbage-collected")

        # Merging two entity nodes must preserve revision-aware relationship
        # support from both facts when their edges collapse into one.
        second_relation_fact = manager.upsert_semantic_fact(
            {
                "subject": "用户",
                "predicate": "执行项目",
                "value": "第二条关系支持",
                "text": "第二条关系支持",
                "memory_domain": "event",
                "status": "confirmed",
                "evidence_level": "confirmed",
                "evidence_origin": "manual",
            }
        )
        duplicate_source_id = manager.insert_entity(
            {"name": "关系源别名", "description": "duplicate", "fact_graph_managed": True},
            sync_vector=False,
            check_name=False,
        )
        manager.insert_relationship(
            source_id,
            target_id,
            "相关于",
            source_fact_id=relation_fact,
            source_fact_revision=1,
        )
        manager.insert_relationship(
            duplicate_source_id,
            target_id,
            "相关于",
            source_fact_id=second_relation_fact,
            source_fact_revision=1,
        )
        if not manager.merge_memory_entities(source_id, duplicate_source_id):
            raise AssertionError("entity merge failed")
        collapsed = manager.relationships.get(
            (Query().source_id == source_id)
            & (Query().target_id == target_id)
            & (Query().relation_type == "相关于")
        )
        support_pairs = {
            (item.get("fact_id"), item.get("revision"))
            for item in (collapsed.get("supports") or [])
        }
        if support_pairs != {(relation_fact, 1), (second_relation_fact, 1)}:
            raise AssertionError(f"relationship revision support was lost: {collapsed!r}")
        assert_entity_resolution(manager, projector)
        manager.db.close()

    print("memory fact graph projection test passed")


if __name__ == "__main__":
    main()
