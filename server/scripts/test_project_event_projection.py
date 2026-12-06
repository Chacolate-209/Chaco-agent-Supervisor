from __future__ import annotations

import sqlite3
import sys
import tempfile
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.project_memory import project_event_projector as projector_module
from server.app.core_tool.project_memory.project_event_projector import ProjectEventProjector
from server.app.core_tool.project_memory.service import ProjectMemoryService


class _FakeFactTable:
    def __init__(self, db):
        self.db = db

    def get(self, doc_id=None):
        return self.db.facts.get(int(doc_id or 0))


class _FakeDb:
    def __init__(self):
        self.facts = {}
        self.entities = {}
        self.projection = {}
        self._next_fact = 1

    @property
    def memory_facts(self):
        return _FakeFactTable(self)

    def find_memory_fact_by_source_ref(self, source_ref, *, active_only=True):
        return None

    def upsert_semantic_fact(self, fact):
        doc_id = self._next_fact
        self._next_fact += 1
        self.facts[doc_id] = dict(fact)
        return doc_id

    def update_semantic_fact(self, doc_id, patch):
        self.facts.setdefault(int(doc_id), {}).update(patch)
        return self.facts[int(doc_id)]

    def remove_fact_graph_projection(self, doc_id):
        return None

    def upsert_memory_entity(self, name, description="", **kwargs):
        identity_key = str(kwargs.get("identity_key") or "")
        for entity_id, row in self.entities.items():
            if identity_key and row.get("identity_key") == identity_key:
                row.update({"name": name, "description": description})
                return entity_id
            if row["name"] == name and not identity_key and not row.get("identity_key"):
                return entity_id
        entity_id = len(self.entities) + 1
        self.entities[entity_id] = {
            "name": name,
            "description": description,
            "identity_key": identity_key,
        }
        return entity_id

    def replace_fact_graph_projection(self, fact_id, *, links, attributes, relationships):
        self.projection = {
            "fact_id": int(fact_id),
            "links": list(links),
            "attributes": list(attributes),
            "relationships": list(relationships),
        }

    def garbage_collect_memory_graph(self):
        return None


def _seed(db_path: Path) -> None:
    conn = sqlite3.connect(db_path)
    now = "2026-11-14T00:00:00Z"
    conn.execute(
        "INSERT INTO projects(project_id,title,summary,status,created_at,updated_at) VALUES(?,?,?,?,?,?)",
        ("p1", "Project A", "summary A", "active", now, now),
    )
    conn.execute(
        "INSERT INTO projects(project_id,title,summary,status,created_at,updated_at) VALUES(?,?,?,?,?,?)",
        ("p2", "Project B", "summary B", "active", now, now),
    )
    for task_id, project_id in (("t1", "p1"), ("t2", "p2")):
        conn.execute(
            "INSERT INTO tasks VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                task_id, project_id, task_id, "goal", "completed", "", "", "",
                "{}", "{}", "[]", now, now,
            ),
        )
    conn.execute(
        "INSERT INTO functional_domains VALUES(?,?,?,?,?)",
        ("d1", "PPT delivery", "shared purpose", now, now),
    )
    for task_id in ("t1", "t2"):
        conn.execute(
            "INSERT INTO task_functional_domains VALUES(?,?,?,?,?,?,?)",
            (task_id, "d1", "primary", "package_functional_scope", 1.0, now, now),
        )
    conn.execute(
        "INSERT INTO nodes VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            "n1", "key-1", "p1", "t1", "effective_practice", "Card title",
            "practice body", "kept", 0, "", "evidence", "{}", now, now,
        ),
    )
    conn.execute(
        "INSERT INTO experience_cards VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            "c1", "d1", "t1", "n1", "effective_practice", "Card title",
            "applicable", "Do the practice", "risk boundary", "evidence",
            '["n1"]', 1, now, now,
        ),
    )
    conn.commit()
    conn.close()


def main() -> None:
    with tempfile.TemporaryDirectory() as folder:
        project_db = Path(folder) / "project.db"
        service = ProjectMemoryService(project_db)
        _seed(project_db)
        # Touch the service only to prove the schema is the production schema.
        assert service.db_path == project_db

        fake = _FakeDb()
        original_db = projector_module.db_manager
        original_enabled = projector_module._project_capture_enabled
        projector_module.db_manager = fake  # type: ignore[assignment]
        projector_module._project_capture_enabled = lambda _cid: True  # type: ignore[assignment]
        try:
            result = ProjectEventProjector(project_db).sync_project("p1")
        finally:
            projector_module.db_manager = original_db
            projector_module._project_capture_enabled = original_enabled

        assert result["ok"] is True, result
        fact = fake.facts[1]
        assert fact["memory_domain"] == "event", fact
        assert fact["source_type"] == "project_event", fact
        assert fact["source_ref"] == "project:p1", fact
        assert fact["projection_mode"] == "external", fact
        assert fact["text"] == "执行了项目「Project A」", fact

        projection = fake.projection
        assert projection["fact_id"] == 1, projection
        assert len(projection["attributes"]) == 1, projection
        attribute = projection["attributes"][0]
        assert attribute["name"] == "Card title", attribute
        assert attribute["value"] == "Do the practice", attribute
        assert set(attribute) == {"entity_id", "name", "value", "evidence_text"}, attribute
        assert projection["relationships"], "shared functional domain should create a similar-project edge"
        relation = projection["relationships"][0]
        assert relation["relation_type"] == "相似项目", relation
        assert relation["category"] == "other", relation
        assert any(
            row.get("identity_key") == "project:p1"
            for row in fake.entities.values()
        ), fake.entities
        assert any(
            row.get("identity_key") == "project:p2"
            for row in fake.entities.values()
        ), fake.entities

    print("project event projection tests passed")


if __name__ == "__main__":
    main()
