from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from datetime import date
from pathlib import Path
from typing import Any, Dict, Iterable, List, Tuple

from quart import Blueprint, jsonify, request

from server.app.extend_util.source_hub.plugins.topic_news.kb_bridge import TopicNewsKBBridge, news_kb_id
from server.app.extend_util.source_hub.plugins.topic_news.job_runner import (
    TopicNewsJobRunner,
    apply_profile_run_overrides,
    connector_configs_from_payload,
)
from server.app.extend_util.source_hub.plugins.topic_news.models import TopicProfile
from server.app.extend_util.source_hub.plugins.topic_news.news_focus_search import NewsFocusSearchService
from server.app.extend_util.source_hub.plugins.topic_news.profile_generator import generate_topic_profile_draft
from server.app.extend_util.source_hub.plugins.topic_news.profile_store import normalize_profile_id, topic_profile_store
from server.app.extend_util.source_hub.plugins.topic_news.run_service import TopicNewsRunService
from server.app.extend_util.source_hub.plugins.topic_news.source_packs import available_source_packs
from server.app.extend_util.source_hub.plugins.topic_news.storage import TopicNewsStorage

topic_news_bp = Blueprint("topic_news", __name__, url_prefix="/api/topic-news")

storage = TopicNewsStorage()
run_service = TopicNewsRunService(storage=storage)
kb_bridge = TopicNewsKBBridge(storage=storage)
search_service = NewsFocusSearchService(storage=storage)
job_runner = TopicNewsJobRunner(storage=storage, run_service=run_service, kb_bridge=kb_bridge)


@topic_news_bp.route("/profiles", methods=["GET"])
async def list_profiles():
    topic_profile_store.ensure_defaults()
    profiles = [profile.to_dict() for profile in topic_profile_store.list_profiles()]
    return jsonify({"success": True, "profiles": profiles})


@topic_news_bp.route("/source-packs", methods=["GET"])
async def list_source_packs():
    topic_profile_store.ensure_defaults()
    return jsonify({"success": True, "source_packs": available_source_packs()})


@topic_news_bp.route("/source-packs/generate", methods=["POST"])
async def generate_source_pack_api():
    """
    Auto-generate a topic source pack and assembly recipe.
    Body: { topic, keywords?, use_model?, persist?, include_base_packs?, domestic_ratio? }
    """
    from server.app.extend_util.source_hub.plugins.topic_news.source_pack_generator import generate_source_pack

    payload = await _json_payload()
    try:
        result = await asyncio.to_thread(generate_source_pack, payload)
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    status = 200 if result.get("ok") else 400
    return jsonify({"success": bool(result.get("ok")), **result}), status


@topic_news_bp.route("/source-packs/library", methods=["GET"])
async def list_source_pack_library():
    from server.app.extend_util.source_hub.plugins.topic_news.pack_store import list_library_packs

    rows = await asyncio.to_thread(list_library_packs)
    return jsonify({"success": True, "packs": rows, "count": len(rows)})


@topic_news_bp.route("/source-packs/library", methods=["POST"])
async def save_source_pack_library():
    from server.app.extend_util.source_hub.plugins.topic_news.pack_store import save_library_pack

    payload = await _json_payload()
    pack = payload.get("pack") if isinstance(payload.get("pack"), dict) else payload
    try:
        saved = await asyncio.to_thread(save_library_pack, pack, pack_id=str(payload.get("pack_id") or ""))
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    return jsonify({"success": True, "pack": saved})


@topic_news_bp.route("/source-packs/library/<pack_id>", methods=["DELETE"])
async def delete_source_pack_library(pack_id: str):
    from server.app.extend_util.source_hub.plugins.topic_news.pack_store import delete_library_pack

    deleted = await asyncio.to_thread(delete_library_pack, pack_id)
    return jsonify({"success": deleted})


@topic_news_bp.route("/profiles", methods=["POST"])
async def create_profile():
    payload = await _json_payload()
    try:
        profile = topic_profile_store.save_profile(payload)
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    return jsonify({"success": True, "profile": profile.to_dict()})


