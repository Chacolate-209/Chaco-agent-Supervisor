from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import uuid4

from .archive_store import MaterialsArchiveStore, materials_archive_store
from .library_store import MaterialsLibraryStore, materials_library_store
from .models import MaterialCollection, MaterialItem, MaterialNote
class MaterialsService:
    """Unified host-facing materials management."""

    def __init__(
        self,
        library: MaterialsLibraryStore | None = None,
        archives: MaterialsArchiveStore | None = None,
    ) -> None:
        self.library = library or materials_library_store
        self.archives = archives or materials_archive_store

    # ---- library ----
    def list_items(self, **kwargs) -> List[Dict[str, Any]]:
        return [item.to_dict() for item in self.library.list_items(**kwargs)]

    def get_item(self, item_id: str) -> Optional[Dict[str, Any]]:
        item = self.library.get_item(item_id)
        return item.to_dict() if item else None

    def save_item(self, payload: Dict[str, Any], **kwargs) -> Dict[str, Any]:
        return self.library.upsert_item(payload, **kwargs).to_dict()

    def update_status(self, item_id: str, status: str, **kwargs) -> Dict[str, Any]:
        return self.library.update_status(item_id, status, **kwargs).to_dict()

    def delete_item(self, item_id: str) -> bool:
        return self.library.delete_item(item_id)

    def add_note(self, item_id: str, content: str, **kwargs) -> Dict[str, Any]:
        return self.library.add_note(item_id, content, **kwargs).to_dict()

    def list_notes(self, item_id: str, **kwargs) -> List[Dict[str, Any]]:
        return [n.to_dict() for n in self.library.list_notes(item_id, **kwargs)]

    # ---- collections ----
    def list_collections(self) -> List[Dict[str, Any]]:
        return [c.to_dict() for c in self.library.list_collections()]

    def save_collection(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        return self.library.save_collection(payload).to_dict()

    def add_to_collection(self, collection_id: str, item_id: str) -> Dict[str, Any]:
        return self.library.add_to_collection(collection_id, item_id).to_dict()

    # ---- archives ----
    def list_archives(self, **kwargs) -> List[Dict[str, Any]]:
        return [a.to_dict() for a in self.archives.list_archives(**kwargs)]

    def get_archive(self, archive_id: str) -> Optional[Dict[str, Any]]:
        row = self.archives.get(archive_id)
        if row is None:
            # try discover
            for item in self.archives.list_archives(limit=5000):
                if item.archive_id == archive_id:
                    return item.to_dict()
            return None
        return row.to_dict()

    def overview(self) -> Dict[str, Any]:
        # Ensure dual-path leftovers are consolidated before reporting.
        migration = self.ensure_consolidated()
        items = self.library.list_items(limit=5000)
        archives = self.archives.list_archives(limit=5000)
        by_channel: Dict[str, int] = {}
        by_status: Dict[str, int] = {}
        for item in items:
            by_channel[item.channel] = by_channel.get(item.channel, 0) + 1
            by_status[item.status] = by_status.get(item.status, 0) + 1
        archive_by_channel: Dict[str, int] = {}
        for arch in archives:
            archive_by_channel[arch.channel] = archive_by_channel.get(arch.channel, 0) + 1
        return {
            "library_count": len(items),
            "archive_count": len(archives),
            "collection_count": len(self.library.list_collections()),
            "by_channel": by_channel,
            "by_status": by_status,
            "archives_by_channel": archive_by_channel,
            "migration": migration,
            "roots": {
                "materials": str(self.archives.root.parent),
                "library": str(self.library.library_dir),
                "archives": str(self.archives.root),
                "topic_news_exports": str(self.archives.topic_news_exports_dir()),
                "github_runs": str(self.archives.github_runs_dir()),
            },
        }

    def ensure_consolidated(self) -> Dict[str, Any]:
        from .migrate import ensure_materials_consolidated

        return ensure_materials_consolidated()

    def consolidate(self, *, force: bool = False) -> Dict[str, Any]:
        from .migrate import consolidate_materials

        return consolidate_materials(force=force)

    def migrate_legacy_github_index(self) -> Dict[str, Any]:
        """Backward-compatible alias: full materials consolidation."""
        result = self.consolidate(force=True)
        gh = result.get("github_library") or {}
        return {
            "ok": bool(result.get("ok")),
            "migrated": int(gh.get("imported") or 0),
            "legacy_removed": bool(gh.get("legacy_removed")),
            "result": result,
        }

    def save_github_search_archive(
        self,
        items: List[Dict[str, Any]],
        *,
        queries: List[str] | None = None,
        meta: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        run_id = f"run-{uuid4().hex[:12]}"
        run_dir = self.archives.github_runs_dir() / run_id
        record = self.archives.register_github_run(
            run_dir=run_dir,
            items=items,
            queries=queries,
            meta=meta,
        )
        return record.to_dict()

    def publish_to_chaco(
        self,
        item_ids: List[str],
        *,
        destination: str = "source_hub",
        include_stub: bool = True,
        organize: bool = False,
        as_digest: bool = True,
    ) -> Dict[str, Any]:
        from .publish import publish_items_to_chaco

        return publish_items_to_chaco(
            item_ids,
            destination=destination,
            include_stub=include_stub,
            organize=organize,
            as_digest=as_digest,
        )

    def publish_archive_to_chaco(
        self,
        archive_id: str,
        *,
        destination: str = "source_hub/archives",
    ) -> Dict[str, Any]:
        from .publish import publish_archive_to_chaco

        return publish_archive_to_chaco(archive_id, destination=destination)

    def weekly_report(self, *, week: str = "", channel: str = "") -> Dict[str, Any]:
        """Read one ISO week from the materials cache, grouped by channel."""
        from .publish import CHANNEL_LABELS, iso_week, weekly_description

        target_week = str(week or "").strip() or iso_week("")
        only_channel = str(channel or "").strip()
        items = self.list_items(limit=5000)
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for item in items:
            item_channel = str(item.get("channel") or "").strip()
            if only_channel and item_channel != only_channel:
                continue
            if iso_week(str(item.get("created_at") or "")) != target_week:
                continue
            grouped.setdefault(item_channel, []).append(item)

        channels: List[Dict[str, Any]] = []
        for item_channel, rows in sorted(grouped.items()):
            rows.sort(key=lambda row: str(row.get("created_at") or ""), reverse=True)
            channels.append(
                {
                    "channel": item_channel,
                    "label": CHANNEL_LABELS.get(item_channel, item_channel),
                    "count": len(rows),
                    "description": weekly_description(item_channel, rows),
                    "items": [
                        {
                            "item_id": str(row.get("item_id") or ""),
                            "title": str(row.get("title") or row.get("item_id") or ""),
                            "summary": str(row.get("summary") or ""),
                            "url": str(row.get("url") or ""),
                            "media_type": str(row.get("media_type") or ""),
                            "status": str(row.get("status") or "saved"),
                            "created_at": str(row.get("created_at") or ""),
                            "tags": list(row.get("tags") or []),
                            "pushed_at": str((row.get("extra") or {}).get("last_pushed_at") or ""),
                        }
                        for row in rows
                    ],
                }
            )
        return {
            "week": target_week,
            "channels": channels,
            "total": sum(row["count"] for row in channels),
        }

    def list_warehouse_recent(
        self,
        *,
        limit: int = 30,
        days: int = 14,
        channel: str = "",
    ) -> Dict[str, Any]:
        from .publish import list_recent_warehouse_publishes

        return list_recent_warehouse_publishes(limit=limit, days=days, channel=channel)

    def get_warehouse_item(
        self,
        *,
        item_id: str = "",
        path: str = "",
        channel: str = "",
    ) -> Dict[str, Any]:
        from .publish import get_warehouse_item

        return get_warehouse_item(item_id=item_id, path=path, channel=channel)

    def get_warehouse_tree(
        self,
        *,
        item_id: str = "",
        path: str = "",
        channel: str = "",
    ) -> Dict[str, Any]:
        from .publish import get_warehouse_tree

        return get_warehouse_tree(item_id=item_id, path=path, channel=channel)

    def get_warehouse_file(self, *, path: str, max_chars: int = 80_000) -> Dict[str, Any]:
        from .publish import get_warehouse_file

        return get_warehouse_file(path=path, max_chars=max_chars)


materials_service = MaterialsService()
