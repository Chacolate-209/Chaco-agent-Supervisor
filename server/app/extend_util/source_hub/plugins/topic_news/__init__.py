from __future__ import annotations

import importlib
from typing import Any

__all__ = [
    "ArticleNormalizer",
    "ArticleContentFetcher",
    "ClusterResult",
    "CollectionRunResult",
    "ContentFetchResult",
    "DailyTopicReport",
    "DailyReportGenerator",
    "EntityDayRecord",
    "EntityExtractor",
    "EntityMention",
    "KBDocumentBuildResult",
    "KBRebuildResult",
    "KBSyncResult",
    "NewsArticle",
    "NewsFocusSearchResult",
    "NewsFocusSearchService",
    "NewsClusterer",
    "NewsEventCluster",
    "NormalizationIssue",
    "NormalizationResult",
    "ReportOutput",
    "SOURCE_PACKS",
    "TopicProfile",
    "DEFAULT_AI_PROFILE",
    "PROFILE_GENERATION_GUIDANCE",
    "TopicProfileStore",
    "TopicNewsCollector",
    "TERMINAL_STATUSES",
    "TopicNewsJobRunner",
    "TopicNewsKBBridge",
    "TopicNewsRunService",
    "TopicNewsRunSummary",
    "TopicNewsStorage",
    "build_entity_day_index",
    "available_source_packs",
    "generate_topic_profile_draft",
    "normalize_generated_profile",
    "resolve_source_policy",
    "topic_profile_store",
]

# name -> (relative_module, attr)
_LAZY_EXPORTS = {
    "ArticleNormalizer": (".normalizer", "ArticleNormalizer"),
    "ArticleContentFetcher": (".content_fetcher", "ArticleContentFetcher"),
    "ClusterResult": (".dedupe", "ClusterResult"),
    "CollectionRunResult": (".collectors", "CollectionRunResult"),
    "ContentFetchResult": (".content_fetcher", "ContentFetchResult"),
    "DailyTopicReport": (".models", "DailyTopicReport"),
    "DailyReportGenerator": (".reporter", "DailyReportGenerator"),
    "EntityDayRecord": (".models", "EntityDayRecord"),
    "EntityExtractor": (".entity_extractor", "EntityExtractor"),
    "EntityMention": (".models", "EntityMention"),
    "KBDocumentBuildResult": (".kb_bridge", "KBDocumentBuildResult"),
    "KBRebuildResult": (".kb_bridge", "KBRebuildResult"),
    "KBSyncResult": (".kb_bridge", "KBSyncResult"),
    "NewsArticle": (".models", "NewsArticle"),
    "NewsFocusSearchResult": (".news_focus_search", "NewsFocusSearchResult"),
    "NewsFocusSearchService": (".news_focus_search", "NewsFocusSearchService"),
    "NewsClusterer": (".dedupe", "NewsClusterer"),
    "NewsEventCluster": (".models", "NewsEventCluster"),
    "NormalizationIssue": (".normalizer", "NormalizationIssue"),
    "NormalizationResult": (".normalizer", "NormalizationResult"),
    "ReportOutput": (".reporter", "ReportOutput"),
    "SOURCE_PACKS": (".source_packs", "SOURCE_PACKS"),
    "TopicProfile": (".models", "TopicProfile"),
    "DEFAULT_AI_PROFILE": (".profile_store", "DEFAULT_AI_PROFILE"),
    "PROFILE_GENERATION_GUIDANCE": (".profile_generator", "PROFILE_GENERATION_GUIDANCE"),
    "TopicProfileStore": (".profile_store", "TopicProfileStore"),
    "TopicNewsCollector": (".collectors", "TopicNewsCollector"),
    "TERMINAL_STATUSES": (".job_runner", "TERMINAL_STATUSES"),
    "TopicNewsJobRunner": (".job_runner", "TopicNewsJobRunner"),
    "TopicNewsKBBridge": (".kb_bridge", "TopicNewsKBBridge"),
    "TopicNewsRunService": (".run_service", "TopicNewsRunService"),
    "TopicNewsRunSummary": (".run_service", "TopicNewsRunSummary"),
    "TopicNewsStorage": (".storage", "TopicNewsStorage"),
    "build_entity_day_index": (".entity_index", "build_entity_day_index"),
    "available_source_packs": (".source_packs", "available_source_packs"),
    "generate_topic_profile_draft": (".profile_generator", "generate_topic_profile_draft"),
    "normalize_generated_profile": (".profile_generator", "normalize_generated_profile"),
    "resolve_source_policy": (".source_packs", "resolve_source_policy"),
    "topic_profile_store": (".profile_store", "topic_profile_store"),
}


def __getattr__(name: str) -> Any:
    target = _LAZY_EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr = target
    module = importlib.import_module(module_name, __name__)
    value = getattr(module, attr)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals().keys()) | set(__all__))
