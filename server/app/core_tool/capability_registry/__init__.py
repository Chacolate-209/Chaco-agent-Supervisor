"""Work-profile registry for local execution capability selection.

This package stores *selection guidance* (suitable_for, capability descriptions,
selection-group preference ranks). It does NOT replace:

- capability center (steward non-core tool enable / CLI work-profile drafts)
- external_agents provider invoke config (command templates)
- remote Worker execution (explicitly out of scope)

Skills are workspace files (import into work_dir/skills), not global skill_id
bindings. MCP is out of scope for workbench/steward here.

See doc/modules/capability-registry/.
"""

from .rank import rank_cli_brief_items, score_cli_brief_item
from .service import CapabilityRegistryService, capability_registry_service

__all__ = [
    "CapabilityRegistryService",
    "capability_registry_service",
    "rank_cli_brief_items",
    "score_cli_brief_item",
]
