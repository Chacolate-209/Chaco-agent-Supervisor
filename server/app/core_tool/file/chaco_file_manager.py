from __future__ import annotations

import os
import threading
import hashlib
import logging
import re
import shutil
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from server.app.core_tool.file.chaco_paths import get_chaco_root
from server.app.core_tool.file.file_agent.tools.directory_utils import list_files
from server.app.core_tool.file.file_summary_manager import file_summary_manager
from server.app.core_tool.file.file_agent.tools.organizer import FileOrganizer
from server.app.core_tool.file.file_agent.tools.path_utils import normalize_path
from server.app.core_tool.file.file_agent.tools.file_text_reader import read_file_text
from server.app.core_tool.file.file_semantic_classifier import (
    SEMANTIC_CATEGORIES,
    classify_file_semantics,
)
from server.app.core_tool.file.library_layout import (
    LEGACY_TEMP_ROOT,
    LIBRARY_ROOT,
    NOTES_ROOT,
    SOURCE_HUB_ROOT,
    WEEKLY_REPORTS_ROOT,
    TEMP_ROOT,
    UNMANAGED_SUMMARY_PREFIXES,
    infer_warehouse_summary_metadata,
    is_library_searchable_path,
)

logger = logging.getLogger(__name__)

_UNMANAGED_SUMMARY_PREFIXES = UNMANAGED_SUMMARY_PREFIXES
_UNMANAGED_SUMMARY_PATHS = {
    "code/notes.json",
}
_STORAGE_TIMESTAMP_FORMAT = "%Y%m%d-%H%M%S"
_STORAGE_TIMESTAMP_SUFFIX_RE = re.compile(
    r"(?:^|[_\-\s])"
    r"(?:19|20)\d{2}(?:[-_]?(?:0[1-9]|1[0-2]))(?:[-_]?(?:0[1-9]|[12]\d|3[01]))"
    r"(?:[T _-]?(?:[01]\d|2[0-3])(?:[:_-]?[0-5]\d){2})"
    r"(?:_\d+)?$"
)
_DEFAULT_UPLOAD_MAX_BYTES = 1 * 1024 * 1024 * 1024  # 1 GiB
_BLOCKED_UPLOAD_SUFFIXES = {
    ".ade",
    ".adp",
    ".apk",
    ".app",
    ".com",
    ".cpl",
    ".dll",
    ".dmg",
    ".exe",
    ".hta",
    ".ins",
    ".isp",
    ".lib",
    ".lnk",
    ".mde",
    ".msc",
    ".msi",
    ".msp",
    ".mst",
    ".pif",
    ".reg",
    ".scr",
    ".sct",
    ".sys",
}