@topic_news_bp.route("/profiles/generate", methods=["POST"])
async def generate_profile():
    payload = await _json_payload()
    try:
        result = await asyncio.to_thread(generate_topic_profile_draft, payload)
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    return jsonify({"success": True, **result})


@topic_news_bp.route("/profiles/<profile_id>", methods=["GET"])
async def get_profile(profile_id: str):
    profile = topic_profile_store.get_profile(profile_id)
    if profile is None:
        return jsonify({"success": False, "error": "profile not found"}), 404
    return jsonify({"success": True, "profile": profile.to_dict()})


@topic_news_bp.route("/profiles/<profile_id>", methods=["PUT"])
async def update_profile(profile_id: str):
    payload = await _json_payload()
    payload["profile_id"] = normalize_profile_id(profile_id) or str(profile_id or "")
    try:
        profile = topic_profile_store.save_profile(payload)
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    return jsonify({"success": True, "profile": profile.to_dict()})


@topic_news_bp.route("/profiles/<profile_id>", methods=["DELETE"])
async def delete_profile(profile_id: str):
    deleted = topic_profile_store.delete_profile(profile_id)
    return jsonify({"success": deleted})


@topic_news_bp.route("/profiles/<profile_id>/run", methods=["POST"])
async def run_profile(profile_id: str):
    profile = topic_profile_store.get_profile(profile_id)
    if profile is None:
        return jsonify({"success": False, "error": "profile not found"}), 404
    payload = await _json_payload()
    async_mode = _bool_payload(payload, "async", True)
    if async_mode:
        status = job_runner.start_run(profile, payload=payload)
        return jsonify({"success": True, "accepted": True, "job": status, "job_id": status["job_id"]}), 202
    apply_profile_run_overrides(profile, payload)
    try:
        summary = await asyncio.to_thread(
            run_service.run_profile,
            profile,
            window_start_at=str(payload.get("window_start_at") or ""),
            window_end_at=str(payload.get("window_end_at") or ""),
            fetched_at=str(payload.get("fetched_at") or ""),
            export_kb_bundle=payload.get("export_kb_bundle"),
            connector_configs=connector_configs_from_payload(payload),
        )
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500
    run_payload = summary.to_dict()
    kb_sync = None
    if _bool_payload(payload, "auto_parse_kb", profile.auto_parse_kb) and summary.export.get("export_path"):
        try:
            kb_sync = await asyncio.to_thread(
                kb_bridge.sync_export,
                summary.export.get("export_path"),
                kb_id=str(payload.get("kb_id") or news_kb_id(profile.profile_id)),
                ensure_kb=_bool_payload(payload, "ensure_kb", True),
            )
            run_payload["kb_sync"] = kb_sync.to_dict()
        except Exception as exc:
            run_payload["kb_sync"] = {"status": "failed", "warnings": [str(exc)]}
    return jsonify({"success": True, "run": run_payload, "kb_sync": run_payload.get("kb_sync")})


@topic_news_bp.route("/jobs", methods=["GET"])
async def list_jobs():
    jobs = job_runner.list_statuses(profile_id=_arg("profile_id"), limit=_int_arg("limit", 30))
    return jsonify({"success": True, "jobs": jobs})


@topic_news_bp.route("/jobs/<job_id>", methods=["GET"])
async def get_job(job_id: str):
    status = job_runner.get_status(job_id)
    if not isinstance(status, dict):
        return jsonify({"success": False, "error": "job not found"}), 404
    return jsonify({"success": True, "job": status})


@topic_news_bp.route("/runs", methods=["GET"])
async def list_runs():
    profile_id = _arg("profile_id")
    runs = await asyncio.to_thread(_list_runs_payload, profile_id=profile_id)
    return jsonify({"success": True, "runs": runs})


@topic_news_bp.route("/runs/<run_id>", methods=["GET"])
async def get_run(run_id: str):
    summary = _read_json(storage.run_dir(run_id) / "run_summary.json")
    if not isinstance(summary, dict) or not summary:
        return jsonify({"success": False, "error": "run not found"}), 404
    return jsonify({"success": True, "run": summary})


