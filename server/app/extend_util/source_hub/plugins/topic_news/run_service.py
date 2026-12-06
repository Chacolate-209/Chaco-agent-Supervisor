from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List

from .collectors import CollectionRunResult, TopicNewsCollector
from .content_fetcher import ArticleContentFetcher, ContentFetchResult
from .dedupe import NewsClusterer
from .entity_index import build_entity_day_index
from .exporter import ExportResult, TopicNewsExporter
from .intent_merge import apply_global_interest_to_profile
from .models import EntityDayRecord, NewsArticle, NewsEventCluster, TopicProfile
from .normalizer import ArticleNormalizer, NormalizationResult
from .ranker import personalize_run_outputs
from .reporter import DailyReportGenerator, ReportOutput
from .storage import TopicNewsStorage, write_json, write_jsonl, write_text
from .text_utils import date_key, isoformat_utc, stable_id


@dataclass
class TopicNewsRunSummary:
    run_id: str
    profile_id: str
    status: str
    started_at: str
    finished_at: str = ""
    article_count: int = 0
    cluster_count: int = 0
    entity_record_count: int = 0
    report_id: str = ""
    paths: Dict[str, str] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)
    export: Dict[str, Any] = field(default_factory=dict)
    intent_merge: Dict[str, Any] = field(default_factory=dict)
    ranking: Dict[str, Any] = field(default_factory=dict)
    region_stats: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "run_id": self.run_id,
            "profile_id": self.profile_id,
            "status": self.status,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "article_count": self.article_count,
            "cluster_count": self.cluster_count,
            "entity_record_count": self.entity_record_count,
            "report_id": self.report_id,
            "paths": dict(self.paths),
            "warnings": list(self.warnings),
            "export": dict(self.export),
            "intent_merge": dict(self.intent_merge),
            "ranking": dict(self.ranking),
            "region_stats": dict(self.region_stats),
        }


