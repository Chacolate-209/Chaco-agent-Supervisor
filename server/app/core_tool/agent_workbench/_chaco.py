"""Role workspace contract: ``<workspace>/.chaco``.

A role owns exactly one user-chosen workspace.  Its durable role material lives
in a hidden ``.chaco`` folder so the rest of the folder stays a normal project:

    <workspace>/.chaco/persona.md   persona + duties
    <workspace>/.chaco/rules.md     working rules (free-form)
    <workspace>/.chaco/files/       files the user hands to the role
    <workspace>/.chaco/session.json bound CLI conversation
    <workspace>/.chaco/work/        scratch (role-internal)
    <workspace>/.chaco/results/     deliverables (role-internal)

The CLI itself runs with ``cwd = <workspace>`` so it can work on the project
directly; ``.chaco`` is its memory and inbox.
"""

from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

CHACO_DIRNAME = ".chaco"
PERSONA_FILENAME = "persona.md"
RULES_FILENAME = "rules.md"
FILES_DIRNAME = "files"
SESSION_FILENAME = "session.json"
WORK_DIRNAME = "work"
RESULTS_DIRNAME = "results"
BIN_DIRNAME = "bin"

_DEFAULT_RULES = """# 工作规则

- 先读 `persona.md` 了解角色，再读 `files/` 里的资料。
- 可以直接在工作区里读写；产出放到工作区方便的位置，并在回复里说明路径。
- 需要用户确认时，给出一个可执行的默认方案并说明假设，不要停下来等待。
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def chaco_paths(workspace_root: Path | str) -> Dict[str, Path]:
    root = Path(str(workspace_root or "")).expanduser().resolve()
    chaco = root / CHACO_DIRNAME
    return {
        "workspace_root": root,
        "chaco_root": chaco,
        "persona_path": chaco / PERSONA_FILENAME,
        "rules_path": chaco / RULES_FILENAME,
        "files_dir": chaco / FILES_DIRNAME,
        "session_path": chaco / SESSION_FILENAME,
        "work_dir": chaco / WORK_DIRNAME,
        "results_dir": chaco / RESULTS_DIRNAME,
        "bin_dir": chaco / BIN_DIRNAME,
        "submit_script": chaco / BIN_DIRNAME / "chaco_submit.py",
    }


def _write_if_missing(path: Path, content: str) -> None:
    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content.rstrip() + "\n", encoding="utf-8")


def persona_markdown(profile: Dict[str, Any]) -> str:
    name = str(profile.get("name") or "角色").strip() or "角色"
    core_goal = str(profile.get("core_goal") or profile.get("task_template") or "").strip()
    persona = str(profile.get("persona") or "").strip()
    duties = str(profile.get("duties") or "").strip()
    if profile.get("role_design_version") == 3 and persona:
        return f"{persona}\n\n## 固定职责\n{duties}" if duties else persona
    lines = [f"# {name}"]
    if core_goal and core_goal not in duties:
        lines.extend(["", "## 核心目标", core_goal])
    lines.extend(["", "## 角色核心", persona or "未填写。", "", "## 固定职责", duties or "未填写。"])
    lines.extend(["", "> 本文件由 Chaco 角色配置生成，可直接编辑；保存时会与角色配置同步。"])
    return "\n".join(lines)


def rules_markdown(profile: Dict[str, Any]) -> str:
    rules = str(profile.get("rules") or "").strip()
    return rules if rules else _DEFAULT_RULES


def ensure_chaco_layout(workspace_root: Path | str, profile: Optional[Dict[str, Any]] = None) -> Dict[str, Path]:
    """Create the ``.chaco`` skeleton without overwriting user edits."""
    paths = chaco_paths(workspace_root)
    for key in ("chaco_root", "files_dir", "work_dir", "results_dir", "bin_dir"):
        paths[key].mkdir(parents=True, exist_ok=True)
    _ensure_submit_script(paths)
    if profile is not None:
        _write_if_missing(paths["persona_path"], persona_markdown(profile))
        _write_if_missing(paths["rules_path"], rules_markdown(profile))
    else:
        _write_if_missing(paths["rules_path"], _DEFAULT_RULES)
    return paths


def _ensure_submit_script(paths: Dict[str, Path]) -> None:
    """Install the shared-exchange submit script for every role CLI."""
    source = Path(__file__).resolve().parent / "assets" / "chaco_submit.py"
    target = paths["submit_script"]
    try:
        if source.is_file() and not target.exists():
            shutil.copy2(source, target)
        cmd = target.with_name("chaco-submit.cmd")
        if not cmd.exists():
            cmd.write_text(
                "@echo off\r\npython \"%~dp0chaco_submit.py\" %*\r\n",
                encoding="utf-8",
            )
        shell = target.with_name("chaco-submit")
        if not shell.exists():
            shell.write_text(
                "#!/usr/bin/env sh\nexec python3 \"$(dirname \"$0\")/chaco_submit.py\" \"$@\"\n",
                encoding="utf-8",
            )
    except OSError:
        pass


def write_role_documents(workspace_root: Path | str, profile: Dict[str, Any]) -> Dict[str, str]:
    """Overwrite persona/rules from the role config (explicit save/edit)."""
    paths = ensure_chaco_layout(workspace_root, profile)
    paths["persona_path"].write_text(persona_markdown(profile).rstrip() + "\n", encoding="utf-8")
    paths["rules_path"].write_text(rules_markdown(profile).rstrip() + "\n", encoding="utf-8")
    return {
        "persona_path": str(paths["persona_path"]),
        "rules_path": str(paths["rules_path"]),
        "files_dir": str(paths["files_dir"]),
    }


def read_session(workspace_root: Path | str) -> Dict[str, Any]:
    paths = chaco_paths(workspace_root)
    try:
        data = json.loads(paths["session_path"].read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}


def write_session(
    workspace_root: Path | str,
    *,
    provider: str,
    conversation_id: str,
    native_session_id: str,
    title: str = "",
) -> Dict[str, Any]:
    paths = ensure_chaco_layout(workspace_root)
    payload = {
        "provider": str(provider or "").strip(),
        "conversation_id": str(conversation_id or "").strip(),
        "native_session_id": str(native_session_id or "").strip(),
        "title": str(title or "").strip(),
        "updated_at": now_iso(),
    }
    try:
        paths["session_path"].write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except OSError:
        return payload
    return payload
