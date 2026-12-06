from __future__ import annotations

import asyncio
import json
import hashlib
import logging
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

from quart import Blueprint, jsonify, request, send_file

from server.app.core_tool.file.chaco_file_manager import chaco_manager
from server.app.core_tool.file.file_summary_manager import file_summary_manager
# The delivery/review cache is retired.  These tiny no-op helpers keep old
# call sites harmless while the remaining warehouse code is migrated to the
# exchange gate.
def delivery_metadata_by_path() -> Dict[str, Any]:
    return {}


def is_registered_transfer_path(_path: str) -> bool:
    return True


def update_delivery_file_path(*_args: Any, **_kwargs: Any) -> None:
    return None


def mark_delivery_file_deleted(*_args: Any, **_kwargs: Any) -> None:
    return None


def mark_delivery_file_rejected(*_args: Any, **_kwargs: Any) -> None:
    return None


def register_existing_staging_file(*_args: Any, **_kwargs: Any) -> Dict[str, Any]:
    return {}


from server.app.core_tool.file.file_semantic_classifier import (
    CLASSIFICATION_VERSION,
    category_catalog,
    category_label,
    classify_file_semantics,
    normalize_category_id,
)
from server.app.core_tool.file.file_agent.tools.file_text_reader import read_file_text
from server.app.core_tool.file.manual_knowledge_base import manual_knowledge_base
from server.app.core_tool.file.exchange_zone import new_batch_id
from server.app.core_tool.file.library_layout import (
    LIBRARY_ROOT,
    LEGACY_TEMP_ROOT,
    TEMP_ROOT,
    WEEKLY_REPORTS_ROOT,
    canonicalize_staging_rel_path,
    is_staging_path,
    staging_scope_aliases,
    infer_warehouse_summary_metadata,
)
from server.app.core_tool.file.workspace_state_store import (
    list_recent_imports,
    record_recent_imports,
    remove_recent_import_path,
    update_delivered_target_path,
    update_recent_import_path,
)
from server.app.core_tool.file.trash_store import (
    list_trash,
    move_to_trash,
    purge_trash,
    restore_from_trash,
)

workspace_bp = Blueprint("workspace", __name__, url_prefix="/api/workspace")
logger = logging.getLogger(__name__)
_EXCLUDED_FILE_PREFIXES = (
    "teamwork/",
    "agent/",
    "projects/",
    "supervisor/",
    "_internal/",
    "skills/",
    f"{TEMP_ROOT}/.",
    f"{LEGACY_TEMP_ROOT}/.",
)
_MOBILE_LIBRARY_SCOPE = "library"
_MOBILE_CURRENT_WORK_SCOPE = TEMP_ROOT  # canonical staging scope key ("temp")
_MOBILE_ALL_SCOPE = "all"
_MOBILE_UPLOAD_CURRENT_WORK_DIR = f"{TEMP_ROOT}/mobile_uploads"
_MOBILE_WORKSPACE_SCOPES = {_MOBILE_LIBRARY_SCOPE, _MOBILE_CURRENT_WORK_SCOPE, _MOBILE_ALL_SCOPE} | set(staging_scope_aliases())
_MOBILE_HIDDEN_PREFIXES = ("agent/", "teamwork/", "projects/", "supervisor/", "_internal/", f"{TEMP_ROOT}/.", f"{LEGACY_TEMP_ROOT}/.")
_DIRECTORY_SKIP_PREFIXES = ("teamwork/", "agent/", "projects/", "supervisor/", "_internal/", f"{TEMP_ROOT}/.", f"{LEGACY_TEMP_ROOT}/.")
_DIRECTORY_SKIP_NAMES = {".git", "__pycache__", ".venv", "node_modules"}
_CLEANUP_ARCHIVE_PREFIXES = (
    f"{LIBRARY_ROOT}/",
    f"{WEEKLY_REPORTS_ROOT}/",
    "notes/",
    "source_hub/",
)


def _bool_param(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "y", "on"}:
        return True
    if text in {"0", "false", "no", "n", "off"}:
        return False
    return default


def _chaco_root() -> Path:
    return Path(chaco_manager.chaco_folder).resolve()


def _teamwork_root() -> Path:
    return (_chaco_root() / "teamwork").resolve()


