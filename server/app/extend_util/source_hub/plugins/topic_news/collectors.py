from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List

from .connectors import (
    BraveNewsConnector,
    ConnectorResult,
    GDELTDocConnector,
    GoogleNewsRSSConnector,
    NewsAPIConnector,
    NewsConnector,
    RSSConnector,
    SiteScopedSearchConnector,
)
from .models import TopicProfile
from .normalizer import ArticleNormalizer
from .region_balance import balance_region_items, region_policy_from_source_policy, tag_item_region
from .source_packs import resolve_source_policy


@dataclass
class CollectionRunResult:
    items: List[Dict[str, Any]] = field(default_factory=list)
    connector_results: List[ConnectorResult] = field(default_factory=list)
    region_stats: Dict[str, Any] = field(default_factory=dict)

    def warnings(self) -> List[str]:
        out: List[str] = []
        for result in self.connector_results:
            out.extend([f"{result.connector}: {warning}" for warning in result.warnings])
        return out

    def to_dict(self) -> Dict[str, Any]:
        return {
            "items": list(self.items),
            "connector_results": [item.to_dict() for item in self.connector_results],
            "warnings": self.warnings(),
            "region_stats": dict(self.region_stats),
        }


class TopicNewsCollector:
    def __init__(self, connectors: Dict[str, NewsConnector] | None = None) -> None:
        self.connectors = connectors or {
            "rss": RSSConnector(),
            "rsshub": RSSConnector(),
            "google_news_rss": GoogleNewsRSSConnector(),
            "gdelt": GDELTDocConnector(),
            "newsapi": NewsAPIConnector(),
            "brave": BraveNewsConnector(),
            "searxng_fallback": SiteScopedSearchConnector(),
        }

    def collect(
        self,
        profile: TopicProfile,
        *,
        window_start_at: str = "",
        window_end_at: str = "",
        limit: int | None = None,
        connector_configs: Dict[str, Dict[str, Any]] | None = None,
        progress_callback: Callable[[str, str], None] | None = None,
    ) -> CollectionRunResult:
        directions = profile.enabled_watch_directions()
        if not directions:
            return CollectionRunResult()
        # RSS feeds are profile-wide evidence, not a query lane.  Fetching
        # them once per direction repeats the same network work N times and
        # makes a manual refresh unnecessarily slow.  Discovery connectors
        # (Google/GDELT/etc.) remain independently scoped to each direction.
        policy = dict(profile.connector_policy or {})
        if not policy:
            policy = {"rss": True, "google_news_rss": True, "gdelt": True, "searxng_fallback": True}
        shared_names = {name for name in ("rss", "rsshub") if policy.get(name)}
        direction_policy = dict(policy)
        for name in shared_names:
            direction_policy[name] = False

        cap = max(1, int(limit or profile.max_items or 80))
        per_direction_limit = max(8, (cap + len(directions) - 1) // len(directions))
        combined = CollectionRunResult()
        for direction in directions:
            lane_profile = profile.for_watch_direction(direction)
            lane_profile.connector_policy = dict(direction_policy)
            result = self._collect_one(
                lane_profile,
                direction=direction,
                window_start_at=window_start_at,
                window_end_at=window_end_at,
                limit=per_direction_limit,
                connector_configs=connector_configs,
                progress_callback=progress_callback,
            )
            combined.items.extend(result.items)
            combined.connector_results.extend(result.connector_results)
        if shared_names:
            shared = self._collect_shared_sources(
                profile,
                directions=directions,
                names=shared_names,
                window_start_at=window_start_at,
                window_end_at=window_end_at,
                limit=cap,
                connector_configs=connector_configs,
                progress_callback=progress_callback,
            )
            combined.items.extend(shared.items)
            combined.connector_results.extend(shared.connector_results)
        combined.items = _fair_direction_cap(combined.items, directions=directions, limit=cap)
        combined.region_stats = {
            "enabled": bool(resolve_source_policy(profile.source_policy)),
            "direction_count": len(directions),
            "total": len(combined.items),
            "per_direction_limit": per_direction_limit,
            "shared_connectors": sorted(shared_names),
        }
        return combined

    def _collect_shared_sources(
        self,
        profile: TopicProfile,
        *,
        directions: List[Dict[str, Any]],
        names: set[str],
        window_start_at: str,
        window_end_at: str,
        limit: int,
        connector_configs: Dict[str, Dict[str, Any]] | None,
        progress_callback: Callable[[str, str], None] | None,
    ) -> CollectionRunResult:
        all_items: List[Dict[str, Any]] = []
        results: List[ConnectorResult] = []
        configs = dict(connector_configs or {})
        for name in ("rss", "rsshub"):
            if name not in names:
                continue
            _notify_progress(progress_callback, "collecting", f"正在采集专题共享源：{name}")
            self._run_connector(
                name,
                True,
                profile,
                window_start_at=window_start_at,
                window_end_at=window_end_at,
                limit=limit,
                connector_configs=configs,
                all_items=all_items,
                results=results,
            )
        routed: List[Dict[str, Any]] = []
        for item in all_items:
            routed_item = _route_shared_item(item, profile=profile, directions=directions)
            if routed_item is not None:
                routed.append(routed_item)
        for result in results:
            result.connector = f"{result.connector}:shared"
        return CollectionRunResult(items=routed, connector_results=results)

    def _collect_one(
        self,
        profile: TopicProfile,
        *,
        direction: Dict[str, Any],
        window_start_at: str = "",
        window_end_at: str = "",
        limit: int | None = None,
        connector_configs: Dict[str, Dict[str, Any]] | None = None,
        progress_callback: Callable[[str, str], None] | None = None,
    ) -> CollectionRunResult:
        connector_configs = dict(connector_configs or {})
        policy = dict(profile.connector_policy or {})
        if not policy:
            policy = {"rss": True, "google_news_rss": True, "gdelt": True, "searxng_fallback": True}

        all_items: List[Dict[str, Any]] = []
        results: List[ConnectorResult] = []
        deferred_fallbacks: List[tuple[str, bool]] = []
        direction_name = str(direction.get("name") or direction.get("direction_id") or "当前方向").strip()
        for name, enabled in policy.items():
            if name in {"searxng_fallback", "site_scoped_search", "browser_fallback"}:
                deferred_fallbacks.append((name, enabled))
                continue
            if enabled:
                _notify_progress(progress_callback, "collecting", f"正在采集「{direction_name}」：{name}")
            self._run_connector(
                name,
                enabled,
                profile,
                window_start_at=window_start_at,
                window_end_at=window_end_at,
                limit=limit,
                connector_configs=connector_configs,
                all_items=all_items,
                results=results,
            )

        primary_has_usable_items = _has_usable_items(
            all_items,
            profile=profile,
            window_start_at=window_start_at,
            window_end_at=window_end_at,
        )
        if not all_items or not primary_has_usable_items:
            for name, enabled in deferred_fallbacks:
                if enabled:
                    _notify_progress(progress_callback, "collecting", f"正在补充采集「{direction_name}」：{name}")
                self._run_connector(
                    name,
                    enabled,
                    profile,
                    window_start_at=window_start_at,
                    window_end_at=window_end_at,
                    limit=limit,
                    connector_configs=connector_configs,
                    all_items=all_items,
                    results=results,
                )
        elif deferred_fallbacks:
            for name, enabled in deferred_fallbacks:
                if enabled:
                    results.append(ConnectorResult(connector=name, ok=True, warnings=["skipped: primary connectors returned items"]))

        # Tag region then soft-balance domestic vs international (~50/50 by default).
        source_policy = resolve_source_policy(profile.source_policy)
        region_cfg = region_policy_from_source_policy(source_policy)
        tagged = [tag_item_region(item) for item in all_items]
        region_stats: Dict[str, Any] = {
            "enabled": region_cfg["enabled"],
            "domestic_ratio": region_cfg["domestic_ratio"],
        }
        final_items = tagged
        if region_cfg["enabled"] and tagged:
            cap = max(1, int(limit or profile.max_items or len(tagged)))
            final_items, balance_stats = balance_region_items(
                tagged,
                domestic_ratio=float(region_cfg["domestic_ratio"]),
                limit=cap,
            )
            region_stats.update(balance_stats)
            region_stats["balanced"] = True
        else:
            region_stats.update(
                {
                    "domestic": sum(1 for x in tagged if x.get("region") == "domestic"),
                    "international": sum(1 for x in tagged if x.get("region") != "domestic"),
                    "total": len(tagged),
                    "balanced": False,
                }
            )

        direction_id = str(direction.get("direction_id") or "").strip()
        direction_name = str(direction.get("name") or direction_id).strip()
        for item in final_items:
            tags = list(item.get("topic_tags") or [])
            for tag in (direction_name,):
                if tag and tag not in tags:
                    tags.append(tag)
            item["topic_tags"] = tags
            item["watch_direction_id"] = direction_id
            item["watch_direction_name"] = direction_name
        for result in results:
            result.connector = f"{result.connector}:{direction_id}" if direction_id else result.connector
        region_stats["direction_id"] = direction_id
        region_stats["direction_name"] = direction_name
        return CollectionRunResult(items=final_items, connector_results=results, region_stats=region_stats)

    def _run_connector(
        self,
        name: str,
        enabled: bool,
        profile: TopicProfile,
        *,
        window_start_at: str,
        window_end_at: str,
        limit: int | None,
        connector_configs: Dict[str, Dict[str, Any]],
        all_items: List[Dict[str, Any]],
        results: List[ConnectorResult],
    ) -> None:
        if not enabled:
            return
        connector = self.connectors.get(name)
        if connector is None:
            results.append(ConnectorResult(connector=name, ok=False, warnings=["connector not registered"]))
            return
        config = dict(connector_configs.get(name) or {})
        if name == "rsshub" and "feed_urls" not in config:
            source_policy = resolve_source_policy(profile.source_policy)
            config["feed_urls"] = list(source_policy.get("rsshub_feed_urls") or [])
        # Over-fetch a bit so region balancing still has room after filtering.
        fetch_limit = limit
        if limit is not None:
            fetch_limit = max(int(limit), min(int(limit) * 2, 120))
        result = connector.collect(
            profile,
            window_start_at=window_start_at,
            window_end_at=window_end_at,
            limit=fetch_limit,
            config=config,
        )
        result.connector = name
        results.append(result)
        for item in result.items:
            enriched = dict(item)
            enriched.setdefault("raw_collector", result.connector)
            all_items.append(tag_item_region(enriched))


def _has_usable_items(
    items: List[Dict[str, Any]],
    *,
    profile: TopicProfile,
    window_start_at: str,
    window_end_at: str,
) -> bool:
    if not items:
        return False
    try:
        result = ArticleNormalizer().normalize(
            items,
            profile,
            window_start_at=window_start_at,
            window_end_at=window_end_at,
        )
        return bool(result.articles)
    except Exception:
        return True


def _route_shared_item(
    item: Dict[str, Any],
    *,
    profile: TopicProfile,
    directions: List[Dict[str, Any]],
) -> Dict[str, Any] | None:
    """Assign profile-wide feed evidence to its strongest configured direction."""
    best_direction: Dict[str, Any] | None = None
    best_score = 0.0
    normalizer = ArticleNormalizer()
    for direction in directions:
        lane = profile.for_watch_direction(direction)
        score = normalizer._topic_relevance(lane, str(item.get("title") or ""), item)
        if score > best_score:
            best_score = score
            best_direction = direction
    if best_direction is None:
        return None
    threshold = max(0.08, float(dict(profile.source_policy or {}).get("min_relevance") or 0.0))
    if best_score < threshold:
        return None
    routed = dict(item)
    direction_id = str(best_direction.get("direction_id") or best_direction.get("id") or "").strip()
    direction_name = str(best_direction.get("name") or direction_id).strip()
    tags = list(routed.get("topic_tags") or [])
    if direction_name and direction_name not in tags:
        tags.append(direction_name)
    routed["topic_tags"] = tags
    routed["watch_direction_id"] = direction_id
    routed["watch_direction_name"] = direction_name
    routed["direction_relevance"] = round(best_score, 3)
    return routed


def _fair_direction_cap(
    items: List[Dict[str, Any]],
    *,
    directions: List[Dict[str, Any]],
    limit: int,
) -> List[Dict[str, Any]]:
    """Round-robin the lanes so a prolific direction cannot starve its peers."""
    queues: Dict[str, List[Dict[str, Any]]] = {
        str(direction.get("direction_id") or direction.get("id") or "").strip(): [] for direction in directions
    }
    leftovers: List[Dict[str, Any]] = []
    for item in items:
        key = str(item.get("watch_direction_id") or "").strip()
        if key in queues:
            queues[key].append(item)
        else:
            leftovers.append(item)
    out: List[Dict[str, Any]] = []
    while len(out) < limit:
        progressed = False
        for direction in directions:
            key = str(direction.get("direction_id") or direction.get("id") or "").strip()
            if queues.get(key):
                out.append(queues[key].pop(0))
                progressed = True
                if len(out) >= limit:
                    break
        if not progressed:
            break
    if len(out) < limit:
        out.extend(leftovers[: limit - len(out)])
    return out[:limit]


def _notify_progress(callback: Callable[[str, str], None] | None, phase: str, message: str) -> None:
    if callback is None:
        return
    try:
        callback(phase, message)
    except Exception:
        pass
