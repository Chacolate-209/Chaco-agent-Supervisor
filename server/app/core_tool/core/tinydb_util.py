import logging
import json
import hashlib
import math
import re
import threading
import unicodedata
import uuid
from collections import OrderedDict
from datetime import datetime, timedelta
import os
from tinydb import TinyDB, Query
from tinydb.storages import JSONStorage
from server.app.core_tool.core.global_params import DATABASE_DIR
from server.app.core_tool.core.memory_domains import (
    DOMAIN_EVENT,
    DOMAIN_PREFERENCE,
    DOMAIN_RESOURCE,
    default_subcategory,
    normalize_domain,
    normalize_subcategory,
)
from server.app.core_tool.core.main_manager.transaction_log import transaction_log
from server.app.core_tool.core.main_manager.memory_identity import normalize_self_reference

logger = logging.getLogger(__name__)


class AtomicJSONStorage(JSONStorage):
    """JSONStorage that never truncates the live file on a crash.

    TinyDB's default JSONStorage rewrites the file in place, so a process kill
    during a projection can leave a half-written knowledge_base.json.  Write to
    a sibling temp file and atomically replace the live file instead.
    """

    def __init__(self, path, **kwargs):
        super().__init__(path, **kwargs)
        self._atomic_path = str(path)
        self._io_lock = threading.RLock()

    def read(self):
        # JSONStorage shares a seekable handle between readers and the projector.
        with self._io_lock:
            return super().read()

    def close(self):
        with self._io_lock:
            super().close()

    def write(self, data):
        with self._io_lock:
            self._replace(data)

    def _replace(self, data):
        temp_path = self._atomic_path + ".tmp"
        with open(temp_path, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False)
            handle.flush()
            os.fsync(handle.fileno())
        self._handle.close()
        try:
            os.replace(temp_path, self._atomic_path)
        finally:
            self._handle = open(self._atomic_path, "r+", encoding="utf-8")


# Fact-level memory strength.  The old entity weight decay only controlled graph
# anchors; semantic facts are now the primary memory unit, so they get their own
# slow forgetting curve.  Decay is computed at read time and never deletes data.
FACT_STRENGTH_HALF_LIFE_DAYS = max(
    1.0,
    float(os.getenv("CHACO_MEMORY_FACT_HALF_LIFE_DAYS", "60") or 60),
)
FACT_STRENGTH_FLOOR = 0.05
FACT_STRENGTH_DORMANT_BELOW = 0.2
FACT_STRENGTH_REINFORCE_STEP = 0.08

_MEMORY_STOP_BIGRAMS = {
    "用户",
    "助手",
    "请求",
    "帮助",
    "处理",
    "当前",
    "内容",
}

_GENERIC_SLOT_PREDICATES = {
    "事实",
    "偏好",
    "约束",
    "惯例",
    "厌恶",
    "经验",
    "相关",
    "fact",
    "preference",
    "constraint",
    "routine",
    "aversion",
    "practice",
}

_SEMANTIC_SLOT_PREDICATE_KEYWORDS = (
    "时间",
    "时长",
    "频率",
    "方式",
    "状态",
    "地点",
    "日期",
    "预算",
    "风格",
    "节奏",
    "schedule",
    "deadline",
    "style",
    "tone",
)
_SEMANTIC_SCALAR_VALUE_RE = re.compile(
    r"(\d|am|pm|分钟|小时|天|周|月|年|点|斤|kg|公里|元|℃|度|次)",
    re.IGNORECASE,
)

_MEMORY_ID_NAMESPACE = uuid.UUID("fcf190e7-d7d1-4fe2-92b7-06ed3c716dc4")
_MEMORY_ROLE_ALIASES = {
    "constraint": "constraint",
    "限制": "constraint",
    "约束": "constraint",
    "requirement": "constraint",
    "preference": "preference",
    "偏好": "preference",
    "habit": "routine",
    "习惯": "routine",
    "routine": "routine",
    "惯例": "routine",
    "practice": "practice",
    "工作经验": "practice",
    "经验": "practice",
    "aversion": "aversion",
    "厌恶": "aversion",
    "goal": "goal",
    "目标": "goal",
    "temporary_state": "temporary_state",
    "temporary": "temporary_state",
    "当前状态": "temporary_state",
    "person_context": "person_context",
    "人物背景": "person_context",
    "resource": "resource",
    "资源": "resource",
    "reference": "resource",
    "followup": "followup",
    "待跟进": "followup",
    "plan": "plan",
    "计划": "plan",
    "fact": "fact",
}


def _get_vector_store():
    from server.app.core_tool.core.main_manager.vector_store import vector_store

    return vector_store


def _get_fact_vector_store():
    from server.app.core_tool.core.main_manager.vector_store import memory_fact_vector_store

    return memory_fact_vector_store


TEMPORAL_RELATIONS = {
    "occurred_on",
    "consumed_on",
    "visited_on",
    "created_on",
    "updated_on",
    "deleted_on",
}

# 在数据库查询时增加权重、
class SemanticFactPatchError(ValueError):
    pass


class SemanticFactConflictError(SemanticFactPatchError):
    pass


