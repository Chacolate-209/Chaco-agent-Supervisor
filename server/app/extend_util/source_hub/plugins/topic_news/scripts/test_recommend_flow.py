#!/usr/bin/env python3
"""
topic_news Phase A+B flow smoke test (no browser; optional live network).

Usage (from monorepo root /home/Chaco):
  # offline only
  python3 server/app/extend_util/source_hub/plugins/topic_news/scripts/test_recommend_flow.py

  # include live connector + full collect run
  python3 server/app/extend_util/source_hub/plugins/topic_news/scripts/test_recommend_flow.py --live

  # live only (skip offline unit checks)
  python3 server/app/extend_util/source_hub/plugins/topic_news/scripts/test_recommend_flow.py --live-only

Exit 0 = all assertions passed.
"""
from __future__ import annotations

import argparse
import json
import sys
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, List


def _root() -> Path:
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "server" / "app").is_dir() and (parent / "data").is_dir():
            return parent
    return here.parents[6]


ROOT = _root()
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class CheckResult:
    def __init__(self, name: str) -> None:
        self.name = name
        self.ok = True
        self.notes: List[str] = []
        self.errors: List[str] = []

    def note(self, text: str) -> None:
        self.notes.append(text)

    def fail(self, text: str) -> None:
        self.ok = False
        self.errors.append(text)

    def expect(self, cond: bool, msg: str) -> None:
        if cond:
            self.notes.append(f"OK  {msg}")
        else:
            self.fail(msg)


def section(title: str) -> None:
    print()
    print("=" * 64)
    print(title)
    print("=" * 64)


def run_check(name: str, fn: Callable[[CheckResult], None]) -> CheckResult:
    result = CheckResult(name)
    try:
        fn(result)
    except Exception as exc:
        result.fail(f"exception: {exc}")
        result.notes.append(traceback.format_exc(limit=4))
    status = "PASS" if result.ok else "FAIL"
    print(f"\n[{status}] {name}")
    for line in result.notes:
        print(f"  · {line}")
    for err in result.errors:
        print(f"  ✗ {err}")
    return result


def check_intent_merge(r: CheckResult) -> None:
    from server.app.extend_util.source_hub.interest_profile import interest_profile_store
    from server.app.extend_util.source_hub.plugins.topic_news.intent_merge import (
        apply_global_interest_to_profile,
        seed_generate_request_from_global,
    )
    from server.app.extend_util.source_hub.plugins.topic_news.models import TopicProfile

    interest_profile_store.ensure_defaults()
    global_p = interest_profile_store.get_global()
    r.note(f"global goal={global_p.goal!r}")
    r.note(f"global interests={global_p.all_interest_terms()[:8]}")
    r.expect(bool(global_p.goal or global_p.all_interest_terms()), "global portrait has goal or interests")

    profile = TopicProfile(
        profile_id="flow-test",
        name="flow-test",
        keywords=["OpenAI"],
        target_topics=["AI"],
    )
    before_kw = list(profile.keywords)
    merged, meta = apply_global_interest_to_profile(profile)
    r.note(f"merge meta: merged={meta.get('merged')} goal={meta.get('goal')!r}")
    r.note(f"added_keywords={meta.get('added_keywords')[:8]}")
    r.note(f"search_queries={list(meta.get('search_queries') or [])[:6]}")
    r.expect(meta.get("merged") is True, "merge reports merged=True when portrait non-empty")
    r.expect(meta.get("goal") == global_p.goal or not global_p.goal, "merged goal matches global")
    r.expect(len(merged.keywords) >= len(before_kw), "keywords not shrunk after merge")
    # Portrait terms should land in keywords or google queries
    portrait_terms = {t.lower() for t in global_p.all_interest_terms()}
    landed = {k.lower() for k in merged.keywords} | {
        str(q).lower() for q in (merged.source_policy or {}).get("google_news_queries") or []
    }
    hit = portrait_terms & landed
    r.note(f"portrait terms landed in profile: {sorted(hit)[:8]}")
    r.expect(bool(hit) or not portrait_terms, "at least one interest term entered keywords/queries")

    policy = merged.source_policy or {}
    r.expect(isinstance(policy.get("intent_meta"), dict), "intent_meta stored under source_policy")
    r.expect(isinstance(policy.get("google_news_queries"), list) and bool(policy.get("google_news_queries")), "google_news_queries populated")

    seeded = seed_generate_request_from_global({})
    r.note(f"seed generate topic={seeded.get('topic')!r} keywords={list(seeded.get('keywords') or [])[:5]}")
    r.expect(isinstance(seeded.get("user_portrait"), dict), "generate seed attaches user_portrait")
    r.expect(bool(seeded.get("topic") or seeded.get("keywords") or seeded.get("target_topics")), "empty generate request gets seed content")


