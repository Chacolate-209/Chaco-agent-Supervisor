from __future__ import annotations

"""
GitHub project library — backed by unified materials library.

Keeps the previous simple API used by GitHubPlugin, while storing under:
  data/source_hub/materials/library/
"""

from typing import Any, Dict, List, Optional

from server.app.extend_util.source_hub.materials import materials_service


class GitHubRepoStore:
    """Radar-inspired project repository facade for GitHub channel."""

    channel = "github"

    def list_repos(self, *, limit: int = 100, status: str = "") -> List[Dict[str, Any]]:
        return materials_service.list_items(
            channel=self.channel,
            media_type="repo",
            status=status,
            limit=limit,
        )

    def get_repo(self, item_id: str) -> Optional[Dict[str, Any]]:
        item = materials_service.get_item(item_id)
        if item is None:
            return None
        if item.get("channel") and item.get("channel") != self.channel:
            return None
        return item

    def save_repo(
        self,
        item: Dict[str, Any],
        *,
        note: str = "",
        status: str = "",
        action: str = "",
        tags: List[str] | None = None,
    ) -> Dict[str, Any]:
        if not isinstance(item, dict):
            raise ValueError("item must be an object")
        payload = dict(item)
        payload["channel"] = self.channel
        payload["media_type"] = "repo"
        payload["source"] = payload.get("source") or "github"
        if tags:
            payload["tags"] = list(tags)
        # Preserve full github payload under payload/extra for later.
        if "extra" in payload and "payload" not in payload:
            payload["payload"] = dict(payload.get("extra") or {})
        # Prefer explicit action (bookmark/later) mapping when status omitted.
        final_status = str(status or "").strip()
        if not final_status and not action:
            final_status = "saved"
        return materials_service.save_item(
            payload,
            status=final_status or None,
            action=action or "",
            note=note or "",
        )

    def update_status(self, item_id: str, status: str) -> Dict[str, Any]:
        return materials_service.update_status(item_id, status)

    def add_note(self, item_id: str, content: str) -> Dict[str, Any]:
        return materials_service.add_note(item_id, content)

    def list_notes(self, item_id: str, *, limit: int = 50) -> List[Dict[str, Any]]:
        return materials_service.list_notes(item_id, limit=limit)

    def remove_repo(self, item_id: str) -> bool:
        item = self.get_repo(item_id)
        if item is None:
            return False
        return materials_service.delete_item(item_id)


github_repo_store = GitHubRepoStore()