def _is_within(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except Exception:
        return False


def _to_rel_path(abs_path: Path) -> str:
    root = _chaco_root()
    return abs_path.resolve().relative_to(root).as_posix()


def _clear_file_search_cache() -> None:
    try:
        from server.app.core_tool.file.file_agent.tools.file_tools import clear_search_doc_cache

        clear_search_doc_cache()
    except Exception:
        return


def _resolve_path_in_chaco(path_text: str, *, must_exist: bool = False) -> Tuple[Path, str]:
    abs_path, rel_path = chaco_manager.normalize_path(str(path_text or "").strip())
    abs_path = abs_path.resolve()
    root = _chaco_root()
    try:
        rel = abs_path.relative_to(root).as_posix()
    except Exception:
        raise ValueError("path must be inside workspace root")

    if must_exist and not abs_path.exists():
        raise ValueError("path not found")
    return abs_path, rel


def _ensure_unique_path(path: Path, *, ensure_timestamp: bool = False) -> Path:
    return chaco_manager.build_storage_target_path(
        path.parent,
        path.name,
        ensure_timestamp=ensure_timestamp,
    )


def _sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _find_existing_archived_content(
    content_sha256: str,
    *,
    exclude_path: str = "",
    allowed_roots: Optional[List[str]] = None,
) -> Optional[Tuple[Path, str]]:
    for item in file_summary_manager.find_by_content_hash(
        content_sha256,
        exclude_path=exclude_path,
        allowed_roots=allowed_roots or [LIBRARY_ROOT, WEEKLY_REPORTS_ROOT, "notes", "source_hub"],
    ):
        rel = str(item.get("file_path") or "").replace("\\", "/").strip("/")
        if not rel:
            continue
        candidate = (_chaco_root() / rel).resolve()
        if candidate.is_file() and _is_within(candidate, _chaco_root()):
            return candidate, rel
    return None


def _safe_read_preview(abs_path: Path, *, max_chars: int = 220, max_bytes: int = 4096) -> str:
    try:
        text, source = read_file_text(abs_path, max_chars=max_chars, max_bytes=max_bytes)
        if not str(source).startswith("file:"):
            return ""
        return str(text or "").strip()
    except Exception:
        return ""


def _iter_workspace_files(root: Path):
    """Yield files and cached stat data from one workspace directory walk."""
    pending_dirs = [root]
    while pending_dirs:
        current_dir = pending_dirs.pop()
        try:
            with os.scandir(current_dir) as entries:
                for entry in entries:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            pending_dirs.append(Path(entry.path))
                            continue
                        if not entry.is_file(follow_symlinks=False):
                            continue
                        abs_path = Path(entry.path)
                        yield abs_path.relative_to(root).as_posix(), abs_path, entry.stat(follow_symlinks=False)
                    except OSError:
                        continue
        except OSError:
            continue


def _open_local_path(target: Path) -> None:
    resolved = target.resolve()
    if os.name == "nt":
        os.startfile(str(resolved))
        return
    if sys.platform == "darwin":
        subprocess.Popen(["open", str(resolved)])
        return
    subprocess.Popen(["xdg-open", str(resolved)])


def _reveal_local_path(target: Path) -> None:
    resolved = target.resolve()
    if os.name == "nt":
        if resolved.is_file():
            subprocess.Popen(["explorer.exe", f"/select,{resolved}"])
            return
        os.startfile(str(resolved))
        return
    if sys.platform == "darwin":
        if resolved.is_file():
            subprocess.Popen(["open", "-R", str(resolved)])
            return
        subprocess.Popen(["open", str(resolved)])
        return
    reveal_target = resolved.parent if resolved.is_file() else resolved
    subprocess.Popen(["xdg-open", str(reveal_target)])




def _file_item(
    abs_path: Path,
    rel_path: str,
    *,
    summary_data: Optional[Dict[str, Any]] = None,
    include_preview: bool = True,
    file_stat: Any = None,
) -> Dict[str, Any]:
    stat = file_stat or abs_path.stat()
    if summary_data is None:
        summary_data = file_summary_manager.get_summary(rel_path) or file_summary_manager.get_summary(abs_path.name) or {}
    summary_text = str(summary_data.get("summary") or "").strip()
    if not summary_text:
        summary_text = str(summary_data.get("content_preview") or "").strip()
    if not summary_text and include_preview:
        summary_text = _safe_read_preview(abs_path)

    category = chaco_manager.file_organizer.get_file_category(rel_path) or "其他"
    semantic_category = normalize_category_id(summary_data.get("semantic_category"))
    if not semantic_category:
        runtime_metadata = {
            **infer_warehouse_summary_metadata(rel_path),
            **summary_data,
            "source_module": str(summary_data.get("source_module") or rel_path),
        }
        runtime_classification = classify_file_semantics(
            file_name=rel_path,
            file_type=category,
            summary=summary_text,
            content_preview=str(summary_data.get("content_preview") or ""),
            metadata=runtime_metadata,
        )
        summary_data = {**summary_data, **runtime_classification}
        semantic_category = normalize_category_id(runtime_classification.get("semantic_category"))
    semantic_category = semantic_category or "uncategorized"
    tags = summary_data.get("tags") if isinstance(summary_data.get("tags"), list) else []
    display_summary = summary_text
    summary_match = re.search(r"(?:^|\n)\s*文本摘要总结\s*[:：]\s*(.+)", summary_text)
    if summary_match:
        display_summary = str(summary_match.group(1) or "").strip()
    knowledge_enabled = rel_path in manual_knowledge_base.enrolled_paths()
    return {
        "path": rel_path,
        "name": abs_path.name,
        "dir": str(Path(rel_path).parent).replace("\\", "/"),
        "size": int(stat.st_size),
        "modified_at": datetime.fromtimestamp(stat.st_mtime).isoformat(),
        "category": category,
        "file_type_category": category,
        "semantic_category": semantic_category,
        "semantic_category_label": str(summary_data.get("semantic_category_label") or category_label(semantic_category)),
        "classification_source": str(summary_data.get("classification_source") or "rule"),
        "classification_confidence": str(summary_data.get("classification_confidence") or ""),
        "classification_status": str(summary_data.get("classification_status") or "needs_review"),
        "summary_status": str(summary_data.get("summary_status") or ("ready" if summary_text else "pending")),
        "summary_generation": str(summary_data.get("summary_generation") or ""),
        "summary_error": str(summary_data.get("summary_error") or ""),
        "content_sha256": str(summary_data.get("content_sha256") or ""),
        "duplicate_of": str(summary_data.get("duplicate_of") or ""),
        "vector_status": str(summary_data.get("vector_status") or ("indexed" if summary_data.get("vector_indexed_at") else "pending")),
        "vector_error": str(summary_data.get("vector_error") or ""),
        "quality_status": str(summary_data.get("quality_status") or ""),
        "quality_reason": str(summary_data.get("quality_reason") or ""),
        "tags": [str(tag or "").strip() for tag in tags if str(tag or "").strip()][:8],
        "summary": summary_text,
        "display_summary": display_summary[:300],
        "retained": bool(summary_data.get("retained", False)),
        "usage_count": int(summary_data.get("usage_count") or 0),
        "usage_events": dict(summary_data.get("usage_events") or {}),
        "last_accessed_at": str(summary_data.get("last_accessed_at") or ""),
        "last_used_at": str(summary_data.get("last_used_at") or summary_data.get("last_accessed_at") or ""),
        "knowledge_enabled": knowledge_enabled,
    }


def _worker_upload_names() -> Dict[str, str]:
    """Resolve friendly paired-Worker names without making the file list depend on it."""
    try:
        from server.app.core_tool.delegate_agent.children import load_children_registry

        return {
            str(item.get("child_id") or ""): str(item.get("name") or item.get("child_id") or "")
            for item in (load_children_registry().get("children") or [])
            if isinstance(item, dict)
        }
    except Exception:
        return {}


def _worker_upload_metadata(rel_path: str, file_stat: Any, worker_names: Dict[str, str]) -> Dict[str, Any]:
    """Attach provenance to every Worker-to-master receipt.

    New master-pulled files share ``temp/worker_uploads`` with proactive panel
    uploads.  ``temp/worker_imports`` remains listable as a legacy-only path,
    so existing users can still find and manage files received before this
    unified inbox existed.
    """
    prefix = f"{TEMP_ROOT}/worker_uploads/"
    legacy_prefix = f"{TEMP_ROOT}/worker_imports/"
    rel = str(rel_path or "").replace("\\", "/")
    if rel.startswith(prefix):
        rest = rel[len(prefix):]
        is_legacy = False
    elif rel.startswith(legacy_prefix):
        rest = rel[len(legacy_prefix):]
        is_legacy = True
    else:
        return {}
    parts = [part for part in rest.split("/") if part]
    worker_id = parts[0].strip() if parts else ""
    if not worker_id:
        return {}
    received_at = datetime.fromtimestamp(file_stat.st_mtime, tz=timezone.utc).replace(microsecond=0)
    worker_name = worker_names.get(worker_id) or worker_id
    pulled = len(parts) > 1 and parts[1] == "pulled"
    item = {
        "worker_id": worker_id,
        "worker_name": worker_name,
        "source_label": f"从 {worker_name} Worker 拉回" if pulled or is_legacy else f"来自 {worker_name} Worker",
        "received_at": received_at.isoformat().replace("+00:00", "Z"),
        "transfer_kind": "pulled" if pulled else ("legacy_import" if is_legacy else "pushed"),
    }
    if not is_legacy:
        try:
            from server.app.core_tool.delegate_agent.children import worker_upload_retention_days

            retention_days = worker_upload_retention_days()
        except Exception:
            retention_days = 30
        item.update(
            {
                "expires_at": (received_at + timedelta(days=retention_days)).isoformat().replace("+00:00", "Z"),
                "retention_days": retention_days,
            }
        )
    return item


def _normalize_mobile_scope(scope: str) -> str:
    selected = str(scope or _MOBILE_LIBRARY_SCOPE).strip().lower() or _MOBILE_LIBRARY_SCOPE
    if selected in staging_scope_aliases():
        return _MOBILE_CURRENT_WORK_SCOPE
    return selected


def _mobile_scope_label(scope: str) -> str:
    selected = _normalize_mobile_scope(scope)
    if selected == _MOBILE_CURRENT_WORK_SCOPE:
        return "待审核区"
    if selected == _MOBILE_LIBRARY_SCOPE:
        return "资料库"
    return "全部文件"


def _mobile_file_stage(rel_path: str) -> str:
    rel = str(rel_path or "").replace("\\", "/").strip()
    if is_staging_path(rel):
        return _MOBILE_CURRENT_WORK_SCOPE
    return _MOBILE_LIBRARY_SCOPE


def _is_mobile_library_file(rel_path: str) -> bool:
    rel = str(rel_path or "").replace("\\", "/").strip()
    if not rel or any(rel.startswith(prefix) for prefix in _MOBILE_HIDDEN_PREFIXES):
        return False
    return bool(chaco_manager._is_archived_library_path(rel))


def _is_mobile_current_work_file(rel_path: str) -> bool:
    rel = str(rel_path or "").replace("\\", "/").strip()
    if not is_staging_path(rel):
        return False
    # Mobile devices may only see explicitly registered transfer/review files.
    # Internal task workspaces also live under temp and must never leak through
    # this convenient file browser.
    parts = rel.split("/")
    return not any(part.startswith(".") for part in parts[1:]) and is_registered_transfer_path(rel)


def _mobile_file_item(
    abs_path: Path,
    rel_path: str,
    *,
    summary_data: Optional[Dict[str, Any]] = None,
    include_preview: bool = True,
    file_stat: Any = None,
) -> Dict[str, Any]:
    item = _file_item(
        abs_path,
        rel_path,
        summary_data=summary_data,
        include_preview=include_preview,
        file_stat=file_stat,
    )
    stage = _mobile_file_stage(rel_path)
    item["stage"] = stage
    item["stage_label"] = _mobile_scope_label(stage)
    item["can_download"] = True
    # Review and archive are intentionally centralized in the desktop warehouse.
    item["can_archive"] = False
    return item


def _list_mobile_workspace_files(
    *,
    search: str = "",
    limit: int = 200,
    directory: str = ".",
    scope: str = _MOBILE_LIBRARY_SCOPE,
) -> Dict[str, Any]:
    keyword = str(search or "").strip().lower()
    selected_scope = _normalize_mobile_scope(scope)
    if selected_scope not in {_MOBILE_LIBRARY_SCOPE, _MOBILE_CURRENT_WORK_SCOPE, _MOBILE_ALL_SCOPE}:
        raise ValueError("invalid mobile scope")

    selected_dir = _normalize_dir_value(directory)
    if selected_scope == _MOBILE_CURRENT_WORK_SCOPE and selected_dir == ".":
        selected_dir = TEMP_ROOT
    elif selected_scope == _MOBILE_CURRENT_WORK_SCOPE and selected_dir.startswith(f"{LEGACY_TEMP_ROOT}/"):
        selected_dir = canonicalize_staging_rel_path(selected_dir)
    elif selected_scope == _MOBILE_CURRENT_WORK_SCOPE and selected_dir == LEGACY_TEMP_ROOT:
        selected_dir = TEMP_ROOT

    candidates: List[Tuple[float, Any, Path, str]] = []
    dir_set = {"."}
    root = _chaco_root()

    for rel_path, abs_path, file_stat in _iter_workspace_files(root):
        rel = str(rel_path or "").replace("\\", "/").strip()
        if not rel:
            continue
        if selected_scope == _MOBILE_LIBRARY_SCOPE and not _is_mobile_library_file(rel):
            continue
        if selected_scope == _MOBILE_CURRENT_WORK_SCOPE and not _is_mobile_current_work_file(rel):
            continue
        if selected_scope == _MOBILE_ALL_SCOPE and not (
            _is_mobile_library_file(rel) or _is_mobile_current_work_file(rel)
        ):
            continue
        directory_name = str(Path(rel).parent).replace("\\", "/").strip()
        if directory_name and directory_name != ".":
            dir_set.add(directory_name)
        if selected_dir != ".":
            if selected_dir in {TEMP_ROOT, LEGACY_TEMP_ROOT}:
                if not is_staging_path(rel):
                    continue
            elif not rel.startswith(f"{selected_dir}/"):
                continue
        name_lower = Path(rel).name.lower()
        if keyword and keyword not in rel.lower() and keyword not in name_lower:
            continue
        try:
            candidates.append((file_stat.st_mtime, file_stat, abs_path, rel))
        except OSError:
            continue

    candidates.sort(key=lambda item: item[0], reverse=True)
    if limit > 0:
        candidates = candidates[:limit]

    summaries_by_path, summaries_by_name = _workspace_summary_lookup()
    delivery_meta = delivery_metadata_by_path()
    items = [
        _mobile_file_item(
            abs_path,
            rel,
            summary_data=summaries_by_path.get(rel) or summaries_by_name.get(abs_path.name) or {},
            include_preview=False,
            file_stat=file_stat,
        )
        for _, file_stat, abs_path, rel in candidates
    ]
    for item in items:
        item.update(delivery_meta.get(str(item.get("path") or ""), {}))

    return {
        "items": items,
        "directories": sorted(dir_set),
        "selected_dir": selected_dir,
        "selected_scope": selected_scope,
        "scope_label": _mobile_scope_label(selected_scope),
        "total": len(items),
    }


def _build_mobile_workspace_overview() -> Dict[str, Any]:
    library_count = 0
    current_work_count = 0
    total_size = 0

    for rel_path in chaco_manager.list_files("."):
        rel = str(rel_path or "").replace("\\", "/").strip()
        if not rel:
            continue
        is_library = _is_mobile_library_file(rel)
        is_current_work = _is_mobile_current_work_file(rel)
        if not is_library and not is_current_work:
            continue
        try:
            abs_path, _ = _resolve_path_in_chaco(rel, must_exist=True)
        except Exception:
            continue
        if not abs_path.is_file():
            continue
        try:
            total_size += int(abs_path.stat().st_size)
        except Exception:
            pass
        if is_library:
            library_count += 1
        elif is_current_work:
            current_work_count += 1

    return {
        "success": True,
        "zones": [
            {"key": _MOBILE_LIBRARY_SCOPE, "label": "资料库", "count": library_count},
            {"key": _MOBILE_CURRENT_WORK_SCOPE, "label": "待审核区", "count": current_work_count},
        ],
        "total_files": library_count + current_work_count,
        "total_size_mb": round(total_size / (1024 * 1024), 2),
        "upload_targets": [
            {"key": _MOBILE_CURRENT_WORK_SCOPE, "label": "提交仓库审核", "target_dir": _MOBILE_UPLOAD_CURRENT_WORK_DIR},
        ],
    }


def _normalize_upload_destination(value: Any) -> str:
    destination = str(value or _MOBILE_LIBRARY_SCOPE).strip().lower() or _MOBILE_LIBRARY_SCOPE
    if destination in staging_scope_aliases():
        destination = _MOBILE_CURRENT_WORK_SCOPE
    if destination not in {_MOBILE_LIBRARY_SCOPE, _MOBILE_CURRENT_WORK_SCOPE}:
        raise ValueError("invalid destination")
    return destination


def _iter_uploaded_file_storages(files: Any) -> List[Any]:
    uploaded: List[Any] = []

    try:
        for _, file_storage in files.items(multi=True):
            if getattr(file_storage, "filename", ""):
                uploaded.append(file_storage)
    except TypeError:
        try:
            for _, file_list in files.lists():
                for file_storage in file_list:
                    if getattr(file_storage, "filename", ""):
                        uploaded.append(file_storage)
        except Exception:
            pass
    except Exception:
        pass

    if uploaded:
        return uploaded

    if isinstance(files, (list, tuple)):
        candidates = files
    else:
        try:
            candidates = list(files.values())
        except Exception:
            candidates = []

    for file_storage in candidates:
        if getattr(file_storage, "filename", ""):
            uploaded.append(file_storage)
    return uploaded


def _upload_library_file_storage(file_storage: Any) -> Dict[str, Any]:
    filename = str(getattr(file_storage, "filename", "") or "").strip()
    target_abs: Optional[Path] = None
    try:
        file_data = file_storage.read()
        validation_error = chaco_manager._validate_upload_payload(file_data, filename)
        if validation_error:
            result = dict(validation_error)
            result.setdefault("filename", filename)
            return result

        content_sha256 = _sha256_bytes(file_data)
        duplicate = _find_existing_archived_content(content_sha256)
        if duplicate is not None:
            duplicate_abs, duplicate_rel = duplicate
            return {
                "success": True,
                "path": duplicate_rel,
                "filename": duplicate_abs.name,
                "size": len(file_data),
                "deduplicated": True,
                "duplicate_of": duplicate_rel,
                "organized": {"success": True, "archived_path": duplicate_rel, "deduplicated": True},
                "message": "相同内容已存在，已复用仓库文件",
            }

        safe_filename = chaco_manager.ensure_storage_timestamped_name(filename)
        folder_name = chaco_manager.file_organizer.get_folder_name_for_file(safe_filename)
        root = _chaco_root()
        target_dir = (root / folder_name).resolve()
        if not _is_within(target_dir, root):
            return {
                "success": False,
                "filename": filename,
                "error": "target_path_outside_root",
                "message": "目标目录必须位于 Chaco 根目录内",
            }

        target_abs = chaco_manager._unique_target_path(
            target_dir,
            safe_filename,
            ensure_timestamp=False,
        )
        target_abs.write_bytes(file_data)
        chaco_manager._register_file_after_move(
            target_abs,
            metadata={
                "source_module": "file-upload",
                "content_kind": "source_material",
                "content_sha256": content_sha256,
            },
        )
        final_path = _to_rel_path(target_abs)
        return {
            "success": True,
            "path": final_path,
            "filename": target_abs.name,
            "size": len(file_data),
            "organized": {"success": True, "archived_path": final_path},
            "message": "文件上传成功",
        }
    except Exception as exc:
        try:
            if target_abs is not None:
                target_abs.unlink(missing_ok=True)
        except Exception:
            pass
        return {"success": False, "filename": filename, "error": str(exc), "message": "文件上传失败"}


def _upload_exchange_files(files: Any, *, source: str = "", note: str = "") -> Dict[str, Any]:
    """Store uploads in the shared exchange zone, bypassing the review cache."""
    batch = new_batch_id()
    target_rel = f"{TEMP_ROOT}/exchange/{batch}"
    stored: List[Dict[str, Any]] = []
    invalid: List[Dict[str, Any]] = []
    for file_storage in _iter_uploaded_file_storages(files):
        result = _upload_staging_file_storage(file_storage, target_dir=target_rel)
        if not result.get("success"):
            invalid.append(result)
            continue
        stored.append(
            {
                "name": str(result.get("filename") or ""),
                "path": str(result.get("path") or ""),
                "size": int(result.get("size") or 0),
            }
        )
    meta = {
        "batch_id": batch,
        "source": str(source or "").strip(),
        "note": str(note or "").strip(),
        "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "files": stored,
    }
    try:
        meta_dir = (_chaco_root() / target_rel).resolve()
        if _is_within(meta_dir, _chaco_root()):
            meta_dir.mkdir(parents=True, exist_ok=True)
            (meta_dir / "meta.json").write_text(
                json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
    except Exception:
        pass
    return {
        "success": bool(stored),
        "batch_id": batch,
        "dir": target_rel,
        "files": stored,
        "invalid_files": invalid,
        "paths": [item["path"] for item in stored],
        "message": f"已提交 {len(stored)} 个文件到共享交换区（临时区）" if stored else "没有可提交的文件",
    }


def _upload_staging_file_storage(file_storage: Any, *, target_dir: str) -> Dict[str, Any]:
    """Stream a remote-device upload to staging without buffering up to 2 GiB."""
    filename = str(getattr(file_storage, "filename", "") or "").strip()
    validation_error = chaco_manager._validate_upload_payload(b"x", filename)
    if validation_error and str(validation_error.get("error") or "") not in {"file_too_large"}:
        result = dict(validation_error)
        result.setdefault("filename", filename)
        return result
    safe_filename = chaco_manager.ensure_storage_timestamped_name(filename)
    root = _chaco_root()
    target_root = (root / target_dir).resolve()
    if not _is_within(target_root, root):
        return {"success": False, "filename": filename, "error": "target_path_outside_root"}
    target_root.mkdir(parents=True, exist_ok=True)
    target = _ensure_unique_path(target_root / safe_filename, ensure_timestamp=True)
    partial = target.with_name(f".{target.name}.part")
    written = 0
    try:
        stream = getattr(file_storage, "stream", file_storage)
        with partial.open("wb") as handle:
            while True:
                chunk = stream.read(1024 * 1024)
                if not chunk:
                    break
                written += len(chunk)
                if written > MAX_DELIVERY_BYTES:
                    raise ValueError("file_too_large")
                handle.write(chunk)
        if written <= 0:
            raise ValueError("empty_file")
        os.replace(partial, target)
        return {
            "success": True,
            "path": _to_rel_path(target),
            "filename": target.name,
            "size": written,
            "message": "文件已进入仓库待审核区",
        }
    except Exception as exc:
        partial.unlink(missing_ok=True)
        target.unlink(missing_ok=True)
        return {"success": False, "filename": filename, "error": str(exc), "message": "文件上传失败"}


def _upload_workspace_files(files: Any, *, destination: str) -> Dict[str, Any]:
    target_dir = "." if destination == _MOBILE_LIBRARY_SCOPE else _MOBILE_UPLOAD_CURRENT_WORK_DIR
    results: List[Dict[str, Any]] = []
    recent_items: List[Dict[str, Any]] = []

    for file_storage in _iter_uploaded_file_storages(files):
        if destination == _MOBILE_LIBRARY_SCOPE:
            upload_result = _upload_library_file_storage(file_storage)
        else:
            upload_result = _upload_staging_file_storage(file_storage, target_dir=target_dir)
        if not upload_result.get("success"):
            results.append(upload_result)
            continue

        final_path = str(upload_result.get("path") or "").strip()
        stage = destination
        organized = upload_result.get("organized")

        recent_items.append(
            {
                "path": final_path,
                "name": Path(final_path).name,
                "source_path": f"upload://{destination}",
                "imported_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            }
        )
        results.append(
            {
                "success": True,
                "filename": Path(final_path).name,
                "path": final_path,
                "size": upload_result.get("size"),
                "destination": destination,
                "stage": stage,
                "organized": organized,
            }
        )

    if recent_items:
        record_recent_imports(recent_items)

    success_count = sum(1 for item in results if item.get("success"))
    failed_count = sum(1 for item in results if not item.get("success"))
    if not results:
        return {"success": False, "error": "missing file", "status_code": 400}

    first_error = next(
        (
            str(item.get("error") or item.get("message") or "upload failed")
            for item in results
            if not item.get("success")
        ),
        "",
    )
    return {
        "success": failed_count == 0,
        "destination": destination,
        "target_dir": target_dir,
        "uploaded_count": success_count,
        "failed_count": failed_count,
        "results": results,
        "error": first_error if failed_count else "",
        "message": first_error if failed_count else "",
        "status_code": 200 if failed_count == 0 else 400,
    }


def _archive_mobile_workspace_file(path_text: str) -> Dict[str, Any]:
    src_abs, src_rel = _resolve_path_in_chaco(path_text, must_exist=True)
    if not src_abs.is_file():
        raise ValueError("source must be file")
    if not is_staging_path(src_rel):
        raise ValueError("only temp staging files can be archived")

    final_abs, final_rel = _archive_explicit_workspace_file(src_abs)
    update_delivered_target_path(src_rel, final_rel)
    update_recent_import_path(src_rel, final_rel)
    update_delivery_file_path(src_rel, final_rel, archived=True)
    record_recent_imports(
        [
            {
                "path": final_rel,
                "name": final_abs.name,
                "source_path": src_rel,
                "imported_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            }
        ]
    )
    return {
        "success": True,
        "from": src_rel,
        "to": final_rel,
        "filename": final_abs.name,
        "organized": {"success": True, "archived_path": final_rel},
    }


def _normalize_dir_value(directory: str) -> str:
    text = str(directory or ".").strip() or "."
    if text in {".", "./"}:
        return "."
    abs_dir, rel_dir = _resolve_path_in_chaco(text, must_exist=False)
    # If user passed a file path, use its parent as browse directory.
    if abs_dir.exists() and abs_dir.is_file():
        rel_dir = str(Path(rel_dir).parent).replace("\\", "/")
    rel_dir = str(rel_dir).strip().replace("\\", "/")
    return rel_dir or "."


def _workspace_summary_lookup() -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    """Read the summary store once for a list request.

    A workspace may have hundreds of files. Calling ``get_summary`` for each one
    repeatedly parses the JSON store and makes opening the file list depend on
    content extraction for every file without a summary.
    """
    try:
        raw_summaries = file_summary_manager.get_all_summaries()
    except Exception:
        return {}, {}

    by_path: Dict[str, Dict[str, Any]] = {}
    by_name: Dict[str, Dict[str, Any]] = {}
    for raw_path, raw_summary in raw_summaries.items():
        if not isinstance(raw_summary, dict):
            continue
        path_key = str(raw_summary.get("file_path") or raw_path or "").replace("\\", "/").lstrip("./")
        summary = dict(raw_summary)
        if path_key:
            by_path[path_key] = summary

        name = str(raw_summary.get("file_name") or Path(path_key).name or "").strip()
        if not name:
            continue
        current = by_name.get(name)
        if current is None or (
            str(summary.get("updated_at") or ""),
            int(summary.get("usage_count") or 0),
        ) >= (
            str(current.get("updated_at") or ""),
            int(current.get("usage_count") or 0),
        ):
            by_name[name] = summary
    return by_path, by_name


def _list_workspace_files(
    *,
    search: str = "",
    limit: int = 400,
    directory: str = ".",
    scope: str = "all",
    worker_id: str = "",
    delivery_source: str = "",
    task_id: str = "",
) -> Dict[str, Any]:
    profile_list = str(os.getenv("CHACO_WORKSPACE_LIST_PROFILE", "")).strip().lower() in {"1", "true", "yes"}
    started_at = time.perf_counter()

    def _profile(stage: str) -> None:
        if profile_list:
            logger.info("Workspace list stage=%s elapsed_ms=%d", stage, (time.perf_counter() - started_at) * 1000)

    candidates: List[Tuple[float, Any, Path, str, Optional[Dict[str, Any]], Dict[str, Any]]] = []
    dir_set = {"."}
    root = _chaco_root()
    files = _iter_workspace_files(root)
    _profile("files-enumerated")
    keyword = str(search or "").strip().lower()
    selected_scope = str(scope or "all").strip().lower() or "all"
    _SCOPE_DIR = {
        "temp": "temp",
        "exchange": f"{TEMP_ROOT}/exchange",
        "worker_uploads": f"{TEMP_ROOT}/worker_uploads",
        "mobile_uploads": f"{TEMP_ROOT}/mobile_uploads",
        "current_work": "temp",
        "source_hub": "source_hub",
        "weekly_reports": "weekly_reports",
        "skills": "skills",
        "library": "library",
        "notes": "notes",
        "supervisor": "supervisor",
    }
    if selected_scope not in {"all", "recent_imports", *_SCOPE_DIR.keys()}:
        raise ValueError("invalid scope")

    selected_dir = _normalize_dir_value(directory)
    if selected_scope in _SCOPE_DIR:
        selected_dir = _SCOPE_DIR[selected_scope]

    recent_import_meta = {
        str(item.get("path") or "").strip().replace("\\", "/"): item
        for item in list_recent_imports(limit=max(limit, 200), existing_only=True)
    }
    requested_worker_id = str(worker_id or "").strip()
    requested_delivery_source = str(delivery_source or "").strip().lower()
    requested_task_id = str(task_id or "").strip()
    worker_names = _worker_upload_names()
    delivery_meta = delivery_metadata_by_path()
    summaries_by_path, summaries_by_name = _workspace_summary_lookup()
    _profile("summaries-loaded")

    _LIBRARY_PREFIXES = (
        "library/",
        "documents/",
        "images/",
        "tables/",
        "code/",
        "audio/",
        "video/",
        "archives/",
        "others/",
    )

    for rel_path, abs_path, file_stat in files:
        rel_path = str(rel_path).replace("\\", "/")
        if rel_path.startswith(_EXCLUDED_FILE_PREFIXES):
            continue
        rel = rel_path
        directory_name = str(Path(rel).parent).replace("\\", "/").strip()
        if directory_name and directory_name != ".":
            dir_set.add(directory_name)

        if selected_scope in ("temp", "current_work", "staging", "workspace"):
            if not is_staging_path(rel):
                continue
            # Exchange has its own lane; keep the "temp" lane disjoint from it.
            if rel.startswith(f"{TEMP_ROOT}/exchange/"):
                continue
        elif selected_scope == "exchange":
            if not rel.startswith(f"{TEMP_ROOT}/exchange/"):
                continue
        elif selected_scope == "worker_uploads":
            if not rel.startswith(f"{TEMP_ROOT}/worker_uploads/"):
                continue
        elif selected_scope == "mobile_uploads":
            if not rel.startswith(f"{TEMP_ROOT}/mobile_uploads/"):
                continue

        elif selected_scope == "source_hub":
            if not (rel.startswith("source_hub/") or rel.startswith("temp/source_hub/") or rel.startswith("current_work/source_hub/")):
                continue
        elif selected_scope == "library":
            if not rel.startswith(_LIBRARY_PREFIXES):
                continue
        elif selected_scope == "weekly_reports":
            if not rel.startswith("weekly_reports/"):
                continue
        elif selected_scope == "skills":
            if not rel.startswith("skills/"):
                continue
        elif selected_scope == "notes":
            if not rel.startswith("notes/"):
                continue
        elif selected_scope == "recent_imports":
            if rel not in recent_import_meta:
                continue
            if selected_dir != "." and not rel.startswith(f"{selected_dir}/"):
                continue
        else:
            # all — honor optional directory browse filter
            if selected_dir != "." and not rel.startswith(f"{selected_dir}/"):
                continue

        summary_data = summaries_by_path.get(rel) or summaries_by_name.get(abs_path.name) or {}
        if not normalize_category_id(summary_data.get("semantic_category")):
            runtime_metadata = {
                **infer_warehouse_summary_metadata(rel),
                **summary_data,
                "source_module": str(summary_data.get("source_module") or rel),
            }
            runtime_classification = classify_file_semantics(
                file_name=rel,
                file_type=chaco_manager.file_organizer.get_file_category(rel) or "其他",
                summary=str(summary_data.get("summary") or ""),
                content_preview=str(summary_data.get("content_preview") or ""),
                metadata=runtime_metadata,
            )
            summary_data = {**summary_data, **runtime_classification}
        if keyword:
            search_text = " ".join(
                [
                    rel,
                    abs_path.name,
                    str(summary_data.get("summary") or ""),
                    str(summary_data.get("content_preview") or ""),
                    str(summary_data.get("semantic_category_label") or ""),
                    str(summary_data.get("content_kind") or ""),
                    " ".join(summary_data.get("tags") or []) if isinstance(summary_data.get("tags"), list) else "",
                ]
            ).lower()
            if keyword not in search_text:
                continue
        recent_meta = recent_import_meta.get(rel)
        try:
            candidates.append((file_stat.st_mtime, file_stat, abs_path, rel, recent_meta, summary_data))
        except OSError:
            continue

    _profile("candidates-built")

    if selected_scope == "recent_imports":
        candidates.sort(
            key=lambda candidate: (
                str((candidate[4] or {}).get("imported_at") or ""),
                candidate[0],
            ),
            reverse=True,
        )
    else:
        candidates.sort(key=lambda candidate: candidate[0], reverse=True)
    if limit > 0:
        candidates = candidates[:limit]

    _profile("candidates-limited")

    items: List[Dict[str, Any]] = []
    category_counts: Dict[str, int] = {}
    for _, file_stat, abs_path, rel, recent_meta, summary_data in candidates:
        item = _file_item(
            abs_path,
            rel,
            summary_data=summary_data,
            include_preview=False,
            file_stat=file_stat,
        )
        if recent_meta:
            item["recent_imported_at"] = str(recent_meta.get("imported_at") or "")
        item.update(_worker_upload_metadata(rel, file_stat, worker_names))
        item.update(delivery_meta.get(rel, {}))
        items.append(item)
        category_id = str(item.get("semantic_category") or "uncategorized")
        category_counts[category_id] = category_counts.get(category_id, 0) + 1
    _profile("items-built")


    return {
        "items": items,
        "directories": sorted(dir_set),
        "selected_dir": selected_dir,
        "selected_scope": selected_scope,
    }


def _archive_explicit_workspace_file(
    abs_path: Path,
    *,
    preferred_root: str = "",
) -> Tuple[Path, str]:
    if not abs_path.exists() or not abs_path.is_file():
        raise ValueError("path must be an existing file")
    root = _chaco_root()
    resolved = abs_path.resolve()
    if not _is_within(resolved, root):
        raise ValueError("path must be inside workspace root")
    if _is_within(resolved, _teamwork_root()):
        raise ValueError("cannot archive teamwork files directly")

    requested_root = str(preferred_root or "").strip().strip("/\\")
    folder_name = WEEKLY_REPORTS_ROOT if requested_root == WEEKLY_REPORTS_ROOT else LIBRARY_ROOT
    target_dir = (root / folder_name).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    source_rel = _to_rel_path(resolved)
    content_sha256 = _sha256_file(resolved)
    duplicate = _find_existing_archived_content(
        content_sha256,
        exclude_path=source_rel,
        allowed_roots=[folder_name],
    )
    if duplicate is not None:
        duplicate_abs, duplicate_rel = duplicate
        resolved.unlink(missing_ok=False)
        return duplicate_abs, duplicate_rel

    if resolved.parent == target_dir:
        chaco_manager._register_file_after_move(resolved)
        return resolved, _to_rel_path(resolved)

    target_abs = _ensure_unique_path(target_dir / resolved.name, ensure_timestamp=True)
    shutil.move(str(resolved), str(target_abs))
    chaco_manager._register_file_after_move(
        target_abs,
        metadata={"content_sha256": content_sha256},
    )
    return target_abs, _to_rel_path(target_abs)




def _list_chaco_directories() -> List[str]:
    """List directories under data/chaco (including empty), for move pickers."""
    root = _chaco_root()
    out = {"."}
    if not root.is_dir():
        return ["."]
    for dirpath, dirnames, _filenames in os.walk(root):
        # prune skipped names in-place
        dirnames[:] = [
            name
            for name in dirnames
            if name not in _DIRECTORY_SKIP_NAMES and not str(name).startswith(".")
        ]
        abs_dir = Path(dirpath).resolve()
        try:
            rel = abs_dir.relative_to(root).as_posix()
        except Exception:
            continue
        if rel in {".", ""}:
            continue
        if any(rel == p.rstrip("/") or rel.startswith(p) for p in _DIRECTORY_SKIP_PREFIXES):
            continue
        out.add(rel)
    return sorted(out, key=lambda value: (value != ".", value.lower()))


def _validate_rename_basename(new_name: str) -> str:
    name = str(new_name or "").strip()
    if not name:
        raise ValueError("new_name is required")
    if name in {".", ".."}:
        raise ValueError("invalid new_name")
    if "/" in name or "\\" in name:
        raise ValueError("new_name must be a basename")
    if re.search(r"[\x00-\x1f]", name):
        raise ValueError("new_name contains control characters")
    return name


def _reindex_after_path_change(*, old_rel: str, new_abs: Path) -> str:
    """Drop old summary/vector keys and register the new file path."""
    try:
        file_summary_manager.remove_summary(old_rel)
    except Exception:
        pass
    try:
        file_summary_manager.remove_summary(Path(old_rel).name)
    except Exception:
        pass
    _delete_vector_summary(old_rel)
    try:
        chaco_manager._register_file_after_move(new_abs)
    except Exception:
        _clear_file_search_cache()
    return _to_rel_path(new_abs)


def _is_mobile_downloadable(rel_path: str) -> bool:
    return _is_mobile_library_file(rel_path) or _is_mobile_current_work_file(rel_path)


def _guess_attachment_mimetype(abs_path: Path) -> str:
    mime_type, _ = mimetypes.guess_type(str(abs_path))
    return mime_type or "application/octet-stream"


def _delete_vector_summary(rel_path: str) -> None:
    try:
        from server.app.core_tool.core.main_manager.vector_store import file_vector_store

        file_vector_store.delete_file_summary(rel_path)
    except Exception:
        return


def _ensure_workspace_summary_entry(abs_path: Path, rel_path: str) -> Dict[str, Any]:
    """Return a path-specific summary row, creating the lightweight row when needed."""
    summary = file_summary_manager.get_summary(rel_path) or {}
    if summary:
        return summary
    file_summary_manager.update_file_location(
        abs_path.name,
        rel_path,
        file_type=chaco_manager.file_organizer.get_file_category(rel_path) or "其他",
        metadata={
            "library_domain": "general",
            "source_module": "workspace",
        },
    )
    return file_summary_manager.get_summary(rel_path) or {}


def _delete_workspace_file_record(
    abs_path: Path,
    rel_path: str,
    *,
    reason: str = "user_delete",
    rejection_reason: str = "",
    delete_vector: bool = True,
) -> Dict[str, Any]:
    """Move one verified warehouse file to recoverable trash and remove active indexes."""
    summary_snapshot = file_summary_manager.get_summary(rel_path) or {}
    knowledge_enabled = rel_path in manual_knowledge_base.enrolled_paths()
    trash_record = move_to_trash(
        rel_path,
        reason=reason,
        summary_snapshot=summary_snapshot,
        knowledge_enabled=knowledge_enabled,
    )
    if knowledge_enabled:
        try:
            manual_knowledge_base.remove(rel_path)
        except Exception:
            logger.warning("failed to remove manual knowledge entry for %s", rel_path, exc_info=True)
    try:
        file_summary_manager.remove_summary(rel_path)
    except Exception:
        pass
    try:
        file_summary_manager.remove_summary(abs_path.name)
    except Exception:
        pass
    if delete_vector:
        _delete_vector_summary(rel_path)
    remove_recent_import_path(rel_path)
    if reason == "review_rejected":
        mark_delivery_file_rejected(rel_path, reason=rejection_reason or "仓库审核拒绝")
    else:
        mark_delivery_file_deleted(rel_path)
    return trash_record


def _parse_workspace_datetime(value: Any) -> Optional[datetime]:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone().replace(tzinfo=None)
        return parsed
    except ValueError:
        return None


def _cleanup_candidate_item(
    item: Dict[str, Any],
    *,
    now: datetime,
    duplicate_count: int = 1,
) -> Dict[str, Any]:
    modified = _parse_workspace_datetime(item.get("modified_at")) or now
    last_accessed = _parse_workspace_datetime(item.get("last_accessed_at"))
    reference = last_accessed or modified
    age_days = max(0, int((now - modified).total_seconds() // 86400))
    unused_days = max(0, int((now - reference).total_seconds() // 86400))
    usage_events = item.get("usage_events") if isinstance(item.get("usage_events"), dict) else {}
    usage_count = max(0, int(item.get("usage_count") or 0))
    meaningful_usage = (
        int(usage_events.get("citation") or 0) * 4
        + int(usage_events.get("retrieval") or 0) * 2
        + int(usage_events.get("download") or 0) * 2
        + int(usage_events.get("open") or 0)
        + int(usage_events.get("export") or 0) * 3
    )
    if usage_events:
        usage_count = meaningful_usage
    size = max(0, int(item.get("size") or 0))

    # Old and never-used files rank first. Size only breaks otherwise-similar
    # ties, so a new large delivery is not suggested for deletion immediately.
    score = min(unused_days, 365) * 2 + min(age_days, 365)
    score += 80 if usage_count == 0 else (35 if usage_count == 1 else max(0, 20 - usage_count * 3))
    score += min(30, int(size / (50 * 1024 * 1024)))
    if duplicate_count > 1:
        score += 120
    reasons: List[str] = []
    if usage_count == 0:
        reasons.append("尚未打开")
    elif usage_count == 1:
        reasons.append("仅使用 1 次")
    if unused_days >= 30:
        reasons.append(f"{unused_days} 天未使用")
    elif age_days >= 30:
        reasons.append(f"已存放 {age_days} 天")
    if size >= 100 * 1024 * 1024:
        reasons.append("占用空间较大")
    if duplicate_count > 1:
        reasons.insert(0, f"发现 {duplicate_count} 份相同内容")
    if not reasons:
        reasons.append("使用频率较低")
    return {
        **item,
        "cleanup_score": score,
        "age_days": age_days,
        "unused_days": unused_days,
        "cleanup_reasons": reasons,
        "duplicate_count": duplicate_count,
    }


def _duplicate_group_info(rows: List[Dict[str, Any]]) -> Tuple[Dict[str, int], Dict[str, str]]:
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for row in rows:
        digest = str(row.get("content_sha256") or "").strip().lower()
        if digest:
            groups.setdefault(digest, []).append(row)
    counts: Dict[str, int] = {}
    canonical: Dict[str, str] = {}
    for digest, members in groups.items():
        counts[digest] = len(members)
        referenced = {
            str(item.get("duplicate_of") or "").replace("\\", "/").strip("/")
            for item in members
            if str(item.get("duplicate_of") or "").strip()
        }
        existing_referenced = sorted(
            str(item.get("path") or "") for item in members
            if str(item.get("path") or "") in referenced
        )
        if existing_referenced:
            canonical[digest] = existing_referenced[0]
            continue
        ranked = sorted(
            members,
            key=lambda item: (
                not bool(item.get("retained")),
                -int(item.get("usage_count") or 0),
                str(item.get("path") or ""),
            ),
        )
        canonical[digest] = str((ranked[0] if ranked else {}).get("path") or "")
    return counts, canonical


@workspace_bp.route("/context", methods=["GET"])
async def get_workspace_context():
    return jsonify(
        {
            "workspace_root": str(_chaco_root()),
            "current_work_dir": str(Path(chaco_manager.current_work_dir).resolve()),
                "agent_runtime": {
                "name": "agent_toolkit",
                "work_dir": str(Path(chaco_manager.current_work_dir).resolve()),
            },
        }
    )


@workspace_bp.route("/files", methods=["GET"])
async def list_workspace_files():
    search = request.args.get("search") or ""
    directory = request.args.get("dir") or "."
    scope = request.args.get("scope") or "all"
    worker_id = request.args.get("worker_id") or ""
    delivery_source = request.args.get("delivery_source") or ""
    task_id = request.args.get("task_id") or ""
    limit_raw = request.args.get("limit")
    try:
        limit = int(limit_raw) if limit_raw is not None else 400
    except Exception:
        limit = 400

    try:
        payload = await asyncio.to_thread(
            _list_workspace_files,
            search=search,
            limit=max(20, min(limit, 1000)),
            directory=directory,
            scope=scope,
            worker_id=worker_id,
            delivery_source=delivery_source,
            task_id=task_id,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(payload)


@workspace_bp.route("/categories", methods=["GET"])
async def list_workspace_categories():
    return jsonify({"items": category_catalog(), "default_view": "category"})


@workspace_bp.route("/files/category", methods=["POST"])
async def update_workspace_file_category():
    payload = await request.get_json(silent=True) or {}
    file_path = str(payload.get("path") or "").strip()
    semantic_category = normalize_category_id(payload.get("semantic_category"))
    if not file_path:
        return jsonify({"success": False, "error": "missing path"}), 400
    if not semantic_category:
        return jsonify({"success": False, "error": "invalid semantic category"}), 400

    try:
        abs_path, rel_path = _resolve_path_in_chaco(file_path, must_exist=True)
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    if not abs_path.is_file():
        return jsonify({"success": False, "error": "path must be a file"}), 400

    updated = file_summary_manager.update_summary_metadata(
        rel_path,
        semantic_category=semantic_category,
        semantic_category_label=category_label(semantic_category),
        classification_source="manual",
        classification_confidence="1.0",
        classification_version=CLASSIFICATION_VERSION,
        classification_status="ready",
        classified_at=datetime.now(timezone.utc).isoformat(),
    )
    if not updated:
        file_summary_manager.update_file_location(
            abs_path.name,
            rel_path,
            file_type=chaco_manager.file_organizer.get_file_category(rel_path) or "其他",
            metadata={
                "library_domain": "general",
                "source_module": "workspace-manual-category",
                "semantic_category": semantic_category,
                "semantic_category_label": category_label(semantic_category),
                "classification_source": "manual",
                "classification_confidence": "1.0",
                "classification_version": CLASSIFICATION_VERSION,
                "classification_status": "ready",
                "classified_at": datetime.now(timezone.utc).isoformat(),
            },
        )
        updated = file_summary_manager.update_summary_metadata(
            rel_path,
            semantic_category=semantic_category,
            semantic_category_label=category_label(semantic_category),
            classification_source="manual",
            classification_confidence="1.0",
            classification_version=CLASSIFICATION_VERSION,
            classification_status="ready",
            classified_at=datetime.now(timezone.utc).isoformat(),
        )
    if not updated:
        return jsonify({"success": False, "error": "summary record not found"}), 404

    _clear_file_search_cache()
    summary_data = file_summary_manager.get_summary(rel_path) or {}
    return jsonify(
        {
            "success": True,
            "item": _file_item(abs_path, rel_path, summary_data=summary_data, include_preview=False),
        }
    )


@workspace_bp.route("/mobile/overview", methods=["GET"])
async def get_mobile_workspace_overview():
    return jsonify(_build_mobile_workspace_overview())


@workspace_bp.route("/mobile/files", methods=["GET"])
async def list_mobile_workspace_files():
    search = request.args.get("search") or ""
    directory = request.args.get("dir") or "."
    scope = request.args.get("scope") or _MOBILE_LIBRARY_SCOPE
    limit_raw = request.args.get("limit")
    try:
        limit = int(limit_raw) if limit_raw is not None else 200
    except Exception:
        limit = 200

    try:
        payload = await asyncio.to_thread(
            _list_mobile_workspace_files,
            search=search,
            limit=max(20, min(limit, 500)),
            directory=directory,
            scope=scope,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(payload)


@workspace_bp.route("/files/knowledge", methods=["POST"])
async def update_workspace_file_knowledge():
    """Explicitly add or remove one archived warehouse file from retrieval."""
    payload = await request.get_json(silent=True) or {}
    file_path = str(payload.get("path") or "").strip()
    enabled = _bool_param(payload.get("enabled"), default=True)
    if not file_path:
        return jsonify({"success": False, "error": "missing path"}), 400
    try:
        item = await asyncio.to_thread(
            manual_knowledge_base.enroll if enabled else manual_knowledge_base.remove,
            file_path,
        )
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    except Exception as exc:
        logger.exception("knowledge enrollment failed for %s", file_path)
        return jsonify({"success": False, "error": str(exc)}), 500
    return jsonify({"success": True, "item": item})


@workspace_bp.route("/mobile/upload", methods=["POST"])
async def upload_mobile_workspace_file():
    files = await request.files
    if not files:
        return jsonify({"success": False, "error": "missing file"}), 400

    results = [item for item in (result.get("results") or []) if isinstance(item, dict)]
    failed_count = sum(1 for item in results if not item.get("success"))
    result["uploaded_count"] = sum(1 for item in results if item.get("success"))
    result["failed_count"] = failed_count
    result["success"] = failed_count == 0
    if failed_count:
        result["error"] = next(
            (str(item.get("error") or "文件上传失败") for item in results if not item.get("success")),
            "文件上传失败",
        )
        result["message"] = result["error"]
        result["status_code"] = 400
    status_code = int(result.pop("status_code", 200))
    return jsonify(result), status_code


@workspace_bp.route("/mobile/archive", methods=["POST"])
async def archive_mobile_workspace_file():
    return jsonify({"success": False, "error": "请在主系统文件仓库审核并归档"}), 403


@workspace_bp.route("/mobile/download-authorize", methods=["POST"])
async def authorize_mobile_workspace_download():
    """Confirm the current login password and mint a short, path-bound ticket."""
    payload = await request.get_json(silent=True) or {}
    path_text = str(payload.get("path") or "").strip()
    password = str(payload.get("password") or "")
    if not path_text or not password:
        return jsonify({"success": False, "error": "文件路径和登录密码不能为空"}), 400
    try:
        abs_path, rel_path = _resolve_path_in_chaco(path_text, must_exist=True)
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    if not abs_path.is_file() or not _is_mobile_downloadable(rel_path):
        return jsonify({"success": False, "error": "文件不在允许下载的范围内"}), 403
    from server.app.security.download_auth import issue_download_ticket, verify_login_password_attempt

    valid, retry_after = verify_login_password_attempt(password, f"mobile:{request.remote_addr or 'unknown'}")
    if retry_after:
        response = jsonify({"success": False, "error": "尝试次数过多，请稍后再试", "retry_after": retry_after})
        response.headers["Retry-After"] = str(retry_after)
        return response, 429
    if not valid:
        return jsonify({"success": False, "error": "登录密码错误"}), 401
    response = jsonify(
        {
            "success": True,
            "ticket": issue_download_ticket(rel_path),
            "path": rel_path,
            "expires_in": 180,
        }
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@workspace_bp.route("/mobile/download", methods=["GET"])
async def download_mobile_workspace_file():
    """Download a mobile-visible warehouse file (any type, including zip)."""
    path_text = str(request.args.get("path") or "").strip()
    if not path_text:
        return jsonify({"success": False, "error": "missing path"}), 400
    if ".." in path_text.replace("\\", "/"):
        return jsonify({"success": False, "error": "illegal path"}), 403
    try:
        abs_path, rel_path = _resolve_path_in_chaco(path_text, must_exist=True)
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    if not abs_path.is_file():
        return jsonify({"success": False, "error": "path must be file"}), 400
    if not _is_mobile_downloadable(rel_path):
        return jsonify({"success": False, "error": "file not in mobile-visible warehouse zones"}), 403

    from server.app.security.download_auth import verify_download_ticket

    ticket = str(request.args.get("ticket") or "").strip()
    if not verify_download_ticket(ticket, rel_path):
        return jsonify({"success": False, "error": "下载验证已失效，请重新输入登录密码"}), 401

    mime_type = _guess_attachment_mimetype(abs_path)
    encoded_name = quote(abs_path.name)
    try:
        _ensure_workspace_summary_entry(abs_path, rel_path)
        file_summary_manager.record_usage(rel_path, "download")
    except Exception:
        logger.debug("failed to record mobile download usage for %s", rel_path, exc_info=True)
    response = await send_file(
        str(abs_path),
        mimetype=mime_type,
        as_attachment=True,
        attachment_filename=abs_path.name,
    )
    response.headers["Content-Disposition"] = (
        f"attachment; filename=\"{abs_path.name}\"; filename*=UTF-8''{encoded_name}"
    )
    return response


@workspace_bp.route("/directories", methods=["GET"])
async def list_workspace_directories():
    """List folders under data/chaco for move pickers (includes empty dirs)."""
    try:
        directories = _list_chaco_directories()
        return jsonify({"success": True, "directories": directories, "count": len(directories)})
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500


@workspace_bp.route("/files/upload", methods=["POST"])
async def upload_workspace_file():
    files = await request.files
    if not files:
        return jsonify({"success": False, "error": "missing file"}), 400

    form_data = await request.form
    try:
        destination = _normalize_upload_destination(form_data.get("destination"))
    except ValueError:
        return jsonify({"success": False, "error": "invalid destination"}), 400

    result = _upload_workspace_files(files, destination=destination)
    status_code = int(result.pop("status_code", 200))
    return jsonify(result), status_code


@workspace_bp.route("/exchange/upload", methods=["POST"])
async def upload_exchange_files():
    """CLI/role handover endpoint: write files to temp/exchange, no review."""
    files = await request.files
    if not files:
        return jsonify({"success": False, "error": "missing file"}), 400
    form_data = await request.form
    result = _upload_exchange_files(
        files,
        source=str(form_data.get("source") or ""),
        note=str(form_data.get("note") or ""),
    )
    return jsonify(result), (200 if result.get("success") else 400)


@workspace_bp.route("/files/move", methods=["POST"])
async def move_workspace_file():
    payload = await request.get_json() or {}
    from_path = str(payload.get("from") or "").strip()
    to_path = str(payload.get("to_path") or "").strip()
    to_dir = str(payload.get("to_dir") or "").strip()
    auto_organize = _bool_param(payload.get("auto_organize"), default=False)

    if not from_path:
        return jsonify({"error": "missing from path"}), 400

    try:
        src_abs, src_rel = _resolve_path_in_chaco(from_path, must_exist=True)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    if not src_abs.is_file():
        return jsonify({"error": "source must be file"}), 400

    if src_rel.startswith("teamwork/"):
        return jsonify({"error": "legacy teamwork files are isolated"}), 400

    try:
        if to_path:
            dst_abs, _ = _resolve_path_in_chaco(to_path, must_exist=False)
            dst_parent = dst_abs.parent
            dst_name = dst_abs.name
        else:
            target_dir_text = to_dir or "."
            dst_parent, _ = _resolve_path_in_chaco(target_dir_text, must_exist=False)
            dst_name = src_abs.name
        if _is_within(dst_parent, _teamwork_root()):
            return jsonify({"error": "cannot move workspace files into teamwork folder"}), 400

        dst_parent.mkdir(parents=True, exist_ok=True)
        dst_is_current_work = _is_within(dst_parent.resolve(), Path(chaco_manager.current_work_dir).resolve())
        ensure_timestamp = auto_organize or (is_staging_path(src_rel) and not dst_is_current_work)
        dst_abs = _ensure_unique_path(
            dst_parent / dst_name,
            ensure_timestamp=ensure_timestamp,
        )

        shutil.move(str(src_abs), str(dst_abs))
        dst_rel = _to_rel_path(dst_abs)

        organize_result = None
        final_abs = dst_abs
        final_rel = dst_rel
        if auto_organize:
            final_abs, final_rel = _archive_explicit_workspace_file(dst_abs)
            organize_result = {"success": True, "archived_path": final_rel}
            try:
                file_summary_manager.remove_summary(src_rel)
            except Exception:
                pass
            _delete_vector_summary(src_rel)
            _clear_file_search_cache()
        else:
            final_rel = _reindex_after_path_change(old_rel=src_rel, new_abs=dst_abs)
        update_delivered_target_path(src_rel, final_rel)
        update_recent_import_path(src_rel, final_rel)
        update_delivery_file_path(src_rel, final_rel, archived=bool(auto_organize))
        await asyncio.to_thread(manual_knowledge_base.relocate, src_rel, final_rel)
        return jsonify(
            {
                "success": True,
                "from": src_rel,
                "to": final_rel,
                "organized": organize_result,
            }
        )
    except Exception as exc:
        return jsonify({"error": f"move failed: {exc}"}), 500


@workspace_bp.route("/files/rename", methods=["POST"])
async def rename_workspace_file():
    """Rename a warehouse file in-place (basename only) and refresh indexes."""
    payload = await request.get_json() or {}
    file_path = str(payload.get("path") or "").strip()
    try:
        new_name = _validate_rename_basename(payload.get("new_name") or payload.get("name") or "")
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    if not file_path:
        return jsonify({"success": False, "error": "missing path"}), 400

    try:
        abs_path, rel_path = _resolve_path_in_chaco(file_path, must_exist=True)
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400

    if rel_path.startswith("teamwork/"):
        return jsonify({"success": False, "error": "legacy teamwork files are isolated"}), 400
    if not abs_path.is_file():
        return jsonify({"success": False, "error": "path must be file"}), 400

    dst_abs = (abs_path.parent / new_name).resolve()
    try:
        dst_abs.relative_to(_chaco_root())
    except Exception:
        return jsonify({"success": False, "error": "destination outside warehouse"}), 400
    if dst_abs == abs_path.resolve():
        return jsonify({"success": True, "from": rel_path, "to": rel_path, "unchanged": True})
    if dst_abs.exists():
        return jsonify({"success": False, "error": "target already exists"}), 409

    try:
        abs_path.rename(dst_abs)
        final_rel = _reindex_after_path_change(old_rel=rel_path, new_abs=dst_abs)
        update_delivered_target_path(rel_path, final_rel)
        update_recent_import_path(rel_path, final_rel)
        update_delivery_file_path(rel_path, final_rel)
        await asyncio.to_thread(manual_knowledge_base.relocate, rel_path, final_rel)
        return jsonify({"success": True, "from": rel_path, "to": final_rel})
    except Exception as exc:
        return jsonify({"success": False, "error": f"rename failed: {exc}"}), 500


@workspace_bp.route("/files/archive", methods=["POST"])
async def archive_workspace_files():
    payload = await request.get_json() or {}
    paths_payload = payload.get("paths")
    path_payload = payload.get("path")

    raw_paths: List[str] = []
    if isinstance(paths_payload, list):
        raw_paths.extend([str(item or "").strip() for item in paths_payload if str(item or "").strip()])
    elif path_payload is not None:
        text = str(path_payload or "").strip()
        if text:
            raw_paths.append(text)

    if not raw_paths:
        return jsonify({"error": "missing path(s)"}), 400

    normalized_paths: List[str] = []
    invalid_paths: List[str] = []
    for raw in raw_paths:
        try:
            abs_path, rel_path = _resolve_path_in_chaco(raw, must_exist=True)
        except ValueError:
            invalid_paths.append(raw)
            continue
        if not abs_path.is_file():
            invalid_paths.append(raw)
            continue
        if not is_staging_path(rel_path):
            invalid_paths.append(rel_path)
            continue
        normalized_paths.append(rel_path)

    if not normalized_paths:
        return jsonify({"error": "no archivable temp staging files selected", "invalid_paths": invalid_paths}), 400

    delivery_meta = delivery_metadata_by_path()
    moved_files: List[Dict[str, str]] = []
    archive_errors: List[Dict[str, str]] = []
    for rel_path in normalized_paths:
        try:
            abs_path, _ = _resolve_path_in_chaco(rel_path, must_exist=True)
            preferred_root = str((delivery_meta.get(rel_path) or {}).get("preferred_archive_root") or "")
            final_abs, final_rel = _archive_explicit_workspace_file(abs_path, preferred_root=preferred_root)
            if preferred_root == WEEKLY_REPORTS_ROOT:
                try:
                    file_summary_manager.update_summary_metadata(
                        final_rel,
                        content_kind="weekly_report",
                        semantic_category="weekly_reports",
                        semantic_category_label="知识周报",
                        classification_source="system",
                        classification_status="ready",
                    )
                except Exception:
                    logger.debug("failed to tag weekly report %s", final_rel, exc_info=True)
            moved_files.append({"from": rel_path, "to": final_rel, "folder": str(Path(final_rel).parent).replace("\\", "/")})
        except Exception as exc:
            archive_errors.append({"path": rel_path, "error": str(exc)})

    result = {
        "success": not archive_errors,
        "moved_files": moved_files,
        "count": len(moved_files),
        "errors": archive_errors,
    }

    for item in result.get("moved_files") or []:
        update_delivered_target_path(item.get("from") or "", item.get("to") or "")
        update_recent_import_path(item.get("from") or "", item.get("to") or "")
        update_delivery_file_path(item.get("from") or "", item.get("to") or "", archived=True)

    return jsonify(
        {
            "success": bool(result.get("success")),
            "result": result,
            "invalid_paths": invalid_paths,
        }
    )


@workspace_bp.route("/files/delete", methods=["POST"])
async def delete_workspace_file():
    payload = await request.get_json() or {}
    file_path = str(payload.get("path") or "").strip()
    if not file_path:
        return jsonify({"error": "missing path"}), 400

    try:
        abs_path, rel_path = _resolve_path_in_chaco(file_path, must_exist=True)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    if rel_path.startswith("teamwork/"):
        return jsonify({"error": "legacy teamwork files are isolated"}), 400

    if not abs_path.is_file():
        return jsonify({"error": "path must be file"}), 400

    summary = file_summary_manager.get_summary(rel_path) or {}
    if bool(summary.get("retained")) and not _bool_param(payload.get("force"), False):
        return jsonify({"error": "retained file must be unmarked before deletion"}), 409

    try:
        trash_record = _delete_workspace_file_record(abs_path, rel_path, reason="user_delete")
        _clear_file_search_cache()
        return jsonify({"success": True, "deleted": rel_path, "trashed": True, "trash_id": trash_record.get("trash_id")})
    except Exception as exc:
        return jsonify({"error": f"delete failed: {exc}"}), 500


@workspace_bp.route("/files/retention", methods=["POST"])
async def update_workspace_file_retention():
    payload = await request.get_json(silent=True) or {}
    file_path = str(payload.get("path") or "").strip()
    retained = _bool_param(payload.get("retained"), False)
    if not file_path:
        return jsonify({"success": False, "error": "missing path"}), 400
    try:
        abs_path, rel_path = _resolve_path_in_chaco(file_path, must_exist=True)
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    if not abs_path.is_file():
        return jsonify({"success": False, "error": "path must be a file"}), 400

    _ensure_workspace_summary_entry(abs_path, rel_path)
    updated = file_summary_manager.update_summary_metadata(
        rel_path,
        retained=retained,
        retained_at=datetime.now(timezone.utc).isoformat() if retained else None,
    )
    if not updated:
        return jsonify({"success": False, "error": "summary record not found"}), 404
    summary = file_summary_manager.get_summary(rel_path) or {}
    return jsonify({
        "success": True,
        "item": _file_item(abs_path, rel_path, summary_data=summary, include_preview=False),
    })


@workspace_bp.route("/cleanup/candidates", methods=["GET"])
async def list_workspace_cleanup_candidates():
    try:
        limit = max(20, min(int(request.args.get("limit") or 300), 1000))
    except (TypeError, ValueError):
        limit = 300
    include_retained = _bool_param(request.args.get("include_retained"), True)
    try:
        listed = await asyncio.to_thread(
            _list_workspace_files,
            search="",
            limit=0,
            directory=".",
            scope="all",
        )
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400

    now = datetime.now()
    archived_rows = [
        raw for raw in (listed.get("items") or [])
        if isinstance(raw, dict)
        and str(raw.get("path") or "").replace("\\", "/").startswith(_CLEANUP_ARCHIVE_PREFIXES)
    ]
    digest_counts, digest_canonical = _duplicate_group_info(archived_rows)

    retained_items: List[Dict[str, Any]] = []
    candidates: List[Dict[str, Any]] = []
    for raw in archived_rows:
        digest = str(raw.get("content_sha256") or "").strip().lower()
        path = str(raw.get("path") or "")
        group_count = digest_counts.get(digest, 1) if digest else 1
        is_duplicate_extra = group_count > 1 and path != digest_canonical.get(digest, path)
        ranked = _cleanup_candidate_item(
            raw,
            now=now,
            duplicate_count=group_count if is_duplicate_extra else 1,
        )
        ranked["duplicate_group_count"] = group_count
        ranked["duplicate_canonical"] = digest_canonical.get(digest, "") if digest else ""
        if ranked.get("retained"):
            retained_items.append(ranked)
        else:
            candidates.append(ranked)
    candidates.sort(key=lambda item: (int(item.get("cleanup_score") or 0), int(item.get("size") or 0)), reverse=True)
    retained_items.sort(key=lambda item: str(item.get("modified_at") or ""), reverse=True)
    return jsonify({
        "success": True,
        "items": candidates[:limit],
        "retained_items": retained_items[:limit] if include_retained else [],
        "total": len(candidates),
        "retained_total": len(retained_items),
    })


@workspace_bp.route("/cleanup/delete", methods=["POST"])
async def delete_workspace_cleanup_batch():
    payload = await request.get_json(silent=True) or {}
    raw_paths = payload.get("paths") if isinstance(payload.get("paths"), list) else []
    paths = list(dict.fromkeys(str(item or "").strip() for item in raw_paths if str(item or "").strip()))
    if not paths:
        return jsonify({"success": False, "error": "missing paths"}), 400

    def _move_batch_to_trash() -> Dict[str, Any]:
        deleted: List[str] = []
        skipped: List[Dict[str, str]] = []
        for file_path in paths[:500]:
            try:
                abs_path, rel_path = _resolve_path_in_chaco(file_path, must_exist=True)
                if not abs_path.is_file():
                    raise ValueError("path must be file")
                if not rel_path.startswith(_CLEANUP_ARCHIVE_PREFIXES):
                    raise ValueError("cleanup only accepts formal warehouse files")
                summary = file_summary_manager.get_summary(rel_path) or {}
                if bool(summary.get("retained")):
                    skipped.append({"path": rel_path, "reason": "retained"})
                    continue
                _delete_workspace_file_record(
                    abs_path,
                    rel_path,
                    reason="cleanup",
                    delete_vector=False,
                )
                deleted.append(rel_path)
            except Exception as exc:
                skipped.append({"path": file_path, "reason": str(exc)})
        vector_task: Dict[str, Any] = {}
        if deleted:
            _clear_file_search_cache()
            try:
                from server.app.core_tool.core.main_manager.vector_task_runner import vector_task_runner

                vector_task = vector_task_runner.submit_file_summary_delete(deleted)
            except Exception as exc:
                vector_task = {"accepted": False, "status": "failed", "error": str(exc)}
        return {
            "success": True,
            "deleted": deleted,
            "trashed": deleted,
            "skipped": skipped,
            "vector_cleanup": vector_task,
        }

    return jsonify(await asyncio.to_thread(_move_batch_to_trash))


@workspace_bp.route("/trash", methods=["GET"])
async def list_workspace_trash():
    try:
        limit = max(1, min(int(request.args.get("limit") or 300), 1000))
    except (TypeError, ValueError):
        limit = 300
    items = await asyncio.to_thread(list_trash, limit=limit)
    return jsonify({"success": True, "items": items, "total": len(items)})


@workspace_bp.route("/trash/restore", methods=["POST"])
async def restore_workspace_trash():
    payload = await request.get_json(silent=True) or {}
    trash_id = str(payload.get("trash_id") or "").strip()
    if not trash_id:
        return jsonify({"success": False, "error": "missing trash_id"}), 400
    try:
        restored = await asyncio.to_thread(restore_from_trash, trash_id)
        restored_path = str(restored.get("restored_path") or "")
        restored_abs, _ = _resolve_path_in_chaco(restored_path, must_exist=True)
        snapshot = restored.get("summary_snapshot") if isinstance(restored.get("summary_snapshot"), dict) else {}
        chaco_manager._register_file_after_move(restored_abs, metadata=snapshot)
        if bool(restored.get("knowledge_enabled")):
            try:
                await asyncio.to_thread(manual_knowledge_base.enroll, restored_path)
            except Exception as exc:
                logger.warning("restored file but failed to restore manual knowledge entry: %s", restored_path, exc_info=True)
                restored["knowledge_restore_error"] = str(exc)
        return jsonify({"success": True, "item": restored})
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 400


@workspace_bp.route("/trash/purge", methods=["POST"])
async def purge_workspace_trash():
    payload = await request.get_json(silent=True) or {}
    trash_ids = payload.get("trash_ids") if isinstance(payload.get("trash_ids"), list) else []
    expired_only = _bool_param(payload.get("expired_only"), not bool(trash_ids))
    result = await asyncio.to_thread(
        purge_trash,
        trash_ids=[str(value or "") for value in trash_ids],
        expired_only=expired_only,
    )
    return jsonify(result)


@workspace_bp.route("/files/open", methods=["POST"])
async def open_workspace_file():
    payload = await request.get_json() or {}
    file_path = str(payload.get("path") or "").strip()
    if not file_path:
        return jsonify({"error": "missing path"}), 400

    try:
        abs_path, rel_path = _resolve_path_in_chaco(file_path, must_exist=True)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    if not abs_path.is_file():
        return jsonify({"error": "path must be file"}), 400

    try:
        _open_local_path(abs_path)
        _ensure_workspace_summary_entry(abs_path, rel_path)
        file_summary_manager.record_usage(rel_path, "open")
        return jsonify({"success": True, "opened": rel_path})
    except Exception as exc:
        return jsonify({"error": f"open failed: {exc}"}), 500


@workspace_bp.route("/files/reveal", methods=["POST"])
async def reveal_workspace_file():
    payload = await request.get_json() or {}
    file_path = str(payload.get("path") or "").strip()
    if not file_path:
        return jsonify({"error": "missing path"}), 400

    try:
        abs_path, rel_path = _resolve_path_in_chaco(file_path, must_exist=True)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    try:
        _reveal_local_path(abs_path)
        return jsonify({"success": True, "revealed": rel_path})
    except Exception as exc:
        return jsonify({"error": f"reveal failed: {exc}"}), 500



@workspace_bp.route("/organize", methods=["POST"])
async def organize_workspace_files():
    """Refresh library indexes only; does not reshuffle folders by extension."""
    result = _run_auto_organize()
    knowledge_refresh = await asyncio.to_thread(manual_knowledge_base.refresh_enrolled_files)
    return jsonify(
        {
            "success": bool(result.get("success")),
            "result": result,
            "message": result.get("message") or ("索引维护完成" if result.get("success") else "索引维护失败"),
            "mode": "index_only",
            "knowledge_refresh": knowledge_refresh,
        }
    )


@workspace_bp.route("/floatmd/launch", methods=["POST"])
async def launch_floatmd_notes():
    """Launch FloatMD bound to data/chaco/notes + system LLM env."""
    payload = await request.get_json(silent=True) or {}
    open_path = str(payload.get("path") or payload.get("open_path") or "").strip()
    try:
        from server.app.core_tool.file.floatmd_launcher import launch_floatmd

        result = launch_floatmd(open_path=open_path)
        if open_path:
            try:
                abs_path, rel_path = _resolve_path_in_chaco(open_path, must_exist=True)
                _ensure_workspace_summary_entry(abs_path, rel_path)
                file_summary_manager.record_usage(rel_path, "open")
            except Exception:
                pass
    except Exception as exc:
        return jsonify({"success": False, "ok": False, "error": str(exc), "message": str(exc)}), 400
    status = 200 if result.get("ok") else 500
    body = dict(result)
    body["success"] = bool(result.get("ok"))
    return jsonify(body), status


def _desktop_panel_authorized():
    from server.app.core_tool.file.desktop_panel_launcher import authorize

    return authorize(request.headers.get("Authorization") or "")


def _desktop_panel_agenda() -> list[dict[str, str]]:
    from server.app.core_tool.core.main_manager.schedule_manager import schedule_manager

    return [
        {
            "id": str(item.get("id") or ""),
            "time": str(item.get("date") or ""),
            "title": str(item.get("affairs") or "日程"),
            "priority": str(item.get("priority") or "normal"),
            "action": str(item.get("action") or "reminder"),
        }
        for item in schedule_manager.list_upcoming(hours=36)
        if isinstance(item, dict)
    ]


@workspace_bp.route("/desktop-panel/launch", methods=["POST"])
async def launch_desktop_panel():
    """Start the shared Tauri panel as a local main-system companion."""
    try:
        from server.app.core_tool.file.desktop_panel_launcher import launch

        result = launch(base_url=request.host_url.rstrip("/"))
        return jsonify({"success": True, **result})
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 400


@workspace_bp.route("/desktop-panel/active-conversation", methods=["POST"])
async def set_desktop_panel_conversation():
    """Report the conversation currently shown in the main-system chat UI."""
    payload = await request.get_json(silent=True) or {}
    from server.app.core_tool.file.desktop_panel_state import set_active_conversation

    conversation_id = set_active_conversation(str(payload.get("conversation_id") or ""))
    return jsonify({"success": True, "conversation_id": conversation_id})


@workspace_bp.route("/desktop-panel/snapshot", methods=["GET"])
async def desktop_panel_snapshot():
    if not _desktop_panel_authorized():
        return jsonify({"success": False, "error": "unauthorized"}), 401
    try:
        agenda = _desktop_panel_agenda()
    except Exception as exc:
        return jsonify({"success": False, "error": f"schedule_unavailable: {exc}"}), 400
    from server.app.core_tool.delegate_agent.agent_threads import conversation_agent_store
    from server.app.core_tool.file.desktop_panel_state import get_active_conversation

    conversation_id = get_active_conversation()
    workspace = ""
    if conversation_id:
        try:
            workspace = str(conversation_agent_store.get_conversation_workspace(conversation_id) or "")
        except Exception:
            workspace = ""
    return jsonify(
        {
            "success": True,
            "master": {
                "success": True,
                "agenda": agenda,
                "workspace": {"conversation_id": conversation_id, "dir": workspace},
            },
            "worker": {},
        }
    )


_DESKTOP_PANEL_FILE_SCOPES = {"all", "temp", "worker_inbox", "source_hub", "weekly_reports", "skills", "library", "notes", "supervisor"}


@workspace_bp.route("/desktop-panel/files", methods=["GET"])
async def desktop_panel_files():
    """Read-only warehouse browser for the local main-system companion panel.

    ``path`` browses any folder inside the Chaco warehouse (the panel turns the
    scope buttons into path shortcuts: library, notes, source_hub, temp,
    supervisor).  It stays read-only: no upload, move, delete or transfer.
    """
    if not _desktop_panel_authorized():
        return jsonify({"success": False, "error": "unauthorized"}), 401
    scope = str(request.args.get("scope") or "all").strip().lower()
    if scope not in _DESKTOP_PANEL_FILE_SCOPES:
        return jsonify({"success": False, "error": "invalid_scope"}), 400

    directory = "."
    requested_path = str(request.args.get("path") or "").strip().replace("\\", "/")
    if requested_path:
        root = _chaco_root()
        candidate = (root / requested_path).resolve()
        try:
            candidate.relative_to(root)
        except ValueError:
            return jsonify({"success": False, "error": "path_outside_warehouse"}), 400
        if not candidate.is_dir():
            return jsonify({"success": False, "error": "directory_not_found"}), 404
        directory = candidate.relative_to(root).as_posix() or "."
        scope = "all"

    try:
        payload = await asyncio.to_thread(
            _list_workspace_files,
            search=str(request.args.get("search") or ""),
            limit=200,
            directory=directory,
            scope=scope,
            worker_id=str(request.args.get("worker_id") or ""),
        )
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400

    # Expose the immediate child folders so the panel can navigate.
    prefix = "" if directory in {"", "."} else directory.rstrip("/") + "/"
    child_dirs = sorted(
        {
            rel[len(prefix):].split("/")[0]
            for rel in (payload.get("directories") or [])
            if isinstance(rel, str)
            and rel.startswith(prefix)
            and rel != directory
            and rel[len(prefix):]
        }
    )
    parent = ""
    if directory not in {"", "."}:
        parent = directory.rsplit("/", 1)[0] if "/" in directory else "."
    return jsonify(
        {
            "success": True,
            "scope": scope,
            "path": "" if directory == "." else directory,
            "parent": parent,
            "directories": child_dirs,
            "selected_dir": payload.get("selected_dir") or directory,
            "files": payload.get("items") or [],
            "total": int(payload.get("total") or 0),
        }
    )


@workspace_bp.route("/desktop-panel/import-paths", methods=["POST"])
async def desktop_panel_import_paths():
    """Copy locally dropped files into the supervisor workspace.

    The companion panel runs on the main system host, so it hands over local
    paths instead of file bodies.  Only the supervisor inbox is writable here:
    there is no import-to-anywhere.
    """
    if not _desktop_panel_authorized():
        return jsonify({"success": False, "error": "unauthorized"}), 401
    payload = await request.get_json(silent=True) or {}
    raw_paths = payload.get("paths")
    if not isinstance(raw_paths, list):
        return jsonify({"success": False, "error": "paths_required"}), 400
    try:
        from server.app.core_tool.core.workspace_layout import ensure_supervisor_workspace

        inbox = ensure_supervisor_workspace() / "materials" / "inbox" / "panel"
        inbox.mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        return jsonify({"success": False, "error": f"inbox_unavailable: {exc}"}), 500

    max_bytes = 256 * 1024 * 1024
    copied: List[Dict[str, Any]] = []
    skipped: List[Dict[str, str]] = []
    for raw in raw_paths[:30]:
        text = str(raw or "").strip()
        if not text:
            continue
        source = Path(text).expanduser()
        try:
            if not source.is_file():
                skipped.append({"path": text, "reason": "not_a_file"})
                continue
            size = source.stat().st_size
            if size > max_bytes:
                skipped.append({"path": text, "reason": "too_large"})
                continue
            dest = inbox / source.name
            if dest.exists():
                dest = inbox / f"{source.stem}-{int(time.time())}{source.suffix}"
            shutil.copy2(source, dest)
            copied.append(
                {
                    "name": dest.name,
                    "path": str(dest),
                    "rel_path": dest.relative_to(_chaco_root()).as_posix(),
                    "size": size,
                }
            )
        except Exception as exc:
            skipped.append({"path": text, "reason": str(exc)[:120]})

    return jsonify(
        {
            "success": True,
            "inbox": str(inbox),
            "browse_path": "supervisor/materials/inbox/panel",
            "copied": copied,
            "skipped": skipped,
        }
    )


@workspace_bp.route("/desktop-panel/files/open", methods=["POST"])
async def desktop_panel_open_file():
    """Open one local warehouse file without granting any write operation."""
    if not _desktop_panel_authorized():
        return jsonify({"success": False, "error": "unauthorized"}), 401
    payload = await request.get_json(silent=True) or {}
    file_path = str(payload.get("path") or "").strip()
    if not file_path:
        return jsonify({"success": False, "error": "missing_path"}), 400
    try:
        abs_path, rel_path = _resolve_path_in_chaco(file_path, must_exist=True)
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    if not abs_path.is_file():
        return jsonify({"success": False, "error": "path_must_be_file"}), 400
    try:
        _open_local_path(abs_path)
        _ensure_workspace_summary_entry(abs_path, rel_path)
        file_summary_manager.record_usage(rel_path, "open")
    except Exception as exc:
        return jsonify({"success": False, "error": f"open_failed: {exc}"}), 500
    return jsonify({"success": True, "opened": rel_path})


def _desktop_panel_workspace() -> Path:
    from server.app.core_tool.delegate_agent.agent_threads import conversation_agent_store
    from server.app.core_tool.file.desktop_panel_state import get_active_conversation

    cid = get_active_conversation()
    if not cid:
        raise ValueError("还没有活动会话")
    workspace = str(conversation_agent_store.get_conversation_workspace(cid) or "").strip()
    if not workspace:
        raise ValueError("当前会话还没有工作区")
    return Path(workspace).expanduser().resolve()


def _panel_workspace_path(workspace: Path, relative: str) -> Path:
    text = str(relative or "").strip().replace("\\", "/").strip("/")
    candidate = (workspace / text).resolve()
    try:
        candidate.relative_to(workspace)
    except ValueError:
        raise ValueError("path must stay inside workspace")
    return candidate


def _promote_exchange_path(path_text: str) -> Dict[str, Any]:
    text = str(path_text or "").strip().replace("\\", "/").strip("/")
    if not text.startswith("temp/exchange/"):
        return {"success": False, "error": "path_outside_exchange", "status": 400}
    root = _chaco_root()
    source = (root / text).resolve()
    try:
        source.relative_to(root)
    except ValueError:
        return {"success": False, "error": "path_outside_warehouse", "status": 400}
    if not source.is_file():
        return {"success": False, "error": "file_not_found", "status": 404}
    meta_path = source.parent / "meta.json"
    meta: Dict[str, Any] = {}
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        meta = {}
    entries = meta.get("files") if isinstance(meta.get("files"), list) else []
    entry = next((item for item in entries if isinstance(item, dict) and str(item.get("name") or "") == source.name), {})
    origin_rel = str(entry.get("origin_path") or "").strip().strip("/")
    if origin_rel:
        origin_abs = (root / origin_rel).resolve()
        try:
            origin_abs.relative_to(root)
        except ValueError:
            origin_abs = None
        if origin_abs is not None and origin_abs.is_file():
            return {
                "success": False,
                "error": "origin_still_in_warehouse",
                "message": "仓库里仍有这个文件，不允许从交换区回存；如确实需要，请先删除仓库原件。",
                "status": 409,
            }
    try:
        final_abs, final_rel = _archive_explicit_workspace_file(source, preferred_root=LIBRARY_ROOT)
        if entries:
            meta["files"] = [item for item in entries if not (isinstance(item, dict) and str(item.get("name") or "") == source.name)]
            try:
                meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            except OSError:
                pass
            try:
                if not any(source.parent.iterdir()):
                    source.parent.rmdir()
            except OSError:
                pass
        return {"success": True, "from": text, "to": final_rel, "name": final_abs.name, "status": 200}
    except ValueError as exc:
        return {"success": False, "error": str(exc), "status": 400}
    except Exception as exc:
        return {"success": False, "error": str(exc), "status": 500}


@workspace_bp.route("/exchange/promote", methods=["POST"])
async def promote_exchange_file_route():
    payload = await request.get_json(silent=True) or {}
    result = _promote_exchange_path(str(payload.get("path") or ""))
    status = int(result.pop("status", 200))
    return jsonify(result), status


@workspace_bp.route("/desktop-panel/exchange/promote", methods=["POST"])
async def desktop_panel_promote_exchange():
    if not _desktop_panel_authorized():
        return jsonify({"success": False, "error": "unauthorized"}), 401
    payload = await request.get_json(silent=True) or {}
    result = _promote_exchange_path(str(payload.get("path") or ""))
    status = int(result.pop("status", 200))
    return jsonify(result), status


@workspace_bp.route("/desktop-panel/workspace/files", methods=["GET"])
async def desktop_panel_workspace_files():
    if not _desktop_panel_authorized():
        return jsonify({"success": False, "error": "unauthorized"}), 401
    try:
        workspace = _desktop_panel_workspace()
    except ValueError as exc:
        return jsonify({"success": False, "workspace": "", "files": [], "directories": [], "message": str(exc)}), 200
    relative = str(request.args.get("path") or "").strip()
    try:
        directory = _panel_workspace_path(workspace, relative)
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    if not directory.is_dir():
        return jsonify({"success": False, "error": "directory_not_found"}), 404
    directories: List[str] = []
    files: List[Dict[str, Any]] = []
    try:
        for entry in os.scandir(directory):
            if entry.name.startswith("."):
                continue
            if entry.is_dir():
                directories.append(entry.name)
                continue
            if not entry.is_file():
                continue
            stat = entry.stat()
            files.append(
                {
                    "name": entry.name,
                    "path": (Path(relative) / entry.name).as_posix() if relative else entry.name,
                    "size": int(stat.st_size),
                    "modified_at": datetime.fromtimestamp(stat.st_mtime).astimezone().isoformat(timespec="seconds"),
                }
            )
    except OSError as exc:
        return jsonify({"success": False, "error": str(exc)}), 500
    rel_dir = directory.relative_to(workspace).as_posix()
    parent = ""
    if rel_dir not in {"", "."}:
        parent = Path(rel_dir).parent.as_posix()
        if parent == ".":
            parent = ""
    return jsonify(
        {
            "success": True,
            "workspace": str(workspace),
            "path": "" if rel_dir == "." else rel_dir,
            "parent": parent,
            "directories": sorted(directories),
            "files": sorted(files, key=lambda item: item["name"].lower()),
        }
    )


@workspace_bp.route("/desktop-panel/files/delete", methods=["POST"])
async def desktop_panel_delete_files():
    if not _desktop_panel_authorized():
        return jsonify({"success": False, "error": "unauthorized"}), 401
    payload = await request.get_json(silent=True) or {}
    paths = payload.get("paths") if isinstance(payload.get("paths"), list) else [payload.get("path")]
    deleted: List[str] = []
    failed: List[Dict[str, str]] = []
    for raw in paths:
        text = str(raw or "").strip()
        if not text:
            continue
        try:
            abs_path, rel_path = _resolve_path_in_chaco(text, must_exist=True)
            if not abs_path.is_file():
                raise ValueError("path_must_be_file")
            move_to_trash(rel_path)
            deleted.append(rel_path)
        except Exception as exc:
            failed.append({"path": text, "error": str(exc)})
    return jsonify({"success": bool(deleted), "deleted": deleted, "failed": failed}), (200 if deleted else 400)


@workspace_bp.route("/desktop-panel/files/copy", methods=["POST"])
async def desktop_panel_copy_file():
    if not _desktop_panel_authorized():
        return jsonify({"success": False, "error": "unauthorized"}), 401
    payload = await request.get_json(silent=True) or {}
    source_text = str(payload.get("path") or "").strip()
    target = str(payload.get("target") or "").strip().lower()
    if target not in {"exchange", "workspace"}:
        return jsonify({"success": False, "error": "invalid_target"}), 400
    try:
        source, rel_path = _resolve_path_in_chaco(source_text, must_exist=True)
        if not source.is_file():
            raise ValueError("path_must_be_file")
        if target == "exchange":
            from server.app.core_tool.file.exchange_zone import store_exchange_files

            result = store_exchange_files([source], source="desktop_panel", note="panel copy")
            return jsonify(result), (200 if result.get("success") else 400)
        workspace = _desktop_panel_workspace()
        workspace.mkdir(parents=True, exist_ok=True)
        destination = workspace / source.name
        if destination.exists():
            stem, suffix = destination.stem, destination.suffix
            for index in range(1, 1000):
                candidate = workspace / f"{stem}_{index}{suffix}"
                if not candidate.exists():
                    destination = candidate
                    break
        shutil.copy2(source, destination)
        return jsonify(
            {
                "success": True,
                "source": rel_path,
                "target": "workspace",
                "path": destination.name,
                "workspace": str(workspace),
            }
        )
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500


@workspace_bp.route("/desktop-panel/workspace/files/delete", methods=["POST"])
async def desktop_panel_delete_workspace_files():
    if not _desktop_panel_authorized():
        return jsonify({"success": False, "error": "unauthorized"}), 401
    payload = await request.get_json(silent=True) or {}
    paths = payload.get("paths") if isinstance(payload.get("paths"), list) else [payload.get("path")]
    try:
        workspace = _desktop_panel_workspace()
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    trash_root = workspace / ".chaco-trash"
    deleted: List[str] = []
    failed: List[Dict[str, str]] = []
    for raw in paths:
        text = str(raw or "").strip()
        if not text:
            continue
        try:
            target = _panel_workspace_path(workspace, text)
            if not target.is_file():
                raise ValueError("path_must_be_file")
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            trash_dir = trash_root / stamp
            trash_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(str(target), str(trash_dir / target.name))
            deleted.append(text)
        except Exception as exc:
            failed.append({"path": text, "error": str(exc)})
    return jsonify({"success": bool(deleted), "deleted": deleted, "failed": failed}), (200 if deleted else 400)


@workspace_bp.route("/desktop-panel/workspace/files/open", methods=["POST"])
async def desktop_panel_open_workspace_file():
    if not _desktop_panel_authorized():
        return jsonify({"success": False, "error": "unauthorized"}), 401
    payload = await request.get_json(silent=True) or {}
    try:
        workspace = _desktop_panel_workspace()
        target = _panel_workspace_path(workspace, str(payload.get("path") or ""))
        if not target.is_file():
            raise ValueError("path_must_be_file")
        _open_local_path(target)
        return jsonify({"success": True, "opened": target.name})
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500


@workspace_bp.route("/desktop-panel/floatmd/open", methods=["POST"])
async def desktop_panel_open_floatmd():
    if not _desktop_panel_authorized():
        return jsonify({"success": False, "error": "unauthorized"}), 401
    payload = await request.get_json(silent=True) or {}
    open_path = str(payload.get("path") or payload.get("open_path") or "").strip()
    try:
        from server.app.core_tool.file.floatmd_launcher import launch_floatmd

        result = launch_floatmd(open_path=open_path)
        if open_path:
            try:
                abs_path, rel_path = _resolve_path_in_chaco(open_path, must_exist=True)
                _ensure_workspace_summary_entry(abs_path, rel_path)
                file_summary_manager.record_usage(rel_path, "open")
            except Exception:
                pass
        return jsonify({"success": bool(result.get("ok")), **result}), (200 if result.get("ok") else 400)
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 400


async def _desktop_panel_capture_bytes() -> bytes:
    files = await request.files
    upload = files.get("image")
    if upload is None:
        raise ValueError("image is required")
    payload = upload.read()
    return await payload if hasattr(payload, "__await__") else payload


@workspace_bp.route("/desktop-panel/capture/ask", methods=["POST"])
async def desktop_panel_capture_ask():
    if not _desktop_panel_authorized():
        return jsonify({"success": False, "error": "unauthorized"}), 401
    try:
        content = await _desktop_panel_capture_bytes()
        prompt = str((await request.form).get("prompt") or "")
        from server.app.core_tool.services.desktop_capture import ask_capture

        answer = await asyncio.to_thread(ask_capture, content, prompt)
        return jsonify({"success": True, "answer": answer})
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    except Exception:
        return jsonify({"success": False, "error": "截图问图执行失败"}), 500


@workspace_bp.route("/desktop-panel/capture/translate", methods=["POST"])
async def desktop_panel_capture_translate():
    if not _desktop_panel_authorized():
        return jsonify({"success": False, "error": "unauthorized"}), 401
    try:
        content = await _desktop_panel_capture_bytes()
        from server.app.core_tool.services.desktop_capture import translate_capture

        target_language = str((await request.form).get("target_language") or "简体中文")
        result = await asyncio.to_thread(translate_capture, content, target_language=target_language)
        return jsonify({"success": True, **result})
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    except Exception:
        return jsonify({"success": False, "error": "截图翻译执行失败"}), 500


@workspace_bp.route("/skills/catalog", methods=["GET"])
async def list_workspace_skill_catalog():
    """List warehouse skill packages (source_hub/skills) for chat multi-select import."""
    target_context = str(request.args.get("target_context") or "temp").strip()
    agent_id = str(request.args.get("agent_id") or "").strip()
    conversation_id = str(request.args.get("conversation_id") or request.args.get("session_id") or "").strip()
    try:
        from server.app.core_tool.file.workspace_skills import (
            list_warehouse_skill_packages,
            resolve_import_work_dir,
        )

        if conversation_id:
            from server.app.core_tool.file.conversation_skills import conversation_skills_root

            work_dir = conversation_skills_root(conversation_id).parent
        else:
            work_dir = resolve_import_work_dir(
                target_context=target_context,
                agent_id=agent_id,
                conversation_id=conversation_id,
            )
        items = list_warehouse_skill_packages(work_dir=work_dir)
        return jsonify(
            {
                "success": True,
                "work_dir": str(work_dir),
                "items": items,
                "count": len(items),
            }
        )
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc), "message": str(exc)}), 400


@workspace_bp.route("/skills/conversation/<conversation_id>", methods=["GET"])
async def list_conversation_skills_route(conversation_id: str):
    """List skills imported into one conversation's .chaco/skills folder."""
    try:
        from server.app.core_tool.file.conversation_skills import (
            conversation_skills_root,
            list_conversation_skills,
        )

        items = list_conversation_skills(conversation_id)
        return jsonify(
            {
                "success": True,
                "conversation_id": conversation_id,
                "root": str(conversation_skills_root(conversation_id)),
                "items": items,
            }
        )
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc), "message": str(exc)}), 400


@workspace_bp.route("/skills/import", methods=["POST"])
async def import_skill_to_workspace():
    """Copy warehouse skill package(s) into a work-dir skills/ folder (no skill_id binding)."""
    payload = await request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return jsonify({"success": False, "error": "payload must be object"}), 400
    source_path = str(payload.get("source_path") or payload.get("path") or "").strip()
    raw_paths = payload.get("source_paths") or payload.get("paths") or []
    source_paths: List[str] = []
    if isinstance(raw_paths, (list, tuple)):
        source_paths = [str(x or "").strip() for x in raw_paths if str(x or "").strip()]
    if source_path:
        source_paths = [source_path, *[p for p in source_paths if p != source_path]]
    target_context = str(payload.get("target_context") or "temp").strip()
    agent_id = str(payload.get("agent_id") or "").strip()
    conversation_id = str(payload.get("conversation_id") or payload.get("session_id") or "").strip()
    dest_name = str(payload.get("dest_name") or "").strip()
    if not source_paths:
        return jsonify({"success": False, "error": "source_path or source_paths required"}), 400
    if conversation_id and target_context in {"conversation", "intact", "temp", "session"}:
        try:
            from server.app.core_tool.file.conversation_skills import import_conversation_skills

            result = import_conversation_skills(conversation_id, source_paths)
            return jsonify({"success": True, **result})
        except Exception as exc:
            return jsonify({"success": False, "error": str(exc), "message": str(exc)}), 400
    try:
        from server.app.core_tool.file.workspace_skills import (
            import_skill_to_work_dir,
            import_skills_to_work_dir,
            resolve_import_work_dir,
        )

        work_dir = resolve_import_work_dir(
            target_context=target_context,
            agent_id=agent_id,
            conversation_id=conversation_id,
        )
        if len(source_paths) == 1 and dest_name:
            result = import_skill_to_work_dir(
                source_path=source_paths[0],
                work_dir=work_dir,
                dest_name=dest_name,
            )
            result["imported"] = [dict(result)]
            result["errors"] = []
            result["count"] = 1
        else:
            result = import_skills_to_work_dir(source_paths=source_paths, work_dir=work_dir)
            if result.get("imported"):
                first = result["imported"][0]
                result.update(
                    {
                        "name": first.get("name"),
                        "dest_path": first.get("dest_path"),
                        "skill_md": first.get("skill_md"),
                        "source_path": first.get("source_path"),
                        "work_dir": first.get("work_dir") or str(work_dir),
                    }
                )
        result["success"] = bool(result.get("ok", True)) and not result.get("errors")
        result["ok"] = result["success"]
        result["target_context"] = target_context
        status = 200 if result["success"] or result.get("count") else 400
        return jsonify(result), status
    except Exception as exc:
        return jsonify({"success": False, "ok": False, "error": str(exc), "message": str(exc)}), 400


@workspace_bp.route("/skills/imported", methods=["GET"])
async def list_imported_workspace_skills():
    """List SKILL.md files under a resolved work-dir skills/ folder."""
    target_context = str(request.args.get("target_context") or "temp").strip()
    agent_id = str(request.args.get("agent_id") or "").strip()
    conversation_id = str(request.args.get("conversation_id") or request.args.get("session_id") or "").strip()
    try:
        from server.app.core_tool.file.workspace_skills import (
            build_imported_skills_prompt_block,
            list_skill_md_paths,
            load_imported_manifest,
            resolve_import_work_dir,
        )

        work_dir = resolve_import_work_dir(
            target_context=target_context,
            agent_id=agent_id,
            conversation_id=conversation_id,
        )
        items = list_skill_md_paths(work_dir)
        return jsonify(
            {
                "success": True,
                "work_dir": str(work_dir),
                "items": items,
                "manifest": load_imported_manifest(work_dir),
                "prompt_block": build_imported_skills_prompt_block(work_dir),
            }
        )
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