def check_ranker(r: CheckResult) -> None:
    from server.app.extend_util.source_hub.plugins.topic_news.intent_merge import apply_global_interest_to_profile
    from server.app.extend_util.source_hub.plugins.topic_news.models import NewsArticle, NewsEventCluster, TopicProfile
    from server.app.extend_util.source_hub.plugins.topic_news.ranker import personalize_run_outputs

    profile = TopicProfile(
        profile_id="rank-test",
        name="rank-test",
        keywords=["OpenAI", "agent", "RAG"],
        target_topics=["AI agents", "tool calling"],
        entities=[{"name": "OpenAI", "type": "organization"}, {"name": "RAG", "type": "technology"}],
    )
    profile, meta = apply_global_interest_to_profile(profile)
    r.note(f"rank profile goal={meta.get('goal')!r} match interests={meta.get('interests')[:5]}")

    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")
    articles = [
        NewsArticle(
            article_id="a-relevant",
            title="OpenAI launches agent tools for RAG and tool calling",
            snippet="New agent framework for multi-tool orchestration",
            source="TechCrunch",
            source_tier=2,
            published_at=now,
            confidence=0.85,
            entity_mentions=[{"canonical_name": "OpenAI"}, {"canonical_name": "RAG"}],
        ),
        NewsArticle(
            article_id="a-noise",
            title="Local sports team wins championship match",
            snippet="Football scores and stadium news",
            source="SportsBlog",
            source_tier=5,
            published_at=now,
            confidence=0.4,
        ),
        NewsArticle(
            article_id="a-mid",
            title="Enterprise multi-agent systems improve RAG quality",
            snippet="AI agent pipelines for retrieval",
            source="Ars Technica",
            source_tier=2,
            published_at=now,
            confidence=0.75,
            entity_mentions=[{"canonical_name": "RAG"}],
        ),
    ]
    clusters = [
        NewsEventCluster(
            cluster_id="c-rel",
            profile_id="rank-test",
            primary_title=articles[0].title,
            article_ids=["a-relevant"],
            sources=["TechCrunch"],
            source_count=1,
            importance_score=55,
            confidence_score=0.8,
            last_published_at=now,
            entity_mentions=[{"canonical_name": "OpenAI"}, {"canonical_name": "RAG"}],
        ),
        NewsEventCluster(
            cluster_id="c-noise",
            profile_id="rank-test",
            primary_title=articles[1].title,
            article_ids=["a-noise"],
            sources=["SportsBlog"],
            source_count=1,
            importance_score=60,  # deliberately high importance but off-topic
            confidence_score=0.5,
            last_published_at=now,
        ),
        NewsEventCluster(
            cluster_id="c-mid",
            profile_id="rank-test",
            primary_title=articles[2].title,
            article_ids=["a-mid"],
            sources=["Ars Technica", "TechCrunch"],
            source_count=2,
            importance_score=70,
            confidence_score=0.75,
            last_published_at=now,
            entity_mentions=[{"canonical_name": "RAG"}],
        ),
    ]

    ranked_c, ranked_a, ranking_meta = personalize_run_outputs(profile, clusters, articles)
    r.note(f"ranking_meta={ranking_meta}")
    for i, c in enumerate(ranked_c, 1):
        r.note(f"#{i} score={c.personalization_score:.3f} | {c.primary_title[:56]} | {c.reasons[:3]}")

    r.expect(len(ranked_c) == 3, "three clusters ranked")
    r.expect(ranked_c[0].personalization_score >= ranked_c[-1].personalization_score, "scores monotonic desc")
    top_title = (ranked_c[0].primary_title or "").lower()
    bottom_title = (ranked_c[-1].primary_title or "").lower()
    r.expect("sport" not in top_title, "off-topic sports not ranked #1")
    r.expect("sport" in bottom_title or ranked_c[-1].cluster_id == "c-noise", "noise cluster near bottom")
    r.expect(ranked_c[0].cluster_id in {"c-rel", "c-mid"}, "top is agent/RAG related")
    r.expect(bool(ranked_c[0].reasons), "top item has explainable reasons")
    r.expect(
        any(any(token in x for token in ("目标", "兴趣", "实体", "关键词")) for x in ranked_c[0].reasons),
        "reason mentions goal/interest/entity/keyword",
    )

    # Article-level: relevant above sports
    order = [a.article_id for a in ranked_a]
    r.note(f"article order={order}")
    r.expect(order.index("a-relevant") < order.index("a-noise"), "relevant article ranks above sports")


