"""Project graph -> one event fact + card attributes + similar-project edges.

This is deliberately a *read projection* of the project graph.  The graph and
its active experience cards remain the source for project work; the fact
layer only gets a compact event representation so project history can share the
same entity/relationship retrieval surface as ordinary events.

One project becomes one fact:

    event: 执行了项目「X」

Its attributes are exactly the active cards' experiences (title + practice).
No status, date, path, support count or other operational metadata is added.
"""

from __future__ import annotations

import logging
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

from server.app.core_tool.core.main_manager.memory_identity import normalize_self_reference
from server.app.core_tool.core.memory_domains import DOMAIN_EVENT
from server.app.core_tool.core.tinydb_util import db_manager

logger = logging.getLogger(__name__)

MAX_CARD_ATTRIBUTES = 12
MAX_SIMILAR_PROJECTS = 3
SIMILAR_RELATION = "相似项目"


def _project_capture_enabled(conversation_id: str) -> bool:
    cid = str(conversation_id or "").strip()
    if not cid:
        return False
    try:
        from server.app.core_tool.delegate_agent.agent_threads import (
            conversation_agent_store,
        )

        return conversation_agent_store.get_project_capture(cid)
    except Exception:
        return False


class ProjectEventProjector:
    """Idempotent projection from one project graph into the fact/entity layer."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        self._db_path = Path(db_path) if db_path else None

    def _project_db_path(self) -> Path:
        if self._db_path:
            return self._db_path
        from server.app.core_tool.project_memory import project_memory_service

        return Path(project_memory_service.db_path)

    def _snapshot(self, project_id: str) -> Dict[str, Any]:
        path = self._project_db_path()
        if not path.is_file():
            return {}
        conn = sqlite3.connect(str(path), timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            project = conn.execute(
                "SELECT project_id,title,summary,status,created_at,updated_at FROM projects WHERE project_id=?",
                (project_id,),
            ).fetchone()
            if not project:
                return {}
            cards = conn.execute(
                """SELECT c.card_id,c.title,c.card_kind,c.recommended_practice,c.updated_at
                     FROM experience_cards c
                     JOIN tasks t ON t.task_id=c.task_id
                    WHERE t.project_id=?
                    ORDER BY c.support_count DESC,c.updated_at DESC""",
                (project_id,),
            ).fetchall()
            domain_rows = conn.execute(
                """SELECT DISTINCT t.project_id AS project_id,d.domain_id AS domain_id,d.label AS label
                     FROM task_functional_domains td
                     JOIN tasks t ON t.task_id=td.task_id
                     JOIN functional_domains d ON d.domain_id=td.domain_id"""
            ).fetchall()
            project_rows = conn.execute("SELECT project_id,title FROM projects").fetchall()
            return {
                "project": dict(project),
                "cards": [dict(row) for row in cards],
                "domains": [dict(row) for row in domain_rows],
                "projects": [dict(row) for row in project_rows],
            }
        finally:
            conn.close()

    @staticmethod
    def _project_entity_name(project: Dict[str, Any]) -> str:
        title = str(project.get("title") or "").strip()
        return normalize_self_reference(title or str(project.get("project_id") or ""))

    def _similar_projects(self, snapshot: Dict[str, Any], project_id: str) -> List[Dict[str, Any]]:
        by_project: Dict[str, set[str]] = {}
        labels_by_domain: Dict[str, str] = {}
        for row in snapshot.get("domains") or []:
            pid = str(row.get("project_id") or "").strip()
            did = str(row.get("domain_id") or "").strip()
            if not pid or not did:
                continue
            by_project.setdefault(pid, set()).add(did)
            label = str(row.get("label") or "").strip()
            if label:
                labels_by_domain[did] = label
        current = by_project.get(project_id) or set()
        if not current:
            return []
        titles = {
            str(row.get("project_id") or "").strip(): str(row.get("title") or "").strip()
            for row in snapshot.get("projects") or []
        }
        ranked = []
        for other_id, domains in by_project.items():
            if not other_id or other_id == project_id:
                continue
            # The edge is semantically mutual.  Write it once from the
            # lexicographically smaller project id so a full re-projection does
            # not create a reverse duplicate.
            if project_id > other_id:
                continue
            shared = current & domains
            if not shared:
                continue
            labels = [labels_by_domain[item] for item in sorted(shared) if labels_by_domain.get(item)]
            ranked.append(
                {
                    "project_id": other_id,
                    "title": titles.get(other_id) or other_id,
                    "shared_count": len(shared),
                    "evidence": "同用途域：" + "、".join(labels[:3]),
                }
            )
        ranked.sort(key=lambda item: (int(item["shared_count"]), item["title"]), reverse=True)
        return ranked[:MAX_SIMILAR_PROJECTS]

    def _expire_stale_fact(self, source_ref: str, *, keep_value: str) -> None:
        old = db_manager.find_memory_fact_by_source_ref(source_ref)
        if not old:
            return
        doc_id = old.get("__doc_id")
        if not doc_id:
            return
        if str(old.get("value") or "").strip() == keep_value:
            return
        try:
            db_manager.update_semantic_fact(int(doc_id), {"status": "expired"})
            db_manager.remove_fact_graph_projection(int(doc_id))
        except Exception:
            logger.debug("unable to expire stale project event fact", exc_info=True)

    def sync_project(self, project_id: str) -> Dict[str, Any]:
        pid = str(project_id or "").strip()
        if not pid or not _project_capture_enabled(pid):
            return {"ok": False, "reason": "project_capture_disabled"}
        snapshot = self._snapshot(pid)
        project = snapshot.get("project") or {}
        title = self._project_entity_name(project)
        if not title:
            return {"ok": False, "reason": "missing_project_title"}

        source_ref = f"project:{pid}"
        self._expire_stale_fact(source_ref, keep_value=title)
        fact = {
            "subject": "用户",
            "predicate": "执行项目",
            "value": title,
            "text": f"执行了项目「{title}」",
            "fact_type": "fact",
            "status": "confirmed",
            "memory_role": "fact",
            "memory_domain": DOMAIN_EVENT,
            "source_type": "project_event",
            "source_ref": source_ref,
            "evidence_level": "confirmed",
            "evidence_origin": "manual",
            "projection_mode": "external",
            "entity_mentions": [
                {"name": "用户", "description": "当前系统使用者"},
                {
                    "name": title,
                    "description": str(project.get("summary") or "已执行项目").strip()[:500],
                },
            ],
        }
        doc_id = db_manager.upsert_semantic_fact(fact)
        if not doc_id:
            return {"ok": False, "reason": "fact_upsert_failed"}
        stored = db_manager.memory_facts.get(doc_id=doc_id)
        if not stored:
            return {"ok": False, "reason": "fact_missing_after_upsert"}

        fact_revision = int(stored.get("revision") or 1)
        user_entity_id = db_manager.upsert_memory_entity(
            "用户",
            "当前系统使用者",
            source_fact_id=doc_id,
            source_fact_revision=fact_revision,
        )
        project_entity_id = db_manager.upsert_memory_entity(
            title,
            description=str(project.get("summary") or "已执行项目").strip()[:500],
            source_fact_id=doc_id,
            source_fact_revision=fact_revision,
            identity_key=source_ref,
        )
        if not user_entity_id or not project_entity_id:
            return {"ok": False, "reason": "entity_upsert_failed"}

        links = [
            {
                "entity_id": int(user_entity_id),
                "mention_name": "用户",
                "surface_name": "用户",
                "description_at_extraction": "当前系统使用者",
            },
            {
                "entity_id": int(project_entity_id),
                "mention_name": title,
                "surface_name": title,
                "description_at_extraction": str(project.get("summary") or "已执行项目").strip()[:500],
            },
        ]

        attributes = []
        seen_attributes = set()
        for card in snapshot.get("cards") or []:
            practice = str(card.get("recommended_practice") or "").strip()
            if not practice:
                continue
            name = str(card.get("title") or card.get("card_kind") or "经验").strip()[:48]
            value = practice[:240]
            key = (name, value)
            if key in seen_attributes:
                continue
            seen_attributes.add(key)
            attributes.append(
                {
                    "entity_id": int(project_entity_id),
                    "name": name,
                    "value": value,
                    "evidence_text": "",
                }
            )
            if len(attributes) >= MAX_CARD_ATTRIBUTES:
                break

        relationships = []
        for similar in self._similar_projects(snapshot, pid):
            other_name = normalize_self_reference(similar.get("title"))
            if not other_name or other_name == title:
                continue
            other_id = db_manager.upsert_memory_entity(
                other_name,
                "已执行项目",
                identity_key=f"project:{similar.get('project_id')}",
            )
            if not other_id:
                continue
            relationships.append(
                {
                    "source_id": int(project_entity_id),
                    "target_id": int(other_id),
                    "relation_type": SIMILAR_RELATION,
                    "category": "other",
                    "weight": min(1.0, 0.5 + 0.1 * int(similar.get("shared_count") or 1)),
                    "evidence_text": str(similar.get("evidence") or "")[:180],
                }
            )

        db_manager.replace_fact_graph_projection(
            int(doc_id),
            links=links,
            attributes=attributes,
            relationships=relationships,
        )
        try:
            db_manager.garbage_collect_memory_graph()
        except Exception:
            logger.debug("project event graph GC failed", exc_info=True)
        return {
            "ok": True,
            "project_id": pid,
            "fact_id": int(doc_id),
            "attributes": len(attributes),
            "relations": len(relationships),
        }


project_event_projector = ProjectEventProjector()
