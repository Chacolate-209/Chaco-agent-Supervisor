from __future__ import annotations

import concurrent.futures
import copy
import json
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .manager import SkillStore, _normalize_spec
from server.app.core_tool.agent_toolkit.skill.skill_index import build_skill_index_for_directory


_SPEC_SCRIPT_EXTS = {
    ".py",
    ".sh",
    ".bash",
    ".zsh",
    ".js",
    ".ts",
    ".mjs",
    ".cjs",
    ".ps1",
}
_SPEC_IGNORED_DIRS = {
    ".git",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    "node_modules",
    "dist",
    "build",
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, default=str)


def _truncate(text: str, limit: int = 2000) -> str:
    value = _safe_text(text)
    if len(value) <= limit:
        return value
    return value[:limit] + f"...[truncated {len(value) - limit} chars]"


def _extract_named_field(text: str, field: str) -> str:
    pattern = rf"{re.escape(field)}\s*[:：]\s*([^\n\r]+)"
    match = re.search(pattern, text, flags=re.IGNORECASE)
    if not match:
        return ""
    return str(match.group(1) or "").strip()

def _extract_bullets(text: str) -> List[str]:
    lines = str(text or "").splitlines()
    out: List[str] = []
    for line in lines:
        m = re.match(r"^\s*(?:[-*]|\d+[.)])\s+(.+)$", line.strip())
        if not m:
            continue
        item = str(m.group(1) or "").strip()
        if item:
            out.append(item)
    return out


def _detect_changed_keys(before: Dict[str, Any], after: Dict[str, Any]) -> List[str]:
    keys = set(before.keys()) | set(after.keys())
    changed: List[str] = []
    for key in sorted(keys):
        if before.get(key) != after.get(key):
            changed.append(key)
    return changed


def _read_text(path: Path, *, limit: int = 0) -> str:
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""
    if limit > 0 and len(text) > limit:
        return text[:limit] + f"\n...[truncated {len(text) - limit} chars]"
    return text


def _strip_frontmatter(markdown: str) -> str:
    text = str(markdown or "")
    if not text.startswith("---"):
        return text.strip()
    match = re.match(r"^---\s*\n.*?\n---\s*\n?(.*)$", text, flags=re.DOTALL)
    if not match:
        return text.strip()
    return str(match.group(1) or "").strip()


def _extract_frontmatter_fields(markdown: str) -> Dict[str, str]:
    text = str(markdown or "")
    if not text.startswith("---"):
        return {}
    match = re.match(r"^---\s*\n(.*?)\n---\s*(?:\n|$)", text, flags=re.DOTALL)
    if not match:
        return {}
    out: Dict[str, str] = {}
    block = str(match.group(1) or "")
    for raw in block.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key_text = key.strip().lower()
        value_text = value.strip().strip('"').strip("'")
        if key_text and value_text:
            out[key_text] = value_text
    return out


def _first_nonempty_line(text: str) -> str:
    for line in str(text or "").splitlines():
        value = line.strip()
        if value:
            return value
    return ""


def _normalize_heading(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "").strip().lower())


def _split_markdown_sections(markdown: str) -> Dict[str, str]:
    sections: Dict[str, List[str]] = {}
    current = "__root__"
    sections[current] = []
    for line in str(markdown or "").splitlines():
        heading = re.match(r"^\s{0,3}#{1,6}\s+(.+?)\s*$", line)
        if heading:
            current = _normalize_heading(heading.group(1))
            sections.setdefault(current, [])
            continue
        sections.setdefault(current, []).append(line)
    return {key: "\n".join(value).strip() for key, value in sections.items()}


def _find_section(sections: Dict[str, str], tokens: List[str]) -> str:
    normalized_tokens = [t.lower().strip() for t in tokens if str(t or "").strip()]
    if not normalized_tokens:
        return ""
    for heading, content in sections.items():
        heading_text = heading.lower()
        if any(token in heading_text for token in normalized_tokens):
            return str(content or "").strip()
    return ""


def _extract_output_format(section_text: str, *, default: str = "markdown") -> str:
    text = str(section_text or "")
    match = re.search(
        r"(?:format|output_format|输出格式)\s*[:：]\s*`?([a-zA-Z0-9_.-]+)`?",
        text,
        flags=re.IGNORECASE,
    )
    if match:
        value = str(match.group(1) or "").strip().lower()
        if value:
            return value
    lowered = text.lower()
    if "json" in lowered:
        return "json"
    if "markdown" in lowered or "md" in lowered:
        return "markdown"
    return default


