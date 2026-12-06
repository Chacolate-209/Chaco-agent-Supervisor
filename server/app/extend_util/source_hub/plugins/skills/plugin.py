from __future__ import annotations

from typing import Any, Dict

from server.app.extend_util.source_hub.models import PluginActionResult, PluginManifest
from server.app.extend_util.source_hub.plugin_base import SourceHubPlugin

from . import service


class SkillsPlugin(SourceHubPlugin):
    """
    Agent Skills discovery channel.
    Hot/new feeds + keyword/scenario search. No interest-profile matching.
    """

    def __init__(self) -> None:
        self.manifest = PluginManifest(
            plugin_id="skills",
            name="Skills 发现",
            version="0.1.0",
            description="发现热门与场景相关的 Agent Skills（SKILL.md），不依赖全局画像",
            kind="source_channel",
            icon="skills",
            tags=["skills", "agent", "marketplace", "builtin"],
            capabilities=["collect", "search", "trending", "dialogue", "repo_library"],
            permissions=["net:skills.sh", "net:skillsmp.com", "net:api.github.com"],
            builtin=True,
            entry="plugin:SkillsPlugin",
        )

    def action_health(self, payload: Dict[str, Any]) -> PluginActionResult:
        return PluginActionResult(ok=True, data=service.health())

    def action_collect(self, payload: Dict[str, Any]) -> PluginActionResult:
        # default collect = trending
        return self.action_list_trending(payload)

    def action_list_trending(self, payload: Dict[str, Any]) -> PluginActionResult:
        try:
            data = service.list_trending(limit=int(payload.get("limit") or 24))
            return PluginActionResult(
                ok=bool(data.get("ok")),
                items=list(data.get("items") or []),
                data=data,
                error="; ".join(data.get("errors") or []) if not data.get("items") else "",
            )
        except Exception as exc:
            return PluginActionResult(ok=False, error=str(exc))

    def action_list_new(self, payload: Dict[str, Any]) -> PluginActionResult:
        try:
            data = service.list_new(limit=int(payload.get("limit") or 24))
            return PluginActionResult(
                ok=bool(data.get("ok")),
                items=list(data.get("items") or []),
                data=data,
                error="; ".join(data.get("errors") or []) if not data.get("items") else "",
            )
        except Exception as exc:
            return PluginActionResult(ok=False, error=str(exc))

    def action_search(self, payload: Dict[str, Any]) -> PluginActionResult:
        try:
            queries = payload.get("queries") if isinstance(payload.get("queries"), list) else None
            data = service.search(
                str(payload.get("query") or payload.get("q") or ""),
                queries=queries,
                limit=int(payload.get("limit") or 24),
            )
            return PluginActionResult(
                ok=bool(data.get("ok")),
                items=list(data.get("items") or []),
                data=data,
                error="; ".join(data.get("errors") or []) if not data.get("items") else "",
            )
        except Exception as exc:
            return PluginActionResult(ok=False, error=str(exc))

    def action_dialogue_start(self, payload: Dict[str, Any]) -> PluginActionResult:
        try:
            data = service.dialogue_start()
            return PluginActionResult(ok=True, data=data)
        except Exception as exc:
            return PluginActionResult(ok=False, error=str(exc))

    def action_dialogue_turn(self, payload: Dict[str, Any]) -> PluginActionResult:
        try:
            data = service.dialogue_turn(
                str(payload.get("session_id") or ""),
                str(payload.get("message") or payload.get("content") or ""),
                use_llm=bool(payload.get("use_llm", True)),
            )
            return PluginActionResult(ok=True, data=data)
        except KeyError as exc:
            return PluginActionResult(ok=False, error=str(exc))
        except Exception as exc:
            return PluginActionResult(ok=False, error=str(exc))

    def action_dialogue_confirm_search(self, payload: Dict[str, Any]) -> PluginActionResult:
        try:
            data = service.dialogue_confirm_search(
                str(payload.get("session_id") or ""),
                limit=int(payload.get("limit") or 24),
                force=bool(payload.get("force", False)),
            )
            return PluginActionResult(
                ok=bool(data.get("ok")),
                items=list(data.get("items") or []),
                data=data,
                error=str(data.get("error") or ""),
            )
        except KeyError as exc:
            return PluginActionResult(ok=False, error=str(exc))
        except Exception as exc:
            return PluginActionResult(ok=False, error=str(exc))

    def action_save_skill(self, payload: Dict[str, Any]) -> PluginActionResult:
        item = payload.get("item") if isinstance(payload.get("item"), dict) else payload
        try:
            data = service.save_skill(
                item,
                status=str(payload.get("status") or "saved"),
                note=str(payload.get("note") or ""),
                download=bool(payload.get("download", True)),
                publish_chaco=bool(payload.get("publish_chaco", True)),
            )
            ok = bool(data.get("ok", True))
            err = ""
            if not (data.get("download") or {}).get("ok", True) and payload.get("download", True):
                err = str((data.get("download") or {}).get("error") or "")
            return PluginActionResult(
                ok=ok or bool(data.get("item")),
                data=data,
                items=[data.get("item")] if data.get("item") else [],
                error=err,
                warnings=[err] if err else [],
            )
        except Exception as exc:
            return PluginActionResult(ok=False, error=str(exc))

    def action_list_saved(self, payload: Dict[str, Any]) -> PluginActionResult:
        try:
            data = service.list_saved(
                limit=int(payload.get("limit") or 100),
                status=str(payload.get("status") or ""),
                q=str(payload.get("q") or ""),
            )
            return PluginActionResult(ok=True, items=list(data.get("items") or []), data=data)
        except Exception as exc:
            return PluginActionResult(ok=False, error=str(exc))

    def action_remove_skill(self, payload: Dict[str, Any]) -> PluginActionResult:
        try:
            data = service.remove_skill(str(payload.get("item_id") or payload.get("id") or ""))
            return PluginActionResult(ok=bool(data.get("removed")), data=data)
        except Exception as exc:
            return PluginActionResult(ok=False, error=str(exc))
