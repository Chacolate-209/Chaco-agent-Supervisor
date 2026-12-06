from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple


INDEX_FILE_NAME = "skill_index.json"
INDEX_VERSION = 1
_ROOT_SECTION_KEY = "__root__"
_SCRIPT_EXTS = {".py", ".sh", ".js", ".ts", ".ps1"}
_REFERENCE_EXTS = {".md", ".txt", ".json", ".yaml", ".yml", ".csv", ".xml"}
_IGNORED_NAMES = {"SKILL.md", "capability.json", INDEX_FILE_NAME, ".DS_Store"}
_IGNORED_DIR_NAMES = {"__pycache__", ".git", ".pytest_cache", ".mypy_cache"}
_SECTION_RULES: List[Dict[str, Any]] = [
    {
        "tag": "goal",
        "aliases": ["goal", "goals", "objective", "purpose", "overview", "目标", "目的", "简介"],
        "priority": 120,
    },
    {
        "tag": "when_to_use",
        "aliases": ["when to use", "use cases", "usage", "适用场景", "何时使用", "使用场景"],
        "priority": 110,
    },
    {
        "tag": "when_not_to_use",
        "aliases": ["when not to use", "limits", "do not use", "不适用", "何时不要用", "使用限制"],
        "priority": 95,
    },
    {
        "tag": "inputs",
        "aliases": ["inputs", "input", "assumptions", "输入", "前提", "输入假设"],
        "priority": 92,
    },
    {
        "tag": "output",
        "aliases": ["output", "outputs", "result", "deliverable", "输出", "结果", "交付物"],
        "priority": 90,
    },
    {
        "tag": "steps",
        "aliases": ["steps", "workflow", "process", "procedure", "执行步骤", "步骤", "流程"],
        "priority": 108,
    },
    {
        "tag": "scripts",
        "aliases": ["scripts", "script", "automation", "脚本", "自动化"],
        "priority": 84,
    },
    {
        "tag": "tool_scope",
        "aliases": ["tool scope", "tools", "allowed tools", "工具范围", "工具", "可用工具"],
        "priority": 82,
    },
    {
        "tag": "examples",
        "aliases": ["examples", "example", "示例", "例子"],
        "priority": 80,
    },
    {
        "tag": "references",
        "aliases": ["references", "reference", "docs", "文档", "参考", "资料"],
        "priority": 76,
    },
]


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _normalize_text(value: Any) -> str:
    return str(value or "").strip().lower()


def _normalize_heading(value: Any) -> str:
    return re.sub(r"\s+", " ", _normalize_text(value))


def _slugify(value: Any) -> str:
    text = re.sub(r"[^a-z0-9]+", "-", _normalize_heading(value))
    return text.strip("-")


def _tokenize(text: str) -> List[str]:
    raw_terms = re.findall(r"\w+", str(text or "").lower(), flags=re.UNICODE)
    out: List[str] = []
    seen: set[str] = set()
    for raw in raw_terms:
        term = raw.strip()
        if len(term) <= 1 or term in seen:
            continue
        seen.add(term)
        out.append(term)
    return out


def _truncate(text: str, limit: int = 240) -> str:
    value = str(text or "").strip()
    if len(value) <= limit:
        return value
    return value[:limit] + f"...[truncated {len(value) - limit} chars]"


def strip_skill_frontmatter(markdown: str) -> str:
    text = str(markdown or "")
    if not text.startswith("---"):
        return text.strip()
    match = re.match(r"^---\s*\n.*?\n---\s*\n?(.*)$", text, flags=re.DOTALL)
    if not match:
        return text.strip()
    return str(match.group(1) or "").strip()


