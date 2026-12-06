from __future__ import annotations

from typing import Any, Dict, List, Optional

from .brief import build_selection_brief, entry_selectable
from .store import (
    USER_EDITABLE_FIELDS,
    delete_entry,
    get_entry,
    list_entries,
    registry_root,
    save_entry,
)
from .sync import sync_all


class CapabilityRegistryService:
    """Facade for local work-profile registry (selection guidance only)."""

    def list_entries(self) -> List[Dict[str, Any]]:
        return list_entries()

    def get_entry(self, entry_id: str) -> Optional[Dict[str, Any]]:
        return get_entry(entry_id)

    def upsert_entry(self, payload: Dict[str, Any], *, partial: bool = True) -> Dict[str, Any]:
        entry_id = str((payload or {}).get("id") or "").strip()
        if not entry_id:
            raise ValueError("id is required")
        existing = get_entry(entry_id) or {}
        if partial and existing:
            merged = dict(existing)
            edited = list(existing.get("user_edited_fields") or [])
            for key, value in payload.items():
                if key in {"id", "created_at", "last_scanned_at"}:
                    continue
                if key not in USER_EDITABLE_FIELDS and key not in {"ref", "kind", "notes"}:
                    continue
                merged[key] = value
                if key in USER_EDITABLE_FIELDS and key not in edited:
                    edited.append(key)
            merged["user_edited_fields"] = edited
            # User saving suitable_for / confirming should stick.
            if payload.get("draft_status"):
                merged["draft_status"] = payload.get("draft_status")
            return save_entry(merged)
        return save_entry(payload)

    def delete_entry(self, entry_id: str) -> bool:
        return delete_entry(entry_id)

    def sync(
        self,
        *,
        include_cli: bool = True,
        include_mcp: bool = False,
    ) -> Dict[str, Any]:
        result = sync_all(
            include_cli=include_cli,
            include_mcp=include_mcp,
        )
        result["entries_total"] = len(list_entries())
        result["registry_root"] = str(registry_root())
        return result

    def selection_brief(
        self,
        *,
        kinds: Optional[List[str]] = None,
        selection_groups: Optional[List[str]] = None,
        include_draft: bool = False,
        max_items: int = 50,
    ) -> Dict[str, Any]:
        return build_selection_brief(
            kinds=kinds,
            selection_groups=selection_groups,
            include_draft=include_draft,
            max_items=max_items,
        )

    def is_selectable(self, entry_id: str) -> bool:
        entry = get_entry(entry_id)
        if not entry:
            return False
        return entry_selectable(entry)


capability_registry_service = CapabilityRegistryService()
