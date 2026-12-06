from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import uuid4

from server.app.extend_util.source_hub.paths import (
    materials_collections_dir,
    materials_library_dir,
    materials_notes_dir,
)

from .io_utils import append_jsonl, read_json, read_jsonl, safe_id, write_json, write_jsonl
from .models import (
    ACTION_TO_STATUS,
    MATERIAL_STATUSES,
    STATUS_PRIORITY,
    MaterialCollection,
    MaterialItem,
    MaterialNote,
)


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class MaterialsLibraryStore:
    """
    Curated materials library (bookmark / status / notes / collections).

    Inspired by AI Product Radar repository_items + project_notes, file-based.
    """

    def __init__(self) -> None:
        self.library_dir = materials_library_dir()
        self.notes_dir = materials_notes_dir()
        self.collections_dir = materials_collections_dir()
        self.index_path = self.library_dir / "index.json"
        self.items_dir = self.library_dir / "items"
        self.items_dir.mkdir(parents=True, exist_ok=True)

    def list_items(
        self,
        *,
        channel: str = "",
        status: str = "",
        media_type: str = "",
        collection_id: str = "",
        q: str = "",
        limit: int = 200,
        include_notes: bool = False,
    ) -> List[MaterialItem]:
        rows = self._load_index()
        query = str(q or "").strip().lower()
        out: List[MaterialItem] = []
        for raw in rows:
            # Prefer full on-disk item (includes payload/extra); fall back to index row.
            full = self.get_item(
                str(raw.get("item_id") or ""),
                include_notes=include_notes,
            )
            item = full if full is not None else MaterialItem.from_dict(raw)
            if channel and item.channel != channel:
                continue
            if status and item.status != status:
                continue
            if media_type and item.media_type != media_type:
                continue
            if collection_id and collection_id not in item.collection_ids:
                continue
            if query:
                hay = " ".join(
                    [
                        item.title,
                        item.summary,
                        item.url,
                        item.item_id,
                        " ".join(item.tags),
                        json.dumps(item.payload, ensure_ascii=False) if item.payload else "",
                    ]
                ).lower()
                if query not in hay:
                    continue
            out.append(item)
        out.sort(key=lambda item: (str(item.updated_at or item.saved_at), item.priority), reverse=True)
        return out[: max(1, int(limit or 200))]

    def get_item(self, item_id: str, *, include_notes: bool = True) -> Optional[MaterialItem]:
        key = str(item_id or "").strip()
        if not key:
            return None
        path = self._item_path(key)
        data = read_json(path)
        if isinstance(data, dict) and data:
            item = MaterialItem.from_dict(data)
            if include_notes:
                item.note_count = self.count_notes(item.item_id)
                notes = self.list_notes(item.item_id, limit=1)
                item.latest_note = notes[0].content if notes else ""
            return item
        for raw in self._load_index():
            if str(raw.get("item_id") or "") == key:
                return MaterialItem.from_dict(raw)
        return None

    def upsert_item(
        self,
        payload: Dict[str, Any] | MaterialItem,
        *,
        status: str | None = None,
        note: str = "",
        action: str = "",
        collection_ids: List[str] | None = None,
        merge_payload: bool = True,
    ) -> MaterialItem:
        raw = payload.to_dict() if isinstance(payload, MaterialItem) else dict(payload or {})
        # Allow nested github-style item + extra.
        if "item" in raw and isinstance(raw["item"], dict):
            nested = dict(raw["item"])
            nested.update({k: v for k, v in raw.items() if k != "item"})
            raw = nested

        item_id = str(raw.get("item_id") or raw.get("id") or "").strip()
        if not item_id:
            # derive from channel+url/title
            channel = str(raw.get("channel") or "unknown").strip()
            seed = str(raw.get("url") or raw.get("title") or uuid4().hex)
            item_id = f"{channel}:{safe_id(seed)}"
            raw["item_id"] = item_id

        existing = self.get_item(item_id)
        now = _now()
        if action and not status:
            status = ACTION_TO_STATUS.get(str(action).lower(), "saved")
        final_status = str(status or raw.get("status") or (existing.status if existing else "saved")).lower()
        if final_status not in MATERIAL_STATUSES:
            final_status = "saved"

        if existing:
            # Prefer higher-priority status (Radar behavior).
            if STATUS_PRIORITY.get(existing.status, 0) > STATUS_PRIORITY.get(final_status, 0) and not status and not action:
                final_status = existing.status
            base_payload = dict(existing.payload)
            if merge_payload:
                base_payload.update(dict(raw.get("payload") or raw.get("extra") or {}))
            else:
                base_payload = dict(raw.get("payload") or raw.get("extra") or existing.payload)
            item = MaterialItem(
                item_id=item_id,
                channel=str(raw.get("channel") or existing.channel),
                media_type=str(raw.get("media_type") or existing.media_type or "article"),
                title=str(raw.get("title") or existing.title),
                url=str(raw.get("url") or raw.get("source_url") or existing.url),
                summary=str(raw.get("summary") or raw.get("description") or existing.summary),
                source=str(raw.get("source") or existing.source or raw.get("channel") or existing.channel),
                status=final_status,
                priority=int(raw.get("priority") or STATUS_PRIORITY.get(final_status, existing.priority)),
                tags=_unique_str(list(existing.tags) + list(raw.get("tags") or [])),
                collection_ids=_unique_str(
                    list(collection_ids if collection_ids is not None else existing.collection_ids)
                    + list(raw.get("collection_ids") or [])
                ),
                source_path=str(raw.get("source_path") or existing.source_path),
                archive_id=str(raw.get("archive_id") or existing.archive_id),
                payload=base_payload,
                created_at=existing.created_at or existing.saved_at or now,
                updated_at=now,
                saved_at=existing.saved_at or now,
            )
        else:
            item = MaterialItem.from_dict(raw)
            item.item_id = item_id
            item.status = final_status
            item.priority = int(raw.get("priority") or STATUS_PRIORITY.get(final_status, 20))
            item.created_at = now
            item.updated_at = now
            item.saved_at = now
            if not item.payload:
                item.payload = dict(raw.get("payload") or raw.get("extra") or {})
            if collection_ids is not None:
                item.collection_ids = _unique_str(collection_ids)

        write_json(self._item_path(item.item_id), item.to_dict())
        self._upsert_index_row(item)
        if note:
            self.add_note(item.item_id, note)
            item.note_count = self.count_notes(item.item_id)
            item.latest_note = note
            write_json(self._item_path(item.item_id), item.to_dict())
            self._upsert_index_row(item)
        return item

    def update_status(self, item_id: str, status: str, *, priority: int | None = None) -> MaterialItem:
        item = self.get_item(item_id)
        if item is None:
            raise KeyError(f"material not found: {item_id}")
        status = str(status or "").strip().lower()
        if status not in MATERIAL_STATUSES:
            raise ValueError(f"status must be one of: {', '.join(MATERIAL_STATUSES)}")
        item.status = status
        item.priority = int(priority if priority is not None else STATUS_PRIORITY.get(status, item.priority))
        item.updated_at = _now()
        write_json(self._item_path(item.item_id), item.to_dict())
        self._upsert_index_row(item)
        return item

    def delete_item(self, item_id: str) -> bool:
        key = str(item_id or "").strip()
        item = self.get_item(key)
        if item is None:
            return False
        path = self._item_path(key)
        if path.exists():
            path.unlink()
        notes_path = self._notes_path(key)
        if notes_path.exists():
            notes_path.unlink()
        rows = [row for row in self._load_index() if str(row.get("item_id") or "") != key]
        write_json(self.index_path, rows)
        # drop from collections
        for coll in self.list_collections():
            if key in coll.item_ids:
                coll.item_ids = [x for x in coll.item_ids if x != key]
                coll.updated_at = _now()
                self.save_collection(coll)
        return True

    def add_note(
        self,
        item_id: str,
        content: str,
        *,
        note_type: str = "note",
        author: str = "user",
    ) -> MaterialNote:
        item = self.get_item(item_id)
        if item is None:
            raise KeyError(f"material not found: {item_id}")
        text = str(content or "").strip()
        if not text:
            raise ValueError("note content is required")
        note = MaterialNote(
            note_id=f"note-{uuid4().hex[:12]}",
            item_id=item.item_id,
            content=text,
            note_type=str(note_type or "note"),
            author=str(author or "user"),
            created_at=_now(),
        )
        append_jsonl(self._notes_path(item.item_id), note.to_dict())
        item.note_count = self.count_notes(item.item_id)
        item.latest_note = text
        item.updated_at = note.created_at
        write_json(self._item_path(item.item_id), item.to_dict())
        self._upsert_index_row(item)
        return note

    def list_notes(self, item_id: str, *, limit: int = 100) -> List[MaterialNote]:
        rows = read_jsonl(self._notes_path(item_id))
        notes = [MaterialNote.from_dict(row) for row in rows]
        notes.sort(key=lambda n: n.created_at, reverse=True)
        return notes[: max(1, int(limit or 100))]

    def count_notes(self, item_id: str) -> int:
        return len(read_jsonl(self._notes_path(item_id)))

    def list_collections(self) -> List[MaterialCollection]:
        rows: List[MaterialCollection] = []
        for path in sorted(self.collections_dir.glob("*.json")):
            if path.name == "index.json":
                continue
            data = read_json(path)
            if isinstance(data, dict):
                rows.append(MaterialCollection.from_dict(data))
        rows.sort(key=lambda c: c.updated_at or c.created_at, reverse=True)
        return rows

    def get_collection(self, collection_id: str) -> Optional[MaterialCollection]:
        path = self.collections_dir / f"{safe_id(collection_id)}.json"
        data = read_json(path)
        if isinstance(data, dict) and data:
            return MaterialCollection.from_dict(data)
        return None

    def save_collection(self, payload: MaterialCollection | Dict[str, Any]) -> MaterialCollection:
        coll = payload if isinstance(payload, MaterialCollection) else MaterialCollection.from_dict(payload)
        now = _now()
        if not coll.collection_id:
            coll.collection_id = f"col-{uuid4().hex[:10]}"
        if not coll.created_at:
            coll.created_at = now
        coll.updated_at = now
        write_json(self.collections_dir / f"{safe_id(coll.collection_id)}.json", coll.to_dict())
        return coll

    def add_to_collection(self, collection_id: str, item_id: str) -> MaterialCollection:
        coll = self.get_collection(collection_id)
        if coll is None:
            raise KeyError(f"collection not found: {collection_id}")
        item = self.get_item(item_id)
        if item is None:
            raise KeyError(f"material not found: {item_id}")
        if item_id not in coll.item_ids:
            coll.item_ids.append(item_id)
        if collection_id not in item.collection_ids:
            item.collection_ids.append(collection_id)
            item.updated_at = _now()
            write_json(self._item_path(item.item_id), item.to_dict())
            self._upsert_index_row(item)
        return self.save_collection(coll)

    def _item_path(self, item_id: str) -> Path:
        return self.items_dir / f"{safe_id(item_id)}.json"

    def _notes_path(self, item_id: str) -> Path:
        return self.notes_dir / f"{safe_id(item_id)}.jsonl"

    def _load_index(self) -> List[Dict[str, Any]]:
        data = read_json(self.index_path, default=[])
        if not isinstance(data, list):
            return []
        return [row for row in data if isinstance(row, dict)]

    def _upsert_index_row(self, item: MaterialItem) -> None:
        rows = [row for row in self._load_index() if str(row.get("item_id") or "") != item.item_id]
        # compact index row
        compact = {
            "item_id": item.item_id,
            "channel": item.channel,
            "media_type": item.media_type,
            "title": item.title,
            "url": item.url,
            "summary": item.summary,
            "source": item.source,
            "status": item.status,
            "priority": item.priority,
            "tags": item.tags,
            "collection_ids": item.collection_ids,
            "source_path": item.source_path,
            "archive_id": item.archive_id,
            "created_at": item.created_at,
            "updated_at": item.updated_at,
            "saved_at": item.saved_at,
            "note_count": item.note_count,
            "latest_note": item.latest_note,
        }
        rows.insert(0, compact)
        write_json(self.index_path, rows)


def _unique_str(values: List[str]) -> List[str]:
    out: List[str] = []
    seen: set[str] = set()
    for value in values:
        text = str(value or "").strip()
        if not text:
            continue
        key = text.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(text)
    return out


materials_library_store = MaterialsLibraryStore()
