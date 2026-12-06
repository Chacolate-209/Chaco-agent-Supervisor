"""Persistent worker workspace: temp/ (scratch) + storage/ (long-term, host-visible)."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, BinaryIO, Dict, Iterable, List, Optional, Tuple

WORKSPACE_ZONES = ("temp", "storage")
MAX_LIST_ITEMS = 500
# Transfers are intentionally capped even on a private tailnet.  The old
# 50 MiB cap was also used by the desktop panel; 2 GiB is the product limit.
MAX_FILE_BYTES = 2 * 1024 * 1024 * 1024
STREAM_CHUNK_BYTES = 1024 * 1024
_SKIP_NAMES = {".ds_store", "thumbs.db"}

_README = """# Worker workspace

- `temp/` 临时区：AI 整理、草稿、本次任务产物。可清理。
- `storage/` 存储区：长期保留的资料。主机会列出这里，并可上传 / 下载到主机临时区。

不要把密钥或整盘用户目录拷进这两个文件夹。
"""


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def workspace_root(data_root: Path) -> Path:
    return (Path(data_root).expanduser().resolve() / "workspace")


def zone_dir(data_root: Path, zone: str) -> Path:
    normalized = normalize_zone(zone)
    return workspace_root(data_root) / normalized


def normalize_zone(zone: str) -> str:
    text = str(zone or "").strip().lower() or "storage"
    if text in {"scratch", "staging", "tmp"}:
        text = "temp"
    if text in {"keep", "library", "archive"}:
        text = "storage"
    if text not in WORKSPACE_ZONES:
        raise ValueError(f"unknown workspace zone: {zone}")
    return text


def normalize_rel(path_text: str) -> str:
    text = str(path_text or "").replace("\\", "/").strip()
    while text.startswith("./"):
        text = text[2:]
    text = text.lstrip("/")
    if text in {".", ""}:
        return ""
    parts = [part for part in text.split("/") if part and part != "."]
    if any(part == ".." for part in parts):
        raise ValueError("illegal path")
    return "/".join(parts)


def ensure_workspace(data_root: Path) -> Dict[str, Any]:
    root = workspace_root(data_root)
    root.mkdir(parents=True, exist_ok=True)
    for zone in WORKSPACE_ZONES:
        (root / zone).mkdir(parents=True, exist_ok=True)
    readme = root / "README.md"
    if not readme.exists():
        readme.write_text(_README, encoding="utf-8")
    return summarize_workspace(data_root)


def summarize_workspace(data_root: Path) -> Dict[str, Any]:
    root = workspace_root(data_root)
    zones: Dict[str, Any] = {}
    for zone in WORKSPACE_ZONES:
        folder = root / zone
        files = 0
        bytes_total = 0
        if folder.is_dir():
            for path in folder.rglob("*"):
                if not path.is_file() or path.name.lower() in _SKIP_NAMES:
                    continue
                files += 1
                try:
                    bytes_total += path.stat().st_size
                except OSError:
                    continue
        zones[zone] = {
            "path": str(folder),
            "file_count": files,
            "bytes": bytes_total,
        }
    return {
        "root": str(root),
        "zones": zones,
        "updated_at": _utc_now(),
    }


def resolve_in_zone(data_root: Path, zone: str, rel_path: str, *, must_exist: bool = False) -> Path:
    rel = normalize_rel(rel_path)
    base = zone_dir(data_root, zone).resolve()
    target = (base / rel).resolve() if rel else base
    try:
        target.relative_to(base)
    except ValueError as exc:
        raise ValueError("path outside workspace zone") from exc
    if must_exist and not target.exists():
        raise FileNotFoundError(rel or zone)
    return target


def list_files(
    data_root: Path,
    zone: str,
    rel_path: str = "",
    *,
    recursive: bool = True,
    limit: int = MAX_LIST_ITEMS,
) -> Dict[str, Any]:
    ensure_workspace(data_root)
    normalized_zone = normalize_zone(zone)
    base = resolve_in_zone(data_root, normalized_zone, rel_path)
    if not base.exists():
        return {
            "zone": normalized_zone,
            "path": normalize_rel(rel_path),
            "items": [],
            "truncated": False,
        }
    if base.is_file():
        return {
            "zone": normalized_zone,
            "path": normalize_rel(rel_path),
            "items": [_file_item(base, zone_dir(data_root, normalized_zone))],
            "truncated": False,
        }

    items: List[Dict[str, Any]] = []
    zone_root = zone_dir(data_root, normalized_zone)
    iterator: Iterable[Path]
    if recursive:
        iterator = sorted(base.rglob("*"), key=lambda p: p.as_posix().lower())
    else:
        iterator = sorted(base.iterdir(), key=lambda p: p.as_posix().lower())
    truncated = False
    for path in iterator:
        if path.name.lower() in _SKIP_NAMES:
            continue
        if path.is_dir() and recursive:
            # files carry the tree; skip empty-dir noise unless listing a single level
            continue
        items.append(_file_item(path, zone_root))
        if len(items) >= max(1, int(limit)):
            truncated = True
            break
    return {
        "zone": normalized_zone,
        "path": normalize_rel(rel_path),
        "items": items,
        "truncated": truncated,
    }


def write_file(
    data_root: Path,
    zone: str,
    rel_path: str,
    data: bytes,
    *,
    overwrite: bool = True,
) -> Dict[str, Any]:
    ensure_workspace(data_root)
    rel = normalize_rel(rel_path)
    if not rel:
        raise ValueError("path is required")
    if len(data) > MAX_FILE_BYTES:
        raise ValueError("file too large")
    target = resolve_in_zone(data_root, zone, rel)
    if target.exists() and not overwrite:
        stem = target.stem
        suffix = target.suffix
        idx = 1
        while target.exists():
            target = target.with_name(f"{stem}_{idx}{suffix}")
            idx += 1
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    zone_root = zone_dir(data_root, zone)
    saved_rel = target.relative_to(zone_root).as_posix()
    return {
        "zone": normalize_zone(zone),
        "path": saved_rel,
        "size": target.stat().st_size,
        "name": target.name,
    }


def write_file_stream(
    data_root: Path,
    zone: str,
    rel_path: str,
    source: BinaryIO,
    *,
    overwrite: bool = True,
    max_bytes: int = MAX_FILE_BYTES,
) -> Dict[str, Any]:
    """Write a bounded binary stream directly into one Worker zone.

    HTTP uploads and master-to-worker copies may be gigabytes in size.  Keep
    their payload out of Python memory and only publish a completed file.
    """
    ensure_workspace(data_root)
    rel = normalize_rel(rel_path)
    if not rel:
        raise ValueError("path is required")
    target = resolve_in_zone(data_root, zone, rel)
    if target.exists() and not overwrite:
        stem = target.stem
        suffix = target.suffix
        idx = 1
        while target.exists():
            target = target.with_name(f"{stem}_{idx}{suffix}")
            idx += 1
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(f".{target.name}.part")
    written = 0
    try:
        with partial.open("wb") as handle:
            while True:
                chunk = source.read(STREAM_CHUNK_BYTES)
                if not chunk:
                    break
                written += len(chunk)
                if written > max_bytes:
                    raise ValueError("file too large")
                handle.write(chunk)
        if written <= 0:
            raise ValueError("empty file")
        partial.replace(target)
    except Exception:
        partial.unlink(missing_ok=True)
        raise
    zone_root = zone_dir(data_root, zone)
    saved_rel = target.relative_to(zone_root).as_posix()
    return {
        "zone": normalize_zone(zone),
        "path": saved_rel,
        "size": written,
        "name": target.name,
    }


def copy_into_zone(
    data_root: Path,
    zone: str,
    rel_path: str,
    source: Path,
    *,
    overwrite: bool = True,
) -> Dict[str, Any]:
    src = Path(source).expanduser().resolve()
    if not src.is_file():
        raise FileNotFoundError(str(src))
    size = src.stat().st_size
    if size > MAX_FILE_BYTES:
        raise ValueError("file too large")
    with src.open("rb") as handle:
        return write_file_stream(data_root, zone, rel_path or src.name, handle, overwrite=overwrite)


def _file_item(path: Path, zone_root: Path) -> Dict[str, Any]:
    try:
        rel = path.relative_to(zone_root).as_posix()
    except ValueError:
        rel = path.name
    stat = path.stat()
    mtime = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    return {
        "path": rel,
        "name": path.name,
        "is_dir": path.is_dir(),
        "size": 0 if path.is_dir() else int(stat.st_size),
        "mtime": mtime,
    }


def parse_zone_path(value: str) -> Tuple[str, str]:
    """Accept 'storage/foo.txt' or 'temp/a/b'."""
    text = normalize_rel(value)
    if not text:
        return "storage", ""
    first, _, rest = text.partition("/")
    if first in WORKSPACE_ZONES:
        return first, rest
    return "storage", text