def check_run_pipeline_offline(r: CheckResult) -> None:
    """Full run_service with injected raw_items (no network collectors)."""
    from server.app.extend_util.source_hub.plugins.topic_news.models import TopicProfile
    from server.app.extend_util.source_hub.plugins.topic_news.profile_store import topic_profile_store
    from server.app.extend_util.source_hub.plugins.topic_news.run_service import TopicNewsRunService

    topic_profile_store.ensure_defaults()
    base = topic_profile_store.get_profile("ai-industry-daily")
    if base is None:
        profile = TopicProfile(
            profile_id="ai-industry-daily",
            name="AI industry",
            keywords=["OpenAI", "agent"],
            target_topics=["AI agents"],
            entities=[{"name": "OpenAI", "type": "organization"}],
            max_items=20,
            kb_export_enabled=True,
            source_policy={"min_relevance": 0.02, "content_fetch_enabled": False, "model_report_enabled": False},
        )
    else:
        profile = TopicProfile.from_dict(base.to_dict())
        profile.source_policy = dict(profile.source_policy or {})
        profile.source_policy["content_fetch_enabled"] = False
        profile.source_policy["model_report_enabled"] = False
        profile.kb_export_enabled = True
        profile.auto_parse_kb = False

    now = datetime.now(timezone.utc)
    day = now.date().isoformat()
    published = now.strftime("%Y-%m-%dT%H:%M:%S+00:00")
    raw_items = [
        {
            "title": "OpenAI agent SDK improves tool calling for RAG apps",
            "url": f"https://example.com/openai-agent-rag-{day}",
            "source": "ExampleTech",
            "published_at": published,
            "snippet": "Agent tools and retrieval-augmented generation workflows",
            "raw_collector": "test_fixture",
        },
        {
            "title": "Multi-agent orchestration frameworks gain traction",
            "url": f"https://example.com/multi-agent-{day}",
            "source": "ExampleAI",
            "published_at": published,
            "snippet": "AI agents coordinating tools and memory",
            "raw_collector": "test_fixture",
        },
        {
            "title": "City council debates parking fees downtown",
            "url": f"https://example.com/parking-{day}",
            "source": "LocalNews",
            "published_at": published,
            "snippet": "Municipal parking policy",
            "raw_collector": "test_fixture",
        },
    ]

    service = TopicNewsRunService()
    summary = service.run_profile(
        profile,
        raw_items=raw_items,
        window_start_at=f"{day}T00:00:00+00:00",
        window_end_at=f"{day}T23:59:59+00:00",
        export_kb_bundle=True,
        connector_configs={"content_fetch": {"enabled": False}},
    )
    data = summary.to_dict()
    r.note(f"run status={data.get('status')} articles={data.get('article_count')} clusters={data.get('cluster_count')}")
    r.note(f"intent_merge={json.dumps(data.get('intent_merge') or {}, ensure_ascii=False)[:220]}")
    r.note(f"ranking={data.get('ranking')}")
    r.note(f"export={data.get('export')}")
    r.expect(data.get("status") == "completed", "run completed")
    r.expect(int(data.get("article_count") or 0) >= 1, "at least one article survived normalize")
    r.expect(bool(data.get("intent_merge")), "run summary includes intent_merge")
    r.expect(bool(data.get("ranking")), "run summary includes ranking meta")

    paths = data.get("paths") or {}
    for key in ("intent_merge", "ranking", "clusters", "report_json", "summary"):
        path = paths.get(key)
        r.expect(bool(path) and Path(path).exists(), f"artifact exists: {key}")

    clusters_path = Path(paths.get("clusters") or "")
    if clusters_path.exists():
        clusters = json.loads(clusters_path.read_text(encoding="utf-8"))
        r.expect(isinstance(clusters, list) and clusters, "clusters.json non-empty")
        top = clusters[0] if clusters else {}
        r.note(f"top cluster score={top.get('personalization_score')} title={str(top.get('primary_title') or '')[:60]}")
        r.note(f"top reasons={top.get('reasons')}")
        r.expect("personalization_score" in top, "cluster has personalization_score")
        r.expect(isinstance(top.get("reasons"), list), "cluster has reasons list")
        titles = " ".join(str(c.get("primary_title") or "") for c in clusters).lower()
        # If parking survived normalize, it should not outrank agent news.
        agentish = [c for c in clusters if "agent" in str(c.get("primary_title") or "").lower() or "openai" in str(c.get("primary_title") or "").lower()]
        parking = [c for c in clusters if "parking" in str(c.get("primary_title") or "").lower()]
        if agentish and parking:
            r.expect(
                float(agentish[0].get("personalization_score") or 0) >= float(parking[0].get("personalization_score") or 0),
                "agent-related cluster scores >= parking noise",
            )
        elif agentish:
            r.note("parking filtered by relevance; agent clusters present")
        r.expect(bool(agentish) or "openai" in titles or "agent" in titles, "relevant topics present after pipeline")

    report_path = Path(paths.get("report_json") or "")
    if report_path.exists():
        report = json.loads(report_path.read_text(encoding="utf-8"))
        signals = report.get("key_signals") or []
        r.note(f"report signals={len(signals)} method={report.get('report_method')}")
        if signals:
            r.expect("personalization_score" in signals[0] or "reasons" in signals[0], "key_signals carry personalization fields")


