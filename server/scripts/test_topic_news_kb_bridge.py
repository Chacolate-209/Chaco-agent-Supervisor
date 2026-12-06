from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.extend_util.source_hub.plugins.topic_news.kb_bridge import TopicNewsKBBridge, news_kb_id
from server.app.extend_util.source_hub.plugins.topic_news.storage import TopicNewsStorage, write_json, write_jsonl, write_text


class FakeKBStore:
    def __init__(self) -> None:
        self.kbs: List[Dict[str, Any]] = []
        self.cleared: List[str] = []
        self.added: Dict[str, List[Dict[str, Any]]] = {}

    def _feature_enabled(self) -> bool:
        return True

    def list_knowledge_bases(self) -> List[Dict[str, Any]]:
        return list(self.kbs)

    def create_knowledge_base(
        self,
        kb_name: str,
        kb_description: str,
        category: str,
        collection_name: str,
        *,
        metadata: Dict[str, Any] | None = None,
    ) -> bool:
        kb_id = f"{category}_{kb_name}".lower()
        self.kbs.append(
            {
                "kb_id": kb_id,
                "kb_name": kb_name,
                "collection_name": collection_name,
                "metadata": dict(metadata or {}),
            }
        )
        return True

    def clear_knowledge_base_documents(self, kb_id: str) -> bool:
        self.cleared.append(kb_id)
        self.added[kb_id] = []
        return True

    def add_documents(self, kb_id: str, documents: List[Dict[str, Any]]) -> bool:
        self.added.setdefault(kb_id, []).extend([dict(item) for item in documents])
        return True


def build_sample_export(storage: TopicNewsStorage) -> Path:
    export_dir = storage.export_dir("ai-industry-daily", "2026-06-06")
    files = {
        "report": "report.md",
        "report_json": "report.json",
        "articles": "articles.jsonl",
        "clusters": "clusters.json",
        "entities": "entities.jsonl",
    }
    write_json(
        export_dir / "manifest.json",
        {
            "export_id": "export-test",
            "profile_id": "ai-industry-daily",
            "date": "2026-06-06",
            "files": files,
        },
    )
    write_text(export_dir / "report.md", "# AI 行业日报\n\nOpenAI 发布新产品。")
    write_json(
        export_dir / "report.json",
        {
            "report_id": "report-test",
            "headline_summary": "OpenAI 发布新产品。",
            "key_signals": [{"title": "OpenAI product update"}],
        },
    )
    article = {
        "article_id": "article-1",
        "title": "OpenAI launches a new product",
        "url": "https://example.com/openai-product",
        "source": "Example",
        "published_at": "2026-06-06T10:00:00+00:00",
        "snippet": "OpenAI launched a new product for developers.",
        "content_excerpt": "The product focuses on developer workflows and deployment.",
        "entity_mentions": [{"canonical_name": "OpenAI", "entity_name": "OpenAI"}],
        "local_file_path": str(export_dir / "articles" / "article-1.json"),
        "local_markdown_path": str(export_dir / "articles" / "article-1.md"),
    }
    write_jsonl(export_dir / "articles.jsonl", [article])
    write_json(
        export_dir / "clusters.json",
        [
            {
                "cluster_id": "cluster-1",
                "primary_title": "OpenAI product update",
                "summary": "OpenAI product update summary.",
                "article_ids": ["article-1"],
                "entity_mentions": [{"canonical_name": "OpenAI", "entity_name": "OpenAI"}],
                "sources": ["Example"],
            }
        ],
    )
    write_jsonl(
        export_dir / "entities.jsonl",
        [
            {
                "entity_name": "OpenAI",
                "entity_type": "organization",
                "date": "2026-06-06",
                "article_ids": ["article-1"],
                "cluster_ids": ["cluster-1"],
                "mention_count": 1,
            }
        ],
    )
    return export_dir


def doc_type(doc: Dict[str, Any]) -> str:
    return str(json.loads(str(doc.get("extra_tags") or "{}")).get("doc_type") or "")


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        storage = TopicNewsStorage(Path(tmp) / "topic_news")
        export_dir = build_sample_export(storage)
        fake_store = FakeKBStore()
        bridge = TopicNewsKBBridge(storage=storage, kb_store=fake_store)

        build = bridge.build_documents(export_dir)
        types = {doc_type(item) for item in build.documents}
        expected_types = {"report_summary", "event_cluster", "entity_day", "article_evidence"}
        if not expected_types.issubset(types):
            raise AssertionError(f"missing doc types: expected {expected_types}, got {types}")

        result = bridge.rebuild_exports(profile_id="ai-industry-daily")
        kb_id = news_kb_id("ai-industry-daily")
        if result.status != "completed":
            raise AssertionError(f"unexpected rebuild status: {result.to_dict()}")
        if kb_id not in fake_store.cleared:
            raise AssertionError(f"expected KB clear for {kb_id}, got {fake_store.cleared}")
        rebuilt_types = {doc_type(item) for item in fake_store.added.get(kb_id, [])}
        if "article_evidence" not in rebuilt_types:
            raise AssertionError(f"rebuilt docs missing article_evidence: {rebuilt_types}")

    print("topic_news kb bridge tests passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
