"""Conversation-scoped skills stored under ``<workspace>/.chaco/skills``.

Skills are imported per conversation and handed to a CLI only for the turn the
user attached them to.  No global/temp skill store and no automatic matching.
"""
from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

CHACO_DIR = ".chaco"
SKILLS_DIR = "skills"
MANIFEST = "manifest.json"


def conversation_skills_root(conversation_id: str) -> Path:
    from server.app.core_tool.delegate_agent.agent_threads import conversation_agent_store

    cid = str(conversation_id or "").strip()
    if not cid:
        raise ValueError("conversation_id is required")
    workspace = str(conversation_agent_store.get_conversation_workspace(cid) or "").strip()
    if not workspace:
        workspace = str(
            (conversation_agent_store.ensure_conversation_workspace(cid) or {}).get("workspace_dir")
            or ""
        ).strip()
    if not workspace:
        raise ValueError("conversation workspace is not configured")
    root = Path(workspace).expanduser().resolve() / CHACO_DIR / SKILLS_DIR
    root.mkdir(parents=True, exist_ok=True)
    return root


def _manifest_path(root: Path) -> Path:
    return root / MANIFEST


def _load_manifest(root: Path) -> Dict[str, Any]:
    path = _manifest_path(root)
    if not path.is_file():
        return {"skills": {}, "delivered": {}}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {"skills": {}, "delivered": {}}
    if not isinstance(payload, dict):
        return {"skills": {}, "delivered": {}}
    payload.setdefault("skills", {})
    payload.setdefault("delivered", {})
    return payload


def _save_manifest(root: Path, payload: Dict[str, Any]) -> None:
    path = _manifest_path(root)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def list_conversation_skills(conversation_id: str) -> List[Dict[str, Any]]:
    root = conversation_skills_root(conversation_id)
    manifest = _load_manifest(root)
    rows: List[Dict[str, Any]] = []
    for skill_dir in sorted(root.iterdir(), key=lambda item: item.name):
        if not skill_dir.is_dir():
            continue
        skill_md = skill_dir / "SKILL.md"
        if not skill_md.is_file():
            continue
        meta = (manifest.get("skills") or {}).get(skill_dir.name) or {}
        rows.append(
            {
                "name": skill_dir.name,
                "path": str(skill_dir),
                "description": _read_description(skill_md),
                "imported_at": str(meta.get("imported_at") or ""),
                "delivered_to": list(((manifest.get("delivered") or {}).get(skill_dir.name) or {}).keys()),
            }
        )
    return rows


def _read_description(skill_md: Path) -> str:
    try:
        for line in skill_md.read_text(encoding="utf-8", errors="replace").splitlines():
            text = line.strip()
            if not text or text.startswith("#") or text.startswith("---"):
                continue
            return text[:160]
    except Exception:
        pass
    return ""


def import_conversation_skills(
    conversation_id: str,
    source_paths: Iterable[str],
) -> Dict[str, Any]:
    """Copy skill packages into the conversation's ``.chaco/skills`` folder."""
    from server.app.core_tool.file.workspace_skills import import_skills_to_work_dir

    root = conversation_skills_root(conversation_id)
    chaco_dir = root.parent
    result = import_skills_to_work_dir(source_paths=list(source_paths or []), work_dir=chaco_dir)
    manifest = _load_manifest(root)
    imported = result.get("imported") if isinstance(result.get("imported"), list) else []
    now = datetime.now().isoformat(timespec="seconds")
    for name in imported:
        key = Path(str(name)).name
        manifest["skills"][key] = {"imported_at": now}
    _save_manifest(root, manifest)
    return {**result, "root": str(root), "items": list_conversation_skills(conversation_id)}


def record_delivery(conversation_id: str, skill_names: Iterable[str], agent_key: str) -> None:
    root = conversation_skills_root(conversation_id)
    manifest = _load_manifest(root)
    agent = str(agent_key or "").strip() or "auto"
    now = datetime.now().isoformat(timespec="seconds")
    for name in skill_names or []:
        key = Path(str(name)).name
        if not (root / key / "SKILL.md").is_file():
            continue
        manifest.setdefault("delivered", {}).setdefault(key, {})[agent] = {"at": now}
    _save_manifest(root, manifest)


def build_skill_prompt(conversation_id: str, skill_names: Iterable[str], note: str = "") -> str:
    names = [Path(str(item)).name for item in (skill_names or []) if str(item).strip()]
    if not names:
        return ""
    root = conversation_skills_root(conversation_id)
    available = [name for name in names if (root / name / "SKILL.md").is_file()]
    if not available:
        return ""
    lines = [
        f"用户传来的 skills：{'、'.join(available)}，位置在 {root}，使用它辅助任务。",
    ]
    task_note = str(note or "").strip()
    if task_note:
        lines.append(f"任务说明：{task_note}")
    else:
        lines.append("任务说明：未额外说明；只读参考，不要修改文件。")
    return "\n".join(lines)
