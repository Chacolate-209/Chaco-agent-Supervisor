from __future__ import annotations

"""Copy skill packages from the Chaco warehouse into a work-dir skills/ folder.

No skill_id binding: skills are files. Execution prompts list imported paths.
"""

import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from server.app.core_tool.file.chaco_file_manager import chaco_manager

IMPORTED_MANIFEST = ".imported_skills.json"
SKILLS_DIRNAME = "skills"


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _safe_name(value: str) -> str:
    raw = re.sub(r"[^A-Za-z0-9_.\u4e00-\u9fff-]+", "-", str(value or "").strip()).strip("-._")
    return (raw[:80] or "skill")


def chaco_root() -> Path:
    return Path(chaco_manager.chaco_folder).resolve()


def resolve_chaco_source(source_path: str) -> Path:
    """Resolve a warehouse-relative or absolute path inside data/chaco."""
    raw = str(source_path or "").strip().replace("\\", "/")
    if not raw:
        raise ValueError("source_path is required")
    root = chaco_root()
    cand = Path(raw).expanduser()
    if not cand.is_absolute():
        cand = (root / raw.lstrip("./")).resolve()
    else:
        cand = cand.resolve()
    try:
        cand.relative_to(root)
    except Exception as exc:
        raise ValueError("source_path must be inside the system file warehouse") from exc
    if not cand.exists():
        raise FileNotFoundError(f"source not found: {cand}")
    return cand


def find_skill_root(source: Path) -> Path:
    """Return directory that contains SKILL.md (source dir or nearest parent/child)."""
    if source.is_file():
        if source.name.upper() == "SKILL.MD" or source.suffix.lower() == ".md":
            return source.parent
        raise ValueError("source file must be SKILL.md or a skill directory")
    if (source / "SKILL.md").is_file():
        return source
    # one-level children
    for child in sorted(source.iterdir()):
        if child.is_dir() and (child / "SKILL.md").is_file():
            return child
    raise ValueError("SKILL.md not found under source_path")


def skills_dir_for(work_dir: Path | str) -> Path:
    root = Path(work_dir).expanduser().resolve()
    path = root / SKILLS_DIRNAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def manifest_path(work_dir: Path | str) -> Path:
    return Path(work_dir).expanduser().resolve() / IMPORTED_MANIFEST


def load_imported_manifest(work_dir: Path | str) -> Dict[str, Any]:
    path = manifest_path(work_dir)
    if not path.is_file():
        return {"items": [], "updated_at": ""}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {"items": [], "updated_at": ""}
    if not isinstance(data, dict):
        return {"items": [], "updated_at": ""}
    items = data.get("items") if isinstance(data.get("items"), list) else []
    return {"items": items, "updated_at": str(data.get("updated_at") or "")}


def save_imported_manifest(work_dir: Path | str, items: Sequence[Dict[str, Any]]) -> Path:
    path = manifest_path(work_dir)
    payload = {"items": list(items), "updated_at": _now()}
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def list_skill_md_paths(work_dir: Path | str) -> List[Dict[str, str]]:
    """Scan work_dir/skills/**/SKILL.md for prompt injection."""
    root = Path(work_dir).expanduser().resolve()
    skills = skills_dir_for(root)
    out: List[Dict[str, str]] = []
    if not skills.is_dir():
        return out
    for skill_md in sorted(skills.rglob("SKILL.md")):
        try:
            rel = skill_md.relative_to(root).as_posix()
            folder = skill_md.parent.relative_to(root).as_posix()
        except Exception:
            continue
        out.append(
            {
                "name": skill_md.parent.name,
                "skill_md": rel,
                "folder": folder,
            }
        )
    return out


def _parse_skill_frontmatter(skill_md: Path) -> Dict[str, str]:
    """Best-effort YAML frontmatter name/description from SKILL.md."""
    name = ""
    description = ""
    try:
        text = skill_md.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return {"name": name, "description": description}
    if not text.lstrip().startswith("---"):
        return {"name": name, "description": description}
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {"name": name, "description": description}
    block = parts[1]
    for line in block.splitlines():
        raw = line.strip()
        if not raw or raw.startswith("#") or ":" not in raw:
            continue
        key, _, value = raw.partition(":")
        key = key.strip().lower()
        value = value.strip().strip("\"'")
        if key == "name" and not name:
            name = value
        elif key == "description" and not description:
            description = value
    return {"name": name, "description": description}


def list_warehouse_skill_packages(
    *,
    work_dir: Path | str | None = None,
) -> List[Dict[str, Any]]:
    """List skill packages under source_hub/skills (warehouse catalog for chat import)."""
    root = chaco_root()
    hubs = [root / "skills", root / "source_hub" / "skills"]
    imported_names: set[str] = set()
    if work_dir:
        for row in list_skill_md_paths(work_dir):
            imported_names.add(str(row.get("name") or "").strip())

    out: List[Dict[str, Any]] = []

    # Prefer directories that directly contain SKILL.md; also accept one nested level.
    seen: set[str] = set()
    candidates: List[Path] = []
    for hub in hubs:
        if not hub.is_dir():
            continue
        for child in sorted(hub.iterdir()):
            if not child.is_dir():
                continue
            if (child / "SKILL.md").is_file() or (child / "skill.md").is_file():
                candidates.append(child)
                continue
            for nested in sorted(child.iterdir()):
                if nested.is_dir() and (
                    (nested / "SKILL.md").is_file() or (nested / "skill.md").is_file()
                ):
                    candidates.append(nested)

    for folder in candidates:
        skill_md = folder / "SKILL.md"
        if not skill_md.is_file():
            skill_md = folder / "skill.md"
        if not skill_md.is_file():
            continue
        try:
            rel = folder.relative_to(root).as_posix()
            skill_md_rel = skill_md.relative_to(root).as_posix()
        except Exception:
            continue
        if rel in seen:
            continue
        seen.add(rel)
        meta = _parse_skill_frontmatter(skill_md)
        folder_name = folder.name
        display = str(meta.get("name") or "").strip() or folder_name
        out.append(
            {
                "name": folder_name,
                "display_name": display,
                "description": str(meta.get("description") or "").strip(),
                "source_path": rel,
                "skill_md": skill_md_rel,
                "imported": folder_name in imported_names,
            }
        )
    return out


