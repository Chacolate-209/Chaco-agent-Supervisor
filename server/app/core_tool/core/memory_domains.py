"""Canonical memory-domain values used across extraction and retrieval.

The product now has three unambiguous domains:

``event``       something that happened (personal or project execution)
``preference``  a durable user preference, constraint, routine or aversion
``resource``    a pointer to material worth finding again

The old ``life`` and ``work`` names are accepted only as input aliases so old
rows and old model output can be read while the store is migrated.
"""

from __future__ import annotations

from typing import Any

DOMAIN_EVENT = "event"
DOMAIN_PREFERENCE = "preference"
DOMAIN_RESOURCE = "resource"

VALID_DOMAINS = {DOMAIN_EVENT, DOMAIN_PREFERENCE, DOMAIN_RESOURCE}

LEGACY_DOMAIN_ALIASES = {
    "life": DOMAIN_EVENT,
    "生活": DOMAIN_EVENT,
    "personal": DOMAIN_EVENT,
    "event": DOMAIN_EVENT,
    "事件": DOMAIN_EVENT,
    "work": DOMAIN_PREFERENCE,
    "工作": DOMAIN_PREFERENCE,
    "preference": DOMAIN_PREFERENCE,
    "偏好": DOMAIN_PREFERENCE,
    "resource": DOMAIN_RESOURCE,
    "资料": DOMAIN_RESOURCE,
}

PREFERENCE_ROLES = {"preference", "constraint", "routine", "aversion", "practice"}


def normalize_domain(value: Any, *, default: str = "") -> str:
    """Return a canonical domain or ``default`` for unknown/empty input."""
    text = str(value or "").strip().lower()
    if text in VALID_DOMAINS:
        return text
    return LEGACY_DOMAIN_ALIASES.get(text, default)


def is_event(value: Any) -> bool:
    return normalize_domain(value) == DOMAIN_EVENT


def is_preference(value: Any) -> bool:
    return normalize_domain(value) == DOMAIN_PREFERENCE

# Stable second-level classification used by retrieval filters.  ``memory_role``
# remains as a legacy compatibility field, but new facts carry this explicitly.
SUBCATEGORY_EVENT = "event"
SUBCATEGORY_PLAN = "plan"
SUBCATEGORY_TEMPORARY_STATE = "temporary_state"
SUBCATEGORY_PERSON_CONTEXT = "person_context"
SUBCATEGORY_PROJECT_EVENT = "project_event"
SUBCATEGORY_PREFERENCE = "preference"
SUBCATEGORY_CONSTRAINT = "constraint"
SUBCATEGORY_ROUTINE = "routine"
SUBCATEGORY_AVERSION = "aversion"
SUBCATEGORY_GOAL = "goal"
SUBCATEGORY_PRACTICE = "practice"
SUBCATEGORY_RESOURCE = "resource"

SUBCATEGORIES_BY_DOMAIN = {
    DOMAIN_EVENT: {
        SUBCATEGORY_EVENT,
        SUBCATEGORY_PLAN,
        SUBCATEGORY_TEMPORARY_STATE,
        SUBCATEGORY_PERSON_CONTEXT,
        SUBCATEGORY_PROJECT_EVENT,
    },
    DOMAIN_PREFERENCE: {
        SUBCATEGORY_PREFERENCE,
        SUBCATEGORY_CONSTRAINT,
        SUBCATEGORY_ROUTINE,
        SUBCATEGORY_AVERSION,
        SUBCATEGORY_GOAL,
        SUBCATEGORY_PRACTICE,
    },
    DOMAIN_RESOURCE: {SUBCATEGORY_RESOURCE},
}

ALL_SUBCATEGORIES = set().union(*SUBCATEGORIES_BY_DOMAIN.values())

DEFAULT_SUBCATEGORY_BY_DOMAIN = {
    DOMAIN_EVENT: SUBCATEGORY_EVENT,
    DOMAIN_PREFERENCE: SUBCATEGORY_PREFERENCE,
    DOMAIN_RESOURCE: SUBCATEGORY_RESOURCE,
}


def normalize_subcategory(value: Any, *, domain: str = "") -> str:
    """Return a known subcategory, or the domain default, or ``""``."""
    text = str(value or "").strip().lower().replace("-", "_").replace(" ", "_")
    normalized_domain = normalize_domain(domain)
    aliases = {
        "state": SUBCATEGORY_TEMPORARY_STATE,
        "temporary": SUBCATEGORY_TEMPORARY_STATE,
        "person": SUBCATEGORY_PERSON_CONTEXT,
        "habit": SUBCATEGORY_ROUTINE,
        "objective": SUBCATEGORY_GOAL,
        "requirement": SUBCATEGORY_CONSTRAINT,
    }
    text = aliases.get(text, text)
    if normalized_domain:
        allowed = SUBCATEGORIES_BY_DOMAIN.get(normalized_domain, set())
        if text in allowed:
            return text
        return DEFAULT_SUBCATEGORY_BY_DOMAIN.get(normalized_domain, "")
    return text if text in ALL_SUBCATEGORIES else ""


def default_subcategory(domain: Any) -> str:
    return DEFAULT_SUBCATEGORY_BY_DOMAIN.get(normalize_domain(domain), "")