@topic_news_bp.route("/reports", methods=["GET"])
async def list_reports():
    profile_id = _arg("profile_id")
    report_date = _arg("date")
    reports = await asyncio.to_thread(_list_reports_payload, profile_id=profile_id, report_date=report_date)
    return jsonify({"success": True, "reports": reports})


@topic_news_bp.route("/articles", methods=["GET"])
async def list_articles():
    profile_id = _arg("profile_id")
    report_date = _arg("date")
    query = _arg("q").lower()
    entity = _arg("entity")
    limit = _int_arg("limit", 80)
    articles = await asyncio.to_thread(
        _filter_articles,
        profile_id=profile_id,
        report_date=report_date,
        query=query,
        entity=entity,
        limit=limit,
    )
    return jsonify({"success": True, "articles": articles})


@topic_news_bp.route("/entities", methods=["GET"])
async def list_entities():
    profile_id = _arg("profile_id")
    report_date = _arg("date")
    entities = await asyncio.to_thread(_list_entities_payload, profile_id=profile_id, report_date=report_date)
    return jsonify({"success": True, "entities": entities})


@topic_news_bp.route("/search", methods=["GET"])
async def search_topic_news():
    result = await asyncio.to_thread(
        search_service.search,
        query=_arg("q"),
        profile_id=_arg("profile_id"),
        entity=_arg("entity"),
        date=_arg("date"),
        kb_id=_arg("kb_id"),
        top_k=_int_arg("limit", 10),
        include_vector=_bool_arg("include_vector", True),
        include_details=_bool_arg("include_details", False),
        detail_char_limit=_int_arg("detail_char_limit", 3500),
        detail_file_limit=_int_arg("detail_file_limit", 6),
    )
    return jsonify({"success": True, **result.to_dict()})


@topic_news_bp.route("/stats", methods=["GET"])
async def get_stats():
    profile_id = _arg("profile_id")
    report_date = _arg("date")
    stats = await asyncio.to_thread(_build_stats, profile_id=profile_id, report_date=report_date)
    return jsonify({"success": True, "stats": stats})


@topic_news_bp.route("/home/today", methods=["GET"])
async def get_home_today():
    topic_profile_store.ensure_defaults()
    today = _arg("date") or date.today().isoformat()
    groups = await asyncio.to_thread(_build_home_today_payload, today)
    return jsonify({"success": True, "date": today, "groups": groups})


@topic_news_bp.route("/recommend/today", methods=["GET"])
async def recommend_today():
    """
    Personalized feed for today (or given date).

    Re-ranks export clusters with global interest + TopicProfile signals.
    """
    from server.app.extend_util.source_hub.plugins.topic_news.recommend_service import (
        TopicNewsRecommendService,
    )

    profile_id = _arg("profile_id")
    result = await asyncio.to_thread(
        TopicNewsRecommendService(storage=storage).recommend_today,
        profile_id=profile_id,
        report_date=_arg("date") or date.today().isoformat(),
        limit=_int_arg("limit", 20),
        all_profiles=_bool_arg("all_profiles", not bool(profile_id)),
    )
    return jsonify({"success": True, **result})


def _list_runs_payload(*, profile_id: str) -> List[Dict[str, Any]]:
    runs = []
    if storage.runs_dir.exists():
        for run_dir in storage.runs_dir.iterdir():
            if not run_dir.is_dir():
                continue
            summary = _read_json(run_dir / "run_summary.json")
            if not isinstance(summary, dict):
                continue
            if profile_id and str(summary.get("profile_id") or "") != profile_id:
                continue
            runs.append(summary)
    runs.sort(key=lambda item: str(item.get("started_at") or ""), reverse=True)
    return runs


