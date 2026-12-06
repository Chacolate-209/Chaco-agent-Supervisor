"""Small global cache of CLI-specific abilities observed during consultation.

This is *not* a capability declaration and not a replacement for the work
profile.  It remembers what a CLI recently said it could do for a concrete task
(plugins/tools such as computer control, image generation, 3D drawing), so the
supervisor can see a short, time-bounded hint without re-consulting every turn.
A missing hint never means "cannot do it".
"""

from __future__ import annotations

import json
import re
import threading
import unicodedata
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

MAX_ENTRIES_PER_PROVIDER = 8
MAX_ABILITIES_PER_ENTRY = 6
MAX_ABILITY_CHARS = 120
MAX_PROMPT_ITEMS = 8
MAX_PROMPT_ITEM_CHARS = 48

# Generic capabilities every CLI has.  They are rejected at consultation intake
# so they never occupy a "special ability" slot.
GENERIC_ABILITY_PATTERNS = (
    "读取文件",
    "写入文件",
    "读写文件",
    "读文件",
    "写文件",
    "文件读取",
    "文件写入",
    "文件读写",
    "文件操作",
    "文件系统",
    "read file",
    "write file",
    "file read",
    "file write",
    "file system",
    "file ops",
    "运行命令",
    "执行命令",
    "命令行",
    "终端",
    "shell",
    "terminal",
    "command line",
    "run command",
    "网页搜索",
    "网络搜索",
    "联网搜索",
    "搜索网页",
    "web search",
    "web_search",
    "internet search",
    "search the web",
)
GENERIC_KEYS = {
    "file_read",
    "file_write",
    "file_system",
    "file_ops",
    "shell",
    "terminal",
    "command",
    "web_search",
    "internet_search",
}

from server.app.core_tool.delegate_agent.ability_aliases import ABILITY_ALIASES

_CACHE_LOCK = threading.RLock()


def _cache_path() -> Path:
    from server.app.core_tool.core.global_params import DATA_PATH

    return Path(DATA_PATH) / "capability_cache" / "special_abilities.json"


def _read(path: Path) -> Dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _write(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def _normalize(value: Any) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).strip().lower()
    return re.sub(r"\s+", " ", text)


_ALIAS_INDEX: Dict[str, str] = {
    re.sub(r"\s+", "", _normalize(alias)): key
    for key, aliases in ABILITY_ALIASES.items()
    for alias in aliases
}


def _split_ability(value: Any) -> tuple[str, str]:
    if isinstance(value, dict):
        name = str(value.get("name") or value.get("ability") or "").strip()
        note = str(value.get("note") or value.get("description") or "").strip()
        return name, note
    text = str(value or "").strip().lstrip("-*•").strip()
    for separator in ("：", ":"):
        if separator in text:
            name, note = text.split(separator, 1)
            return name.strip(), note.strip()
    return text, ""


def _ability_key(name: str) -> str:
    compact = re.sub(r"\s+", "", _normalize(name))
    key = _ALIAS_INDEX.get(compact)
    if key:
        return key
    slug = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "_", compact).strip("_")
    return slug or compact


def _is_generic(name: str, note: str = "") -> bool:
    key = _ability_key(name)
    if key in GENERIC_KEYS:
        return True
    text = f"{_normalize(name)} {_normalize(note)}"
    return any(pattern in text for pattern in GENERIC_ABILITY_PATTERNS)


def _clean_ability(value: Any) -> Optional[str]:
    name, note = _split_ability(value)
    if not name or _is_generic(name, note):
        return None
    text = f"{name}：{note}" if note else name
    return text[:MAX_ABILITY_CHARS]


def _tokens(text: str) -> set[str]:
    normalized = _normalize(text)
    result = set(re.findall(r"[a-z0-9_]{2,}", normalized))
    for run in re.findall(r"[\u4e00-\u9fff]+", normalized):
        for size in (2, 3):
            for index in range(0, max(0, len(run) - size + 1)):
                result.add(run[index : index + size])
    return result