def _extract_schema_hints(section_text: str) -> List[str]:
    bullets = _extract_bullets(section_text)
    hints: List[str] = []
    for item in bullets:
        lowered = str(item or "").strip().lower()
        if not lowered:
            continue
        if lowered.startswith("format"):
            continue
        if lowered.startswith("输出格式"):
            continue
        if lowered.startswith("schema_hint"):
            continue
        hints.append(str(item).strip())
    return hints


def _collect_script_snippets(
    skill_dir: Path,
    *,
    max_files: int = 12,
    max_chars_per_file: int = 3500,
) -> List[Dict[str, Any]]:
    snippets: List[Dict[str, Any]] = []
    for file in sorted(skill_dir.rglob("*")):
        if len(snippets) >= max_files:
            break
        if not file.is_file():
            continue
        if any(part in _SPEC_IGNORED_DIRS for part in file.parts):
            continue
        if file.name in {"SKILL.md", "capability.json"}:
            continue
        if file.suffix.lower() not in _SPEC_SCRIPT_EXTS:
            continue
        try:
            rel_path = file.relative_to(skill_dir).as_posix()
        except Exception:
            rel_path = file.name
        content = _read_text(file, limit=max_chars_per_file)
        if not content.strip():
            continue
        snippets.append(
            {
                "path": rel_path,
                "language": file.suffix.lower().lstrip(".") or "text",
                "content": content,
                "truncated": "...[truncated " in content,
                "size": int(file.stat().st_size) if file.exists() else 0,
            }
        )
    return snippets


def _is_effective_capability(spec: Dict[str, Any]) -> bool:
    when_to_use = spec.get("when_to_use")
    steps = spec.get("steps")
    triggers = spec.get("triggers") if isinstance(spec.get("triggers"), dict) else {}
    io_contract = spec.get("io_contract") if isinstance(spec.get("io_contract"), dict) else {}
    positive = triggers.get("positive") if isinstance(triggers.get("positive"), list) else []
    negative = triggers.get("negative") if isinstance(triggers.get("negative"), list) else []
    inputs_assumed = (
        io_contract.get("inputs_assumed") if isinstance(io_contract.get("inputs_assumed"), list) else []
    )
    output_schema_hint = (
        io_contract.get("output_schema_hint")
        if isinstance(io_contract.get("output_schema_hint"), list)
        else []
    )
    return bool(when_to_use and steps and (positive or negative) and (inputs_assumed or output_schema_hint))


def _raw_has_path(payload: Dict[str, Any], *keys: str) -> bool:
    current: Any = payload
    for key in keys:
        if not isinstance(current, dict) or key not in current:
            return False
        current = current.get(key)
    return True


