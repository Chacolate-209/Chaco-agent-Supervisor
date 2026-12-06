from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class PluginUISpec:
    """UI metadata for a fixed channel (Vue routes, not remote ESM)."""

    mode: str = "builtin"
    """builtin (fixed Vue route) or generic (actions rendered by the host)."""

    builtin_key: str = ""
    """Matches frontend CHANNEL_COMPONENTS key (topic_news / github / bilibili)."""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: Dict[str, Any] | None) -> "PluginUISpec":
        data = dict(payload or {})
        return cls(
            mode=str(data.get("mode") or "builtin").strip() or "builtin",
            builtin_key=str(data.get("builtin_key") or data.get("component") or "").strip(),
        )


@dataclass
class PluginManifest:
    plugin_id: str
    name: str
    version: str = "0.1.0"
    description: str = ""
    kind: str = "source_channel"
    icon: str = ""
    tags: List[str] = field(default_factory=list)
    capabilities: List[str] = field(default_factory=list)
    permissions: List[str] = field(default_factory=list)
    dependencies: List[str] = field(default_factory=list)
    actions: List[Dict[str, Any]] = field(default_factory=list)
    api_version: str = "1"
    enabled_by_default: bool = True
    builtin: bool = False
    entry: str = ""
    """Python import path relative to plugin package, e.g. plugin:TopicNewsPlugin."""
    ui: PluginUISpec = field(default_factory=PluginUISpec)
    settings_schema: Dict[str, Any] = field(default_factory=dict)
    extra: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        payload = asdict(self)
        payload["ui"] = self.ui.to_dict()
        return payload

    @classmethod
    def from_dict(cls, payload: Dict[str, Any] | None) -> "PluginManifest":
        data = dict(payload or {})
        plugin_id = str(data.get("plugin_id") or data.get("id") or "").strip()
        return cls(
            plugin_id=plugin_id,
            name=str(data.get("name") or plugin_id or "未命名插件").strip(),
            version=str(data.get("version") or "0.1.0").strip() or "0.1.0",
            description=str(data.get("description") or "").strip(),
            kind=str(data.get("kind") or "source_channel").strip() or "source_channel",
            icon=str(data.get("icon") or "").strip(),
            tags=_str_list(data.get("tags")),
            capabilities=_str_list(data.get("capabilities")),
            permissions=_str_list(data.get("permissions")),
            dependencies=_str_list(data.get("dependencies")),
            actions=[dict(item) for item in (data.get("actions") or []) if isinstance(item, dict)],
            api_version=str(data.get("api_version") or "1").strip() or "1",
            enabled_by_default=_to_bool(data.get("enabled_by_default"), default=True),
            builtin=_to_bool(data.get("builtin"), default=False),
            entry=str(data.get("entry") or data.get("backend") or "").strip(),
            ui=PluginUISpec.from_dict(data.get("ui") if isinstance(data.get("ui"), dict) else {}),
            settings_schema=dict(data.get("settings_schema") or {}),
            extra={
                key: value
                for key, value in data.items()
                if key
                not in {
                    "plugin_id",
                    "id",
                    "name",
                    "version",
                    "description",
                    "kind",
                    "icon",
                    "tags",
                    "capabilities",
                    "permissions",
                    "dependencies",
                    "actions",
                    "api_version",
                    "enabled_by_default",
                    "builtin",
                    "entry",
                    "backend",
                    "ui",
                    "settings_schema",
                }
            },
        )


@dataclass
class PluginDescriptor:
    """Runtime description returned to the frontend."""

    plugin_id: str
    name: str
    version: str
    description: str = ""
    kind: str = "source_channel"
    icon: str = ""
    tags: List[str] = field(default_factory=list)
    capabilities: List[str] = field(default_factory=list)
    enabled: bool = True
    builtin: bool = False
    source: str = "builtin"
    """Always builtin under fixed package mode."""
    install_path: str = ""
    ui: PluginUISpec = field(default_factory=PluginUISpec)
    ui_url: str = ""
    status: str = "ready"
    error: str = ""

    def to_dict(self) -> Dict[str, Any]:
        payload = asdict(self)
        payload["ui"] = self.ui.to_dict()
        return payload


@dataclass
class UnifiedItem:
    """Cross-channel item model. Existing topic_news fields map cleanly."""

    item_id: str
    channel: str
    title: str
    url: str = ""
    summary: str = ""
    content: str = ""
    source: str = ""
    media_type: str = "article"
    published_at: str = ""
    fetched_at: str = ""
    tags: List[str] = field(default_factory=list)
    entities: List[Any] = field(default_factory=list)
    extra: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: Dict[str, Any] | None) -> "UnifiedItem":
        data = dict(payload or {})
        return cls(
            item_id=str(data.get("item_id") or data.get("id") or "").strip(),
            channel=str(data.get("channel") or data.get("plugin_id") or "").strip(),
            title=str(data.get("title") or "").strip(),
            url=str(data.get("url") or data.get("link") or "").strip(),
            summary=str(data.get("summary") or data.get("snippet") or "").strip(),
            content=str(data.get("content") or data.get("full_text_excerpt") or "").strip(),
            source=str(data.get("source") or "").strip(),
            media_type=str(data.get("media_type") or "article").strip() or "article",
            published_at=str(data.get("published_at") or "").strip(),
            fetched_at=str(data.get("fetched_at") or "").strip(),
            tags=_str_list(data.get("tags") or data.get("topic_tags")),
            entities=list(data.get("entities") or data.get("entity_mentions") or []),
            extra=dict(data.get("extra") or {}),
        )


@dataclass
class PluginActionResult:
    ok: bool = True
    data: Dict[str, Any] = field(default_factory=dict)
    items: List[Dict[str, Any]] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    error: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ok": self.ok,
            "data": dict(self.data),
            "items": list(self.items),
            "warnings": list(self.warnings),
            "error": self.error,
        }


def _str_list(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        text = value.strip()
        return [text] if text else []
    out: List[str] = []
    for item in value:
        text = str(item or "").strip()
        if text:
            out.append(text)
    return out


def _to_bool(value: Any, *, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "y", "on"}:
        return True
    if text in {"0", "false", "no", "n", "off"}:
        return False
    return default