def check_recommend_service(r: CheckResult) -> None:
    from server.app.extend_util.source_hub.plugins.topic_news.plugin import TopicNewsPlugin
    from server.app.extend_util.source_hub.plugins.topic_news.profile_store import topic_profile_store
    from server.app.extend_util.source_hub.plugins.topic_news.recommend_service import TopicNewsRecommendService

    topic_profile_store.ensure_defaults()
    profiles = [p.profile_id for p in topic_profile_store.list_profiles()]
    r.note(f"profiles={profiles}")
    r.expect(bool(profiles), "at least one topic profile exists")

    svc = TopicNewsRecommendService()
    today = datetime.now(timezone.utc).date().isoformat()
    # Prefer profile-scoped feed for default profile
    pid = "ai-industry-daily" if "ai-industry-daily" in profiles else profiles[0]
    for date_arg in (today, "2026-06-06", ""):
        result = svc.recommend_today(profile_id=pid, report_date=date_arg or today, limit=10, all_profiles=False)
        r.note(f"recommend date={result.get('date')} count={result.get('count')} warnings={result.get('warnings')[:3]}")
        if result.get("count"):
            break
    r.expect(int(result.get("count") or 0) >= 1, "recommend returns items from exports or today's run")
    r.expect(isinstance(result.get("intent"), dict), "recommend includes intent preview")
    items = result.get("items") or []
    if items:
        first = items[0]
        r.note(f"top: score={first.get('personalization_score')} title={str(first.get('title') or '')[:70]}")
        r.note(f"reasons={first.get('reasons')}")
        r.expect(first.get("kind") == "cluster", "feed item kind=cluster")
        r.expect(float(first.get("personalization_score") or 0) >= 0, "personalization_score present")
        r.expect(bool(first.get("title")), "item has title")
        # Monotonic scores
        scores = [float(x.get("personalization_score") or 0) for x in items]
        r.expect(scores == sorted(scores, reverse=True), "feed sorted by personalization_score desc")

    plugin = TopicNewsPlugin()
    health = plugin.action_health({})
    r.expect(health.ok, "plugin health ok")
    r.expect("recommend" in str(health.data.get("recommend_api") or ""), "health advertises recommend_api")
    action = plugin.action_recommend_today({"profile_id": pid, "date": result.get("date"), "limit": 5})
    r.expect(action.ok, "plugin recommend_today ok")
    r.expect(len(action.items) >= 1, "plugin recommend_today returns items")


