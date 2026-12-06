from __future__ import annotations

"""Publish selected Source Hub materials into the system file warehouse (data/chaco)."""


import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from server.app.core_tool.file.chaco_file_manager import chaco_manager
from server.app.core_tool.file.file_summary_manager import file_summary_manager
from server.app.core_tool.file.library_layout import infer_warehouse_summary_metadata
from server.app.core_tool.file.workspace_state_store import list_recent_imports, record_recent_imports

from .library_store import materials_library_store
from .archive_store import materials_archive_store


CHANNEL_LABELS = {
    "topic_news": "专题新闻",
    "github": "GitHub",
    "bilibili": "B站",
}


def _now_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")


def _safe_name(value: str) -> str:
    raw = re.sub(r"[^A-Za-z0-9_.\u4e00-\u9fff-]+", "-", str(value or "").strip()).strip("-._")
    return (raw[:80] or "item")


def _publish_summary_metadata(
    rel_path: str,
    *,
    channel: str = "",
    item_id: str = "",
    content_kind: str = "",
    quality_status: str = "",
    quality_reason: str = "",
) -> Dict[str, Any]:
    extra: Dict[str, Any] = {}
    if item_id:
        extra["item_id"] = item_id
    if content_kind:
        extra["content_kind"] = content_kind
    if quality_status:
        extra["quality_status"] = quality_status
    if quality_reason:
        extra["quality_reason"] = quality_reason
    return infer_warehouse_summary_metadata(rel_path, channel=channel, extra=extra)


def _collect_files_for_item(item: Dict[str, Any]) -> List[Path]:
    payload = item.get("payload") if isinstance(item.get("payload"), dict) else {}
    extra = item.get("extra") if isinstance(item.get("extra"), dict) else {}
    candidates: List[str] = []
    for key in (
        "source_path",
        "local_file_path",
        "local_markdown_path",
        "note_path",
        "transcript_path",
        "local_audio_path",
        "full_text_path",
    ):
        for bag in (item, payload, extra):
            val = bag.get(key) if isinstance(bag, dict) else None
            if val:
                candidates.append(str(val))
    # Optional multi-file / directory payloads (skills packages, etc.)
    for key in ("local_paths", "files", "downloaded_files"):
        for bag in (item, payload, extra):
            val = bag.get(key) if isinstance(bag, dict) else None
            if isinstance(val, list):
                candidates.extend(str(x) for x in val if str(x).strip())
    dir_candidates: List[str] = []
    for key in ("local_dir", "skill_dir", "download_dir"):
        for bag in (item, payload, extra):
            val = bag.get(key) if isinstance(bag, dict) else None
            if val:
                dir_candidates.append(str(val))

    out: List[Path] = []
    seen: set[str] = set()

    def _add_file(p: Path) -> None:
        try:
            p = p.expanduser().resolve()
        except Exception:
            return
        if not p.is_file():
            return
        key = str(p)
        if key in seen:
            return
        seen.add(key)
        out.append(p)

    for c in candidates:
        _add_file(Path(c))
    for d in dir_candidates:
        root = Path(d).expanduser()
        try:
            root = root.resolve()
        except Exception:
            continue
        if root.is_file():
            _add_file(root)
            continue
        if not root.is_dir():
            continue
        for p in root.rglob("*"):
            if p.is_file():
                _add_file(p)
    return out


def _write_stub_markdown(item: Dict[str, Any], dest_dir: Path) -> Path:
    title = str(item.get("title") or item.get("item_id") or "material")
    path = dest_dir / f"{_safe_name(title)}.md"
    payload = item.get("payload") if isinstance(item.get("payload"), dict) else {}
    lines = [
        f"# {title}",
        "",
        f"- channel: `{item.get('channel') or ''}`",
        f"- media_type: `{item.get('media_type') or ''}`",
        f"- status: `{item.get('status') or ''}`",
        f"- url: {item.get('url') or ''}",
        f"- item_id: `{item.get('item_id') or ''}`",
        "",
        "## Summary",
        "",
        str(item.get("summary") or "（无摘要）"),
        "",
    ]
    if payload:
        note_path = payload.get("note_path") or ""
        transcript_path = payload.get("transcript_path") or ""
        if note_path or transcript_path:
            lines.extend(["## Local artifacts", ""])
            if note_path:
                lines.append(f"- note: `{note_path}`")
            if transcript_path:
                lines.append(f"- transcript: `{transcript_path}`")
            lines.append("")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