def _list_reports_payload(*, profile_id: str, report_date: str) -> List[Dict[str, Any]]:
    reports = []
    for export_dir in _iter_export_dirs(profile_id=profile_id, report_date=report_date):
        bundle = _load_bundle(export_dir)
        report = bundle.get("report") if isinstance(bundle.get("report"), dict) else {}
        manifest = bundle.get("manifest") if isinstance(bundle.get("manifest"), dict) else {}
        reports.append(
            {
                "profile_id": manifest.get("profile_id") or export_dir.parent.name,
                "date": manifest.get("date") or export_dir.name,
                "report": report,
                "manifest": manifest,
                "export_path": str(export_dir),
                "source_file": str(export_dir / "report.md"),
            }
        )
    reports.sort(key=lambda item: str(item.get("date") or ""), reverse=True)
    return reports


def _list_entities_payload(*, profile_id: str, report_date: str) -> List[Dict[str, Any]]:
    rows: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for export_dir in _iter_export_dirs(profile_id=profile_id, report_date=report_date):
        bundle = _load_bundle(export_dir)
        for item in bundle.get("entities") or []:
            if not isinstance(item, dict):
                continue
            name = str(item.get("entity_name") or "").strip()
            if not name:
                continue
            key = (name.lower(), str(item.get("entity_type") or "unknown"))
            row = rows.setdefault(
                key,
                {
                    "entity_name": name,
                    "entity_type": item.get("entity_type") or "unknown",
                    "mention_count": 0,
                    "article_count": 0,
                    "cluster_count": 0,
                    "dates": [],
                },
            )
            row["mention_count"] += int(item.get("mention_count") or 0)
            row["article_count"] += len(item.get("article_ids") or [])
            row["cluster_count"] += len(item.get("cluster_ids") or [])
            item_date = str(item.get("date") or bundle.get("date") or "")
            if item_date and item_date not in row["dates"]:
                row["dates"].append(item_date)
    return sorted(rows.values(), key=lambda item: (int(item["mention_count"]), int(item["article_count"])), reverse=True)


def _build_home_today_payload(today: str) -> List[Dict[str, Any]]:
    groups = []
    for profile in topic_profile_store.list_profiles():
        stats = _build_stats(profile_id=profile.profile_id, report_date=today)
        reports = []
        for export_dir in _iter_export_dirs(profile_id=profile.profile_id, report_date=today):
            report = _load_bundle(export_dir).get("report") or {}
            if isinstance(report, dict):
                reports.append(report)
        groups.append(
            {
                "profile_id": profile.profile_id,
                "name": profile.name,
                "date": today,
                "article_count": stats["article_count"],
                "cluster_count": stats["cluster_count"],
                "entity_count": stats["entity_count"],
                "headline_summary": str((reports[0] if reports else {}).get("headline_summary") or ""),
                "top_clusters": stats["top_clusters"][:3],
                "top_entities": stats["entities"][:5],
                "source_count": len(stats["sources"]),
                "latest_export_path": stats.get("latest_export_path") or "",
            }
        )
    return groups


@topic_news_bp.route("/exports/<profile_id>/<report_date>/parse-kb", methods=["POST"])
async def parse_export_to_kb(profile_id: str, report_date: str):
    export_dir = storage.resolve_export_dir(profile_id, report_date)
    if not export_dir.exists():
        return jsonify({"success": False, "error": "export not found"}), 404
    payload = await _json_payload()
    result = await asyncio.to_thread(
        kb_bridge.sync_export,
        export_dir,
        kb_id=str(payload.get("kb_id") or news_kb_id(profile_id)),
        ensure_kb=_bool_payload(payload, "ensure_kb", True),
    )
    return jsonify({"success": result.status in {"accepted", "skipped"}, "sync": result.to_dict()})


@topic_news_bp.route("/kb/rebuild", methods=["POST"])
async def rebuild_topic_news_kb():
    payload = await _json_payload()
    result = await asyncio.to_thread(
        kb_bridge.rebuild_exports,
        profile_id=str(payload.get("profile_id") or "").strip(),
        ensure_kb=_bool_payload(payload, "ensure_kb", True),
        clear_existing=_bool_payload(payload, "clear_existing", True),
    )
    return jsonify({"success": result.status in {"completed", "partial"}, "rebuild": result.to_dict()})


