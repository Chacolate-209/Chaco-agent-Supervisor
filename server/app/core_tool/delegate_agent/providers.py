"""Canonical local agent CLI provider identifiers and display metadata."""

from __future__ import annotations

from typing import Any


LOCAL_CLI_PROVIDERS = (
    "codex",
    "claude",
    "opencode",
    "antigravity",
    "deepseek_harness",
    "qwen",
    "hermes",
)

DEFAULT_PROVIDER_ORDER = LOCAL_CLI_PROVIDERS

PROVIDER_LABELS = {
    "codex": "Codex",
    "claude": "Claude",
    "opencode": "OpenCode",
    "antigravity": "Antigravity",
    "deepseek_harness": "DeepSeek",
    "qwen": "Qwen Code",
    "hermes": "Hermes",
}

PROVIDER_ALIASES = {
    "dsh": "deepseek_harness",
    "deepseek": "deepseek_harness",
    "deepseek-harness": "deepseek_harness",
    "qwen-code": "qwen",
    "qwen_code": "qwen",
    "hermes-agent": "hermes",
}


def normalize_provider_id(value: Any) -> str:
    key = str(value or "").strip().lower()
    return PROVIDER_ALIASES.get(key, key)


def provider_label(value: Any) -> str:
    provider = normalize_provider_id(value)
    return PROVIDER_LABELS.get(provider, provider or "CLI")
