"""Discover model choices exposed by locally installed agent CLIs.

The catalog deliberately contains model identifiers only.  Credentials and
provider URLs from CLI/CC Switch configuration never leave the server.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List

try:
    import tomllib
except ImportError:  # pragma: no cover - Python < 3.11 fallback
    tomllib = None  # type: ignore[assignment]


_CLAUDE_ALIASES = (
    ("sonnet", "Sonnet"),
    ("opus", "Opus"),
    ("haiku", "Haiku"),
    ("fable", "Fable"),
)


def _read_json(path: Path) -> Dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return value if isinstance(value, dict) else {}


def _append_model(
    items: List[Dict[str, Any]],
    seen: set[str],
    value: Any,
    label: Any = "",
    *,
    mapped_to: str = "",
) -> None:
    model = str(value or "").strip()
    if not model or model in seen:
        return
    seen.add(model)
    display = str(label or model).strip() or model
    item: Dict[str, Any] = {"value": model, "label": display}
    if mapped_to:
        item["mapped_to"] = mapped_to
    items.append(item)


def _codex_catalog() -> Dict[str, Any]:
    home = Path.home() / ".codex"
    items: List[Dict[str, Any]] = []
    seen: set[str] = set()
    sources: List[str] = []

    cache = _read_json(home / "models_cache.json")
    models = cache.get("models") if isinstance(cache.get("models"), list) else []
    for model in models:
        if not isinstance(model, dict):
            continue
        slug = model.get("slug") or model.get("id") or model.get("model")
        _append_model(items, seen, slug, model.get("display_name") or model.get("name") or slug)
    if items:
        sources.append("Codex 本机缓存")

    switch_catalog = _read_json(home / "cc-switch-model-catalog.json")
    switch_models = switch_catalog.get("models") if isinstance(switch_catalog.get("models"), list) else []
    before = len(items)
    for model in switch_models:
        if not isinstance(model, dict):
            continue
        slug = model.get("slug") or model.get("id") or model.get("model")
        _append_model(items, seen, slug, model.get("display_name") or model.get("name") or slug)
    if len(items) > before:
        sources.append("CC Switch")

    inherited_model = ""
    provider_name = ""
    config_path = home / "config.toml"
    if tomllib is not None and config_path.is_file():
        try:
            config = tomllib.loads(config_path.read_text(encoding="utf-8"))
        except Exception:
            config = {}
        if isinstance(config, dict):
            inherited_model = str(config.get("model") or "").strip()
            provider_name = str(config.get("model_provider") or "").strip()
            _append_model(items, seen, inherited_model, inherited_model)

    return {
        "items": items,
        "source": " + ".join(sources) or "Codex 配置",
        "inherited_model": inherited_model,
        "third_party": bool(provider_name and provider_name not in {"openai", "official"}),
        "provider_hint": provider_name,
        "refreshable": False,
    }


def _claude_catalog() -> Dict[str, Any]:
    settings = _read_json(Path.home() / ".claude" / "settings.json")
    env = settings.get("env") if isinstance(settings.get("env"), dict) else {}
    items: List[Dict[str, Any]] = []
    seen: set[str] = set()
    base_url = str(env.get("ANTHROPIC_BASE_URL") or "").strip().lower()
    third_party = bool(base_url and "anthropic.com" not in base_url)
    mapping_keys = {
        "sonnet": "ANTHROPIC_DEFAULT_SONNET_MODEL",
        "opus": "ANTHROPIC_DEFAULT_OPUS_MODEL",
        "haiku": "ANTHROPIC_DEFAULT_HAIKU_MODEL",
    }
    for alias, title in _CLAUDE_ALIASES:
        if third_party and alias not in mapping_keys:
            continue
        mapped_to = str(env.get(mapping_keys.get(alias, "")) or "").strip()
        label = f"{title} → {mapped_to}" if mapped_to else title
        _append_model(items, seen, alias, label, mapped_to=mapped_to)

    # ANTHROPIC_MODEL is the runtime override; otherwise Claude Code follows
    # the model alias in settings.json.
    configured_model = str(env.get("ANTHROPIC_MODEL") or settings.get("model") or "").strip()
    inherited_model = configured_model
    inherited_model_label = configured_model
    if third_party:
        alias_by_model = {
            str(env.get(key) or "").strip(): alias
            for alias, key in mapping_keys.items()
            if str(env.get(key) or "").strip()
        }
        if configured_model in mapping_keys:
            inherited_model = configured_model
        elif configured_model in alias_by_model:
            inherited_model = alias_by_model[configured_model]
        elif configured_model:
            inherited_model = ""
        if inherited_model:
            title = dict(_CLAUDE_ALIASES).get(inherited_model, inherited_model.title())
            mapped_to = str(env.get(mapping_keys.get(inherited_model, "")) or "").strip()
            inherited_model_label = f"{title} 别名" + (f" → {mapped_to}" if mapped_to else "")
        else:
            inherited_model_label = "未识别的第三方模型别名"
    else:
        _append_model(items, seen, configured_model, configured_model)
    return {
        "items": items,
        "source": "Claude 设置 / CC Switch" if third_party else "Claude 本机设置",
        "inherited_model": inherited_model,
        "inherited_model_label": inherited_model_label,
        "third_party": third_party,
        "provider_hint": "CC Switch / 第三方端点" if third_party else "Anthropic",
        "refreshable": False,
        "alias_mode": True,
    }


def _parse_cli_model_lines(lines: Iterable[str]) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for raw_line in lines:
        line = str(raw_line or "").strip()
        lower_line = line.lower()
        if not line or lower_line.startswith(
            ("fetching ", "usage:", "error:", "active code page", "warn:", "info:")
        ):
            continue
        if "\t" in line:
            value, label = line.split("\t", 1)
        else:
            parts = line.split(maxsplit=1)
            value = parts[0]
            label = parts[1] if len(parts) > 1 else value
        if value.startswith(("-", "[")) or value.endswith(":"):
            continue
        _append_model(items, seen, value, label)
    return items


def _run_models_command(binary: str, *, timeout_sec: int = 18) -> tuple[List[Dict[str, Any]], str]:
    resolved = shutil.which(binary) or ""
    if not resolved:
        return [], f"未检测到 {binary}"
    creation_flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    try:
        completed = subprocess.run(
            [resolved, "models"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=max(3, int(timeout_sec)),
            creationflags=creation_flags,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return [], "模型目录刷新超时"
    except Exception as exc:
        return [], f"模型目录刷新失败：{exc}"
    text = "\n".join((completed.stdout or "", completed.stderr or ""))
    items = _parse_cli_model_lines(text.splitlines())
    if completed.returncode != 0 and not items:
        return [], "CLI 未返回可用模型"
    return items, ""


def _command_catalog(name: str, binary: str, *, refresh: bool) -> Dict[str, Any]:
    cache_dir = Path.home() / ".chaco" / "model_catalogs"
    cache_path = cache_dir / f"{name}.json"
    cached = _read_json(cache_path)
    cached_items = cached.get("items") if isinstance(cached.get("items"), list) else []

    items: List[Dict[str, Any]] = [item for item in cached_items if isinstance(item, dict)]
    warning = ""
    if refresh or not items:
        discovered, warning = _run_models_command(binary)
        if discovered:
            items = discovered
            try:
                cache_dir.mkdir(parents=True, exist_ok=True)
                cache_path.write_text(
                    json.dumps({"items": items, "updated_at": int(time.time())}, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
            except Exception:
                pass

    return {
        "items": items,
        "source": f"{name} CLI",
        "inherited_model": "",
        "third_party": False,
        "provider_hint": "",
        "refreshable": True,
        "warning": warning,
        "updated_at": cached.get("updated_at"),
    }


def discover_model_catalogs(*, refresh: bool = False) -> Dict[str, Dict[str, Any]]:
    """Return model choices without exposing any CLI credentials."""
    return {
        "codex": _codex_catalog(),
        "claude": _claude_catalog(),
        "opencode": _command_catalog("OpenCode", "opencode", refresh=refresh),
        "antigravity": _command_catalog("Antigravity", "agy", refresh=refresh),
        # DSH headless intentionally has no `--model` selector.  Its model and
        # provider are owned by the headless profile, so presenting guessed
        # model ids here would save a setting that the subprocess ignores.
        "deepseek_harness": {
            "items": [],
            "source": "DeepSeek Harness headless profile",
            "inherited_model": "",
            "third_party": False,
            "provider_hint": "",
            "refreshable": False,
            "profile_managed": True,
            "warning": "模型由 DeepSeek Harness 的 headless profile 管理。",
            "updated_at": None,
        },
        "qwen": {
            "items": [],
            "source": "Qwen Code 本机配置",
            "inherited_model": "",
            "third_party": False,
            "provider_hint": "",
            "refreshable": False,
            "warning": "可留空沿用 Qwen Code 当前模型，或直接填写 CLI 接受的模型标识。",
            "updated_at": None,
        },
        "github_copilot": {
            "items": [],
            "source": "GitHub Copilot 本机配置",
            "inherited_model": str(_read_json(Path.home() / ".copilot" / "settings.json").get("model") or ""),
            "third_party": False,
            "provider_hint": "GitHub Copilot",
            "refreshable": False,
            "warning": "可留空沿用 Copilot 当前模型，或填写 /model 中显示的模型标识。",
            "updated_at": None,
        },
        "cursor_agent": {
            "items": [],
            "source": "Cursor Agent 本机配置",
            "inherited_model": "",
            "third_party": False,
            "provider_hint": "Cursor",
            "refreshable": False,
            "warning": "可留空沿用 Cursor Agent 当前模型，或填写 CLI 接受的模型标识。",
            "updated_at": None,
        },
        "kiro": {
            "items": [],
            "source": "Kiro CLI 本机配置",
            "inherited_model": "",
            "third_party": False,
            "provider_hint": "Kiro",
            "refreshable": False,
            "warning": "可留空沿用 Kiro 当前模型，或填写 Kiro 模型 ID。",
            "updated_at": None,
        },
    }