@topic_news_bp.route("/files/open", methods=["POST"])
async def open_topic_news_file():
    payload = await _json_payload()
    try:
        abs_path, rel_path = _resolve_topic_path(payload.get("path"), must_exist=True)
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    if not abs_path.is_file():
        return jsonify({"success": False, "error": "path must be file"}), 400
    try:
        _open_local_path(abs_path)
        return jsonify({"success": True, "opened": rel_path})
    except Exception as exc:
        return jsonify({"success": False, "error": f"open failed: {exc}"}), 500


@topic_news_bp.route("/files/reveal", methods=["POST"])
async def reveal_topic_news_file():
    payload = await _json_payload()
    try:
        abs_path, rel_path = _resolve_topic_path(payload.get("path"), must_exist=True)
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    try:
        _reveal_local_path(abs_path)
        return jsonify({"success": True, "revealed": rel_path})
    except Exception as exc:
        return jsonify({"success": False, "error": f"reveal failed: {exc}"}), 500


def _filter_articles(*, profile_id: str, report_date: str, query: str, entity: str, limit: int) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for export_dir in _iter_export_dirs(profile_id=profile_id, report_date=report_date):
        bundle = _load_bundle(export_dir)
        allowed_article_ids = _entity_article_ids(bundle.get("entities") or [], entity)
        cluster_map = _cluster_map_by_article(bundle.get("clusters") or [])
        for item in bundle.get("articles") or []:
            if not isinstance(item, dict):
                continue
            article_id = str(item.get("article_id") or "")
            if allowed_article_ids is not None and article_id not in allowed_article_ids:
                continue
            searchable = "\n".join(
                [
                    str(item.get("title") or ""),
                    str(item.get("snippet") or ""),
                    str(item.get("content_excerpt") or ""),
                    " ".join(str(tag) for tag in item.get("topic_tags") or []),
                    " ".join(str(mention.get("canonical_name") or mention.get("entity_name") or "") for mention in item.get("entity_mentions") or [] if isinstance(mention, dict)),
                ]
            ).lower()
            if query and query not in searchable:
                continue
            article = _article_summary(item)
            article["profile_id"] = bundle.get("profile_id") or export_dir.parent.name
            article["date"] = bundle.get("date") or export_dir.name
            article["source_file"] = (
                article.get("source_markdown_path")
                or article.get("source_file_path")
                or str(export_dir / "articles.jsonl")
            )
            article["source_index_file"] = str(export_dir / "articles.jsonl")
            article["export_path"] = str(export_dir)
            article["clusters"] = cluster_map.get(article_id, [])
            out.append(article)
            if len(out) >= max(1, limit):
                return out
    return out


