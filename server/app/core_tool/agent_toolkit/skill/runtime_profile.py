from __future__ import annotations

from typing import Any, Dict, Iterable, Mapping, Sequence, Tuple

from server.app.core_tool.agent_toolkit.skill.dispatch import (
    infer_dispatch_mode,
    infer_native_executor,
)
from server.app.core_tool.agent_toolkit.skill.loader import load_skills
from server.app.core_tool.agent_toolkit.skill.schema import SkillSchema
from server.app.core_tool.agent_toolkit.skill.skill_index import (
    build_skill_index,
    select_skill_sections,
    split_skill_markdown_sections,
    strip_skill_frontmatter,
)

_SKILL_SECTION_LIMIT = 5
_SKILL_SECTION_TEXT_LIMIT = 10_000


def _normalize_text(value: Any) -> str:
    return str(value or "").strip().lower().replace("-", "_")


def _normalize_text_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        text = value.strip()
        return [text] if text else []
    if not isinstance(value, (list, tuple, set)):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in value:
        text = str(item or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        out.append(text)
    return out


def _truncate(text: str, limit: int) -> str:
    value = str(text or "").strip()
    if len(value) <= limit:
        return value
    return value[:limit] + f"\n...[truncated {len(value) - limit} chars]"


def _summarize_binding_config(binding_config: Mapping[str, Any] | None) -> str:
    if not isinstance(binding_config, Mapping):
        return ""

    parts: list[str] = []
    profile_id = str(binding_config.get("profile_id") or "").strip()
    if profile_id:
        parts.append(f"profile={profile_id}")

    allowed_tool_keys = _normalize_text_list(binding_config.get("allowed_tool_keys"))
    if allowed_tool_keys:
        parts.append("tools=" + ", ".join(allowed_tool_keys[:4]))

    allowed_mcp_servers = _normalize_text_list(binding_config.get("allowed_mcp_servers"))
    if allowed_mcp_servers:
        parts.append("mcp_servers=" + ", ".join(allowed_mcp_servers[:3]))

    allowed_mcp_tools = _normalize_text_list(binding_config.get("allowed_mcp_tools"))
    if allowed_mcp_tools:
        parts.append("mcp_tools=" + ", ".join(allowed_mcp_tools[:4]))

    return "; ".join(parts)


def infer_skill_execution_mode(spec: Mapping[str, Any] | None) -> str:
    if not isinstance(spec, Mapping):
        return "inline"

    metadata = spec.get("metadata") if isinstance(spec.get("metadata"), Mapping) else {}
    for raw_value in (
        spec.get("context"),
        spec.get("skill_context"),
        metadata.get("context"),
        metadata.get("skill_context"),
    ):
        explicit = _normalize_text(raw_value)
        if explicit in {"native", "inline", "fork"}:
            return explicit

    if infer_dispatch_mode(spec) == "native" or infer_native_executor(spec):
        return "native"

    run_type = _normalize_text(spec.get("run_type") or spec.get("runType"))
    impl = spec.get("impl") if isinstance(spec.get("impl"), Mapping) else {}
    impl_kind = _normalize_text(impl.get("kind") or impl.get("type"))
    if run_type in {"scripted", "script", "executable"}:
        return "fork"
    if impl_kind in {"script", "shell", "python"}:
        return "fork"

    return "inline"


def split_skill_specs_by_execution(
    skill_specs: Mapping[str, Dict[str, Any]] | None,
) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    inline_specs: Dict[str, Dict[str, Any]] = {}
    fork_specs: Dict[str, Dict[str, Any]] = {}
    native_specs: Dict[str, Dict[str, Any]] = {}

    for raw_skill_id, raw_spec in (skill_specs or {}).items():
        skill_id = str(raw_skill_id or "").strip()
        if not skill_id or not isinstance(raw_spec, dict):
            continue
        copied = dict(raw_spec)
        mode = infer_skill_execution_mode(copied)
        if mode == "native":
            native_specs[skill_id] = copied
        elif mode == "fork":
            fork_specs[skill_id] = copied
        else:
            inline_specs[skill_id] = copied

    return inline_specs, fork_specs, native_specs


def load_skill_schemas(skill_paths: Iterable[str]) -> dict[str, SkillSchema]:
    loaded = load_skills(list(skill_paths or []))
    out: dict[str, SkillSchema] = {}
    for key, skill in loaded.items():
        skill_id = str(key).split("@", 1)[0]
        if skill_id and skill_id not in out:
            out[skill_id] = skill
    return out


def build_skill_context_text(
    *,
    skill: SkillSchema,
    spec: Mapping[str, Any] | None,
    query: str,
    section_limit: int = _SKILL_SECTION_LIMIT,
    text_limit: int = _SKILL_SECTION_TEXT_LIMIT,
) -> str:
    body = strip_skill_frontmatter(skill.content)
    sections = split_skill_markdown_sections(body)
    skill_index = skill.skill_index or build_skill_index(
        skill.content,
        skill_id=skill.skill_id,
        skill_name=skill.name,
        scripts=skill.scripts,
        references=skill.references,
        skill_dir=skill.skill_path,
        capability_spec=dict(spec or {}),
    )
    selected = select_skill_sections(
        query=query,
        skill_index=skill_index,
        limit=section_limit,
    )

    if not selected and "__root__" in sections and str(sections["__root__"].get("content") or "").strip():
        selected = ["__root__"]

    blocks: list[str] = []
    for section_key in selected[:section_limit]:
        section = sections.get(section_key) if isinstance(sections.get(section_key), dict) else {}
        content = str(section.get("content") or "").strip()
        if not content:
            continue
        title = "overview" if section_key == "__root__" else str(section.get("title") or section_key)
        blocks.append(f"## {title}\n{_truncate(content, 2200)}")

    if skill.scripts:
        script_lines: list[str] = []
        for script in skill.scripts[:12]:
            try:
                rel_path = script.path.resolve().relative_to(skill.skill_path).as_posix()
            except Exception:
                rel_path = script.name
            script_lines.append(f"- {rel_path}")
        blocks.append("## scripts\n" + "\n".join(script_lines))

    text = "\n\n".join(blocks).strip()
    return _truncate(text, text_limit)


def build_inline_skill_system_prompt(
    *,
    skill_paths: Sequence[str],
    skill_specs: Mapping[str, Dict[str, Any]] | None,
    skill_configs: Mapping[str, Dict[str, Any]] | None = None,
    query: str,
) -> str:
    selected_specs = {
        str(skill_id or "").strip(): dict(spec)
        for skill_id, spec in (skill_specs or {}).items()
        if str(skill_id or "").strip() and isinstance(spec, dict)
    }
    if not selected_specs:
        return ""

    loaded = load_skill_schemas(skill_paths)
    manifest_lines: list[str] = []
    blocks: list[str] = []
    for skill_id in selected_specs.keys():
        skill = loaded.get(skill_id)
        if skill is None:
            continue
        spec = selected_specs[skill_id]
        name = str(spec.get("name") or skill.name or skill_id).strip() or skill_id
        description = str(spec.get("description") or skill.description or "").strip()
        when_to_use = _normalize_text_list(spec.get("when_to_use"))[:4]
        binding_config = (
            dict(skill_configs.get(skill_id) or {})
            if isinstance(skill_configs, Mapping)
            else {}
        )
        binding_summary = _summarize_binding_config(binding_config)
        context_text = build_skill_context_text(skill=skill, spec=spec, query=query)
        manifest_line = f"- `{skill_id}` ({name})"
        if description:
            manifest_line += f": {description}"
        if when_to_use:
            manifest_line += f" | use: {'; '.join(when_to_use[:2])}"
        if binding_summary:
            manifest_line += f" | binding: {binding_summary}"
        manifest_lines.append(manifest_line)

        lines = [f"### skill `{skill_id}` ({name})"]
        if description:
            lines.append(f"description: {description}")
        if when_to_use:
            lines.append("when_to_use:")
            lines.extend([f"- {item}" for item in when_to_use])
        if binding_summary:
            lines.append(f"binding: {binding_summary}")
        if context_text:
            lines.append("[skill instructions]")
            lines.append(context_text)
        lines.append(
            "Apply this skill inline when the current task matches its scope. "
            "Do not call a separate skill tool for this inline skill."
        )
        blocks.append("\n".join(lines).strip())

    if not blocks:
        return ""

    header = [
        "[selected inline skills]",
        "The following frontend-selected skills are active for this task.",
        "Follow their instructions when relevant, but do not re-decide whether they are enabled.",
    ]
    prompt_parts = header + [""]
    if manifest_lines:
        prompt_parts.extend(["[skill manifest]", *manifest_lines, ""])
    prompt_parts.extend(["[skill details]", *blocks])
    return "\n".join(prompt_parts).strip()
