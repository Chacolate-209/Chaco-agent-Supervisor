from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from .models import EntityDayRecord, NewsArticle, NewsEventCluster, TopicProfile
from .reporter import ReportOutput
from .storage import TopicNewsStorage, write_json, write_jsonl, write_text
from .text_utils import isoformat_utc, stable_id


@dataclass
class ExportResult:
    export_id: str
    export_path: str
    manifest_path: str
    files: Dict[str, str]

    def to_dict(self) -> Dict[str, object]:
        return {
            "export_id": self.export_id,
            "export_path": self.export_path,
            "manifest_path": self.manifest_path,
            "files": dict(self.files),
        }


class TopicNewsExporter:
    def __init__(self, storage: TopicNewsStorage | None = None) -> None:
        self.storage = storage or TopicNewsStorage()

    def export_bundle(
        self,
        *,
        profile: TopicProfile,
        run_id: str,
        report_output: ReportOutput,
        articles: List[NewsArticle],
        clusters: List[NewsEventCluster],
        entity_records: List[EntityDayRecord],
    ) -> ExportResult:
        report = report_output.report
        export_dir = self.storage.export_dir(profile.profile_id, report.report_date)
        export_dir.mkdir(parents=True, exist_ok=True)
        report.export_path = str(export_dir)
        files = {
            "report": "report.md",
            "report_json": "report.json",
            "articles": "articles.jsonl",
            "clusters": "clusters.json",
            "entities": "entities.jsonl",
            "article_dir": "articles",
            "cluster_dir": "clusters",
        }
        write_text(export_dir / files["report"], report_output.markdown)
        write_json(export_dir / files["report_json"], report.to_dict())
        article_rows = _write_article_artifacts(export_dir / files["article_dir"], articles)
        cluster_rows = _write_cluster_artifacts(export_dir / files["cluster_dir"], clusters, article_rows)
        write_jsonl(export_dir / files["articles"], article_rows)
        write_json(export_dir / files["clusters"], cluster_rows)
        write_jsonl(export_dir / files["entities"], [item.to_dict() for item in entity_records])

        created_at = isoformat_utc(datetime.now(timezone.utc))
        export_id = stable_id("topic-news-export", profile.profile_id, report.report_date, run_id)
        manifest = {
            "export_id": export_id,
            "profile_id": profile.profile_id,
            "date": report.report_date,
            "source_run_ids": [run_id],
            "created_at": created_at,
            "files": files,
            "schema_version": "topic-news-export-v1",
        }
        manifest_path = export_dir / "manifest.json"
        write_json(manifest_path, manifest)

        # Register into unified materials archive catalog.
        try:
            from server.app.extend_util.source_hub.materials import materials_archive_store

            materials_archive_store.register_topic_news_export(
                export_path=export_dir,
                profile_id=profile.profile_id,
                report_date=report.report_date,
                export_id=export_id,
                article_count=len(articles),
                meta={"run_id": run_id, "cluster_count": len(clusters)},
            )
        except Exception:
            # Archive registration must not break export.
            pass

        return ExportResult(
            export_id=export_id,
            export_path=str(export_dir),
            manifest_path=str(manifest_path),
            files={key: str(export_dir / value) for key, value in files.items()},
        )


def _write_article_artifacts(article_dir: Path, articles: List[NewsArticle]) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for article in articles:
        row = article.to_dict()
        name = _artifact_name("article", row.get("article_id"), row.get("title"))
        json_path = article_dir / f"{name}.json"
        markdown_path = article_dir / f"{name}.md"
        row["local_file_path"] = str(json_path)
        row["local_markdown_path"] = str(markdown_path)
        write_json(json_path, row)
        write_text(markdown_path, _article_markdown(row))
        rows.append(row)
    return rows


