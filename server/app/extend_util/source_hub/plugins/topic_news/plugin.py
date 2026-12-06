from __future__ import annotations

from typing import Any, Dict

from server.app.extend_util.source_hub.models import PluginActionResult, PluginManifest
from server.app.extend_util.source_hub.plugin_base import SourceHubPlugin


class TopicNewsPlugin(SourceHubPlugin):
    """
    Adapter that exposes the existing topic_news package as a Source Hub channel.

    Operational APIs remain on `/api/topic-news/*`. This plugin mainly provides
    discovery metadata, host actions, and future unified-item mapping.
    """

    def __init__(self) -> None:
        self.manifest = PluginManifest(
            plugin_id="topic_news",
            name="专题新闻",
            version="1.0.0",
            description="基于关注目标组与信源包的新闻聚合、日报与知识库入库（内置通道）。",
            kind="source_channel",
            icon="news",
            tags=["news", "builtin", "kb"],
            capabilities=["collect", "profiles", "reports", "search", "export_kb"],
            permissions=["net", "kb:write"],
            builtin=True,
            entry="plugin:TopicNewsPlugin",
        )
        self._store = None
        self._run_service = None

    def on_load(self) -> None:
        # Lazy imports keep host startup light.
        return

    def action_health(self, payload: Dict[str, Any]) -> PluginActionResult:
        from server.app.extend_util.source_hub.interest_profile import interest_profile_store

        from .profile_store import topic_profile_store

        topic_profile_store.ensure_defaults()
        profiles = topic_profile_store.list_profiles()
        global_profile = interest_profile_store.get_global()
        return PluginActionResult(
            ok=True,
            data={
                "profile_count": len(profiles),
                "global_interest_count": len(global_profile.all_interest_terms()),
                "goal": global_profile.goal,
                "api": "/api/topic-news",
                "ui": "builtin:topic_news",
                "recommend_api": "/api/topic-news/recommend/today",
                "note": "runs merge global interest into TopicProfile queries; ranker personalizes feed",
            },
        )

    def action_recommend_today(self, payload: Dict[str, Any]) -> PluginActionResult:
        from .recommend_service import TopicNewsRecommendService

        result = TopicNewsRecommendService().recommend_today(
            profile_id=str(payload.get("profile_id") or ""),
            report_date=str(payload.get("date") or payload.get("report_date") or ""),
            limit=int(payload.get("limit") or 20),
            all_profiles=bool(payload.get("all_profiles", not payload.get("profile_id"))),
        )
        return PluginActionResult(ok=True, data=result, items=list(result.get("items") or []))

    def action_list_profiles(self, payload: Dict[str, Any]) -> PluginActionResult:
        from .profile_store import topic_profile_store

        topic_profile_store.ensure_defaults()
        profiles = [item.to_dict() for item in topic_profile_store.list_profiles()]
        return PluginActionResult(ok=True, data={"profiles": profiles})

    def action_save_to_library(self, payload: Dict[str, Any]) -> PluginActionResult:
        """Save a news article / report snippet into the unified materials library."""
        from server.app.extend_util.source_hub.materials import materials_service

        item = payload.get("item") if isinstance(payload.get("item"), dict) else payload
        if not isinstance(item, dict):
            return PluginActionResult(ok=False, error="item is required")
        body = dict(item)
        body["channel"] = "topic_news"
        body.setdefault("media_type", str(payload.get("media_type") or body.get("media_type") or "article"))
        body.setdefault("source", body.get("source") or "topic_news")
        if not body.get("item_id"):
            seed = body.get("article_id") or body.get("url") or body.get("title") or ""
            body["item_id"] = f"topic_news:{seed}"
        try:
            saved = materials_service.save_item(
                body,
                status=str(payload.get("status") or "saved") or None,
                action=str(payload.get("action") or ""),
                note=str(payload.get("note") or ""),
            )
        except Exception as exc:
            return PluginActionResult(ok=False, error=str(exc))
        return PluginActionResult(ok=True, data={"item": saved}, items=[saved])

    def action_collect(self, payload: Dict[str, Any]) -> PluginActionResult:
        """
        Optional host-level collect entry. Prefer the existing topic-news run API
        for full job lifecycle; this action is a thin sync helper for automation.
        """
        from .job_runner import apply_profile_run_overrides, connector_configs_from_payload
        from .profile_store import topic_profile_store
        from .run_service import TopicNewsRunService

        profile_id = str(payload.get("profile_id") or "").strip()
        if not profile_id:
            return PluginActionResult(ok=False, error="profile_id is required")
        profile = topic_profile_store.get_profile(profile_id)
        if profile is None:
            return PluginActionResult(ok=False, error=f"profile not found: {profile_id}")

        apply_profile_run_overrides(profile, payload)
        service = TopicNewsRunService()
        summary = service.run_profile(
            profile,
            window_start_at=str(payload.get("window_start_at") or ""),
            window_end_at=str(payload.get("window_end_at") or ""),
            fetched_at=str(payload.get("fetched_at") or ""),
            export_kb_bundle=payload.get("export_kb_bundle"),
            connector_configs=connector_configs_from_payload(payload),
        )
        data = summary.to_dict() if hasattr(summary, "to_dict") else dict(summary or {})
        return PluginActionResult(ok=True, data=data)