def import_skills_to_work_dir(
    *,
    source_paths: Sequence[str],
    work_dir: Path | str,
) -> Dict[str, Any]:
    """Copy multiple warehouse skill packages into work_dir/skills/."""
    imported: List[Dict[str, Any]] = []
    errors: List[Dict[str, str]] = []
    for raw in source_paths:
        path = str(raw or "").strip()
        if not path:
            continue
        try:
            imported.append(import_skill_to_work_dir(source_path=path, work_dir=work_dir))
        except Exception as exc:
            errors.append({"source_path": path, "error": str(exc)})
    return {
        "ok": not errors,
        "imported": imported,
        "errors": errors,
        "count": len(imported),
        "prompt_block": build_imported_skills_prompt_block(work_dir),
    }


def build_imported_skills_prompt_block(work_dir: Path | str) -> str:
    rows = list_skill_md_paths(work_dir)
    if not rows:
        return ""
    lines = [
        "## 用户导入的 Skills（工作区文件）",
        "用户已将 Skill 包复制到当前工作目录。请先阅读对应 SKILL.md，再按其流程用现有文件/shell 工具完成任务。",
        "不要假设存在 `skill---` 专用工具或全局 skill_id 绑定。",
        "",
    ]
    for row in rows:
        lines.append(f"- `{row['skill_md']}`（目录 `{row['folder']}`）")
    lines.append("")
    return "\n".join(lines)


def import_skill_to_work_dir(
    *,
    source_path: str,
    work_dir: Path | str,
    dest_name: str = "",
) -> Dict[str, Any]:
    """Copy a warehouse skill package into work_dir/skills/<name>/."""
    src = resolve_chaco_source(source_path)
    skill_root = find_skill_root(src)
    work = Path(work_dir).expanduser().resolve()
    work.mkdir(parents=True, exist_ok=True)
    dest_skills = skills_dir_for(work)
    name = _safe_name(dest_name or skill_root.name)
    dest = dest_skills / name
    if dest.exists():
        shutil.rmtree(dest)
    if skill_root.is_file():
        dest.mkdir(parents=True, exist_ok=True)
        target_md = dest / "SKILL.md"
        shutil.copy2(skill_root, target_md)
    else:
        shutil.copytree(skill_root, dest)

    skill_md = dest / "SKILL.md"
    if not skill_md.is_file():
        # allow lowercase
        alt = dest / "skill.md"
        if alt.is_file():
            alt.rename(skill_md)
    if not skill_md.is_file():
        raise ValueError("copy finished but SKILL.md missing in destination")

    try:
        dest_rel = dest.relative_to(work).as_posix()
        skill_md_rel = skill_md.relative_to(work).as_posix()
        source_rel = skill_root.relative_to(chaco_root()).as_posix()
    except Exception:
        dest_rel = str(dest)
        skill_md_rel = str(skill_md)
        source_rel = str(skill_root)

    entry = {
        "name": name,
        "source_path": source_rel,
        "dest_path": dest_rel,
        "skill_md": skill_md_rel,
        "imported_at": _now(),
    }
    manifest = load_imported_manifest(work)
    items = [x for x in manifest.get("items") or [] if isinstance(x, dict) and x.get("name") != name]
    items.append(entry)
    save_imported_manifest(work, items)

    file_count = sum(1 for p in dest.rglob("*") if p.is_file())
    return {
        "ok": True,
        "name": name,
        "work_dir": str(work),
        "dest_path": dest_rel,
        "skill_md": skill_md_rel,
        "source_path": source_rel,
        "file_count": file_count,
        "manifest": str(manifest_path(work)),
        "prompt_block": build_imported_skills_prompt_block(work),
    }


def resolve_import_work_dir(
    *,
    target_context: str,
    agent_id: str = "",
    conversation_id: str = "",
) -> Path:
    """Pick destination work_dir from execution context."""
    ctx = str(target_context or "temp").strip().lower()
    root = chaco_root()

    if ctx in {"temp", "current_work", "staging", "workspace", "warehouse", "chaco"}:
        return root / "temp"

    if ctx in {"workbench", "agent"}:
        aid = str(agent_id or "").strip()
        if not aid:
            raise ValueError("agent_id is required for workbench import")
        from server.app.core_tool.agent_workbench.service import agent_workbench_service

        skills = agent_workbench_service.agent_skills_dir(aid)
        return skills.parent

    if ctx in {"intact", "task", "session"}:
        # Session-scoped folder under temp staging when no dedicated task site.
        cid = str(conversation_id or "").strip() or "default"
        safe = _safe_name(cid)
        path = root / "temp" / "intact_skills" / safe
        path.mkdir(parents=True, exist_ok=True)
        return path

    raise ValueError(f"unsupported target_context: {target_context}")