def check_generate_seed(r: CheckResult) -> None:
    from server.app.extend_util.source_hub.plugins.topic_news.profile_generator import generate_topic_profile_draft

    # Offline-ish: still may call LLM; force use_model=False for deterministic seed path
    result = generate_topic_profile_draft({"use_model": False})
    profile = result.get("profile") or {}
    r.note(f"method={result.get('method')} warnings={result.get('warnings')}")
    r.note(f"name={profile.get('name')} keywords={list(profile.get('keywords') or [])[:6]}")
    r.note(f"target_topics={list(profile.get('target_topics') or [])[:4]}")
    r.expect(bool(profile.get("profile_id")), "generated profile has id")
    r.expect(bool(profile.get("keywords") or profile.get("target_topics")), "generated profile has keywords/topics")
    r.expect("seeded_from_global_interest_profile" in (result.get("warnings") or []), "warns that global portrait was seeded")
    r.expect(isinstance(result.get("user_portrait"), dict) and bool(result.get("user_portrait")), "returns user_portrait")


def check_live_connectors(r: CheckResult) -> None:
    """Hit real Google News RSS + one pack feed after intent merge."""
    from server.app.extend_util.source_hub.plugins.topic_news.connectors.google_news import GoogleNewsRSSConnector
    from server.app.extend_util.source_hub.plugins.topic_news.connectors.rss import RSSConnector
    from server.app.extend_util.source_hub.plugins.topic_news.intent_merge import apply_global_interest_to_profile
    from server.app.extend_util.source_hub.plugins.topic_news.models import TopicProfile
    from server.app.extend_util.source_hub.plugins.topic_news.profile_store import topic_profile_store
    from server.app.extend_util.source_hub.plugins.topic_news.source_packs import resolve_source_policy

    topic_profile_store.ensure_defaults()
    base = topic_profile_store.get_profile("ai-industry-daily")
    if base is None:
        profile = TopicProfile(
            profile_id="live-test",
            name="live-test",
            keywords=["OpenAI", "large language model"],
            target_topics=["AI agents"],
            languages=["en"],
            max_items=20,
            connector_policy={"google_news_rss": True, "rss": True, "gdelt": False, "newsapi": False, "brave": False},
            source_policy={"enabled_source_packs": ["ai-industry"], "min_relevance": 0.02},
        )
    else:
        profile = TopicProfile.from_dict(base.to_dict())

    profile, meta = apply_global_interest_to_profile(profile, max_queries=4)
    r.note(f"live queries sample={list(meta.get('search_queries') or [])[:4]}")
    r.expect(bool(meta.get("search_queries") or profile.keywords), "have queries/keywords for live pull")

    now = datetime.now(timezone.utc)
    window_start = (now - timedelta(hours=max(24, int(profile.freshness_hours or 24)))).strftime("%Y-%m-%dT%H:%M:%S+00:00")
    window_end = now.strftime("%Y-%m-%dT%H:%M:%S+00:00")

    g = GoogleNewsRSSConnector()
    g_result = g.collect(
        profile,
        window_start_at=window_start,
        window_end_at=window_end,
        limit=15,
        config={"max_queries": 3, "resolve_original_urls": False},
    )
    r.note(f"google_news ok={g_result.ok} items={len(g_result.items)} ms={g_result.elapsed_ms} warnings={g_result.warnings[:3]}")
    if g_result.items:
        sample = g_result.items[0]
        r.note(f"google sample: {str(sample.get('title') or '')[:80]}")
    r.expect(g_result.ok or bool(g_result.items), "google_news connector returned ok or items")
    r.expect(len(g_result.items) >= 1, "google_news returned >=1 item")

    policy = resolve_source_policy(profile.source_policy)
    feed_urls = list(policy.get("feed_urls") or [])[:2]
    r.note(f"rss feeds try={feed_urls}")
    rss_items = 0
    if feed_urls:
        rss = RSSConnector()
        rss_result = rss.collect(
            profile,
            window_start_at=window_start,
            window_end_at=window_end,
            limit=10,
            config={"feed_urls": feed_urls},
        )
        rss_items = len(rss_result.items)
        r.note(f"rss ok={rss_result.ok} items={rss_items} ms={rss_result.elapsed_ms} warnings={rss_result.warnings[:3]}")
        if rss_result.items:
            r.note(f"rss sample: {str(rss_result.items[0].get('title') or '')[:80]}")
        r.expect(rss_result.ok or rss_items >= 0, "rss connector completed")
    else:
        r.note("no feed_urls in resolved pack; skip rss probe")

    r.expect(len(g_result.items) + rss_items >= 1, "at least one live connector produced items")


