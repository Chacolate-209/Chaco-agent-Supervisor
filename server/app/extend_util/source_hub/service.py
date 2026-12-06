from __future__ import annotations

from typing import Any, Dict, List, Optional

from .kb_gateway import SourceHubKBGateway, source_hub_kb_gateway
from .models import PluginDescriptor
from .registry import SourceHubRegistry, get_source_hub_registry


class SourceHubService:
    def __init__(
        self,
        registry: SourceHubRegistry | None = None,
        kb_gateway: SourceHubKBGateway | None = None,
    ) -> None:
        self._registry = registry
        self.kb_gateway = kb_gateway or source_hub_kb_gateway

    @property
    def registry(self) -> SourceHubRegistry:
        return self._registry or get_source_hub_registry()

    def list_channels(self, *, include_disabled: bool = True) -> List[Dict[str, Any]]:
        return [item.to_dict() for item in self.registry.list_plugins(include_disabled=include_disabled)]

    def get_channel(self, plugin_id: str) -> Optional[Dict[str, Any]]:
        desc = self.registry.get_descriptor(plugin_id)
        return desc.to_dict() if desc else None

    def set_enabled(self, plugin_id: str, enabled: bool) -> Dict[str, Any]:
        return self.registry.set_enabled(plugin_id, enabled).to_dict()

    def run_action(self, plugin_id: str, action: str, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        result = self.registry.run_action(plugin_id, action, payload)
        return result.to_dict() if hasattr(result, "to_dict") else dict(result or {})

    def list_actions(self, plugin_id: str) -> List[str]:
        loaded = self.registry.get_plugin(plugin_id)
        if loaded is None:
            raise KeyError(f"channel not found: {plugin_id}")
        return loaded.plugin.list_actions()

    def kb_ingest(self, channel: str, *, mode: str = "passthrough", payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return self.kb_gateway.ingest(channel, mode=mode, payload=payload).to_dict()

    def reload(self) -> List[Dict[str, Any]]:
        self.registry.reload()
        return self.list_channels()


source_hub_service = SourceHubService()
