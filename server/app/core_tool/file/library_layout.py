from __future__ import annotations

"""Semantic warehouse layout under data/chaco.

Physical zones (not by file extension):
  - library/     formal archived materials (eligible for warehouse location search)
  - notes/       human / FloatMD notes (eligible for warehouse location search)
  - source_hub/  Source Hub publish copies (eligible for warehouse location search)
  - weekly_reports/ reviewed weekly reports (eligible for warehouse location search)
  - temp/        staging / 临时区 (not library-searchable; phone + desktop visible)
  - agent/, teamwork/, _internal/, projects/  system zones

Legacy alias:
  - current_work/  → same role as temp/ (compat reads; new writes use temp/)

Extension → category label still lives on FileOrganizer.get_file_category
and is stored as summary file_type. Folders no longer encode type.
"""

from typing import Any, Dict, FrozenSet, Mapping, Optional

# Formal archive target for uploads / 「整理归档」.
LIBRARY_ROOT = "library"
NOTES_ROOT = "notes"
SOURCE_HUB_ROOT = "source_hub"
WEEKLY_REPORTS_ROOT = "weekly_reports"

# Canonical staging / temporary zone (phone "临时区", steward toolkit default work_dir).
TEMP_ROOT = "temp"
# Legacy folder name kept for path compatibility.
LEGACY_TEMP_ROOT = "current_work"
# Back-compat export used across older call sites (now equals TEMP_ROOT).
CURRENT_WORK_ROOT = TEMP_ROOT

STAGING_ROOTS: FrozenSet[str] = frozenset({TEMP_ROOT, LEGACY_TEMP_ROOT})

# Toolkit warehouse-location search may inspect these roots. This does not make
# every file part of the supervisor knowledge base; that requires explicit
# enrollment through manual_knowledge_base.
LIBRARY_SEARCHABLE_ROOTS: FrozenSet[str] = frozenset(
    {
        LIBRARY_ROOT,
        NOTES_ROOT,
        SOURCE_HUB_ROOT,
        WEEKLY_REPORTS_ROOT,
    }
)

# Source Hub publish copies under data/chaco/source_hub/<channel>/...
SOURCE_HUB_CHANNELS: FrozenSet[str] = frozenset(
    {"topic_news", "bilibili", "github", "skills"}
)
SOURCE_CHANNEL_FILE_DOMAINS: FrozenSet[str] = frozenset({"topic_news", "source_hub"})
_SOURCE_HUB_MODULE_MARKERS: FrozenSet[str] = frozenset(
    {"source-hub", "source_hub", "topic-news-report", "topic_news", "topic-news"}
)

# Prefixes that should not receive managed library summaries / are staging or internal.
UNMANAGED_SUMMARY_PREFIXES: tuple[str, ...] = (
    f"{TEMP_ROOT}/",
    f"{LEGACY_TEMP_ROOT}/",
    "agent/",
    "teamwork/",
    "projects/",
    "_internal/",
)

# Retired extension-based folders (removed from disk). Kept only for one-shot migration.
LEGACY_TYPE_ROOTS: FrozenSet[str] = frozenset(
    {"documents", "images", "tables", "code", "audio", "video", "archives", "others"}
)


def normalize_rel_path(path_text: str) -> str:
    text = str(path_text or "").strip().replace("\\", "/").lstrip("./").strip("/")
    return text


def first_path_segment(path_text: str) -> str:
    normalized = normalize_rel_path(path_text)
    if not normalized:
        return ""
    return normalized.split("/", 1)[0].strip().lower()


def is_staging_path(path_text: str) -> bool:
    """True if path is under temp/ or legacy current_work/."""
    return first_path_segment(path_text) in STAGING_ROOTS


def is_library_searchable_path(path_text: str) -> bool:
    """True if path is under a zone agents may search as library material."""
    first = first_path_segment(path_text)
    if not first:
        return False
    # Require nested path (file inside zone), not the zone dir itself as a "file".
    normalized = normalize_rel_path(path_text)
    if "/" not in normalized:
        return False
    return first in LIBRARY_SEARCHABLE_ROOTS


# Back-compat alias used across older call sites.
def is_archived_library_path(path_text: str) -> bool:
    return is_library_searchable_path(path_text)


def library_searchable_dir_names() -> set[str]:
    return set(LIBRARY_SEARCHABLE_ROOTS)


def canonicalize_staging_rel_path(path_text: str) -> str:
    """Rewrite legacy current_work/... → temp/...; leave other paths unchanged."""
    normalized = normalize_rel_path(path_text)
    if not normalized:
        return ""
    first = first_path_segment(normalized)
    if first == LEGACY_TEMP_ROOT:
        rest = normalized.split("/", 1)[1] if "/" in normalized else ""
        return f"{TEMP_ROOT}/{rest}" if rest else TEMP_ROOT
    return normalized


def staging_scope_aliases() -> FrozenSet[str]:
    """API scope keys accepted for the staging zone."""
    return frozenset({TEMP_ROOT, LEGACY_TEMP_ROOT, "staging", "workspace"})


def infer_source_hub_channel(path_text: str, explicit_channel: str = "") -> str:
    """Return source-hub channel id from an explicit value or warehouse path."""
    explicit = str(explicit_channel or "").strip().lower()
    if explicit in SOURCE_HUB_CHANNELS:
        return explicit
    parts = [part for part in normalize_rel_path(path_text).split("/") if part]
    for idx, part in enumerate(parts):
        if part != SOURCE_HUB_ROOT or idx + 1 >= len(parts):
            continue
        nxt = str(parts[idx + 1] or "").strip().lower()
        if nxt == "archives" and idx + 2 < len(parts):
            nxt = str(parts[idx + 2] or "").strip().lower()
        if nxt in SOURCE_HUB_CHANNELS:
            return nxt
        return nxt
    return explicit


def infer_warehouse_summary_metadata(
    path_text: str,
    *,
    channel: str = "",
    extra: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Metadata for published Source Hub copies. Empty for ordinary library/notes files."""
    out: Dict[str, Any] = {}
    if extra:
        for key, value in extra.items():
            if value in (None, ""):
                continue
            out[key] = value
    ch = infer_source_hub_channel(path_text, str(out.get("channel") or channel or ""))
    if not ch:
        return out
    if ch == "topic_news":
        out.setdefault("library_domain", "topic_news")
        out.setdefault("content_kind", "news_article")
    else:
        out.setdefault("library_domain", "source_hub")
        out.setdefault("content_kind", "source_material")
    out.setdefault("source_module", "source-hub")
    out["channel"] = ch
    return out


def is_source_channel_material(
    row: Optional[Mapping[str, Any]] = None,
    path_text: str = "",
) -> bool:
    """True if this warehouse file is a Source Hub / topic-news publish copy."""
    data = dict(row or {})
    path = normalize_rel_path(path_text or str(data.get("file_path") or ""))
    domain = str(data.get("library_domain") or "").strip().lower()
    module = str(data.get("source_module") or "").strip().lower()
    channel = str(data.get("channel") or "").strip().lower()
    kind = str(data.get("content_kind") or "").strip().lower()
    if domain in SOURCE_CHANNEL_FILE_DOMAINS:
        return True
    if channel in SOURCE_HUB_CHANNELS or infer_source_hub_channel(path, channel):
        return True
    if module in _SOURCE_HUB_MODULE_MARKERS or "source-hub" in module or "topic-news" in module:
        return True
    if kind in {"news_article", "news_report"} or "topic_news" in kind:
        return True
    return first_path_segment(path) == SOURCE_HUB_ROOT