def split_skill_markdown_sections(markdown: str) -> Dict[str, Dict[str, Any]]:
    sections: Dict[str, Dict[str, Any]] = {
        _ROOT_SECTION_KEY: {
            "section_key": _ROOT_SECTION_KEY,
            "title": "overview",
            "level": 0,
            "content_lines": [],
        }
    }
    current_key = _ROOT_SECTION_KEY
    seen_keys = {_ROOT_SECTION_KEY}

    for line in str(markdown or "").splitlines():
        heading = re.match(r"^\s{0,3}(#{1,6})\s+(.+?)\s*$", line)
        if heading:
            level = len(heading.group(1))
            title = str(heading.group(2) or "").strip() or f"section {len(seen_keys)}"
            base_key = _normalize_heading(title) or f"section {len(seen_keys)}"
            key = base_key
            suffix = 2
            while key in seen_keys:
                key = f"{base_key} #{suffix}"
                suffix += 1
            seen_keys.add(key)
            sections[key] = {
                "section_key": key,
                "title": title,
                "level": level,
                "content_lines": [],
            }
            current_key = key
            continue
        sections[current_key]["content_lines"].append(line)

    out: Dict[str, Dict[str, Any]] = {}
    for key, item in sections.items():
        out[key] = {
            "section_key": key,
            "title": item["title"],
            "level": int(item.get("level") or 0),
            "content": "\n".join(item.get("content_lines") or []).strip(),
        }
    return out


def _coerce_manifest_entries(
    items: Optional[Iterable[Any]],
    *,
    skill_dir: Optional[Path],
) -> List[Dict[str, str]]:
    out: List[Dict[str, str]] = []
    seen: set[str] = set()
    for item in items or []:
        name = ""
        rel_path = ""
        if isinstance(item, dict):
            name = str(item.get("name") or "").strip()
            rel_path = str(item.get("path") or "").strip().replace("\\", "/")
        else:
            name = str(getattr(item, "name", "") or "").strip()
            raw_path = getattr(item, "path", None)
            if raw_path:
                path_obj = Path(str(raw_path))
                if skill_dir is not None:
                    try:
                        rel_path = path_obj.resolve().relative_to(skill_dir.resolve()).as_posix()
                    except Exception:
                        rel_path = path_obj.as_posix()
                else:
                    rel_path = path_obj.as_posix()
        if not rel_path and name:
            rel_path = name
        if not name and rel_path:
            name = Path(rel_path).name
        key = rel_path or name
        if not key or key in seen:
            continue
        seen.add(key)
        out.append({"name": name or Path(key).name, "path": rel_path or key})
    out.sort(key=lambda item: item.get("path") or item.get("name") or "")
    return out


def scan_skill_support_files(skill_dir: Path) -> Tuple[List[Dict[str, str]], List[Dict[str, str]]]:
    scripts: List[Dict[str, str]] = []
    references: List[Dict[str, str]] = []
    root = Path(skill_dir).resolve()
    for file_path in root.rglob("*"):
        if not file_path.is_file():
            continue
        if any(part in _IGNORED_DIR_NAMES for part in file_path.parts):
            continue
        if file_path.name in _IGNORED_NAMES:
            continue
        suffix = file_path.suffix.lower()
        rel_path = file_path.relative_to(root).as_posix()
        item = {"name": file_path.name, "path": rel_path}
        if suffix in _SCRIPT_EXTS:
            scripts.append(item)
        elif suffix in _REFERENCE_EXTS:
            references.append(item)
    scripts.sort(key=lambda item: item["path"])
    references.sort(key=lambda item: item["path"])
    return scripts, references


def _content_sha1(markdown: str) -> str:
    body = strip_skill_frontmatter(markdown)
    return hashlib.sha1(body.encode("utf-8")).hexdigest()


def _manifest_signature(entries: List[Dict[str, str]]) -> str:
    text = "\n".join(f"{item.get('path') or ''}|{item.get('name') or ''}" for item in entries)
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def _classify_section(title: str, *, is_root: bool = False) -> Tuple[List[str], List[str], int]:
    if is_root:
        return ["overview"], ["overview"], 40

    normalized = _normalize_heading(title)
    tags: List[str] = []
    aliases: List[str] = []
    priority = 20
    for rule in _SECTION_RULES:
        rule_aliases = [str(item) for item in rule.get("aliases") or []]
        normalized_aliases = [_normalize_heading(alias) for alias in rule_aliases]
        if any(alias and alias in normalized for alias in normalized_aliases):
            tag = str(rule.get("tag") or "").strip()
            if tag and tag not in tags:
                tags.append(tag)
            for alias in rule_aliases:
                if alias not in aliases:
                    aliases.append(alias)
            priority = max(priority, int(rule.get("priority") or 20))
    return tags, aliases, priority


