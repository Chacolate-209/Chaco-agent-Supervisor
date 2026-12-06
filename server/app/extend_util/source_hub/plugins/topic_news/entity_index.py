from __future__ import annotations

from typing import Dict, Iterable, List, Tuple

from .models import EntityDayRecord, NewsArticle, NewsEventCluster
from .text_utils import date_key, parse_datetime_to_utc


def build_entity_day_index(
    profile_id: str,
    articles: Iterable[NewsArticle],
    clusters: Iterable[NewsEventCluster] = (),
) -> List[EntityDayRecord]:
    article_list = list(articles or [])
    cluster_list = list(clusters or [])
    cluster_ids_by_article: Dict[str, List[str]] = {}
    for cluster in cluster_list:
        for article_id in cluster.article_ids:
            cluster_ids_by_article.setdefault(article_id, []).append(cluster.cluster_id)

    records: Dict[Tuple[str, str], EntityDayRecord] = {}
    sources_by_key: Dict[Tuple[str, str], set[str]] = {}
    confidence_by_key: Dict[Tuple[str, str], List[float]] = {}

    for article in article_list:
        day = date_key(article.published_at)
        if not day:
            continue
        for mention in article.entity_mentions or []:
            name = str(mention.get("canonical_name") or mention.get("entity_name") or "").strip()
            if not name:
                continue
            key = (name.lower(), day)
            record = records.get(key)
            if record is None:
                record = EntityDayRecord(
                    profile_id=profile_id,
                    entity_name=name,
                    entity_type=str(mention.get("entity_type") or "unknown"),
                    date=day,
                )
                records[key] = record
                sources_by_key[key] = set()
                confidence_by_key[key] = []

            if article.article_id and article.article_id not in record.article_ids:
                record.article_ids.append(article.article_id)
            for cluster_id in cluster_ids_by_article.get(article.article_id, []):
                if cluster_id not in record.cluster_ids:
                    record.cluster_ids.append(cluster_id)
            record.mention_count += int(mention.get("mention_count") or 1)
            if article.source:
                sources_by_key[key].add(article.source)
            confidence_by_key[key].append(float(mention.get("confidence") or 0.0))
            record.first_seen_at = _min_time(record.first_seen_at, article.published_at)
            record.last_seen_at = _max_time(record.last_seen_at, article.published_at)

    for key, record in records.items():
        record.source_count = len(sources_by_key.get(key) or set())
        scores = [score for score in confidence_by_key.get(key, []) if score > 0]
        record.confidence_score = round(sum(scores) / len(scores), 3) if scores else 0.0
        record.article_ids.sort()
        record.cluster_ids.sort()

    return sorted(records.values(), key=lambda item: (item.date, item.entity_name.lower()))


def _min_time(left: str, right: str) -> str:
    if not left:
        return right or ""
    if not right:
        return left
    left_dt = parse_datetime_to_utc(left)
    right_dt = parse_datetime_to_utc(right)
    if left_dt is None or right_dt is None:
        return min(left, right)
    return left if left_dt <= right_dt else right


def _max_time(left: str, right: str) -> str:
    if not left:
        return right or ""
    if not right:
        return left
    left_dt = parse_datetime_to_utc(left)
    right_dt = parse_datetime_to_utc(right)
    if left_dt is None or right_dt is None:
        return max(left, right)
    return left if left_dt >= right_dt else right