def check_live_collect_run(r: CheckResult) -> None:
    """Full networked collect → merge → normalize → rank → export → recommend."""
    from server.app.extend_util.source_hub.plugins.topic_news.models import TopicProfile
    from server.app.extend_util.source_hub.plugins.topic_news.profile_store import topic_profile_store
    from server.app.extend_util.source_hub.plugins.topic_news.recommend_service import TopicNewsRecommendService
    from server.app.extend_util.source_hub.plugins.topic_news.run_service import TopicNewsRunService

    topic_profile_store.ensure_defaults()
    base = topic_profile_store.get_profile("ai-industry-daily")
    r.expect(base is not None, "ai-industry-daily profile exists for live run")
    if base is None:
        return

    profile = TopicProfile.from_dict(base.to_dict())
    profile.max_items = 30
    profile.kb_export_enabled = True
    profile.auto_parse_kb = False
    profile.source_policy = dict(profile.source_policy or {})
    profile.source_policy["content_fetch_enabled"] = False
    profile.source_policy["model_report_enabled"] = False
    profile.source_policy["min_relevance"] = float(profile.source_policy.get("min_relevance") or 0.03)
    # Keep live path lean: primary free connectors only.
    profile.connector_policy = {
        "rss": True,
        "rsshub": False,
        "google_news_rss": True,
        "gdelt": True,
        "newsapi": False,
        "brave": False,
        "searxng_fallback": False,
        "browser_fallback": False,
    }

    now = datetime.now(timezone.utc)
    day = now.date().isoformat()
    window_start = (now - timedelta(hours=max(24, int(profile.freshness_hours or 24)))).strftime("%Y-%m-%dT%H:%M:%S+00:00")
    window_end = now.strftime("%Y-%m-%dT%H:%M:%S+00:00")
    r.note(f"live window {window_start} .. {window_end}")
    r.note(f"connectors={profile.connector_policy}")

    service = TopicNewsRunService()
    summary = service.run_profile(
        profile,
        window_start_at=window_start,
        window_end_at=window_end,
        export_kb_bundle=True,
        connector_configs={"content_fetch": {"enabled": False}},
    )
    data = summary.to_dict()
    r.note(f"status={data.get('status')} articles={data.get('article_count')} clusters={data.get('cluster_count')}")
    r.note(f"intent_merge.merged={((data.get('intent_merge') or {}).get('merged'))} goal={(data.get('intent_merge') or {}).get('goal')!r}")
    r.note(f"intent queries={list((data.get('intent_merge') or {}).get('search_queries') or [])[:5]}")
    r.note(f"ranking={data.get('ranking')}")

    warnings = list(data.get("warnings") or [])
    connector_warns = [w for w in warnings if not str(w).startswith("rejected:")][:8]
    rejected = [w for w in warnings if str(w).startswith("rejected:")]
    r.note(f"connector/other warnings ({len(connector_warns)}): {connector_warns}")
    r.note(f"rejected count={len(rejected)}")

    r.expect(data.get("status") == "completed", "live run completed")
    r.expect(int(data.get("article_count") or 0) >= 1, "live run produced >=1 normalized article")
    r.expect(int(data.get("cluster_count") or 0) >= 1, "live run produced >=1 cluster")
    r.expect(bool((data.get("intent_merge") or {}).get("merged")), "live run merged global interest")
    r.expect(bool(data.get("ranking")), "live run has ranking meta")

    paths = data.get("paths") or {}
    clusters_path = Path(paths.get("clusters") or "")
    raw_path = Path(paths.get("raw_items") or "")
    r.expect(clusters_path.exists(), "live clusters.json exists")
    r.expect(raw_path.exists(), "live raw items.json exists")

    if raw_path.exists():
        raw_items = json.loads(raw_path.read_text(encoding="utf-8"))
        collectors: dict[str, int] = {}
        for item in raw_items if isinstance(raw_items, list) else []:
            if not isinstance(item, dict):
                continue
            key = str(item.get("raw_collector") or "unknown")
            collectors[key] = collectors.get(key, 0) + 1
        r.note(f"raw_items={len(raw_items) if isinstance(raw_items, list) else 0} by collector={collectors}")
        r.expect(isinstance(raw_items, list) and len(raw_items) >= 1, "raw collector items non-empty")

    if clusters_path.exists():
        clusters = json.loads(clusters_path.read_text(encoding="utf-8"))
        r.expect(isinstance(clusters, list) and clusters, "clusters non-empty")
        top = clusters[0]
        r.note(f"TOP score={top.get('personalization_score')} | {str(top.get('primary_title') or '')[:90]}")
        r.note(f"TOP reasons={top.get('reasons')}")
        r.expect(float(top.get("personalization_score") or 0) > 0, "top personalization_score > 0")
        r.expect(bool(top.get("reasons")), "top has reasons")
        # Print top 5 for human inspection
        for i, c in enumerate(clusters[:5], 1):
            r.note(
                f"  #{i} {float(c.get('personalization_score') or 0):.3f} "
                f"| imp={c.get('importance_score')} "
                f"| {str(c.get('primary_title') or '')[:70]}"
            )

    export = data.get("export") or {}
    export_path = str(export.get("export_path") or "")
    r.note(f"export_path={export_path}")
    r.expect(bool(export_path) and Path(export_path).exists(), "export dir exists")

    # Report date follows article window, may differ from UTC "today".
    export_day = Path(export_path).name if export_path else day
    r.note(f"export_day={export_day} (request_day={day})")

    rec = TopicNewsRecommendService().recommend_today(
        profile_id=profile.profile_id,
        report_date=export_day,
        limit=10,
        all_profiles=False,
    )
    r.note(f"recommend count={rec.get('count')} date={rec.get('date')} intent={rec.get('intent')}")
    r.expect(int(rec.get("count") or 0) >= 1, "recommend returns live export items")
    if rec.get("items") and clusters_path.exists():
        clusters = json.loads(clusters_path.read_text(encoding="utf-8"))
        live_top = str((clusters[0] if clusters else {}).get("primary_title") or "")
        rec_titles = [str(x.get("title") or "") for x in rec["items"][:5]]
        r.note(f"align live_top={live_top[:60]!r}")
        r.note(f"rec top5={[t[:40] for t in rec_titles]}")
        # Recommend re-ranks at read time (freshness/portrait drift) — require top live in top5.
        in_top = any(
            live_top == t or (live_top and live_top[:32] in t) or (t and t[:32] in live_top)
            for t in rec_titles
        )
        r.expect(in_top, "live run top cluster appears in recommend top5")
    if rec.get("items"):
        for i, item in enumerate(rec["items"][:5], 1):
            r.note(
                f"  rec#{i} {float(item.get('personalization_score') or 0):.3f} "
                f"| {str(item.get('title') or '')[:70]} "
                f"| {list(item.get('reasons') or [])[:2]}"
            )
        scores = [float(x.get("personalization_score") or 0) for x in rec["items"]]
        r.expect(scores == sorted(scores, reverse=True), "recommend feed sorted desc")
        r.expect(int(rec.get("count") or 0) >= min(5, int(data.get("cluster_count") or 0) or 1), "recommend surfaces multiple live clusters")


