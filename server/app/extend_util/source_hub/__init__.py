from __future__ import annotations

from .interest_profile import (
    ChannelSpecialty,
    GlobalInterestProfile,
    ResolvedSearchProfile,
    interest_profile_store,
    resolve_search_profile,
)
from .kb_gateway import SourceHubKBGateway, source_hub_kb_gateway
from .materials import materials_service
from .models import PluginDescriptor, PluginManifest, PluginUISpec, UnifiedItem
from .plugin_base import SourceHubPlugin
from .registry import SourceHubRegistry, get_source_hub_registry, source_hub_registry
from .service import SourceHubService, source_hub_service

__all__ = [
    "ChannelSpecialty",
    "GlobalInterestProfile",
    "PluginDescriptor",
    "PluginManifest",
    "PluginUISpec",
    "ResolvedSearchProfile",
    "SourceHubKBGateway",
    "SourceHubPlugin",
    "SourceHubRegistry",
    "SourceHubService",
    "UnifiedItem",
    "get_source_hub_registry",
    "interest_profile_store",
    "materials_service",
    "resolve_search_profile",
    "source_hub_kb_gateway",
    "source_hub_registry",
    "source_hub_service",
]
