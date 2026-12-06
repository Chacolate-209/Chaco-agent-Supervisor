"""Offline contract smoke test for multi-direction Topic News collection.

Run from repository root:
    python server/scripts/test_topic_news_directions.py
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
from typing import Any, Dict, List

import requests

# Keep the script directly runnable like the existing server smoke scripts.
ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server.app.extend_util.source_hub.plugins.topic_news.collectors import TopicNewsCollector
from server.app.extend_util.source_hub.plugins.topic_news.connectors.base import ConnectorResult, NewsConnector
from server.app.extend_util.source_hub.plugins.topic_news.connectors.google_news import _build_google_news_queries_for_locale
from server.app.extend_util.source_hub.plugins.topic_news.connectors.http_guard import bounded_get
from server.app.extend_util.source_hub.plugins.topic_news.models import TopicProfile
from server.app.extend_util.source_hub.plugins.topic_news.normalizer import ArticleNormalizer
from server.app.extend_util.source_hub.plugins.topic_news.source_health import SourceHealthRegistry
from server.app.extend_util.source_hub.plugins.topic_news.storage import TopicNewsStorage


class RecordingConnector(NewsConnector):
    connector_name = "recording"

    def __init__(self) -> None:
        self.queries: List[List[str]] = []

    def collect(self, profile: TopicProfile, **_: Any) -> ConnectorResult:
        self.queries.append(list(profile.target_topics))
        topic = profile.target_topics[0]
        return ConnectorResult(
            connector=self.connector_name,
            items=[
                {
                    "title": f"{topic} 今天的新动态",
                    "url": f"https://example.test/{topic}",
                    "source": "Example",
                    "published_at": datetime.now(timezone.utc).isoformat(),
                    "snippet": topic,
                }
            ],
        )


class SharedRecordingConnector(NewsConnector):
    connector_name = "rss"

    def __init__(self) -> None:
        self.calls = 0

    def collect(self, profile: TopicProfile, **_: Any) -> ConnectorResult:
        self.calls += 1
        now = datetime.now(timezone.utc).isoformat()
        return ConnectorResult(
            connector=self.connector_name,
            items=[
                {"title": "AI agents 进展", "url": "https://example.test/shared-ai", "source": "Shared", "published_at": now},
                {"title": "AI regulation 进展", "url": "https://example.test/shared-policy", "source": "Shared", "published_at": now},
            ],
        )


class SlowSession:
    def get(self, *_: Any, **__: Any) -> requests.Response:
        time.sleep(2)
        return requests.Response()


def main() -> None:
    profile = TopicProfile.from_dict(
        {
            "profile_id": "existing-topic",
            "name": "已有专题",
            # Retained legacy fields prove that introducing directions does
            # not alter this profile's archive/KB identity.
            "target_topics": ["旧专题词"],
            "watch_directions": [
                {"direction_id": "ai", "name": "AI", "topics": ["AI agents"]},
                {"direction_id": "policy", "name": "政策", "topics": ["AI regulation"]},
            ],
            "connector_policy": {"recording": True},
            "max_items": 10,
        }
    )
    connector = RecordingConnector()
    result = TopicNewsCollector(connectors={"recording": connector}).collect(profile, limit=10)

    assert profile.profile_id == "existing-topic"
    assert connector.queries == [["AI agents"], ["AI regulation"]], connector.queries
    assert {item["watch_direction_id"] for item in result.items} == {"ai", "policy"}
    assert {item["watch_direction_name"] for item in result.items} == {"AI", "政策"}

    normalized = ArticleNormalizer().normalize(result.items, profile)
    assert len(normalized.articles) == 2, normalized.to_dict()
    assert {tag for article in normalized.articles for tag in article.topic_tags} == {"AI", "政策"}
    assert set(profile.monitoring_terms()) >= {"旧专题词", "AI agents", "AI regulation"}

    # Pack-wide queries must not erase direction-specific Google lanes.
    profile.source_policy = {"google_news_queries_zh": ["宽泛 AI 资讯"]}
    ai_query = _build_google_news_queries_for_locale(
        profile.for_watch_direction(profile.watch_directions[0]),
        locale={"hl": "en-US", "gl": "US", "ceid": "US:en"},
        config={}, source_policy=profile.source_policy, max_queries=1,
    )
    policy_query = _build_google_news_queries_for_locale(
        profile.for_watch_direction(profile.watch_directions[1]),
        locale={"hl": "en-US", "gl": "US", "ceid": "US:en"},
        config={}, source_policy=profile.source_policy, max_queries=1,
    )
    assert ai_query != policy_query and "AI agents" in ai_query[0] and "AI regulation" in policy_query[0]

    # Profile-wide RSS must run once, then be routed to the matching lanes.
    shared = SharedRecordingConnector()
    profile.connector_policy = {"recording": True, "rss": True}
    shared_result = TopicNewsCollector(connectors={"recording": connector, "rss": shared}).collect(profile, limit=10)
    assert shared.calls == 1, shared.calls
    assert {item["watch_direction_name"] for item in shared_result.items} == {"AI", "政策"}

    # Header guard releases the caller even if a proxy/source never returns a
    # response, and the persisted health registry opens after repeat failures.
    started = time.monotonic()
    try:
        bounded_get(SlowSession(), "https://example.test/slow", total_timeout_sec=1)
        raise AssertionError("slow request unexpectedly returned")
    except requests.Timeout:
        assert time.monotonic() - started < 1.5
    with TemporaryDirectory() as tmp:
        health = SourceHealthRegistry(storage=TopicNewsStorage(data_dir=tmp))
        health.record_failure("https://example.test/feed", elapsed_ms=1, error="timeout")
        health.record_failure("https://example.test/feed", elapsed_ms=1, error="timeout")
        assert health.should_skip("https://example.test/feed")[0]
    print("topic-news directions: OK")


if __name__ == "__main__":
    main()
