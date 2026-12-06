from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List


# Aligned with AI Product Radar repository statuses (lightweight subset + news).
MATERIAL_STATUSES = (
    "saved",
    "watching",
    "evaluating",
    "tried",
    "adopted",
    "archived",
)

STATUS_PRIORITY = {
    "archived": 10,
    "saved": 20,
    "evaluating": 40,
    "tried": 55,
    "watching": 70,
    "adopted": 90,
}

# Feedback-like actions map (Radar-compatible).
ACTION_TO_STATUS = {
    "later": "saved",
    "bookmark": "watching",
    "tried": "tried",
    "dismiss": "archived",
}


@dataclass
class MaterialNote:
    note_id: str
    item_id: str
    content: str
    note_type: str = "note"
    author: str = "user"
    created_at: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: Dict[str, Any] | None) -> "MaterialNote":
        data = dict(payload or {})
        return cls(
            note_id=str(data.get("note_id") or "").strip(),
            item_id=str(data.get("item_id") or "").strip(),
            content=str(data.get("content") or "").strip(),
            note_type=str(data.get("note_type") or "note").strip() or "note",
            author=str(data.get("author") or "user").strip() or "user",
            created_at=str(data.get("created_at") or "").strip(),
        )


@dataclass
class MaterialItem:
    """
    Unified curated material (news article pick, github repo, export bundle, etc.).
    """

    item_id: str
    channel: str
    media_type: str = "article"
    title: str = ""
    url: str = ""
    summary: str = ""
    source: str = ""
    status: str = "saved"
    priority: int = 20
    tags: List[str] = field(default_factory=list)
    collection_ids: List[str] = field(default_factory=list)
    source_path: str = ""
    """Local archive path if material is backed by on-disk bundle/file."""
    archive_id: str = ""
    payload: Dict[str, Any] = field(default_factory=dict)
    created_at: str = ""
    updated_at: str = ""
    saved_at: str = ""
    note_count: int = 0
    latest_note: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: Dict[str, Any] | None) -> "MaterialItem":
        data = dict(payload or {})
        status = str(data.get("status") or "saved").strip().lower() or "saved"
        if status not in MATERIAL_STATUSES:
            status = ACTION_TO_STATUS.get(status, "saved")
        tags = data.get("tags") or []
        if isinstance(tags, str):
            tags = [part.strip() for part in tags.split(",") if part.strip()]
        collections = data.get("collection_ids") or data.get("collections") or []
        if isinstance(collections, str):
            collections = [part.strip() for part in collections.split(",") if part.strip()]
        return cls(
            item_id=str(data.get("item_id") or data.get("id") or "").strip(),
            channel=str(data.get("channel") or data.get("plugin_id") or "").strip(),
            media_type=str(data.get("media_type") or "article").strip() or "article",
            title=str(data.get("title") or "").strip(),
            url=str(data.get("url") or data.get("source_url") or data.get("link") or "").strip(),
            summary=str(data.get("summary") or data.get("snippet") or data.get("description") or "").strip(),
            source=str(data.get("source") or data.get("channel") or "").strip(),
            status=status,
            priority=int(data.get("priority") or STATUS_PRIORITY.get(status, 20)),
            tags=[str(t).strip() for t in tags if str(t).strip()],
            collection_ids=[str(t).strip() for t in collections if str(t).strip()],
            source_path=str(data.get("source_path") or data.get("local_file_path") or "").strip(),
            archive_id=str(data.get("archive_id") or "").strip(),
            payload=dict(data.get("payload") or data.get("extra") or {}),
            created_at=str(data.get("created_at") or data.get("saved_at") or "").strip(),
            updated_at=str(data.get("updated_at") or "").strip(),
            saved_at=str(data.get("saved_at") or data.get("created_at") or "").strip(),
            note_count=int(data.get("note_count") or 0),
            latest_note=str(data.get("latest_note") or "").strip(),
        )


@dataclass
class MaterialCollection:
    collection_id: str
    name: str
    description: str = ""
    channel_filter: str = ""
    item_ids: List[str] = field(default_factory=list)
    created_at: str = ""
    updated_at: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: Dict[str, Any] | None) -> "MaterialCollection":
        data = dict(payload or {})
        return cls(
            collection_id=str(data.get("collection_id") or data.get("id") or "").strip(),
            name=str(data.get("name") or "").strip() or "未命名收藏夹",
            description=str(data.get("description") or "").strip(),
            channel_filter=str(data.get("channel_filter") or "").strip(),
            item_ids=[str(x).strip() for x in (data.get("item_ids") or []) if str(x).strip()],
            created_at=str(data.get("created_at") or "").strip(),
            updated_at=str(data.get("updated_at") or "").strip(),
        )


@dataclass
class ArchiveRecord:
    """Bulk archive produced by a channel (news daily export, github search run, ...)."""

    archive_id: str
    channel: str
    title: str = ""
    archive_type: str = "bundle"
    path: str = ""
    date: str = ""
    item_count: int = 0
    meta: Dict[str, Any] = field(default_factory=dict)
    created_at: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: Dict[str, Any] | None) -> "ArchiveRecord":
        data = dict(payload or {})
        return cls(
            archive_id=str(data.get("archive_id") or data.get("export_id") or "").strip(),
            channel=str(data.get("channel") or "").strip(),
            title=str(data.get("title") or "").strip(),
            archive_type=str(data.get("archive_type") or "bundle").strip() or "bundle",
            path=str(data.get("path") or data.get("export_path") or "").strip(),
            date=str(data.get("date") or "").strip(),
            item_count=int(data.get("item_count") or 0),
            meta=dict(data.get("meta") or {}),
            created_at=str(data.get("created_at") or "").strip(),
        )
