from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional

from .models import PluginActionResult, PluginManifest, UnifiedItem


class SourceHubPlugin(ABC):
    """Backend contract for a source-hub channel plugin."""

    manifest: PluginManifest

    def on_load(self) -> None:
        """Called once after the plugin class is constructed."""

    def on_unload(self) -> None:
        """Called when the plugin is disabled or removed."""

    def health(self) -> Dict[str, Any]:
        return {"ok": True, "plugin_id": self.manifest.plugin_id}

    def list_actions(self) -> List[str]:
        """Optional explicit action names. Default discovers public action_* methods."""
        names: List[str] = []
        for attr in dir(self):
            if attr.startswith("action_") and callable(getattr(self, attr, None)):
                names.append(attr[len("action_") :])
        return sorted(set(names))

    def run_action(self, action: str, payload: Optional[Dict[str, Any]] = None) -> PluginActionResult:
        name = str(action or "").strip()
        if not name:
            return PluginActionResult(ok=False, error="action is required")
        method = getattr(self, f"action_{name}", None)
        if not callable(method):
            return PluginActionResult(ok=False, error=f"unknown action: {name}")
        try:
            result = method(dict(payload or {}))
        except Exception as exc:  # plugins should not crash the host
            return PluginActionResult(ok=False, error=str(exc))
        if isinstance(result, PluginActionResult):
            return result
        if isinstance(result, dict):
            return PluginActionResult(ok=True, data=result)
        return PluginActionResult(ok=True, data={"result": result})

    def collect(self, payload: Optional[Dict[str, Any]] = None) -> PluginActionResult:
        """Optional collect shortcut. Plugins may implement action_collect instead."""
        return self.run_action("collect", payload)

    def to_unified_items(self, raw_items: List[Dict[str, Any]]) -> List[UnifiedItem]:
        channel = self.manifest.plugin_id
        items: List[UnifiedItem] = []
        for raw in raw_items or []:
            if not isinstance(raw, dict):
                continue
            payload = dict(raw)
            payload.setdefault("channel", channel)
            items.append(UnifiedItem.from_dict(payload))
        return items
