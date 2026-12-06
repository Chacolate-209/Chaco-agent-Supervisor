from __future__ import annotations

from typing import Any, Dict, List

from server.app.extend_util.source_hub.models import PluginActionResult, PluginManifest
from server.app.extend_util.source_hub.plugin_base import SourceHubPlugin

from . import auth_session, service


class BilibiliPlugin(SourceHubPlugin):
    def __init__(self) -> None:
        self.manifest = PluginManifest(
            plugin_id="bilibili",
            name="B站视频",
            version="0.1.0",
            description="画像推荐、收藏导入、仓库与笔记整理",
            kind="source_channel",
            icon="bilibili",
            tags=["bilibili", "video", "notes", "builtin"],
            capabilities=[
                "collect",
                "search",
                "recommend",
                "auth",
                "favorites",
                "repo_library",
                "transcribe",
                "notes",
                "study",
                "qa",
                "video_outline",
                "learning_records",
            ],
            builtin=True,
            entry="plugin:BilibiliPlugin",
        )

    def action_health(self, payload: Dict[str, Any]) -> PluginActionResult:
        try:
            auth = auth_session.auth_status()
            lib = service.list_library(limit=5)
            return PluginActionResult(
                ok=True,
                data={
                    "logged_in": auth.get("logged_in"),
                    "library_count": lib.get("count"),
                    "auth_page": "/source-hub/bilibili/auth",
                },
            )
        except Exception as exc:
            return PluginActionResult(ok=False, error=str(exc))

    def action_resolve_profile(self, payload: Dict[str, Any]) -> PluginActionResult:
        return PluginActionResult(ok=True, data=service.resolve_profile())

    def action_recommend(self, payload: Dict[str, Any]) -> PluginActionResult:
        try:
            data = service.recommend(top_k=int(payload.get("top_k") or 15))
            return PluginActionResult(ok=True, items=data.get("items") or [], data=data)
        except Exception as exc:
            return PluginActionResult(ok=False, error=str(exc))

    def action_search(self, payload: Dict[str, Any]) -> PluginActionResult:
        try:
            data = service.search(str(payload.get("query") or payload.get("q") or ""))
            return PluginActionResult(ok=True, items=data.get("items") or [], data=data)
        except Exception as exc:
            return PluginActionResult(ok=False, error=str(exc))

    def action_collect(self, payload: Dict[str, Any]) -> PluginActionResult:
        # default collect = recommend
        return self.action_recommend(payload)

    # ---- auth ----
    def action_auth_status(self, payload: Dict[str, Any]) -> PluginActionResult:
        return PluginActionResult(ok=True, data=auth_session.auth_status())

    def action_auth_qr_start(self, payload: Dict[str, Any]) -> PluginActionResult:
        try:
            return PluginActionResult(ok=True, data=auth_session.start_qr_login())
        except Exception as exc:
            return PluginActionResult(ok=False, error=str(exc))

    def action_auth_qr_poll(self, payload: Dict[str, Any]) -> PluginActionResult:
        return PluginActionResult(ok=True, data=auth_session.get_state())

    def action_auth_set_cookie(self, payload: Dict[str, Any]) -> PluginActionResult:
        try:
            data = auth_session.set_cookie(str(payload.get("cookie") or ""))
            return PluginActionResult(ok=True, data=data)
        except Exception as exc:
            return PluginActionResult(ok=False, error=str(exc))

    def action_auth_logout(self, payload: Dict[str, Any]) -> PluginActionResult:
        return PluginActionResult(ok=True, data=auth_session.logout())

    # ---- sync ----
    def action_list_history(self, payload: Dict[str, Any]) -> PluginActionResult:
        data = service.list_history(max_pages=int(payload.get("max_pages") or 2))
        return PluginActionResult(ok=bool(data.get("ok", True)), items=data.get("items") or [], data=data, error=data.get("error") or "")

    def action_list_favorite_folders(self, payload: Dict[str, Any]) -> PluginActionResult:
        data = service.list_favorite_folders()
        return PluginActionResult(ok=bool(data.get("ok", True)), data=data, error=data.get("error") or "")

    def action_list_favorite_videos(self, payload: Dict[str, Any]) -> PluginActionResult:
        media_id = int(payload.get("media_id") or payload.get("folder_id") or 0)
        data = service.list_favorite_videos(media_id, max_pages=int(payload.get("max_pages") or 3))
        return PluginActionResult(ok=bool(data.get("ok", True)), items=data.get("items") or [], data=data, error=data.get("error") or "")

    def action_save_videos(self, payload: Dict[str, Any]) -> PluginActionResult:
        items = payload.get("items") if isinstance(payload.get("items"), list) else []
        try:
            data = service.save_videos(
                items,
                status=str(payload.get("status") or "saved"),
                action=str(payload.get("action") or ""),
            )
            return PluginActionResult(ok=True, items=data.get("items") or [], data=data)
        except Exception as exc:
            return PluginActionResult(ok=False, error=str(exc))

    # ---- library ----
    def action_list_library(self, payload: Dict[str, Any]) -> PluginActionResult:
        data = service.list_library(
            status=str(payload.get("status") or ""),
            q=str(payload.get("q") or ""),
            tag=str(payload.get("tag") or ""),
            limit=int(payload.get("limit") or 100),
        )
        return PluginActionResult(ok=True, items=data.get("items") or [], data=data)

    def action_update_tags(self, payload: Dict[str, Any]) -> PluginActionResult:
        item_id = str(payload.get("item_id") or "")
        tags = payload.get("tags") if isinstance(payload.get("tags"), list) else []
        try:
            data = service.update_item_tags(item_id, tags)
            return PluginActionResult(ok=True, data=data, items=[data.get("item")] if data.get("item") else [])
        except Exception as exc:
            return PluginActionResult(ok=False, error=str(exc))

    def action_remove_item(self, payload: Dict[str, Any]) -> PluginActionResult:
        from server.app.extend_util.source_hub.materials import materials_service

        item_id = str(payload.get("item_id") or "")
        ok = materials_service.delete_item(item_id)
        return PluginActionResult(ok=ok, data={"removed": ok, "item_id": item_id})

    # ---- media / notes ----
    def action_transcribe(self, payload: Dict[str, Any]) -> PluginActionResult:
        bvid = str(payload.get("bvid") or "").strip()
        if not bvid:
            return PluginActionResult(ok=False, error="bvid is required")
        try:
            data = service.transcribe_bvid(bvid)
            return PluginActionResult(ok=True, data=data)
        except Exception as exc:
            return PluginActionResult(ok=False, error=str(exc))

    def action_batch_transcribe(self, payload: Dict[str, Any]) -> PluginActionResult:
        bvids = payload.get("bvids") if isinstance(payload.get("bvids"), list) else []
        data = service.batch_transcribe(bvids)
        return PluginActionResult(ok=True, data=data)

    def action_generate_note(self, payload: Dict[str, Any]) -> PluginActionResult:
        bvid = str(payload.get("bvid") or "").strip()
        if not bvid:
            return PluginActionResult(ok=False, error="bvid is required")
        try:
            data = service.generate_note(bvid, style=str(payload.get("style") or "structured"))
            return PluginActionResult(ok=True, data=data)
        except Exception as exc:
            return PluginActionResult(ok=False, error=str(exc))

    def action_batch_notes(self, payload: Dict[str, Any]) -> PluginActionResult:
        bvids = payload.get("bvids") if isinstance(payload.get("bvids"), list) else []
        data = service.batch_notes(bvids, style=str(payload.get("style") or "structured"))
        return PluginActionResult(ok=True, data=data)

    def action_read_note(self, payload: Dict[str, Any]) -> PluginActionResult:
        bvid = str(payload.get("bvid") or "").strip()
        return PluginActionResult(ok=True, data=service.read_note(bvid))

    def action_get_study(self, payload: Dict[str, Any]) -> PluginActionResult:
        bvid = str(payload.get("bvid") or "").strip()
        if not bvid:
            return PluginActionResult(ok=False, error="bvid is required")
        try:
            return PluginActionResult(ok=True, data=service.read_video_study(bvid))
        except Exception as exc:
            return PluginActionResult(ok=False, error=str(exc))

    def action_generate_outline(self, payload: Dict[str, Any]) -> PluginActionResult:
        bvid = str(payload.get("bvid") or "").strip()
        if not bvid:
            return PluginActionResult(ok=False, error="bvid is required")
        try:
            return PluginActionResult(ok=True, data=service.generate_outline(bvid))
        except Exception as exc:
            return PluginActionResult(ok=False, error=str(exc))

    def action_save_learning_feedback(self, payload: Dict[str, Any]) -> PluginActionResult:
        bvid = str(payload.get("bvid") or "").strip()
        content = str(payload.get("content") or "").strip()
        refs = payload.get("source_refs") if isinstance(payload.get("source_refs"), list) else []
        if not bvid or not content:
            return PluginActionResult(ok=False, error="bvid and content are required")
        try:
            return PluginActionResult(
                ok=True,
                data=service.save_learning_feedback(
                    bvid,
                    content,
                    source_refs=refs,
                    kind=str(payload.get("kind") or "reflection"),
                ),
            )
        except Exception as exc:
            return PluginActionResult(ok=False, error=str(exc))

    def action_generate_review_note(self, payload: Dict[str, Any]) -> PluginActionResult:
        bvid = str(payload.get("bvid") or "").strip()
        if not bvid:
            return PluginActionResult(ok=False, error="bvid is required")
        try:
            return PluginActionResult(ok=True, data=service.generate_review_note(bvid))
        except Exception as exc:
            return PluginActionResult(ok=False, error=str(exc))

    def action_ask_video(self, payload: Dict[str, Any]) -> PluginActionResult:
        bvid = str(payload.get("bvid") or "").strip()
        question = str(payload.get("question") or "").strip()
        if not bvid or not question:
            return PluginActionResult(ok=False, error="bvid and question are required")
        try:
            return PluginActionResult(ok=True, data=service.ask_video(bvid, question))
        except Exception as exc:
            return PluginActionResult(ok=False, error=str(exc))
