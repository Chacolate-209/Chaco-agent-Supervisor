"""Local CLI skill discovery, independent from remote-device transport."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, List

from server.app.core_tool.core.global_params import PROJECT_ROOT


def _bool(value: Any, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _int(value: Any, default: int, *, minimum: int = 0) -> int:
    try:
        return max(minimum, int(value))
    except (TypeError, ValueError):
        return max(minimum, default)


def _brief(value: Any, limit: int) -> str:
    text = " ".join(str(value or "").replace("\r", " ").replace("\n", " ").split())
    return text if len(text) <= limit else text[: max(0, limit - 3)].rstrip() + "..."


def _default_roots(provider_name: str) -> List[Path]:
    name = str(provider_name or "").strip().lower()
    roots = {
        "codex": [Path.home() / ".codex" / "skills"],
        "claude": [Path.home() / ".claude" / "skills"],
        "opencode": [Path.home() / ".opencode" / "skills"],
        "qwen": [Path.home() / ".qwen" / "skills"],
        "github_copilot": [Path.home() / ".copilot" / "skills"],
        "cursor_agent": [Path.home() / ".cursor" / "skills"],
        "kiro": [Path.home() / ".kiro" / "skills"],
    }
    return roots.get(name, [])


def _roots(value: Any, *, provider_name: str) -> List[Path]:
    if isinstance(value, str):
        raw = [part.strip() for part in value.replace("\r", "\n").replace(";", "\n").split("\n")]
    elif isinstance(value, (list, tuple, set)):
        raw = [str(part or "").strip() for part in value]
    else:
        raw = []
    result: List[Path] = []
    for item in raw:
        if not item:
            continue
        path = Path(os.path.expandvars(os.path.expanduser(item)))
        result.append(path if path.is_absolute() else Path(PROJECT_ROOT).resolve() / path)
    return result or _default_roots(provider_name)


def _read_skill(skill_dir: Path) -> Dict[str, str] | None:
    source = skill_dir / "SKILL.md"
    if not source.is_file():
        return None
    try:
        raw = source.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    title = ""
    summary = ""
    for raw_line in raw.splitlines()[:120]:
        line = raw_line.strip()
        if not line or line in {"---", "```"}:
            continue
        lowered = line.lower()
        if lowered.startswith("name:") and not title:
            title = line.split(":", 1)[1].strip().strip('"\'')
        elif lowered.startswith("description:") and not summary:
            summary = line.split(":", 1)[1].strip().strip('"\'')
        elif line.startswith("#") and not title:
            title = line.lstrip("#").strip()
        elif not summary and not line.startswith("#"):
            summary = line
    skill_id = str(skill_dir.name or "").strip()
    if not skill_id:
        return None
    return {"id": skill_id, "name": _brief(title or skill_id, 80), "summary": _brief(summary, 160), "source": "filesystem"}


def _scan(root: Path, *, include_system: bool, limit: int) -> List[Dict[str, str]]:
    try:
        root = root.expanduser().resolve()
    except OSError:
        root = root.expanduser()
    if limit <= 0 or not root.is_dir():
        return []
    candidates: List[Path] = [root] if (root / "SKILL.md").is_file() else []
    if not candidates:
        for child in sorted(root.iterdir(), key=lambda path: path.name.lower()):
            if not child.is_dir() or (child.name.startswith(".") and not include_system):
                continue
            if (child / "SKILL.md").is_file():
                candidates.append(child)
            else:
                candidates.extend(
                    grandchild
                    for grandchild in sorted(child.iterdir(), key=lambda path: path.name.lower())
                    if grandchild.is_dir() and (grandchild / "SKILL.md").is_file()
                )
            if len(candidates) >= limit:
                break
    return [brief for brief in (_read_skill(path) for path in candidates[:limit]) if brief]


def _manual(value: Any) -> List[Dict[str, str]]:
    result: List[Dict[str, str]] = []
    for item in value if isinstance(value, list) else []:
        if isinstance(item, dict):
            skill_id = str(item.get("id") or item.get("skill_id") or item.get("name") or "").strip()
            name = str(item.get("name") or item.get("title") or skill_id).strip()
            summary = str(item.get("summary") or item.get("description") or "").strip()
        else:
            skill_id = name = str(item or "").strip()
            summary = ""
        if skill_id:
            result.append({"id": _brief(skill_id, 80), "name": _brief(name, 80), "summary": _brief(summary, 160), "source": "config"})
    return result


def build_provider_skill_profiles(provider_name: str, provider_cfg: Dict[str, Any] | None) -> List[Dict[str, str]]:
    cfg = provider_cfg if isinstance(provider_cfg, dict) else {}
    scan_enabled = _bool(cfg.get("skillsScanEnabled", cfg.get("skills_scan_enabled")), True)
    include_system = _bool(cfg.get("skillsIncludeSystem", cfg.get("skills_include_system")), False)
    max_skills = _int(cfg.get("maxSkills") or cfg.get("max_skills"), 20)
    manual_value = cfg.get("skillProfiles") if isinstance(cfg.get("skillProfiles"), list) else cfg.get("manualSkills") if isinstance(cfg.get("manualSkills"), list) else cfg.get("skills")
    candidates = _manual(manual_value)
    if scan_enabled and max_skills:
        root_value = cfg.get("skillsPath", cfg.get("skills_path", cfg.get("skillsRoots", cfg.get("skills_roots"))))
        for root in _roots(root_value, provider_name=provider_name):
            candidates.extend(_scan(root, include_system=include_system, limit=max_skills))
            if len(candidates) >= max_skills:
                break
    result: List[Dict[str, str]] = []
    seen = set()
    for item in candidates:
        key = str(item.get("id") or item.get("name") or "").strip().lower()
        if not key or key in seen:
            continue
        seen.add(key)
        result.append(item)
        if len(result) >= max_skills:
            break
    return result


def summarize_skill_profiles(skills: List[Dict[str, str]] | None, *, limit: int = 5) -> str:
    names = [str(item.get("name") or item.get("id") or "").strip() for item in (skills or [])[:limit] if isinstance(item, dict)]
    names = [name for name in names if name]
    extra = max(0, len(skills or []) - len(names))
    return ", ".join(names) + (f" +{extra}" if extra else "")
