from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List

from ..models import TopicProfile


@dataclass
class ConnectorResult:
    connector: str
    items: List[Dict[str, Any]] = field(default_factory=list)
    ok: bool = True
    warnings: List[str] = field(default_factory=list)
    elapsed_ms: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "connector": self.connector,
            "items": list(self.items),
            "ok": self.ok,
            "warnings": list(self.warnings),
            "elapsed_ms": self.elapsed_ms,
        }


class NewsConnector:
    connector_name = "base"

    def collect(
        self,
        profile: TopicProfile,
        *,
        window_start_at: str = "",
        window_end_at: str = "",
        limit: int | None = None,
        config: Dict[str, Any] | None = None,
    ) -> ConnectorResult:
        raise NotImplementedError


def topic_query(profile: TopicProfile) -> str:
    parts: List[str] = []
    parts.extend(profile.target_topics[:3])
    parts.extend(profile.keywords[:8])
    seen: set[str] = set()
    out: List[str] = []
    for part in parts:
        text = str(part or "").strip()
        if not text:
            continue
        key = text.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(text)
    return " OR ".join(out)
