from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from .entity_extractor import EntityExtractor
from .models import NewsArticle, NewsEventCluster, TopicProfile
from .text_utils import (
    canonicalize_url,
    date_key,
    host_from_url,
    hours_between,
    mixed_tokens,
    normalize_title,
    overlap_ratio,
    parse_datetime_to_utc,
    stable_id,
    text_fingerprint,
    text_similarity,
)


@dataclass
class ArticleSimilarity:
    left_article_id: str
    right_article_id: str
    score: float
    decision: str
    reasons: List[str] = field(default_factory=list)
    components: Dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "left_article_id": self.left_article_id,
            "right_article_id": self.right_article_id,
            "score": self.score,
            "decision": self.decision,
            "reasons": list(self.reasons),
            "components": dict(self.components),
        }


@dataclass
class ClusterResult:
    unique_articles: List[NewsArticle]
    clusters: List[NewsEventCluster]
    duplicate_of: Dict[str, str] = field(default_factory=dict)
    decisions: List[ArticleSimilarity] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "unique_articles": [item.to_dict() for item in self.unique_articles],
            "clusters": [item.to_dict() for item in self.clusters],
            "duplicate_of": dict(self.duplicate_of),
            "decisions": [item.to_dict() for item in self.decisions],
        }


class NewsClusterer:
    def __init__(
        self,
        profile: TopicProfile | Dict[str, Any],
        *,
        duplicate_threshold: float = 0.85,
        cluster_threshold: float = 0.65,
        extractor: Optional[EntityExtractor] = None,
    ) -> None:
        self.profile = profile if isinstance(profile, TopicProfile) else TopicProfile.from_dict(profile)
        self.duplicate_threshold = float(duplicate_threshold)
        self.cluster_threshold = float(cluster_threshold)
        self.extractor = extractor or EntityExtractor(self.profile)

    def cluster(self, articles: List[NewsArticle | Dict[str, Any]]) -> ClusterResult:
        prepared = [self._prepare_article(item) for item in articles or []]
        prepared = [item for item in prepared if item.title or item.url]
        unique_articles, duplicate_of, decisions = self._hard_dedupe(prepared)

        clusters: List[NewsEventCluster] = []
        article_by_id = {item.article_id: item for item in unique_articles}
        for article in sorted(unique_articles, key=self._sort_key):
            best_index = -1
            best_decision: Optional[ArticleSimilarity] = None
            for idx, cluster in enumerate(clusters):
                decision = self._compare_to_cluster(article, cluster, article_by_id)
                if best_decision is None or decision.score > best_decision.score:
                    best_index = idx
                    best_decision = decision

            if best_decision is not None and best_decision.score >= self.cluster_threshold:
                target = clusters[best_index]
                target.article_ids.append(article.article_id)
                target.evidence_refs.append(article.article_id)
                target.merge_reasons.extend(best_decision.reasons)
                decisions.append(best_decision)
                self._refresh_cluster(target, article_by_id)
            else:
                clusters.append(self._new_cluster(article))

        for cluster in clusters:
            self._refresh_cluster(cluster, article_by_id)
        clusters, cluster_merge_decisions = self._merge_similar_clusters(clusters, article_by_id)
        decisions.extend(cluster_merge_decisions)
        clusters.sort(key=lambda item: (-item.importance_score, item.first_published_at))
        return ClusterResult(
            unique_articles=unique_articles,
            clusters=clusters,
            duplicate_of=duplicate_of,
            decisions=decisions,
        )

    def compare_articles(self, left: NewsArticle, right: NewsArticle) -> ArticleSimilarity:
        left_url = canonicalize_url(left.url)
        right_url = canonicalize_url(right.url)
        left_id = left.article_id
        right_id = right.article_id
        reasons: List[str] = []

        if left_url and right_url and left_url == right_url:
            return ArticleSimilarity(
                left_article_id=left_id,
                right_article_id=right_id,
                score=1.0,
                decision="duplicate",
                reasons=["same_canonical_url"],
                components={"url": 1.0},
            )

        title_sim = text_similarity(left.title, right.title)
        snippet_sim = text_similarity(
            " ".join([left.snippet, left.content_excerpt])[:1200],
            " ".join([right.snippet, right.content_excerpt])[:1200],
        )
        entity_overlap = overlap_ratio(self._entity_names(left), self._entity_names(right))
        token_overlap = overlap_ratio(mixed_tokens(left.title), mixed_tokens(right.title))
        time_score = self._time_score(left.published_at, right.published_at)
        source_signal = self._source_signal(left, right)

        score = (
            title_sim * 0.36
            + entity_overlap * 0.24
            + snippet_sim * 0.14
            + token_overlap * 0.10
            + time_score * 0.10
            + source_signal * 0.06
        )
        if entity_overlap >= 0.80 and time_score >= 0.80 and token_overlap >= 0.45:
            score += 0.04
            reasons.append("entity_time_token_bonus")

        left_entities = self._entity_names(left)
        right_entities = self._entity_names(right)
        if left_entities and right_entities and entity_overlap <= 0 and title_sim < 0.82:
            score = min(score, 0.58)
            reasons.append("entity_guard")

        diff_hours = hours_between(left.published_at, right.published_at)
        if diff_hours is not None and diff_hours > 96 and title_sim < 0.90:
            score = min(score, 0.60)
            reasons.append("time_guard")

        if normalize_title(left.title) and normalize_title(left.title) == normalize_title(right.title):
            score = max(score, 0.90)
            reasons.append("same_normalized_title")
        elif title_sim >= 0.82:
            reasons.append("high_title_similarity")
        if entity_overlap >= 0.60:
            reasons.append("entity_overlap")
        if snippet_sim >= 0.70:
            reasons.append("snippet_similarity")
        if time_score >= 0.80:
            reasons.append("close_publish_time")
        if source_signal > 0:
            reasons.append("source_signal")

        bounded = round(max(0.0, min(1.0, score)), 3)
        if bounded >= self.duplicate_threshold:
            decision = "duplicate"
        elif bounded >= self.cluster_threshold:
            decision = "same_event"
        else:
            decision = "separate"
        return ArticleSimilarity(
            left_article_id=left_id,
            right_article_id=right_id,
            score=bounded,
            decision=decision,
            reasons=_dedupe(reasons),
            components={
                "title": round(title_sim, 3),
                "snippet": round(snippet_sim, 3),
                "entity": round(entity_overlap, 3),
                "token": round(token_overlap, 3),
                "time": round(time_score, 3),
                "source": round(source_signal, 3),
            },
        )

    def _prepare_article(self, article: NewsArticle | Dict[str, Any]) -> NewsArticle:
        item = article if isinstance(article, NewsArticle) else NewsArticle.from_dict(article)
        if not item.article_id:
            item.article_id = stable_id("article", canonicalize_url(item.url), item.title, item.published_at)
        if not item.source:
            item.source = host_from_url(item.url)
        if not item.entity_mentions:
            item.entity_mentions = [mention.to_dict() for mention in self.extractor.extract(item)]
        return item

    def _hard_dedupe(
        self,
        articles: List[NewsArticle],
    ) -> Tuple[List[NewsArticle], Dict[str, str], List[ArticleSimilarity]]:
        unique: List[NewsArticle] = []
        duplicate_of: Dict[str, str] = {}
        decisions: List[ArticleSimilarity] = []
        by_url: Dict[str, NewsArticle] = {}
        by_title_source: Dict[str, NewsArticle] = {}

        for article in articles:
            canonical_url = canonicalize_url(article.url)
            title_key = text_fingerprint(article.title)
            source_key = host_from_url(article.url) or article.source.lower()
            title_source_key = f"{source_key}|{title_key}" if title_key else ""

            duplicate_target: Optional[NewsArticle] = None
            reason = ""
            if canonical_url and canonical_url in by_url:
                duplicate_target = by_url[canonical_url]
                reason = "same_canonical_url"
            elif title_source_key and title_source_key in by_title_source:
                duplicate_target = by_title_source[title_source_key]
                reason = "same_source_title"

            if duplicate_target is not None:
                duplicate_of[article.article_id] = duplicate_target.article_id
                decisions.append(
                    ArticleSimilarity(
                        left_article_id=article.article_id,
                        right_article_id=duplicate_target.article_id,
                        score=1.0,
                        decision="duplicate",
                        reasons=[reason],
                        components={reason: 1.0},
                    )
                )
                continue

            unique.append(article)
            if canonical_url:
                by_url[canonical_url] = article
            if title_source_key:
                by_title_source[title_source_key] = article
        return unique, duplicate_of, decisions

    def _compare_to_cluster(
        self,
        article: NewsArticle,
        cluster: NewsEventCluster,
        article_by_id: Dict[str, NewsArticle],
    ) -> ArticleSimilarity:
        best: Optional[ArticleSimilarity] = None
        for article_id in cluster.article_ids:
            existing = article_by_id.get(article_id)
            if existing is None:
                continue
            decision = self.compare_articles(article, existing)
            if best is None or decision.score > best.score:
                best = decision
        if best is not None:
            return best
        return ArticleSimilarity(article.article_id, cluster.cluster_id, 0.0, "separate")

    def _merge_similar_clusters(
        self,
        clusters: List[NewsEventCluster],
        article_by_id: Dict[str, NewsArticle],
    ) -> tuple[List[NewsEventCluster], List[ArticleSimilarity]]:
        merged = list(clusters)
        decisions: List[ArticleSimilarity] = []
        changed = True
        while changed:
            changed = False
            for left_idx in range(len(merged)):
                if changed:
                    break
                for right_idx in range(left_idx + 1, len(merged)):
                    decision = self._compare_clusters(merged[left_idx], merged[right_idx])
                    if decision.score < 0.62:
                        continue
                    target = merged[left_idx]
                    source = merged.pop(right_idx)
                    target.article_ids = _dedupe(target.article_ids + source.article_ids)
                    target.evidence_refs = _dedupe(target.evidence_refs + source.evidence_refs + source.article_ids)
                    target.merge_reasons = _dedupe(target.merge_reasons + source.merge_reasons + decision.reasons)
                    self._refresh_cluster(target, article_by_id)
                    decisions.append(decision)
                    changed = True
                    break
        return merged, decisions

    def _compare_clusters(self, left: NewsEventCluster, right: NewsEventCluster) -> ArticleSimilarity:
        left_entities = self._cluster_entity_names(left)
        right_entities = self._cluster_entity_names(right)
        entity_overlap = overlap_ratio(left_entities, right_entities)
        title_sim = text_similarity(left.primary_title, right.primary_title)
        token_overlap = overlap_ratio(mixed_tokens(left.primary_title), mixed_tokens(right.primary_title))
        action_overlap = overlap_ratio(_event_action_tokens(left.primary_title), _event_action_tokens(right.primary_title))
        time_score = self._time_score(left.first_published_at, right.first_published_at)
        source_signal = 0.8 if set(left.sources or []) != set(right.sources or []) else 0.2
        score = (
            title_sim * 0.34
            + entity_overlap * 0.30
            + token_overlap * 0.14
            + time_score * 0.10
            + action_overlap * 0.08
            + source_signal * 0.04
        )
        reasons: List[str] = []
        if entity_overlap <= 0 and title_sim < 0.88:
            score = min(score, 0.48)
            reasons.append("cluster_entity_guard")
        if entity_overlap > 0 and time_score >= 0.80 and (title_sim >= 0.54 or token_overlap >= 0.30 or action_overlap > 0):
            score += 0.08
            reasons.append("cluster_entity_time_bonus")
        if title_sim >= 0.70:
            reasons.append("cluster_title_similarity")
        if entity_overlap > 0:
            reasons.append("cluster_entity_overlap")
        if token_overlap >= 0.30:
            reasons.append("cluster_token_overlap")
        if action_overlap > 0:
            reasons.append("cluster_action_overlap")
        if time_score >= 0.80:
            reasons.append("cluster_close_publish_time")

        bounded = round(max(0.0, min(1.0, score)), 3)
        decision = "same_event_cluster" if bounded >= 0.62 else "separate"
        return ArticleSimilarity(
            left_article_id=left.cluster_id,
            right_article_id=right.cluster_id,
            score=bounded,
            decision=decision,
            reasons=_dedupe(reasons),
            components={
                "title": round(title_sim, 3),
                "entity": round(entity_overlap, 3),
                "token": round(token_overlap, 3),
                "time": round(time_score, 3),
                "action": round(action_overlap, 3),
                "source": round(source_signal, 3),
            },
        )

    def _new_cluster(self, article: NewsArticle) -> NewsEventCluster:
        return NewsEventCluster(
            cluster_id=stable_id("cluster", self.profile.profile_id, article.article_id, article.title),
            profile_id=self.profile.profile_id,
            primary_title=article.title,
            article_ids=[article.article_id],
            sources=[article.source] if article.source else [],
            source_count=1 if article.source else 0,
            first_published_at=article.published_at,
            last_published_at=article.published_at,
            first_seen_at=article.fetched_at,
            last_seen_at=article.fetched_at,
            importance_score=0.0,
            confidence_score=0.0,
            topic_tags=list(article.topic_tags),
            entity_mentions=list(article.entity_mentions),
            evidence_refs=[article.article_id],
        )

    def _refresh_cluster(self, cluster: NewsEventCluster, article_by_id: Dict[str, NewsArticle]) -> None:
        articles = [article_by_id[item] for item in cluster.article_ids if item in article_by_id]
        if not articles:
            return
        sources = _dedupe([item.source for item in articles if item.source])
        published_values = [item.published_at for item in articles if item.published_at]
        fetched_values = [item.fetched_at for item in articles if item.fetched_at]
        entity_mentions = self._merge_entity_mentions(articles)
        cluster.sources = sources
        cluster.source_count = len(sources)
        cluster.first_published_at = self._min_time(published_values)
        cluster.last_published_at = self._max_time(published_values)
        cluster.first_seen_at = self._min_time(fetched_values)
        cluster.last_seen_at = self._max_time(fetched_values)
        cluster.topic_tags = _dedupe([tag for item in articles for tag in item.topic_tags])
        cluster.entity_mentions = entity_mentions
        cluster.evidence_refs = _dedupe(cluster.evidence_refs + cluster.article_ids)
        cluster.primary_title = self._select_primary_title(articles)
        cluster.lifecycle_phase = self._lifecycle_phase(articles)
        cluster.importance_score = self._importance_score(articles, entity_mentions, sources)
        cluster.confidence_score = self._confidence_score(articles, sources)
        cluster.merge_reasons = _dedupe(cluster.merge_reasons)

    @staticmethod
    def _merge_entity_mentions(articles: List[NewsArticle]) -> List[Dict[str, Any]]:
        merged: Dict[str, Dict[str, Any]] = {}
        for article in articles:
            for mention in article.entity_mentions or []:
                name = str(mention.get("canonical_name") or mention.get("entity_name") or "").strip()
                if not name:
                    continue
                key = name.lower()
                current = merged.get(key)
                if current is None:
                    merged[key] = dict(mention)
                    continue
                current["mention_count"] = int(current.get("mention_count") or 0) + int(
                    mention.get("mention_count") or 1
                )
                current["confidence"] = max(float(current.get("confidence") or 0.0), float(mention.get("confidence") or 0.0))
        return sorted(merged.values(), key=lambda item: str(item.get("canonical_name") or item.get("entity_name") or ""))

    @staticmethod
    def _entity_names(article: NewsArticle) -> List[str]:
        out: List[str] = []
        for mention in article.entity_mentions or []:
            name = str(mention.get("canonical_name") or mention.get("entity_name") or "").strip()
            if name:
                out.append(name.lower())
        return _dedupe(out)

    @staticmethod
    def _cluster_entity_names(cluster: NewsEventCluster) -> List[str]:
        out: List[str] = []
        for mention in cluster.entity_mentions or []:
            name = str(mention.get("canonical_name") or mention.get("entity_name") or "").strip()
            if name:
                out.append(name.lower())
        return _dedupe(out)

    @staticmethod
    def _time_score(left: str, right: str) -> float:
        diff = hours_between(left, right)
        if diff is None:
            return 0.4
        if diff <= 6:
            return 1.0
        if diff <= 24:
            return 0.82
        if diff <= 72:
            return 0.45
        return 0.10

    @staticmethod
    def _source_signal(left: NewsArticle, right: NewsArticle) -> float:
        left_host = host_from_url(left.url) or left.source.lower()
        right_host = host_from_url(right.url) or right.source.lower()
        if not left_host or not right_host:
            return 0.0
        return 0.8 if left_host != right_host else 0.2

    @staticmethod
    def _select_primary_title(articles: List[NewsArticle]) -> str:
        ranked = sorted(
            articles,
            key=lambda item: (
                int(item.source_tier or 3),
                -len(item.title or ""),
                item.published_at or "",
            ),
        )
        return ranked[0].title if ranked else ""

    @staticmethod
    def _importance_score(
        articles: List[NewsArticle],
        entity_mentions: List[Dict[str, Any]],
        sources: List[str],
    ) -> float:
        score = 35 + len(articles) * 6 + len(sources) * 10 + min(8, len(entity_mentions)) * 2
        return round(min(100.0, float(score)), 2)

    @staticmethod
    def _confidence_score(articles: List[NewsArticle], sources: List[str]) -> float:
        base = 0.45 + min(0.25, max(0, len(sources) - 1) * 0.08) + min(0.20, len(articles) * 0.04)
        article_conf = [float(item.confidence or 0.0) for item in articles if item.confidence]
        if article_conf:
            base = max(base, sum(article_conf) / len(article_conf))
        return round(min(0.98, base), 3)

    @staticmethod
    def _lifecycle_phase(articles: List[NewsArticle]) -> str:
        dates = {date_key(item.published_at) for item in articles if date_key(item.published_at)}
        if len(articles) <= 1:
            return "breaking"
        if len(dates) >= 3:
            return "sustained"
        if len(articles) >= 3:
            return "developing"
        return "breaking"

    @staticmethod
    def _min_time(values: List[str]) -> str:
        parsed = [(parse_datetime_to_utc(value), value) for value in values if value]
        parsed = [item for item in parsed if item[0] is not None]
        if not parsed:
            return values[0] if values else ""
        return min(parsed, key=lambda item: item[0] or "")[1]

    @staticmethod
    def _max_time(values: List[str]) -> str:
        parsed = [(parse_datetime_to_utc(value), value) for value in values if value]
        parsed = [item for item in parsed if item[0] is not None]
        if not parsed:
            return values[-1] if values else ""
        return max(parsed, key=lambda item: item[0] or "")[1]

    @staticmethod
    def _sort_key(article: NewsArticle) -> Tuple[str, str]:
        return (article.published_at or "", article.article_id or article.title)


def _dedupe(values: List[str]) -> List[str]:
    out: List[str] = []
    seen: set[str] = set()
    for value in values:
        text = str(value or "").strip()
        if not text:
            continue
        key = text.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(text)
    return out


_EVENT_ACTION_WORDS = {
    "acquire",
    "acquires",
    "acquisition",
    "announce",
    "announces",
    "announced",
    "ban",
    "blocks",
    "buy",
    "fund",
    "funding",
    "launch",
    "launches",
    "launched",
    "lawsuit",
    "partner",
    "partnership",
    "release",
    "releases",
    "released",
    "rollout",
    "ships",
    "unveil",
    "unveils",
    "update",
    "监管",
    "发布",
    "推出",
    "收购",
    "投资",
    "合作",
    "起诉",
}


def _event_action_tokens(text: str) -> List[str]:
    tokens = mixed_tokens(text)
    out = [token for token in tokens if token in _EVENT_ACTION_WORDS]
    raw = str(text or "")
    for word in _EVENT_ACTION_WORDS:
        if re.search(r"[\u4e00-\u9fff]", word) and word in raw:
            out.append(word)
    return _dedupe(out)
