import argparse
import json
from pathlib import Path

from server.app.core_tool.core.global_params import DATA_PATH
from server.app.core_tool.core.tinydb_util import db_manager


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SEED_PATH = PROJECT_ROOT / "data" / "demo" / "personal_knowledge_memory_seed.json"
KB_CONTENT_ROOT = Path(DATA_PATH) / "knowledge_bases"
KB_REGISTRY_PATH = Path(DATA_PATH) / "kb_registry.json"
AGENTS_PATH = Path(DATA_PATH) / "agents.json"


def load_seed(seed_path: Path) -> dict:
    with seed_path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise ValueError("Seed payload must be a JSON object")
    return payload


def reset_memory_tables() -> None:
    db_manager.relationships.truncate()
    db_manager.attributes.truncate()
    db_manager.entities.truncate()
    db_manager.memory_facts.truncate()


def seed_entities(seed: dict) -> dict:
    entities = seed.get("entities") or []
    name_to_doc_id = {}
    for item in entities:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        category = str(item.get("category") or "实体").strip() or "实体"
        if not name:
            continue
        payload = {
            "name": name,
            "category": category,
            "reference_weight": float(item.get("reference_weight", 1.0)),
            "attention_level": float(item.get("attention_level", 1.0)),
            "created_at": str(item.get("created_at") or ""),
            "last_mentioned_at": str(item.get("last_mentioned_at") or item.get("created_at") or ""),
            "mention_count": int(item.get("mention_count", 1)),
        }
        doc_id = db_manager.entities.insert(payload)
        db_manager.entities.update({"id": str(doc_id)}, doc_ids=[doc_id])
        for attr_name, attr_value in (item.get("attributes") or {}).items():
            if attr_value is None or str(attr_value).strip() == "":
                continue
            db_manager.insert_attribute(doc_id, str(attr_name), str(attr_value))
        name_to_doc_id[name] = doc_id
    return name_to_doc_id


def seed_relationships(seed: dict, name_to_doc_id: dict) -> int:
    count = 0
    for item in seed.get("relationships") or []:
        if not isinstance(item, dict):
            continue
        source_name = str(item.get("source") or "").strip()
        target_name = str(item.get("target") or "").strip()
        relation_type = str(item.get("relation_type") or "").strip()
        if not source_name or not target_name or not relation_type:
            continue
        source_id = name_to_doc_id.get(source_name)
        target_id = name_to_doc_id.get(target_name)
        if source_id is None or target_id is None:
            raise ValueError(f"Unknown relationship endpoint: {source_name} -> {target_name}")
        db_manager.insert_relationship(
            source_id,
            target_id,
            relation_type,
            float(item.get("weight", 1.0)),
        )
        count += 1
    return count


def seed_semantic_facts(seed: dict) -> int:
    count = 0
    for item in seed.get("semantic_facts") or []:
        if not isinstance(item, dict):
            continue
        doc_id = db_manager.upsert_semantic_fact(item)
        if doc_id:
            count += 1
    return count


def write_kb_registry(seed: dict) -> int:
    registry = {}
    kb_items = seed.get("knowledge_bases") or []
    for item in kb_items:
        if not isinstance(item, dict):
            continue
        kb_id = str(item.get("kb_id") or "").strip()
        kb_name = str(item.get("kb_name") or "").strip()
        category = str(item.get("category") or "未分类").strip() or "未分类"
        if not kb_id or not kb_name:
            continue
        registry.setdefault(category, []).append(
            {
                "kb_id": kb_id,
                "kb_name": kb_name,
                "kb_description": str(item.get("kb_description") or "").strip(),
                "collection_name": str(item.get("collection_name") or f"kb_{kb_id}").strip(),
                "embedding_dim": int(item.get("embedding_dim", 768)),
                "model_name": str(item.get("model_name") or "BAAI/bge-base-zh").strip(),
                "weight": float(item.get("weight", 1.0)),
                "status": str(item.get("status") or "active").strip(),
                "category": category,
            }
        )
    KB_REGISTRY_PATH.parent.mkdir(parents=True, exist_ok=True)
    with KB_REGISTRY_PATH.open("w", encoding="utf-8") as handle:
        json.dump(registry, handle, ensure_ascii=False, indent=2)
    return sum(len(items) for items in registry.values())


def write_kb_content_files(seed: dict) -> int:
    KB_CONTENT_ROOT.mkdir(parents=True, exist_ok=True)
    count = 0
    for item in seed.get("knowledge_bases") or []:
        if not isinstance(item, dict):
            continue
        kb_id = str(item.get("kb_id") or "").strip()
        if not kb_id:
            continue
        content_lines = item.get("content_lines") or []
        kb_dir = KB_CONTENT_ROOT / kb_id
        kb_dir.mkdir(parents=True, exist_ok=True)
        content = "\n".join(str(line) for line in content_lines).strip()
        (kb_dir / "content.txt").write_text(f"{content}\n", encoding="utf-8")
        count += 1
    return count


def apply_manager_bindings(seed: dict) -> list[str]:
    if not AGENTS_PATH.exists():
        return []
    with AGENTS_PATH.open("r", encoding="utf-8") as handle:
        agents = json.load(handle)
    if not isinstance(agents, list):
        raise ValueError("agents.json must contain a list")

    bindings = seed.get("manager_bindings") or {}
    updated_ids = []
    for agent in agents:
        if not isinstance(agent, dict):
            continue
        agent_id = str(agent.get("id") or "").strip()
        if not agent_id or agent_id not in bindings:
            continue
        mapped = []
        for item in bindings.get(agent_id) or []:
            if not isinstance(item, dict):
                continue
            kb_id = str(item.get("kb_id") or "").strip()
            if not kb_id:
                continue
            mapped.append(
                {
                    "kb_id": kb_id,
                    "weight": float(item.get("weight", 1.0)),
                }
            )
        agent["knowledgeBases"] = mapped
        updated_ids.append(agent_id)

    with AGENTS_PATH.open("w", encoding="utf-8") as handle:
        json.dump(agents, handle, ensure_ascii=False, indent=2)
    return updated_ids


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed personal knowledge, memory, and KB demo data.")
    parser.add_argument(
        "--seed",
        default=str(DEFAULT_SEED_PATH),
        help="Path to the demo seed JSON file.",
    )
    args = parser.parse_args()

    seed_path = Path(args.seed).resolve()
    seed = load_seed(seed_path)

    reset_memory_tables()
    name_to_doc_id = seed_entities(seed)
    relationship_count = seed_relationships(seed, name_to_doc_id)
    fact_count = seed_semantic_facts(seed)
    kb_count = write_kb_registry(seed)
    kb_file_count = write_kb_content_files(seed)
    updated_manager_ids = apply_manager_bindings(seed)

    print(
        json.dumps(
            {
                "seed": str(seed_path),
                "entities": len(name_to_doc_id),
                "relationships": relationship_count,
                "semantic_facts": fact_count,
                "knowledge_bases": kb_count,
                "knowledge_base_content_files": kb_file_count,
                "updated_managers": updated_manager_ids,
                "kb_registry_path": str(KB_REGISTRY_PATH),
                "kb_content_root": str(KB_CONTENT_ROOT),
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