class ChacoFileManager:
    """
    Chaco 文件管理器（文件夹级别管理器）。

    职责：
    - 文件夹结构管理（Chaco 根目录 / temp 临时区 / agent 等）
    - 文件生命周期管理（上传、公开、整理）
    - 文件摘要索引维护（file_summary_manager + file_vector_store）
    - 统计信息（get_chaco_stats / get_file_summary_stats）
    注意：不直接处理“文件内容读写/解析”；主管通过 Toolkit 的受控文件工具完成这些操作。
    """
    def __init__(self) -> None:
        self.chaco_folder = get_chaco_root()
        # Canonical staging zone. Attribute name kept for back-compat.
        self.current_work_dir = self.chaco_folder / TEMP_ROOT
        self.temp_dir = self.current_work_dir
        self.agent_dir = self.chaco_folder / "agent"
        self.library_dir = self.chaco_folder / LIBRARY_ROOT
        self.notes_dir = self.chaco_folder / NOTES_ROOT
        self.source_hub_dir = self.chaco_folder / SOURCE_HUB_ROOT
        self.weekly_reports_dir = self.chaco_folder / WEEKLY_REPORTS_ROOT

        self.public_file_path: Optional[str] = None
        self.public_file_set_time: Optional[datetime] = None
        self.public_file_timeout_minutes: int = 5

        self.file_organizer = FileOrganizer(self.chaco_folder)
        self.current_found_file: Optional[str] = None
        self.current_found_files: List[str] = []
        self._index_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="file-summary-index")
        self._pending_index_jobs: set[tuple[str, str]] = set()
        self._pending_index_lock = threading.Lock()
        self._summary_refresh_executor = ThreadPoolExecutor(
            max_workers=1,
            thread_name_prefix="file-summary-refresh",
        )
        self._pending_summary_refresh_jobs: set[tuple[str, bool]] = set()
        self._pending_summary_refresh_lock = threading.Lock()
        self._ensure_dirs()

    def _migrate_legacy_current_work(self) -> None:
        """One-shot: rename data/chaco/current_work → temp when needed."""
        legacy = self.chaco_folder / LEGACY_TEMP_ROOT
        target = self.current_work_dir
        try:
            if not legacy.exists() or not legacy.is_dir():
                return
            if legacy.resolve() == target.resolve():
                return
            if not target.exists():
                legacy.rename(target)
                logger.info("migrated warehouse staging %s → %s", LEGACY_TEMP_ROOT, TEMP_ROOT)
                return
            # Both exist: move children that do not collide, leave leftovers.
            for child in list(legacy.iterdir()):
                dest = target / child.name
                if dest.exists():
                    continue
                try:
                    child.rename(dest)
                except Exception as exc:
                    logger.warning("migrate staging child failed %s: %s", child, exc)
        except Exception as exc:
            logger.warning("migrate legacy current_work failed: %s", exc)

    def _ensure_dirs(self) -> None:
        self.chaco_folder.mkdir(parents=True, exist_ok=True)
        self._migrate_legacy_current_work()
        self.current_work_dir.mkdir(parents=True, exist_ok=True)
        self.agent_dir.mkdir(parents=True, exist_ok=True)
        self.library_dir.mkdir(parents=True, exist_ok=True)
        self.notes_dir.mkdir(parents=True, exist_ok=True)
        self.source_hub_dir.mkdir(parents=True, exist_ok=True)
        self.weekly_reports_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _normalize_rel_path(path_text: str) -> str:
        return str(path_text or "").strip().replace("\\", "/").lstrip("./")

    @staticmethod
    def _sanitize_storage_file_name(file_name: str) -> str:
        sanitized = Path(str(file_name or "")).name.strip()
        return sanitized or "untitled"

    @classmethod
    def _has_storage_timestamp_suffix(cls, file_name: str) -> bool:
        stem = Path(cls._sanitize_storage_file_name(file_name)).stem.strip()
        return bool(stem and _STORAGE_TIMESTAMP_SUFFIX_RE.search(stem))

    def ensure_storage_timestamped_name(
        self,
        file_name: str,
        *,
        when: Optional[datetime] = None,
    ) -> str:
        sanitized = self._sanitize_storage_file_name(file_name)
        if self._has_storage_timestamp_suffix(sanitized):
            return sanitized
        base = Path(sanitized)
        timestamp = (when or datetime.now()).strftime(_STORAGE_TIMESTAMP_FORMAT)
        return f"{base.stem}_{timestamp}{base.suffix}"

    @staticmethod
    def _upload_max_bytes() -> int:
        raw = str(os.getenv("CHACO_UPLOAD_MAX_BYTES", str(_DEFAULT_UPLOAD_MAX_BYTES)) or "").strip()
        try:
            value = int(raw)
        except Exception:
            return _DEFAULT_UPLOAD_MAX_BYTES
        return max(1, value)

    @classmethod
    def _validate_upload_payload(cls, file_data: bytes, filename: str) -> Optional[Dict[str, Any]]:
        safe_name = cls._sanitize_storage_file_name(filename)
        if not safe_name or safe_name in {".", ".."}:
            return {"success": False, "error": "invalid_filename", "message": "文件名无效"}

        suffix = Path(safe_name).suffix.lower()
        if suffix in _BLOCKED_UPLOAD_SUFFIXES:
            return {
                "success": False,
                "error": "blocked_file_type",
                "message": f"不支持上传该文件类型: {suffix or 'unknown'}",
            }

        size = len(file_data or b"")
        if size <= 0:
            return {"success": False, "error": "empty_file", "message": "不能上传空文件"}

        max_bytes = cls._upload_max_bytes()
        if size > max_bytes:
            return {
                "success": False,
                "error": "file_too_large",
                "message": f"文件过大，当前限制为 {max_bytes // (1024 * 1024)} MB",
            }

        return None

    def _should_manage_summary_path(self, rel_path: str) -> bool:
        normalized = self._normalize_rel_path(rel_path)
        if not normalized:
            return False
        if normalized in _UNMANAGED_SUMMARY_PATHS:
            return False
        return not any(normalized.startswith(prefix) for prefix in _UNMANAGED_SUMMARY_PREFIXES)

    def _is_archived_library_path(self, rel_path: str) -> bool:
        return is_library_searchable_path(self._normalize_rel_path(rel_path))

    @staticmethod
    def _parse_optional_int(value: Any) -> Optional[int]:
        try:
            text = str(value or "").strip()
            if not text:
                return None
            return int(text)
        except Exception:
            return None

    @staticmethod
    def _get_file_snapshot(abs_path: Path) -> Tuple[int, int]:
        stat = abs_path.stat()
        mtime_ns = getattr(stat, "st_mtime_ns", int(stat.st_mtime * 1_000_000_000))
        return int(mtime_ns), int(stat.st_size)

    def _summary_target_still_current(
        self,
        file_path: str,
        *,
        expected_mtime_ns: Optional[int] = None,
        expected_size: Optional[int] = None,
    ) -> bool:
        try:
            abs_path, rel_path = self.normalize_path(file_path)
        except Exception:
            return False
        rel_path = self._normalize_rel_path(rel_path)
        if not rel_path or not self._should_manage_summary_path(rel_path):
            return False
        if not abs_path.exists() or not abs_path.is_file():
            return False
        if expected_mtime_ns is None and expected_size is None:
            return True
        try:
            current_mtime_ns, current_size = self._get_file_snapshot(abs_path)
        except Exception:
            return False
        if expected_mtime_ns is not None and int(expected_mtime_ns) != current_mtime_ns:
            return False
        if expected_size is not None and int(expected_size) != current_size:
            return False
        return True

    @staticmethod
    def _default_summary_metadata(
        *,
        library_domain: str = "general",
        source_module: str = "chaco-file-manager",
        content_kind: str = "",
        tags: Optional[List[str]] = None,
        **extra: Any,
    ) -> Dict[str, Any]:
        metadata: Dict[str, Any] = {
            "library_domain": str(library_domain or "general").strip() or "general",
            "source_module": str(source_module or "chaco-file-manager").strip() or "chaco-file-manager",
            "content_kind": str(content_kind or "").strip(),
            "tags": list(tags or []),
        }
        for key, value in extra.items():
            if value in (None, ""):
                continue
            metadata[key] = value
        return metadata

    @staticmethod
    def _build_vector_signature(file_name: str, file_type: str, summary: str) -> str:
        payload = f"{file_name}\n{file_type}\n{summary}".encode("utf-8")
        return hashlib.md5(payload).hexdigest()

    @staticmethod
    def _sha256_file(path: Path) -> str:
        digest = hashlib.sha256()
        with Path(path).open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    @staticmethod
    def _update_summary_runtime_metadata(file_path: str, **metadata: Any) -> None:
        try:
            file_summary_manager.update_summary_metadata(file_path, **metadata)
        except Exception:
            return

    @staticmethod
    def _clear_file_search_cache() -> None:
        try:
            from server.app.core_tool.file.file_agent.tools.file_tools import clear_search_doc_cache

            clear_search_doc_cache()
        except Exception:
            return

    @staticmethod
    def _delete_vector_summary_if_possible(file_path: str) -> None:
        if not str(file_path or "").strip():
            return
        try:
            from server.app.core_tool.core.main_manager.vector_store import file_vector_store

            file_vector_store.delete_file_summary(str(file_path))
        except Exception:
            return

    @staticmethod
    def _enqueue_summary_refresh(file_path: str, *, force_refresh: bool = False) -> bool:
        try:
            from server.app.core_tool.core.main_manager.vector_task_runner import vector_task_runner

            result = vector_task_runner.submit_file_summary_refresh(
                str(file_path or "").strip(),
                force_refresh=bool(force_refresh),
            )
            return bool(result.get("accepted"))
        except Exception:
            return False

    def _schedule_summary_refresh_local(self, file_path: str, *, force_refresh: bool = False) -> bool:
        normalized_path = self._normalize_rel_path(file_path)
        if not normalized_path:
            return False

        job_key = (normalized_path, bool(force_refresh))
        with self._pending_summary_refresh_lock:
            if job_key in self._pending_summary_refresh_jobs:
                return True
            self._pending_summary_refresh_jobs.add(job_key)

        def _run() -> None:
            try:
                if not self._summary_target_still_current(normalized_path):
                    return
                self._ensure_file_summary_record(
                    normalized_path,
                    force_refresh=bool(force_refresh),
                )
            except Exception as exc:
                logger.error("Local file summary refresh failed for %s: %s", normalized_path, exc)
            finally:
                with self._pending_summary_refresh_lock:
                    self._pending_summary_refresh_jobs.discard(job_key)

        try:
            self._summary_refresh_executor.submit(_run)
            return True
        except Exception as exc:
            with self._pending_summary_refresh_lock:
                self._pending_summary_refresh_jobs.discard(job_key)
            logger.error("Submit local file summary refresh failed for %s: %s", normalized_path, exc)
            return False

    def _dispatch_summary_refresh(self, file_path: str, *, force_refresh: bool = False) -> bool:
        normalized_path = self._normalize_rel_path(file_path)
        if not normalized_path or not self._should_manage_summary_path(normalized_path):
            return False

        if self._enqueue_summary_refresh(normalized_path, force_refresh=force_refresh):
            return True

        if self._schedule_summary_refresh_local(normalized_path, force_refresh=force_refresh):
            logger.warning(
                "Vector task queue unavailable, fallback to local summary refresh for %s",
                normalized_path,
            )
            return True

        logger.warning("Failed to schedule file summary refresh for %s", normalized_path)
        return False

    def _is_vector_index_current(
        self,
        *,
        file_path: str,
        file_name: str,
        file_type: str,
        summary: str,
        summary_data: Optional[Dict[str, Any]] = None,
    ) -> bool:
        normalized_path = self._normalize_rel_path(file_path)
        if not normalized_path:
            return False

        summary_text = str(summary or "").strip()
        if not summary_text:
            return False

        metadata = dict(summary_data or file_summary_manager.get_summary(normalized_path) or {})
        expected_signature = self._build_vector_signature(file_name, file_type, summary_text[:1800])
        indexed_signature = str(metadata.get("vector_signature") or "").strip()
        indexed_at = str(metadata.get("vector_indexed_at") or "").strip()
        indexed_path = self._normalize_rel_path(
            str(metadata.get("vector_indexed_path") or metadata.get("file_path") or "")
        )
        return bool(indexed_at and indexed_signature == expected_signature and indexed_path == normalized_path)

    def _schedule_summary_index(
        self,
        *,
        file_path: str,
        file_name: str,
        file_type: str,
        summary: str,
    ) -> bool:
        normalized_path = self._normalize_rel_path(file_path)
        summary_text = str(summary or "").strip()
        if not normalized_path or not summary_text:
            return False
        if str(os.environ.get("CHACO_FILE_SUMMARY_SKIP_VECTOR") or "").strip().lower() in {
            "1", "true", "yes", "on",
        }:
            self._update_summary_runtime_metadata(
                normalized_path,
                vector_status="pending",
                vector_error=None,
            )
            return False

        summary_data = file_summary_manager.get_summary(normalized_path) or {}
        signature = self._build_vector_signature(file_name, file_type, summary_text[:1800])
        if self._is_vector_index_current(
            file_path=normalized_path,
            file_name=file_name,
            file_type=file_type,
            summary=summary_text,
            summary_data=summary_data,
        ):
            return True

        job_key = (normalized_path, signature)
        with self._pending_index_lock:
            if job_key in self._pending_index_jobs:
                return True
            self._pending_index_jobs.add(job_key)
        self._update_summary_runtime_metadata(
            normalized_path,
            vector_status="indexing",
            vector_error=None,
        )

        def _run() -> None:
            try:
                if not self._summary_target_still_current(normalized_path):
                    return
                self._index_summary_now(
                    file_path=normalized_path,
                    file_name=file_name,
                    file_type=file_type,
                    summary=summary_text,
                )
            finally:
                with self._pending_index_lock:
                    self._pending_index_jobs.discard(job_key)

        try:
            self._index_executor.submit(_run)
            return True
        except Exception as exc:
            with self._pending_index_lock:
                self._pending_index_jobs.discard(job_key)
            logger.error("Submit file summary indexing job failed: %s", exc)
            self._update_summary_runtime_metadata(
                normalized_path,
                vector_status="failed",
                vector_error=str(exc)[:500],
            )
            return False

    def _index_summary_now(
        self,
        *,
        file_path: str,
        file_name: str,
        file_type: str,
        summary: str,
    ) -> bool:
        normalized_path = self._normalize_rel_path(file_path)
        summary_text = str(summary or "").strip()
        if not normalized_path or not summary_text:
            return False
        if not self._summary_target_still_current(normalized_path):
            return False

        summary_data = file_summary_manager.get_summary(normalized_path) or {}
        vector_signature = self._build_vector_signature(file_name, file_type, summary_text[:1800])
        if self._is_vector_index_current(
            file_path=normalized_path,
            file_name=file_name,
            file_type=file_type,
            summary=summary_text,
            summary_data=summary_data,
        ):
            return True

        try:
            from server.app.core_tool.core.main_manager.vector_store import file_vector_store
        except Exception as exc:
            logger.info("Skip file summary indexing because vector store is unavailable: %s", exc)
            self._update_summary_runtime_metadata(
                normalized_path,
                vector_status="failed",
                vector_error=f"vector store unavailable: {exc}"[:500],
            )
            return False

        try:
            if not self._summary_target_still_current(normalized_path):
                return False
            file_vector_store.add_file_summary(
                file_path=normalized_path,
                file_name=file_name,
                file_type=file_type,
                summary=summary_text[:1800],
            )
            if not self._summary_target_still_current(normalized_path):
                self._delete_vector_summary_if_possible(normalized_path)
                return False
            self._update_summary_runtime_metadata(
                normalized_path,
                vector_signature=vector_signature,
                vector_indexed_at=datetime.now().isoformat(),
                vector_indexed_path=normalized_path,
                vector_status="indexed",
                vector_error=None,
            )
            return True
        except Exception as exc:
            logger.error("Index file summary failed: %s", exc)
            self._update_summary_runtime_metadata(
                normalized_path,
                vector_status="failed",
                vector_error=str(exc)[:500],
            )
            return False

    # ========== 基础工具（路径/元数据）==========
    def normalize_path(self, path: str) -> Tuple[Path, str]:
        return normalize_path(path, self.chaco_folder)

    def file_exists(self, file_path: str) -> bool:
        try:
            abs_path, _ = self.normalize_path(file_path)
            return abs_path.exists()
        except Exception:
            return False

    def list_files(self, directory: str = ".", use_gitignore: bool = False) -> List[str]:
        return list_files(directory, project_dir=self.chaco_folder, use_gitignore=use_gitignore)

    def get_file_info(self, file_path: str) -> Dict[str, Any]:
        try:
            abs_path, rel_path = self.normalize_path(file_path)
            if not abs_path.exists():
                return {"exists": False, "path": rel_path}
            stat = abs_path.stat()
            info: Dict[str, Any] = {
                "exists": True,
                "path": rel_path,
                "absolute_path": str(abs_path),
                "size": stat.st_size,
                "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(),
                "created": datetime.fromtimestamp(stat.st_ctime).isoformat(),
                "is_file": abs_path.is_file(),
                "is_directory": abs_path.is_dir(),
            }
            if info["is_file"]:
                info["category"] = self.file_organizer.get_file_category(rel_path)
            return info
        except Exception as exc:
            logger.error(f"获取文件信息失败: {exc}")
            return {"exists": False, "error": str(exc)}

    # ========== 文件夹管理 ==========
    def organize_files_by_type(
        self,
        source_dir: str = ".",
        create_subfolders: bool = True,
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        """
        按文件类型整理文件，并在非 dry_run 时触发摘要生成。
        """
        try:
            result = self.file_organizer.organize_files_by_type(
                source_dir=source_dir,
                create_subfolders=create_subfolders,
                dry_run=dry_run,
            )

            total_files = sum(len(files) for files in result.values())
            categories_count = len(result)

            if not dry_run and total_files > 0:
                moved_files: List[str] = []
                for files in result.values():
                    moved_files.extend(files)
                if moved_files:
                    file_summary_manager.update_file_locations(moved_files)
                    self._clear_file_search_cache()
                self.generate_file_summaries_for_new_files(moved_files)

            return {
                "success": True,
                "message": f"文件整理{'预览' if dry_run else '完成'}: {total_files} 个文件，{categories_count} 个分类",
                "total_files": total_files,
                "categories_count": categories_count,
                "categorized_files": result,
                "dry_run": dry_run,
            }
        except Exception as exc:
            logger.error(f"文件整理失败: {exc}")
            return {"success": False, "error": str(exc), "message": "文件整理失败"}

    def _unique_target_path(
        self,
        target_dir: Path,
        file_name: str,
        *,
        ensure_timestamp: bool = False,
    ) -> Path:
        """Pick a non-colliding target path inside target_dir."""
        target_dir.mkdir(parents=True, exist_ok=True)
        base = self._sanitize_storage_file_name(file_name)
        if ensure_timestamp:
            base = self.ensure_storage_timestamped_name(base)
        target = target_dir / base
        if not target.exists():
            return target
        stem = target.stem
        suffix = target.suffix
        counter = 1
        while True:
            candidate = target_dir / f"{stem}_{counter}{suffix}"
            if not candidate.exists():
                return candidate
            counter += 1

    def build_storage_target_path(
        self,
        target_dir: Path,
        file_name: str,
        *,
        ensure_timestamp: bool = False,
    ) -> Path:
        return self._unique_target_path(
            target_dir,
            file_name,
            ensure_timestamp=ensure_timestamp,
        )

    def _read_text_preview(self, abs_path: Path, *, max_bytes: int = 8192, max_chars: int = 800) -> str:
        """
        Best-effort preview using three-section sampling (head / middle / tail).
        Reads up to 3× max_chars so the sample covers the whole file,
        then condenses to ≈max_chars when the file is long enough.
        """
        try:
            text, source = read_file_text(
                abs_path,
                max_chars=max(0, max_chars * 3),
                max_bytes=max(0, int(max_bytes)),
            )
            if not source.startswith("file:"):
                return ""
            text = text.strip()
            if not text or len(text) <= max_chars:
                return text
            seg = max_chars // 3
            head = text[:seg].rstrip()
            mid_start = (len(text) - seg) // 2
            mid = text[mid_start:mid_start + seg].strip()
            tail = text[len(text) - seg:].lstrip()
            return f"{head}\n[…]\n{mid}\n[…]\n{tail}"
        except Exception:
            return ""

    def _build_retrieval_summary_text(self, category: str, file_name: str, preview_text: str) -> tuple[str, str]:
        """
        Generate retrieval-oriented summary text via prompt (LLM-first),
        with deterministic fallback to keep indexing robust.
        """
        preview = (preview_text or "").replace("\r\n", "\n").strip()
        if len(preview) > 1200:
            preview = preview[:1200]

        summary_prompt = f"""请基于给定文件信息生成“用于语义检索”的总结文本。

文件名: {file_name}
文件类型: {category}
文件片段:
{preview or "（无可提取文本）"}

要求：
1) 输出必须是纯文本，不要 JSON，不要 markdown 代码块。
2) 必须包含以下6行字段（字段名保持完全一致）：
文本摘要总结: ...
可能用途(推测): ...
关键词/别名: ...
适用场景: ...
内容分类: ...
主题标签: ...
3) 内容简洁具体，避免空话；关键词尽量覆盖同义表达。
4) “内容分类”只能从以下分类中选择一个：
{', '.join(item['label'] for item in SEMANTIC_CATEGORIES)}
5) “主题标签”输出 3-6 个用逗号分隔的具体主题，不要重复内容分类名称。
6) 如果信息不足，可以写“信息不足”，但仍需输出完整6行字段。
"""

        generated = ""
        local_only = str(os.environ.get("CHACO_FILE_SUMMARY_LOCAL_ONLY") or "").strip().lower() in {
            "1", "true", "yes", "on",
        }
        if not local_only:
            try:
                from server.app.core_tool.core.chat_llm import Chat_llm_raw

                generated = str(
                    Chat_llm_raw(
                        message=summary_prompt,
                        prompt="你是用于向量检索和文件归类的助手，只输出要求的6行文本。",
                        flag=0,
                    )
                    or ""
                ).strip()
            except Exception as exc:
                logger.warning("LLM 生成文件摘要失败，将使用回退模板: %s", exc)
        required_fields = (
            "文本摘要总结:",
            "可能用途(推测):",
            "关键词/别名:",
            "适用场景:",
            "内容分类:",
            "主题标签:",
        )
        if generated and all(field in generated for field in required_fields):
            return generated[:1800], "model"
        return self._build_fallback_retrieval_summary_text(category, file_name, preview), "fallback"

    def _build_fallback_retrieval_summary_text(self, category: str, file_name: str, preview_text: str) -> str:
        """Deterministic fallback so retrieval metadata exists even without LLM/vector infra."""
        preview = " ".join(str(preview_text or "").replace("\r\n", "\n").split()).strip()
        if len(preview) > 180:
            preview = preview[:180].rstrip() + "..."

        category_use_cases = {
            "表格": "用于数据汇总、统计分析、报表核对",
            "文档": "用于阅读资料、提炼观点、撰写回答",
            "图片": "用于视觉素材检索、插图引用、内容配图",
            "代码文件": "用于查看实现逻辑、配置结构、脚本参考",
            "音频": "用于音频素材管理、转写或归档引用",
            "视频": "用于视频素材管理、剪辑参考或归档",
            "压缩包": "用于归档打包内容、素材集合或交付物",
            "其他": "用于文件定位、分类管理与后续人工确认",
        }

        stem_text = re.sub(r"[_\-.]+", " ", Path(file_name).stem).strip()
        keyword_candidates = re.findall(r"[\w\u4e00-\u9fff]{2,}", f"{stem_text} {preview}".lower())
        keywords = ", ".join(list(dict.fromkeys(keyword_candidates))[:8]) if keyword_candidates else stem_text or file_name
        summary_line = preview or f"{category}文件，文件名为 {file_name}。"
        use_case = category_use_cases.get(category, category_use_cases["其他"])
        scenario = f"{category}类文件检索、同名文件区分、按用途筛选"
        semantic_label = {
            "代码文件": "技术与开发",
            "表格": "数据与报表",
            "图片": "创作与素材",
            "音频": "创作与素材",
            "视频": "创作与素材",
            "压缩包": "系统与归档",
        }.get(category, "待分类")
        topic_tags = ", ".join(list(dict.fromkeys(keyword_candidates))[:6]) or "信息不足"
        return "\n".join(
            [
                f"文本摘要总结: {summary_line}",
                f"可能用途(推测): {use_case}",
                f"关键词/别名: {keywords or '信息不足'}",
                f"适用场景: {scenario}",
                f"内容分类: {semantic_label}",
                f"主题标签: {topic_tags}",
            ]
        )[:1800]

    def _index_summary_if_possible(
        self,
        *,
        file_path: str,
        file_name: str,
        file_type: str,
        summary: str,
    ) -> bool:
        if not summary:
            return False
        try:
            from server.app.core_tool.core.main_manager.vector_store import file_vector_store
        except Exception as exc:
            logger.info("向量库不可用，跳过文件摘要索引: %s", exc)
            return False

        try:
            file_vector_store.add_file_summary(
                file_path=file_path,
                file_name=file_name,
                file_type=file_type,
                summary=summary[:1800],
            )
            return True
        except Exception as exc:
            logger.error("索引文件摘要失败: %s", exc)

            return False

    def _ensure_file_summary_record(
        self,
        file_path: str,
        *,
        force_refresh: bool = False,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        try:
            abs_path, rel_path = self.normalize_path(file_path)
        except Exception:
            return
        if not abs_path.exists() or not abs_path.is_file():
            return

        rel_path = rel_path.replace("\\", "/")
        if not self._should_manage_summary_path(rel_path):
            return

        inferred = infer_warehouse_summary_metadata(rel_path)
        merged_metadata: Dict[str, Any] = dict(inferred or {})
        if metadata:
            for key, value in dict(metadata).items():
                if value in (None, ""):
                    continue
                merged_metadata[key] = value
        metadata = merged_metadata or None

        current_mtime_ns, current_size = self._get_file_snapshot(abs_path)
        category = self.file_organizer.get_file_category(rel_path)
        summary_data = file_summary_manager.get_summary(rel_path) or {}
        stored_path = str(summary_data.get("file_path") or "").strip().replace("\\", "/")
        stored_type = str(summary_data.get("file_type") or "").strip()
        summary_text = str(summary_data.get("summary") or "").strip()
        preview_text = str(summary_data.get("content_preview") or "").strip()
        stored_summary_status = str(summary_data.get("summary_status") or "").strip().lower()
        stored_mtime_ns = self._parse_optional_int(summary_data.get("source_mtime_ns"))
        stored_size = self._parse_optional_int(summary_data.get("source_size"))
        snapshot_changed = (
            stored_mtime_ns is not None
            and stored_size is not None
            and (stored_mtime_ns != current_mtime_ns or stored_size != current_size)
        )

        archived_and_unchanged = (
            self._is_archived_library_path(rel_path)
            and not force_refresh
            and stored_path == rel_path
            and stored_type == category
            and bool(summary_text)
            and stored_summary_status in {"ready", "fallback", "needs_review"}
            and stored_mtime_ns == current_mtime_ns
            and stored_size == current_size
        )
        if archived_and_unchanged:
            self._schedule_summary_index(
                file_path=rel_path,
                file_name=abs_path.name,
                file_type=category,
                summary=summary_text,
            )
            return

        if (not preview_text) or snapshot_changed:
            preview_text = self._read_text_preview(abs_path)
            if not self._summary_target_still_current(
                rel_path,
                expected_mtime_ns=current_mtime_ns,
                expected_size=current_size,
            ):
                return

        needs_refresh = (
            force_refresh
            or stored_path != rel_path
            or stored_type != category
            or not summary_text
            or snapshot_changed
            or stored_summary_status in {"", "pending", "extracting", "failed"}
        )
        if needs_refresh:
            summary_generation = str(summary_data.get("summary_generation") or "existing")
            if force_refresh or not summary_text or snapshot_changed:
                file_summary_manager.update_summary_metadata(
                    rel_path,
                    summary_status="extracting",
                    summary_error=None,
                )
                summary_text, summary_generation = self._build_retrieval_summary_text(
                    category,
                    abs_path.name,
                    preview_text,
                )
            if not self._summary_target_still_current(
                rel_path,
                expected_mtime_ns=current_mtime_ns,
                expected_size=current_size,
            ):
                return
            generation_metadata = {
                "summary_status": "ready" if summary_generation == "model" else "fallback",
                "summary_generation": summary_generation,
                "content_sha256": self._sha256_file(abs_path),
            }
            classification_metadata = classify_file_semantics(
                file_name=abs_path.name,
                file_type=category,
                summary=summary_text,
                content_preview=preview_text,
                metadata={**summary_data, **merged_metadata, **generation_metadata},
            )
            final_metadata = {**merged_metadata, **generation_metadata, **classification_metadata}
            file_summary_manager.update_summary(
                file_path=rel_path,
                file_name=abs_path.name,
                file_type=category,
                summary=summary_text[:1800],
                content_preview=preview_text[:800] if preview_text else "",
                metadata=final_metadata,
            )
            self._clear_file_search_cache()
        elif metadata:
            if not self._summary_target_still_current(
                rel_path,
                expected_mtime_ns=current_mtime_ns,
                expected_size=current_size,
            ):
                return
            classification_metadata = classify_file_semantics(
                file_name=abs_path.name,
                file_type=category,
                summary=summary_text,
                content_preview=preview_text,
                metadata={**summary_data, **merged_metadata},
            )
            file_summary_manager.update_summary_metadata(
                rel_path,
                **{**merged_metadata, **classification_metadata},
            )
            self._clear_file_search_cache()
        if not self._summary_target_still_current(
            rel_path,
            expected_mtime_ns=current_mtime_ns,
            expected_size=current_size,
        ):
            return
        self._update_summary_runtime_metadata(
            rel_path,
            source_mtime_ns=current_mtime_ns,
            source_size=current_size,
        )

        self._schedule_summary_index(
            file_path=rel_path,
            file_name=abs_path.name,
            file_type=category,
            summary=summary_text,
        )

   


    def _register_file_after_move(
        self,
        target_path: Path,
        *,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        """
        Keep the search registry up-to-date after moving a file:
        - update file_name -> file_path mapping (+ file_type)
        - ensure a minimal summary exists (do NOT overwrite non-empty summaries)
        - best-effort: push summary to vector store for semantic search
        """
        try:
            rel_path = target_path.relative_to(self.chaco_folder).as_posix()
        except Exception:
            return
        if not self._should_manage_summary_path(rel_path):
            return

        category = self.file_organizer.get_file_category(rel_path)
        file_name = target_path.name
        inferred = infer_warehouse_summary_metadata(rel_path)
        merged = dict(inferred or {})
        if metadata:
            merged.update({k: v for k, v in dict(metadata).items() if v not in (None, "")})
        summary_metadata = self._default_summary_metadata(**merged)
        summary_metadata.setdefault("archived_at", datetime.now().isoformat())
        existing_summary = file_summary_manager.get_summary(rel_path) or {}
        if not str(existing_summary.get("summary") or "").strip():
            summary_metadata.setdefault("summary_status", "pending")
            summary_metadata.setdefault("summary_generation", "")
            summary_metadata.setdefault("classification_status", "pending")
        try:
            summary_metadata.setdefault("content_sha256", self._sha256_file(target_path))
        except Exception:
            pass

        # Update mapping first (keeps existing summary/preview if present).
        file_summary_manager.update_file_location(
            file_name,
            rel_path,
            file_type=category,
            metadata=summary_metadata,
        )
        self._clear_file_search_cache()
        current_mtime_ns, current_size = self._get_file_snapshot(target_path)
        self._update_summary_runtime_metadata(
            rel_path,
            source_mtime_ns=current_mtime_ns,
            source_size=current_size,
        )
        self._dispatch_summary_refresh(rel_path)

    def archive_current_work_files(
        self,
        file_paths: Optional[List[str]] = None,
        *,
        dry_run: bool = False,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Archive files from current_work_dir into the flat semantic library/ folder.

        Notes:
        - This is intentionally simple (no numbering/metadata layout).
        - It only moves files that are under current_work_dir.
        - Extension → file_type is stored in the summary index, not in the folder name.
        """
        try:
            candidates: List[Path] = []
            if file_paths:
                for raw in file_paths:
                    if not raw:
                        continue
                    try:
                        p = Path(str(raw))
                        candidates.append(p)
                    except Exception:
                        continue
            else:
                if self.current_work_dir.exists() and self.current_work_dir.is_dir():
                    candidates = [p for p in self.current_work_dir.iterdir() if p.is_file()]

            moved: List[Dict[str, str]] = []
            for path in candidates:
                try:
                    abs_path = path if path.is_absolute() else (self.chaco_folder / path).resolve()
                    if not abs_path.exists() or not abs_path.is_file():
                        continue
                    # Only archive files living in current_work_dir.
                    try:
                        abs_path.resolve().relative_to(self.current_work_dir.resolve())
                    except Exception:
                        continue

                    folder_name = self.file_organizer.get_folder_name_for_file(str(abs_path))
                    target_dir = self.chaco_folder / folder_name
                    target_path = self._unique_target_path(
                        target_dir,
                        abs_path.name,
                        ensure_timestamp=True,
                    )
                    if dry_run:
                        moved.append({
                            "from": str(abs_path),
                            "to": str(target_path),
                            "folder": folder_name,
                        })
                        continue

                    shutil.move(str(abs_path), str(target_path))
                    rel_to = target_path.relative_to(self.chaco_folder).as_posix()
                    moved.append({
                        "from": str(abs_path),
                        "to": rel_to,
                        "folder": folder_name,
                    })
                    archive_metadata = dict(metadata or {})
                    archive_metadata.setdefault("source_module", "workspace-archive")
                    archive_metadata.setdefault("content_kind", "source_material")
                    archive_metadata = self._default_summary_metadata(**archive_metadata)
                    self._register_file_after_move(target_path, metadata=archive_metadata)
                except Exception as exc:
                    logger.error("归档文件失败: %s", exc)
                    continue

            return {
                "success": True,
                "moved_files": moved,
                "count": len(moved),
                "dry_run": dry_run,
                "message": f"归档{'预览' if dry_run else '完成'}: {len(moved)} 个文件",
            }
        except Exception as exc:
            logger.error("归档 current_work 文件失败: %s", exc)
            return {"success": False, "error": str(exc), "message": "归档失败"}

    def auto_organize_library_folders(
        self,
        *,
        dry_run: bool = False,
        exclude_dirs: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        Periodic maintenance entrypoint used by DailyRefreshManager / workspace「执行整理」.

        Semantic layout: does NOT reshuffle files by extension into documents/images/….
        Only refreshes searchable-zone indexes and cleans stale summaries.
        One-shot folder migration lives in migrate_semantic_layout().
        """
        try:
            _ = exclude_dirs
            if dry_run:
                return {
                    "success": True,
                    "dry_run": True,
                    "moved_files": [],
                    "count": 0,
                    "message": "预览：不会搬动文件；仅索引维护",
                }
            return self.maintain_library_indexes()
        except Exception as exc:
            logger.error("自动整理失败: %s", exc)
            return {"success": False, "error": str(exc), "message": "自动整理失败"}

    def maintain_library_indexes(self) -> Dict[str, Any]:
        """
        Index-only maintenance for searchable zones
        (library / notes / source_hub / weekly_reports).
        No physical moves. Legacy extension folders are no longer indexed.
        """
        self._ensure_dirs()
        registered = 0
        scanned = 0
        searchable_roots = (
            self.library_dir,
            self.notes_dir,
            self.source_hub_dir,
            self.weekly_reports_dir,
        )

        for zone in searchable_roots:
            if not zone.exists() or not zone.is_dir():
                continue
            try:
                files = [p for p in zone.rglob("*") if p.is_file()]
            except Exception:
                continue
            for path in files:
                scanned += 1
                try:
                    rel = path.resolve().relative_to(self.chaco_folder.resolve()).as_posix()
                except Exception:
                    continue
                if not self._is_archived_library_path(rel):
                    continue
                try:
                    before = file_summary_manager.get_summary(rel) or {}
                    self._register_file_after_move(path)
                    after = file_summary_manager.get_summary(rel) or {}
                    if not before or before.get("summary") != after.get("summary") or before.get("file_path") != after.get("file_path"):
                        registered += 1
                except Exception:
                    continue

        removed_unmanaged = 0
        removed_missing = 0
        try:
            removed_unmanaged = int(self.cleanup_unmanaged_file_summaries() or 0)
        except Exception:
            removed_unmanaged = 0
        try:
            existing = [
                path
                for path in self.list_files(".")
                if self._should_manage_summary_path(path) or self._is_archived_library_path(path)
            ]
            removed_missing = int(file_summary_manager.cleanup_missing_files(existing) or 0)
        except Exception:
            removed_missing = 0

        if registered or removed_unmanaged or removed_missing:
            self._clear_file_search_cache()

        return {
            "success": True,
            "dry_run": False,
            "moved_files": [],
            "count": 0,
            "scanned": scanned,
            "registered_or_refreshed": registered,
            "removed_unmanaged_summaries": removed_unmanaged,
            "removed_missing_summaries": removed_missing,
            "message": (
                f"索引维护完成：扫描 {scanned}，刷新 {registered}，"
                f"清理摘要 {removed_unmanaged + removed_missing}"
            ),
        }

    def migrate_semantic_layout(self, *, dry_run: bool = False) -> Dict[str, Any]:
        """
        One-shot / idempotent layout migration:
        - legacy type folders → library/
        - current_work/source_hub → source_hub/
        Rewrites summary paths for moved files.
        """
        from server.app.core_tool.file.library_layout import LEGACY_TYPE_ROOTS
        from server.app.core_tool.file.workspace_state_store import update_recent_import_path

        self._ensure_dirs()
        moved: List[Dict[str, str]] = []

        def _move_file(src: Path, dest_dir: Path, *, folder_label: str) -> None:
            if not src.exists() or not src.is_file():
                return
            try:
                rel_from = src.resolve().relative_to(self.chaco_folder.resolve()).as_posix()
            except Exception:
                return
            dest_dir.mkdir(parents=True, exist_ok=True)
            target = self._unique_target_path(dest_dir, src.name, ensure_timestamp=False)
            if dry_run:
                try:
                    rel_to = target.relative_to(self.chaco_folder).as_posix()
                except Exception:
                    rel_to = str(target)
                moved.append({"from": rel_from, "to": rel_to, "folder": folder_label})
                return
            if src.resolve() == target.resolve():
                self._register_file_after_move(src)
                return
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(target))
            rel_to = target.relative_to(self.chaco_folder).as_posix()
            moved.append({"from": rel_from, "to": rel_to, "folder": folder_label})
            try:
                update_recent_import_path(rel_from, rel_to)
            except Exception:
                pass
            self._register_file_after_move(
                target,
                metadata={
                    "source_module": "layout-migration",
                    "content_kind": "source_material",
                },
            )

        # 1) Legacy type roots → library/
        for folder in sorted(LEGACY_TYPE_ROOTS):
            dir_path = self.chaco_folder / folder
            if not dir_path.exists() or not dir_path.is_dir():
                continue
            try:
                files = [p for p in dir_path.rglob("*") if p.is_file()]
            except Exception:
                continue
            for src in files:
                # Preserve relative nesting under library/ only for non-flat leftovers;
                # default flat into library/.
                _move_file(src, self.library_dir, folder_label=LIBRARY_ROOT)

        # 2) Promote current_work/source_hub → source_hub/
        legacy_sh = self.current_work_dir / SOURCE_HUB_ROOT
        if legacy_sh.exists() and legacy_sh.is_dir():
            try:
                for src in legacy_sh.rglob("*"):
                    if not src.is_file():
                        continue
                    try:
                        rel_inside = src.resolve().relative_to(legacy_sh.resolve()).as_posix()
                    except Exception:
                        continue
                    dest = self.source_hub_dir / rel_inside
                    if dry_run:
                        try:
                            rel_from = src.resolve().relative_to(self.chaco_folder.resolve()).as_posix()
                            rel_to = dest.relative_to(self.chaco_folder).as_posix()
                        except Exception:
                            continue
                        moved.append({"from": rel_from, "to": rel_to, "folder": SOURCE_HUB_ROOT})
                        continue
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    if dest.exists():
                        dest = self._unique_target_path(dest.parent, dest.name, ensure_timestamp=True)
                    try:
                        rel_from = src.resolve().relative_to(self.chaco_folder.resolve()).as_posix()
                    except Exception:
                        continue
                    shutil.move(str(src), str(dest))
                    rel_to = dest.relative_to(self.chaco_folder).as_posix()
                    moved.append({"from": rel_from, "to": rel_to, "folder": SOURCE_HUB_ROOT})
                    try:
                        update_recent_import_path(rel_from, rel_to)
                    except Exception:
                        pass
                    self._register_file_after_move(
                        dest,
                        metadata=infer_warehouse_summary_metadata(rel_to),
                    )
            except Exception as exc:
                logger.warning("source_hub promote failed: %s", exc)

        # Register any files already sitting in semantic roots.
        if not dry_run:
            for zone in (self.library_dir, self.notes_dir, self.source_hub_dir, self.weekly_reports_dir):
                if not zone.exists():
                    continue
                for path in zone.rglob("*"):
                    if path.is_file():
                        try:
                            self._register_file_after_move(path)
                        except Exception:
                            continue

        return {
            "success": True,
            "moved_files": moved,
            "count": len(moved),
            "dry_run": dry_run,
            "message": f"语义布局迁移{'预览' if dry_run else '完成'}: {len(moved)} 个文件",
        }

    # ========== 文件上传 ==========
    def upload_file(self, file_data: bytes, filename: str, target_dir: str = ".") -> Dict[str, Any]:
        """
        接收上传文件，自动重命名避免覆盖，并触发摘要生成。
        """
        try:
            validation_error = self._validate_upload_payload(file_data, filename)
            if validation_error:
                return validation_error

            safe_filename = self.ensure_storage_timestamped_name(filename)

            if target_dir == ".":
                target_path = safe_filename
            else:
                target_path = f"{target_dir}/{safe_filename}"

            abs_path, rel_path = self.normalize_path(target_path)
            try:
                abs_path.resolve().relative_to(self.chaco_folder.resolve())
            except Exception:
                return {"success": False, "error": "target_path_outside_root", "message": "目标目录必须位于 Chaco 根目录内"}
            abs_path.parent.mkdir(parents=True, exist_ok=True)
            abs_path = self._unique_target_path(
                abs_path.parent,
                abs_path.name,
                ensure_timestamp=True,
            )
            rel_path = abs_path.relative_to(self.chaco_folder).as_posix()

            abs_path.write_bytes(file_data)

            upload_metadata = self._default_summary_metadata(
                source_module="file-upload",
                content_kind="source_material",
            )
            file_summary_manager.update_file_location(
                abs_path.name,
                rel_path,
                file_type=self.file_organizer.get_file_category(rel_path),
                metadata=upload_metadata,
            )
            self._clear_file_search_cache()
            self.generate_file_summaries_for_new_files([rel_path], metadata=upload_metadata)

            return {
                "success": True,
                "path": rel_path,
                "filename": abs_path.name,
                "size": len(file_data),
                "message": "文件上传成功",
            }
        except Exception as exc:
            logger.error(f"文件上传失败: {exc}")
            return {"success": False, "error": str(exc), "message": "文件上传失败"}

    # ========== 公开文件管理 ==========
    def set_public_file(self, file_path: str) -> bool:
        if not self.file_exists(file_path):
            return False
        self.public_file_path = file_path
        self.public_file_set_time = datetime.now()
        return True

    def clear_public_file(self) -> bool:
        try:
            self.public_file_path = None
            self.public_file_set_time = None
            return True
        except Exception:
            return False

    def _is_public_file_expired(self) -> bool:
        if not self.public_file_path or not self.public_file_set_time:
            return True
        expiry = self.public_file_set_time + timedelta(minutes=self.public_file_timeout_minutes)
        return datetime.now() >= expiry

    def get_public_file(self) -> Optional[str]:
        if not self.public_file_path or not self.public_file_set_time:
            return None
        if self._is_public_file_expired():
            self.clear_public_file()
            return None
        return self.public_file_path

    def get_public_file_remaining_time(self) -> Optional[int]:
        if not self.public_file_path or not self.public_file_set_time:
            return None
        expiry = self.public_file_set_time + timedelta(minutes=self.public_file_timeout_minutes)
        remaining = int((expiry - datetime.now()).total_seconds())
        return 0 if remaining <= 0 else remaining

    # ========== 索引维护 ==========
    def _ensure_file_summaries_indexed(self, file_types: List[str]) -> None:
        try:
            from server.app.core_tool.core.main_manager.vector_store import file_vector_store
        except Exception as exc:
            logger.info("向量库不可用，跳过批量摘要索引: %s", exc)
            return

        try:
            for file_path in self.list_files("."):
                if not self._should_manage_summary_path(file_path):
                    continue
                if not self.file_exists(file_path):
                    continue
                category = self.file_organizer.get_file_category(file_path)
                if category not in file_types:
                    continue

                self._ensure_file_summary_record(file_path)
                summary_data = file_summary_manager.get_summary(file_path)
                summary_text = str((summary_data or {}).get("summary") or "").strip()
                if not summary_text:
                    continue
                file_vector_store.add_file_summary(
                    file_path=file_path,
                    file_name=summary_data.get("file_name", Path(file_path).name),
                    file_type=category,
                    summary=summary_text[:1800],
                )
        except Exception as exc:
            logger.error(f"索引文件摘要失败: {exc}")

    def generate_file_summaries_for_new_files(
        self,
        file_paths: List[str],
        *,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        try:
            for file_path in file_paths or []:
                if not str(file_path or "").strip():
                    continue
                normalized_path = self._normalize_rel_path(str(file_path).strip())
                if not normalized_path:
                    continue
                inferred = infer_warehouse_summary_metadata(normalized_path)
                merged = dict(inferred or {})
                if metadata:
                    merged.update(
                        {key: value for key, value in dict(metadata).items() if value not in (None, "")}
                    )
                if merged:
                    file_summary_manager.update_summary_metadata(normalized_path, **merged)
                    self._clear_file_search_cache()
                self._dispatch_summary_refresh(normalized_path)
        except Exception as exc:
            logger.error(f"生成新文件摘要失败: {exc}")

    def cleanup_unmanaged_file_summaries(self) -> int:
        removed = 0
        try:
            for key, summary_data in (file_summary_manager.get_all_summaries() or {}).items():
                if not isinstance(summary_data, dict):
                    continue
                rel_path = str(summary_data.get("file_path") or key or "").strip().replace("\\", "/")
                if self._should_manage_summary_path(rel_path):
                    continue
                if file_summary_manager.remove_summary(rel_path):
                    removed += 1
                self._delete_vector_summary_if_possible(rel_path)
        except Exception as exc:
            logger.error("Failed to clean unmanaged file summaries: %s", exc)
            return removed

        if removed > 0:
            self._clear_file_search_cache()
            logger.info("Cleaned %s unmanaged file summaries", removed)
        return removed

    def cleanup_file_summaries(self) -> None:
        try:
            self.cleanup_unmanaged_file_summaries()
            existing_files = [
                path
                for path in self.list_files(".")
                if self._should_manage_summary_path(path)
            ]
            removed_count = file_summary_manager.cleanup_missing_files(existing_files)
            if removed_count:
                self._clear_file_search_cache()
        except Exception as exc:
            logger.error(f"清理文件摘要失败: {exc}")

    # ========== 统计信息 ==========
    def get_chaco_stats(self) -> Dict[str, Any]:
        try:
            files = self.list_files(".")
            # Keep stats focused on the user-facing shared library only.
            files = [p for p in files if self._should_manage_summary_path(p)]
            total_size = 0
            file_count = 0
            dir_count = 0
            file_types: Dict[str, int] = {}
            for file_path in files:
                abs_path, _ = self.normalize_path(file_path)
                if abs_path.is_file():
                    file_count += 1
                    total_size += abs_path.stat().st_size
                    category = self.file_organizer.get_file_category(file_path) or "其他"
                    file_types[category] = file_types.get(category, 0) + 1
                elif abs_path.is_dir():
                    dir_count += 1
            public_info = None
            if self.public_file_path:
                remaining_time = self.get_public_file_remaining_time()
                public_info = {
                    "file": self.public_file_path,
                    "set_time": self.public_file_set_time.isoformat() if self.public_file_set_time else None,
                    "remaining_seconds": remaining_time,
                    "expired": remaining_time == 0 if remaining_time is not None else True,
                }
            return {
                "chaco_folder": str(self.chaco_folder),
                "total_files": file_count,
                "total_directories": dir_count,
                "total_size_bytes": total_size,
                "total_size_mb": round(total_size / (1024 * 1024), 2),
                "public_file_info": public_info,
                "file_types": file_types,
            }
        except Exception as exc:
            logger.error(f"获取统计信息失败: {exc}")
            return {"error": str(exc)}

    def get_file_summary_stats(self) -> Dict[str, Any]:
        return file_summary_manager.get_stats()


chaco_manager = ChacoFileManager()