def _build_stats(*, profile_id: str, report_date: str) -> Dict[str, Any]:
    source_counts: Dict[str, int] = {}
    entity_counts: Dict[str, Dict[str, Any]] = {}
    daily_counts: Dict[str, int] = {}
    clusters: List[Dict[str, Any]] = []
    article_count = 0
    latest_export_path = ""
    export_dirs = list(_iter_export_dirs(profile_id=profile_id, report_date=report_date))
    if not export_dirs and report_date:
        # The UI defaults to today, but a profile may not have collected today.
        # Fall back to its latest available export instead of showing an empty dashboard.
        export_dirs = list(_iter_export_dirs(profile_id=profile_id, report_date=""))
    for export_dir in export_dirs:
        if not latest_export_path:
            latest_export_path = str(export_dir)
        bundle = _load_bundle(export_dir)
        bundle_date = str(bundle.get("date") or export_dir.name)
        articles = [item for item in bundle.get("articles") or [] if isinstance(item, dict)]
        article_count += len(articles)
        daily_counts[bundle_date] = daily_counts.get(bundle_date, 0) + len(articles)
        for article in articles:
            source = str(article.get("source") or "unknown").strip() or "unknown"
            source_counts[source] = source_counts.get(source, 0) + 1
        for entity in bundle.get("entities") or []:
            if not isinstance(entity, dict):
                continue
            name = str(entity.get("entity_name") or "").strip()
            if not name:
                continue
            row = entity_counts.setdefault(
                name.lower(),
                {
                    "entity_name": name,
                    "entity_type": entity.get("entity_type") or "unknown",
                    "mention_count": 0,
                    "article_count": 0,
                },
            )
            row["mention_count"] += int(entity.get("mention_count") or 0)
            row["article_count"] += len(entity.get("article_ids") or [])
        for cluster in bundle.get("clusters") or []:
            if isinstance(cluster, dict):
                clusters.append(
                    {
                        "cluster_id": cluster.get("cluster_id") or "",
                        "primary_title": cluster.get("primary_title") or "",
                        "importance_score": cluster.get("importance_score") or 0,
                        "personalization_score": cluster.get("personalization_score") or 0,
                        "reasons": list(cluster.get("reasons") or [])[:6],
                        "source_count": cluster.get("source_count") or len(cluster.get("sources") or []),
                        "article_count": len(cluster.get("article_ids") or []),
                        "entities": _cluster_entities(cluster),
                    }
                )
    clusters.sort(
        key=lambda item: (
            float(item.get("personalization_score") or 0),
            float(item.get("importance_score") or 0),
            int(item.get("article_count") or 0),
        ),
        reverse=True,
    )
    return {
        "profile_id": profile_id,
        "date": report_date,
        "article_count": article_count,
        "cluster_count": len(clusters),
        "entity_count": len(entity_counts),
        "sources": [{"name": key, "count": value} for key, value in sorted(source_counts.items(), key=lambda item: item[1], reverse=True)],
        "entities": sorted(entity_counts.values(), key=lambda item: (item["mention_count"], item["article_count"]), reverse=True),
        "data_date": max(daily_counts) if daily_counts else report_date,
        "daily": [{"date": key, "count": value} for key, value in sorted(daily_counts.items())],
        "top_clusters": clusters[:10],
        "latest_export_path": latest_export_path,
    }


def _article_summary(item: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "article_id": item.get("article_id") or "",
        "title": item.get("title") or "",
        "url": item.get("url") or "",
        "source": item.get("source") or "",
        "source_tier": item.get("source_tier") or 3,
        "published_at": item.get("published_at") or "",
        "fetched_at": item.get("fetched_at") or "",
        "language": item.get("language") or "",
        "snippet": item.get("snippet") or "",
        "content_excerpt": _clamp(str(item.get("content_excerpt") or ""), 420),
        "full_text_excerpt": _clamp(str(item.get("full_text_excerpt") or ""), 420),
        "content_fetch_status": item.get("content_fetch_status") or "",
        "topic_tags": item.get("topic_tags") or [],
        "entity_mentions": item.get("entity_mentions") or [],
        "freshness_state": item.get("freshness_state") or "",
        "confidence": item.get("confidence") or 0,
        "source_file_path": item.get("local_file_path") or "",
        "source_markdown_path": item.get("local_markdown_path") or "",
    }


def _iter_export_dirs(*, profile_id: str, report_date: str) -> Iterable[Path]:
    return storage.iter_export_dirs(profile_id=profile_id, report_date=report_date)


def _load_bundle(export_dir: Path) -> Dict[str, Any]:
    manifest = _read_json(export_dir / "manifest.json")
    files = manifest.get("files") if isinstance(manifest, dict) and isinstance(manifest.get("files"), dict) else {}
    report = _read_json(export_dir / str(files.get("report_json") or "report.json"))
    articles = _read_jsonl(export_dir / str(files.get("articles") or "articles.jsonl"))
    clusters = _read_json(export_dir / str(files.get("clusters") or "clusters.json"))
    entities = _read_jsonl(export_dir / str(files.get("entities") or "entities.jsonl"))
    if not isinstance(clusters, list):
        clusters = []
    return {
        "manifest": manifest if isinstance(manifest, dict) else {},
        "report": report if isinstance(report, dict) else {},
        "articles": articles,
        "clusters": clusters,
        "entities": entities,
        "profile_id": str(manifest.get("profile_id") or export_dir.parent.name) if isinstance(manifest, dict) else export_dir.parent.name,
        "date": str(manifest.get("date") or export_dir.name) if isinstance(manifest, dict) else export_dir.name,
    }


