from __future__ import annotations

"""Build personalized recommendation feed from export bundles."""

import json
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional

from .intent_merge import intent_terms_for_ranking
from .models import NewsArticle, NewsEventCluster, TopicProfile
from .profile_store import topic_profile_store
from .ranker import TopicNewsRanker
from .storage import TopicNewsStorage


class TopicNewsRecommendService:
    def __init__(self, storage: TopicNewsStorage | None = None) -> None:
        self.storage = storage or TopicNewsStorage()

    def recommend_today(
        self,
        *,
        profile_id: str = "",
        report_date: str = "",
        limit: int = 20,
        all_profiles: bool = False,
    ) -> Dict[str, Any]:
        day = str(report_date or "").strip() or date.today().isoformat()
        limit = max(1, min(int(limit or 20), 50))
        topic_profile_store.ensure_defaults()

        profile_ids: List[str]
        if profile_id:
            profile_ids = [str(profile_id).strip()]
        elif all_profiles:
            profile_ids = [p.profile_id for p in topic_profile_store.list_profiles()]
        else:
            # Default: first profile or all if multiple — prefer all for hub feed.
            profiles = topic_profile_store.list_profiles()
            profile_ids = [p.profile_id for p in profiles]

        items: List[Dict[str, Any]] = []
        warnings: List[str] = []
        used_profiles: List[str] = []

        for pid in profile_ids:
            profile = topic_profile_store.get_profile(pid)
            if profile is None:
                warnings.append(f"profile_not_found:{pid}")
                continue
            bundle = self._load_best_bundle(pid, day)
            if not bundle:
                warnings.append(f"no_export:{pid}:{day}")
                continue
            used_profiles.append(pid)
            clusters = [NewsEventCluster(**_cluster_kwargs(c, pid)) for c in bundle.get("clusters") or [] if isinstance(c, dict)]
            articles = [NewsArticle.from_dict(a) for a in bundle.get("articles") or [] if isinstance(a, dict)]
            ranker = TopicNewsRanker(profile)
            # Re-rank with current portrait even if scores already exist (portrait may have changed).
            feed = ranker.build_feed_items(
                clusters,
                articles=articles,
                limit=limit if not all_profiles and len(profile_ids) == 1 else max(limit, 30),
                profile_id=pid,
                report_date=str(bundle.get("date") or day),
            )
            excluded_terms = [str(term).strip().lower() for term in (profile.excluded_terms or []) if str(term).strip()]
            if excluded_terms:
                feed = [
                    row for row in feed
                    if not any(
                        term in (
                            str(row.get("title") or row.get("primary_title") or "") + " " + str(row.get("summary") or "")
                        ).lower()
                        for term in excluded_terms
                    )
                ]
            for row in feed:
                row["profile_name"] = profile.name
                row["headline_summary"] = str((bundle.get("report") or {}).get("headline_summary") or "")
            items.extend(feed)

        items.sort(
            key=lambda row: (
                -float(row.get("personalization_score") or 0.0),
                -float(row.get("importance_score") or 0.0),
            )
        )
        items = items[:limit]

        intent_preview = {}
        if profile_ids:
            p0 = topic_profile_store.get_profile(profile_ids[0])
            if p0 is not None:
                intent_preview = intent_terms_for_ranking(p0)
                intent_preview = {
                    "goal": intent_preview.get("goal") or "",
                    "interests": (intent_preview.get("interests") or [])[:8],
                    "keywords": (intent_preview.get("keywords") or [])[:8],
                }

        return {
            "date": day,
            "items": items,
            "count": len(items),
            "profiles": used_profiles,
            "intent": intent_preview,
            "warnings": warnings,
        }

    def _load_best_bundle(self, profile_id: str, report_date: str) -> Optional[Dict[str, Any]]:
        dirs = list(self.storage.iter_export_dirs(profile_id=profile_id, report_date=report_date))
        if not dirs and report_date:
            # Fall back to latest export for profile.
            dirs = list(self.storage.iter_export_dirs(profile_id=profile_id, report_date=""))[:1]
        for export_dir in dirs:
            bundle = _load_export_bundle(export_dir)
            if bundle and (bundle.get("clusters") or bundle.get("articles")):
                return bundle
        return None


def _cluster_kwargs(data: Dict[str, Any], profile_id: str) -> Dict[str, Any]:
    # NewsEventCluster requires certain fields; tolerate partial export rows.
    return {
        "cluster_id": str(data.get("cluster_id") or ""),
        "profile_id": str(data.get("profile_id") or profile_id),
        "primary_title": str(data.get("primary_title") or data.get("title") or ""),
        "article_ids": list(data.get("article_ids") or []),
        "sources": list(data.get("sources") or []),
        "source_count": int(data.get("source_count") or len(data.get("sources") or []) or 0),
        "first_published_at": str(data.get("first_published_at") or ""),
        "last_published_at": str(data.get("last_published_at") or ""),
        "first_seen_at": str(data.get("first_seen_at") or ""),
        "last_seen_at": str(data.get("last_seen_at") or ""),
        "lifecycle_phase": str(data.get("lifecycle_phase") or "breaking"),
        "importance_score": float(data.get("importance_score") or 0.0),
        "confidence_score": float(data.get("confidence_score") or 0.0),
        "topic_tags": list(data.get("topic_tags") or []),
        "entity_mentions": list(data.get("entity_mentions") or []),
        "evidence_refs": list(data.get("evidence_refs") or []),
        "merge_reasons": list(data.get("merge_reasons") or []),
        "personalization_score": float(data.get("personalization_score") or 0.0),
        "reasons": list(data.get("reasons") or []),
    }


def _load_export_bundle(export_dir: Path) -> Optional[Dict[str, Any]]:
    if not export_dir.exists() or not export_dir.is_dir():
        return None
    report = _read_json(export_dir / "report.json")
    manifest = _read_json(export_dir / "manifest.json")
    clusters = _read_json(export_dir / "clusters.json")
    if not isinstance(clusters, list):
        # Some exports nest under report
        clusters = (report or {}).get("clusters") if isinstance(report, dict) else []
    articles = _read_jsonl(export_dir / "articles.jsonl")
    if not articles:
        articles_json = _read_json(export_dir / "articles.json")
        if isinstance(articles_json, list):
            articles = articles_json
    return {
        "date": str((manifest or {}).get("date") or export_dir.name),
        "profile_id": str((manifest or {}).get("profile_id") or export_dir.parent.name),
        "report": report if isinstance(report, dict) else {},
        "manifest": manifest if isinstance(manifest, dict) else {},
        "clusters": clusters if isinstance(clusters, list) else [],
        "articles": articles,
        "export_path": str(export_dir),
    }


def _read_json(path: Path) -> Any:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _read_jsonl(path: Path) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    rows: List[Dict[str, Any]] = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
            except Exception:
                continue
            if isinstance(item, dict):
                rows.append(item)
    except Exception:
        return []
    return rows
