"""Local CLI provider ordering for delegate_agent auto mode.

Reads selection-brief items (cli_agent only) and merges with provider
enabled state. Remote Worker execution never calls this module.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

from server.app.core_tool.capability_registry.rank import rank_cli_brief_items

from .external import DEFAULT_PROVIDER_ORDER, enabled_provider_names, normalize_provider_name


def resolve_local_provider_order(
    *,
    task_text: str,
    providers: Dict[str, Any],
    brief_items: Optional[Sequence[Dict[str, Any]]] = None,
    requested_target: str = "auto",
    provider_status: Optional[Dict[str, Dict[str, Any]]] = None,
) -> Tuple[List[str], Dict[str, Any]]:
    """Return (ordered_provider_names, selection_meta) for local external run.

    Rules:
    - Explicit target (not auto): single-item order; reason=explicit_target.
    - Auto: rank confirmed brief cli_agent items vs task_text; keep only
      providers that are configured and not disabled; append default-order
      remainder for fallback; never a remote Worker.
    """
    requested = normalize_provider_name(requested_target or "auto") or "auto"
    enabled = enabled_provider_names(providers)
    status_map = provider_status if isinstance(provider_status, dict) else {}
    unavailable: List[str] = []
    if status_map:
        ready: List[str] = []
        for name in enabled:
            status = status_map.get(name) if isinstance(status_map.get(name), dict) else {}
            # Unknown/custom providers remain eligible because their command may
            # be an absolute path.  A positively-known missing built-in binary
            # is excluded before ranking so auto mode does not waste a launch.
            if status and status.get("callable") is False:
                unavailable.append(name)
                continue
            ready.append(name)
        enabled = ready

    if requested != "auto":
        meta = {
            "source": "explicit_target",
            "requested_target": requested,
            "resolved_order": [requested],
            "selected_target": requested,
            "selected_capability_id": _find_entry_id_for_target(brief_items, requested),
            "selection_reason": f"user requested target={requested}",
            "scores": [],
            "unavailable_targets": unavailable,
        }
        return [requested], meta

    if not enabled:
        meta = {
            "source": "default_provider_order",
            "requested_target": "auto",
            "resolved_order": [],
            "selected_target": "",
            "selected_capability_id": None,
            "selection_reason": "no enabled local providers",
            "scores": [],
            "unavailable_targets": unavailable,
        }
        return [], meta

    ranked = rank_cli_brief_items(
        task_text or "",
        list(brief_items or []),
        allowed_targets=enabled,
    )

    # Prefer brief ranking only when at least one item has a real match signal
    # beyond the base floor (score > 1), otherwise keep default provider order.
    strong = [row for row in ranked if int(row.get("score") or 0) > 1]
    order: List[str] = []
    scores_out: List[Dict[str, Any]] = []
    source = "default_provider_order"
    reason_parts: List[str] = []

    if strong:
        source = "capability_registry_brief"
        for row in strong:
            target = str(row.get("target") or "").strip().lower()
            if not target or target in order:
                continue
            if target not in enabled:
                continue
            order.append(target)
            scores_out.append(
                {
                    "target": target,
                    "entry_id": row.get("entry_id"),
                    "score": row.get("score"),
                    "preference_rank": row.get("preference_rank"),
                    "suitable_for": row.get("suitable_for"),
                }
            )
        if order:
            top = strong[0]
            reason_parts.append(
                f"brief match target={order[0]} entry={top.get('entry_id') or ''} "
                f"score={top.get('score')} preference_rank={top.get('preference_rank')}"
            )
            suitable = str(top.get("suitable_for") or "").strip()
            if suitable:
                reason_parts.append(f"suitable_for≈{suitable[:80]}")

    # Append remaining enabled providers in default order for unavailable fallback.
    for name in DEFAULT_PROVIDER_ORDER:
        if name in enabled and name not in order:
            order.append(name)
    for name in enabled:
        if name not in order:
            order.append(name)

    if not reason_parts:
        reason_parts.append(
            f"default order among enabled providers: {', '.join(order) or '(none)'}"
        )
        # Still surface weak/no-match scores for observability when brief existed.
        for row in ranked[:5]:
            scores_out.append(
                {
                    "target": row.get("target"),
                    "entry_id": row.get("entry_id"),
                    "score": row.get("score"),
                    "preference_rank": row.get("preference_rank"),
                    "suitable_for": row.get("suitable_for"),
                }
            )

    selected = order[0] if order else ""
    selected_id = None
    if scores_out:
        for row in scores_out:
            if str(row.get("target") or "") == selected:
                selected_id = row.get("entry_id")
                break
    if not selected_id:
        selected_id = _find_entry_id_for_target(brief_items, selected)

    meta = {
        "source": source,
        "requested_target": "auto",
        "resolved_order": list(order),
        "selected_target": selected,
        "selected_capability_id": selected_id,
        "selection_reason": "; ".join(reason_parts),
        "scores": scores_out,
        "unavailable_targets": unavailable,
    }
    return order, meta


def _find_entry_id_for_target(
    brief_items: Optional[Sequence[Dict[str, Any]]],
    target: str,
) -> Optional[str]:
    want = str(target or "").strip().lower()
    if not want:
        return None
    for item in brief_items or []:
        if not isinstance(item, dict):
            continue
        ref = item.get("ref") if isinstance(item.get("ref"), dict) else {}
        t = str(ref.get("target") or item.get("target") or "").strip().lower()
        if t == want:
            eid = str(item.get("id") or "").strip()
            return eid or None
    return None