def _prune_defaulted_fields(normalized_spec: Dict[str, Any], raw_payload: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(normalized_spec, dict):
        return {}
    if not isinstance(raw_payload, dict):
        return dict(normalized_spec)

    result = copy.deepcopy(normalized_spec)
    if not _raw_has_path(raw_payload, "run_type"):
        result.pop("run_type", None)
    if not _raw_has_path(raw_payload, "when_to_use"):
        result.pop("when_to_use", None)
    if not _raw_has_path(raw_payload, "when_not_to_use"):
        result.pop("when_not_to_use", None)
    if not _raw_has_path(raw_payload, "steps"):
        result.pop("steps", None)
    if not _raw_has_path(raw_payload, "impl"):
        result.pop("impl", None)
    if not _raw_has_path(raw_payload, "permissions"):
        result.pop("permissions", None)
    if not _raw_has_path(raw_payload, "permission"):
        result.pop("permission", None)
    if not _raw_has_path(raw_payload, "safety"):
        result.pop("safety", None)

    if not _raw_has_path(raw_payload, "triggers"):
        result.pop("triggers", None)
    else:
        triggers = result.get("triggers") if isinstance(result.get("triggers"), dict) else {}
        if not _raw_has_path(raw_payload, "triggers", "positive"):
            triggers.pop("positive", None)
        if not _raw_has_path(raw_payload, "triggers", "negative"):
            triggers.pop("negative", None)
        if triggers:
            result["triggers"] = triggers
        else:
            result.pop("triggers", None)

    if not _raw_has_path(raw_payload, "io_contract"):
        result.pop("io_contract", None)
    else:
        io_contract = result.get("io_contract") if isinstance(result.get("io_contract"), dict) else {}
        if not _raw_has_path(raw_payload, "io_contract", "inputs_assumed"):
            io_contract.pop("inputs_assumed", None)
        if not _raw_has_path(raw_payload, "io_contract", "output_format"):
            io_contract.pop("output_format", None)
        if not _raw_has_path(raw_payload, "io_contract", "output_schema_hint"):
            io_contract.pop("output_schema_hint", None)
        if io_contract:
            result["io_contract"] = io_contract
        else:
            result.pop("io_contract", None)

    return result


def _extract_llm_content_text(response: Any) -> str:
    if isinstance(response, dict):
        content = response.get("content")
        if isinstance(content, list):
            return "\n".join(str(item) for item in content if item is not None).strip()
        return str(content or "")
    content = getattr(response, "content", None)
    if isinstance(content, list):
        return "\n".join(str(item) for item in content if item is not None).strip()
    if content is not None:
        return str(content)
    return str(response or "")


def _extract_json_object(text: str) -> Dict[str, Any]:
    payload = str(text or "").strip()
    if not payload:
        return {}
    payload = re.sub(r"^\s*```json\s*", "", payload, flags=re.IGNORECASE)
    payload = re.sub(r"\s*```\s*$", "", payload).strip()
    try:
        parsed = json.loads(payload)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        pass

    start = payload.find("{")
    if start == -1:
        return {}

    depth = 0
    in_string = False
    escaped = False
    for idx in range(start, len(payload)):
        ch = payload[idx]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue

        if ch == '"':
            in_string = True
            continue
        if ch == "{":
            depth += 1
            continue
        if ch == "}":
            depth -= 1
            if depth == 0:
                candidate = payload[start : idx + 1]
                try:
                    parsed = json.loads(candidate)
                    return parsed if isinstance(parsed, dict) else {}
                except Exception:
                    return {}
    return {}


def _resolve_llm_adapter(llm: Optional[Any]) -> Optional[Any]:
    if llm is not None and hasattr(llm, "generate"):
        return llm
    try:
        from server.app.core_tool.agent_toolkit.api import ProjectPreferredLLMAdapter

        adapter = ProjectPreferredLLMAdapter()
        if hasattr(adapter, "generate"):
            return adapter
    except Exception:
        return None
    return None


def _call_llm_with_timeout(
    adapter: Any,
    messages: List[Dict[str, str]],
    *,
    timeout_seconds: int = 90,
) -> Any:
    """Call adapter.generate with a thread-based timeout."""
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(adapter.generate, messages=messages, tools=[])
        return future.result(timeout=timeout_seconds)


def _merge_spec_values(target: Dict[str, Any], source: Dict[str, Any], *, overwrite: bool) -> None:
    if not isinstance(source, dict):
        return
    for key, value in source.items():
        if value is None:
            continue
        if isinstance(value, dict):
            existing = target.get(key)
            if not isinstance(existing, dict):
                if not overwrite and existing not in (None, "", [], {}):
                    continue
                existing = {}
                target[key] = existing
            _merge_spec_values(existing, value, overwrite=overwrite)
            continue
        if isinstance(value, list):
            cleaned = [item for item in value if str(item or "").strip()]
            if not cleaned:
                continue
            current = target.get(key)
            if overwrite or not isinstance(current, list) or not current:
                target[key] = cleaned
            continue
        if isinstance(value, str):
            text = value.strip()
            if not text:
                continue
            current = target.get(key)
            if overwrite or not str(current or "").strip():
                target[key] = text
            continue
        current = target.get(key)
        if overwrite or current in (None, "", [], {}):
            target[key] = value


def _build_heuristic_spec(
    *,
    skill_id: str,
    skill_md_text: str,
    script_snippets: List[Dict[str, Any]],
) -> Dict[str, Any]:
    frontmatter = _extract_frontmatter_fields(skill_md_text)
    body = _strip_frontmatter(skill_md_text)
    sections = _split_markdown_sections(body)

    name = str(frontmatter.get("name") or skill_id).strip() or skill_id
    description = str(frontmatter.get("description") or "").strip()
    if not description:
        description = _first_nonempty_line(body) or f"Skill for {name}"

    when_to_use = _extract_bullets(
        _find_section(
            sections,
            [
                "when to use", "use case", "applicable", "goal", "usage", "purpose", "scenarios",
                "适用场景", "何时使用", "使用时机", "目标", "用途", "场景",
            ],
        )
    )
    when_not_to_use = _extract_bullets(
        _find_section(
            sections,
            [
                "when not to use", "non-goal", "limitations", "out of scope",
                "caveats", "exclusions",
                "不适用", "何时不使用", "限制", "边界", "不用", "注意事项",
            ],
        )
    )
    steps = _extract_bullets(
        _find_section(
            sections,
            [
                "steps", "workflow", "procedure", "execution", "instructions",
                "how to", "process",
                "步骤", "流程", "执行步骤", "操作步骤", "方法", "操作", "指南",
            ],
        )
    )
    if not steps:
        fallback_steps = _extract_bullets(body)
        steps = fallback_steps[:8]

    positive = _extract_bullets(
        _find_section(
            sections,
            [
                "positive", "trigger", "trigger examples", "examples",
                "正向", "触发", "可触发", "触发示例", "示例",
            ],
        )
    )
    negative = _extract_bullets(
        _find_section(
            sections,
            ["negative", "counter examples", "negative examples", "反向", "不触发", "禁用", "反例"],
        )
    )
    inputs_assumed = _extract_bullets(
        _find_section(
            sections,
            [
                "inputs assumed", "inputs", "input", "prerequisites", "requirements",
                "输入", "输入假设", "前置条件", "需求", "必要条件",
            ],
        )
    )

    output_section = _find_section(
        sections,
        ["output format", "output", "returns", "result", "输出格式", "输出", "返回", "结果"],
    )
    output_format = _extract_output_format(output_section, default="markdown")
    output_schema_hint = _extract_schema_hints(output_section)

    script_paths = [str(item.get("path") or "").strip() for item in script_snippets if item.get("path")]
    script_paths = [path for path in script_paths if path]
    native_executor = (
        str(frontmatter.get("native_executor") or "").strip()
        or _extract_named_field(body, "native_executor")
    )
    dispatch_mode = (
        str(frontmatter.get("dispatch_mode") or "").strip().lower()
        or _extract_named_field(body, "dispatch_mode").strip().lower()
    )

    if not when_to_use:
        when_to_use = [f"Use when the task matches the scope of {name}."]
    if not when_not_to_use:
        when_not_to_use = ["Do not use when task scope is unrelated."]
    if not steps:
        steps = [
            "Understand the task constraints and required output.",
            "Execute the skill instructions and related scripts when needed.",
            "Return the result using the requested output format.",
        ]
    if not positive:
        positive = when_to_use[:3]
    if not negative:
        negative = when_not_to_use[:3]
    if not inputs_assumed:
        inputs_assumed = ["Task instruction"]
    if not output_schema_hint:
        output_schema_hint = ["Structured final answer with key steps and result."]

    run_type = "scripted" if script_paths else "instruction_only"
    impl: Dict[str, Any]
    if script_paths:
        impl = {
            "kind": "scripted_skill",
            "entry": {
                "primary_script": script_paths[0],
                "scripts": script_paths,
            },
        }
    else:
        impl = {"kind": "markdown_skill"}
    if native_executor:
        dispatch_mode = "native"
    if dispatch_mode not in {"agent", "native"}:
        dispatch_mode = "agent"

    return {
        "skill_id": skill_id,
        "name": name,
        "description": description,
        "run_type": run_type,
        "dispatch_mode": dispatch_mode,
        "native_executor": native_executor,
        "when_to_use": when_to_use[:6],
        "when_not_to_use": when_not_to_use[:6],
        "triggers": {
            "positive": positive[:6],
            "negative": negative[:6],
        },
        "steps": steps[:10],
        "io_contract": {
            "inputs_assumed": inputs_assumed[:10],
            "output_format": output_format,
            "output_schema_hint": output_schema_hint[:10],
        },
        "permissions": {"level": "execute", "roles": ["manager", "worker"]},
        "impl": impl,
        "safety": {"no_fabrication": True},
    }


def _build_spec_generation_prompt(
    *,
    skill_id: str,
    skill_md_text: str,
    script_snippets: List[Dict[str, Any]],
) -> str:
    script_parts: List[str] = []
    for item in script_snippets:
        path_text = str(item.get("path") or "").strip()
        content_text = str(item.get("content") or "")
        language = str(item.get("language") or "text").strip() or "text"
        if not path_text or not content_text:
            continue
        script_parts.append(f"### {path_text}\n```{language}\n{content_text}\n```")

    scripts_block = "\n\n".join(script_parts) if script_parts else "(no script files)"
    skill_markdown = str(skill_md_text or "").strip()
    if len(skill_markdown) > 16000:
        skill_markdown = skill_markdown[:16000] + f"\n...[truncated {len(skill_markdown) - 16000} chars]"

    return (
        "Generate a complete capability specification JSON for this skill.\n"
        "Return ONLY a JSON object, no markdown and no explanation.\n\n"
        "Required top-level keys:\n"
        "- skill_id, name, description, run_type, dispatch_mode, native_executor\n"
        "- when_to_use, when_not_to_use\n"
        "- triggers {positive, negative}\n"
        "- steps\n"
        "- io_contract {inputs_assumed, output_format, output_schema_hint}\n"
        "- permissions, impl, safety\n\n"
        "Rules:\n"
        "1. Keep the same language style as SKILL.md.\n"
        "2. Fill concrete values, avoid empty arrays when possible.\n"
        "3. steps should be actionable and ordered.\n"
        "4. If scripts exist, include them in impl.entry.\n"
        "5. Do not invent unsupported capabilities.\n\n"
        f"skill_id_hint: {skill_id}\n\n"
        "SKILL.md:\n"
        f"{skill_markdown}\n\n"
        "Script snippets:\n"
        f"{scripts_block}\n"
    )


def _build_propose_prompt(*, current_spec: Dict[str, Any], user_input: str) -> str:
    """Build a prompt asking the LLM to apply user edits to the current spec."""
    spec_text = json.dumps(current_spec, ensure_ascii=False, indent=2)
    if len(spec_text) > 8000:
        spec_text = spec_text[:8000] + "\n...[truncated]"
    return (
        "Below is the current capability specification for a skill.\n"
        "The user wants to make changes. Apply their instructions precisely.\n"
        "Preserve all fields the user did not ask to change.\n"
        "Return ONLY the updated JSON object, no markdown fence, no explanation.\n\n"
        f"Current spec:\n{spec_text}\n\n"
        f"User edit request:\n{user_input}\n"
    )


def generate_capability_from_skill_dir(
    skill_dir: str | Path,
    *,
    llm: Optional[Any] = None,
    force: bool = False,
) -> Dict[str, Any]:
    root = Path(skill_dir).resolve()
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(f"skill directory not found: {root}")

    skill_id = root.name
    capability_path = root / "capability.json"
    skill_md_path = root / "SKILL.md"

    existing_spec: Dict[str, Any] = {}
    existing_raw_payload: Dict[str, Any] = {}
    if capability_path.exists():
        try:
            payload = json.loads(capability_path.read_text(encoding="utf-8"))
            if isinstance(payload, dict):
                existing_raw_payload = payload
                existing_spec = _normalize_spec(payload, fallback_skill_id=skill_id)
                existing_spec = _prune_defaulted_fields(existing_spec, existing_raw_payload)
        except Exception:
            existing_spec = {}

    if existing_spec and not force and _is_effective_capability(existing_spec):
        return {
            "skill_id": skill_id,
            "path": str(root),
            "capability_path": str(capability_path),
            "spec": existing_spec,
            "llm": {
                "used": False,
                "success": False,
                "skipped": "existing_capability_is_complete",
                "error": "",
            },
            "scripts": [],
        }

    skill_md_text = _read_text(skill_md_path, limit=24000) if skill_md_path.exists() else ""
    script_snippets = _collect_script_snippets(root)
    heuristic_spec = _build_heuristic_spec(
        skill_id=skill_id,
        skill_md_text=skill_md_text,
        script_snippets=script_snippets,
    )

    llm_payload: Dict[str, Any] = {}
    llm_info: Dict[str, Any] = {"used": False, "success": False, "skipped": "", "error": ""}
    adapter = _resolve_llm_adapter(llm)
    if adapter is None:
        llm_info["skipped"] = "llm_unavailable"
    elif not skill_md_text.strip():
        llm_info["skipped"] = "skill_markdown_missing"
    else:
        llm_info["used"] = True
        try:
            prompt = _build_spec_generation_prompt(
                skill_id=skill_id,
                skill_md_text=skill_md_text,
                script_snippets=script_snippets,
            )
            response = _call_llm_with_timeout(
                adapter,
                [
                    {"role": "system", "content": "You produce strict JSON capability specs for skills."},
                    {"role": "user", "content": prompt},
                ],
                timeout_seconds=90,
            )
            llm_payload = _extract_json_object(_extract_llm_content_text(response))
            if llm_payload:
                llm_info["success"] = True
            else:
                llm_info["error"] = "llm_output_not_valid_json"
        except Exception as exc:
            llm_info["error"] = str(exc)

    merged: Dict[str, Any] = {"skill_id": skill_id}
    _merge_spec_values(merged, existing_spec, overwrite=True)
    _merge_spec_values(merged, heuristic_spec, overwrite=False)
    # If LLM returns structured values, prefer them over defaults/fallbacks.
    _merge_spec_values(merged, llm_payload, overwrite=True)
    merged["skill_id"] = skill_id

    normalized = _normalize_spec(merged, fallback_skill_id=skill_id)

    if not normalized.get("when_to_use"):
        normalized["when_to_use"] = list(heuristic_spec.get("when_to_use") or [])
    if not normalized.get("when_not_to_use"):
        normalized["when_not_to_use"] = list(heuristic_spec.get("when_not_to_use") or [])
    if not normalized.get("steps"):
        normalized["steps"] = list(heuristic_spec.get("steps") or [])
    triggers = normalized.get("triggers") if isinstance(normalized.get("triggers"), dict) else {}
    if not isinstance(triggers.get("positive"), list) or not triggers.get("positive"):
        triggers["positive"] = list((heuristic_spec.get("triggers") or {}).get("positive") or [])
    if not isinstance(triggers.get("negative"), list) or not triggers.get("negative"):
        triggers["negative"] = list((heuristic_spec.get("triggers") or {}).get("negative") or [])
    normalized["triggers"] = triggers

    io_contract = normalized.get("io_contract") if isinstance(normalized.get("io_contract"), dict) else {}
    heuristic_io = heuristic_spec.get("io_contract") if isinstance(heuristic_spec.get("io_contract"), dict) else {}
    if not isinstance(io_contract.get("inputs_assumed"), list) or not io_contract.get("inputs_assumed"):
        io_contract["inputs_assumed"] = list(heuristic_io.get("inputs_assumed") or [])
    if not str(io_contract.get("output_format") or "").strip():
        io_contract["output_format"] = str(heuristic_io.get("output_format") or "markdown")
    if not isinstance(io_contract.get("output_schema_hint"), list) or not io_contract.get("output_schema_hint"):
        io_contract["output_schema_hint"] = list(heuristic_io.get("output_schema_hint") or [])
    normalized["io_contract"] = io_contract

    if script_snippets and str(normalized.get("run_type") or "").strip() == "instruction_only":
        normalized["run_type"] = "scripted"
    if not isinstance(normalized.get("impl"), dict) or not normalized.get("impl"):
        normalized["impl"] = dict(heuristic_spec.get("impl") or {})
    safety = normalized.get("safety") if isinstance(normalized.get("safety"), dict) else {}
    safety.setdefault("no_fabrication", True)
    normalized["safety"] = safety

    metadata = normalized.get("metadata") if isinstance(normalized.get("metadata"), dict) else {}
    metadata["generated_at"] = _utc_now()
    metadata["generated_by"] = "capability_skill.generate_capability_from_skill_dir"
    metadata["llm_used"] = bool(llm_info.get("used"))
    metadata["llm_success"] = bool(llm_info.get("success"))
    if llm_info.get("error"):
        metadata["llm_error"] = str(llm_info.get("error"))
    normalized["metadata"] = metadata

    capability_path.write_text(
        json.dumps(normalized, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    if skill_md_path.exists():
        build_skill_index_for_directory(root, capability_spec=normalized, persist=True)

    scripts_meta = [
        {
            "path": str(item.get("path") or ""),
            "size": int(item.get("size") or 0),
            "truncated": bool(item.get("truncated")),
        }
        for item in script_snippets
        if item.get("path")
    ]
    return {
        "skill_id": skill_id,
        "path": str(root),
        "capability_path": str(capability_path),
        "spec": normalized,
        "llm": llm_info,
        "scripts": scripts_meta,
    }


class SkillBuilderService:
    """In-memory skill drafting flow for `/api/skills/builder/*`."""

    def __init__(self, store: Optional[SkillStore] = None) -> None:
        self.store = store or SkillStore()
        self._sessions: Dict[str, Dict[str, Any]] = {}

    def _new_spec(self, initial_spec: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        base_id = f"skill-{uuid.uuid4().hex[:8]}"
        if isinstance(initial_spec, dict):
            return _normalize_spec(initial_spec, fallback_skill_id=base_id)
        return _normalize_spec({"skill_id": base_id, "name": base_id}, fallback_skill_id=base_id)

    def _render_files(self, spec: Dict[str, Any]) -> List[Dict[str, Any]]:
        rendered = self.store.render(spec)
        files = rendered.get("files") if isinstance(rendered.get("files"), list) else []
        out: List[Dict[str, Any]] = []
        for item in files:
            if not isinstance(item, dict):
                continue
            content = _safe_text(item.get("content"))
            truncated = False
            if len(content) > 120000:
                content = content[:120000]
                truncated = True
            out.append(
                {
                    "path": str(item.get("path") or ""),
                    "content": content,
                    "size": int(item.get("size") or len(content.encode("utf-8"))),
                    "binary": False,
                    "truncated": bool(item.get("truncated")) or truncated,
                }
            )
        return out

    @staticmethod
    def _lint(spec: Dict[str, Any]) -> Dict[str, List[Dict[str, str]]]:
        errors: List[Dict[str, str]] = []
        warnings: List[Dict[str, str]] = []
        skill_id = str(spec.get("skill_id") or "").strip()
        name = str(spec.get("name") or "").strip()
        description = str(spec.get("description") or "").strip()
        if not skill_id:
            errors.append({"code": "missing_skill_id", "message": "skill_id is required"})
        if not name:
            errors.append({"code": "missing_name", "message": "name is required"})
        if not description:
            warnings.append({"code": "missing_description", "message": "description is empty"})
        steps = spec.get("steps")
        if not isinstance(steps, list) or not steps:
            warnings.append({"code": "missing_steps", "message": "steps is empty"})
        config_schema = spec.get("config_schema")
        if not isinstance(config_schema, dict):
            warnings.append({"code": "missing_config_schema", "message": "config_schema is missing"})
        else:
            fields = config_schema.get("fields")
            if not isinstance(fields, list):
                warnings.append({"code": "invalid_config_fields", "message": "config_schema.fields should be a list"})
        return {"errors": errors, "warnings": warnings}

    def _session_view(self, session: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "session_id": session["session_id"],
            "created_at": session["created_at"],
            "updated_at": session["updated_at"],
            "revision": session["revision"],
            "messages": copy.deepcopy(session.get("messages") or []),
            "current_spec": copy.deepcopy(session.get("current_spec") or {}),
            "proposal": copy.deepcopy(session.get("proposal") or {}),
            "files": copy.deepcopy(session.get("files") or []),
            "lint": copy.deepcopy(session.get("lint") or {"errors": [], "warnings": []}),
        }

    def _get(self, session_id: str) -> Dict[str, Any]:
        session = self._sessions.get(str(session_id or ""))
        if not isinstance(session, dict):
            raise KeyError(f"session not found: {session_id}")
        return session

    def create_session(
        self,
        *,
        initial_spec: Optional[Dict[str, Any]] = None,
        seed_messages: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        session_id = uuid.uuid4().hex
        now = _utc_now()
        spec = self._new_spec(initial_spec=initial_spec)
        session = {
            "session_id": session_id,
            "created_at": now,
            "updated_at": now,
            "revision": 0,
            "messages": [msg for msg in (seed_messages or []) if isinstance(msg, dict)],
            "current_spec": spec,
            "proposal": {
                "assistant_message": "",
                "stage": "clarify",
                "questions": [],
                "file_plan": [],
                "change_summary": [],
                "file_edits": [],
            },
            "files": self._render_files(spec),
            "lint": self._lint(spec),
            "_pending_spec": None,
        }
        self._sessions[session_id] = session
        return self._session_view(session)

    def get_session(self, *, session_id: str) -> Dict[str, Any]:
        session = self._get(session_id)
        return self._session_view(session)

    def _propose_spec_update(self, *, current_spec: Dict[str, Any], user_input: str) -> Dict[str, Any]:
        text = str(user_input or "").strip()
        next_spec = copy.deepcopy(current_spec)
        if not text:
            return next_spec

        fallback_id = str(current_spec.get("skill_id") or "skill")

        # --- LLM path (preferred) ---
        adapter = _resolve_llm_adapter(None)
        if adapter is not None:
            try:
                prompt = _build_propose_prompt(current_spec=current_spec, user_input=text)
                response = _call_llm_with_timeout(
                    adapter,
                    [
                        {"role": "system", "content": "You update skill capability specs. Return ONLY valid JSON."},
                        {"role": "user", "content": prompt},
                    ],
                    timeout_seconds=60,
                )
                llm_spec = _extract_json_object(_extract_llm_content_text(response))
                if llm_spec:
                    _merge_spec_values(next_spec, llm_spec, overwrite=True)
                    return _normalize_spec(next_spec, fallback_skill_id=fallback_id)
            except Exception:
                pass  # fall through to heuristic

        # --- Heuristic fallback (regex extraction) ---
        skill_id = _extract_named_field(text, "skill_id")
        if skill_id:
            next_spec["skill_id"] = skill_id
        name = _extract_named_field(text, "name") or _extract_named_field(text, "名称")
        if name:
            next_spec["name"] = name
        description = _extract_named_field(text, "description") or _extract_named_field(text, "描述")
        if description:
            next_spec["description"] = description
        elif not str(next_spec.get("description") or "").strip():
            first_line = text.splitlines()[0].strip()
            if first_line:
                next_spec["description"] = first_line[:200]

        bullets = _extract_bullets(text)
        if bullets:
            next_spec["steps"] = bullets[:12]
        elif not isinstance(next_spec.get("steps"), list) or not next_spec.get("steps"):
            next_spec["steps"] = [
                "Understand task goals and constraints.",
                "Execute key skill steps and capture evidence.",
                "Return a structured result.",
            ]

        when_to_use = next_spec.get("when_to_use")
        if not isinstance(when_to_use, list):
            when_to_use = []
        if text and not when_to_use:
            when_to_use = [text[:200]]
        next_spec["when_to_use"] = when_to_use

        return _normalize_spec(next_spec, fallback_skill_id=fallback_id)

    def propose(
        self,
        *,
        session_id: str,
        user_input: str,
        current_spec: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        session = self._get(session_id)
        if isinstance(current_spec, dict):
            session["current_spec"] = _normalize_spec(
                current_spec,
                fallback_skill_id=str(session.get("current_spec", {}).get("skill_id") or "skill"),
            )

        text = str(user_input or "").strip()
        if not text:
            raise ValueError("user_input is required")
        session["messages"].append({"role": "user", "content": text})

        before_spec = copy.deepcopy(session["current_spec"])
        next_spec = self._propose_spec_update(current_spec=before_spec, user_input=text)
        changed_keys = _detect_changed_keys(before_spec, next_spec)

        render_preview = self.store.render(next_spec)
        files_preview = render_preview.get("files") if isinstance(render_preview.get("files"), list) else []
        skill_md = next((x for x in files_preview if isinstance(x, dict) and x.get("path") == "SKILL.md"), None)
        cap_json = next(
            (x for x in files_preview if isinstance(x, dict) and x.get("path") == "capability.json"),
            None,
        )

        file_edits: List[Dict[str, Any]] = []
        if skill_md:
            file_edits.append(
                {
                    "path": "SKILL.md",
                    "op": "update",
                    "diff": _truncate(skill_md.get("content") or ""),
                    "truncated": len(_safe_text(skill_md.get("content"))) > 2000,
                }
            )
        if cap_json:
            file_edits.append(
                {
                    "path": "capability.json",
                    "op": "update",
                    "diff": _truncate(cap_json.get("content") or ""),
                    "truncated": len(_safe_text(cap_json.get("content"))) > 2000,
                }
            )

        assistant_message = (
            "Structured updates are ready. Apply the proposal to update the temporary files."
        )
        session["messages"].append({"role": "assistant", "content": assistant_message})
        session["proposal"] = {
            "assistant_message": assistant_message,
            "stage": "proposal",
            "questions": [],
            "file_plan": [
                {"path": "SKILL.md", "reason": "更新技能说明与执行规则"},
                {"path": "capability.json", "reason": "更新结构化配置与权限字段"},
            ],
            "change_summary": changed_keys,
            "file_edits": file_edits,
        }
        session["_pending_spec"] = next_spec
        session["updated_at"] = _utc_now()
        session["revision"] = int(session.get("revision") or 0) + 1
        return self._session_view(session)

    def apply_proposal(self, *, session_id: str) -> Dict[str, Any]:
        session = self._get(session_id)
        pending = session.get("_pending_spec")
        if isinstance(pending, dict):
            session["current_spec"] = _normalize_spec(
                pending,
                fallback_skill_id=str(session.get("current_spec", {}).get("skill_id") or "skill"),
            )
        session["files"] = self._render_files(session["current_spec"])
        session["lint"] = self._lint(session["current_spec"])
        session["_pending_spec"] = None
        session["updated_at"] = _utc_now()
        session["revision"] = int(session.get("revision") or 0) + 1
        return self._session_view(session)

    def commit(self, *, session_id: str) -> Dict[str, Any]:
        session = self._get(session_id)
        if isinstance(session.get("_pending_spec"), dict):
            self.apply_proposal(session_id=session_id)
            session = self._get(session_id)
        saved = self.store.upsert(session["current_spec"])
        session["updated_at"] = _utc_now()
        session["revision"] = int(session.get("revision") or 0) + 1
        return {"skill": saved, "session": self._session_view(session)}

    def delete_session(self, *, session_id: str) -> bool:
        sid = str(session_id or "")
        if not sid:
            return False
        if sid not in self._sessions:
            return False
        self._sessions.pop(sid, None)
        return True