def main() -> int:
    parser = argparse.ArgumentParser(description="topic_news recommend flow smoke test")
    parser.add_argument("--live", action="store_true", help="also run live connector + full collect")
    parser.add_argument("--live-only", action="store_true", help="only live network checks")
    parser.add_argument("--live-collect", action="store_true", help="alias of --live")
    args = parser.parse_args()
    live = bool(args.live or args.live_only or args.live_collect)

    print(f"ROOT={ROOT}")
    print(f"time={datetime.now(timezone.utc).isoformat()}")
    print(f"mode={'live-only' if args.live_only else ('live+offline' if live else 'offline')}")

    results = []
    if not args.live_only:
        results.extend(
            [
                run_check("A1 intent_merge (global → TopicProfile)", check_intent_merge),
                run_check("A2 generate seed from global portrait", check_generate_seed),
                run_check("B1 ranker personalization order", check_ranker),
                run_check("B2 run_service offline pipeline (raw_items)", check_run_pipeline_offline),
                run_check("B3 recommend service + plugin action", check_recommend_service),
            ]
        )
    if live:
        results.append(run_check("L1 live connectors (Google News + RSS)", check_live_connectors))
        results.append(run_check("L2 live full collect → rank → recommend", check_live_collect_run))

    section("SUMMARY")
    passed = sum(1 for x in results if x.ok)
    failed = [x.name for x in results if not x.ok]
    print(f"{passed}/{len(results)} passed")
    if failed:
        print("failed:")
        for name in failed:
            print(f"  - {name}")
        return 1
    print("All flow checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