class DatabaseManager:
    def __init__(self, db_file="knowledge_base.json", *, vector_sync_enabled=True):
        """ 初始化数据库管理器，并选择数据库 """
        self.db_file = os.path.join(DATABASE_DIR, db_file)
        self.db = TinyDB(self.db_file, storage=AtomicJSONStorage)
        self.vector_sync_enabled = bool(vector_sync_enabled)
        self.last_decay_date = datetime.now().date()
        # 基础表 - 存储所有实体
        self.entities = self.db.table("entities")
        # 关系表 - 存储实体间的关系
        self.relationships = self.db.table("relationships")
        # 属性表 - 存储实体的属性
        self.attributes = self.db.table("attributes")
        # 图谱只是事实主表的可重建投影；每条边/属性都可追溯到事实。
        self.fact_entity_links = self.db.table("fact_entity_links")
        # Bounded audit rows for graph projection revisions.  Active graph
        # tables only contain the latest projection; this table explains how a
        # manual fact edit was re-projected without keeping stale graph edges.
        self.memory_fact_projection_runs = self.db.table("memory_fact_projection_runs")
        # Soft identity candidates; never auto-merge on fuzzy name/description.
        self.entity_merge_candidates = self.db.table("entity_merge_candidates")
        # 长期事实主表；semantic_* 仅是 API 命名，不再对应第二张表。
        self.memory_facts = self.db.table("memory_facts")
        # TinyDB has no unique constraints and rewrites the JSON file on writes.
        # Serialize the read-modify-write memory paths so concurrent requests do
        # not both observe a missing key and insert duplicate facts.
        self.lock = threading.RLock()
        # 热实体 LRU 缓存：entity_id -> {entity, attributes, relations}
        self._entity_cache = OrderedDict()
        self._cache_max_size = 128
        self._cache_lock = threading.Lock()
        # Conflict slots are queried on every memory write. Keep a per-manager
        # index so a batch of facts does not repeatedly normalize the full table.
        self._memory_fact_slot_index = None
        self._memory_fact_slot_doc_keys = {}
        self._memory_fact_index_lock = threading.RLock()
        self._memory_fact_exact_index = None
        self._memory_fact_hash_index = None
        self._memory_fact_entity_ref_index = None
        self._memory_fact_bigram_index = None
        self._memory_fact_search_doc_state = {}
        self._memory_fact_search_rows = {}
        self._defer_memory_fact_vector_sync = False
        self._deferred_memory_fact_vector_upserts = set()
        self._deferred_memory_fact_vector_deletes = set()

    def _cache_get(self, entity_id):
        """从 LRU 缓存获取实体数据，命中时移到末尾"""
        with self._cache_lock:
            if entity_id in self._entity_cache:
                self._entity_cache.move_to_end(entity_id)
                return self._entity_cache[entity_id]
        return None

    def _cache_put(self, entity_id, entity, attrs_dict, related_entities):
        """写入 LRU 缓存，超过容量时淘汰最旧"""
        with self._cache_lock:
            self._entity_cache[entity_id] = {
                "entity": entity,
                "attributes": attrs_dict,
                "related_entities": related_entities,
            }
            self._entity_cache.move_to_end(entity_id)
            while len(self._entity_cache) > self._cache_max_size:
                self._entity_cache.popitem(last=False)

    def _cache_invalidate(self, entity_id):
        """使指定实体缓存失效"""
        with self._cache_lock:
            self._entity_cache.pop(entity_id, None)

    def _cache_clear(self):
        """清空全部缓存"""
        with self._cache_lock:
            self._entity_cache.clear()

    def insert_entity(
        self,
        entity_data,
        *,
        sync_vector=True,
        check_similarity=False,
        check_name=True,
    ):
        """Insert entity with transaction log."""
        if isinstance(entity_data, dict) and entity_data.get("name"):
            entity_data = dict(entity_data)
            entity_data["name"] = normalize_self_reference(entity_data.get("name"))
        entity_name = entity_data["name"]
        EntityQuery = Query()
        existing_entities = self.entities.search(EntityQuery.name == entity_name)
        if check_name and existing_entities:
            print(f"Entity name {entity_name} exists, skip insert")
            return existing_entities[0].doc_id
        if check_similarity:
            try:
                vector_store = _get_vector_store()
                similar_entities = vector_store.search_similar_entities(
                    entity_name,
                    top_k=1,
                    confidence_threshold=0.97
                )
                if similar_entities:
                    similar_entity_id, similar_entity_name, confidence = similar_entities[0]
                    print(
                        f"Found similar entity: {similar_entity_name} (similarity {confidence:.2%}), skip insert"
                    )
                    existing_entity = self.entities.get(EntityQuery.id == similar_entity_id)
                    if existing_entity:
                        return existing_entity.doc_id
            except Exception as e:
                print(f"Vector similarity query failed: {e}")
        now_iso = datetime.now().isoformat()
        entity_data.setdefault("created_at", now_iso)
        entity_data.setdefault("last_mentioned_at", now_iso)
        entity_data.setdefault("mention_count", 1)
        transaction_id = transaction_log.log_operation(
            "insert_entity",
            entity_data.get("id", "unknown"),
            entity_data
        )
        try:
            entity_id = self.entities.insert(entity_data)
            print(f"Inserted entity into TinyDB: {entity_name}")

            if not sync_vector:
                transaction_log.mark_completed(transaction_id)
                return entity_id

            attributes = self.find_attributes_by_entity(entity_id)
            attrs_dict = {attr["name"]: attr["value"] for attr in attributes}

            vector_store = _get_vector_store()
            vector_store.add_entities([
                (entity_data.get("id", str(entity_id)), entity_data["name"], attrs_dict)
            ])
            print(f"Inserted entity into vector store: {entity_name}")

            transaction_log.mark_completed(transaction_id)
            return entity_id

        except Exception as e:
            logger.error(f"Insert entity failed, rollback: {e}")
            transaction_log.mark_failed(transaction_id, str(e))

            try:
                if 'entity_id' in locals():
                    self.entities.remove(doc_ids=[entity_id])
                    logger.info(f"Rolled back TinyDB insert: {entity_name}")
            except Exception as rollback_error:
                logger.error(f"Rollback failed: {rollback_error}")

            raise

    def update_entity(self, entity_data):
        """ 更新实体数据，根据ID更新 """
        entity_id = entity_data.get("id")
        EntityQuery = Query()
        # 检查ID是否存在
        if entity_id:
            existing = self.entities.get(EntityQuery.id == entity_id)
            if existing:
                # 更新实体
                self.entities.update(entity_data, EntityQuery.id == entity_id)
                return True
        # 如果没有ID或实体不存在，则根据名称查找
        entity_name = entity_data.get("name")
        if entity_name:
            existing = self.entities.get(EntityQuery.name == entity_name)
            if existing:
                # 更新实体
                self.entities.update(entity_data, doc_ids=[existing.doc_id])
                return True
                
        # 如果实体不存在，则插入
        self.insert_entity(entity_data)
        return False

    def insert_relationship(
        self,
        source_id,
        target_id,
        relation_type,
        weight=1.0,
        *,
        source_fact_id=None,
        source_fact_revision=None,
        evidence_text="",
        category="other",
    ):
        """ 插入关系数据 """
        relationship_data = {
            "source_id": source_id,
            "target_id": target_id,
            "relation_type": relation_type,
            "category": str(category or "other"),
            "weight": weight,
            "created_at": datetime.now().isoformat(),
            "source_fact_ids": [int(source_fact_id)] if source_fact_id else [],
            "supports": ([{
                "fact_id": int(source_fact_id),
                "revision": self._normalize_semantic_fact_revision(
                    source_fact_revision, default=1
                ),
            }] if source_fact_id else []),
            "evidence_text": str(evidence_text or "").strip()[:180],
        }
        
        # 检查关系是否已存在
        RelQuery = Query()
        existing = self.relationships.get(
            (RelQuery.source_id == source_id) & 
            (RelQuery.target_id == target_id) & 
            (RelQuery.relation_type == relation_type)
        )
        
        if existing:
            fact_ids = list(existing.get("source_fact_ids") or [])
            if source_fact_id and int(source_fact_id) not in fact_ids:
                fact_ids.append(int(source_fact_id))
            supports_by_fact = {
                int(item.get("fact_id")): dict(item)
                for item in (existing.get("supports") or [])
                if isinstance(item, dict) and str(item.get("fact_id") or "").isdigit()
            }
            for raw_fact_id in fact_ids:
                try:
                    supporting_fact_id = int(raw_fact_id)
                except (TypeError, ValueError):
                    continue
                if supporting_fact_id in supports_by_fact:
                    continue
                supporting_row = self.memory_facts.get(doc_id=supporting_fact_id)
                supporting_revision = 1
                if supporting_row:
                    supporting_revision = int(
                        self._normalize_semantic_fact_row(supporting_row).get("revision") or 1
                    )
                supports_by_fact[supporting_fact_id] = {
                    "fact_id": supporting_fact_id,
                    "revision": supporting_revision,
                }
            supports_by_fact.pop(int(source_fact_id or 0), None)
            supports = list(supports_by_fact.values())
            if source_fact_id:
                supports.append({
                    "fact_id": int(source_fact_id),
                    "revision": self._normalize_semantic_fact_revision(
                        source_fact_revision, default=1
                    ),
                })
            self.relationships.update(
                {
                    "category": str(category or existing.get("category") or "other"),
                    "weight": weight,
                    "source_fact_ids": fact_ids,
                    "supports": supports,
                    "evidence_text": str(evidence_text or existing.get("evidence_text") or "").strip()[:180],
                },
                doc_ids=[existing.doc_id],
            )
            self._cache_invalidate(source_id)
            self._cache_invalidate(target_id)
            return existing.doc_id
        else:
            rel_id = self.relationships.insert(relationship_data)
            self._cache_invalidate(source_id)
            self._cache_invalidate(target_id)
            return rel_id
    def find_attributes_by_entity(self,entity_id):
        AttrQuery =Query()
        attributes=self.attributes.search(AttrQuery.entity_id==entity_id)
        return attributes

    def insert_attribute(
        self,
        entity_id,
        attr_name,
        attr_value,
        *,
        source_fact_id=None,
        source_fact_revision=None,
        evidence_text="",
    ):
        """ 插入实体属性 """
        attribute_data = {
            "entity_id": entity_id,
            "name": attr_name,
            "value": attr_value,
            "created_at": datetime.now().isoformat(),
            "source_fact_id": int(source_fact_id) if source_fact_id else None,
            "source_fact_revision": (
                self._normalize_semantic_fact_revision(source_fact_revision, default=1)
                if source_fact_id else None
            ),
            "evidence_text": str(evidence_text or "").strip()[:180],
        }
        # 检查属性是否已存在
        AttrQuery = Query()
        existing = self.attributes.get(
            (AttrQuery.entity_id == entity_id) &
            (AttrQuery.name == attr_name) &
            (AttrQuery.source_fact_id == (int(source_fact_id) if source_fact_id else None))
        )
        if existing:
            self.attributes.update(
                {
                    "value": attr_value,
                    "source_fact_revision": (
                        self._normalize_semantic_fact_revision(source_fact_revision, default=1)
                        if source_fact_id else None
                    ),
                    "evidence_text": str(evidence_text or existing.get("evidence_text") or "").strip()[:180],
                },
                doc_ids=[existing.doc_id],
            )
            attr_id = existing.doc_id
        else:
            attr_id = self.attributes.insert(attribute_data)
        self._cache_invalidate(entity_id)
        return attr_id
    def update_entity_vector_after_attribute_change(self, entity_id):
        """Update vector embedding with transaction log."""
        if not self.vector_sync_enabled:
            return
        try:
            entity = self.entities.get(doc_id=entity_id)
            if not entity:
                return

            transaction_id = transaction_log.log_operation(
                "update_entity_vector",
                entity.get("id", str(entity_id)),
                {"name": entity.get("name")}
            )

            try:
                attributes = self.find_attributes_by_entity(entity_id)
                attrs_dict = {attr["name"]: attr["value"] for attr in attributes}

                vector_store = _get_vector_store()
                vector_store.update_entity_embedding(
                    entity.get("id", str(entity_id)),
                    entity["name"],
                    attrs_dict
                )

                transaction_log.mark_completed(transaction_id)
                logger.info(f"Updated vector embedding: {entity['name']}")
            except Exception as e:
                transaction_log.mark_failed(transaction_id, str(e))
                logger.error(f"Update vector embedding failed: {e}")
                raise

        except Exception as e:
            logger.error(f"Update vector embedding failed: {e}")

    def _compute_entity_score(self, entity):
        """综合实体评分：时间衰减 × 频率加成 × 交互深度"""
        import math

        base_weight = entity.get("reference_weight", 1.0)

        # 1. recency_factor: e^(-λ * days_since_last_mention)
        last_mentioned = entity.get("last_mentioned_at") or entity.get("created_at")
        if last_mentioned:
            try:
                last_dt = datetime.fromisoformat(last_mentioned)
                days_since = max(0, (datetime.now() - last_dt).days)
            except (ValueError, TypeError):
                days_since = 30
        else:
            days_since = 30
        recency_factor = math.exp(-0.05 * days_since)  # λ=0.05，半衰期约14天

        # 2. frequency_bonus: log(1 + mention_count)
        mention_count = entity.get("mention_count", 1)
        frequency_bonus = math.log(1 + mention_count)

        # 3. interaction_depth: 根据属性和关系丰富度，0.5~1.5
        entity_id = entity.doc_id if hasattr(entity, 'doc_id') else entity.get("id")
        attr_count = 0
        rel_count = 0
        try:
            attr_count = len(self.find_attributes_by_entity(entity_id))
            RelQuery = Query()
            rel_count = len(self.relationships.search(
                (RelQuery.source_id == entity_id) | (RelQuery.target_id == entity_id)
            ))
        except Exception:
            pass
        interaction_depth = 0.5 + min(1.0, (attr_count + rel_count) / 10.0)

        return base_weight * recency_factor * frequency_bonus * interaction_depth

    def delete_entity(self, entity_id):
        """Delete entity and related data with transaction log."""
        EntityQuery = Query()
        entity = self.entities.get(EntityQuery.id == entity_id)
        if not entity:
            entity = self.entities.get(doc_id=entity_id)
            if entity:
                entity_id = entity.doc_id

        if not entity:
            print(f"Entity {entity_id} not found, cannot delete")
            return False

        transaction_id = transaction_log.log_operation(
            "delete_entity",
            entity.get("id", str(entity_id)),
            {"name": entity.get("name")}
        )

        backup_data = {
            "entity": dict(entity),
            "attributes": self.find_attributes_by_entity(entity_id),
            "relationships": []
        }

        RelQuery = Query()
        backup_data["relationships"] = self.relationships.search(
            (RelQuery.source_id == entity_id) | (RelQuery.target_id == entity_id)
        )

        try:
            if self.vector_sync_enabled:
                vector_store = _get_vector_store()
                vector_store.delete_entity(entity.get("id", str(entity_id)))
                logger.info(f"Deleted entity from vector store: {entity.get('name')}")

            AttrQuery = Query()
            self.attributes.remove(AttrQuery.entity_id == entity_id)
            self.fact_entity_links.remove(Query().entity_id == entity_id)
            try:
                Candidate = Query()
                self.entity_merge_candidates.remove(
                    (Candidate.new_entity_id == entity_id)
                    | (Candidate.candidate_entity_id == entity_id)
                )
            except Exception:
                pass

            self.relationships.remove(
                (RelQuery.source_id == entity_id) | (RelQuery.target_id == entity_id)
            )

            if isinstance(entity_id, int):
                self.entities.remove(doc_ids=[entity_id])
            else:
                self.entities.remove(EntityQuery.id == entity_id)

            self._cache_invalidate(entity_id)
            transaction_log.mark_completed(transaction_id)
            print(f"Deleted entity {entity.get('name', entity_id)} and related data")
            return True

        except Exception as e:
            logger.error(f"Delete entity failed, rollback: {e}")
            transaction_log.mark_failed(transaction_id, str(e))

            try:
                self.entities.insert(backup_data["entity"])
                for attr in backup_data["attributes"]:
                    self.attributes.insert(attr)
                for rel in backup_data["relationships"]:
                    self.relationships.insert(rel)

                if self.vector_sync_enabled:
                    attrs_dict = {attr["name"]: attr["value"] for attr in backup_data["attributes"]}
                    vector_store = _get_vector_store()
                    vector_store.add_entities([
                        (entity.get("id", str(entity_id)), entity.get("name"), attrs_dict)
                    ])

                logger.info(f"Rolled back deletion: {entity.get('name')}")
            except Exception as rollback_error:
                logger.error(f"Rollback failed: {rollback_error}")
                logger.critical(f"Data inconsistency for entity {entity_id}")

            return False

    def list_all_entities(self):
        """Return all entities."""
        return self.entities.all()

    def query_entity_relations(
        self,
        entity_id: str,
        relation_type: str = None,
        direction: str = "both",
    ):
        """Query entity relations (exclude temporal relations by default)."""
        EntityQuery = Query()

        entity = None
        if isinstance(entity_id, str) and not entity_id.isdigit():
            entity = self.entities.get(EntityQuery.name == entity_id)
            if entity:
                entity_id = entity.doc_id
        if entity is None:
            try:
                entity = self.entities.get(doc_id=int(entity_id))
            except Exception:
                entity = self.entities.get(EntityQuery.id == entity_id)

        if not entity:
            return {"error": f"Entity {entity_id} not found"}

        attributes = self.find_attributes_by_entity(entity.doc_id)
        attrs_dict = {attr["name"]: attr["value"] for attr in attributes}

        RelQuery = Query()
        relations = {
            "outgoing": [],
            "incoming": [],
        }

        if direction in ["outgoing", "both"]:
            outgoing_rels = self.relationships.search(RelQuery.source_id == entity.doc_id)
            if relation_type:
                outgoing_rels = [r for r in outgoing_rels if r.get("relation_type") == relation_type]
            else:
                outgoing_rels = [r for r in outgoing_rels if r.get("relation_type") not in TEMPORAL_RELATIONS]

            for rel in outgoing_rels:
                target_id = rel.get("target_id")
                target_entity = self.entities.get(doc_id=target_id)
                if not target_entity:
                    target_entity = self.entities.get(EntityQuery.id == target_id)
                if target_entity:
                    relations["outgoing"].append({
                        "relation_type": rel.get("relation_type"),
                        "target_id": target_entity.doc_id,
                        "target_name": target_entity.get("name"),
                        "target_description": target_entity.get("description", ""),
                        "weight": rel.get("weight", 1.0),
                    })

        if direction in ["incoming", "both"]:
            incoming_rels = self.relationships.search(RelQuery.target_id == entity.doc_id)
            if relation_type:
                incoming_rels = [r for r in incoming_rels if r.get("relation_type") == relation_type]
            else:
                incoming_rels = [r for r in incoming_rels if r.get("relation_type") not in TEMPORAL_RELATIONS]

            for rel in incoming_rels:
                source_id = rel.get("source_id")
                source_entity = self.entities.get(doc_id=source_id)
                if not source_entity:
                    source_entity = self.entities.get(EntityQuery.id == source_id)
                if source_entity:
                    relations["incoming"].append({
                        "relation_type": rel.get("relation_type"),
                        "source_id": source_entity.doc_id,
                        "source_name": source_entity.get("name"),
                        "source_description": source_entity.get("description", ""),
                        "weight": rel.get("weight", 1.0),
                    })

        return {
            "entity": {
                "id": entity.doc_id,
                "name": entity.get("name"),
                "description": entity.get("description", ""),
                "attributes": attrs_dict,
                "reference_weight": entity.get("reference_weight", 1.0),
                "attention_level": entity.get("attention_level", 1.0),
            },
            "relations": relations,
        }

    def query_entitiy_by_vector_search(self, text, top_k=10):
        """通过向量搜索查询实体，并更新实体权重"""
        vector_store = _get_vector_store()
        similar_entities = vector_store.search_similar_entities(text, top_k=top_k)
        results = []

        for entity_id, entity_name, distance in similar_entities:
            EntityQuery = Query()
            entity = self.entities.get(EntityQuery.id == entity_id)
            if not entity:
                try:
                    entity = self.entities.get(doc_id=int(entity_id))
                except (TypeError, ValueError):
                    entity = None
            if not entity:
                continue

            # 更新实体权重、提及次数、最近提及时间
            current_attention = entity.get("attention_level", 1.0)
            current_weight = entity.get("reference_weight", 1.0)
            weight_increase = 0.1 * current_attention
            new_weight = current_weight + weight_increase
            new_mention_count = entity.get("mention_count", 1) + 1
            now_iso = datetime.now().isoformat()

            self.entities.update(
                {
                    "reference_weight": new_weight,
                    "mention_count": new_mention_count,
                    "last_mentioned_at": now_iso,
                },
                doc_ids=[entity.doc_id]
            )

            entity["reference_weight"] = new_weight
            entity["mention_count"] = new_mention_count
            entity["last_mentioned_at"] = now_iso

            # 优先从 LRU 缓存读取属性和关系
            cached = self._cache_get(entity_id)
            if cached:
                attrs_dict = cached["attributes"]
                related_entities = cached["related_entities"]
            else:
                attributes = self.find_attributes_by_entity(entity.doc_id)
                attrs_dict = {attr['name']: attr['value'] for attr in attributes}

                RelQuery = Query()
                relations_as_source = self.relationships.search(RelQuery.source_id == entity_id)
                related_entities = []

                for relation in relations_as_source:
                    if relation.get("relation_type") in TEMPORAL_RELATIONS:
                        continue
                    target_id = relation["target_id"]
                    target_entity = self.entities.get(doc_id=target_id)
                    if target_entity:
                        target_attributes = self.find_attributes_by_entity(target_entity.doc_id)
                        target_attrs_dict = {attr['name']: attr['value'] for attr in target_attributes}
                        related_entities.append({
                            "id": target_id,
                            "name": target_entity["name"],
                            "description": target_entity.get("description", ""),
                            "relation": relation["relation_type"],
                            "attributes": target_attrs_dict
                        })

                relations_as_target = self.relationships.search(RelQuery.target_id == entity_id)
                for relation in relations_as_target:
                    if relation.get("relation_type") in TEMPORAL_RELATIONS:
                        continue
                    source_id = relation["source_id"]
                    source_entity = self.entities.get(doc_id=source_id)
                    if not source_entity:
                        continue
                    source_attrs = self.find_attributes_by_entity(source_id)
                    source_attrs_dict = {attr["name"]: attr["value"] for attr in source_attrs}
                    related_entities.append({
                        "id": source_id,
                        "name": source_entity["name"],
                        "description": source_entity.get("description", ""),
                        "relation": relation["relation_type"],
                        "direction": "incoming",
                        "attributes": source_attrs_dict
                    })

                self._cache_put(entity_id, entity, attrs_dict, related_entities)

            entity_result = {
                "id": entity.doc_id,
                "name": entity_name,
                "description": entity.get("description", ""),
                "reference_weight": new_weight,
                "attention_level": entity.get("attention_level", 1.0),
                "attributes": attrs_dict,
                "related_entities": related_entities
            }
            results.append(entity_result)

        return results

    def search_memory_entity_anchors(self, text, top_k=8):
        """Vector-search entity names for fact anchor expansion without mutating weights."""
        query = str(text or "").strip()
        if not query:
            return []
        try:
            similar_entities = _get_vector_store().search_similar_entities(query, top_k=top_k)
        except Exception as exc:
            logger.debug("entity anchor vector search failed: %s", exc)
            return []

        EntityQuery = Query()
        results = []
        seen = set()
        for entity_id, entity_name, confidence in similar_entities:
            entity = self.entities.get(EntityQuery.id == entity_id)
            if not entity:
                try:
                    entity = self.entities.get(doc_id=int(entity_id))
                except (TypeError, ValueError):
                    entity = None
            if not entity:
                continue
            name = str(entity.get("name") or entity_name or "").strip()
            key = self._memory_normalize_text(name)
            if not name or not key or key in seen:
                continue
            seen.add(key)

            attributes = self.find_attributes_by_entity(entity.doc_id)
            attrs_dict = {
                attr.get("name"): attr.get("value")
                for attr in attributes
                if attr.get("name") and attr.get("value")
            }
            results.append(
                {
                    "id": entity.doc_id,
                    "entity_id": entity.get("id") or entity_id,
                    "name": name,
                    "description": entity.get("description", ""),
                    "confidence": float(confidence or 0.0),
                    "reference_weight": float(entity.get("reference_weight") or 0.0),
                    "attention_level": float(entity.get("attention_level") or 0.0),
                    "attributes": attrs_dict,
                }
            )
        return results[: max(1, int(top_k or 8))]

    @staticmethod
    def _memory_normalize_text(text):
        normalized = unicodedata.normalize("NFKC", str(text or "")).strip().lower()
        normalized = normalized.translate(
            str.maketrans(
                {
                    "，": ",",
                    "：": ":",
                    "；": ";",
                    "（": "(",
                    "）": ")",
                    "【": "[",
                    "】": "]",
                    "“": '"',
                    "”": '"',
                    "‘": "'",
                    "’": "'",
                }
            )
        )
        normalized = "".join(normalized.split())
        return re.sub(r"[。.!！?？]+$", "", normalized)

    @staticmethod
    def _memory_hash(value):
        text = str(value or "").encode("utf-8")
        return hashlib.blake2b(text, digest_size=16).hexdigest() if text else ""

    @classmethod
    def _infer_semantic_fact_memory_role(cls, value, *, fact_type, predicate, text):
        explicit = str(value or "").strip().lower()
        if explicit in _MEMORY_ROLE_ALIASES:
            return _MEMORY_ROLE_ALIASES[explicit]

        signal = " ".join(
            str(part or "").strip().lower()
            for part in [predicate, text]
            if str(part or "").strip()
        )
        if fact_type == "plan" or any(token in signal for token in ("计划", "待办", "后续", "plan")):
            if any(token in signal for token in ("目标", "长期", "goal")):
                return "goal"
            return "plan"
        if any(token in signal for token in ("限制", "约束", "必须", "不能", "不要", "constraint")):
            return "constraint"
        if any(token in signal for token in ("不喜欢", "讨厌", "厌恶", "avoid", "dislike")):
            return "aversion"
        if any(token in signal for token in ("习惯", "经常", "通常", "routine", "habit")):
            return "routine"
        if any(token in signal for token in ("喜欢", "偏好", "preference")):
            return "preference"
        if any(token in signal for token in ("朋友", "家人", "同事", "客户", "person")):
            return "person_context"
        if any(token in signal for token in ("资料", "文件", "文档", "链接", "网页", "网址", "报告", "论文", "来源", "url")):
            return "resource"
        if any(token in signal for token in ("今天", "这周", "最近", "当前状态", "temporary")):
            return "temporary_state"
        return "fact"

    @classmethod
    def _memory_bigrams(cls, text):
        normalized = cls._memory_normalize_text(text)
        if not normalized:
            return set()
        if len(normalized) == 1:
            return {normalized} - _MEMORY_STOP_BIGRAMS
        return {
            normalized[i:i+2]
            for i in range(len(normalized) - 1)
            if normalized[i:i+2] not in _MEMORY_STOP_BIGRAMS
        }

    @classmethod
    def _memory_overlap_score(cls, query_text, candidate_text):
        query_terms = cls._memory_bigrams(query_text)
        return cls._memory_overlap_score_from_terms(query_terms, candidate_text)

    @classmethod
    def _memory_overlap_score_from_terms(cls, query_terms, candidate_text):
        if not query_terms:
            return 0.0
        candidate_terms = cls._memory_bigrams(candidate_text)
        if not candidate_terms:
            return 0.0
        return len(query_terms & candidate_terms) / max(1, len(query_terms))

    @staticmethod
    def _normalize_semantic_fact_state(value, default="proposed"):
        state = str(value or "").strip().lower()
        allowed = {
            "proposed",
            "confirmed",
            "ignored",
            "resolved",
            "expired",
        }
        if state in allowed:
            return state
        return default

    @classmethod
    def _normalize_memory_fact_status(cls, value, default="proposed"):
        return cls._normalize_semantic_fact_state(value, default=default)

    @staticmethod
    def _active_memory_fact_statuses():
        return {"confirmed", "proposed"}

    @classmethod
    def semantic_fact_supports_graph(cls, row):
        normalized = cls._normalize_semantic_fact_row(row)
        if normalized.get("status") not in cls._active_memory_fact_statuses():
            return False
        if cls._semantic_fact_is_expired(normalized):
            return False
        return bool(normalized.get("pinned")) or (
            cls._semantic_fact_effective_strength(normalized)
            >= FACT_STRENGTH_DORMANT_BELOW
        )

    @staticmethod
    def _normalize_semantic_fact_type(value, default="fact"):
        fact_type = str(value or "").strip().lower()
        if fact_type in {"fact", "plan"}:
            return fact_type
        return default

    @staticmethod
    def _build_semantic_fact_text(subject, predicate, value):
        return " ".join(
            part
            for part in [
                str(subject or "").strip(),
                str(predicate or "").strip(),
                str(value or "").strip(),
            ]
            if part
        ).strip()

    @classmethod
    def _build_semantic_fact_normalized_key(cls, subject, predicate, value):
        return "|".join(
            [
                cls._memory_normalize_text(normalize_self_reference(subject)),
                cls._memory_normalize_text(predicate),
                cls._memory_normalize_text(value),
            ]
        )

    @classmethod
    def _normalize_semantic_fact_entity_refs(cls, value):
        if value is None:
            raw_items = []
        elif isinstance(value, str):
            raw_items = re.split(r"[,，\n]+", value)
        elif isinstance(value, (list, tuple, set)):
            raw_items = list(value)
        else:
            raw_items = [value]

        normalized = []
        seen = set()
        for item in raw_items:
            text = normalize_self_reference(item)
            key = cls._memory_normalize_text(text)
            if not text or not key or key in seen:
                continue
            seen.add(key)
            normalized.append(text)
        return normalized

    @classmethod
    def _normalize_semantic_fact_entity_mentions(cls, value):
        if not isinstance(value, (list, tuple)):
            return []
        normalized = []
        seen = set()
        for raw in value:
            if not isinstance(raw, dict):
                continue
            name = normalize_self_reference(raw.get("name"))
            key = cls._memory_normalize_text(name)
            if not name or not key or key in seen:
                continue
            seen.add(key)
            aliases = []
            for raw_alias in raw.get("aliases") or []:
                alias = normalize_self_reference(raw_alias)
                alias_key = cls._memory_normalize_text(alias)
                if alias and alias_key and alias_key != key and alias not in aliases:
                    aliases.append(alias)
            normalized.append({
                "name": name,
                "description": str(raw.get("description") or "").strip()[:180],
                "aliases": aliases[:6],
            })
        return normalized

    @staticmethod
    def _normalize_semantic_fact_revision(value, *, default=1):
        try:
            return max(1, int(value or default))
        except (TypeError, ValueError):
            return max(1, int(default or 1))

    @classmethod
    def _normalize_source_message_refs(cls, value):
        normalized = []
        seen = set()
        for raw in value if isinstance(value, (list, tuple)) else []:
            if not isinstance(raw, dict):
                continue
            conversation_id = str(raw.get("conversation_id") or "").strip()[:160]
            message_id = str(raw.get("message_id") or raw.get("id") or "").strip()[:160]
            memory_id = str(raw.get("memory_id") or "").strip()[:160]
            role = str(raw.get("role") or "user").strip().lower()[:24]
            key = (conversation_id, message_id, memory_id, role)
            if (not message_id and not memory_id) or key in seen:
                continue
            seen.add(key)
            normalized.append({
                "conversation_id": conversation_id,
                "message_id": message_id,
                "memory_id": memory_id,
                "role": role or "user",
            })
            if len(normalized) >= 8:
                break
        return normalized

    @classmethod
    def _normalize_evidence_snapshot(cls, value):
        normalized = []
        seen = set()
        remaining = 1800
        for raw in value if isinstance(value, (list, tuple)) else []:
            if not isinstance(raw, dict) or remaining <= 0:
                continue
            text = " ".join(str(raw.get("text") or "").split()).strip()
            if not text:
                continue
            message_id = str(raw.get("message_id") or raw.get("id") or "").strip()[:160]
            memory_id = str(raw.get("memory_id") or "").strip()[:160]
            role = str(raw.get("role") or "user").strip().lower()[:24]
            key = (message_id, memory_id, role, cls._memory_normalize_text(text))
            if key in seen:
                continue
            seen.add(key)
            clipped = text[: min(600, remaining)]
            remaining -= len(clipped)
            normalized.append({
                "message_id": message_id,
                "memory_id": memory_id,
                "role": role or "user",
                "text": clipped,
            })
            if len(normalized) >= 8:
                break
        return normalized

    @staticmethod
    def _normalize_semantic_fact_source_type(value):
        normalized = str(value or "").strip().lower()
        allowed = {
            "user_message",
            "user_confirmed",
            "conversation_memory",
            "working_memory",
            "daily_consolidation",
            "episode",
            "file",
            "manual",
            "assistant_summary",
            "project_review",
            "project_event",
            "inferred",
        }
        return normalized if normalized in allowed else ""

    @classmethod
    def _extract_source_episode_ids(cls, source_ref):
        raw = str(source_ref or "").strip()
        if not raw:
            return []
        episode_ids = []
        for part in re.split(r"[|,，\s]+", raw):
            token = str(part or "").strip()
            if not token.startswith("episode:"):
                continue
            episode_id = token.split(":", 1)[1].strip()
            if episode_id:
                episode_ids.append(episode_id)
        return cls._normalize_semantic_fact_entity_refs(episode_ids)

    @staticmethod
    def _normalize_semantic_fact_evidence_level(value):
        normalized = str(value or "").strip().lower()
        if normalized in {"confirmed", "stated", "inferred", "weak"}:
            return normalized
        return "stated"

    @staticmethod
    def _normalize_semantic_fact_evidence_origin(value, *, source_type=""):
        normalized = str(value or "").strip().lower()
        if normalized in {"user", "assistant", "external", "manual"}:
            return normalized
        source = str(source_type or "").strip().lower()
        if source in {"assistant", "assistant_summary", "conversation_memory"}:
            return "assistant"
        if source in {"file", "web", "external", "import", "ocr"}:
            return "external"
        if source in {"manual", "user_confirmed"}:
            return "manual"
        if source == "daily_consolidation":
            return "assistant"
        return "user"

    @staticmethod
    def _normalize_semantic_fact_memory_domain(
        value,
        *,
        memory_role="",
        source_type="",
        source_ref="",
    ):
        role = str(memory_role or "").strip().lower()
        raw = str(value or "").strip().lower()
        if raw in {"life", "work"} and role in {
            "preference", "constraint", "routine", "aversion", "practice"
        }:
            return DOMAIN_PREFERENCE
        # An explicitly supplied domain is authoritative.  Role heuristics such
        # as "the text mentions 报告" must not turn a preference into resource.
        domain = normalize_domain(value)
        if domain:
            return domain
        if role == "resource":
            return DOMAIN_RESOURCE
        if role in {"preference", "constraint", "routine", "aversion", "practice"}:
            return DOMAIN_PREFERENCE
        source = str(source_type or "").strip().lower()
        ref = str(source_ref or "").strip().lower()
        if source == "life_capture" or ref.startswith(("life_event:", "life_day:")):
            if role in {"preference", "constraint", "routine", "aversion"}:
                return DOMAIN_PREFERENCE
            return DOMAIN_EVENT
        return ""

    @classmethod
    def _stronger_evidence_level(cls, left, right):
        rank = {
            "weak": 0,
            "inferred": 1,
            "stated": 2,
            "confirmed": 3,
        }
        left_norm = cls._normalize_semantic_fact_evidence_level(left)
        right_norm = cls._normalize_semantic_fact_evidence_level(right)
        return right_norm if rank.get(right_norm, 0) > rank.get(left_norm, 0) else left_norm

    @staticmethod
    def _normalize_fact_strength(value, *, evidence_level="stated", status="proposed"):
        """Base strength before the read-time forgetting curve.

        Confirmed/user-stated facts start high; inferred and weak candidates
        start lower so they fade sooner if never reinforced.
        """
        default = {
            "confirmed": 1.0,
            "stated": 0.9,
            "inferred": 0.65,
            "weak": 0.4,
        }.get(str(evidence_level or "").strip().lower(), 0.9)
        if str(status or "").strip().lower() == "confirmed":
            default = max(default, 0.95)
        try:
            parsed = float(value)
        except (TypeError, ValueError):
            parsed = default
        return round(max(FACT_STRENGTH_FLOOR, min(1.0, parsed)), 4)

    @staticmethod
    def _normalize_fact_count(value):
        try:
            return max(0, int(value or 0))
        except (TypeError, ValueError):
            return 0

    @classmethod
    def _semantic_fact_effective_strength(cls, row):
        """Current strength = base × exponential decay since last touch.

        Pinned facts never fade.  Decay is intentionally non-destructive: a
        dormant fact stays retrievable, it just stops being injected into task
        context and ranks lower.
        """
        normalized = cls._normalize_semantic_fact_row(row)
        base = float(normalized.get("strength_base") or FACT_STRENGTH_FLOOR)
        if normalized.get("pinned"):
            return round(max(base, 0.9), 4)
        anchor = (
            normalized.get("last_reinforced_at")
            or normalized.get("last_observed_at")
            or normalized.get("valid_at")
            or normalized.get("created_at")
            or normalized.get("updated_at")
        )
        parsed = cls._parse_memory_timestamp(anchor)
        if parsed is None:
            days = 0.0
        else:
            now = datetime.now(parsed.tzinfo) if parsed.tzinfo else datetime.now()
            days = max(0.0, (now - parsed).total_seconds() / 86400.0)
        decayed = base * (0.5 ** (days / FACT_STRENGTH_HALF_LIFE_DAYS))
        return round(max(FACT_STRENGTH_FLOOR, min(1.0, decayed)), 4)

    @classmethod
    def _normalize_semantic_fact_row(cls, row):
        if isinstance(row, dict) and row.get("__memory_normalized") is True:
            # Older cached rows predate the strength fields; fill them once
            # instead of returning a shape without the new metadata.
            if (
                "strength_base" in row
                and "reinforcement_count" in row
                and "pinned" in row
                and "revision" in row
                and "projection_revision" in row
                and "projection_status" in row
            ):
                return row
            row = dict(row)
        source_doc_id = getattr(row, "doc_id", None)
        normalized = dict(row or {})
        subject = normalize_self_reference(normalized.get("subject"))
        predicate = str(normalized.get("predicate") or "").strip()
        value = str(normalized.get("value") or "").strip()
        fact_type = cls._normalize_semantic_fact_type(
            normalized.get("fact_type") or normalized.get("type"),
            default="fact",
        )
        status = cls._normalize_memory_fact_status(
            normalized.get("status") or normalized.get("state"),
            default="proposed",
        )
        if fact_type != "plan" and status == "resolved":
            status = "proposed"
        normalized["subject"] = subject
        normalized["predicate"] = predicate
        normalized["value"] = value
        normalized["fact_type"] = fact_type
        normalized["status"] = status
        normalized["state"] = status
        normalized_key = (
            cls._build_semantic_fact_normalized_key(subject, predicate, value)
            if subject and predicate and value
            else str(normalized.get("normalized_key") or "").strip()
        )
        normalized["normalized_key"] = normalized_key
        normalized["content_hash"] = cls._memory_hash(normalized_key)
        memory_id = str(normalized.get("memory_id") or "").strip()
        if not memory_id and normalized_key:
            identity_source = f"{normalized_key}|{source_doc_id or normalized.get('id') or ''}"
            memory_id = str(uuid.uuid5(_MEMORY_ID_NAMESPACE, identity_source))
        normalized["memory_id"] = memory_id
        normalized["entity_refs"] = cls._normalize_semantic_fact_entity_refs(
            normalized.get("entity_refs")
        )
        normalized["entity_mentions"] = cls._normalize_semantic_fact_entity_mentions(
            normalized.get("entity_mentions")
        )
        if normalized["entity_mentions"]:
            normalized["entity_refs"] = cls._merge_semantic_fact_lists(
                normalized["entity_refs"],
                [item["name"] for item in normalized["entity_mentions"]],
            )
        normalized["text"] = str(
            normalized.get("text")
            or cls._build_semantic_fact_text(subject, predicate, value)
        ).strip()
        normalized["memory_role"] = cls._infer_semantic_fact_memory_role(
            normalized.get("memory_role"),
            fact_type=fact_type,
            predicate=predicate,
            text=normalized["text"],
        )
        normalized["memory_domain"] = cls._normalize_semantic_fact_memory_domain(
            normalized.get("memory_domain"),
            memory_role=normalized.get("memory_role"),
            source_type=normalized.get("source_type"),
            source_ref=normalized.get("source_ref"),
        )
        normalized["subcategory"] = normalize_subcategory(
            normalized.get("subcategory") or normalized.get("memory_role"),
            domain=normalized["memory_domain"],
        ) or default_subcategory(normalized["memory_domain"])
        if normalized["subcategory"] and (
            not normalized.get("memory_role")
            or normalized.get("memory_domain") == DOMAIN_PREFERENCE
        ):
            normalized["memory_role"] = normalized["subcategory"]
        normalized["resource_locator"] = str(normalized.get("resource_locator") or "").strip()[:500]
        normalized["stability"] = str(normalized.get("stability") or "").strip().lower()
        normalized["observed_at"] = str(normalized.get("observed_at") or "").strip()
        normalized["last_observed_at"] = str(
            normalized.get("last_observed_at")
            or normalized.get("observed_at")
            or normalized.get("updated_at")
            or ""
        ).strip()
        normalized["valid_at"] = str(
            normalized.get("valid_at") or normalized.get("observed_at") or ""
        ).strip()
        normalized["invalid_at"] = str(normalized.get("invalid_at") or "").strip()
        normalized["source_type"] = cls._normalize_semantic_fact_source_type(
            normalized.get("source_type")
        )
        normalized["source_ref"] = str(normalized.get("source_ref") or "").strip()
        normalized["source_message_refs"] = cls._normalize_source_message_refs(
            normalized.get("source_message_refs")
        )
        normalized["evidence_snapshot"] = cls._normalize_evidence_snapshot(
            normalized.get("evidence_snapshot")
        )
        normalized["source_episode_ids"] = cls._normalize_semantic_fact_entity_refs(
            normalized.get("source_episode_ids")
        ) or cls._extract_source_episode_ids(normalized.get("source_ref"))
        normalized["evidence_text"] = str(normalized.get("evidence_text") or "").strip()[:180]
        normalized["evidence_level"] = cls._normalize_semantic_fact_evidence_level(
            normalized.get("evidence_level")
        )
        normalized["evidence_origin"] = cls._normalize_semantic_fact_evidence_origin(
            normalized.get("evidence_origin"),
            source_type=normalized.get("source_type"),
        )
        normalized["expired_by_memory_id"] = str(
            normalized.get("expired_by_memory_id") or ""
        ).strip()
        normalized["strength_base"] = cls._normalize_fact_strength(
            normalized.get("strength_base"),
            evidence_level=normalized["evidence_level"],
            status=status,
        )
        try:
            normalized["reinforcement_count"] = max(
                0,
                int(normalized.get("reinforcement_count") or 0),
            )
        except (TypeError, ValueError):
            normalized["reinforcement_count"] = 0
        normalized["last_reinforced_at"] = str(
            normalized.get("last_reinforced_at") or ""
        ).strip()
        normalized["pinned"] = bool(normalized.get("pinned"))
        normalized["projection_mode"] = str(
            normalized.get("projection_mode") or ""
        ).strip().lower()
        if normalized.get("memory_domain") == DOMAIN_PREFERENCE and not normalized["projection_mode"]:
            normalized["projection_mode"] = "disabled"
        had_projection_revision = "projection_revision" in normalized
        had_projection_status = "projection_status" in normalized
        normalized["revision"] = cls._normalize_semantic_fact_revision(
            normalized.get("revision"), default=1
        )
        try:
            normalized["projection_revision"] = max(
                0,
                int(
                    normalized.get("projection_revision")
                    if had_projection_revision
                    else normalized["revision"]
                ),
            )
        except (TypeError, ValueError):
            normalized["projection_revision"] = 0
        projection_status = str(normalized.get("projection_status") or "").strip().lower()
        if projection_status not in {"pending", "ready", "failed", "disabled"}:
            projection_status = (
                "disabled"
                if normalized["projection_mode"] == "disabled"
                else ("ready" if not had_projection_status else "pending")
            )
        normalized["projection_status"] = projection_status
        normalized["reextract_entities"] = bool(normalized.get("reextract_entities"))
        normalized["created_at"] = str(normalized.get("created_at") or "").strip()
        normalized["updated_at"] = str(normalized.get("updated_at") or "").strip()
        normalized["__memory_normalized"] = True
        slot_key = cls._build_semantic_fact_slot_key(normalized)
        normalized["slot_key"] = slot_key
        normalized["slot_hash"] = cls._memory_hash(slot_key)
        return normalized

    @classmethod
    def _project_semantic_fact_row(cls, row, *, doc_id=None, score=None, matched_entity_refs=None):
        normalized = cls._normalize_semantic_fact_row(row)
        effective_strength = cls._semantic_fact_effective_strength(normalized)
        payload = {
            "memory_id": normalized.get("memory_id") or "",
            "normalized_key": str(normalized.get("normalized_key") or "").strip(),
            "content_hash": normalized.get("content_hash") or "",
            "slot_key": normalized.get("slot_key") or "",
            "slot_hash": normalized.get("slot_hash") or "",
            "subject": str(normalized.get("subject") or "").strip(),
            "predicate": str(normalized.get("predicate") or "").strip(),
            "value": str(normalized.get("value") or "").strip(),
            "text": normalized["text"],
            "fact_type": normalized["fact_type"],
            "status": normalized["status"],
            "state": normalized["status"],
            "memory_role": normalized.get("memory_role") or "",
            "memory_domain": normalized.get("memory_domain") or "",
            "subcategory": normalized.get("subcategory") or "",
            "resource_locator": normalized.get("resource_locator") or "",
            "stability": normalized.get("stability") or "",
            "entity_refs": list(normalized.get("entity_refs") or []),
            "entity_mentions": list(normalized.get("entity_mentions") or []),
            "observed_at": normalized.get("observed_at") or "",
            "last_observed_at": normalized.get("last_observed_at") or "",
            "valid_at": normalized.get("valid_at") or "",
            "invalid_at": normalized.get("invalid_at") or "",
            "source_type": normalized.get("source_type") or "",
            "source_ref": normalized.get("source_ref") or "",
            "source_episode_ids": list(normalized.get("source_episode_ids") or []),
            "evidence_text": normalized.get("evidence_text") or "",
            "evidence_level": normalized.get("evidence_level") or "stated",
            "evidence_origin": normalized.get("evidence_origin") or "user",
            "expired_by_memory_id": normalized.get("expired_by_memory_id") or "",
            "strength": effective_strength,
            "strength_base": normalized.get("strength_base") or 0.0,
            "reinforcement_count": int(normalized.get("reinforcement_count") or 0),
            "last_reinforced_at": normalized.get("last_reinforced_at") or "",
            "pinned": bool(normalized.get("pinned")),
            "revision": int(normalized.get("revision") or 1),
            "projection_revision": int(normalized.get("projection_revision") or 0),
            "projection_status": normalized.get("projection_status") or "pending",
            "dormant": effective_strength < FACT_STRENGTH_DORMANT_BELOW,
            "created_at": normalized.get("created_at") or "",
            "updated_at": normalized["updated_at"],
        }
        if doc_id is not None:
            payload["id"] = doc_id
        if score is not None:
            payload["score"] = score
        if matched_entity_refs is not None:
            payload["matched_entity_refs"] = list(matched_entity_refs)
        return payload

    @classmethod
    def _should_skip_semantic_fact(cls, row):
        normalized = cls._normalize_semantic_fact_row(row)
        status = normalized["status"]
        if status in {"ignored", "expired"}:
            return True
        fact_type = normalized["fact_type"]
        if status == "resolved" and fact_type == "plan":
            return True
        if cls._semantic_fact_is_expired(normalized):
            return True
        return False

    @classmethod
    def _semantic_fact_state_bonus(cls, row):
        state = cls._normalize_semantic_fact_row(row)["status"]
        bonuses = {
            "confirmed": 0.08,
            "proposed": -0.02,
            "resolved": -0.04,
            "expired": -1.0,
            "ignored": -1.0,
        }
        return bonuses.get(state, 0.0)

    @classmethod
    def _semantic_fact_evidence_bonus(cls, row):
        normalized = cls._normalize_semantic_fact_row(row)
        level = normalized.get("evidence_level") or "stated"
        source_type = normalized.get("source_type") or ""
        evidence_origin = normalized.get("evidence_origin") or "user"
        level_bonus = {
            "confirmed": 0.08,
            "stated": 0.04,
            "inferred": -0.01,
            "weak": -0.05,
        }.get(level, 0.0)
        source_bonus = {
            "user_confirmed": 0.06,
            "user_message": 0.04,
            "working_memory": 0.02,
            "daily_consolidation": 0.01,
            "manual": 0.04,
            "file": 0.01,
            "assistant_summary": -0.03,
            "conversation_memory": -0.03,
            "inferred": -0.04,
        }.get(source_type, 0.0)
        origin_bonus = {
            "manual": 0.06,
            "user": 0.04,
            "assistant": -0.08,
            "external": -0.06,
        }.get(evidence_origin, 0.0)
        return level_bonus + source_bonus + origin_bonus

    @classmethod
    def _semantic_fact_recency_bonus(cls, row):
        effective_dt = cls._semantic_fact_effective_datetime(row)
        if not effective_dt:
            return 0.0
        now = datetime.now(effective_dt.tzinfo) if effective_dt.tzinfo else datetime.now()
        delta_days = max(0.0, (now - effective_dt).total_seconds() / 86400.0)
        return max(0.0, 1.0 - min(delta_days / 30.0, 1.0))

    @classmethod
    def _semantic_fact_sort_key(cls, row):
        normalized = cls._normalize_semantic_fact_row(row)
        state = normalized["status"]
        state_rank = {
            "confirmed": 3,
            "proposed": 2,
            "resolved": 1,
            "expired": 0,
            "ignored": 0,
        }.get(state, 0)
        return (
            state_rank,
            cls._semantic_fact_effective_sort_text(normalized),
            normalized.get("updated_at") or "",
        )

    @staticmethod
    def _parse_memory_timestamp(value):
        raw = str(value or "").strip()
        if not raw:
            return None
        raw = raw.replace("Z", "+00:00")
        try:
            return datetime.fromisoformat(raw)
        except Exception:
            pass
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
            try:
                return datetime.strptime(raw, fmt)
            except Exception:
                continue
        return None

    @classmethod
    def _semantic_fact_effective_datetime(cls, row):
        normalized = cls._normalize_semantic_fact_row(row)
        return (
            cls._parse_memory_timestamp(normalized.get("valid_at"))
            or cls._parse_memory_timestamp(normalized.get("observed_at"))
            or cls._parse_memory_timestamp(normalized.get("updated_at"))
        )

    @classmethod
    def _semantic_fact_invalid_datetime(cls, row):
        normalized = cls._normalize_semantic_fact_row(row)
        return cls._parse_memory_timestamp(normalized.get("invalid_at"))

    @classmethod
    def _semantic_fact_event_datetime(cls, row):
        normalized = cls._normalize_semantic_fact_row(row)
        return (
            cls._parse_memory_timestamp(normalized.get("observed_at"))
            or cls._parse_memory_timestamp(normalized.get("updated_at"))
        )

    @classmethod
    def _semantic_fact_effective_sort_text(cls, row):
        normalized = cls._normalize_semantic_fact_row(row)
        return str(
            normalized.get("valid_at")
            or normalized.get("observed_at")
            or normalized.get("updated_at")
            or ""
        ).strip()

    @classmethod
    def _semantic_fact_age_days(cls, row):
        effective_dt = cls._semantic_fact_effective_datetime(row)
        if not effective_dt:
            return 0.0
        now = datetime.now(effective_dt.tzinfo) if effective_dt.tzinfo else datetime.now()
        return max(0.0, (now - effective_dt).total_seconds() / 86400.0)

    @classmethod
    def _semantic_fact_is_expired(cls, row):
        normalized = cls._normalize_semantic_fact_row(row)
        invalid_at = cls._semantic_fact_invalid_datetime(normalized)
        if invalid_at:
            now = datetime.now(invalid_at.tzinfo) if invalid_at.tzinfo else datetime.now()
            if invalid_at <= now:
                return True
        role = str(normalized.get("memory_role") or "").strip().lower()
        stability = str(normalized.get("stability") or "").strip().lower()
        age_days = cls._semantic_fact_age_days(normalized)
        if role == "temporary_state" or stability == "temporary":
            return age_days > 7.0
        return False

    @staticmethod
    def _semantic_fact_value_looks_scalar(value):
        text = str(value or "").strip().lower()
        if not text:
            return False
        if _SEMANTIC_SCALAR_VALUE_RE.search(text):
            return True
        return text in {
            "是",
            "不是",
            "可以",
            "不可以",
            "能",
            "不能",
            "需要",
            "不需要",
            "有",
            "没有",
        }

    @classmethod
    def _semantic_fact_looks_single_slot(cls, role, predicate, value, text):
        del role
        predicate_text = str(predicate or "").strip().lower()
        full_text = " ".join(
            part for part in [predicate_text, str(text or "").strip().lower()] if part
        )
        if any(token in full_text for token in _SEMANTIC_SLOT_PREDICATE_KEYWORDS):
            return True
        return cls._semantic_fact_value_looks_scalar(value)

    @classmethod
    def _build_semantic_fact_slot_key(cls, row):
        normalized = cls._normalize_semantic_fact_row(row)
        fact_type = normalized["fact_type"]
        role = str(normalized.get("memory_role") or fact_type or "").strip().lower()
        subject_key = cls._memory_normalize_text(normalized.get("subject"))
        predicate_key = cls._memory_normalize_text(normalized.get("predicate"))
        value_key = cls._memory_normalize_text(normalized.get("value"))
        ref_keys = [
            cls._memory_normalize_text(item)
            for item in (normalized.get("entity_refs") or [])
            if str(item or "").strip()
        ]
        ref_key = "|".join(sorted(ref_keys))

        if fact_type == "plan":
            if role == "goal":
                return f"goal|{subject_key}|{predicate_key or value_key}"
            return ""

        if role == "temporary_state" or normalized.get("stability") == "temporary":
            return f"temporary_state|{subject_key}|{predicate_key or value_key[:24]}"

        if role == "goal":
            return f"goal|{subject_key}|{predicate_key or value_key[:24]}"

        if role in {"constraint", "preference", "routine", "aversion", "practice", "person_context", "resource"}:
            generic_predicate = (
                predicate_key in _GENERIC_SLOT_PREDICATES
                or len(predicate_key) <= 3
            )
            # Generic predicates ("偏好"/"约束") need the value in the slot;
            # otherwise two unrelated preferences that mention only 用户 would
            # expire each other.  Specific predicates keep the lighter slot.
            if generic_predicate:
                return f"{role}|{subject_key}|{predicate_key}|{ref_key}|{value_key[:32]}"
            if ref_key:
                return f"{role}|{subject_key}|{predicate_key}|{ref_key}"
            if cls._semantic_fact_looks_single_slot(
                role,
                normalized.get("predicate"),
                normalized.get("value"),
                normalized.get("text"),
            ):
                return f"{role}|{subject_key}|{predicate_key or value_key[:24]}"
        return ""

    @classmethod
    def _semantic_fact_resolution_sort_key(cls, row):
        normalized = cls._normalize_semantic_fact_row(row)
        state_rank = {
            "confirmed": 3,
            "proposed": 2,
            "resolved": 1,
            "expired": 0,
            "ignored": 0,
        }.get(normalized["status"], 0)
        return (
            state_rank,
            cls._semantic_fact_effective_sort_text(normalized),
            normalized.get("updated_at") or "",
        )

    @classmethod
    def _collapse_semantic_fact_slots(cls, rows):
        """Keep one winner per exact key and per conflict slot; drop ignored/expired."""
        by_exact = {}
        keyless = []

        def _better(a, b):
            # True if a should replace b
            return cls._semantic_fact_resolution_sort_key(a) > cls._semantic_fact_resolution_sort_key(b)

        for row in rows or []:
            if cls._should_skip_semantic_fact(row):
                continue
            normalized = cls._normalize_semantic_fact_row(row)
            doc_id = getattr(row, "doc_id", None) or normalized.get("id") or normalized.get("__doc_id")
            normalized["__doc_id"] = doc_id
            exact_key = str(normalized.get("normalized_key") or "").strip()
            if exact_key:
                prev = by_exact.get(exact_key)
                if prev is None or _better(normalized, prev):
                    by_exact[exact_key] = normalized
                continue
            keyless.append(normalized)

        # Exact-key collapse must happen first, but those winners must still be
        # evaluated by slot. The previous implementation continued after the
        # exact key and therefore never collapsed normal (keyed) facts by slot.
        by_slot = {}
        passthrough = []
        for normalized in list(by_exact.values()) + keyless:
            slot = cls._build_semantic_fact_slot_key(normalized)
            if slot:
                prev = by_slot.get(slot)
                if prev is None or _better(normalized, prev):
                    by_slot[slot] = normalized
                continue
            passthrough.append(normalized)

        merged = {}
        for item in list(by_slot.values()) + passthrough:
            kid = str(item.get("__doc_id") or item.get("normalized_key") or id(item))
            prev = merged.get(kid)
            if prev is None or _better(item, prev):
                merged[kid] = item
        return list(merged.values())

    @classmethod
    def _semantic_fact_searchable_text(cls, row):
        normalized = cls._normalize_semantic_fact_row(row)
        return " ".join(
            part
            for part in [
                str(normalized.get("text") or ""),
                str(normalized.get("subject") or ""),
                str(normalized.get("predicate") or ""),
                str(normalized.get("value") or ""),
                str(normalized.get("memory_role") or ""),
                str(normalized.get("memory_domain") or ""),
                str(normalized.get("resource_locator") or ""),
                str(normalized.get("fact_type") or ""),
                " ".join(
                    str(item)
                    for item in (normalized.get("entity_refs") or [])
                    if str(item).strip()
                ),
            ]
            if str(part or "").strip()
        )

    @staticmethod
    def _semantic_fact_filter_values(value):
        if value is None:
            return []
        if isinstance(value, str):
            return [part.strip() for part in re.split(r"[,，\s]+", value) if part.strip()]
        if isinstance(value, (list, tuple, set)):
            return list(value)
        return [value]

    @classmethod
    def _semantic_fact_allowed_predicates(cls, predicates):
        return {
            cls._normalize_semantic_fact_type(item, default=str(item).strip().lower())
            for item in cls._semantic_fact_filter_values(predicates)
            if str(item).strip()
        }

    @classmethod
    def _semantic_fact_allowed_statuses(cls, statuses):
        return {
            cls._normalize_memory_fact_status(item, default="")
            for item in cls._semantic_fact_filter_values(statuses)
            if str(item).strip()
        }

    @classmethod
    def _semantic_fact_allowed_types(cls, fact_types):
        return {
            cls._normalize_semantic_fact_type(item, default=str(item).strip().lower())
            for item in cls._semantic_fact_filter_values(fact_types)
            if str(item).strip()
        }

    @classmethod
    def _semantic_fact_matches_time_scope(cls, row, time_scope):
        scope = str(time_scope or "").strip().lower()
        if not scope:
            return True
        normalized = cls._normalize_semantic_fact_row(row)
        effective_dt = cls._semantic_fact_effective_datetime(normalized)
        if effective_dt:
            now = datetime.now(effective_dt.tzinfo) if effective_dt.tzinfo else datetime.now()
            if scope == "today":
                return effective_dt.date() == now.date()
            if scope == "yesterday":
                return effective_dt.date() == (now.date() - timedelta(days=1))
            if scope == "last_week":
                return effective_dt >= now - timedelta(days=7)
            if scope == "last_month":
                return effective_dt >= now - timedelta(days=30)
            if re.match(r"^\d{4}-\d{2}-\d{2}$", scope):
                return effective_dt.date().isoformat() == scope

        time_text = " ".join(
            str(normalized.get(key) or "")
            for key in ("valid_at", "observed_at", "updated_at", "text")
        ).lower()
        return bool(scope and scope in time_text)

    @classmethod
    def _semantic_fact_matches_filters(
        cls,
        row,
        *,
        allowed_predicates=None,
        allowed_fact_types=None,
        allowed_statuses=None,
        allowed_domains=None,
        allowed_subcategories=None,
        time_scope="",
        include_inactive=False,
    ):
        normalized = cls._normalize_semantic_fact_row(row)
        status = normalized["status"]
        if allowed_statuses:
            if status not in allowed_statuses:
                return False
            if status in cls._active_memory_fact_statuses() and cls._semantic_fact_is_expired(normalized):
                return False
        elif not include_inactive and cls._should_skip_semantic_fact(normalized):
            return False

        if allowed_fact_types and normalized["fact_type"] not in allowed_fact_types:
            return False

        if allowed_domains:
            domain = str(normalized.get("memory_domain") or "").strip().lower()
            if domain not in allowed_domains:
                return False

        if allowed_subcategories:
            subcategory = str(
                normalized.get("subcategory") or normalized.get("memory_role") or ""
            ).strip().lower()
            if subcategory not in allowed_subcategories:
                return False

        if allowed_predicates:
            predicate = str(normalized.get("predicate") or "").strip().lower()
            role = str(normalized.get("memory_role") or "").strip().lower()
            fact_type = normalized["fact_type"]
            if (
                fact_type not in allowed_predicates
                and predicate not in allowed_predicates
                and role not in allowed_predicates
            ):
                return False

        return cls._semantic_fact_matches_time_scope(normalized, time_scope)

    @staticmethod
    def _latest_non_empty_timestamp(left, right):
        left_text = str(left or "").strip()
        right_text = str(right or "").strip()
        if not left_text:
            return right_text
        if not right_text:
            return left_text
        return max(left_text, right_text)

    @staticmethod
    def _earliest_non_empty_timestamp(left, right):
        left_text = str(left or "").strip()
        right_text = str(right or "").strip()
        if not left_text:
            return right_text
        if not right_text:
            return left_text
        return min(left_text, right_text)

    @classmethod
    def _merge_semantic_fact_lists(cls, left, right):
        merged = []
        seen = set()
        for item in cls._semantic_fact_filter_values(left) + cls._semantic_fact_filter_values(right):
            text = normalize_self_reference(item)
            key = cls._memory_normalize_text(text)
            if not text or not key or key in seen:
                continue
            seen.add(key)
            merged.append(text)
        return merged

    @classmethod
    def _merge_semantic_fact_mentions(cls, left, right):
        merged = {}
        for item in cls._normalize_semantic_fact_entity_mentions(left) + cls._normalize_semantic_fact_entity_mentions(right):
            key = cls._memory_normalize_text(item.get("name"))
            previous = merged.get(key, {})
            merged[key] = {
                "name": item.get("name") or previous.get("name") or "",
                "description": item.get("description") or previous.get("description") or "",
                "aliases": cls._merge_semantic_fact_lists(
                    previous.get("aliases"), item.get("aliases")
                ),
            }
        return list(merged.values())

    @classmethod
    def _build_memory_fact_payload(cls, fact, *, now_iso=None, existing=None):
        if not isinstance(fact, dict):
            return None
        now_iso = now_iso or datetime.now().isoformat()
        existing_row = cls._normalize_semantic_fact_row(existing) if existing else {}

        subject = normalize_self_reference(fact.get("subject") if "subject" in fact else existing_row.get("subject"))
        predicate = str(fact.get("predicate") if "predicate" in fact else existing_row.get("predicate") or "").strip()
        value = str(fact.get("value") if "value" in fact else existing_row.get("value") or "").strip()
        fact_type = cls._normalize_semantic_fact_type(
            fact.get("fact_type") or fact.get("type") or existing_row.get("fact_type"),
            default=existing_row.get("fact_type") or "fact",
        )
        status = cls._normalize_memory_fact_status(
            fact.get("status") or fact.get("state") or existing_row.get("status"),
            default=existing_row.get("status") or "proposed",
        )
        if fact_type != "plan" and status == "resolved":
            status = "proposed"

        if not subject or not predicate or not value:
            return None

        text = str(
            fact.get("text")
            if "text" in fact
            else existing_row.get("text")
            or cls._build_semantic_fact_text(subject, predicate, value)
        ).strip()
        if not text:
            text = cls._build_semantic_fact_text(subject, predicate, value)

        incoming_refs = cls._normalize_semantic_fact_entity_refs(
            fact.get("entity_refs") if "entity_refs" in fact else existing_row.get("entity_refs")
        )
        incoming_mentions = cls._normalize_semantic_fact_entity_mentions(
            fact.get("entity_mentions")
            if "entity_mentions" in fact
            else existing_row.get("entity_mentions")
        )
        incoming_refs = cls._merge_semantic_fact_lists(
            incoming_refs,
            [item["name"] for item in incoming_mentions],
        )
        if subject:
            incoming_refs = cls._merge_semantic_fact_lists([subject], incoming_refs)

        source_ref = str(
            fact.get("source_ref") if "source_ref" in fact else existing_row.get("source_ref") or ""
        ).strip()
        source_episode_ids = cls._normalize_semantic_fact_entity_refs(
            fact.get("source_episode_ids") if "source_episode_ids" in fact else existing_row.get("source_episode_ids")
        ) or cls._extract_source_episode_ids(source_ref)
        source_message_refs = cls._normalize_source_message_refs(
            fact.get("source_message_refs")
            if "source_message_refs" in fact
            else existing_row.get("source_message_refs")
        )
        evidence_snapshot = cls._normalize_evidence_snapshot(
            fact.get("evidence_snapshot")
            if "evidence_snapshot" in fact
            else existing_row.get("evidence_snapshot")
        )

        observed_at = str(
            fact.get("observed_at") if "observed_at" in fact else existing_row.get("observed_at") or ""
        ).strip()
        last_observed_at = str(
            fact.get("last_observed_at")
            if "last_observed_at" in fact
            else existing_row.get("last_observed_at")
            or observed_at
            or now_iso
        ).strip()
        valid_at = str(
            fact.get("valid_at") if "valid_at" in fact else existing_row.get("valid_at") or observed_at or now_iso
        ).strip()

        memory_role = cls._infer_semantic_fact_memory_role(
            fact.get("memory_role") if "memory_role" in fact else existing_row.get("memory_role"),
            fact_type=fact_type,
            predicate=predicate,
            text=text,
        )
        source_type = cls._normalize_semantic_fact_source_type(
            fact.get("source_type") if "source_type" in fact else existing_row.get("source_type")
        )
        evidence_origin = cls._normalize_semantic_fact_evidence_origin(
            fact.get("evidence_origin") if "evidence_origin" in fact else existing_row.get("evidence_origin"),
            source_type=source_type,
        )
        evidence_level = cls._normalize_semantic_fact_evidence_level(
            fact.get("evidence_level") if "evidence_level" in fact else existing_row.get("evidence_level")
        )
        memory_domain = cls._normalize_semantic_fact_memory_domain(
            fact.get("memory_domain") if "memory_domain" in fact else existing_row.get("memory_domain"),
            memory_role=memory_role,
            source_type=source_type,
            source_ref=source_ref,
        )
        subcategory = normalize_subcategory(
            fact.get("subcategory")
            if "subcategory" in fact
            else existing_row.get("subcategory") or memory_role,
            domain=memory_domain,
        ) or default_subcategory(memory_domain)
        if subcategory and (
            not memory_role or memory_domain == DOMAIN_PREFERENCE
        ):
            memory_role = subcategory
        resource_locator = str(
            fact.get("resource_locator")
            if "resource_locator" in fact
            else existing_row.get("resource_locator")
            or ""
        ).strip()[:500]
        projection_mode = str(
            fact.get("projection_mode")
            if "projection_mode" in fact
            else existing_row.get("projection_mode")
            or ""
        ).strip().lower()
        if memory_domain == DOMAIN_PREFERENCE and not projection_mode:
            # Preferences are guidance text, not graph assertions.  Keeping
            # them out of the entity/relation projection avoids project/task
            # entities leaking into the fact graph.
            projection_mode = "disabled"
        if (
            memory_role in {"constraint", "preference", "routine", "aversion", "practice", "person_context"}
            and evidence_origin in {"assistant", "external"}
            and status not in {"ignored", "resolved", "expired"}
        ):
            status = "proposed"
            evidence_level = "weak"

        payload = {
            "memory_id": str(
                fact.get("memory_id")
                if "memory_id" in fact
                else existing_row.get("memory_id")
                or uuid.uuid4()
            ).strip(),
            "normalized_key": cls._build_semantic_fact_normalized_key(subject, predicate, value),
            "subject": subject,
            "predicate": predicate,
            "value": value,
            "text": text,
            "fact_type": fact_type,
            "status": status,
            "state": status,
            "memory_role": memory_role,
            "memory_domain": memory_domain,
            "subcategory": subcategory,
            "resource_locator": resource_locator,
            "stability": str(
                fact.get("stability") if "stability" in fact else existing_row.get("stability") or ""
            ).strip().lower(),
            "entity_refs": incoming_refs,
            "entity_mentions": incoming_mentions,
            "observed_at": observed_at,
            "last_observed_at": last_observed_at,
            "valid_at": valid_at,
            "invalid_at": str(
                fact.get("invalid_at") if "invalid_at" in fact else existing_row.get("invalid_at") or ""
            ).strip(),
            "source_type": source_type,
            "source_ref": source_ref,
            "source_episode_ids": source_episode_ids,
            "source_message_refs": source_message_refs,
            "evidence_snapshot": evidence_snapshot,
            "evidence_text": str(
                fact.get("evidence_text") if "evidence_text" in fact else existing_row.get("evidence_text") or ""
            ).strip()[:180],
            "evidence_level": evidence_level,
            "evidence_origin": evidence_origin,
            "expired_by_memory_id": str(
                fact.get("expired_by_memory_id")
                if "expired_by_memory_id" in fact
                else existing_row.get("expired_by_memory_id")
                or ""
            ).strip(),
            "strength_base": cls._normalize_fact_strength(
                fact.get("strength_base")
                if "strength_base" in fact
                else existing_row.get("strength_base"),
                evidence_level=evidence_level,
                status=status,
            ),
            "reinforcement_count": cls._normalize_fact_count(
                fact.get("reinforcement_count")
                if "reinforcement_count" in fact
                else existing_row.get("reinforcement_count")
            ),
            "last_reinforced_at": str(
                fact.get("last_reinforced_at")
                if "last_reinforced_at" in fact
                else existing_row.get("last_reinforced_at")
                or ""
            ).strip(),
            "pinned": bool(
                fact.get("pinned")
                if "pinned" in fact
                else existing_row.get("pinned")
            ),
            "projection_mode": projection_mode,
            "revision": cls._normalize_semantic_fact_revision(
                fact.get("revision")
                if "revision" in fact
                else existing_row.get("revision"),
                default=1,
            ),
            "projection_revision": cls._normalize_fact_count(
                fact.get("projection_revision")
                if "projection_revision" in fact
                else existing_row.get("projection_revision")
            ),
            "projection_status": str(
                fact.get("projection_status")
                if "projection_status" in fact
                else existing_row.get("projection_status")
                or ("disabled" if projection_mode == "disabled" else "pending")
            ).strip().lower(),
            "reextract_entities": bool(
                fact.get("reextract_entities")
                if "reextract_entities" in fact
                else existing_row.get("reextract_entities")
            ),
            "created_at": str(existing_row.get("created_at") or fact.get("created_at") or now_iso).strip(),
            "updated_at": now_iso,
        }
        normalized_payload = cls._normalize_semantic_fact_row(payload)
        normalized_payload.pop("__memory_normalized", None)
        return normalized_payload

    @classmethod
    def _semantic_fact_vector_is_active(cls, row):
        normalized = cls._normalize_semantic_fact_row(row)
        return not cls._should_skip_semantic_fact(normalized)

    def _refresh_memory_fact_vector(self, doc_id, row):
        if not self.vector_sync_enabled:
            return
        if self._defer_memory_fact_vector_sync:
            if self._semantic_fact_vector_is_active(row):
                self._deferred_memory_fact_vector_upserts.add(doc_id)
                self._deferred_memory_fact_vector_deletes.discard(doc_id)
            else:
                self._deferred_memory_fact_vector_deletes.add(doc_id)
                self._deferred_memory_fact_vector_upserts.discard(doc_id)
            return
        try:
            vector_store = _get_fact_vector_store()
            if hasattr(vector_store, "embedding_available") and not vector_store.embedding_available():
                return
            if not self._semantic_fact_vector_is_active(row):
                self._delete_memory_fact_vector(doc_id)
                return
            payload = self._project_semantic_fact_row(row, doc_id=doc_id)
            vector_store.upsert_facts([payload])
        except Exception as exc:
            logger.debug("memory fact vector refresh failed for %s: %s", doc_id, exc)

    def _delete_memory_fact_vector(self, doc_id):
        if not self.vector_sync_enabled:
            return
        if self._defer_memory_fact_vector_sync:
            self._deferred_memory_fact_vector_deletes.add(doc_id)
            self._deferred_memory_fact_vector_upserts.discard(doc_id)
            return
        try:
            _get_fact_vector_store().delete_fact(str(doc_id))
        except Exception as exc:
            logger.debug("memory fact vector delete failed for %s: %s", doc_id, exc)

    def rebuild_memory_fact_vectors(self, *, batch_size=64, include_inactive=False):
        """Rebuild the fact vector index from TinyDB memory_facts rows."""
        try:
            batch_limit = max(1, int(batch_size or 64))
        except Exception:
            batch_limit = 64

        rebuilt = 0
        deleted = 0
        skipped = 0
        errors = []
        batch = []

        def flush_batch():
            nonlocal rebuilt
            if not batch:
                return
            try:
                _get_fact_vector_store().upsert_facts(list(batch))
                rebuilt += len(batch)
            except Exception as exc:
                errors.append(str(exc))
            finally:
                batch.clear()

        for row in self.memory_facts.all():
            doc_id = getattr(row, "doc_id", None)
            if doc_id is None:
                skipped += 1
                continue
            normalized = self._normalize_semantic_fact_row(row)
            active = self._semantic_fact_vector_is_active(normalized)
            if not active and not include_inactive:
                self._delete_memory_fact_vector(doc_id)
                deleted += 1
                continue
            payload = self._project_semantic_fact_row(normalized, doc_id=doc_id)
            if not payload.get("text"):
                skipped += 1
                continue
            batch.append(payload)
            if len(batch) >= batch_limit:
                flush_batch()

        flush_batch()
        return {
            "rebuilt": rebuilt,
            "deleted": deleted,
            "skipped": skipped,
            "errors": errors,
            "include_inactive": bool(include_inactive),
        }

    def _memory_fact_search_state(self, row):
        normalized = self._normalize_semantic_fact_row(row)
        searchable = self._semantic_fact_searchable_text(normalized)
        return {
            "normalized_key": normalized.get("normalized_key") or "",
            "content_hash": normalized.get("content_hash") or "",
            "entity_refs": tuple(
                self._memory_normalize_text(item)
                for item in (normalized.get("entity_refs") or [])
                if self._memory_normalize_text(item)
            ),
            "bigrams": tuple(self._memory_bigrams(searchable)),
            "row": normalized,
        }

    @staticmethod
    def _memory_index_add(index, key, doc_id):
        if key:
            index.setdefault(key, set()).add(doc_id)

    @staticmethod
    def _memory_index_remove(index, key, doc_id):
        if not key:
            return
        doc_ids = index.get(key)
        if not doc_ids:
            return
        doc_ids.discard(doc_id)
        if not doc_ids:
            index.pop(key, None)

    def _add_memory_fact_to_search_indexes(self, doc_id, row):
        state = self._memory_fact_search_state(row)
        self._memory_index_add(self._memory_fact_exact_index, state["normalized_key"], doc_id)
        self._memory_index_add(self._memory_fact_hash_index, state["content_hash"], doc_id)
        for ref in state["entity_refs"]:
            self._memory_index_add(self._memory_fact_entity_ref_index, ref, doc_id)
        for bigram in state["bigrams"]:
            self._memory_index_add(self._memory_fact_bigram_index, bigram, doc_id)
        self._memory_fact_search_rows[doc_id] = state["row"]
        self._memory_fact_search_doc_state[doc_id] = state

    def _ensure_memory_fact_search_indexes(self):
        with self._memory_fact_index_lock:
            if self._memory_fact_exact_index is not None:
                return
            self._memory_fact_exact_index = {}
            self._memory_fact_hash_index = {}
            self._memory_fact_entity_ref_index = {}
            self._memory_fact_bigram_index = {}
            self._memory_fact_search_doc_state = {}
            self._memory_fact_search_rows = {}
            for row in self.memory_facts.all():
                doc_id = getattr(row, "doc_id", None)
                if doc_id is not None:
                    self._add_memory_fact_to_search_indexes(doc_id, row)

    def _remove_memory_fact_from_search_indexes(self, doc_id):
        with self._memory_fact_index_lock:
            if self._memory_fact_exact_index is None:
                return
            state = self._memory_fact_search_doc_state.pop(doc_id, None)
            self._memory_fact_search_rows.pop(doc_id, None)
            if not state:
                return
            self._memory_index_remove(
                self._memory_fact_exact_index,
                state.get("normalized_key"),
                doc_id,
            )
            self._memory_index_remove(
                self._memory_fact_hash_index,
                state.get("content_hash"),
                doc_id,
            )
            for ref in state.get("entity_refs") or ():
                self._memory_index_remove(self._memory_fact_entity_ref_index, ref, doc_id)
            for bigram in state.get("bigrams") or ():
                self._memory_index_remove(self._memory_fact_bigram_index, bigram, doc_id)

    def _reindex_memory_fact(self, doc_id, row):
        self._ensure_memory_fact_search_indexes()
        with self._memory_fact_index_lock:
            self._remove_memory_fact_from_search_indexes(doc_id)
            self._add_memory_fact_to_search_indexes(doc_id, row)

    def _find_memory_fact_by_identity(self, payload, *, exclude_doc_id=None):
        self._ensure_memory_fact_search_indexes()
        normalized_key = str(payload.get("normalized_key") or "")
        content_hash = str(payload.get("content_hash") or self._memory_hash(normalized_key))
        with self._memory_fact_index_lock:
            candidate_ids = set(self._memory_fact_hash_index.get(content_hash, set()))
            candidate_ids.update(self._memory_fact_exact_index.get(normalized_key, set()))

        candidates = []
        for doc_id in candidate_ids:
            if exclude_doc_id is not None and doc_id == exclude_doc_id:
                continue
            row = self.memory_facts.get(doc_id=doc_id)
            if not row:
                continue
            normalized = self._normalize_semantic_fact_row(row)
            # A hash narrows candidates; the readable key remains the collision check.
            if normalized.get("normalized_key") == normalized_key:
                candidates.append(row)
        if not candidates:
            return None
        return max(candidates, key=self._semantic_fact_resolution_sort_key)

    def _memory_fact_lexical_candidate_ids(self, query_terms):
        self._ensure_memory_fact_search_indexes()
        candidate_ids = set()
        with self._memory_fact_index_lock:
            for term in query_terms or ():
                candidate_ids.update(self._memory_fact_bigram_index.get(term, set()))
        return candidate_ids

    def _memory_fact_entity_candidate_ids(self, entity_keys):
        self._ensure_memory_fact_search_indexes()
        candidate_ids = set()
        with self._memory_fact_index_lock:
            for entity_key in entity_keys or ():
                candidate_ids.update(self._memory_fact_entity_ref_index.get(entity_key, set()))
            # Preserve alias-like containment matching, but compare the much
            # smaller set of distinct refs instead of scanning every fact.
            for ref_key, doc_ids in self._memory_fact_entity_ref_index.items():
                if any(ref_key and (ref_key in entity or entity in ref_key) for entity in entity_keys):
                    candidate_ids.update(doc_ids)
        return candidate_ids

    def _ensure_memory_fact_slot_index(self):
        with self._memory_fact_index_lock:
            if self._memory_fact_slot_index is not None:
                return
            index = {}
            doc_keys = {}
            for row in self.memory_facts.all():
                row_doc_id = getattr(row, "doc_id", None)
                if row_doc_id is None:
                    continue
                normalized = self._normalize_semantic_fact_row(row)
                if normalized["status"] not in self._active_memory_fact_statuses():
                    continue
                slot_hash = normalized.get("slot_hash") or ""
                if not slot_hash:
                    continue
                index.setdefault(slot_hash, set()).add(row_doc_id)
                doc_keys[row_doc_id] = slot_hash
            self._memory_fact_slot_index = index
            self._memory_fact_slot_doc_keys = doc_keys

    def _remove_memory_fact_from_slot_index(self, doc_id):
        with self._memory_fact_index_lock:
            if self._memory_fact_slot_index is None:
                return
            previous_key = self._memory_fact_slot_doc_keys.pop(doc_id, None)
            if not previous_key:
                return
            doc_ids = self._memory_fact_slot_index.get(previous_key)
            if not doc_ids:
                return
            doc_ids.discard(doc_id)
            if not doc_ids:
                self._memory_fact_slot_index.pop(previous_key, None)

    def _index_memory_fact_slot(self, doc_id, slot_hash):
        self._ensure_memory_fact_slot_index()
        with self._memory_fact_index_lock:
            previous_key = self._memory_fact_slot_doc_keys.get(doc_id)
            if previous_key and previous_key != slot_hash:
                previous_ids = self._memory_fact_slot_index.get(previous_key)
                if previous_ids:
                    previous_ids.discard(doc_id)
                    if not previous_ids:
                        self._memory_fact_slot_index.pop(previous_key, None)
            if not slot_hash:
                self._memory_fact_slot_doc_keys.pop(doc_id, None)
                return []
            self._memory_fact_slot_index.setdefault(slot_hash, set()).add(doc_id)
            self._memory_fact_slot_doc_keys[doc_id] = slot_hash
            return [
                candidate_id
                for candidate_id in self._memory_fact_slot_index.get(slot_hash, set())
                if candidate_id != doc_id
            ]

    def _supersede_memory_fact_slot(self, doc_id, payload, now_iso):
        normalized_payload = self._normalize_semantic_fact_row(payload)
        if normalized_payload["status"] not in self._active_memory_fact_statuses():
            self._remove_memory_fact_from_slot_index(doc_id)
            return
        group_key = self._build_semantic_fact_slot_key(normalized_payload)
        slot_hash = normalized_payload.get("slot_hash") or ""
        if not group_key or not slot_hash:
            self._remove_memory_fact_from_slot_index(doc_id)
            return

        invalid_at = normalized_payload.get("valid_at") or now_iso
        candidate_ids = self._index_memory_fact_slot(doc_id, slot_hash)
        incoming_status = normalized_payload.get("status") or "proposed"
        # Automatic/provisional claims remain conflict candidates. They may be
        # recalled below confirmed facts, but must never invalidate user-owned truth.
        if incoming_status == "proposed":
            return
        for row_doc_id in candidate_ids:
            row = self.memory_facts.get(doc_id=row_doc_id)
            if not row:
                self._remove_memory_fact_from_slot_index(row_doc_id)
                continue
            normalized_row = self._normalize_semantic_fact_row(row)
            if normalized_row["status"] not in self._active_memory_fact_statuses():
                self._remove_memory_fact_from_slot_index(row_doc_id)
                continue
            if normalized_row.get("normalized_key") == normalized_payload.get("normalized_key"):
                continue
            if self._build_semantic_fact_slot_key(normalized_row) != group_key:
                self._index_memory_fact_slot(row_doc_id, normalized_row.get("slot_hash") or "")
                continue
            existing_status = normalized_row.get("status") or "proposed"
            if incoming_status != "confirmed" and existing_status == "confirmed":
                continue
            self.memory_facts.update(
                {
                    "status": "expired",
                    "state": "expired",
                    "invalid_at": invalid_at,
                    "expired_by_memory_id": normalized_payload.get("memory_id") or "",
                    "updated_at": now_iso,
                },
                doc_ids=[row_doc_id],
            )
            refreshed_row = self.memory_facts.get(doc_id=row_doc_id)
            if refreshed_row:
                self._reindex_memory_fact(row_doc_id, refreshed_row)
            self._remove_memory_fact_from_slot_index(row_doc_id)
            self._delete_memory_fact_vector(row_doc_id)
            self._schedule_memory_graph_projection([row_doc_id])

    def _record_entity_merge_candidate(
        self,
        new_entity_id,
        candidate_entity_id,
        *,
        reason,
        name_score=0.0,
        description_score=0.0,
        source_fact_id=None,
        source_fact_revision=None,
    ):
        """Record one reviewable identity pair without creating a second queue."""
        try:
            new_entity_id = int(new_entity_id)
            candidate_entity_id = int(candidate_entity_id)
        except (TypeError, ValueError):
            return None
        if new_entity_id == candidate_entity_id:
            return None
        pair = {new_entity_id, candidate_entity_id}
        existing = None
        for row in self.entity_merge_candidates.all():
            try:
                row_pair = {
                    int(row.get("new_entity_id")),
                    int(row.get("candidate_entity_id")),
                }
            except (TypeError, ValueError):
                continue
            if row_pair == pair:
                existing = row
                break
        if existing and str(existing.get("status") or "pending") in {"rejected", "merged"}:
            return existing.doc_id
        fact_supports = list(existing.get("fact_supports") or []) if existing else []
        if source_fact_id is not None:
            support = {
                "fact_id": int(source_fact_id),
                "revision": self._normalize_semantic_fact_revision(
                    source_fact_revision, default=1
                ),
            }
            if support not in fact_supports:
                fact_supports.append(support)
        patch = {
            "new_entity_id": new_entity_id,
            "candidate_entity_id": candidate_entity_id,
            "status": "pending",
            "reason": str(reason or "possible_same_as"),
            "name_score": round(float(name_score or 0.0), 4),
            "description_score": round(float(description_score or 0.0), 4),
            "fact_supports": fact_supports[-8:],
            "last_seen_at": datetime.now().isoformat(),
        }
        if existing:
            self.entity_merge_candidates.update(patch, doc_ids=[existing.doc_id])
            return existing.doc_id
        patch["created_at"] = patch["last_seen_at"]
        return self.entity_merge_candidates.insert(patch)

    def upsert_memory_entity(
        self,
        name,
        description="",
        aliases=None,
        salience=0.5,
        *,
        created_at=None,
        last_mentioned_at=None,
        source_fact_id=None,
        source_fact_revision=None,
        identity_key=None,
        resolve_candidate=None,
    ):
        """Resolve a mention conservatively or create a reviewable duplicate."""
        name = normalize_self_reference(name)
        if not name:
            return None
        normalized_name = self._memory_normalize_text(name)
        normalized_identity_key = str(identity_key or "").strip()[:240]
        if normalized_identity_key:
            resolve_candidate = None
        description = str(description or "").strip()[:500]
        normalized_aliases = self._normalize_semantic_fact_entity_refs(aliases)
        canonical_candidates = []
        alias_candidates = []
        fuzzy_candidates = []
        identity_candidate = None
        incoming_name_terms = self._memory_bigrams(name)
        entity_rows = self.entities.all()
        for row in entity_rows:
            row_identity_key = str(row.get("identity_key") or "").strip()
            if normalized_identity_key and row_identity_key == normalized_identity_key:
                identity_candidate = row
                break
            if normalized_identity_key and row_identity_key and row_identity_key != normalized_identity_key:
                # Stable external identities (currently project ids) are a
                # hard boundary even when their display names are identical.
                continue
            if resolve_candidate is not None and row_identity_key:
                continue
            canonical_key = self._memory_normalize_text(row.get("name"))
            alias_keys = {
                self._memory_normalize_text(item)
                for item in (row.get("aliases") or [])
                if str(item or "").strip()
            }
            if normalized_name == canonical_key:
                canonical_candidates.append(row)
                continue
            if normalized_name in alias_keys:
                alias_candidates.append(row)
                continue
            normalized_row_names = {canonical_key, *alias_keys}
            best_name_score = 0.0
            for row_name in normalized_row_names:
                if not row_name:
                    continue
                row_terms = self._memory_bigrams(row_name)
                union = incoming_name_terms | row_terms
                score = len(incoming_name_terms & row_terms) / max(1, len(union))
                if normalized_name in row_name or row_name in normalized_name:
                    score = max(score, 0.8)
                best_name_score = max(best_name_score, score)
            if best_name_score >= 0.72:
                fuzzy_candidates.append((best_name_score, row))
        description_terms = self._memory_bigrams(description)
        def description_score(row):
            candidate_terms = self._memory_bigrams(row.get("description") or "")
            union = description_terms | candidate_terms
            return len(description_terms & candidate_terms) / max(1, len(union))

        existing = None
        possible_candidate = None
        candidate_reason = ""
        candidate_name_score = 0.0
        candidate_description_score = 0.0
        resolved_by_model = False
        if identity_candidate is not None:
            existing = identity_candidate
        elif normalized_name == self._memory_normalize_text("用户") and canonical_candidates:
            existing = canonical_candidates[0]
        elif len(alias_candidates) == 1 and not canonical_candidates and (
            resolve_candidate is None
            or not description_terms
            or not alias_candidates[0].get("description")
            or description_score(alias_candidates[0]) >= 0.18
        ):
            # Aliases only enter this list after an explicit extraction or an
            # approved merge, so a unique alias is a stable identity key.
            existing = alias_candidates[0]
        elif canonical_candidates:
            ranked = sorted(canonical_candidates, key=description_score, reverse=True)
            best = ranked[0]
            best_description_score = description_score(best)
            existing_description_terms = self._memory_bigrams(best.get("description") or "")
            descriptions_compatible = (
                not description_terms
                or not existing_description_terms
                or best_description_score >= 0.18
            )
            clearly_best = (
                len(ranked) == 1
                or (
                    best_description_score >= 0.35
                    and best_description_score - description_score(ranked[1]) >= 0.12
                )
            )
            candidate_descriptions = str(best.get("description") or "").split("；")
            exact_description = bool(description_terms) and any(
                self._memory_normalize_text(description) == self._memory_normalize_text(part)
                for part in candidate_descriptions
            )
            if descriptions_compatible and clearly_best and (resolve_candidate is None or exact_description):
                existing = best
            else:
                possible_candidate = best
                candidate_reason = "same_name_needs_disambiguation"
                candidate_name_score = 1.0
                candidate_description_score = best_description_score
        elif alias_candidates:
            possible_candidate = max(alias_candidates, key=description_score)
            candidate_reason = "ambiguous_alias"
            candidate_name_score = 1.0
            candidate_description_score = description_score(possible_candidate)
        elif fuzzy_candidates:
            ranked = sorted(
                fuzzy_candidates,
                key=lambda item: (
                    description_score(item[1]),
                    item[0],
                ),
                reverse=True,
            )
            if not description_terms or description_score(ranked[0][1]) >= 0.2:
                possible_candidate = ranked[0][1]
                candidate_reason = "similar_name_and_context"
                candidate_name_score = ranked[0][0]
                candidate_description_score = description_score(ranked[0][1])
        if existing is None and resolve_candidate is not None and normalized_name != "用户":
            # A same-revision link already resolved this occurrence, including
            # cases where a prior model decision did not become a global alias.
            by_id = {row.doc_id: row for row in entity_rows if not row.get("identity_key")}
            link = Query()
            previous_link = None
            if source_fact_id is not None and source_fact_revision is not None:
                previous_link = self.fact_entity_links.get(
                    (link.fact_id == source_fact_id)
                    & (link.source_fact_revision == source_fact_revision)
                    & (link.surface_name == name)
                    & (link.description_at_extraction == description)
                )
            if previous_link:
                existing = by_id.get(previous_link.get("entity_id"))
                resolved_by_model = existing is not None
            if existing is None and by_id:
                name_candidates = sorted(canonical_candidates + alias_candidates, key=description_score, reverse=True)
                name_candidates += [row for _, row in sorted(fuzzy_candidates, key=lambda item: item[0], reverse=True)]
                candidates = self._memory_entity_identity_candidates(name, description, by_id, name_candidates)
                if candidates:
                    selected_id = resolve_candidate(candidates)
                    selected = next((row for row in candidates if row.doc_id == selected_id), None)
                    if selected is not None:
                        current = self.entities.get(doc_id=selected.doc_id)
                        if current == selected:
                            existing = current
                            resolved_by_model = True
        normalized_created_at = str(created_at or "").strip()
        normalized_last_mentioned_at = str(last_mentioned_at or "").strip()
        if existing:
            existing_name = str(existing.get("name") or "").strip()
            stable_identity_rename = bool(
                identity_candidate is not None and name != existing_name
            )
            merged_aliases = self._merge_semantic_fact_lists(
                existing.get("aliases"),
                normalized_aliases
                + ([existing_name] if stable_identity_rename and existing_name else [])
                + ([name] if not (stable_identity_rename or resolved_by_model) and name != existing_name else []),
            )
            already_linked = False
            if source_fact_id is not None:
                already_linked = bool(self.fact_entity_links.get(
                    (Query().fact_id == int(source_fact_id))
                    & (Query().entity_id == int(existing.doc_id))
                ))
            patch = {
                "aliases": merged_aliases,
                "fact_graph_managed": True,
                "description": ("" if resolved_by_model else description) or existing.get("description") or "",
                "last_mentioned_at": normalized_last_mentioned_at or datetime.now().isoformat(),
                "mention_count": int(existing.get("mention_count") or 0) + (0 if already_linked else 1),
            }
            if normalized_identity_key:
                patch["identity_key"] = normalized_identity_key
            if stable_identity_rename:
                patch["name"] = name
            self.entities.update(patch, doc_ids=[existing.doc_id])
            self._cache_invalidate(existing.doc_id)
            if stable_identity_rename:
                self.update_entity_vector_after_attribute_change(existing.doc_id)
            return existing.doc_id
        entity_data = {
            "name": name,
            "description": description,
            "aliases": normalized_aliases,
            "fact_graph_managed": True,
        }
        if normalized_identity_key:
            entity_data["identity_key"] = normalized_identity_key
        if normalized_created_at:
            entity_data["created_at"] = normalized_created_at
        if normalized_last_mentioned_at:
            entity_data["last_mentioned_at"] = normalized_last_mentioned_at
        doc_id = self.insert_entity(
            entity_data,
            sync_vector=self.vector_sync_enabled,
            check_similarity=False,
            check_name=False,
        )
        if possible_candidate is not None:
            self._record_entity_merge_candidate(
                doc_id,
                possible_candidate.doc_id,
                reason=candidate_reason or "possible_same_as",
                name_score=candidate_name_score,
                description_score=candidate_description_score,
                source_fact_id=source_fact_id,
                source_fact_revision=source_fact_revision,
            )
        return doc_id

    def _memory_entity_identity_candidates(self, name, description, entities_by_id, name_candidates):
        """Shortlist names, matching descriptions, and local index hits."""
        eligible = {
            doc_id: row for doc_id, row in entities_by_id.items()
            if normalize_self_reference(row.get("name")) != "用户"
        }
        description_terms = self._memory_bigrams(description)
        description_hits = []
        if description_terms:
            for row in eligible.values():
                terms = self._memory_bigrams(row.get("description"))
                common = description_terms & terms
                score = len(common) / len(description_terms | terms)
                if len(common) >= 3 and score >= 0.2:
                    description_hits.append((score, row))
        description_hits.sort(key=lambda item: item[0], reverse=True)

        candidates = {row.doc_id: row for row in name_candidates if row.doc_id in eligible}
        candidates = dict(list(candidates.items())[:3])
        for _, row in description_hits[:2]:
            candidates.setdefault(row.doc_id, row)
        if self.vector_sync_enabled and eligible:
            by_index_id = {str(row.get("id") or row.doc_id): row for row in eligible.values()}
            try:
                hits = _get_vector_store().search_similar_entities(
                    f"{name} {description[:180]}".strip(), top_k=8,
                )
                for index_id, _, _ in hits:
                    row = by_index_id.get(str(index_id))
                    if row is not None:
                        candidates.setdefault(row.doc_id, row)
            except Exception:
                logger.debug("entity identity candidate search failed", exc_info=True)
        return list(candidates.values())[:6]

    def merge_memory_entities(self, primary_id, secondary_id):
        """Merge a duplicate entity and migrate every fact-backed reference."""
        try:
            primary_id = int(primary_id)
            secondary_id = int(secondary_id)
        except (TypeError, ValueError):
            return False
        if primary_id == secondary_id:
            return True
        with self.lock:
            primary = self.entities.get(doc_id=primary_id)
            secondary = self.entities.get(doc_id=secondary_id)
            if not primary or not secondary:
                return False
            primary_identity = str(primary.get("identity_key") or "").strip()
            secondary_identity = str(secondary.get("identity_key") or "").strip()
            if primary_identity and secondary_identity and primary_identity != secondary_identity:
                return False
            # Fact links: keep revision provenance and combine descriptions
            # when both duplicate nodes were mentioned by the same fact.
            for link in list(self.fact_entity_links.all()):
                if int(link.get("entity_id") or 0) != secondary_id:
                    continue
                existing = self.fact_entity_links.get(
                    (Query().fact_id == link.get("fact_id"))
                    & (Query().entity_id == primary_id)
                    & (Query().source_fact_revision == link.get("source_fact_revision"))
                )
                if existing:
                    descriptions = []
                    for value in (
                        existing.get("description_at_extraction"),
                        link.get("description_at_extraction"),
                    ):
                        value = str(value or "").strip()
                        if value and value not in descriptions:
                            descriptions.append(value)
                    self.fact_entity_links.update(
                        {"description_at_extraction": "；".join(descriptions)[:500]},
                        doc_ids=[existing.doc_id],
                    )
                    self.fact_entity_links.remove(doc_ids=[link.doc_id])
                else:
                    self.fact_entity_links.update(
                        {"entity_id": primary_id}, doc_ids=[link.doc_id]
                    )
            # Relations: retarget endpoints and merge support facts.
            for relation in list(self.relationships.all()):
                source_id = relation.get("source_id")
                target_id = relation.get("target_id")
                if source_id != secondary_id and target_id != secondary_id:
                    continue
                next_source = primary_id if source_id == secondary_id else source_id
                next_target = primary_id if target_id == secondary_id else target_id
                if next_source == next_target:
                    self.relationships.remove(doc_ids=[relation.doc_id])
                    continue
                duplicate = self.relationships.get(
                    (Query().source_id == next_source)
                    & (Query().target_id == next_target)
                    & (Query().relation_type == relation.get("relation_type"))
                )
                support = list(relation.get("source_fact_ids") or [])
                if duplicate and duplicate.doc_id != relation.doc_id:
                    merged_support = list(dict.fromkeys(
                        list(duplicate.get("source_fact_ids") or []) + support
                    ))
                    revision_supports = {}
                    for item in list(duplicate.get("supports") or []) + list(relation.get("supports") or []):
                        if not isinstance(item, dict):
                            continue
                        try:
                            support_key = (
                                int(item.get("fact_id")),
                                self._normalize_semantic_fact_revision(item.get("revision"), default=1),
                            )
                        except (TypeError, ValueError):
                            continue
                        revision_supports[support_key] = {
                            "fact_id": support_key[0],
                            "revision": support_key[1],
                        }
                    supported_fact_ids = {key[0] for key in revision_supports}
                    for supporting_fact_id in merged_support:
                        if supporting_fact_id in supported_fact_ids:
                            continue
                        supporting_row = self.memory_facts.get(doc_id=supporting_fact_id)
                        supporting_revision = 1
                        if supporting_row:
                            supporting_revision = int(
                                self._normalize_semantic_fact_row(supporting_row).get("revision") or 1
                            )
                        revision_supports[(supporting_fact_id, supporting_revision)] = {
                            "fact_id": supporting_fact_id,
                            "revision": supporting_revision,
                        }
                    self.relationships.update(
                        {
                            "source_fact_ids": merged_support,
                            "supports": list(revision_supports.values()),
                        },
                        doc_ids=[duplicate.doc_id],
                    )
                    self.relationships.remove(doc_ids=[relation.doc_id])
                else:
                    self.relationships.update(
                        {"source_id": next_source, "target_id": next_target},
                        doc_ids=[relation.doc_id],
                    )
            # Attributes: only remove a truly identical assertion. Different
            # values from the same fact remain visible instead of being lost.
            for attr in list(self.attributes.all()):
                if int(attr.get("entity_id") or 0) != secondary_id:
                    continue
                duplicate = self.attributes.get(
                    (Query().entity_id == primary_id)
                    & (Query().name == attr.get("name"))
                    & (Query().value == attr.get("value"))
                    & (Query().source_fact_id == attr.get("source_fact_id"))
                    & (Query().source_fact_revision == attr.get("source_fact_revision"))
                )
                if duplicate:
                    self.attributes.remove(doc_ids=[attr.doc_id])
                else:
                    self.attributes.update(
                        {"entity_id": primary_id}, doc_ids=[attr.doc_id]
                    )
            # Merge aliases and keep a useful existing description; the
            # projector will rebuild it from active links afterwards.
            aliases = self._merge_semantic_fact_lists(
                primary.get("aliases"),
                list(secondary.get("aliases") or []) + [secondary.get("name")],
            )
            patch = {
                "aliases": aliases,
                "fact_graph_managed": True,
                "description": primary.get("description") or secondary.get("description") or "",
                "mention_count": int(primary.get("mention_count") or 0) + int(secondary.get("mention_count") or 0),
                "last_mentioned_at": max(
                    str(primary.get("last_mentioned_at") or ""),
                    str(secondary.get("last_mentioned_at") or ""),
                ),
            }
            if primary_identity or secondary_identity:
                patch["identity_key"] = primary_identity or secondary_identity
            self.entities.update(patch, doc_ids=[primary_id])
            # Re-point soft candidates and remove ones that become self-links.
            for candidate in list(self.entity_merge_candidates.all()):
                new_id = candidate.get("new_entity_id")
                cand_id = candidate.get("candidate_entity_id")
                if secondary_id not in {new_id, cand_id}:
                    continue
                next_new = primary_id if new_id == secondary_id else new_id
                next_cand = primary_id if cand_id == secondary_id else cand_id
                if next_new == next_cand:
                    self.entity_merge_candidates.update(
                        {
                            "status": "merged",
                            "resolved_primary_id": primary_id,
                            "resolved_secondary_id": secondary_id,
                            "reviewed_at": datetime.now().isoformat(),
                        },
                        doc_ids=[candidate.doc_id],
                    )
                else:
                    self.entity_merge_candidates.update(
                        {"new_entity_id": next_new, "candidate_entity_id": next_cand},
                        doc_ids=[candidate.doc_id],
                    )
            self._cache_invalidate(primary_id)
            self._cache_invalidate(secondary_id)
            self.entities.remove(doc_ids=[secondary_id])
            try:
                vector_store = _get_vector_store()
                vector_store.delete_entity(secondary.get("id", str(secondary_id)))
            except Exception:
                logger.debug("vector cleanup after entity merge failed", exc_info=True)
            self.update_entity_vector_after_attribute_change(primary_id)
            return True

    def update_fact_projection_mentions(
        self,
        fact_id,
        revision,
        mentions,
        *,
        subject=None,
        predicate=None,
        value=None,
    ):
        """Store re-extracted mentions only if the edited fact is still current."""
        fact_id = int(fact_id)
        expected_revision = self._normalize_semantic_fact_revision(revision, default=1)
        normalized_mentions = self._normalize_semantic_fact_entity_mentions(mentions)
        with self.lock:
            stored = self.memory_facts.get(doc_id=fact_id)
            if not stored:
                return False
            current = self._normalize_semantic_fact_row(stored)
            if int(current.get("revision") or 1) != expected_revision:
                return False
            next_subject = normalize_self_reference(subject) or current.get("subject") or "用户"
            next_predicate = str(predicate or current.get("predicate") or "事实").strip()[:120]
            next_value = str(value or current.get("value") or current.get("text") or "").strip()[:600]
            refs = self._merge_semantic_fact_lists(
                [next_subject],
                [item.get("name") for item in normalized_mentions],
            )
            normalized_key = self._build_semantic_fact_normalized_key(
                next_subject, next_predicate, next_value
            )
            self.memory_facts.update(
                {
                    "subject": next_subject,
                    "predicate": next_predicate,
                    "value": next_value,
                    "normalized_key": normalized_key,
                    "content_hash": self._memory_hash(normalized_key),
                    "entity_mentions": normalized_mentions,
                    "entity_refs": refs,
                },
                doc_ids=[fact_id],
            )
            refreshed = self.memory_facts.get(doc_id=fact_id)
            if refreshed:
                self._reindex_memory_fact(fact_id, refreshed)
                self._refresh_memory_fact_vector(fact_id, refreshed)
            return True

    def replace_fact_graph_projection(
        self,
        fact_id,
        *,
        links,
        attributes,
        relationships,
        fact_revision=None,
    ):
        """Atomically replace the derived graph assertions supported by one fact."""
        fact_id = int(fact_id)
        with self.lock:
            stored_fact = self.memory_facts.get(doc_id=fact_id)
            current_fact = (
                self._normalize_semantic_fact_row(stored_fact) if stored_fact else {}
            )
            expected_revision = self._normalize_semantic_fact_revision(
                fact_revision,
                default=current_fact.get("revision") or 1,
            )
            if stored_fact and int(current_fact.get("revision") or 1) != expected_revision:
                # A newer manual edit arrived while the model was extracting.
                # Never let the older result overwrite that revision's graph.
                return False
            Link = Query()
            Attr = Query()
            self.fact_entity_links.remove(Link.fact_id == fact_id)
            self.attributes.remove(Attr.source_fact_id == fact_id)
            for relation in list(self.relationships.all()):
                supporting = [
                    int(item) for item in relation.get("source_fact_ids") or []
                    if str(item).isdigit() and int(item) != fact_id
                ]
                if supporting:
                    supports = [
                        dict(item) for item in (relation.get("supports") or [])
                        if isinstance(item, dict)
                        and int(item.get("fact_id") or 0) != fact_id
                    ]
                    self.relationships.update(
                        {"source_fact_ids": supporting, "supports": supports},
                        doc_ids=[relation.doc_id],
                    )
                elif fact_id in [int(item) for item in relation.get("source_fact_ids") or [] if str(item).isdigit()]:
                    self.relationships.remove(doc_ids=[relation.doc_id])
            now_iso = datetime.now().isoformat()
            for link in links or []:
                entity_id = int(link["entity_id"])
                self.fact_entity_links.insert({
                    "fact_id": fact_id,
                    "entity_id": entity_id,
                    "mention_name": str(link.get("mention_name") or ""),
                    "surface_name": str(link.get("surface_name") or link.get("mention_name") or ""),
                    "description_at_extraction": str(link.get("description_at_extraction") or "")[:500],
                    "source_fact_revision": expected_revision,
                    "created_at": now_iso,
                })
            for attr in attributes or []:
                self.insert_attribute(
                    int(attr["entity_id"]),
                    str(attr.get("name") or "description"),
                    str(attr.get("value") or ""),
                    source_fact_id=fact_id,
                    source_fact_revision=expected_revision,
                    evidence_text=str(attr.get("evidence_text") or ""),
                )
            for relation in relationships or []:
                self.insert_relationship(
                    int(relation["source_id"]),
                    int(relation["target_id"]),
                    str(relation.get("relation_type") or "related_to"),
                    float(relation.get("weight") or 1.0),
                    source_fact_id=fact_id,
                    source_fact_revision=expected_revision,
                    evidence_text=str(relation.get("evidence_text") or ""),
                    category=str(relation.get("category") or "other"),
                )
            if stored_fact:
                mode = str(current_fact.get("projection_mode") or "").strip().lower()
                self.memory_facts.update(
                    {
                        "projection_revision": expected_revision,
                        "projection_status": "disabled" if mode == "disabled" else "ready",
                        "reextract_entities": False,
                    },
                    doc_ids=[fact_id],
                )
            self._record_fact_projection_run_locked(
                fact_id,
                revision=expected_revision,
                status="ready",
                links=links,
                attributes=attributes,
                relationships=relationships,
            )
            return True

    def _record_fact_projection_run_locked(
        self,
        fact_id,
        *,
        revision,
        status,
        links=None,
        attributes=None,
        relationships=None,
        error="",
    ):
        self.memory_fact_projection_runs.insert({
            "fact_id": int(fact_id),
            "revision": self._normalize_semantic_fact_revision(revision, default=1),
            "status": str(status or "failed"),
            "entity_ids": list(dict.fromkeys(
                int(item.get("entity_id")) for item in (links or [])
                if isinstance(item, dict) and item.get("entity_id") is not None
            ))[:12],
            "attribute_count": len(attributes or []),
            "relationship_count": len(relationships or []),
            "error": str(error or "").strip()[:300],
            "created_at": datetime.now().isoformat(),
        })
        rows = sorted(
            [
                row for row in self.memory_fact_projection_runs.all()
                if int(row.get("fact_id") or 0) == int(fact_id)
            ],
            key=lambda row: str(row.get("created_at") or ""),
            reverse=True,
        )
        for stale in rows[5:]:
            self.memory_fact_projection_runs.remove(doc_ids=[stale.doc_id])

    def mark_fact_graph_projection_failed(self, fact_id, revision, error=""):
        fact_id = int(fact_id)
        expected_revision = self._normalize_semantic_fact_revision(revision, default=1)
        with self.lock:
            stored = self.memory_facts.get(doc_id=fact_id)
            if not stored:
                return False
            current = self._normalize_semantic_fact_row(stored)
            if int(current.get("revision") or 1) != expected_revision:
                return False
            self.memory_facts.update(
                {"projection_status": "failed"}, doc_ids=[fact_id]
            )
            self._record_fact_projection_run_locked(
                fact_id,
                revision=expected_revision,
                status="failed",
                error=error,
            )
            return True

    def remove_fact_graph_projection(self, fact_id):
        self.replace_fact_graph_projection(
            fact_id, links=[], attributes=[], relationships=[]
        )

    def garbage_collect_memory_graph(self):
        """Delete projection rows whose entities have no active fact support."""
        active_fact_ids = {
            row.doc_id for row in self.memory_facts.all()
            if self.semantic_fact_supports_graph(row)
        }
        Link = Query()
        for link in list(self.fact_entity_links.all()):
            if link.get("fact_id") not in active_fact_ids:
                self.fact_entity_links.remove(doc_ids=[link.doc_id])
        for attr in list(self.attributes.all()):
            try:
                source_fact_id = int(attr.get("source_fact_id"))
            except (TypeError, ValueError):
                source_fact_id = None
            if source_fact_id not in active_fact_ids:
                self.attributes.remove(doc_ids=[attr.doc_id])
        for relation in list(self.relationships.all()):
            supporting = []
            for value in relation.get("source_fact_ids") or []:
                try:
                    fact_id = int(value)
                except (TypeError, ValueError):
                    continue
                if fact_id in active_fact_ids and fact_id not in supporting:
                    supporting.append(fact_id)
            if supporting:
                if supporting != list(relation.get("source_fact_ids") or []):
                    self.relationships.update(
                        {"source_fact_ids": supporting}, doc_ids=[relation.doc_id]
                    )
            else:
                self.relationships.remove(doc_ids=[relation.doc_id])
        supported_entities = {
            int(link.get("entity_id")) for link in self.fact_entity_links.all()
            if link.get("entity_id") is not None
        }
        # A relation can reference an entity that is the target of a project
        # event without being repeated in the fact's mention list.  It is still
        # supported by an active fact and must not be collected as an orphan.
        for relation in self.relationships.all():
            supporting_ids = []
            for value in relation.get("source_fact_ids") or []:
                try:
                    supporting_ids.append(int(value))
                except (TypeError, ValueError):
                    continue
            if not any(item in active_fact_ids for item in supporting_ids):
                continue
            for key in ("source_id", "target_id"):
                try:
                    entity_id = int(relation.get(key))
                except (TypeError, ValueError):
                    continue
                supported_entities.add(entity_id)
        for entity in list(self.entities.all()):
            # Legacy entities predate fact projection.  Never treat them as
            # garbage until an explicit migration marks them fact-backed.
            if not entity.get("fact_graph_managed"):
                continue
            if str(entity.get("name") or "").strip() in {"用户", "我"}:
                continue
            if entity.doc_id not in supported_entities:
                self.delete_entity(entity.doc_id)

    def expand_memory_graph(self, entity_names, *, max_entities=8):
        """Return entity descriptions, factual attributes and one-hop neighbors."""
        keys = {
            self._memory_normalize_text(normalize_self_reference(name))
            for name in entity_names or [] if str(name or "").strip()
        }
        anchors = []
        for entity in self.entities.all():
            names = [entity.get("name")] + list(entity.get("aliases") or [])
            if keys & {self._memory_normalize_text(name) for name in names if name}:
                anchors.append(entity)
        return self._expand_memory_graph_entities(anchors, max_entities=max_entities)

    def _current_graph_fact_revisions(self):
        revisions = {}
        for stored in self.memory_facts.all():
            row = self._normalize_semantic_fact_row(stored)
            revision = int(row.get("revision") or 1)
            if (
                row.get("projection_status") == "ready"
                and int(row.get("projection_revision") or 0) == revision
                and self.semantic_fact_supports_graph(row)
            ):
                revisions[int(stored.doc_id)] = revision
        return revisions

    @staticmethod
    def _relation_has_current_support(relation, current_revisions):
        supports = [
            item for item in (relation.get("supports") or [])
            if isinstance(item, dict)
        ]
        if supports:
            for support in supports:
                try:
                    fact_id = int(support.get("fact_id"))
                    revision = int(support.get("revision") or 1)
                except (TypeError, ValueError):
                    continue
                if current_revisions.get(fact_id) == revision:
                    return True
            return False
        # Compatibility for graph rows written before revision-aware support.
        return any(
            int(value) in current_revisions
            for value in (relation.get("source_fact_ids") or [])
            if str(value).isdigit()
        )

    def _current_entity_description(self, entity, current_revisions):
        descriptions = []
        for link in self.fact_entity_links.all():
            try:
                fact_id = int(link.get("fact_id"))
                entity_id = int(link.get("entity_id"))
            except (TypeError, ValueError):
                continue
            if entity_id != int(entity.doc_id):
                continue
            revision = self._normalize_semantic_fact_revision(
                link.get("source_fact_revision"),
                default=current_revisions.get(fact_id) or 1,
            )
            if current_revisions.get(fact_id) != revision:
                continue
            description = str(link.get("description_at_extraction") or "").strip()
            if description and description not in descriptions:
                descriptions.append(description)
        if descriptions:
            return "；".join(descriptions[:4])[:500]
        if not entity.get("fact_graph_managed"):
            return str(entity.get("description") or "").strip()
        return ""

    def expand_memory_graph_for_facts(self, fact_ids, *, max_entities=8):
        """Expand the entities explicitly linked to the recalled fact rows."""
        normalized_fact_ids = set()
        for value in fact_ids or []:
            try:
                normalized_fact_ids.add(int(value))
            except (TypeError, ValueError):
                continue
        if not normalized_fact_ids:
            return []
        entity_ids = []
        seen_ids = set()
        current_revisions = self._current_graph_fact_revisions()
        for link in self.fact_entity_links.all():
            try:
                fact_id = int(link.get("fact_id"))
                entity_id = int(link.get("entity_id"))
            except (TypeError, ValueError):
                continue
            link_revision = self._normalize_semantic_fact_revision(
                link.get("source_fact_revision"), default=current_revisions.get(fact_id) or 1
            )
            if (
                fact_id not in normalized_fact_ids
                or current_revisions.get(fact_id) != link_revision
                or entity_id in seen_ids
            ):
                continue
            seen_ids.add(entity_id)
            entity_ids.append(entity_id)
        anchors = [self.entities.get(doc_id=entity_id) for entity_id in entity_ids]
        return self._expand_memory_graph_entities(
            [entity for entity in anchors if entity],
            max_entities=max_entities,
        )

    def _expand_memory_graph_entities(self, anchors, *, max_entities=8):
        """Render bounded one-hop context for resolved entity rows."""
        results = []
        Rel = Query()
        current_revisions = self._current_graph_fact_revisions()
        for entity in anchors[:max_entities]:
            attributes = []
            for row in self.find_attributes_by_entity(entity.doc_id):
                source_fact_id = row.get("source_fact_id")
                if source_fact_id is None:
                    attributes.append(dict(row))
                    continue
                try:
                    fact_id = int(source_fact_id)
                except (TypeError, ValueError):
                    continue
                revision = self._normalize_semantic_fact_revision(
                    row.get("source_fact_revision"),
                    default=current_revisions.get(fact_id) or 1,
                )
                if current_revisions.get(fact_id) == revision:
                    attributes.append(dict(row))
            related = []
            seen_edges = set()
            outgoing = self.relationships.search(Rel.source_id == entity.doc_id)
            incoming = self.relationships.search(Rel.target_id == entity.doc_id)
            # Relations are mutual associations; no inverse rows.  Deduplicate
            # the same neighbor/label/category seen from both directions.
            for relation, direction in [(row, "outgoing") for row in outgoing] + [(row, "incoming") for row in incoming]:
                if not self._relation_has_current_support(relation, current_revisions):
                    continue
                neighbor_id = relation.get("target_id") if direction == "outgoing" else relation.get("source_id")
                neighbor = self.entities.get(doc_id=int(neighbor_id)) if neighbor_id is not None else None
                if not neighbor:
                    continue
                relation_type = relation.get("relation_type") or "related_to"
                category = relation.get("category") or "other"
                edge_key = (int(neighbor.doc_id), str(relation_type), str(category))
                if edge_key in seen_edges:
                    continue
                seen_edges.add(edge_key)
                related.append({
                    "id": neighbor.doc_id,
                    "name": neighbor.get("name") or "",
                    "description": self._current_entity_description(neighbor, current_revisions),
                    "relation": relation_type,
                    "category": category,
                    "direction": direction,
                    "attributes": [
                        dict(row) for row in self.find_attributes_by_entity(neighbor.doc_id)
                        if row.get("source_fact_id") is None
                        or current_revisions.get(int(row.get("source_fact_id") or 0))
                        == self._normalize_semantic_fact_revision(
                            row.get("source_fact_revision"),
                            default=current_revisions.get(int(row.get("source_fact_id") or 0)) or 1,
                        )
                    ],
                    "source_fact_ids": list(relation.get("source_fact_ids") or []),
                })
            results.append({
                "id": entity.doc_id,
                "name": entity.get("name") or "",
                "description": self._current_entity_description(entity, current_revisions),
                "attributes": attributes,
                "related_entities": related,
            })
        return results

    def upsert_semantic_fact(self, fact):
        with self.lock:
            doc_id = self._upsert_semantic_fact_locked(fact)
        self._schedule_memory_graph_projection([doc_id] if doc_id else [])
        return doc_id

    def _schedule_memory_graph_projection(self, fact_ids):
        # Alternate managers are used for imports/tests and must not enqueue
        # their local doc ids against the process-global database.
        if globals().get("db_manager") is not self:
            return
        try:
            from server.app.core_tool.core.main_manager.memory_graph_projector import (
                memory_graph_projector,
            )

            memory_graph_projector.schedule(fact_ids)
        except Exception:
            logger.debug("unable to schedule memory graph projection", exc_info=True)

    def _upsert_semantic_fact_locked(self, fact):
        """Upsert a long-term memory fact.

        Public semantic_* names are kept as stable entry points; internally this writes to
        memory_facts and treats the fact row as the primary retrieval unit.
        """
        if not isinstance(fact, dict):
            return None
        now_iso = datetime.now().isoformat()
        payload = self._build_memory_fact_payload(fact, now_iso=now_iso)
        if not payload:
            return None

        existing = self._find_memory_fact_by_identity(payload)
        if existing:
            existing_row = self._normalize_semantic_fact_row(existing)
            merged_refs = self._merge_semantic_fact_lists(
                existing_row.get("entity_refs"),
                payload.get("entity_refs"),
            )
            merged_mentions = self._merge_semantic_fact_mentions(
                existing_row.get("entity_mentions"),
                payload.get("entity_mentions"),
            )
            merged_episode_ids = self._merge_semantic_fact_lists(
                existing_row.get("source_episode_ids"),
                payload.get("source_episode_ids"),
            )
            merged_message_refs = self._normalize_source_message_refs(
                list(existing_row.get("source_message_refs") or [])
                + list(payload.get("source_message_refs") or [])
            )
            merged_evidence_snapshot = self._normalize_evidence_snapshot(
                list(existing_row.get("evidence_snapshot") or [])
                + list(payload.get("evidence_snapshot") or [])
            )
            next_source_type = payload["source_type"] or existing_row.get("source_type") or ""
            next_source_ref = payload["source_ref"] or existing_row.get("source_ref") or ""
            next_evidence_text = payload["evidence_text"] or existing_row.get("evidence_text") or ""
            next_evidence_level = self._stronger_evidence_level(
                existing_row.get("evidence_level"),
                payload.get("evidence_level"),
            )
            final_status = payload["status"]
            if existing_row["status"] == "ignored":
                final_status = "ignored"
            elif payload["status"] == "proposed" and existing_row["status"] == "confirmed":
                final_status = existing_row["status"]
            if payload["fact_type"] != "plan" and final_status == "resolved":
                final_status = "proposed"

            preserved_text = str(existing.get("text") or "").strip()
            if (
                existing_row["status"] == "confirmed"
                and existing_row.get("evidence_origin") == "manual"
                and preserved_text
            ):
                next_text = preserved_text
                next_subject = existing_row["subject"] or payload["subject"]
                next_predicate = existing_row["predicate"] or payload["predicate"]
                next_value = existing_row["value"] or payload["value"]
            else:
                next_text = payload["text"] or preserved_text
                next_subject = payload["subject"]
                next_predicate = payload["predicate"]
                next_value = payload["value"]
            updated = {
                "memory_id": existing_row.get("memory_id") or payload["memory_id"],
                "normalized_key": payload["normalized_key"],
                "content_hash": payload["content_hash"],
                "slot_key": payload.get("slot_key") or "",
                "slot_hash": payload.get("slot_hash") or "",
                "subject": next_subject,
                "predicate": next_predicate,
                "value": next_value,
                "text": next_text,
                "fact_type": payload["fact_type"],
                "status": final_status,
                "state": final_status,
                "memory_role": payload["memory_role"] or existing_row.get("memory_role") or "",
                "memory_domain": payload.get("memory_domain") or existing_row.get("memory_domain") or "",
                "subcategory": payload.get("subcategory") or existing_row.get("subcategory") or "",
                "resource_locator": payload.get("resource_locator") or existing_row.get("resource_locator") or "",
                "stability": payload["stability"] or existing_row.get("stability") or "",
                "entity_refs": merged_refs,
                "entity_mentions": merged_mentions,
                "observed_at": self._latest_non_empty_timestamp(
                    existing_row.get("observed_at"),
                    payload.get("observed_at"),
                ),
                "last_observed_at": self._latest_non_empty_timestamp(
                    existing_row.get("last_observed_at") or existing_row.get("observed_at"),
                    payload.get("last_observed_at") or payload.get("observed_at") or now_iso,
                ),
                "valid_at": self._earliest_non_empty_timestamp(
                    existing_row.get("valid_at"),
                    payload.get("valid_at"),
                ),
                "invalid_at": (
                    payload.get("invalid_at")
                    if "invalid_at" in fact
                    else existing_row.get("invalid_at") or ""
                ),
                "source_type": next_source_type,
                "source_ref": next_source_ref,
                "source_episode_ids": merged_episode_ids,
                "source_message_refs": merged_message_refs,
                "evidence_snapshot": merged_evidence_snapshot,
                "evidence_text": next_evidence_text,
                "evidence_level": next_evidence_level,
                "evidence_origin": (
                    payload.get("evidence_origin")
                    if payload.get("evidence_origin") in {"user", "manual"}
                    else existing_row.get("evidence_origin") or payload.get("evidence_origin") or "user"
                ),
                "expired_by_memory_id": existing_row.get("expired_by_memory_id") or "",
                "strength_base": max(
                    float(existing_row.get("strength_base") or 0.0),
                    float(payload.get("strength_base") or 0.0),
                ),
                "reinforcement_count": max(
                    self._normalize_fact_count(existing_row.get("reinforcement_count")),
                    self._normalize_fact_count(payload.get("reinforcement_count")),
                ),
                "last_reinforced_at": (
                    existing_row.get("last_reinforced_at")
                    or payload.get("last_reinforced_at")
                    or ""
                ),
                "pinned": bool(
                    existing_row.get("pinned") or payload.get("pinned")
                ),
                "projection_mode": payload.get("projection_mode") or existing_row.get("projection_mode") or "",
                "revision": int(existing_row.get("revision") or 1),
                "projection_revision": int(existing_row.get("projection_revision") or 0),
                "projection_status": existing_row.get("projection_status") or "pending",
                "reextract_entities": bool(existing_row.get("reextract_entities")),
                "created_at": existing_row.get("created_at") or payload.get("created_at") or now_iso,
                "updated_at": now_iso,
            }
            self.memory_facts.update(updated, doc_ids=[existing.doc_id])
            refreshed = self.memory_facts.get(doc_id=existing.doc_id)
            if refreshed:
                self._reindex_memory_fact(existing.doc_id, refreshed)
                self._supersede_memory_fact_slot(existing.doc_id, refreshed, now_iso)
                self._refresh_memory_fact_vector(existing.doc_id, refreshed)
            return existing.doc_id

        doc_id = self.memory_facts.insert(payload)
        refreshed = self.memory_facts.get(doc_id=doc_id)
        if refreshed:
            self._reindex_memory_fact(doc_id, refreshed)
            self._supersede_memory_fact_slot(doc_id, refreshed, now_iso)
            self._refresh_memory_fact_vector(doc_id, refreshed)
        return doc_id

    def _flush_deferred_memory_fact_vectors(self):
        upsert_ids = set(self._deferred_memory_fact_vector_upserts)
        delete_ids = set(self._deferred_memory_fact_vector_deletes)
        self._deferred_memory_fact_vector_upserts.clear()
        self._deferred_memory_fact_vector_deletes.clear()
        if not self.vector_sync_enabled or (not upsert_ids and not delete_ids):
            return

        try:
            vector_store = _get_fact_vector_store()
            if hasattr(vector_store, "embedding_available") and not vector_store.embedding_available():
                return

            payloads = []
            for doc_id in list(upsert_ids):
                row = self.memory_facts.get(doc_id=doc_id)
                if not row or not self._semantic_fact_vector_is_active(row):
                    delete_ids.add(doc_id)
                    continue
                payloads.append(self._project_semantic_fact_row(row, doc_id=doc_id))

            delete_ids.difference_update(
                payload.get("id") for payload in payloads if payload.get("id") is not None
            )
            if delete_ids:
                if hasattr(vector_store, "delete_facts"):
                    vector_store.delete_facts([str(doc_id) for doc_id in delete_ids])
                else:
                    for doc_id in delete_ids:
                        vector_store.delete_fact(str(doc_id))
            if payloads:
                vector_store.upsert_facts(payloads)
        except Exception as exc:
            logger.debug("deferred memory fact vector sync failed: %s", exc)

    def find_memory_fact_by_source_ref(self, source_ref, *, active_only=True):
        wanted = str(source_ref or "").strip()
        if not wanted:
            return None
        active = self._active_memory_fact_statuses() if active_only else None
        for stored in self.memory_facts.all():
            row = self._normalize_semantic_fact_row(stored)
            if str(row.get("source_ref") or "").strip() != wanted:
                continue
            if active is not None and str(row.get("status") or "") not in active:
                continue
            row["__doc_id"] = getattr(stored, "doc_id", None)
            return row
        return None

    def upsert_semantic_facts(self, facts):
        with self.lock:
            doc_ids = self._upsert_semantic_facts_locked(facts)
        self._schedule_memory_graph_projection(doc_ids)
        return doc_ids

    def _compact_work_preference_candidates(self, *, limit=24):
        """Keep automatic preference memory small without deleting user-confirmed facts."""
        rows = []
        for stored in self.memory_facts.all():
            row = self._normalize_semantic_fact_row(stored)
            if row.get("memory_domain") != DOMAIN_PREFERENCE:
                continue
            if row.get("status") not in self._active_memory_fact_statuses():
                continue
            row["__doc_id"] = getattr(stored, "doc_id", None)
            rows.append(row)
        if not rows:
            return

        status_rank = {"confirmed": 3, "proposed": 2}
        rows.sort(
            key=lambda row: (
                status_rank.get(str(row.get("status") or ""), 0),
                str(row.get("updated_at") or row.get("valid_at") or ""),
            ),
            reverse=True,
        )

        kept = []
        replace = []
        for row in rows:
            text_terms = self._memory_bigrams(row.get("text") or "")
            duplicate = None
            for winner in kept:
                winner_terms = self._memory_bigrams(winner.get("text") or "")
                union = text_terms | winner_terms
                similarity = len(text_terms & winner_terms) / max(1, len(union))
                if similarity >= 0.9:
                    duplicate = winner
                    break
            if duplicate is not None and row.get("status") == "proposed":
                replace.append((row, duplicate))
                continue
            kept.append(row)

        protected = [row for row in kept if row.get("status") == "confirmed"]
        automatic = [row for row in kept if row.get("status") != "confirmed"]
        allowed_automatic = max(0, int(limit or 24) - len(protected))
        for row in automatic[allowed_automatic:]:
            if row.get("status") == "proposed":
                replace.append((row, None))

        now_iso = datetime.now().isoformat()
        seen_ids = set()
        for row, winner in replace:
            doc_id = row.get("__doc_id")
            if not doc_id or doc_id in seen_ids:
                continue
            seen_ids.add(doc_id)
            patch = {
                "status": "expired",
                "state": "expired",
                "invalid_at": now_iso,
                "updated_at": now_iso,
                "expired_by_memory_id": str((winner or {}).get("memory_id") or ""),
            }
            self.memory_facts.update(patch, doc_ids=[doc_id])
            refreshed = self.memory_facts.get(doc_id=doc_id)
            if refreshed:
                self._reindex_memory_fact(doc_id, refreshed)
            self._remove_memory_fact_from_slot_index(doc_id)
            self._delete_memory_fact_vector(doc_id)
            self._schedule_memory_graph_projection([doc_id])

    def _upsert_semantic_facts_locked(self, facts):
        fact_list = [fact for fact in (facts or []) if isinstance(fact, dict)]
        if not fact_list:
            return []

        now_iso = datetime.now().isoformat()
        prepared = []
        for position, fact in enumerate(fact_list):
            payload = self._build_memory_fact_payload(fact, now_iso=now_iso)
            if not payload:
                continue
            normalized_key = payload["normalized_key"]
            group_key = ""
            if payload["status"] in self._active_memory_fact_statuses():
                group_key = self._build_semantic_fact_slot_key(payload)
            prepared.append((position, fact, payload, group_key))

        # Collapse the incoming batch before touching TinyDB. Exact duplicates
        # share one row; within a conflict slot, the last incoming value wins.
        # This prevents thousands of same-slot facts from falling back to
        # thousands of JSON rewrites.
        status_rank = {
            "ignored": 0,
            "expired": 0,
            "proposed": 1,
            "confirmed": 3,
        }
        representative_by_key = {}
        positions_by_key = {}
        for position, fact, payload, group_key in prepared:
            key = payload["normalized_key"]
            positions_by_key.setdefault(key, []).append(position)
            previous = representative_by_key.get(key)
            if previous:
                previous_payload = previous[2]
                payload["entity_refs"] = self._merge_semantic_fact_lists(
                    previous_payload.get("entity_refs"), payload.get("entity_refs")
                )
                payload["entity_mentions"] = self._merge_semantic_fact_mentions(
                    previous_payload.get("entity_mentions"), payload.get("entity_mentions")
                )
                payload["source_episode_ids"] = self._merge_semantic_fact_lists(
                    previous_payload.get("source_episode_ids"), payload.get("source_episode_ids")
                )
                payload["source_message_refs"] = self._normalize_source_message_refs(
                    list(previous_payload.get("source_message_refs") or [])
                    + list(payload.get("source_message_refs") or [])
                )
                payload["evidence_snapshot"] = self._normalize_evidence_snapshot(
                    list(previous_payload.get("evidence_snapshot") or [])
                    + list(payload.get("evidence_snapshot") or [])
                )
                payload["evidence_level"] = self._stronger_evidence_level(
                    previous_payload.get("evidence_level"), payload.get("evidence_level")
                )
                previous_origin = str(previous_payload.get("evidence_origin") or "").strip().lower()
                current_origin = str(payload.get("evidence_origin") or "").strip().lower()
                if previous_origin in {"user", "manual"} and current_origin not in {"user", "manual"}:
                    payload["evidence_origin"] = previous_origin
                    payload["evidence_text"] = (
                        previous_payload.get("evidence_text") or payload.get("evidence_text") or ""
                    )
                else:
                    payload["evidence_text"] = (
                        payload.get("evidence_text") or previous_payload.get("evidence_text") or ""
                    )
                if status_rank.get(str(previous_payload.get("status") or ""), 1) > status_rank.get(
                    str(payload.get("status") or ""), 1
                ):
                    payload["status"] = previous_payload.get("status")
                    payload["state"] = previous_payload.get("status")
                payload["observed_at"] = self._latest_non_empty_timestamp(
                    previous_payload.get("observed_at"), payload.get("observed_at")
                )
                payload["last_observed_at"] = self._latest_non_empty_timestamp(
                    previous_payload.get("last_observed_at") or previous_payload.get("observed_at"),
                    payload.get("last_observed_at") or payload.get("observed_at"),
                )
                payload["valid_at"] = self._earliest_non_empty_timestamp(
                    previous_payload.get("valid_at"), payload.get("valid_at")
                )
                payload["created_at"] = self._earliest_non_empty_timestamp(
                    previous_payload.get("created_at"), payload.get("created_at")
                )
            representative_by_key[key] = (position, fact, payload, group_key)

        slot_winner_key = {}
        slot_winner_rank = {}
        for key, (position, _fact, _payload, group_key) in sorted(
            representative_by_key.items(), key=lambda item: item[1][0]
        ):
            if group_key:
                candidate_rank = status_rank.get(str(_payload.get("status") or ""), 1)
                current_rank = slot_winner_rank.get(group_key, -1)
                if candidate_rank >= current_rank:
                    slot_winner_key[group_key] = key
                    slot_winner_rank[group_key] = candidate_rank

        winners = []
        winner_key_for_key = {}
        for key, representative in representative_by_key.items():
            group_key = representative[3]
            winner_key = slot_winner_key.get(group_key, key) if group_key else key
            winner_key_for_key[key] = winner_key
            if winner_key == key:
                winners.append(representative)

        self._ensure_memory_fact_search_indexes()
        self._ensure_memory_fact_slot_index()

        safe_rows = []
        slow_rows = []
        for position, fact, payload, group_key in winners:
            existing = self._find_memory_fact_by_identity(payload)
            slot_hash = payload.get("slot_hash") or ""
            with self._memory_fact_index_lock:
                conflict_ids = set(self._memory_fact_slot_index.get(slot_hash, set())) if slot_hash else set()
            if existing or conflict_ids:
                slow_rows.append((payload["normalized_key"], payload))
            else:
                safe_rows.append((payload["normalized_key"], payload, group_key))

        result_by_key = {}
        is_outer_batch = not self._defer_memory_fact_vector_sync
        if is_outer_batch:
            self._defer_memory_fact_vector_sync = True
        try:
            if safe_rows:
                doc_ids = self.memory_facts.insert_multiple(
                    [payload for _, payload, _ in safe_rows]
                )
                for (normalized_key, payload, group_key), doc_id in zip(safe_rows, doc_ids):
                    result_by_key[normalized_key] = doc_id
                    self._reindex_memory_fact(doc_id, payload)
                    if group_key:
                        self._index_memory_fact_slot(doc_id, payload.get("slot_hash") or "")
                    self._refresh_memory_fact_vector(doc_id, payload)

            for normalized_key, payload in slow_rows:
                doc_id = self._upsert_semantic_fact_locked(payload)
                if doc_id:
                    result_by_key[normalized_key] = doc_id
        finally:
            if is_outer_batch:
                self._defer_memory_fact_vector_sync = False
                self._flush_deferred_memory_fact_vectors()
                self._compact_work_preference_candidates(limit=24)
        result_by_position = {}
        for key, positions in positions_by_key.items():
            winner_key = winner_key_for_key.get(key, key)
            doc_id = result_by_key.get(winner_key)
            if doc_id:
                for position in positions:
                    result_by_position[position] = doc_id
        return [result_by_position[position] for position in sorted(result_by_position)]

    @classmethod
    def semantic_fact_relevance_score(cls, row):
        """Normalize semantic recall signals onto a shared 0..1 scale."""
        try:
            lexical = max(0.0, min(float(row.get("keyword_overlap") or 0.0), 1.0))
        except (TypeError, ValueError):
            lexical = 0.0
        try:
            vector = max(0.0, min(float(row.get("vector_confidence") or 0.0), 1.0))
        except (TypeError, ValueError):
            vector = 0.0
        if lexical and vector:
            relevance = 0.45 * lexical + 0.55 * vector + 0.08
        else:
            relevance = max(lexical, vector)

        normalized = cls._normalize_semantic_fact_row(row)
        status = str(normalized.get("status") or "").strip().lower()
        evidence = str(normalized.get("evidence_level") or "").strip().lower()
        if status == "confirmed":
            relevance += 0.06
        elif status == "proposed":
            relevance -= 0.03
        relevance += {
            "confirmed": 0.05,
            "stated": 0.03,
            "inferred": -0.02,
            "weak": -0.06,
        }.get(evidence, 0.0)
        # Fold the same role/stability signal that Full Retrieval used to add
        # afterwards into the single shared score.  Scout and Full then rank on
        # exactly one formula.
        role = str(normalized.get("memory_role") or "").strip().lower()
        if role in {"constraint", "routine", "preference", "goal"}:
            relevance += 0.04
        if str(normalized.get("stability") or "").strip().lower() == "stable":
            relevance += 0.03
        try:
            strength = max(0.0, min(float(row.get("strength") or 1.0), 1.0))
        except (TypeError, ValueError):
            strength = 1.0
        relevance *= 0.85 + 0.15 * strength
        return round(max(0.0, min(relevance, 1.0)), 4)

    def query_semantic_facts(
        self,
        query_text,
        top_k=8,
        predicates=None,
        *,
        fact_types=None,
        statuses=None,
        domains=None,
        subcategories=None,
        time_scope="",
        use_vector=True,
    ):
        limit = max(1, int(top_k or 8))
        query = str(query_text or "").strip()
        allowed_predicates = self._semantic_fact_allowed_predicates(predicates)
        allowed_fact_types = self._semantic_fact_allowed_types(fact_types)
        allowed_statuses = self._semantic_fact_allowed_statuses(statuses)
        allowed_domains = {
            normalize_domain(item) for item in (domains or []) if normalize_domain(item)
        }
        allowed_subcategories = {
            normalize_subcategory(item) for item in (subcategories or []) if normalize_subcategory(item)
        }

        query_terms = self._memory_bigrams(query) if query else set()
        candidate_ids = self._memory_fact_lexical_candidate_ids(query_terms) if query else {
            getattr(row, "doc_id", None) for row in self.memory_facts.all()
        }
        candidate_ids.discard(None)
        vector_metadata = {}
        if query and self.vector_sync_enabled and bool(use_vector):
            try:
                vector_store = _get_fact_vector_store()
                if hasattr(vector_store, "embedding_available") and not vector_store.embedding_available():
                    vector_hits = []
                else:
                    vector_hits = vector_store.search_similar_facts(
                        query,
                        top_k=max(limit * 3, 12),
                    )
            except Exception as exc:
                logger.debug("memory fact vector search failed: %s", exc)
                vector_hits = []
            for rank, hit in enumerate(vector_hits):
                try:
                    doc_id = int(hit.get("id"))
                except Exception:
                    continue
                candidate_ids.add(doc_id)
                vector_metadata.setdefault(doc_id, {})
                vector_metadata[doc_id]["vector_confidence"] = max(
                    float(vector_metadata[doc_id].get("vector_confidence") or 0.0),
                    float(hit.get("confidence") or 0.0),
                )
                vector_metadata[doc_id]["vector_rank"] = min(
                    int(vector_metadata[doc_id].get("vector_rank", rank)),
                    rank,
                )

        candidates = {}
        for doc_id in candidate_ids:
            with self._memory_fact_index_lock:
                stored = self._memory_fact_search_rows.get(doc_id)
            if stored:
                stored = dict(stored)
            else:
                stored = self.memory_facts.get(doc_id=doc_id)
            if not stored:
                continue
            row = self._normalize_semantic_fact_row(stored)
            if not self._semantic_fact_matches_filters(
                row,
                allowed_predicates=allowed_predicates,
                allowed_fact_types=allowed_fact_types,
                allowed_statuses=allowed_statuses,
                allowed_domains=allowed_domains,
                allowed_subcategories=allowed_subcategories,
                time_scope=time_scope,
            ):
                continue
            row["__doc_id"] = doc_id
            searchable = self._semantic_fact_searchable_text(row)
            overlap = self._memory_overlap_score_from_terms(query_terms, searchable) if query else 0.0
            if query and overlap <= 0 and doc_id not in vector_metadata:
                continue
            candidates[doc_id] = {"row": row, **vector_metadata.get(doc_id, {})}
            candidates[doc_id]["overlap"] = max(
                float(candidates[doc_id].get("overlap") or 0.0),
                overlap,
            )

        scored = []
        for doc_id, bundle in candidates.items():
            row = bundle["row"]
            overlap = float(bundle.get("overlap") or 0.0)
            vector_confidence = float(bundle.get("vector_confidence") or 0.0)
            vector_rank = bundle.get("vector_rank")
            rank_bonus = 0.0
            if vector_rank is not None:
                rank_bonus = 1.0 / (60.0 + float(vector_rank) + 1.0)
            try:
                from server.app.core_tool.core.main_manager.fact_user_feedback import (
                    query_time_staleness_penalty,
                )

                stale_pen = query_time_staleness_penalty(row)
            except Exception:
                stale_pen = 0.0
            score = (
                overlap * 0.7
                + vector_confidence * 0.65
                + rank_bonus * 4.0
                + self._semantic_fact_recency_bonus(row) * 0.12
                + self._semantic_fact_state_bonus(row)
                + self._semantic_fact_evidence_bonus(row)
                + stale_pen
            )
            if not query:
                score += 0.08
            # proposed is recallable but never outranks a confirmed peer of the same slot
            if str(row.get("status") or "") == "proposed":
                score -= 0.04
            # Slow forgetting: dormant facts remain retrievable but rank lower.
            strength = self._semantic_fact_effective_strength(row)
            score *= 0.85 + 0.3 * strength
            enriched = dict(row)
            enriched["id"] = doc_id
            # Keep the public score field on the same 0..1 contract as
            # relevance_score; callers should not receive a raw >1 BM25 score.
            enriched["score"] = round(max(0.0, min(score, 1.0)), 6)
            enriched["strength"] = strength
            if vector_confidence:
                enriched["vector_confidence"] = vector_confidence
            if overlap:
                enriched["keyword_overlap"] = overlap
            enriched["relevance_score"] = self.semantic_fact_relevance_score(enriched)
            scored.append(enriched)

        # Dedup: exact normalized_key + conflict slot (preference/constraint/…)
        collapsed = self._collapse_semantic_fact_slots(scored)
        # re-attach scores from scored map
        score_by_id = {
            str(item.get("id") or item.get("__doc_id")): float(item.get("score") or 0.0)
            for item in scored
        }
        relevance_by_id = {
            str(item.get("id") or item.get("__doc_id")): float(item.get("relevance_score") or 0.0)
            for item in scored
        }
        for item in collapsed:
            kid = str(item.get("id") or item.get("__doc_id") or "")
            if kid in score_by_id:
                item["score"] = score_by_id[kid]
                item["relevance_score"] = relevance_by_id.get(kid, 0.0)
        collapsed.sort(
            key=lambda item: float(item.get("relevance_score") or 0.0),
            reverse=True,
        )
        result = []
        for item in collapsed[:limit]:
            clean_item = dict(item)
            clean_item.pop("__memory_normalized", None)
            result.append(clean_item)
        return result

    def probe_semantic_facts(
        self,
        query_text,
        *,
        lexical_limit: int = 6,
        vector_limit: int = 6,
        time_scope: str = "",
    ):
        """Return bounded, content-free lexical and vector recall signals.

        This is the supervisor scout boundary: it shares the same fact index
        and active-memory filters as full recall, but deliberately returns no
        memory text/value.  The caller can decide whether a full retrieval is
        warranted without leaking a candidate into prompt context.
        """
        query = str(query_text or "").strip()
        if not query:
            return {"lexical": [], "vector": []}

        def _meta(row, *, vector_confidence=0.0, vector_rank=None):
            normalized = self._normalize_semantic_fact_row(row)
            payload = {
                "id": int(row.get("id") or row.get("__doc_id") or 0),
                "memory_id": str(normalized.get("memory_id") or ""),
                "status": str(normalized.get("status") or ""),
                "memory_role": str(normalized.get("memory_role") or ""),
                "memory_domain": str(normalized.get("memory_domain") or ""),
                "keyword_overlap": float(row.get("keyword_overlap") or 0.0),
                "vector_confidence": float(vector_confidence or row.get("vector_confidence") or 0.0),
                "strength": self._semantic_fact_effective_strength(normalized),
            }
            payload["relevance_score"] = self.semantic_fact_relevance_score({**normalized, **payload})
            if vector_rank is not None:
                payload["vector_rank"] = int(vector_rank)
            return payload

        try:
            lexical_rows = self.query_semantic_facts(
                query,
                top_k=max(1, min(int(lexical_limit), 12)),
                time_scope=time_scope,
                use_vector=False,
            )
        except Exception:
            lexical_rows = []
        lexical = [_meta(row) for row in lexical_rows]

        vector = []
        try:
            vector_store = _get_fact_vector_store()
            vector_hits = (
                vector_store.search_similar_facts(
                    query,
                    top_k=max(1, min(int(vector_limit), 12)),
                )
                if not hasattr(vector_store, "embedding_available") or vector_store.embedding_available()
                else []
            )
            for rank, hit in enumerate(vector_hits):
                try:
                    doc_id = int(hit.get("id"))
                except (TypeError, ValueError):
                    continue
                with self._memory_fact_index_lock:
                    stored = self._memory_fact_search_rows.get(doc_id)
                stored = dict(stored) if stored else self.memory_facts.get(doc_id=doc_id)
                if not stored:
                    continue
                normalized = self._normalize_semantic_fact_row(stored)
                if not self._semantic_fact_matches_filters(normalized, time_scope=time_scope):
                    continue
                normalized["id"] = doc_id
                query_terms = self._memory_bigrams(query)
                searchable = self._semantic_fact_searchable_text(normalized)
                overlap = self._memory_overlap_score_from_terms(query_terms, searchable)
                if overlap:
                    normalized["keyword_overlap"] = overlap
                vector.append(
                    _meta(
                        normalized,
                        vector_confidence=float(hit.get("confidence") or 0.0),
                        vector_rank=rank,
                    )
                )
        except Exception as exc:
            logger.debug("semantic scout vector probe failed: %s", exc)

        return {"lexical": lexical, "vector": vector}

    def query_semantic_facts_by_entity_refs(
        self,
        entity_names,
        top_k=8,
        predicates=None,
        query_text="",
        *,
        fact_types=None,
        statuses=None,
        domains=None,
        subcategories=None,
        time_scope="",
    ):
        normalized_entities = {
            self._memory_normalize_text(normalize_self_reference(name))
            for name in (entity_names or [])
            if str(name or "").strip()
        }
        if not normalized_entities:
            return []

        allowed_predicates = self._semantic_fact_allowed_predicates(predicates)
        allowed_fact_types = self._semantic_fact_allowed_types(fact_types)
        allowed_statuses = self._semantic_fact_allowed_statuses(statuses)
        allowed_domains = {
            normalize_domain(item) for item in (domains or []) if normalize_domain(item)
        }
        allowed_subcategories = {
            normalize_subcategory(item) for item in (subcategories or []) if normalize_subcategory(item)
        }
        scored = []
        for doc_id in self._memory_fact_entity_candidate_ids(normalized_entities):
            with self._memory_fact_index_lock:
                row = self._memory_fact_search_rows.get(doc_id)
            if row:
                row = dict(row)
            else:
                row = self.memory_facts.get(doc_id=doc_id)
            if not row:
                continue
            if not self._semantic_fact_matches_filters(
                row,
                allowed_predicates=allowed_predicates,
                allowed_fact_types=allowed_fact_types,
                allowed_statuses=allowed_statuses,
                allowed_domains=allowed_domains,
                allowed_subcategories=allowed_subcategories,
                time_scope=time_scope,
            ):
                continue
            normalized_row = self._normalize_semantic_fact_row(row)
            refs = [
                self._memory_normalize_text(item)
                for item in (normalized_row.get("entity_refs") or [])
                if str(item or "").strip()
            ]
            if not refs:
                continue
            matched_refs = {
                ref
                for ref in refs
                if ref in normalized_entities
                or any(ref and (ref in entity or entity in ref) for entity in normalized_entities)
            }
            if not matched_refs:
                continue

            searchable = self._semantic_fact_searchable_text(normalized_row)
            overlap = self._memory_overlap_score(query_text, searchable) if query_text else 0.0
            # Entity expansion is a candidate generator, not a separate score
            # scale.  Start from the shared relevance formula and add only a
            # bounded entity-ref prior.
            score_row = dict(normalized_row)
            score_row["keyword_overlap"] = overlap
            score_row["strength"] = self._semantic_fact_effective_strength(normalized_row)
            relevance = self.semantic_fact_relevance_score(score_row)
            relevance = min(1.0, relevance + min(0.12, 0.03 * len(matched_refs)))
            enriched = self._project_semantic_fact_row(
                normalized_row,
                doc_id=doc_id,
                score=relevance,
                matched_entity_refs=sorted(matched_refs),
            )
            if overlap:
                enriched["keyword_overlap"] = overlap
            enriched["relevance_score"] = round(relevance, 4)
            scored.append(enriched)

        collapsed = self._collapse_semantic_fact_slots(scored)
        collapsed.sort(key=lambda item: item.get("relevance_score", 0.0), reverse=True)
        return collapsed[: max(1, int(top_k))]

    def list_semantic_facts(
        self,
        limit=120,
        fact_types=None,
        states=None,
        statuses=None,
        *,
        fact_ids=None,
        created_from=None,
        created_to=None,
        time_scope=None,
        sort_by="created_at",
        include_expired=False,
        memory_domains=None,
        memory_roles=None,
        source_types=None,
        evidence_origins=None,
        exclude_source_types=None,
    ):
        """Panel/management list: include proposed/ignored so users can confirm or dismiss.

        Retrieval still uses query_semantic_facts which skips ignored/expired.

        Date filters use fact ``created_at`` (fallback ``updated_at``):
        - ``created_from`` / ``created_to``: ISO date or datetime strings
        - ``time_scope``: today | yesterday | last_week | last_month | YYYY-MM-DD
        """
        allowed_fact_types = self._semantic_fact_allowed_types(fact_types)
        allowed_states = self._semantic_fact_allowed_statuses(list(states or []) + list(statuses or []))
        allowed_domains = {str(item).strip().lower() for item in (memory_domains or []) if str(item).strip()}
        allowed_roles = {str(item).strip().lower() for item in (memory_roles or []) if str(item).strip()}
        allowed_sources = {str(item).strip().lower() for item in (source_types or [])}
        allowed_origins = {str(item).strip().lower() for item in (evidence_origins or [])}
        excluded_sources = {str(item).strip().lower() for item in (exclude_source_types or [])}

        from_dt = self._parse_memory_timestamp(created_from) if created_from else None
        to_dt = self._parse_memory_timestamp(created_to) if created_to else None
        # Date-only upper bound → end of that day
        if to_dt is not None and str(created_to or "").strip() and len(str(created_to).strip()) <= 10:
            to_dt = to_dt.replace(hour=23, minute=59, second=59, microsecond=999999)

        requested_fact_ids = []
        seen_fact_ids = set()
        for value in fact_ids or []:
            try:
                doc_id = int(value)
            except (TypeError, ValueError):
                continue
            if doc_id <= 0 or doc_id in seen_fact_ids:
                continue
            seen_fact_ids.add(doc_id)
            requested_fact_ids.append(doc_id)

        if requested_fact_ids:
            source_rows = []
            for doc_id in requested_fact_ids:
                row = self.memory_facts.get(doc_id=doc_id)
                if row is not None:
                    source_rows.append(row)
        else:
            source_rows = self.memory_facts.all()

        rows = []
        for row in source_rows:
            doc_id = getattr(row, "doc_id", None)
            normalized_row = self._normalize_semantic_fact_row(row)
            status = normalized_row["status"]
            if allowed_states:
                if status not in allowed_states:
                    continue
            else:
                # Default panel: hide expired facts unless explicitly requested.
                if status == "expired" and not include_expired:
                    continue
            if allowed_fact_types and normalized_row["fact_type"] not in allowed_fact_types:
                continue
            if allowed_domains and str(normalized_row.get("memory_domain") or "").strip().lower() not in allowed_domains:
                continue
            if allowed_roles and str(normalized_row.get("memory_role") or "").strip().lower() not in allowed_roles:
                continue
            source_type = str(normalized_row.get("source_type") or "").strip().lower()
            evidence_origin = str(normalized_row.get("evidence_origin") or "").strip().lower()
            if allowed_sources and source_type not in allowed_sources:
                continue
            if allowed_origins and evidence_origin not in allowed_origins:
                continue
            if source_type in excluded_sources:
                continue
            if time_scope and not self._semantic_fact_matches_time_scope(normalized_row, time_scope):
                continue

            created_dt = self._parse_memory_timestamp(normalized_row.get("created_at")) or self._parse_memory_timestamp(
                normalized_row.get("updated_at")
            )
            if from_dt is not None:
                if created_dt is None or created_dt < from_dt:
                    continue
            if to_dt is not None:
                if created_dt is None or created_dt > to_dt:
                    continue

            normalized_row["__doc_id"] = doc_id
            rows.append(
                self._project_semantic_fact_row(
                    normalized_row,
                    doc_id=doc_id,
                )
            )

        if requested_fact_ids:
            order = {doc_id: index for index, doc_id in enumerate(requested_fact_ids)}
            rows.sort(key=lambda item: order.get(item.get("id"), len(order)))
        else:
            sort_key = str(sort_by or "created_at").strip().lower()
            if sort_key in {"created_at", "created", "joined"}:
                rows.sort(
                    key=lambda item: str(item.get("created_at") or item.get("updated_at") or ""),
                    reverse=True,
                )
            else:
                rows.sort(key=self._semantic_fact_sort_key, reverse=True)
        return rows[: max(1, int(limit))]

    def update_semantic_fact(self, fact_id, patch):
        with self.lock:
            updated = self._update_semantic_fact_locked(fact_id, patch)
        if updated:
            self._schedule_memory_graph_projection([fact_id])
        return updated

    def _update_semantic_fact_locked(self, fact_id, patch):
        if not isinstance(patch, dict):
            raise SemanticFactPatchError("Semantic fact patch must be a JSON object")

        try:
            doc_id = int(fact_id)
        except Exception:
            raise SemanticFactPatchError("Semantic fact id is invalid")

        existing = self.memory_facts.get(doc_id=doc_id)
        if not existing:
            return None
        existing_row = self._normalize_semantic_fact_row(existing)

        now_iso = datetime.now().isoformat()
        # A manual text edit is an explicit user confirmation.
        patch_body = dict(patch)
        if "text" in patch_body and "status" not in patch_body and "state" not in patch_body:
            next_text = str(patch_body.get("text") or "").strip()
            old_text = str(existing_row.get("text") or "").strip()
            if next_text and next_text != old_text:
                patch_body["status"] = "confirmed"
                patch_body["state"] = "confirmed"
        if "state" in patch_body and "status" not in patch_body:
            patch_body["status"] = patch_body.get("state")
        if str(patch_body.get("status") or "").strip().lower() == "ignored":
            patch_body.setdefault("invalid_at", now_iso)
        if str(patch_body.get("status") or "").strip().lower() == "confirmed":
            patch_body.setdefault("evidence_level", "confirmed")
            patch_body.setdefault("evidence_origin", "manual")
            if not patch_body.get("source_type"):
                patch_body["source_type"] = "user_confirmed"

        payload = self._build_memory_fact_payload(patch_body, now_iso=now_iso, existing=existing_row)
        if not payload:
            raise SemanticFactPatchError("subject, predicate and value are required")
        if not payload.get("text"):
            raise SemanticFactPatchError("text is required")

        projection_keys = (
            "text",
            "subject",
            "predicate",
            "value",
            "status",
            "projection_mode",
        )
        projection_changed = any(
            payload.get(key) != existing_row.get(key) for key in projection_keys
        )
        text_changed = str(payload.get("text") or "").strip() != str(
            existing_row.get("text") or ""
        ).strip()
        if projection_changed:
            payload["revision"] = int(existing_row.get("revision") or 1) + 1
            payload["projection_status"] = (
                "disabled"
                if str(payload.get("projection_mode") or "").lower() == "disabled"
                else "pending"
            )
            if text_changed:
                # The edited text is authoritative.  Old mentions are useful
                # only as disambiguation context and must not constrain the new
                # projection to entities that may no longer appear.
                payload["entity_mentions"] = []
                payload["entity_refs"] = self._normalize_semantic_fact_entity_refs(
                    [payload.get("subject")]
                )
                payload["reextract_entities"] = True

        duplicate = self._find_memory_fact_by_identity(payload, exclude_doc_id=doc_id)
        if duplicate:
            candidate = self._normalize_semantic_fact_row(duplicate)
            if candidate.get("status") not in {"ignored", "expired", "resolved"}:
                raise SemanticFactConflictError(
                    "Another semantic fact already uses the same subject/predicate/value"
                )

        self.memory_facts.update(payload, doc_ids=[doc_id])
        refreshed = self.memory_facts.get(doc_id=doc_id)
        if not refreshed:
            return None
        self._reindex_memory_fact(doc_id, refreshed)
        # Ignoring should not leave vector pulling dead claims
        if str(payload.get("status") or "") in {"ignored", "expired"}:
            self._remove_memory_fact_from_slot_index(doc_id)
            try:
                self._delete_memory_fact_vector(doc_id)
            except Exception:
                pass
        else:
            self._supersede_memory_fact_slot(doc_id, refreshed, now_iso)
            self._refresh_memory_fact_vector(doc_id, refreshed)
        return self._project_semantic_fact_row(refreshed, doc_id=doc_id)

    def reinforce_memory_facts(self, refs, *, step=FACT_STRENGTH_REINFORCE_STEP):
        """Raise strength for facts that were actually used in an answer.

        Retrieval candidates alone are noisy; the supervisor reports the facts
        that really fed the reply as ``memory_refs``.  Using them is the signal
        that keeps a memory alive, capped so a single phase cannot pin
        everything at 1.0.
        """
        now_iso = datetime.now().isoformat()
        updated = 0
        seen_targets = set()
        with self.lock:
            for ref in refs or []:
                doc_id = None
                memory_id = ""
                if isinstance(ref, dict):
                    raw_id = ref.get("id", ref.get("doc_id"))
                    memory_id = str(ref.get("memory_id") or "").strip()
                else:
                    raw_id = ref
                try:
                    doc_id = int(raw_id)
                except (TypeError, ValueError):
                    doc_id = None
                stored = self.memory_facts.get(doc_id=doc_id) if doc_id else None
                if stored is None and memory_id:
                    stored = self.memory_facts.get(Query().memory_id == memory_id)
                if stored is None:
                    continue
                normalized = self._normalize_semantic_fact_row(stored)
                if normalized.get("status") not in {"proposed", "confirmed"}:
                    continue
                base = float(normalized.get("strength_base") or 0.0)
                next_base = min(1.0, base + float(step) * (1.0 - base))
                target_id = getattr(stored, "doc_id", doc_id)
                if not target_id or target_id in seen_targets:
                    continue
                seen_targets.add(target_id)
                self.memory_facts.update(
                    {
                        "strength_base": round(next_base, 4),
                        "reinforcement_count": self._normalize_fact_count(
                            normalized.get("reinforcement_count")
                        )
                        + 1,
                        "last_reinforced_at": now_iso,
                    },
                    doc_ids=[target_id],
                )
                refreshed = self.memory_facts.get(doc_id=target_id)
                if refreshed:
                    self._reindex_memory_fact(target_id, refreshed)
                updated += 1
        return updated

    def apply_weight_decay(self, max_attention_level: float = 5.0, base_decay_rate: float = 0.02) -> bool:
        """Refresh graph support after fact-strength decay.

        Entity weights no longer form a second forgetting system.  The legacy
        parameters remain accepted for scheduled-job callers but are ignored.
        """
        del max_attention_level, base_decay_rate
        today = datetime.now().date()
        if self.last_decay_date == today:
            return False
        self._schedule_memory_graph_projection(
            [row.doc_id for row in self.memory_facts.all()]
        )
        self.last_decay_date = today
        return True

db_manager = DatabaseManager()

# 可以在应用启动时调用导入现有数据# db_manager.import_existing_data()

