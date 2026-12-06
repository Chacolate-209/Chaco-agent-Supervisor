from __future__ import annotations

from typing import Any, Dict, List

from server.app.extend_util.source_hub.interest_profile import (
    interest_profile_store,
    resolve_search_profile,
)
from server.app.extend_util.source_hub.models import PluginActionResult, PluginManifest
from server.app.extend_util.source_hub.plugin_base import SourceHubPlugin

from .collector import search_repositories
from .matcher import rank_items
from .repo_store import github_repo_store


class GitHubPlugin(SourceHubPlugin):
    """
    Lightweight GitHub discovery channel:
    - resolve global portrait + github specialty
    - search repositories
    - rank by simple profile match
    - save/list a local repo library
    """

    def __init__(self) -> None:
        self.manifest = PluginManifest(
            plugin_id="github",
            name="GitHub 项目",
            version="0.1.0",
            description="基于画像轻量搜索并收录 GitHub 仓库",
            kind="source_channel",
            icon="github",
            tags=["github", "opensource", "repo", "builtin"],
            capabilities=["collect", "search", "match_profile", "repo_library"],
            permissions=["net:api.github.com"],
            builtin=True,
            entry="plugin:GitHubPlugin",
        )

    def action_health(self, payload: Dict[str, Any]) -> PluginActionResult:
        profile = resolve_search_profile("github")
        return PluginActionResult(
            ok=True,
            data={
                "queries": profile.search_queries,
                "interest_count": len(profile.interests),
                "saved_repo_count": len(github_repo_store.list_repos(limit=500)),
            },
        )

    def action_resolve_profile(self, payload: Dict[str, Any]) -> PluginActionResult:
        interest_profile_store.ensure_defaults()
        profile = resolve_search_profile("github")
        return PluginActionResult(
            ok=True,
            data={
                "resolved": profile.to_dict(),
                "global": interest_profile_store.get_global().to_dict(),
                "specialty": interest_profile_store.get_specialty("github").to_dict(),
            },
        )

    def action_collect(self, payload: Dict[str, Any]) -> PluginActionResult:
        return self._search_and_rank(payload)

    def action_search(self, payload: Dict[str, Any]) -> PluginActionResult:
        return self._search_and_rank(payload)

    def action_list_saved(self, payload: Dict[str, Any]) -> PluginActionResult:
        limit = int(payload.get("limit") or 100)
        status = str(payload.get("status") or "").strip()
        rows = github_repo_store.list_repos(limit=limit, status=status)
        return PluginActionResult(ok=True, items=rows, data={"count": len(rows)})

    def action_save_repo(self, payload: Dict[str, Any]) -> PluginActionResult:
        item = payload.get("item") if isinstance(payload.get("item"), dict) else payload
        note = str(payload.get("note") or "")
        status = str(payload.get("status") or "saved")
        action = str(payload.get("action") or "")  # bookmark/later/...
        try:
            saved = github_repo_store.save_repo(
                item,
                note=note,
                status=status,
                action=action,
                tags=list(payload.get("tags") or []) or None,
            )
        except Exception as exc:
            return PluginActionResult(ok=False, error=str(exc))
        return PluginActionResult(ok=True, data={"repo": saved}, items=[saved])

    def action_update_status(self, payload: Dict[str, Any]) -> PluginActionResult:
        item_id = str(payload.get("item_id") or payload.get("id") or "").strip()
        status = str(payload.get("status") or "").strip()
        if not item_id or not status:
            return PluginActionResult(ok=False, error="item_id and status are required")
        try:
            row = github_repo_store.update_status(item_id, status)
        except Exception as exc:
            return PluginActionResult(ok=False, error=str(exc))
        return PluginActionResult(ok=True, data={"repo": row}, items=[row])

    def action_add_note(self, payload: Dict[str, Any]) -> PluginActionResult:
        item_id = str(payload.get("item_id") or payload.get("id") or "").strip()
        content = str(payload.get("content") or payload.get("note") or "").strip()
        if not item_id or not content:
            return PluginActionResult(ok=False, error="item_id and content are required")
        try:
            note = github_repo_store.add_note(item_id, content)
        except Exception as exc:
            return PluginActionResult(ok=False, error=str(exc))
        return PluginActionResult(ok=True, data={"note": note})

    def action_list_notes(self, payload: Dict[str, Any]) -> PluginActionResult:
        item_id = str(payload.get("item_id") or payload.get("id") or "").strip()
        if not item_id:
            return PluginActionResult(ok=False, error="item_id is required")
        notes = github_repo_store.list_notes(item_id, limit=int(payload.get("limit") or 50))
        return PluginActionResult(ok=True, data={"notes": notes, "count": len(notes)})

    def action_remove_repo(self, payload: Dict[str, Any]) -> PluginActionResult:
        item_id = str(payload.get("item_id") or payload.get("id") or "").strip()
        if not item_id:
            return PluginActionResult(ok=False, error="item_id is required")
        ok = github_repo_store.remove_repo(item_id)
        return PluginActionResult(ok=ok, data={"removed": ok, "item_id": item_id})

    def _search_and_rank(self, payload: Dict[str, Any]) -> PluginActionResult:
        interest_profile_store.ensure_defaults()
        profile = resolve_search_profile("github")
        settings = dict(profile.settings or {})
        settings.update({k: v for k, v in (payload.get("settings") or {}).items()} if isinstance(payload.get("settings"), dict) else {})

        limit = int(payload.get("limit") or settings.get("limit") or 20)
        per_query = int(payload.get("per_query") or settings.get("per_query") or max(5, min(limit, 15)))
        language = str(payload.get("language") or (profile.languages[0] if profile.languages else settings.get("language") or "")).strip()
        min_stars = int(payload.get("min_stars") or settings.get("min_stars") or 0)
        sort = str(payload.get("sort") or settings.get("sort") or "stars")
        manual_query = str(payload.get("query") or "").strip()

        queries: List[str] = []
        if manual_query:
            queries = [manual_query]
        else:
            queries = list(profile.search_queries[: int(payload.get("max_queries") or 4)])
        if not queries:
            return PluginActionResult(ok=False, error="no search queries; fill global interests or github specialty keywords")

        all_items: List[Dict[str, Any]] = []
        warnings: List[str] = []
        errors: List[str] = []
        query_results: List[Dict[str, Any]] = []

        for query in queries:
            result = search_repositories(
                query,
                limit=per_query,
                sort=sort,
                language=language,
                min_stars=min_stars,
            )
            query_results.append(
                {
                    "query": result.get("query") or query,
                    "status": result.get("status"),
                    "count": len(result.get("items") or []),
                    "errors": result.get("errors") or [],
                }
            )
            warnings.extend(result.get("warnings") or [])
            errors.extend(result.get("errors") or [])
            all_items.extend(result.get("items") or [])

        # Dedupe by item_id / url
        deduped: List[Dict[str, Any]] = []
        seen: set[str] = set()
        for item in all_items:
            key = str(item.get("item_id") or item.get("url") or "").strip().lower()
            if not key or key in seen:
                continue
            seen.add(key)
            deduped.append(item)

        ranked = rank_items(deduped, profile, limit=limit)
        ok = bool(ranked) or not errors

        archive = None
        if ranked and bool(payload.get("archive", True)):
            try:
                from server.app.extend_util.source_hub.materials import materials_service

                archive = materials_service.save_github_search_archive(
                    ranked,
                    queries=queries,
                    meta={"language": language, "min_stars": min_stars, "sort": sort},
                )
            except Exception as exc:
                warnings.append(f"archive_failed: {exc}")

        return PluginActionResult(
            ok=ok,
            items=ranked,
            warnings=warnings,
            error="; ".join(errors) if errors and not ranked else "",
            data={
                "queries": queries,
                "query_results": query_results,
                "resolved_profile": profile.to_dict(),
                "count": len(ranked),
                "raw_count": len(deduped),
                "archive": archive,
            },
        )