def _entity_article_ids(entities: List[Dict[str, Any]], entity: str) -> set[str] | None:
    if not entity:
        return None
    target = entity.strip().lower()
    ids: set[str] = set()
    for row in entities:
        if str(row.get("entity_name") or "").strip().lower() == target:
            ids.update(str(item) for item in row.get("article_ids") or [])
    return ids


def _cluster_map_by_article(clusters: List[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    out: Dict[str, List[Dict[str, Any]]] = {}
    for cluster in clusters:
        if not isinstance(cluster, dict):
            continue
        summary = {
            "cluster_id": cluster.get("cluster_id") or "",
            "primary_title": cluster.get("primary_title") or "",
            "importance_score": cluster.get("importance_score") or 0,
        }
        for article_id in cluster.get("article_ids") or []:
            out.setdefault(str(article_id), []).append(summary)
    return out


def _cluster_entities(cluster: Dict[str, Any]) -> List[str]:
    out: List[str] = []
    seen: set[str] = set()
    for item in cluster.get("entity_mentions") or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("canonical_name") or item.get("entity_name") or "").strip()
        if not name:
            continue
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(name)
    return out[:8]


def _resolve_topic_path(path_text: Any, *, must_exist: bool = False) -> Tuple[Path, str]:
    text = str(path_text or "").strip()
    if not text:
        raise ValueError("missing path")
    # Operational topic-news root + unified materials root (exports live under materials).
    roots = [storage.data_dir.resolve(), storage.exports_dir.resolve()]
    uniq_roots: List[Path] = []
    for root in roots:
        if root not in uniq_roots:
            uniq_roots.append(root)

    candidate = Path(text)
    if not candidate.is_absolute():
        candidate = uniq_roots[0] / text
    resolved = candidate.resolve()
    rel_path = ""
    for root in uniq_roots:
        try:
            rel_path = resolved.relative_to(root).as_posix()
            break
        except Exception:
            continue
    if not rel_path:
        raise ValueError("path must be inside topic news data root or materials archives")
    if must_exist and not resolved.exists():
        raise ValueError("path not found")
    return resolved, rel_path


def _open_local_path(target: Path) -> None:
    resolved = target.resolve()
    if os.name == "nt":
        os.startfile(str(resolved))
        return
    if sys.platform == "darwin":
        subprocess.Popen(["open", str(resolved)])
        return
    subprocess.Popen(["xdg-open", str(resolved)])


def _reveal_local_path(target: Path) -> None:
    resolved = target.resolve()
    if os.name == "nt":
        if resolved.is_file():
            subprocess.Popen(["explorer.exe", f"/select,{resolved}"])
            return
        os.startfile(str(resolved))
        return
    if sys.platform == "darwin":
        if resolved.is_file():
            subprocess.Popen(["open", "-R", str(resolved)])
            return
        subprocess.Popen(["open", str(resolved)])
        return
    reveal_target = resolved.parent if resolved.is_file() else resolved
    subprocess.Popen(["xdg-open", str(reveal_target)])


async def _json_payload() -> Dict[str, Any]:
    payload = await request.get_json(silent=True)
    return payload if isinstance(payload, dict) else {}


def _arg(name: str, default: str = "") -> str:
    return str(request.args.get(name) or default).strip()


def _int_arg(name: str, default: int) -> int:
    try:
        return int(request.args.get(name) or default)
    except Exception:
        return default


def _bool_arg(name: str, default: bool) -> bool:
    value = request.args.get(name)
    if value is None:
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}


def _bool_payload(payload: Dict[str, Any], name: str, default: bool) -> bool:
    value = payload.get(name)
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _read_jsonl(path: Path) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            text = line.strip()
            if not text:
                continue
            loaded = json.loads(text)
            if isinstance(loaded, dict):
                rows.append(loaded)
    except Exception:
        return []
    return rows


def _clamp(text: str, limit: int) -> str:
    value = str(text or "").strip()
    if len(value) <= limit:
        return value
    return value[:limit].rstrip() + "..."