def record(
    provider: str,
    task: str,
    abilities: Iterable[Any],
    *,
    source: str = "consultation",
    consultation_id: str = "",
    at: Optional[str] = None,
    path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Append one consultation observation and trim the per-CLI history."""
    provider_name = str(provider or "").strip().lower()
    if not provider_name:
        return {}
    cleaned: List[str] = []
    seen: set[str] = set()
    for item in abilities or []:
        text = _clean_ability(item)
        if not text:
            continue
        key = _ability_key(_split_ability(text)[0])
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(text)
        if len(cleaned) >= MAX_ABILITIES_PER_ENTRY:
            break
    if not cleaned:
        return {}

    target = Path(path) if path is not None else _cache_path()
    entry = {
        "at": str(at or datetime.now(timezone.utc).isoformat(timespec="seconds")),
        "task": str(task or "").strip()[:300],
        "abilities": cleaned,
        "source": str(source or "consultation")[:60],
        "consultation_id": str(consultation_id or "")[:80],
    }
    with _CACHE_LOCK:
        payload = _read(target)
        providers = payload.get("providers")
        if not isinstance(providers, dict):
            providers = {}
        rows = providers.get(provider_name)
        if not isinstance(rows, list):
            rows = []
        if rows and rows[-1].get("abilities") == cleaned and rows[-1].get("task") == entry["task"]:
            return dict(rows[-1])
        rows.append(entry)
        providers[provider_name] = rows[-MAX_ENTRIES_PER_PROVIDER:]
        payload["version"] = 1
        payload["providers"] = providers
        _write(target, payload)
    return entry


def recent(
    provider: str,
    *,
    limit: int = MAX_ENTRIES_PER_PROVIDER,
    path: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    target = Path(path) if path is not None else _cache_path()
    with _CACHE_LOCK:
        payload = _read(target)
    providers = payload.get("providers") if isinstance(payload, dict) else {}
    rows = providers.get(str(provider or "").strip().lower()) if isinstance(providers, dict) else []
    if not isinstance(rows, list):
        return []
    return [dict(item) for item in rows[-max(1, int(limit)) :] if isinstance(item, dict)]


def _aggregate(provider: str, *, path: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Flatten the recent records into one deduped tool list (oldest first)."""
    tools: Dict[str, Dict[str, Any]] = {}
    for entry in recent(provider, limit=MAX_ENTRIES_PER_PROVIDER, path=path):
        at = str(entry.get("at") or "")
        task = str(entry.get("task") or "")[:300]
        for raw in entry.get("abilities") or []:
            name, note = _split_ability(raw)
            if not name or _is_generic(name, note):
                continue
            key = _ability_key(name)
            item = tools.setdefault(
                key,
                {
                    "key": key,
                    "name": name[:40] or key,
                    "note": "",
                    "count": 0,
                    "first_seen": at,
                    "last_seen": at,
                    "tasks": [],
                },
            )
            item["count"] += 1
            item["last_seen"] = max(str(item.get("last_seen") or ""), at)
            if note:
                item["note"] = note[:80]
            if task and task not in item["tasks"]:
                item["tasks"] = (item["tasks"] + [task])[-3:]
    return list(tools.values())


def ranked_tools(
    provider: str,
    task_text: str = "",
    *,
    limit: int = MAX_PROMPT_ITEMS,
    path: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    """Return tools ordered by task relevance, then recency."""
    tools = _aggregate(provider, path=path)
    if not tools:
        return []
    task = _normalize(task_text)
    task_tokens = _tokens(task)
    for item in tools:
        name = _normalize(item.get("name") or "")
        note = _normalize(item.get("note") or "")
        score = 0
        if name and len(name) >= 2 and name in task:
            score += 8
        score += len(task_tokens & _tokens(name)) * 2
        score += len(task_tokens & _tokens(note))
        item["_score"] = score
    # Stable sort: recency first, then score (relevant first) when any score exists.
    tools.sort(key=lambda item: (str(item.get("last_seen") or ""), int(item.get("count") or 0), str(item.get("name") or "")), reverse=True)
    if any(int(item.get("_score") or 0) > 0 for item in tools):
        tools.sort(key=lambda item: -int(item.get("_score") or 0))
    for item in tools:
        item.pop("_score", None)
    return tools[: max(1, int(limit))]


def short_labels(
    provider: str,
    task_text: str = "",
    *,
    limit: int = MAX_PROMPT_ITEMS,
    path: Optional[Path] = None,
) -> List[str]:
    labels: List[str] = []
    for item in ranked_tools(provider, task_text, limit=limit, path=path):
        name = str(item.get("name") or "").strip()
        note = str(item.get("note") or "").strip()
        text = f"{name}：{note}" if note else name
        text = text.strip()
        if len(text) > MAX_PROMPT_ITEM_CHARS:
            text = text[: MAX_PROMPT_ITEM_CHARS - 1].rstrip() + "…"
        if text:
            labels.append(text)
    return labels


def render_ranked(
    provider: str,
    task_text: str = "",
    *,
    limit: int = MAX_PROMPT_ITEMS,
    path: Optional[Path] = None,
) -> str:
    return "、".join(short_labels(provider, task_text, limit=limit, path=path))


# Backwards-compatible helpers for callers that only need names.
def recent_names(provider: str, *, limit: int = MAX_PROMPT_ITEMS, path: Optional[Path] = None) -> List[str]:
    return [str(item.get("name") or "") for item in ranked_tools(provider, "", limit=limit, path=path)]


def render_recent(provider: str, *, limit: int = MAX_PROMPT_ITEMS, path: Optional[Path] = None) -> str:
    return render_ranked(provider, "", limit=limit, path=path)


__all__ = [
    "MAX_ENTRIES_PER_PROVIDER",
    "MAX_PROMPT_ITEMS",
    "recent",
    "recent_names",
    "record",
    "render_ranked",
    "render_recent",
    "ranked_tools",
    "short_labels",
]
