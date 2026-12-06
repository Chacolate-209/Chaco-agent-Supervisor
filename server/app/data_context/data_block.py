from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional, List, Dict


BRIEF_SUMMARY_MAX_CHARS = 140


@dataclass(slots=True)
class DataBlock:
    """统一的数据块结构（轻量可传递 + 可选原始数据）。"""

    id: int
    type: str
    source: str
    summary: str
    timestamp: str

    data: Optional[Any] = None
    data_size: int = 0
    is_chunked: bool = False
    chunk_ids: List[int] = field(default_factory=list)
    parent_id: Optional[int] = None

    metadata: Dict[str, Any] = field(default_factory=dict)
    compression: Optional[str] = None
    storage_location: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "type": self.type,
            "source": self.source,
            "summary": self.summary,
            "timestamp": self.timestamp,
            "data_size": self.data_size,
            "is_chunked": self.is_chunked,
            "chunk_ids": list(self.chunk_ids),
            "parent_id": self.parent_id,
            "metadata": dict(self.metadata),
            "compression": self.compression,
            "storage_location": self.storage_location,
        }

    def get_brief(self) -> str:
        brief = (self.summary or "").replace("\n", " ").strip()
        if len(brief) > BRIEF_SUMMARY_MAX_CHARS:
            brief = brief[:BRIEF_SUMMARY_MAX_CHARS] + "..."
        return f"[{self.id}] {self.type} | {self.source} | {brief}"

    def to_snapshot_dict(self) -> Dict[str, Any]:
        """Return the complete in-memory representation used between turns."""
        payload = self.to_dict()
        payload["data"] = self.data
        return payload

    @classmethod
    def from_snapshot_dict(cls, payload: Dict[str, Any]) -> "DataBlock":
        return cls(
            id=int(payload.get("id") or 0),
            type=str(payload.get("type") or "unknown"),
            source=str(payload.get("source") or "unknown"),
            summary=str(payload.get("summary") or ""),
            timestamp=str(payload.get("timestamp") or ""),
            data=payload.get("data"),
            data_size=int(payload.get("data_size") or 0),
            is_chunked=bool(payload.get("is_chunked")),
            chunk_ids=[int(item) for item in payload.get("chunk_ids") or []],
            parent_id=(
                int(payload.get("parent_id"))
                if payload.get("parent_id") is not None
                else None
            ),
            metadata=dict(payload.get("metadata") or {}),
            compression=payload.get("compression"),
            storage_location=payload.get("storage_location"),
        )