def _build_preview(content: str) -> str:
    lines = [line.strip() for line in str(content or "").splitlines() if line.strip()]
    return _truncate(" | ".join(lines[:4]), 240)


def _collect_global_keywords(
    *,
    skill_id: str,
    skill_name: str,
    capability_spec: Optional[Dict[str, Any]],
) -> List[str]:
    raw_items: List[str] = [skill_id, skill_name]
    if isinstance(capability_spec, dict):
        raw_items.append(str(capability_spec.get("description") or ""))
        for key in ("when_to_use", "when_not_to_use", "steps"):
            value = capability_spec.get(key)
            if isinstance(value, list):
                raw_items.extend(str(item) for item in value)
        triggers = capability_spec.get("triggers") if isinstance(capability_spec.get("triggers"), dict) else {}
        for key in ("positive", "negative"):
            value = triggers.get(key)
            if isinstance(value, list):
                raw_items.extend(str(item) for item in value)

    out: List[str] = []
    seen: set[str] = set()
    for item in raw_items:
        for token in _tokenize(item):
            if token in seen:
                continue
            seen.add(token)
            out.append(token)
            if len(out) >= 32:
                return out
    return out


def build_skill_index(
    markdown: str,
    *,
    skill_id: str,
    skill_name: str = "",
    scripts: Optional[Iterable[Any]] = None,
    references: Optional[Iterable[Any]] = None,
    skill_dir: Optional[Path] = None,
    capability_spec: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    body = strip_skill_frontmatter(markdown)
    section_map = split_skill_markdown_sections(body)
    script_entries = _coerce_manifest_entries(scripts, skill_dir=skill_dir)
    reference_entries = _coerce_manifest_entries(references, skill_dir=skill_dir)

    sections: List[Dict[str, Any]] = []
    for key, item in section_map.items():
        content = str(item.get("content") or "").strip()
        title = str(item.get("title") or "overview").strip() or "overview"
        tags, aliases, priority = _classify_section(title, is_root=(key == _ROOT_SECTION_KEY))
        sections.append(
            {
                "section_key": key,
                "section_id": _slugify(title) or ("overview" if key == _ROOT_SECTION_KEY else key),
                "title": title,
                "level": int(item.get("level") or 0),
                "priority": priority,
                "tags": tags,
                "aliases": aliases,
                "preview": _build_preview(content),
                "char_count": len(content),
                "line_count": len(content.splitlines()) if content else 0,
            }
        )

    return {
        "version": INDEX_VERSION,
        "generated_at": _utc_now(),
        "generated_from": "SKILL.md",
        "skill_id": str(skill_id or "").strip(),
        "skill_name": str(skill_name or skill_id).strip() or str(skill_id or "").strip(),
        "content_sha1": _content_sha1(markdown),
        "scripts_signature": _manifest_signature(script_entries),
        "references_signature": _manifest_signature(reference_entries),
        "keywords": _collect_global_keywords(
            skill_id=str(skill_id or "").strip(),
            skill_name=str(skill_name or skill_id).strip(),
            capability_spec=capability_spec,
        ),
        "scripts": script_entries,
        "references": reference_entries,
        "sections": sections,
    }


def read_skill_index(path: Path) -> Dict[str, Any]:
    file_path = Path(path).resolve()
    if not file_path.exists():
        return {}
    try:
        payload = json.loads(file_path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def write_skill_index(path: Path, payload: Dict[str, Any]) -> None:
    file_path = Path(path).resolve()
    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def load_or_build_skill_index(
    *,
    skill_dir: Optional[Path],
    markdown: str,
    skill_id: str,
    skill_name: str = "",
    scripts: Optional[Iterable[Any]] = None,
    references: Optional[Iterable[Any]] = None,
    capability_spec: Optional[Dict[str, Any]] = None,
    persist: bool = False,
) -> Dict[str, Any]:
    resolved_skill_dir = Path(skill_dir).resolve() if skill_dir is not None else None
    script_entries = _coerce_manifest_entries(scripts, skill_dir=resolved_skill_dir)
    reference_entries = _coerce_manifest_entries(references, skill_dir=resolved_skill_dir)
    expected_content_sha1 = _content_sha1(markdown)
    expected_scripts_signature = _manifest_signature(script_entries)
    expected_references_signature = _manifest_signature(reference_entries)

    if resolved_skill_dir is not None:
        index_path = resolved_skill_dir / INDEX_FILE_NAME
        existing = read_skill_index(index_path)
        if (
            existing
            and int(existing.get("version") or 0) == INDEX_VERSION
            and str(existing.get("skill_id") or "").strip() == str(skill_id or "").strip()
            and str(existing.get("content_sha1") or "") == expected_content_sha1
            and str(existing.get("scripts_signature") or "") == expected_scripts_signature
            and str(existing.get("references_signature") or "") == expected_references_signature
        ):
            return existing

    payload = build_skill_index(
        markdown,
        skill_id=skill_id,
        skill_name=skill_name,
        scripts=script_entries,
        references=reference_entries,
        skill_dir=resolved_skill_dir,
        capability_spec=capability_spec,
    )
    if persist and resolved_skill_dir is not None:
        write_skill_index(resolved_skill_dir / INDEX_FILE_NAME, payload)
    return payload


def build_skill_index_for_directory(
    skill_dir: str | Path,
    *,
    capability_spec: Optional[Dict[str, Any]] = None,
    persist: bool = False,
) -> Dict[str, Any]:
    root = Path(skill_dir).resolve()
    skill_md = root / "SKILL.md"
    if not skill_md.exists():
        raise FileNotFoundError(f"SKILL.md not found: {skill_md}")

    markdown = skill_md.read_text(encoding="utf-8")
    scripts, references = scan_skill_support_files(root)
    skill_name = root.name
    if isinstance(capability_spec, dict):
        skill_name = str(capability_spec.get("name") or root.name).strip() or root.name

    return load_or_build_skill_index(
        skill_dir=root,
        markdown=markdown,
        skill_id=root.name,
        skill_name=skill_name,
        scripts=scripts,
        references=references,
        capability_spec=capability_spec,
        persist=persist,
    )


def select_skill_sections(
    *,
    query: str,
    skill_index: Optional[Dict[str, Any]],
    limit: int = 5,
) -> List[str]:
    sections = skill_index.get("sections") if isinstance(skill_index, dict) else []
    if not isinstance(sections, list):
        return []

    query_text = _normalize_text(query)
    query_terms = _tokenize(query_text)
    scored: List[Tuple[float, int, int, str]] = []
    for position, item in enumerate(sections):
        if not isinstance(item, dict):
            continue
        section_key = str(item.get("section_key") or "").strip()
        if not section_key:
            continue

        priority = int(item.get("priority") or 0)
        title = _normalize_heading(item.get("title"))
        aliases = [_normalize_heading(alias) for alias in item.get("aliases") or [] if str(alias).strip()]
        tags = [_normalize_heading(tag) for tag in item.get("tags") or [] if str(tag).strip()]
        preview = _normalize_text(item.get("preview"))
        search_text = " ".join([title, *aliases, *tags, preview]).strip()

        score = float(priority)
        if title and title in query_text:
            score += 40.0
        for alias in aliases:
            if alias and alias in query_text:
                score += 35.0
        for tag in tags:
            if tag and tag in query_text:
                score += 22.0
        for term in query_terms:
            if term and term in search_text:
                score += 9.0
        if section_key == _ROOT_SECTION_KEY:
            score -= 8.0

        scored.append((score, priority, -position, section_key))

    scored.sort(reverse=True)
    selected = [key for score, _, _, key in scored if score > 0][: max(1, int(limit or 1))]
    if selected:
        return selected

    fallback = [
        str(item.get("section_key") or "").strip()
        for item in sections
        if isinstance(item, dict) and str(item.get("section_key") or "").strip()
    ]
    return fallback[: max(1, int(limit or 1))]
