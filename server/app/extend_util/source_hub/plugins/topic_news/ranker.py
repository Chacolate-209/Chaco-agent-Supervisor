from __future__ import annotations

"""
Rule-based personalization ranker for topic_news clusters / articles.

Signals (weighted): goal/interest match, entity affinity, freshness,
source quality (importance), mild diversity penalty.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence

from .intent_merge import intent_terms_for_ranking
from .models import NewsArticle, NewsEventCluster, TopicProfile
from .text_utils import mixed_tokens, overlap_ratio, parse_datetime_to_utc


@dataclass
class RankedItem:
    kind: str  # cluster | article
    score: float
    reasons: List[str] = field(default_factory=list)
    payload: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "kind": self.kind,
            "score": self.score,
            "reasons": list(self.reasons),
            **dict(self.payload),
        }


class TopicNewsRanker:
    def __init__(self, profile: TopicProfile, *, intent: Dict[str, Any] | None = None) -> None:
        self.profile = profile
        self.intent = intent or intent_terms_for_ranking(profile)
        self._goal = str(self.intent.get("goal") or "").strip()
        self._interests = list(self.intent.get("interests") or [])
        self._weights = dict(self.intent.get("interest_weights") or {})
        self._keywords = list(self.intent.get("keywords") or [])
        self._topics = list(self.intent.get("topics") or [])
        self._entities = [e.lower() for e in (self.intent.get("entities") or []) if e]
        self._queries = list(self.intent.get("queries") or [])
        self._excluded = {str(x).lower() for x in (self.intent.get("excluded") or []) if x}
        self._match_terms = self._build_match_terms()

    def rank_clusters(
        self,
        clusters: Sequence[NewsEventCluster],
        articles: Sequence[NewsArticle] | None = None,
    ) -> List[NewsEventCluster]:
        article_map = {a.article_id: a for a in (articles or []) if a.article_id}
        seen_entity_keys: set[str] = set()
        ranked: List[tuple[float, NewsEventCluster]] = []
        for cluster in clusters:
            text = self._cluster_text(cluster, article_map)
            score, reasons = self._score_text(
                text,
                entity_names=self._cluster_entity_names(cluster),
                importance=float(cluster.importance_score or 0.0),
                confidence=float(cluster.confidence_score or 0.0),
                source_count=int(cluster.source_count or 0),
                published_at=cluster.last_published_at or cluster.first_published_at,
                article_count=len(cluster.article_ids or []),
            )
            # Diversity: soft penalty if primary entity already highly ranked.
            primary_ents = [e.lower() for e in self._cluster_entity_names(cluster)[:2]]
            diversity_hit = any(e in seen_entity_keys for e in primary_ents if e)
            if diversity_hit:
                score = max(0.0, score - 0.06)
                reasons.append("多样性降权: 同类实体已靠前")
            for e in primary_ents:
                if e:
                    seen_entity_keys.add(e)

            cluster.personalization_score = round(score, 4)
            cluster.reasons = reasons[:6]
            ranked.append((score, cluster))

        ranked.sort(
            key=lambda item: (
                -item[0],
                -float(item[1].importance_score or 0.0),
                item[1].first_published_at or "",
            )
        )
        return [item[1] for item in ranked]

    def rank_articles(self, articles: Sequence[NewsArticle]) -> List[NewsArticle]:
        ranked: List[tuple[float, NewsArticle]] = []
        for article in articles:
            text = " ".join(
                [
                    article.title or "",
                    article.snippet or "",
                    article.content_excerpt or "",
                    " ".join(article.topic_tags or []),
                ]
            )
            ents = []
            for m in article.entity_mentions or []:
                if isinstance(m, dict):
                    name = str(m.get("canonical_name") or m.get("entity_name") or "").strip()
                    if name:
                        ents.append(name)
            score, reasons = self._score_text(
                text,
                entity_names=ents,
                importance=0.0,
                confidence=float(article.confidence or 0.0),
                source_count=1,
                published_at=article.published_at,
                article_count=1,
                source_tier=int(article.source_tier or 3),
            )
            article.personalization_score = round(score, 4)
            article.reasons = reasons[:6]
            ranked.append((score, article))
        ranked.sort(key=lambda item: (-item[0], item[1].published_at or ""))
        return [item[1] for item in ranked]

    def build_feed_items(
        self,
        clusters: Sequence[NewsEventCluster],
        *,
        articles: Sequence[NewsArticle] | None = None,
        limit: int = 20,
        profile_id: str = "",
        report_date: str = "",
    ) -> List[Dict[str, Any]]:
        article_map = {a.article_id: a for a in (articles or []) if getattr(a, "article_id", None)}
        ordered = self.rank_clusters(list(clusters), articles)
        out: List[Dict[str, Any]] = []
        for cluster in ordered[: max(1, int(limit))]:
            sample_articles: List[Dict[str, Any]] = []
            for aid in list(cluster.article_ids or [])[:8]:
                art = article_map.get(aid)
                if art is None:
                    continue
                sample_articles.append(
                    {
                        "article_id": art.article_id,
                        "title": art.title,
                        "url": art.url or art.resolved_url or "",
                        "source": art.source,
                        "published_at": art.published_at,
                        "snippet": (art.snippet or art.content_excerpt or "")[:320],
                        "raw_collector": art.raw_collector,
                    }
                )
            sources = list(cluster.sources or [])
            if not sources:
                sources = [str(a.get("source") or "") for a in sample_articles if a.get("source")]
            out.append(
                {
                    "kind": "cluster",
                    "cluster_id": cluster.cluster_id,
                    "profile_id": profile_id or cluster.profile_id,
                    "date": report_date,
                    "title": cluster.primary_title,
                    "personalization_score": float(cluster.personalization_score or 0.0),
                    "importance_score": float(cluster.importance_score or 0.0),
                    "confidence_score": float(cluster.confidence_score or 0.0),
                    "source_count": int(cluster.source_count or len(sources) or 0),
                    "article_count": len(cluster.article_ids or []),
                    "sources": sources[:10],
                    "entities": self._cluster_entity_names(cluster)[:10],
                    "reasons": list(cluster.reasons or []),
                    "first_published_at": cluster.first_published_at,
                    "last_published_at": cluster.last_published_at,
                    "article_ids": list(cluster.article_ids or [])[:12],
                    "topic_tags": list(cluster.topic_tags or [])[:8],
                    "lifecycle_phase": cluster.lifecycle_phase,
                    "articles": sample_articles,
                    "summary": (sample_articles[0].get("snippet") if sample_articles else "") or "",
                }
            )
        return out

    def _build_match_terms(self) -> List[tuple[str, float, str]]:
        """(term, weight, label)"""
        terms: List[tuple[str, float, str]] = []
        if self._goal:
            terms.append((self._goal, 1.15, "goal"))
        for interest in self._interests:
            w = float(self._weights.get(interest, 0.55))
            terms.append((interest, 0.45 + min(0.55, w), "interest"))
        for kw in self._keywords:
            terms.append((kw, 0.85, "keyword"))
        for topic in self._topics:
            terms.append((topic, 0.9, "topic"))
        for q in self._queries[:8]:
            terms.append((q, 0.75, "query"))
        for ent in self.intent.get("entities") or []:
            terms.append((str(ent), 1.0, "entity"))
        # Dedupe by lower term keeping max weight.
        best: Dict[str, tuple[str, float, str]] = {}
        for term, weight, label in terms:
            text = str(term or "").strip()
            if not text or len(text) < 2:
                continue
            if text.lower() in self._excluded:
                continue
            key = text.lower()
            prev = best.get(key)
            if prev is None or weight > prev[1]:
                best[key] = (text, weight, label)
        return list(best.values())

    def _score_text(
        self,
        text: str,
        *,
        entity_names: Sequence[str],
        importance: float,
        confidence: float,
        source_count: int,
        published_at: str,
        article_count: int,
        source_tier: int = 3,
    ) -> tuple[float, List[str]]:
        body = str(text or "")
        body_l = body.lower()
        tokens = mixed_tokens(body)
        reasons: List[str] = []
        goal_score = 0.0
        interest_score = 0.0
        keyword_score = 0.0
        entity_score = 0.0

        for term, weight, label in self._match_terms:
            term_l = term.lower()
            hit = term_l in body_l
            if not hit and len(term) >= 4:
                hit = overlap_ratio(mixed_tokens(term), tokens) >= 0.45
            if not hit:
                continue
            if label == "goal":
                goal_score = max(goal_score, weight)
                reasons.append(f"匹配目标: {term[:48]}")
            elif label == "interest":
                interest_score = max(interest_score, weight)
                reasons.append(f"兴趣: {term[:40]}")
            elif label == "entity":
                entity_score = max(entity_score, weight)
                reasons.append(f"实体: {term[:40]}")
            else:
                keyword_score = max(keyword_score, weight * 0.9)
                if label == "topic":
                    reasons.append(f"主题: {term[:40]}")
                elif label == "keyword":
                    reasons.append(f"关键词: {term[:40]}")

        # Entity list from cluster metadata.
        for name in entity_names:
            key = str(name or "").strip().lower()
            if key and key in self._entities:
                entity_score = max(entity_score, 1.0)
                if not any(name in r for r in reasons):
                    reasons.append(f"实体: {name[:40]}")

        # Exclude soft penalty
        for bad in self._excluded:
            if bad and len(bad) >= 3 and bad in body_l:
                goal_score *= 0.7
                interest_score *= 0.7
                reasons.append(f"含排除主题: {bad[:24]}")
                break

        freshness = self._freshness_score(published_at)
        quality = min(1.0, float(importance or 0.0) / 100.0)
        multi_source = min(1.0, max(0, source_count - 1) * 0.25 + (0.15 if article_count >= 2 else 0.0))
        conf = min(1.0, max(0.0, float(confidence or 0.0)))
        tier_bonus = {1: 0.12, 2: 0.08, 3: 0.04}.get(max(1, min(5, int(source_tier or 3))), 0.03)

        score = (
            goal_score * 0.28
            + interest_score * 0.18
            + keyword_score * 0.14
            + entity_score * 0.16
            + freshness * 0.10
            + quality * 0.08
            + multi_source * 0.04
            + conf * 0.02
            + tier_bonus * 0.0  # reserved; fold into quality via tier when no importance
        )
        if importance <= 0:
            score += tier_bonus

        if source_count >= 2:
            reasons.append(f"{source_count} 源互证")
        if freshness >= 0.75:
            reasons.append("时效性好")
        if not reasons:
            reasons.append("综合排序")

        # Normalize-ish into 0..1
        score = max(0.0, min(1.0, score))
        # Dedupe reasons preserving order
        uniq_reasons: List[str] = []
        seen_r: set[str] = set()
        for r in reasons:
            if r in seen_r:
                continue
            seen_r.add(r)
            uniq_reasons.append(r)
        return score, uniq_reasons

    @staticmethod
    def _freshness_score(published_at: str) -> float:
        dt = parse_datetime_to_utc(published_at)
        if dt is None:
            return 0.35
        now = datetime.now(timezone.utc)
        hours = max(0.0, (now - dt).total_seconds() / 3600.0)
        if hours <= 6:
            return 1.0
        if hours <= 24:
            return 0.85
        if hours <= 48:
            return 0.65
        if hours <= 72:
            return 0.45
        if hours <= 168:
            return 0.25
        return 0.1

    @staticmethod
    def _cluster_entity_names(cluster: NewsEventCluster) -> List[str]:
        names: List[str] = []
        for item in cluster.entity_mentions or []:
            if isinstance(item, dict):
                name = str(item.get("canonical_name") or item.get("entity_name") or "").strip()
                if name:
                    names.append(name)
            else:
                text = str(item or "").strip()
                if text:
                    names.append(text)
        return names

    @staticmethod
    def _cluster_text(cluster: NewsEventCluster, article_map: Dict[str, NewsArticle]) -> str:
        parts = [cluster.primary_title or "", " ".join(cluster.topic_tags or [])]
        for aid in (cluster.article_ids or [])[:5]:
            art = article_map.get(aid)
            if art is None:
                continue
            parts.append(art.title or "")
            parts.append(art.snippet or "")
        for ent in TopicNewsRanker._cluster_entity_names(cluster):
            parts.append(ent)
        return " ".join(parts)


def personalize_run_outputs(
    profile: TopicProfile,
    clusters: List[NewsEventCluster],
    articles: List[NewsArticle],
) -> tuple[List[NewsEventCluster], List[NewsArticle], Dict[str, Any]]:
    ranker = TopicNewsRanker(profile)
    ranked_clusters = ranker.rank_clusters(clusters, articles)
    ranked_articles = ranker.rank_articles(articles)
    meta = {
        "goal": ranker._goal,
        "interest_count": len(ranker._interests),
        "match_term_count": len(ranker._match_terms),
        "top_score": float(ranked_clusters[0].personalization_score) if ranked_clusters else 0.0,
    }
    return ranked_clusters, ranked_articles, meta