def _write_cluster_artifacts(
    cluster_dir: Path,
    clusters: List[NewsEventCluster],
    article_rows: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    article_map = {str(item.get("article_id") or ""): item for item in article_rows}
    rows: List[Dict[str, Any]] = []
    for cluster in clusters:
        row = cluster.to_dict()
        name = _artifact_name("cluster", row.get("cluster_id"), row.get("primary_title"))
        json_path = cluster_dir / f"{name}.json"
        markdown_path = cluster_dir / f"{name}.md"
        linked_articles = [
            article_map[str(article_id)]
            for article_id in row.get("article_ids") or []
            if str(article_id) in article_map
        ]
        row["local_file_path"] = str(json_path)
        row["local_markdown_path"] = str(markdown_path)
        row["article_file_paths"] = [
            str(item.get("local_file_path") or "") for item in linked_articles if item.get("local_file_path")
        ]
        row["article_markdown_paths"] = [
            str(item.get("local_markdown_path") or "") for item in linked_articles if item.get("local_markdown_path")
        ]
        write_json(json_path, row)
        write_text(markdown_path, _cluster_markdown(row, linked_articles))
        rows.append(row)
    return rows


def _article_markdown(article: Dict[str, Any]) -> str:
    entities = [
        str(item.get("canonical_name") or item.get("entity_name") or "")
        for item in (article.get("entity_mentions") or [])
        if isinstance(item, dict) and str(item.get("canonical_name") or item.get("entity_name") or "").strip()
    ]
    lines = [
        f"# {article.get('title') or 'Untitled article'}",
        "",
        f"- Source: {article.get('source') or ''}",
        f"- Published: {article.get('published_at') or ''}",
        f"- URL: {article.get('url') or ''}",
        f"- Original URL: {article.get('original_url') or ''}",
        f"- URL Resolution: {article.get('url_resolution_status') or ''}",
        f"- Collector: {article.get('raw_collector') or ''}",
        f"- Entities: {', '.join(entities)}",
        "",
    ]
    snippet = str(article.get("snippet") or "").strip()
    excerpt = str(article.get("content_excerpt") or "").strip()
    full_text_excerpt = str(article.get("full_text_excerpt") or "").strip()
    if snippet:
        lines.extend(["## Snippet", "", snippet, ""])
    if excerpt and excerpt != snippet:
        lines.extend(["## Content Excerpt", "", excerpt, ""])
    if full_text_excerpt and full_text_excerpt not in {snippet, excerpt}:
        lines.extend(["## Full Text Excerpt", "", full_text_excerpt, ""])
    return "\n".join(lines).strip() + "\n"


def _cluster_markdown(cluster: Dict[str, Any], articles: List[Dict[str, Any]]) -> str:
    entities = [
        str(item.get("canonical_name") or item.get("entity_name") or "")
        for item in (cluster.get("entity_mentions") or [])
        if isinstance(item, dict) and str(item.get("canonical_name") or item.get("entity_name") or "").strip()
    ]
    lines = [
        f"# {cluster.get('primary_title') or 'Untitled event'}",
        "",
        f"- Cluster ID: {cluster.get('cluster_id') or ''}",
        f"- First Published: {cluster.get('first_published_at') or ''}",
        f"- Last Published: {cluster.get('last_published_at') or ''}",
        f"- Sources: {', '.join(str(item) for item in (cluster.get('sources') or []) if str(item).strip())}",
        f"- Entities: {', '.join(entities)}",
        f"- Article Count: {len(cluster.get('article_ids') or [])}",
        "",
    ]
    if cluster.get("summary"):
        lines.extend(["## Summary", "", str(cluster.get("summary") or ""), ""])
    lines.extend(["## Evidence Articles", ""])
    if not articles:
        lines.append("- No linked article artifacts.")
    for article in articles:
        lines.append(
            f"- {article.get('title') or ''} | {article.get('source') or ''} | "
            f"{article.get('published_at') or ''} | {article.get('url') or ''}"
        )
        if article.get("local_markdown_path"):
            lines.append(f"  - Local file: {article.get('local_markdown_path')}")
    return "\n".join(lines).strip() + "\n"


def _artifact_name(kind: str, value: Any, title: Any = "") -> str:
    raw = str(value or "").strip()
    if not raw:
        raw = stable_id(kind, title)
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "-", raw).strip("-._")
    return safe[:120] or stable_id(kind, title)