DEFAULT_PUBLISH_DESTINATION = "weekly_reports/source_hub"
DEFAULT_ARCHIVE_PUBLISH_DESTINATION = "weekly_reports/source_hub/archives"
_WAREHOUSE_ROOT = "source_hub"
_WAREHOUSE_PREFIX = "source_hub/"
_LEGACY_WAREHOUSE_ROOT = "current_work/source_hub"
_LEGACY_WAREHOUSE_PREFIX = "current_work/source_hub/"


def _iso_week(value: str) -> str:
    text = str(value or "").strip()
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except Exception:
        moment = datetime.now(timezone.utc)
    year, week, _ = moment.isocalendar()
    return f"{year}-W{week:02d}"


def _digest_markdown(*, channel: str, week: str, items: List[Dict[str, Any]]) -> str:
    """Description first, then a clean list.  Never inlines full text."""
    label = CHANNEL_LABELS.get(channel, channel or "source_hub")
    dates = sorted(
        str(item.get("created_at") or "")[:10]
        for item in items
        if str(item.get("created_at") or "").strip()
    )
    span = f"{dates[0]} ~ {dates[-1]}" if dates else "本周"
    lines = [
        f"# 知识周报 · {label} · {week}",
        "",
        f"> {weekly_description(channel, items)}以下为清单与摘要，原文留在信源缓存。",
        "",
        "## 概览",
        "",
        f"- 频道：{label}",
        f"- 时间：{span}",
        f"- 条目：{len(items)}",
    ]
    lines.extend(["", "## 清单", ""])
    ordered = sorted(items, key=lambda item: str(item.get("created_at") or ""), reverse=True)
    for index, item in enumerate(ordered, 1):
        title = str(item.get("title") or item.get("item_id") or "未命名").strip()
        lines.append(f"{index}. **{title}**")
        created = str(item.get("created_at") or "")[:10]
        if created:
            lines.append(f"   - 日期：{created}")
        summary = " ".join(str(item.get("summary") or "").split())
        if summary:
            lines.append(f"   - 摘要：{summary[:200]}")
        url = str(item.get("url") or "").strip()
        if url:
            lines.append(f"   - 链接：{url}")
        lines.append(f"   - 状态：{str(item.get('status') or 'saved')}")
    return "\n".join(lines).strip() + "\n"


def iso_week(value: str = "") -> str:
    """ISO week key (YYYY-Www) for an item timestamp; empty means now."""
    return _iso_week(value)


def weekly_description(channel: str, items: List[Dict[str, Any]]) -> str:
    label = CHANNEL_LABELS.get(channel, channel or "source_hub")
    dates = sorted(str(item.get("created_at") or "")[:10] for item in items if str(item.get("created_at") or "").strip())
    span = f"{dates[0]} ~ {dates[-1]}" if dates else "本周"
    tags: List[str] = []
    for item in items:
        for tag in item.get("tags") or []:
            text = str(tag or "").strip()
            if text and text not in tags:
                tags.append(text)
    text = f"{label}该周共收录 {len(items)} 条，覆盖 {span}。"
    if tags:
        text += f"关键词：{'、'.join(tags[:6])}。"
    return text


def _digest_item_fields(item: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "item_id": str(item.get("item_id") or "").strip(),
        "title": str(item.get("title") or "").strip(),
        "summary": " ".join(str(item.get("summary") or "").split()),
        "url": str(item.get("url") or "").strip(),
        "created_at": str(item.get("created_at") or "").strip(),
        "status": str(item.get("status") or "saved").strip() or "saved",
        "tags": [str(tag).strip() for tag in (item.get("tags") or []) if str(tag).strip()],
    }


