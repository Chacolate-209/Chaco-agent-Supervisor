from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from server.app.core_tool.core.global_params import SKILLS_PATH
from server.app.core_tool.agent_toolkit.skill.dispatch import (
    infer_dispatch_mode,
    infer_native_executor,
)
from server.app.core_tool.agent_toolkit.skill.skill_index import (
    INDEX_FILE_NAME,
    build_skill_index,
    build_skill_index_for_directory,
)


_SCRIPT_EXTS = {".py", ".sh", ".js", ".ts", ".ps1"}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _coerce_list(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        text = value.strip()
        return [text] if text else []
    if isinstance(value, list):
        out: List[str] = []
        seen: set[str] = set()
        for item in value:
            text = str(item or "").strip()
            if not text or text in seen:
                continue
            seen.add(text)
            out.append(text)
        return out
    text = str(value).strip()
    return [text] if text else []


def _sanitize_skill_id(value: Any, *, fallback: str = "skill") -> str:
    text = str(value or "").strip()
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
        return payload if isinstance(payload, dict) else {}
    except Exception:
        return {}


def _first_nonempty_line(text: str) -> str:
    for line in str(text or "").splitlines():
        value = line.strip()
        if value:
            return value
    return ""


def _extract_markdown_body(markdown: str) -> str:
    text = str(markdown or "")
    if not text.startswith("---"):
        return text.strip()
    match = re.match(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", text, flags=re.DOTALL)
    if not match:
        return text.strip()
    return str(match.group(2) or "").strip()


def _dump_frontmatter(payload: Dict[str, Any]) -> str:
    data = dict(payload or {})
    try:
        import yaml

        text = yaml.safe_dump(data, allow_unicode=True, sort_keys=False).strip()
        if text:
            return text
    except Exception:
        pass

    lines: List[str] = []
    for key, value in data.items():
        if value is None:
            continue
        text = str(value).replace('"', "'")
        lines.append(f'{key}: "{text}"')
    return "\n".join(lines).strip()


def _default_config_fields() -> List[Dict[str, Any]]:
    return [
        {
            "key": "allowed_mcp_servers",
            "label": "Allowed MCP Servers",
            "type": "list[str]",
            "description": "Only these MCP servers can be used when this skill is bound.",
        },
        {
            "key": "allowed_mcp_tools",
            "label": "Allowed MCP Tools",
            "type": "list[str]",
            "description": "Optional tool-level whitelist, e.g. server:tool.",
        },
    ]


def _normalize_spec(spec: Dict[str, Any], *, fallback_skill_id: str = "skill") -> Dict[str, Any]:
    raw = dict(spec or {})
    skill_id = _sanitize_skill_id(
        raw.get("skill_id") or raw.get("skillId") or raw.get("id") or fallback_skill_id,
        fallback=fallback_skill_id,
    )
    name = str(raw.get("name") or skill_id).strip() or skill_id
    description = str(raw.get("description") or "").strip()
    if not description:
        description = _first_nonempty_line(str(raw.get("text") or raw.get("content") or ""))
    if not description:
        description = f"Skill for {name}"

    run_type = str(raw.get("run_type") or "instruction_only").strip() or "instruction_only"
    when_to_use = _coerce_list(raw.get("when_to_use"))
    when_not_to_use = _coerce_list(raw.get("when_not_to_use"))

    triggers = raw.get("triggers") if isinstance(raw.get("triggers"), dict) else {}
    positive = _coerce_list(triggers.get("positive"))
    negative = _coerce_list(triggers.get("negative"))

    io_contract = raw.get("io_contract") if isinstance(raw.get("io_contract"), dict) else {}
    io_inputs = _coerce_list(io_contract.get("inputs_assumed"))
    io_schema_hint = _coerce_list(io_contract.get("output_schema_hint"))
    output_format = str(io_contract.get("output_format") or "markdown").strip() or "markdown"

    config_schema = raw.get("config_schema") if isinstance(raw.get("config_schema"), dict) else {}
    schema_value = config_schema.get("schema") if isinstance(config_schema.get("schema"), dict) else {}
    if not schema_value:
        schema_value = {"type": "object", "properties": {}, "additionalProperties": True}
    fields_value = config_schema.get("fields")
    if not isinstance(fields_value, list):
        fields_value = _default_config_fields()

    permissions = raw.get("permissions") if isinstance(raw.get("permissions"), dict) else {}
    if not permissions:
        permission = str(raw.get("permission") or "execute").strip() or "execute"
        permissions = {
            "level": permission,
            "roles": ["manager", "worker"],
        }
    permission_text = str(
        raw.get("permission") or permissions.get("level") or permissions.get("scope") or "execute"
    ).strip() or "execute"

    impl_value = raw.get("impl") if isinstance(raw.get("impl"), dict) else {}
    metadata_value = raw.get("metadata") if isinstance(raw.get("metadata"), dict) else {}
    safety_value = raw.get("safety") if isinstance(raw.get("safety"), dict) else {"no_fabrication": True}
    dispatch_mode = str(raw.get("dispatch_mode") or raw.get("dispatchMode") or "").strip().lower()
    if dispatch_mode not in {"agent", "native"}:
        dispatch_mode = infer_dispatch_mode(raw)
    native_executor = str(raw.get("native_executor") or raw.get("nativeExecutor") or "").strip()
    if not native_executor:
        native_executor = infer_native_executor(raw)

    normalized = {
        "skill_id": skill_id,
        "name": name,
        "description": description,
        "run_type": run_type,
        "dispatch_mode": dispatch_mode,
        "native_executor": native_executor,
        "when_to_use": when_to_use,
        "when_not_to_use": when_not_to_use,
        "triggers": {"positive": positive, "negative": negative},
        "steps": _coerce_list(raw.get("steps")),
        "io_contract": {
            "inputs_assumed": io_inputs,
            "output_format": output_format,
            "output_schema_hint": io_schema_hint,
        },
        "config_schema": {"schema": schema_value, "fields": fields_value},
        "permissions": permissions,
        "permission": permission_text,
        "impl": impl_value,
        "metadata": metadata_value,
        "safety": safety_value,
    }
    return normalized


def _render_skill_markdown(spec: Dict[str, Any]) -> str:
    name = str(spec.get("name") or spec.get("skill_id") or "Skill").strip()
    description = str(spec.get("description") or "").strip()
    skill_id = str(spec.get("skill_id") or "").strip()
    run_type = str(spec.get("run_type") or "instruction_only").strip()
    dispatch_mode = str(spec.get("dispatch_mode") or "").strip() or infer_dispatch_mode(spec)
    native_executor = str(spec.get("native_executor") or "").strip() or infer_native_executor(spec)
    when_to_use = _coerce_list(spec.get("when_to_use"))
    when_not_to_use = _coerce_list(spec.get("when_not_to_use"))
    steps = _coerce_list(spec.get("steps"))
    triggers = spec.get("triggers") if isinstance(spec.get("triggers"), dict) else {}
    positive = _coerce_list(triggers.get("positive"))
    negative = _coerce_list(triggers.get("negative"))
    io_contract = spec.get("io_contract") if isinstance(spec.get("io_contract"), dict) else {}
    inputs_assumed = _coerce_list(io_contract.get("inputs_assumed"))
    output_schema_hint = _coerce_list(io_contract.get("output_schema_hint"))
    output_format = str(io_contract.get("output_format") or "markdown").strip() or "markdown"

    lines: List[str] = [
        "---",
        f'name: "{name.replace(chr(34), chr(39))}"',
        f'description: "{description.replace(chr(34), chr(39))}"',
        "---",
        "",
        f"# {name}",
        f"- id: `{skill_id}`",
        f"- run_type: `{run_type}`",
        f"- dispatch_mode: `{dispatch_mode}`",
        "",
        "## Goal",
        description or f"Complete task by using {name}.",
        "",
        "## When To Use",
    ]
    if dispatch_mode == "native" and native_executor:
        lines.extend(
            [
                "## Native Executor",
                f"- `{native_executor}`",
                "",
            ]
        )
    if when_to_use:
        lines.extend([f"- {item}" for item in when_to_use])
    else:
        lines.append("- Use when this skill is relevant to the task.")
    lines.append("")
    lines.append("## When Not To Use")
    if when_not_to_use:
        lines.extend([f"- {item}" for item in when_not_to_use])
    else:
        lines.append("- Do not use when task scope is unrelated.")
    lines.append("")
    lines.append("## Inputs Assumed")
    if inputs_assumed:
        lines.extend([f"- {item}" for item in inputs_assumed])
    else:
        lines.append("- Task instruction")
    lines.append("")
    lines.append("## Output Format")
    lines.append(f"- format: `{output_format}`")
    lines.append("- schema_hint:")
    if output_schema_hint:
        lines.extend([f"  - {item}" for item in output_schema_hint])
    else:
        lines.append("  - n/a")
    lines.append("")
    lines.append("## Steps")
    if steps:
        for idx, item in enumerate(steps, start=1):
            lines.append(f"{idx}. {item}")
    else:
        lines.append("1. Analyze task constraints")
        lines.append("2. Execute required actions")
        lines.append("3. Return structured result")
    lines.append("")
    lines.append("## Trigger Examples")
    lines.append("### Positive")
    if positive:
        lines.extend([f"- {item}" for item in positive])
    else:
        lines.append("- n/a")
    lines.append("")
    lines.append("### Negative")
    if negative:
        lines.extend([f"- {item}" for item in negative])
    else:
        lines.append("- n/a")
    lines.append("")
    return "\n".join(lines).strip() + "\n"


class SkillStore:
    def __init__(self, root: Optional[Path] = None) -> None:
        self.root = (root or Path(SKILLS_PATH)).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _skill_dir(self, skill_id: str) -> Path:
        return self.root / _sanitize_skill_id(skill_id, fallback="skill")

    @staticmethod
    def _skill_md_path(skill_dir: Path) -> Path:
        return skill_dir / "SKILL.md"

    @staticmethod
    def _capability_path(skill_dir: Path) -> Path:
        return skill_dir / "capability.json"

    @staticmethod
    def _index_path(skill_dir: Path) -> Path:
        return skill_dir / INDEX_FILE_NAME

    @staticmethod
    def _resolve_subdir_within_root(root: Path, relative_path: str) -> Path:
        base = root.resolve()
        text = str(relative_path or ".").strip()
        if not text or text == ".":
            return base
        candidate = (base / Path(text)).resolve()
        try:
            candidate.relative_to(base)
        except Exception as exc:
            raise ValueError(f"path escapes repository root: {text}") from exc
        return candidate

    def _apply_metadata_overrides(
        self,
        skill_dir: Path,
        *,
        skill_id: str,
        display_name: Optional[str] = None,
        description: Optional[str] = None,
    ) -> None:
        name_text = str(display_name or "").strip()
        description_text = str(description or "").strip()
        if not name_text and not description_text:
            return

        skill_md_path = self._skill_md_path(skill_dir)
        if skill_md_path.exists():
            text = skill_md_path.read_text(encoding="utf-8")
            frontmatter = _parse_frontmatter(text)
            body = _extract_markdown_body(text)
        else:
            frontmatter = {}
            body = ""

        if name_text:
            frontmatter["name"] = name_text
        elif not str(frontmatter.get("name") or "").strip():
            frontmatter["name"] = skill_id
        if description_text:
            frontmatter["description"] = description_text

        frontmatter_text = _dump_frontmatter(frontmatter)
        if frontmatter_text:
            rebuilt = f"---\n{frontmatter_text}\n---\n\n{body}".rstrip() + "\n"
            skill_md_path.write_text(rebuilt, encoding="utf-8")

        cap_path = self._capability_path(skill_dir)
        payload: Dict[str, Any] = {"skill_id": skill_id}
        if cap_path.exists():
            try:
                existing = json.loads(cap_path.read_text(encoding="utf-8"))
                if isinstance(existing, dict):
                    payload.update(existing)
            except Exception:
                pass
        payload["skill_id"] = skill_id
        if name_text:
            payload["name"] = name_text
        if description_text:
            payload["description"] = description_text
        normalized = _normalize_spec(payload, fallback_skill_id=skill_id)
        cap_path.write_text(json.dumps(normalized, ensure_ascii=False, indent=2), encoding="utf-8")

    def _read_spec(self, skill_id: str) -> Optional[Dict[str, Any]]:
        skill_dir = self._skill_dir(skill_id)
        if not skill_dir.exists():
            return None
        cap_path = self._capability_path(skill_dir)
        if cap_path.exists():
            try:
                payload = json.loads(cap_path.read_text(encoding="utf-8"))
                if isinstance(payload, dict):
                    return _normalize_spec(payload, fallback_skill_id=skill_id)
            except Exception:
                pass

        skill_md = self._skill_md_path(skill_dir)
        if skill_md.exists():
            text = skill_md.read_text(encoding="utf-8")
            frontmatter = _parse_frontmatter(text)
            body = _extract_markdown_body(text)
            spec = {
                "skill_id": skill_id,
                "name": frontmatter.get("name") or skill_id,
                "description": frontmatter.get("description") or _first_nonempty_line(body),
                "text": body,
            }
            return _normalize_spec(spec, fallback_skill_id=skill_id)
        return None

    def _build_record(self, skill_id: str) -> Optional[Dict[str, Any]]:
        spec = self._read_spec(skill_id)
        if not spec:
            return None
        skill_dir = self._skill_dir(skill_id)
        updated_at = None
        try:
            updated_at = datetime.fromtimestamp(skill_dir.stat().st_mtime, timezone.utc).isoformat()
        except Exception:
            updated_at = _utc_now()
        return {
            "skill_id": spec["skill_id"],
            "name": spec["name"],
            "description": spec["description"],
            "permission": spec.get("permission") or "execute",
            "permissions": spec.get("permissions") or {},
            "spec": spec,
            "path": str(skill_dir),
            "index_path": str(self._index_path(skill_dir)) if self._index_path(skill_dir).exists() else "",
            "updated_at": updated_at,
        }

    def list_skills(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for child in sorted(self.root.iterdir(), key=lambda p: p.name):
            if not child.is_dir():
                continue
            sid = child.name
            item = self._build_record(sid)
            if item:
                out.append(item)
        return out

    def get_skill(self, skill_id: str) -> Optional[Dict[str, Any]]:
        sid = _sanitize_skill_id(skill_id, fallback="")
        if not sid:
            return None
        return self._build_record(sid)

    def render(self, spec: Dict[str, Any]) -> Dict[str, Any]:
        normalized = _normalize_spec(spec, fallback_skill_id="skill")
        skill_md = _render_skill_markdown(normalized)
        cap_text = json.dumps(normalized, ensure_ascii=False, indent=2)
        index_payload = build_skill_index(
            skill_md,
            skill_id=normalized["skill_id"],
            skill_name=normalized["name"],
            capability_spec=normalized,
        )
        index_text = json.dumps(index_payload, ensure_ascii=False, indent=2)
        return {
            "skill_id": normalized["skill_id"],
            "spec": normalized,
            "files": [
                {
                    "path": "SKILL.md",
                    "content": skill_md,
                    "size": len(skill_md.encode("utf-8")),
                    "binary": False,
                    "truncated": False,
                },
                {
                    "path": "capability.json",
                    "content": cap_text,
                    "size": len(cap_text.encode("utf-8")),
                    "binary": False,
                    "truncated": False,
                },
                {
                    "path": INDEX_FILE_NAME,
                    "content": index_text,
                    "size": len(index_text.encode("utf-8")),
                    "binary": False,
                    "truncated": False,
                },
            ],
        }

    def upsert(self, spec: Dict[str, Any]) -> Dict[str, Any]:
        normalized = _normalize_spec(spec, fallback_skill_id="skill")
        skill_id = normalized["skill_id"]
        skill_dir = self._skill_dir(skill_id)
        skill_dir.mkdir(parents=True, exist_ok=True)

        cap_path = self._capability_path(skill_dir)
        cap_path.write_text(
            json.dumps(normalized, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        skill_md = _render_skill_markdown(normalized)
        self._skill_md_path(skill_dir).write_text(skill_md, encoding="utf-8")
        build_skill_index_for_directory(skill_dir, capability_spec=normalized, persist=True)

        saved = self.get_skill(skill_id)
        if not saved:
            raise RuntimeError(f"failed to save skill: {skill_id}")
        return saved

    def delete(self, skill_id: str) -> bool:
        sid = _sanitize_skill_id(skill_id, fallback="")
        if not sid:
            return False
        skill_dir = self._skill_dir(sid)
        if not skill_dir.exists():
            return False
        shutil.rmtree(skill_dir, ignore_errors=True)
        return True

    def list_scripts(self) -> List[Dict[str, Any]]:
        scripts: List[Dict[str, Any]] = []
        for item in self.list_skills():
            sid = str(item.get("skill_id") or "").strip()
            if not sid:
                continue
            skill_dir = self._skill_dir(sid)
            for file in skill_dir.rglob("*"):
                if not file.is_file():
                    continue
                if file.suffix.lower() not in _SCRIPT_EXTS:
                    continue
                rel = file.relative_to(skill_dir).as_posix()
                scripts.append(
                    {
                        "skill_id": sid,
                        "path": rel,
                        "name": file.name,
                    }
                )
        scripts.sort(key=lambda x: (str(x.get("skill_id") or ""), str(x.get("path") or "")))
        return scripts

    def _load_spec_from_dir(self, src_dir: Path) -> Dict[str, Any]:
        cap_path = self._capability_path(src_dir)
        if cap_path.exists():
            try:
                payload = json.loads(cap_path.read_text(encoding="utf-8"))
                if isinstance(payload, dict):
                    return _normalize_spec(payload, fallback_skill_id=src_dir.name)
            except Exception:
                pass

        skill_md = self._skill_md_path(src_dir)
        if skill_md.exists():
            text = skill_md.read_text(encoding="utf-8")
            frontmatter = _parse_frontmatter(text)
            body = _extract_markdown_body(text)
            spec = {
                "skill_id": src_dir.name,
                "name": frontmatter.get("name") or src_dir.name,
                "description": frontmatter.get("description") or _first_nonempty_line(body),
                "text": body,
            }
            return _normalize_spec(spec, fallback_skill_id=src_dir.name)

        return _normalize_spec({"skill_id": src_dir.name}, fallback_skill_id=src_dir.name)

    @staticmethod
    def _repo_to_clone_url(repo: str) -> str:
        text = str(repo or "").strip()
        if not text:
            raise ValueError("missing repo")
        if text.startswith(("http://", "https://", "git@")):
            return text
        return f"https://github.com/{text}.git"

    def auto_generate_spec(
        self,
        *,
        skill_id: str,
        llm: Optional[Any] = None,
        force: bool = False,
    ) -> Dict[str, Any]:
        sid = _sanitize_skill_id(skill_id, fallback="")
        if not sid:
            raise ValueError("missing skill_id")

        skill_dir = self._skill_dir(sid)
        if not skill_dir.exists() or not skill_dir.is_dir():
            raise FileNotFoundError(f"skill not found: {sid}")

        # Lazy import avoids module cycle: builder -> manager.
        from .builder import generate_capability_from_skill_dir

        # generate_capability_from_skill_dir already writes capability.json to disk.
        generated = generate_capability_from_skill_dir(
            skill_dir=skill_dir,
            llm=llm,
            force=force,
        )

        saved = self.get_skill(sid)
        if not saved:
            raise RuntimeError(f"failed to refresh skill after capability generation: {sid}")

        cap_path = self._capability_path(skill_dir)
        index_path = self._index_path(skill_dir)
        return {
            "skill_id": sid,
            "path": str(skill_dir),
            "skill": saved,
            "generation": {
                "capability_path": str(cap_path),
                "index_path": str(index_path),
                "llm": generated.get("llm") if isinstance(generated, dict) else {},
                "scripts": generated.get("scripts") if isinstance(generated, dict) else [],
            },
        }

    def import_from_local_path(
        self,
        *,
        src_dir: str,
        skill_id: Optional[str] = None,
        display_name: Optional[str] = None,
        description: Optional[str] = None,
        force_generate: bool = True,
    ) -> Dict[str, Any]:
        source = Path(str(src_dir or "")).resolve()
        if not source.exists() or not source.is_dir():
            raise FileNotFoundError(f"source skill directory not found: {source}")

        spec = self._load_spec_from_dir(source)
        target_skill_id = _sanitize_skill_id(skill_id or spec.get("skill_id") or source.name, fallback=source.name)
        target = self._skill_dir(target_skill_id)
        if target.exists():
            raise FileExistsError(f"skill already exists: {target_skill_id}")

        shutil.copytree(
            source,
            target,
            dirs_exist_ok=False,
            ignore=shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache", ".mypy_cache"),
        )
        self._apply_metadata_overrides(
            target,
            skill_id=target_skill_id,
            display_name=display_name,
            description=description,
        )

        result = self.auto_generate_spec(skill_id=target_skill_id, force=bool(force_generate))
        if str(display_name or "").strip() or str(description or "").strip():
            self._apply_metadata_overrides(
                target,
                skill_id=target_skill_id,
                display_name=display_name,
                description=description,
            )
            saved = self.get_skill(target_skill_id)
            if saved:
                build_skill_index_for_directory(target, capability_spec=saved.get("spec") or {}, persist=True)
                result["skill"] = saved
        result["source_path"] = str(source)
        result["generation_forced"] = bool(force_generate)
        return result

    def install_from_github(
        self,
        *,
        repo: str,
        path: str = ".",
        ref: str = "main",
        skill_id: Optional[str] = None,
        display_name: Optional[str] = None,
        description: Optional[str] = None,
        method: str = "git",
        force_generate: bool = True,
    ) -> Dict[str, Any]:
        if str(method or "git").strip().lower() != "git":
            raise ValueError("only git install method is supported")

        clone_url = self._repo_to_clone_url(repo)
        with tempfile.TemporaryDirectory(prefix="skill_install_") as tmp:
            clone_dir = Path(tmp) / "repo"
            cmd = [
                "git",
                "clone",
                "--depth",
                "1",
                "--branch",
                str(ref or "main"),
                clone_url,
                str(clone_dir),
            ]
            subprocess.run(cmd, check=True, capture_output=True, text=True)

            rel_path = str(path or ".").strip() or "."
            src = self._resolve_subdir_within_root(clone_dir, rel_path)
            if not src.exists() or not src.is_dir():
                raise FileNotFoundError(f"path not found in repo: {rel_path}")
            return self.import_from_local_path(
                src_dir=str(src),
                skill_id=skill_id,
                display_name=display_name,
                description=description,
                force_generate=bool(force_generate),
            )


class SkillManager:
    """Compatibility manager used by `/api/skills` views."""

    def __init__(self, store: Optional[SkillStore] = None) -> None:
        self.store = store or SkillStore()

    def list(self) -> List[Dict[str, Any]]:
        return self.store.list_skills()

    def get(self, skill_id: str) -> Optional[Dict[str, Any]]:
        return self.store.get_skill(skill_id)

    def upsert(self, spec: Dict[str, Any]) -> Dict[str, Any]:
        return self.store.upsert(spec)

    def delete(self, skill_id: str) -> bool:
        return self.store.delete(skill_id)

    def render(self, spec: Dict[str, Any]) -> Dict[str, Any]:
        return self.store.render(spec)

    def list_scripts(self) -> List[Dict[str, Any]]:
        return self.store.list_scripts()

    def install_from_github(
        self,
        *,
        repo: str,
        path: str,
        ref: str,
        skill_id: Optional[str] = None,
        display_name: Optional[str] = None,
        description: Optional[str] = None,
        method: str = "git",
        force_generate: bool = True,
    ) -> Dict[str, Any]:
        return self.store.install_from_github(
            repo=repo,
            path=path,
            ref=ref,
            skill_id=skill_id,
            display_name=display_name,
            description=description,
            method=method,
            force_generate=force_generate,
        )

    def import_from_local_path(
        self,
        *,
        src_dir: str,
        skill_id: Optional[str] = None,
        display_name: Optional[str] = None,
        description: Optional[str] = None,
        force_generate: bool = True,
    ) -> Dict[str, Any]:
        return self.store.import_from_local_path(
            src_dir=src_dir,
            skill_id=skill_id,
            display_name=display_name,
            description=description,
            force_generate=force_generate,
        )

    def auto_generate_spec(
        self,
        skill_id: str,
        *,
        llm: Optional[Any] = None,
        force: bool = False,
    ) -> Dict[str, Any]:
        return self.store.auto_generate_spec(skill_id=skill_id, llm=llm, force=force)
