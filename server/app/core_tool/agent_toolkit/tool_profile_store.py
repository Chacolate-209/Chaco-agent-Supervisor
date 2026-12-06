from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from server.app.core_tool.core.global_params import DATA_PATH


TOOL_PROFILE_ROOT = Path(DATA_PATH).resolve() / "tool_profiles"


def _normalize_text(value: Any) -> str:
    return str(value or "").strip()


def _normalize_slug(value: Any, *, fallback: str) -> str:
    text = _normalize_text(value)
    if not text:
        return fallback
    text = re.sub(r"[^a-zA-Z0-9_.-]+", "-", text).strip("-")
    return text or fallback


def _parse_frontmatter(markdown: str) -> Dict[str, Any]:
    text = str(markdown or "")
    if not text.startswith("---"):
        return {}
    match = re.match(r"^---\s*\n(.*?)\n---\s*(?:\n|$)", text, flags=re.DOTALL)
    if not match:
        return {}
    block = match.group(1)
    try:
        import yaml

        payload = yaml.safe_load(block)
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _extract_body(markdown: str) -> str:
    text = str(markdown or "")
    if not text.startswith("---"):
        return text.strip()
    match = re.match(r"^---\s*\n.*?\n---\s*\n?(.*)$", text, flags=re.DOTALL)
    if not match:
        return text.strip()
    return str(match.group(1) or "").strip()


def _first_nonempty_line(text: str) -> str:
    for line in str(text or "").splitlines():
        value = line.strip()
        if value:
            return value
    return ""


def _profile_file(tool_name: str, profile_id: str) -> Path:
    return TOOL_PROFILE_ROOT / tool_name / profile_id / "SKILL.md"


def _normalize_profile_defaults(
    defaults: Any,
) -> Dict[str, Any]:
    return dict(defaults) if isinstance(defaults, dict) else {}


def _serialize_profile_markdown(
    *,
    tool_name: str,
    profile_id: str,
    title: str,
    description: str,
    defaults: Dict[str, Any],
    editable: bool,
    body: str,
) -> str:
    try:
        import yaml

        frontmatter = yaml.safe_dump(
            {
                "profile_id": profile_id,
                "tool_name": tool_name,
                "title": title,
                "description": description,
                "editable": bool(editable),
                "defaults": defaults or {},
            },
            allow_unicode=True,
            sort_keys=False,
        ).strip()
    except Exception:
        frontmatter = (
            f"profile_id: {profile_id}\n"
            f"tool_name: {tool_name}\n"
            f"title: {title}\n"
            f"description: {description}\n"
            f"editable: {str(bool(editable)).lower()}\n"
            "defaults: {}\n"
        ).strip()
    body_text = str(body or "").strip()
    return f"---\n{frontmatter}\n---\n\n{body_text}\n"


def _load_profile_from_file(path: Path) -> Optional[Dict[str, Any]]:
    if not path.exists() or not path.is_file():
        return None
    try:
        text = path.read_text(encoding="utf-8")
    except Exception:
        return None

    frontmatter = _parse_frontmatter(text)
    body = _extract_body(text)
    tool_name = _normalize_slug(frontmatter.get("tool_name") or path.parent.parent.name, fallback=path.parent.parent.name)
    profile_id = _normalize_slug(frontmatter.get("profile_id") or path.parent.name, fallback=path.parent.name)
    defaults = _normalize_profile_defaults(frontmatter.get("defaults"))
    description = _normalize_text(frontmatter.get("description")) or _first_nonempty_line(body)
    title = _normalize_text(frontmatter.get("title")) or profile_id

    return {
        "tool_name": tool_name,
        "profile_id": profile_id,
        "title": title,
        "description": description,
        "editable": bool(frontmatter.get("editable", True)),
        "defaults": dict(defaults),
        "prompt_text": body,
        "path": str(path.resolve()),
        "prompt_preview": body[:240].strip(),
    }


def list_tool_profiles(tool_name: Optional[str] = None) -> List[Dict[str, Any]]:
    root = TOOL_PROFILE_ROOT
    if not root.exists():
        return []

    tool_dirs: List[Path]
    if tool_name:
        tool_dir = root / _normalize_slug(tool_name, fallback=str(tool_name or "").strip() or "tool")
        tool_dirs = [tool_dir] if tool_dir.exists() else []
    else:
        tool_dirs = [item for item in root.iterdir() if item.is_dir()]

    out: List[Dict[str, Any]] = []
    for tool_dir in sorted(tool_dirs, key=lambda item: item.name):
        for profile_dir in sorted([item for item in tool_dir.iterdir() if item.is_dir()], key=lambda item: item.name):
            loaded = _load_profile_from_file(profile_dir / "SKILL.md")
            if loaded:
                out.append(loaded)
    return out


def list_tool_profile_summaries(tool_name: str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for item in list_tool_profiles(tool_name):
        out.append(
            {
                "tool_name": item["tool_name"],
                "profile_id": item["profile_id"],
                "title": item["title"],
                "description": item["description"],
                "editable": item["editable"],
                "defaults": dict(item.get("defaults") or {}),
                "path": item.get("path") or "",
                "prompt_preview": item.get("prompt_preview") or "",
            }
        )
    return out


def get_tool_profile(tool_name: str, profile_id: str) -> Optional[Dict[str, Any]]:
    normalized_tool_name = _normalize_slug(tool_name, fallback="tool")
    normalized_profile_id = _normalize_slug(profile_id, fallback="default")
    return _load_profile_from_file(_profile_file(normalized_tool_name, normalized_profile_id))


def upsert_tool_profile(
    *,
    tool_name: str,
    profile_id: str,
    title: str,
    description: str,
    defaults: Dict[str, Any],
    editable: bool,
    prompt_text: str,
) -> Dict[str, Any]:
    normalized_tool_name = _normalize_slug(tool_name, fallback="tool")
    normalized_profile_id = _normalize_slug(profile_id, fallback="default")
    path = _profile_file(normalized_tool_name, normalized_profile_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    markdown = _serialize_profile_markdown(
        tool_name=normalized_tool_name,
        profile_id=normalized_profile_id,
        title=_normalize_text(title) or normalized_profile_id,
        description=_normalize_text(description),
        defaults=_normalize_profile_defaults(dict(defaults or {})),
        editable=bool(editable),
        body=str(prompt_text or "").strip(),
    )
    path.write_text(markdown, encoding="utf-8")
    loaded = _load_profile_from_file(path)
    if not loaded:
        raise RuntimeError("failed to load saved tool profile")
    return loaded