def _merge_digest_items(existing_path: Path, new_items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Incrementally merge by item_id so a later batch never drops earlier picks."""
    merged: Dict[str, Dict[str, Any]] = {}
    if existing_path.is_file():
        try:
            payload = json.loads(existing_path.read_text(encoding="utf-8"))
            for row in payload.get("items") or []:
                if isinstance(row, dict) and str(row.get("item_id") or "").strip():
                    merged[str(row["item_id"])] = _digest_item_fields(row)
        except Exception:
            merged = {}
    for item in new_items:
        fields = _digest_item_fields(item)
        if fields["item_id"]:
            merged[fields["item_id"]] = fields
    return list(merged.values())


def publish_weekly_digests_to_chaco(
    item_ids: Sequence[str],
    *,
    destination: str = "weekly_reports/source_hub",
) -> Dict[str, Any]:
    """Write one digest markdown per channel per ISO week; no article bodies.

    Digests live under ``weekly_reports/`` so they share the knowledge-report
    lane instead of appearing as a second "source hub" copy.
    """
    dest_rel = str(destination or "weekly_reports/source_hub").strip().strip("/") or "weekly_reports/source_hub"
    if dest_rel in {"source_hub", "source_hub/", "source_hub/weekly", "source_hub/weekly/"}:
        dest_rel = "weekly_reports/source_hub"
    root = Path(chaco_manager.chaco_folder).resolve()
    dest_root = (root / dest_rel).resolve()
    try:
        dest_root.relative_to(root)
    except Exception as exc:
        raise ValueError("destination must be inside chaco root") from exc

    groups: Dict[tuple, List[Dict[str, Any]]] = {}
    skipped: List[Dict[str, Any]] = []
    for raw_id in item_ids or []:
        item_id = str(raw_id or "").strip()
        if not item_id:
            continue
        item_obj = materials_library_store.get_item(item_id)
        if item_obj is None:
            skipped.append({"item_id": item_id, "reason": "not_found"})
            continue
        item = item_obj.to_dict()
        key = (_iso_week(str(item.get("created_at") or "")), str(item.get("channel") or "source_hub"))
        groups.setdefault(key, []).append(item)

    published: List[Dict[str, Any]] = []
    recent: List[Dict[str, Any]] = []
    for (week, channel), items in sorted(groups.items()):
        rel = f"{dest_rel}/{week}/{_safe_name(channel)}.md"
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        sidecar = target.with_suffix(".json")
        digest_items = _merge_digest_items(sidecar, items)
        target.write_text(_digest_markdown(channel=channel, week=week, items=digest_items), encoding="utf-8")
        pushed_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        for item in items:
            try:
                record = materials_library_store.get_item(str(item.get("item_id") or ""))
                if record is None:
                    continue
                payload = record.to_dict()
                extra = dict(payload.get("extra") or {})
                extra["last_pushed_at"] = pushed_at
                extra["weekly_digest"] = rel
                payload["extra"] = extra
                materials_library_store.upsert_item(payload)
            except Exception:
                continue
        sidecar.write_text(
            json.dumps({"week": week, "channel": channel, "items": digest_items}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        try:
            chaco_manager.generate_file_summaries_for_new_files(
                [rel],
                metadata=infer_warehouse_summary_metadata(
                    rel,
                    channel=channel,
                    extra={"weekly_digest": True},
                ),
            )
        except Exception:
            pass
        recent.append(
            {
                "path": rel,
                "name": target.name,
                "source_path": f"source_hub://weekly/{week}/{channel}",
                "imported_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                "channel": channel,
                "title": f"知识周报 · {CHANNEL_LABELS.get(channel, channel)} · {week}",
            }
        )
        published.append(
            {
                "week": week,
                "channel": channel,
                "title": f"知识周报 · {CHANNEL_LABELS.get(channel, channel)} · {week}",
                "path": rel,
                "item_count": len(digest_items),
                "item_ids": [str(item.get("item_id") or "") for item in digest_items],
                "files": [rel],
            }
        )

    if recent:
        try:
            record_recent_imports(recent)
        except Exception:
            pass
    try:
        chaco_manager._clear_file_search_cache()  # noqa: SLF001
    except Exception:
        pass
    return {
        "ok": True,
        "destination": dest_rel,
        "chaco_root": str(root),
        "published_count": len(published),
        "file_count": len(published),
        "published": published,
        "skipped": skipped,
        "digest": True,
    }


def publish_items_to_chaco(
    item_ids: Sequence[str],
    *,
    destination: str = DEFAULT_PUBLISH_DESTINATION,
    include_stub: bool = True,
    organize: bool = False,
    as_digest: bool = True,
) -> Dict[str, Any]:
    """Source Hub ingestion is digest-only: one weekly list per channel.

    ``as_digest`` and the legacy flags are accepted for API compatibility but
    no longer copy article bodies into the warehouse.
    """
    return publish_weekly_digests_to_chaco(item_ids, destination=destination)


def publish_archive_to_chaco(
    archive_id: str,
    *,
    destination: str = DEFAULT_ARCHIVE_PUBLISH_DESTINATION,
) -> Dict[str, Any]:
    """Write an archive manifest digest; never copy the archive directory."""
    rec = materials_archive_store.get(archive_id)
    if rec is None:
        for row in materials_archive_store.list_archives(limit=5000):
            if row.archive_id == archive_id:
                rec = row
                break
    if rec is None:
        raise KeyError(f"archive not found: {archive_id}")
    src = Path(rec.path)
    if not src.exists():
        raise FileNotFoundError(f"archive path missing: {src}")

    files: List[Path] = []
    if src.is_dir():
        files = sorted(path for path in src.rglob("*") if path.is_file())
    else:
        files = [src]

    def _rel(path: Path) -> str:
        try:
            return path.relative_to(src).as_posix()
        except Exception:
            return path.name

    root = Path(chaco_manager.chaco_folder).resolve()
    dest_rel = str(destination or DEFAULT_ARCHIVE_PUBLISH_DESTINATION).strip().strip("/") or DEFAULT_ARCHIVE_PUBLISH_DESTINATION
    channel = _safe_name(rec.channel or "source_hub")
    target = (root / dest_rel / channel / f"{_safe_name(rec.archive_id)}.md").resolve()
    target.relative_to(root)
    target.parent.mkdir(parents=True, exist_ok=True)

    lines = [
        f"# 信源归档 · {str(rec.title or rec.archive_id).strip()}",
        "",
        f"> 频道：{rec.channel or 'source_hub'}；共 {len(files)} 个文件。以下为清单，原文留在信源缓存。",
        "",
        "## 清单",
        "",
    ]
    for index, path in enumerate(files, 1):
        try:
            size_kb = max(1, path.stat().st_size // 1024)
        except OSError:
            size_kb = 0
        lines.append(f"{index}. `{_rel(path)}`（{size_kb} KB）")
    target.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")

    rel = target.relative_to(root).as_posix()
    try:
        chaco_manager.generate_file_summaries_for_new_files(
            [rel],
            metadata=infer_warehouse_summary_metadata(
                rel,
                channel=str(rec.channel or ""),
                extra={"source_archive_manifest": True},
            ),
        )
    except Exception:
        pass
    try:
        chaco_manager._clear_file_search_cache()  # noqa: SLF001
    except Exception:
        pass
    return {
        "ok": True,
        "archive_id": rec.archive_id,
        "destination": rel,
        "file_count": 1,
        "source_file_count": len(files),
        "digest": True,
    }


def _channel_from_path(rel_path: str) -> str:
    parts = [p for p in str(rel_path or "").replace("\\", "/").split("/") if p]
    # source_hub/<channel>/... or current_work/source_hub/<channel>/...
    for i, part in enumerate(parts):
        if part == "source_hub" and i + 1 < len(parts):
            nxt = parts[i + 1]
            if nxt and nxt not in {"archives"}:
                return nxt
            if nxt == "archives" and i + 2 < len(parts):
                return parts[i + 2]
    return ""


def _item_id_from_source(source_path: str) -> str:
    text = str(source_path or "").strip()
    if text.startswith("source_hub://"):
        return text[len("source_hub://") :].strip()
    return ""


def list_recent_warehouse_publishes(
    *,
    limit: int = 30,
    days: int = 14,
    channel: str = "",
) -> Dict[str, Any]:
    """
    Recent Source Hub materials published into data/chaco (system warehouse).

    Primary source: workspace recent_imports with source_hub:// markers.
    Fallback: scan source_hub/ (and legacy current_work/source_hub) by mtime.
    """
    limit = max(1, min(int(limit or 30), 100))
    days = max(1, min(int(days or 14), 90))
    channel_filter = str(channel or "").strip().lower()
    cutoff = datetime.now().astimezone().timestamp() - days * 86400

    root = Path(chaco_manager.chaco_folder).resolve()
    hub_roots = [root / "source_hub", root / "current_work" / "source_hub"]

    # Group by item_id (or path) so one material with multiple files is one record.
    by_key: Dict[str, Dict[str, Any]] = {}

    imports = list_recent_imports(limit=60, existing_only=True)
    for row in imports:
        rel = str(row.get("path") or "")
        source = str(row.get("source_path") or "")
        is_hub = source.startswith("source_hub://") or "/source_hub/" in f"/{rel.replace(chr(92), '/')}"
        if not is_hub:
            continue
        item_id = str(row.get("item_id") or "") or _item_id_from_source(source)
        ch = str(row.get("channel") or "") or _channel_from_path(rel)
        if channel_filter and ch.lower() != channel_filter:
            continue
        imported_at = str(row.get("imported_at") or "")
        try:
            ts = datetime.fromisoformat(imported_at).timestamp()
        except Exception:
            ts = 0.0
        if ts and ts < cutoff:
            continue
        key = item_id or rel
        entry = by_key.get(key)
        if entry is None:
            title = str(row.get("title") or "").strip()
            if not title and item_id:
                try:
                    mat = materials_library_store.get_item(item_id)
                    if mat is not None:
                        title = str(mat.to_dict().get("title") or "")
                except Exception:
                    title = ""
            by_key[key] = {
                "item_id": item_id,
                "channel": ch,
                "channel_label": CHANNEL_LABELS.get(ch, ch or "source_hub"),
                "title": title or str(row.get("name") or Path(rel).name),
                "path": rel,
                "files": [rel] if rel else [],
                "imported_at": imported_at,
                "source_path": source,
            }
        else:
            if rel and rel not in entry["files"]:
                entry["files"].append(rel)
            if imported_at and imported_at > str(entry.get("imported_at") or ""):
                entry["imported_at"] = imported_at
                entry["path"] = rel or entry.get("path")

    # Filesystem fallback for publishes that predate richer recent_imports metadata.
    for hub_root in hub_roots:
        if not hub_root.is_dir() or len(by_key) >= limit:
            continue
        for path in hub_root.rglob("*"):
            if not path.is_file():
                continue
            try:
                mtime = path.stat().st_mtime
            except Exception:
                continue
            if mtime < cutoff:
                continue
            try:
                rel = path.resolve().relative_to(root).as_posix()
            except Exception:
                continue
            ch = _channel_from_path(rel)
            if channel_filter and ch.lower() != channel_filter:
                continue
            # Prefer item directory as grouping key: .../channel/<item_id>/<file>
            parts = rel.split("/")
            item_guess = ""
            try:
                idx = parts.index("source_hub")
                # source_hub / channel / item_id / file
                if len(parts) > idx + 2:
                    item_guess = parts[idx + 2]
            except ValueError:
                item_guess = ""
            key = f"fs:{ch}:{item_guess}" if item_guess else f"fs:{rel}"
            if key in by_key or any(rel in (v.get("files") or []) for v in by_key.values()):
                continue
            if any(item_guess and v.get("item_id") == item_guess for v in by_key.values()):
                continue
            imported_at = datetime.fromtimestamp(mtime).astimezone().isoformat(timespec="seconds")
            by_key[key] = {
                "item_id": item_guess if item_guess.startswith(("topic_news:", "github:", "bilibili:")) else "",
                "channel": ch,
                "channel_label": CHANNEL_LABELS.get(ch, ch or "source_hub"),
                "title": path.stem.replace("-", " ").replace("_", " "),
                "path": rel,
                "files": [rel],
                "imported_at": imported_at,
                "source_path": f"source_hub://{item_guess}" if item_guess else "",
            }

    records = sorted(by_key.values(), key=lambda r: str(r.get("imported_at") or ""), reverse=True)
    records = records[:limit]
    for row in records:
        row["file_count"] = len(row.get("files") or [])

    by_channel: Dict[str, int] = {}
    for row in records:
        ch = str(row.get("channel") or "unknown")
        by_channel[ch] = by_channel.get(ch, 0) + 1

    return {
        "ok": True,
        "days": days,
        "limit": limit,
        "count": len(records),
        "by_channel": by_channel,
        "records": records,
        "warehouse_root": _WAREHOUSE_ROOT,
    }


_TEXT_SUFFIXES = {
    ".md",
    ".txt",
    ".json",
    ".jsonl",
    ".yaml",
    ".yml",
    ".csv",
    ".tsv",
    ".py",
    ".js",
    ".ts",
    ".tsx",
    ".vue",
    ".html",
    ".css",
    ".xml",
    ".toml",
    ".ini",
    ".log",
    ".rst",
}
_MAX_PREVIEW_CHARS = 120_000
_MAX_PREVIEW_BYTES = 512_000


def _chaco_root() -> Path:
    return Path(chaco_manager.chaco_folder).resolve()


def _hub_root() -> Path:
    """Prefer top-level source_hub/; fall back to legacy current_work/source_hub."""
    root = _chaco_root()
    primary = root / _WAREHOUSE_ROOT
    legacy = root / "current_work" / "source_hub"
    if primary.is_dir() or not legacy.is_dir():
        primary.mkdir(parents=True, exist_ok=True)
        return primary
    return legacy


def _is_warehouse_rel(rel: str) -> bool:
    text = str(rel or "").strip().replace("\\", "/").lstrip("./")
    if not text:
        return False
    if text in {_WAREHOUSE_ROOT, _LEGACY_WAREHOUSE_ROOT}:
        return True
    return text.startswith(_WAREHOUSE_PREFIX) or text.startswith(_LEGACY_WAREHOUSE_PREFIX)


def _resolve_warehouse_rel(path_text: str, *, must_exist: bool = False) -> tuple[Path, str]:
    """Resolve a relative path under source_hub/ (or legacy current_work/source_hub/)."""
    raw = str(path_text or "").strip().replace("\\", "/").lstrip("./")
    if not raw:
        raise ValueError("path is required")
    root = _chaco_root()
    abs_path = (root / raw).resolve()
    try:
        rel = abs_path.relative_to(root).as_posix()
    except Exception as exc:
        raise ValueError("path must be inside chaco root") from exc
    if not _is_warehouse_rel(rel):
        raise ValueError("path must be under source_hub")
    if must_exist and not abs_path.exists():
        raise FileNotFoundError(f"path not found: {rel}")
    return abs_path, rel


def _safe_dir_name(value: str) -> str:
    return _safe_name(value)


def _guess_item_root_dir(item_id: str, channel: str = "", hint_path: str = "") -> Optional[Path]:
    """Locate the on-disk directory for a published material item."""
    hub = _hub_root()
    if not hub.is_dir():
        return None

    hint = str(hint_path or "").strip().replace("\\", "/")
    if hint:
        try:
            abs_hint, _rel = _resolve_warehouse_rel(hint, must_exist=False)
        except ValueError:
            abs_hint = None
        if abs_hint is not None:
            if abs_hint.is_file():
                return abs_hint.parent
            if abs_hint.is_dir():
                return abs_hint

    iid = str(item_id or "").strip()
    ch = str(channel or "").strip() or _channel_from_path(hint)
    candidates: List[Path] = []
    if iid and ch:
        candidates.append(hub / _safe_dir_name(ch) / _safe_dir_name(iid))
    if iid:
        # Scan channel folders for matching item dir name.
        safe_id = _safe_dir_name(iid)
        for ch_dir in hub.iterdir() if hub.is_dir() else []:
            if not ch_dir.is_dir():
                continue
            direct = ch_dir / safe_id
            if direct.is_dir():
                candidates.append(direct)

    for path in candidates:
        if path.is_dir():
            return path.resolve()

    # Fallback: find any file whose path contains the safe item id segment.
    if iid:
        safe_id = _safe_dir_name(iid).lower()
        for path in hub.rglob("*"):
            if not path.is_file():
                continue
            try:
                rel = path.resolve().relative_to(_chaco_root()).as_posix()
            except Exception:
                continue
            parts = [p.lower() for p in rel.split("/")]
            if safe_id in parts:
                return path.parent.resolve()
    return None


def _build_file_tree(root_abs: Path, *, root_rel: str) -> Dict[str, Any]:
    """Build a nested tree for UI (key/title/children/isLeaf/path)."""
    root_abs = root_abs.resolve()
    chaco = _chaco_root()

    def walk(dir_abs: Path) -> Dict[str, Any]:
        try:
            rel = dir_abs.resolve().relative_to(chaco).as_posix()
        except Exception:
            rel = root_rel
        node: Dict[str, Any] = {
            "key": rel,
            "title": dir_abs.name if dir_abs != root_abs else (Path(root_rel).name or "source_hub"),
            "path": rel,
            "is_dir": True,
            "isLeaf": False,
            "children": [],
        }
        try:
            entries = sorted(dir_abs.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        except Exception:
            entries = []
        for child in entries:
            if child.is_dir():
                node["children"].append(walk(child))
            elif child.is_file():
                try:
                    crel = child.resolve().relative_to(chaco).as_posix()
                except Exception:
                    continue
                node["children"].append(
                    {
                        "key": crel,
                        "title": child.name,
                        "path": crel,
                        "is_dir": False,
                        "isLeaf": True,
                        "size": child.stat().st_size if child.exists() else 0,
                        "suffix": child.suffix.lower(),
                    }
                )
        return node

    if root_abs.is_file():
        rel = root_rel
        return {
            "key": str(Path(rel).parent).replace("\\", "/"),
            "title": Path(rel).parent.name,
            "path": str(Path(rel).parent).replace("\\", "/"),
            "is_dir": True,
            "isLeaf": False,
            "children": [
                {
                    "key": rel,
                    "title": root_abs.name,
                    "path": rel,
                    "is_dir": False,
                    "isLeaf": True,
                    "size": root_abs.stat().st_size,
                    "suffix": root_abs.suffix.lower(),
                }
            ],
        }
    return walk(root_abs)


def get_warehouse_item(
    *,
    item_id: str = "",
    path: str = "",
    channel: str = "",
) -> Dict[str, Any]:
    """Metadata panel payload for one published warehouse record."""
    iid = str(item_id or "").strip()
    hint = str(path or "").strip()
    ch = str(channel or "").strip()

    material: Optional[Dict[str, Any]] = None
    if iid:
        try:
            obj = materials_library_store.get_item(iid)
            if obj is not None:
                material = obj.to_dict()
                if not ch:
                    ch = str(material.get("channel") or "")
        except Exception:
            material = None

    # Prefer matching recent publish record for imported_at / files.
    recent = list_recent_warehouse_publishes(limit=80, days=90, channel=ch)
    match: Optional[Dict[str, Any]] = None
    for row in recent.get("records") or []:
        if iid and str(row.get("item_id") or "") == iid:
            match = row
            break
        if hint and (hint == row.get("path") or hint in (row.get("files") or [])):
            match = row
            break
    if match is None and (iid or hint):
        # synthesize from path
        match = {
            "item_id": iid,
            "channel": ch or _channel_from_path(hint),
            "path": hint,
            "files": [hint] if hint else [],
            "title": (material or {}).get("title") or Path(hint).stem if hint else iid,
            "imported_at": "",
            "source_path": f"source_hub://{iid}" if iid else "",
        }

    if match and not ch:
        ch = str(match.get("channel") or "")
    if match and not iid:
        iid = str(match.get("item_id") or "")

    root_abs = _guess_item_root_dir(iid, channel=ch, hint_path=hint or str((match or {}).get("path") or ""))
    root_rel = ""
    files: List[str] = list((match or {}).get("files") or [])
    if root_abs is not None:
        try:
            root_rel = root_abs.resolve().relative_to(_chaco_root()).as_posix()
        except Exception:
            root_rel = ""
        if root_abs.is_dir():
            scanned = []
            for p in root_abs.rglob("*"):
                if p.is_file():
                    try:
                        scanned.append(p.resolve().relative_to(_chaco_root()).as_posix())
                    except Exception:
                        continue
            if scanned:
                files = sorted(set(files) | set(scanned))

    title = str((match or {}).get("title") or (material or {}).get("title") or iid or Path(hint).name or "")
    return {
        "ok": True,
        "item_id": iid,
        "channel": ch,
        "channel_label": CHANNEL_LABELS.get(ch, ch or "source_hub"),
        "title": title,
        "imported_at": str((match or {}).get("imported_at") or ""),
        "source_path": str((match or {}).get("source_path") or (f"source_hub://{iid}" if iid else "")),
        "root_dir": root_rel,
        "path": str((match or {}).get("path") or (files[0] if files else root_rel)),
        "files": files,
        "file_count": len(files),
        "url": str((material or {}).get("url") or ""),
        "summary": str((material or {}).get("summary") or ""),
        "media_type": str((material or {}).get("media_type") or ""),
        "status": str((material or {}).get("status") or ""),
        "tags": list((material or {}).get("tags") or []),
        "material": material,
    }


def get_warehouse_tree(
    *,
    item_id: str = "",
    path: str = "",
    channel: str = "",
) -> Dict[str, Any]:
    """File tree for one warehouse publish directory."""
    meta = get_warehouse_item(item_id=item_id, path=path, channel=channel)
    root_rel = str(meta.get("root_dir") or "").strip()
    if not root_rel:
        # fall back to hub root listing (shallow)
        hub = _hub_root()
        root_rel = (
            _WAREHOUSE_ROOT
            if hub.name == _WAREHOUSE_ROOT
            else _LEGACY_WAREHOUSE_ROOT
        )
        if not hub.is_dir():
            return {"ok": True, "root_dir": root_rel, "tree": None, "item": meta}
        tree = _build_file_tree(hub, root_rel=root_rel)
        return {"ok": True, "root_dir": root_rel, "tree": tree, "item": meta}

    abs_root, rel = _resolve_warehouse_rel(root_rel, must_exist=True)
    tree = _build_file_tree(abs_root, root_rel=rel)
    return {"ok": True, "root_dir": rel, "tree": tree, "item": meta}


def get_warehouse_file(*, path: str, max_chars: int = 80_000) -> Dict[str, Any]:
    """Read a warehouse text file for preview."""
    abs_path, rel = _resolve_warehouse_rel(path, must_exist=True)
    if not abs_path.is_file():
        raise IsADirectoryError(f"not a file: {rel}")

    suffix = abs_path.suffix.lower()
    size = abs_path.stat().st_size
    previewable = suffix in _TEXT_SUFFIXES or suffix == ""
    if size > _MAX_PREVIEW_BYTES:
        previewable = False

    content = ""
    truncated = False
    if previewable:
        try:
            from server.app.core_tool.file.file_agent.tools.file_text_reader import read_file_text

            limit = max(1000, min(int(max_chars or 80_000), _MAX_PREVIEW_CHARS))
            text, _source = read_file_text(abs_path, max_chars=limit, max_bytes=_MAX_PREVIEW_BYTES)
            content = str(text or "")
            truncated = content.endswith("...[truncated]") or size > limit
        except Exception:
            try:
                raw = abs_path.read_text(encoding="utf-8", errors="replace")
                limit = max(1000, min(int(max_chars or 80_000), _MAX_PREVIEW_CHARS))
                if len(raw) > limit:
                    content = raw[:limit] + "\n...[truncated]"
                    truncated = True
                else:
                    content = raw
            except Exception as exc:
                previewable = False
                content = ""
                truncated = False
                return {
                    "ok": True,
                    "path": rel,
                    "name": abs_path.name,
                    "size": size,
                    "suffix": suffix,
                    "previewable": False,
                    "content": "",
                    "truncated": False,
                    "error": str(exc),
                }

    return {
        "ok": True,
        "path": rel,
        "name": abs_path.name,
        "size": size,
        "suffix": suffix,
        "previewable": previewable,
        "content": content if previewable else "",
        "truncated": truncated,
        "modified_at": datetime.fromtimestamp(abs_path.stat().st_mtime).astimezone().isoformat(timespec="seconds"),
    }