class TopicNewsRunService:
    def __init__(
        self,
        *,
        storage: TopicNewsStorage | None = None,
        collector: TopicNewsCollector | None = None,
        normalizer: ArticleNormalizer | None = None,
        reporter: DailyReportGenerator | None = None,
        exporter: TopicNewsExporter | None = None,
        content_fetcher: ArticleContentFetcher | None = None,
    ) -> None:
        self.storage = storage or TopicNewsStorage()
        self.collector = collector or TopicNewsCollector()
        self.normalizer = normalizer or ArticleNormalizer()
        self.reporter = reporter or DailyReportGenerator()
        self.exporter = exporter or TopicNewsExporter(self.storage)
        self.content_fetcher = content_fetcher or ArticleContentFetcher(storage=self.storage)

    def run_profile(
        self,
        profile: TopicProfile,
        *,
        raw_items: List[Dict[str, Any]] | None = None,
        window_start_at: str = "",
        window_end_at: str = "",
        fetched_at: str = "",
        export_kb_bundle: bool | None = None,
        connector_configs: Dict[str, Dict[str, Any]] | None = None,
        progress_callback: Callable[[str, str], None] | None = None,
    ) -> TopicNewsRunSummary:
        started_at = isoformat_utc(datetime.now(timezone.utc))
        run_id = stable_id("topic-news-run", profile.profile_id, started_at, window_start_at, window_end_at)
        run_dir = self.storage.run_dir(run_id)
        raw_dir = run_dir / "raw"
        raw_dir.mkdir(parents=True, exist_ok=True)

        # Merge global interest portrait into this run's profile (queries / keywords / excludes).
        profile, intent_meta = apply_global_interest_to_profile(profile)
        write_json(run_dir / "intent_merge.json", intent_meta)

        summary = TopicNewsRunSummary(
            run_id=run_id,
            profile_id=profile.profile_id,
            status="running",
            started_at=started_at,
            intent_merge=intent_meta,
        )
        collection = CollectionRunResult(items=list(raw_items or []), connector_results=[])
        if raw_items is None:
            _notify_progress(progress_callback, "collecting", "正在按关注方向采集新闻")
            collection = self.collector.collect(
                profile,
                window_start_at=window_start_at,
                window_end_at=window_end_at,
                limit=profile.max_items,
                connector_configs=connector_configs,
                progress_callback=progress_callback,
            )
        else:
            # Offline fixtures / injected items: still tag + soft region balance.
            from .region_balance import balance_region_items, region_policy_from_source_policy
            from .source_packs import resolve_source_policy

            region_cfg = region_policy_from_source_policy(resolve_source_policy(profile.source_policy))
            if region_cfg["enabled"] and collection.items:
                balanced, stats = balance_region_items(
                    list(collection.items),
                    domestic_ratio=float(region_cfg["domestic_ratio"]),
                    limit=max(1, int(profile.max_items or len(collection.items))),
                )
                collection.items = balanced
                collection.region_stats = stats
        _notify_progress(progress_callback, "normalizing", "正在标准化、过滤和去重新闻")
        write_json(raw_dir / "items.json", collection.items)
        if collection.connector_results:
            write_json(raw_dir / "connectors.json", [item.to_dict() for item in collection.connector_results])
        if getattr(collection, "region_stats", None):
            write_json(raw_dir / "region_stats.json", collection.region_stats)
        summary.region_stats = dict(getattr(collection, "region_stats", None) or {})

        normalized = self.normalizer.normalize(
            collection.items,
            profile,
            window_start_at=window_start_at,
            window_end_at=window_end_at,
            fetched_at=fetched_at or started_at,
        )
        _notify_progress(progress_callback, "enriching", "正在补全正文并提取可用信息")
        content_fetch = self._maybe_fetch_content(
            profile,
            normalized.articles,
            connector_configs=connector_configs or {},
        )
        if content_fetch is not None:
            normalized.articles = content_fetch.articles
            normalized.warnings.extend(content_fetch.warnings)
        _notify_progress(progress_callback, "clustering", "正在聚类事件并建立实体索引")
        clusters, entity_records = self._cluster_and_index(profile, normalized.articles)
        clusters, ranked_articles, ranking_meta = personalize_run_outputs(
            profile,
            clusters,
            normalized.articles,
        )
        normalized.articles = ranked_articles
        summary.ranking = ranking_meta
        write_json(run_dir / "ranking.json", ranking_meta)

        _notify_progress(progress_callback, "reporting", "正在生成专题日报")
        report_output = self.reporter.generate(
            profile=profile,
            articles=normalized.articles,
            clusters=clusters,
            entity_records=entity_records,
            report_date=_report_date(normalized.articles, window_start_at, window_end_at),
            window_start_at=window_start_at,
            window_end_at=window_end_at,
        )
        self._write_run_outputs(
            run_dir=run_dir,
            normalized=normalized,
            clusters=clusters,
            entity_records=entity_records,
            report_output=report_output,
        )

        summary.article_count = len(normalized.articles)
        summary.cluster_count = len(clusters)
        summary.entity_record_count = len(entity_records)
        summary.report_id = report_output.report.report_id
        summary.warnings = collection.warnings() + list(normalized.warnings or []) + [
            f"rejected:{item.reason}:{item.item_ref}" for item in normalized.rejected
        ]
        summary.paths = {
            "raw_items": str(raw_dir / "items.json"),
            "articles": str(run_dir / "articles.jsonl"),
            "clusters": str(run_dir / "clusters.json"),
            "entities": str(run_dir / "entities.jsonl"),
            "report_json": str(run_dir / "report.json"),
            "report_md": str(run_dir / "report.md"),
            "summary": str(run_dir / "run_summary.json"),
            "intent_merge": str(run_dir / "intent_merge.json"),
            "ranking": str(run_dir / "ranking.json"),
            "region_stats": str(raw_dir / "region_stats.json"),
        }

        should_export = profile.kb_export_enabled if export_kb_bundle is None else bool(export_kb_bundle)
        if should_export:
            _notify_progress(progress_callback, "exporting", "正在导出日报和文章资料到资料箱")
            export_result = self.exporter.export_bundle(
                profile=profile,
                run_id=run_id,
                report_output=report_output,
                articles=normalized.articles,
                clusters=clusters,
                entity_records=entity_records,
            )
            summary.export = export_result.to_dict()
            report_output.report.export_path = export_result.export_path
            write_json(run_dir / "report.json", report_output.report.to_dict())

        summary.status = "completed"
        summary.finished_at = isoformat_utc(datetime.now(timezone.utc))
        write_json(run_dir / "run_summary.json", summary.to_dict())
        return summary
    @staticmethod
    def _cluster_and_index(
        profile: TopicProfile,
        articles: List[NewsArticle],
    ) -> tuple[List[NewsEventCluster], List[EntityDayRecord]]:
        cluster_result = NewsClusterer(profile).cluster(articles)
        entity_records = build_entity_day_index(profile.profile_id, cluster_result.unique_articles, cluster_result.clusters)
        return cluster_result.clusters, entity_records

    @staticmethod
    def _write_run_outputs(
        *,
        run_dir,
        normalized: NormalizationResult,
        clusters: List[NewsEventCluster],
        entity_records: List[EntityDayRecord],
        report_output: ReportOutput,
    ) -> None:
        write_jsonl(run_dir / "articles.jsonl", [item.to_dict() for item in normalized.articles])
        write_json(run_dir / "clusters.json", [item.to_dict() for item in clusters])
        write_jsonl(run_dir / "entities.jsonl", [item.to_dict() for item in entity_records])
        write_json(run_dir / "normalization.json", normalized.to_dict())
        write_json(run_dir / "report.json", report_output.report.to_dict())
        write_text(run_dir / "report.md", report_output.markdown)

    def _maybe_fetch_content(
        self,
        profile: TopicProfile,
        articles: List[NewsArticle],
        *,
        connector_configs: Dict[str, Dict[str, Any]],
    ) -> ContentFetchResult | None:
        policy = dict(profile.source_policy or {})
        config = dict(connector_configs.get("content_fetch") or {})
        enabled_value = config.get("enabled", policy.get("content_fetch_enabled", False))
        enabled = enabled_value if isinstance(enabled_value, bool) else str(enabled_value).strip().lower() in {"1", "true", "yes", "on"}
        if not enabled:
            return None
        merged_config = {
            "max_articles": policy.get("content_fetch_max_articles", 12),
            "max_source_tier": policy.get("content_fetch_max_source_tier", 3),
            "min_text_chars": policy.get("content_fetch_min_text_chars", 400),
            "excerpt_chars": policy.get("content_fetch_excerpt_chars", 2200),
        }
        merged_config.update(config)
        return self.content_fetcher.enrich(articles, profile, config=merged_config)


def _notify_progress(callback: Callable[[str, str], None] | None, phase: str, message: str) -> None:
    """Keep optional UI/job progress best-effort; collection must never fail because of it."""
    if callback is None:
        return
    try:
        callback(phase, message)
    except Exception:
        pass


def _report_date(articles: List[NewsArticle], window_start_at: str, window_end_at: str) -> str:
    article_days: Dict[str, int] = {}
    for article in articles:
        day = date_key(article.published_at)
        if day:
            article_days[day] = article_days.get(day, 0) + 1
    if article_days:
        return sorted(article_days.items(), key=lambda item: (item[1], item[0]), reverse=True)[0][0]
    for value in (window_start_at, window_end_at):
        day = date_key(value)
        if day:
            return day
    return datetime.now(timezone.utc).date().isoformat()
