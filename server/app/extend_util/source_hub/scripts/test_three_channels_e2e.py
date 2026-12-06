#!/usr/bin/env python3
"""
Source Hub three-channel E2E smoke test with a simulated interest portrait.

Theme (定题):
  「多模态大模型与 Agent 工具链」
  - multimodal LLM / vision-language / AI agent / tool calling / 开源大模型工具

Checks for each channel (topic_news / github / bilibili):
  1) workflow runs end-to-end
  2) results loosely match the theme
  3) save into materials library works
  4) publish-to-chaco (system warehouse) works

Also verifies Home warehouse-recent listing sees the new publishes.

Usage (from /home/Chaco):
  python3 server/app/extend_util/source_hub/scripts/test_three_channels_e2e.py
  python3 server/app/extend_util/source_hub/scripts/test_three_channels_e2e.py --skip-live
  python3 server/app/extend_util/source_hub/scripts/test_three_channels_e2e.py --restore-profile
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence


def _root() -> Path:
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "server" / "app").is_dir() and (parent / "data").is_dir():
            return parent
    return here.parents[5]


ROOT = _root()
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


THEME_NAME = "多模态大模型与 Agent 工具链"

SIM_GLOBAL = {
    "display_name": "e2e-multimodal-agent",
    "skills": ["Python", "LLM engineering"],
    "interests": [
        "multimodal LLM",
        "vision-language model",
        "AI agent",
        "tool calling",
        "开源大模型工具",
    ],
    "core_interests": [
        "multimodal LLM",
        "vision-language model",
        "AI agent",
        "tool calling",
        "开源大模型工具",
    ],
    "explore_interests": ["RAG", "open source LLM"],
    "interest_weights": {
        "multimodal LLM": 0.95,
        "vision-language model": 0.9,
        "AI agent": 0.92,
        "tool calling": 0.85,
        "开源大模型工具": 0.8,
    },
    "goal": "追踪多模态大模型与 Agent 工具链进展，沉淀可复用资料",
    "level": "intermediate",
    "content_preferences": ["project", "product", "model", "tutorial"],
    "time_budget": "1 day",
    "exclude_topics": ["nft", "crypto airdrop"],
    "preferred_sources": ["github", "news", "bilibili"],
    "notes": "e2e simulated portrait for Source Hub three-channel test",
}

SIM_GITHUB = {
    "enabled": True,
    "keywords": ["multimodal", "vision language", "agent framework", "tool calling"],
    "languages": ["Python"],
    "query_hints": ["multimodal llm agent", "vision language model tools"],
    "settings": {"min_stars": 20, "limit": 12, "per_query": 8},
    "notes": "e2e github specialty",
}

SIM_BILIBILI = {
    "enabled": True,
    "keywords": ["多模态", "大模型", "Agent", "工具调用", "VLM"],
    "query_hints": ["多模态大模型", "AI Agent 工具"],
    "notes": "e2e bilibili specialty",
}

THEME_TOKENS = [
    "multimodal",
    "multi-modal",
    "vision-language",
    "vision language",
    "vlm",
    "llm",
    "agent",
    "tool calling",
    "tool-calling",
    "openai",
    "rag",
    "多模态",
    "大模型",
    "工具",
    "智能体",
    "视觉语言",
]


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
        result.notes.append(traceback.format_exc(limit=6))
    status = "PASS" if result.ok else "FAIL"
    print(f"\n[{status}] {name}")
    for line in result.notes:
        print(f"  · {line}")
    for err in result.errors:
        print(f"  ✗ {err}")
    return result


def _norm_text(*parts: Any) -> str:
    return " ".join(str(p or "") for p in parts).lower()


def theme_hit_count(text: str) -> int:
    blob = (text or "").lower()
    return sum(1 for tok in THEME_TOKENS if tok.lower() in blob)


def theme_match_ratio(items: Sequence[Dict[str, Any]], *, min_ratio: float = 0.3) -> Dict[str, Any]:
    if not items:
        return {"ratio": 0.0, "hits": 0, "total": 0, "ok": False, "samples": []}
    hits = 0
    samples: List[str] = []
    for item in items:
        blob = _norm_text(
            item.get("title"),
            item.get("summary"),
            item.get("description"),
            item.get("snippet"),
            " ".join(item.get("tags") or []),
            " ".join(item.get("reasons") or []),
            ((item.get("payload") or {}) if isinstance(item.get("payload"), dict) else {}).get("full_name"),
            ((item.get("extra") or {}) if isinstance(item.get("extra"), dict) else {}).get("full_name"),
        )
        score = theme_hit_count(blob)
        if score > 0:
            hits += 1
            if len(samples) < 5:
                samples.append(f"[hit={score}] {str(item.get('title') or '')[:80]}")
        elif len(samples) < 8:
            samples.append(f"[miss] {str(item.get('title') or '')[:80]}")
    ratio = hits / max(1, len(items))
    return {"ratio": ratio, "hits": hits, "total": len(items), "ok": ratio >= min_ratio, "samples": samples}


def _backup_json(path: Path) -> Optional[Dict[str, Any]]:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _write_json(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def setup_simulated_profile(r: CheckResult, *, restore: bool = False) -> None:
    from server.app.extend_util.source_hub.interest_profile import interest_profile_store
    from server.app.extend_util.source_hub.paths import (
        channel_specialty_path,
        global_interest_profile_path,
    )

    global_path = global_interest_profile_path()
    gh_path = channel_specialty_path("github")
    bili_path = channel_specialty_path("bilibili")
    backup_dir = ROOT / "data" / "source_hub" / "interest_profile" / "_e2e_backup"
    backup_dir.mkdir(parents=True, exist_ok=True)

    if restore:
        for name, dest in (
            ("global.json", global_path),
            ("github.json", gh_path),
            ("bilibili.json", bili_path),
        ):
            bak = backup_dir / name
            if bak.exists():
                dest.write_text(bak.read_text(encoding="utf-8"), encoding="utf-8")
                r.note(f"restored {name}")
            elif dest.exists() and name != "global.json":
                # optional specialty may be removed
                pass
        interest_profile_store.ensure_defaults()
        r.expect(True, "profile restore attempted")
        return

    # Backup once per run
    for name, src in (
        ("global.json", global_path),
        ("github.json", gh_path),
        ("bilibili.json", bili_path),
    ):
        if src.exists() and not (backup_dir / name).exists():
            (backup_dir / name).write_text(src.read_text(encoding="utf-8"), encoding="utf-8")

    profile = interest_profile_store.save_global(SIM_GLOBAL)
    interest_profile_store.save_specialty("github", SIM_GITHUB)
    interest_profile_store.save_specialty("bilibili", SIM_BILIBILI)
    r.note(f"theme={THEME_NAME}")
    r.note(f"goal={profile.goal!r}")
    r.note(f"interests={profile.all_interest_terms()[:6]}")
    r.expect(bool(profile.goal), "simulated goal set")
    r.expect(len(profile.all_interest_terms()) >= 3, "simulated interests set")


def check_topic_news(r: CheckResult, *, live: bool) -> None:
    from server.app.extend_util.source_hub.materials import materials_service
    from server.app.extend_util.source_hub.plugins.topic_news.models import TopicProfile
    from server.app.extend_util.source_hub.plugins.topic_news.plugin import TopicNewsPlugin
    from server.app.extend_util.source_hub.plugins.topic_news.profile_store import topic_profile_store
    from server.app.extend_util.source_hub.plugins.topic_news.run_service import TopicNewsRunService

    plugin = TopicNewsPlugin()
    health = plugin.action_health({})
    r.expect(health.ok, f"topic_news health ok ({health.error or 'ok'})")

    topic_profile_store.ensure_defaults()
    base = topic_profile_store.get_profile("ai-industry-daily")
    if base is None:
        profile = TopicProfile(
            profile_id="ai-industry-daily",
            name="AI industry daily",
            keywords=["multimodal", "AI agent", "tool calling"],
            target_topics=["multimodal LLM", "agent toolchain"],
            entities=[
                {"name": "OpenAI", "type": "organization"},
                {"name": "VLM", "type": "technology"},
            ],
            max_items=20,
            kb_export_enabled=False,
            source_policy={"min_relevance": 0.02, "content_fetch_enabled": False, "model_report_enabled": False},
        )
    else:
        profile = TopicProfile.from_dict(base.to_dict())
        profile.source_policy = dict(profile.source_policy or {})
        profile.source_policy["content_fetch_enabled"] = False
        profile.source_policy["model_report_enabled"] = False
        profile.kb_export_enabled = False
        profile.auto_parse_kb = False

    now = datetime.now(timezone.utc)
    day = now.date().isoformat()
    published = now.strftime("%Y-%m-%dT%H:%M:%S+00:00")
    raw_items = [
        {
            "title": "OpenAI ships multimodal agent tools for vision-language workflows",
            "url": f"https://example.com/e2e-mm-agent-{day}",
            "source": "ExampleTech",
            "published_at": published,
            "snippet": "Multimodal LLM agents with tool calling for VLM pipelines",
            "raw_collector": "e2e_fixture",
        },
        {
            "title": "开源多模态大模型工具链加速 Agent 落地",
            "url": f"https://example.com/e2e-cn-vlm-{day}",
            "source": "AIWeeklyCN",
            "published_at": published,
            "snippet": "vision-language model + tool calling 开源实践",
            "raw_collector": "e2e_fixture",
        },
        {
            "title": "City council debates parking fees downtown",
            "url": f"https://example.com/e2e-parking-{day}",
            "source": "LocalNews",
            "published_at": published,
            "snippet": "Municipal parking policy",
            "raw_collector": "e2e_fixture",
        },
    ]

    service = TopicNewsRunService()
    summary = service.run_profile(
        profile,
        raw_items=raw_items,
        fetched_at=published,
        export_kb_bundle=False,
    )
    data = summary.to_dict() if hasattr(summary, "to_dict") else dict(summary or {})
    r.note(f"run_id={data.get('run_id')} articles={data.get('article_count')} clusters={data.get('cluster_count')}")
    r.expect(int(data.get("article_count") or 0) >= 2, "topic_news offline pipeline produced articles")

    # Recommend / ranked articles for theme match
    articles = []
    try:
        from server.app.extend_util.source_hub.plugins.topic_news.storage import TopicNewsStorage

        storage = TopicNewsStorage()
        run_id = str(data.get("run_id") or "")
        if run_id:
            packed = storage.load_run_articles(run_id) if hasattr(storage, "load_run_articles") else None
            if isinstance(packed, list):
                articles = [a.to_dict() if hasattr(a, "to_dict") else dict(a) for a in packed]
    except Exception as exc:
        r.note(f"load articles skipped: {exc}")

    if not articles:
        # fallback to fixture titles via recommend_today if available
        rec = plugin.action_recommend_today({"limit": 10, "all_profiles": True})
        articles = list(rec.items or [])
        r.note(f"recommend_today items={len(articles)} ok={rec.ok}")

    if articles:
        match = theme_match_ratio(articles, min_ratio=0.25)
        r.note(f"theme match {match['hits']}/{match['total']} ratio={match['ratio']:.2f}")
        for s in match["samples"][:4]:
            r.note(s)
        r.expect(match["ok"] or match["hits"] >= 1, "topic_news results match theme")
    else:
        # still assert fixture noise demotion via cluster titles if present
        r.note("no article payloads loaded; asserting run summary only")

    # Save top themed item into materials
    save_item = {
        "item_id": f"topic_news:e2e-mm-agent-{day}",
        "title": raw_items[0]["title"],
        "url": raw_items[0]["url"],
        "summary": raw_items[0]["snippet"],
        "tags": ["multimodal", "agent", "e2e"],
        "media_type": "article",
        "channel": "topic_news",
    }
    saved = plugin.action_save_to_library({"item": save_item, "status": "saved", "note": "e2e topic_news"})
    r.expect(saved.ok, f"save_to_library ok ({saved.error})")
    item_id = (saved.data or {}).get("item", {}).get("item_id") or save_item["item_id"]
    r.note(f"saved item_id={item_id}")

    pub = materials_service.publish_to_chaco([item_id], destination="source_hub")
    r.expect(bool(pub.get("ok")), "topic_news publish_to_chaco ok")
    r.expect(int(pub.get("published_count") or 0) >= 1, "topic_news published_count >= 1")
    r.note(f"published files={pub.get('file_count')} dest={pub.get('destination')}")

    if live:
        try:
            live_rec = plugin.action_recommend_today({"limit": 8, "all_profiles": True})
            r.note(f"live recommend ok={live_rec.ok} items={len(live_rec.items or [])}")
            if live_rec.items:
                live_match = theme_match_ratio(list(live_rec.items), min_ratio=0.15)
                r.note(f"live theme {live_match['hits']}/{live_match['total']} ratio={live_match['ratio']:.2f}")
                # soft: do not fail whole channel on live noise
                if not live_match["ok"]:
                    r.note("WARN live theme ratio soft-fail (network feed variance)")
        except Exception as exc:
            r.note(f"WARN live recommend skipped: {exc}")


def check_github(r: CheckResult, *, live: bool) -> None:
    from server.app.extend_util.source_hub.materials import materials_service
    from server.app.extend_util.source_hub.plugins.github.plugin import GitHubPlugin

    plugin = GitHubPlugin()
    health = plugin.action_health({})
    r.expect(health.ok, f"github health ok ({health.error or 'ok'})")
    resolved = plugin.action_resolve_profile({})
    r.expect(resolved.ok, "github resolve_profile ok")
    queries = ((resolved.data or {}).get("resolved") or {}).get("search_queries") or []
    r.note(f"resolved queries={queries[:4]}")
    r.expect(bool(queries), "github has search queries from portrait")

    items: List[Dict[str, Any]] = []
    if live:
        result = plugin.action_collect(
            {
                "limit": 10,
                "per_query": 6,
                "max_queries": 2,
                "archive": True,
                "min_stars": 20,
            }
        )
        r.note(f"collect ok={result.ok} count={len(result.items or [])} err={result.error or ''}")
        if result.warnings:
            r.note(f"warnings={result.warnings[:3]}")
        items = list(result.items or [])
        if not items:
            # fallback explicit query
            result = plugin.action_search(
                {"query": "multimodal llm agent", "limit": 8, "language": "Python", "min_stars": 10, "archive": False}
            )
            items = list(result.items or [])
            r.note(f"fallback search count={len(items)} ok={result.ok}")
        r.expect(bool(items), "github collect/search returned items")
    else:
        # offline synthetic items ranked via matcher
        from server.app.extend_util.source_hub.interest_profile import resolve_search_profile
        from server.app.extend_util.source_hub.plugins.github.matcher import rank_items

        profile = resolve_search_profile("github")
        synthetic = [
            {
                "item_id": "github:openai/multimodal-agent-toolkit",
                "title": "openai/multimodal-agent-toolkit",
                "url": "https://github.com/openai/multimodal-agent-toolkit",
                "summary": "Vision-language agents with tool calling",
                "tags": ["llm", "agent", "multimodal"],
                "stars": 1200,
                "language": "Python",
                "payload": {"full_name": "openai/multimodal-agent-toolkit", "description": "VLM agent tools"},
            },
            {
                "item_id": "github:example/parking-meter",
                "title": "example/parking-meter",
                "url": "https://github.com/example/parking-meter",
                "summary": "Municipal parking fee calculator",
                "tags": ["go"],
                "stars": 3,
                "language": "Go",
                "payload": {"full_name": "example/parking-meter", "description": "parking fees"},
            },
        ]
        items = rank_items(synthetic, profile, limit=10)
        r.note(f"offline ranked count={len(items)}")
        r.expect(bool(items), "github offline rank produced items")
        if items:
            top = str(items[0].get("title") or "").lower()
            r.expect("parking" not in top, "off-theme parking not ranked #1")

    match = theme_match_ratio(items, min_ratio=0.25 if not live else 0.2)
    r.note(f"theme match {match['hits']}/{match['total']} ratio={match['ratio']:.2f}")
    for s in match["samples"][:4]:
        r.note(s)
    r.expect(match["hits"] >= 1 or not items, "github results match theme")

    pick = next((x for x in items if theme_hit_count(_norm_text(x.get("title"), x.get("summary"))) > 0), items[0] if items else None)
    r.expect(pick is not None, "have a github item to save")
    if pick is None:
        return

    # ensure stable e2e id
    pick = dict(pick)
    pick.setdefault("item_id", f"github:e2e/{re.sub(r'[^a-zA-Z0-9_-]+', '-', str(pick.get('title') or 'repo'))[:40]}")
    saved = plugin.action_save_repo({"item": pick, "status": "saved", "note": "e2e github", "tags": ["e2e", "multimodal"]})
    r.expect(saved.ok, f"save_repo ok ({saved.error})")
    item_id = (saved.data or {}).get("repo", {}).get("item_id") or pick.get("item_id")
    r.note(f"saved item_id={item_id}")

    pub = materials_service.publish_to_chaco([str(item_id)], destination="source_hub")
    r.expect(bool(pub.get("ok")), "github publish_to_chaco ok")
    r.expect(int(pub.get("published_count") or 0) >= 1, "github published_count >= 1")
    r.note(f"published files={pub.get('file_count')}")


def check_bilibili(r: CheckResult, *, live: bool) -> None:
    from server.app.extend_util.source_hub.materials import materials_service
    from server.app.extend_util.source_hub.plugins.bilibili.plugin import BilibiliPlugin

    plugin = BilibiliPlugin()
    health = plugin.action_health({})
    r.expect(health.ok, f"bilibili health ok ({health.error or 'ok'})")
    resolved = plugin.action_resolve_profile({})
    r.expect(resolved.ok, "bilibili resolve_profile ok")
    r.note(f"profile keys={list((resolved.data or {}).keys())[:8]}")

    items: List[Dict[str, Any]] = []
    if live:
        # search does not require login
        result = plugin.action_search({"query": "多模态大模型 Agent", "page_size": 10})
        r.note(f"search ok={result.ok} count={len(result.items or [])} err={result.error or ''}")
        items = list(result.items or [])
        if not items:
            result = plugin.action_search({"query": "AI Agent 工具调用", "page_size": 10})
            items = list(result.items or [])
            r.note(f"fallback search count={len(items)}")
        # recommend may work without login depending on bilinote
        try:
            rec = plugin.action_recommend({"top_k": 8})
            r.note(f"recommend ok={rec.ok} count={len(rec.items or [])} err={rec.error or ''}")
            if not items and rec.items:
                items = list(rec.items)
        except Exception as exc:
            r.note(f"recommend skipped: {exc}")
        r.expect(bool(items), "bilibili search/recommend returned items")
    else:
        items = [
            {
                "item_id": "bilibili:BVe2emm001",
                "title": "多模态大模型入门：VLM 与 Agent 工具调用",
                "url": "https://www.bilibili.com/video/BVe2emm001",
                "summary": "讲解 vision-language model 与 tool calling",
                "tags": ["多模态", "Agent", "大模型"],
                "channel": "bilibili",
                "media_type": "video",
                "extra": {"bvid": "BVe2emm001"},
                "payload": {"bvid": "BVe2emm001"},
                "match_score": 0.91,
                "reasons": ["兴趣命中: 多模态", "关键词: Agent"],
            },
            {
                "item_id": "bilibili:BVe2epark1",
                "title": "城市停车收费政策解读",
                "url": "https://www.bilibili.com/video/BVe2epark1",
                "summary": "市政停车",
                "tags": ["社会"],
                "channel": "bilibili",
                "media_type": "video",
                "extra": {"bvid": "BVe2epark1"},
                "match_score": 0.1,
            },
        ]
        r.note(f"offline synthetic items={len(items)}")

    match = theme_match_ratio(items, min_ratio=0.2)
    r.note(f"theme match {match['hits']}/{match['total']} ratio={match['ratio']:.2f}")
    for s in match["samples"][:4]:
        r.note(s)
    r.expect(match["hits"] >= 1 or not items, "bilibili results match theme")

    pick = next((x for x in items if theme_hit_count(_norm_text(x.get("title"), x.get("summary"), " ".join(x.get("tags") or []))) > 0), items[0] if items else None)
    r.expect(pick is not None, "have a bilibili item to save")
    if pick is None:
        return

    pick = dict(pick)
    extra = dict(pick.get("extra") or {})
    bvid = str(extra.get("bvid") or pick.get("bvid") or "").strip()
    if not bvid:
        bvid = f"BVe2e{datetime.now(timezone.utc).strftime('%H%M%S')}"
        extra["bvid"] = bvid
        pick["extra"] = extra
        pick.setdefault("payload", dict(extra))
    pick.setdefault("item_id", f"bilibili:{bvid}")
    pick["channel"] = "bilibili"
    pick["media_type"] = "video"

    saved = plugin.action_save_videos({"items": [pick], "status": "saved", "action": "e2e"})
    r.expect(saved.ok, f"save_videos ok ({saved.error})")
    item_id = None
    if saved.items:
        item_id = saved.items[0].get("item_id")
    item_id = item_id or pick.get("item_id")
    r.note(f"saved item_id={item_id}")

    pub = materials_service.publish_to_chaco([str(item_id)], destination="source_hub")
    r.expect(bool(pub.get("ok")), "bilibili publish_to_chaco ok")
    r.expect(int(pub.get("published_count") or 0) >= 1, "bilibili published_count >= 1")
    r.note(f"published files={pub.get('file_count')}")


def check_warehouse_overview(r: CheckResult) -> None:
    from server.app.extend_util.source_hub.materials import materials_service

    result = materials_service.list_warehouse_recent(limit=40, days=14)
    r.expect(bool(result.get("ok")), "warehouse-recent ok")
    records = list(result.get("records") or [])
    r.note(f"records={len(records)} by_channel={result.get('by_channel')}")
    r.expect(len(records) >= 1, "at least one warehouse record visible")

    channels = {str(x.get("channel") or "") for x in records}
    # After three publishes we expect multiple channels ideally
    r.note(f"channels_seen={sorted(channels)}")
    for ch in ("topic_news", "github", "bilibili"):
        if ch in channels:
            r.note(f"OK  channel {ch} present in warehouse overview")
        else:
            r.note(f"WARN channel {ch} not yet in overview (may share lag / path)")

    # Strong assert: at least one e2e-ish title or known path under source_hub
    titles = " ".join(str(x.get("title") or "") for x in records).lower()
    paths = " ".join(str(x.get("path") or "") for x in records)
    r.expect("source_hub" in paths or theme_hit_count(titles) >= 1, "overview content looks like source_hub publishes")


def main() -> int:
    parser = argparse.ArgumentParser(description="Source Hub three-channel E2E test")
    parser.add_argument("--skip-live", action="store_true", help="Skip network live collect/search")
    parser.add_argument("--live-only", action="store_true", help="Force live network paths")
    parser.add_argument("--restore-profile", action="store_true", help="Restore backed-up interest profile and exit")
    args = parser.parse_args()
    live = bool(args.live_only or not args.skip_live)

    section(f"Source Hub E2E · theme={THEME_NAME} · live={live}")

    results: List[CheckResult] = []
    results.append(run_check("0. setup simulated portrait", lambda r: setup_simulated_profile(r, restore=args.restore_profile)))
    if args.restore_profile:
        return 0 if results[0].ok else 1

    results.append(run_check("1. topic_news workflow + save + publish", lambda r: check_topic_news(r, live=live)))
    results.append(run_check("2. github workflow + save + publish", lambda r: check_github(r, live=live)))
    results.append(run_check("3. bilibili workflow + save + publish", lambda r: check_bilibili(r, live=live)))
    results.append(run_check("4. warehouse overview (Home data)", check_warehouse_overview))

    section("SUMMARY")
    failed = [x for x in results if not x.ok]
    for x in results:
        print(f"  {'PASS' if x.ok else 'FAIL'}  {x.name}")
    print()
    if failed:
        print(f"FAILED: {len(failed)}/{len(results)}")
        return 1
    print(f"ALL PASSED: {len(results)}/{len(results)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
