import json
import logging
import os
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from server.app.extend_util.global_params import FILE_SUMMARY_DB_PATH

logger = logging.getLogger(__name__)

_METADATA_KEYS = (
    "library_domain",
    "source_module",
    "content_kind",
    "channel",
    "tags",
    "project_id",
    "profile_id",
    "task_id",
    "item_id",
    "report_date",
    "archived_at",
    "indexed_at",
    "semantic_category",
    "semantic_category_label",
    "classification_source",
    "classification_confidence",
    "classification_version",
    "classification_status",
    "classified_at",
    "summary_status",
    "summary_generation",
    "summary_error",
    "content_sha256",
    "duplicate_of",
    "vector_status",
    "vector_error",
    "quality_status",
    "quality_reason",
)


class FileSummaryManager:
    """Manage file summaries keyed by relative file path."""

    def __init__(self) -> None:
        self.db_path = FILE_SUMMARY_DB_PATH
        self._lock = threading.RLock()
        self._ensure_db_exists()

    def _ensure_db_exists(self) -> None:
        try:
            os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
            if not os.path.exists(self.db_path):
                self._save_db({})
        except Exception as exc:
            logger.error("Failed to create summary db: %s", exc)

    @staticmethod
    def _normalize_name(file_identifier: str) -> str:
        if not file_identifier:
            return ""
        return Path(str(file_identifier)).name

    @staticmethod
    def _normalize_path_value(file_path: str) -> str:
        text = str(file_path or "").strip().replace("\\", "/")
        if not text:
            return ""
        text = text.lstrip("./")
        return text.strip("/")

    @classmethod
    def _looks_like_path(cls, file_identifier: str) -> bool:
        text = str(file_identifier or "").strip()
        if not text:
            return False
        normalized = cls._normalize_path_value(text)
        if not normalized:
            return False
        return normalized != cls._normalize_name(text) or "/" in text or "\\" in text

    @staticmethod
    def _entry_rank(entry: Dict[str, Any]) -> Tuple[int, str, str]:
        usage_count = int(entry.get("usage_count") or 0)
        updated_at = str(entry.get("updated_at") or "")
        created_at = str(entry.get("created_at") or "")
        return usage_count, updated_at, created_at

    def _load_db(self) -> Dict[str, Any]:
        with self._lock:
            try:
                with open(self.db_path, "r", encoding="utf-8") as file:
                    data = json.load(file)
                if not isinstance(data, dict):
                    return {}
                # On Windows the target cannot be atomically replaced while
                # its read handle is still open, so migrate after the context.
                migrated, changed = self._migrate_db(data)
                if changed:
                    self._save_db(migrated)
                return migrated
            except (FileNotFoundError, json.JSONDecodeError):
                return {}
            except Exception as exc:
                logger.error("Failed to load summary db: %s", exc)
                return {}

    def _save_db(self, data: Dict[str, Any]) -> None:
        with self._lock:
            if not os.path.exists(self.db_path):
                try:
                    with open(self.db_path, "x", encoding="utf-8") as file:
                        json.dump(data, file, ensure_ascii=False, indent=2)
                        file.flush()
                        os.fsync(file.fileno())
                    return
                except FileExistsError:
                    pass
            temp_path = f"{self.db_path}.{uuid.uuid4().hex}.tmp"
            try:
                with open(temp_path, "w", encoding="utf-8") as file:
                    json.dump(data, file, ensure_ascii=False, indent=2)
                    file.flush()
                    os.fsync(file.fileno())
                last_error: Optional[Exception] = None
                for attempt in range(5):
                    try:
                        os.replace(temp_path, self.db_path)
                        last_error = None
                        break
                    except PermissionError as exc:
                        last_error = exc
                        time.sleep(0.04 * (attempt + 1))
                if last_error is not None:
                    raise last_error
            except Exception as exc:
                try:
                    os.unlink(temp_path)
                except OSError:
                    pass
                logger.error("Failed to save summary db: %s", exc)

    def _coerce_entry(self, key: str, value: Dict[str, Any], now: str) -> Tuple[str, Dict[str, Any], bool]:
        changed = False
        raw_file_name = str(value.get("file_name") or self._normalize_name(key) or "").strip()
        raw_file_path = self._normalize_path_value(value.get("file_path") or key)

        file_name = self._normalize_name(raw_file_name or raw_file_path)
        file_path = raw_file_path
        db_key = file_path or file_name
        if not db_key:
            return "", {}, True

        entry = dict(value)
        entry["file_name"] = file_name
        entry["file_path"] = file_path
        entry.setdefault("summary", "")
        entry.setdefault("content_preview", "")
        entry.setdefault("file_type", "")
        if not str(entry.get("library_domain") or "").strip():
            entry["library_domain"] = "general"
            changed = True
        entry["source_module"] = str(entry.get("source_module") or "").strip()
        entry["content_kind"] = str(entry.get("content_kind") or "").strip()
        inferred_changed = self._apply_inferred_warehouse_metadata(entry, file_path)
        changed = changed or inferred_changed
        if not isinstance(entry.get("tags"), list):
            entry["tags"] = self._normalize_tags(entry.get("tags"))
            changed = True
        try:
            from server.app.core_tool.file.file_semantic_classifier import ensure_semantic_metadata

            semantic_entry = ensure_semantic_metadata(entry)
            for semantic_key in (
                "semantic_category",
                "semantic_category_label",
                "classification_source",
                "classification_confidence",
                "classification_version",
                "classification_status",
                "classified_at",
                "tags",
            ):
                if semantic_entry.get(semantic_key) != entry.get(semantic_key):
                    entry[semantic_key] = semantic_entry.get(semantic_key)
                    changed = True
        except Exception:
            pass
        entry.setdefault("created_at", now)
        entry.setdefault("updated_at", now)
        entry["usage_count"] = int(entry.get("usage_count") or 0)
        usage_events = entry.get("usage_events") if isinstance(entry.get("usage_events"), dict) else {}
        entry["usage_events"] = {
            str(name): max(0, int(count or 0))
            for name, count in usage_events.items()
            if str(name).strip()
        }

        if key != db_key:
            changed = True
        if raw_file_name != file_name or raw_file_path != file_path:
            changed = True
        if not isinstance(value.get("usage_count", 0), int):
            changed = True

        return db_key, entry, changed

    def _migrate_db(self, data: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
        changed = False
        new_data: Dict[str, Any] = {}
        now = datetime.now().isoformat()

        for key, value in data.items():
            if not isinstance(value, dict):
                value = {}
                changed = True

            db_key, entry, entry_changed = self._coerce_entry(str(key), value, now)
            if not db_key:
                changed = True
                continue
            changed = changed or entry_changed

            existing = new_data.get(db_key)
            if existing is None:
                new_data[db_key] = entry
                continue

            # Keep the most recent entry when a legacy migration collides.
            if self._entry_rank(entry) >= self._entry_rank(existing):
                created_at = existing.get("created_at") or entry.get("created_at") or now
                entry["created_at"] = created_at
                new_data[db_key] = entry
            changed = True

        return new_data, changed

    @staticmethod
    def _apply_inferred_warehouse_metadata(entry: Dict[str, Any], file_path: str) -> bool:
        """Backfill Source Hub channel tags from path without clobbering real library files."""
        try:
            from server.app.core_tool.file.library_layout import infer_warehouse_summary_metadata
        except Exception:
            return False
        inferred = infer_warehouse_summary_metadata(file_path, channel=str(entry.get("channel") or ""))
        if not inferred:
            return False
        changed = False
        current_domain = str(entry.get("library_domain") or "").strip()
        inferred_domain = str(inferred.get("library_domain") or "").strip()
        if inferred_domain and current_domain in {"", "general"}:
            entry["library_domain"] = inferred_domain
            changed = True
        current_module = str(entry.get("source_module") or "").strip()
        inferred_module = str(inferred.get("source_module") or "").strip()
        if inferred_module and current_module in {"", "chaco-file-manager"}:
            entry["source_module"] = inferred_module
            changed = True
        inferred_kind = str(inferred.get("content_kind") or "").strip()
        current_kind = str(entry.get("content_kind") or "").strip()
        if inferred_kind and current_kind in {"", "source_material"} and inferred.get("channel") == "topic_news":
            entry["content_kind"] = inferred_kind
            changed = True
        elif inferred_kind and not current_kind:
            entry["content_kind"] = inferred_kind
            changed = True
        if inferred.get("channel") and str(entry.get("channel") or "").strip() != str(inferred.get("channel")):
            entry["channel"] = inferred["channel"]
            changed = True
        return changed

    @staticmethod
    def _copy_entry(entry: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        if not isinstance(entry, dict):
            return None
        return dict(entry)

    @staticmethod
    def _normalize_tags(value: Any) -> List[str]:
        if value is None:
            return []
        if isinstance(value, str):
            raw_values = [part.strip() for part in value.replace(",", "\n").splitlines()]
        elif isinstance(value, (list, tuple, set)):
            raw_values = [str(part or "").strip() for part in value]
        else:
            raw_values = [str(value or "").strip()]

        tags: List[str] = []
        seen: set[str] = set()
        for tag in raw_values:
            if not tag or tag in seen:
                continue
            seen.add(tag)
            tags.append(tag[:80])
        return tags[:30]

    @classmethod
    def _normalize_metadata(cls, metadata: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        if not isinstance(metadata, dict):
            return {}
        out: Dict[str, Any] = {}
        for key in _METADATA_KEYS:
            if key not in metadata:
                continue
            value = metadata.get(key)
            if key == "tags":
                out[key] = cls._normalize_tags(value)
                continue
            text = str(value or "").strip()
            if text:
                out[key] = text[:500]
        return out

    def _find_exact_entry(self, db: Dict[str, Any], file_identifier: str) -> Optional[Dict[str, Any]]:
        path_key = self._normalize_path_value(file_identifier)
        if path_key and path_key in db:
            return self._copy_entry(db[path_key])
        return None

    def _find_entries_by_name(self, db: Dict[str, Any], file_identifier: str) -> List[Dict[str, Any]]:
        file_name = self._normalize_name(file_identifier)
        if not file_name:
            return []
        matches: List[Dict[str, Any]] = []
        for entry in db.values():
            if not isinstance(entry, dict):
                continue
            if self._normalize_name(entry.get("file_name") or entry.get("file_path") or "") != file_name:
                continue
            matches.append(dict(entry))
        matches.sort(key=self._entry_rank, reverse=True)
        return matches

    def _find_best_entry(self, db: Dict[str, Any], file_identifier: str) -> Optional[Dict[str, Any]]:
        exact = self._find_exact_entry(db, file_identifier)
        if exact is not None:
            return exact
        # A path is an identity, not a basename hint. Falling back from a
        # missing path to another same-named file leaks summaries and status
        # across folders (common for README.md, SKILL.md and index.json).
        if self._looks_like_path(file_identifier):
            return None
        matches = self._find_entries_by_name(db, file_identifier)
        return matches[0] if matches else None

    def has_summary(self, file_identifier: str) -> bool:
        if not str(file_identifier or "").strip():
            return False
        db = self._load_db()
        return self._find_best_entry(db, file_identifier) is not None

    def get_summary(self, file_identifier: str) -> Optional[Dict[str, Any]]:
        if not str(file_identifier or "").strip():
            return None
        db = self._load_db()
        return self._find_best_entry(db, file_identifier)

    def resolve_file_path(self, file_name: str, fallback_path: Optional[str] = None) -> Optional[str]:
        db = self._load_db()

        fallback_key = self._normalize_path_value(fallback_path or "")
        if fallback_key and fallback_key in db:
            return fallback_key

        entry = self._find_best_entry(db, fallback_path or file_name)
        if entry is None:
            entry = self._find_best_entry(db, file_name)
        if entry is None:
            return fallback_key or fallback_path
        return self._normalize_path_value(entry.get("file_path") or "") or fallback_key or fallback_path

    def _build_entry(
        self,
        *,
        existing: Optional[Dict[str, Any]],
        file_path: str,
        file_name: str,
        file_type: str,
        summary: str,
        content_preview: str,
        now: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        existing = dict(existing or {})
        normalized_metadata = self._normalize_metadata(metadata)
        entry = {
            "file_name": self._normalize_name(file_name or file_path),
            "file_path": self._normalize_path_value(file_path),
            "file_type": str(file_type or existing.get("file_type") or "").strip(),
            "summary": str(summary or "").strip(),
            "content_preview": str(content_preview or "").strip(),
            "library_domain": str(
                normalized_metadata.get("library_domain")
                or existing.get("library_domain")
                or "general"
            ).strip(),
            "source_module": str(
                normalized_metadata.get("source_module")
                or existing.get("source_module")
                or ""
            ).strip(),
            "content_kind": str(
                normalized_metadata.get("content_kind")
                or existing.get("content_kind")
                or ""
            ).strip(),
            "tags": self._normalize_tags(
                normalized_metadata.get("tags")
                if "tags" in normalized_metadata
                else existing.get("tags")
            ),
            "created_at": str(existing.get("created_at") or now),
            "updated_at": now,
            "usage_count": int(existing.get("usage_count") or 0),
            "usage_events": dict(existing.get("usage_events") or {}),
        }
        for extra_key in (
            "channel",
            "project_id",
            "profile_id",
            "task_id",
            "item_id",
            "report_date",
            "archived_at",
            "indexed_at",
            "semantic_category",
            "semantic_category_label",
            "classification_source",
            "classification_confidence",
            "classification_version",
            "classification_status",
            "classified_at",
            "summary_status",
            "summary_generation",
            "summary_error",
            "content_sha256",
            "duplicate_of",
            "vector_status",
            "vector_error",
            "quality_status",
            "quality_reason",
        ):
            value = normalized_metadata.get(extra_key)
            if value in (None, ""):
                value = existing.get(extra_key)
            if value not in (None, ""):
                entry[extra_key] = value
        for extra_key in (
            "source_mtime_ns",
            "source_size",
            "vector_signature",
            "vector_indexed_at",
            "vector_indexed_path",
            "last_accessed_at",
            "last_used_at",
            "vector_status",
            "vector_error",
        ):
            if extra_key in existing and existing.get(extra_key) not in (None, ""):
                entry[extra_key] = existing.get(extra_key)
        return entry

    def add_summary(
        self,
        file_path: str,
        file_name: str,
        file_type: str,
        summary: str,
        content_preview: str = "",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> bool:
        return self.update_summary(
            file_path=file_path,
            file_name=file_name,
            file_type=file_type,
            summary=summary,
            content_preview=content_preview,
            metadata=metadata,
        )

    def update_summary(
        self,
        file_path: str,
        file_name: str,
        file_type: str,
        summary: str,
        content_preview: str = "",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> bool:
        try:
            normalized_path = self._normalize_path_value(file_path)
            key = normalized_path or self._normalize_name(file_name or file_path)
            if not key:
                return False

            with self._lock:
                db = self._load_db()
                now = datetime.now().isoformat()
                existing = db.get(key) or self._find_best_entry(db, normalized_path or file_name)
                db[key] = self._build_entry(
                    existing=existing,
                    file_path=normalized_path or str(file_path or "").strip(),
                    file_name=file_name,
                    file_type=file_type,
                    summary=summary,
                    content_preview=content_preview,
                    now=now,
                    metadata=metadata,
                )
                self._save_db(db)
            logger.info("Updated file summary: %s", key)
            return True
        except Exception as exc:
            logger.error("Failed to update file summary %s: %s", file_path, exc)
            return False

    def update_file_location(
        self,
        file_name: str,
        file_path: str,
        file_type: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> bool:
        try:
            normalized_path = self._normalize_path_value(file_path)
            key = normalized_path or self._normalize_name(file_name or file_path)
            if not key:
                return False

            with self._lock:
                db = self._load_db()
                now = datetime.now().isoformat()
                existing = db.get(key) or self._find_best_entry(db, file_name)
                entry = dict(existing or {})
                entry["file_name"] = self._normalize_name(file_name or file_path)
                entry["file_path"] = normalized_path
                if file_type is not None:
                    entry["file_type"] = file_type
                entry.setdefault("summary", "")
                entry.setdefault("content_preview", "")
                normalized_metadata = self._normalize_metadata(metadata)
                if not str(entry.get("library_domain") or "").strip():
                    entry["library_domain"] = "general"
                for metadata_key, value in normalized_metadata.items():
                    entry[metadata_key] = value
                entry["tags"] = self._normalize_tags(entry.get("tags"))
                entry["created_at"] = str(entry.get("created_at") or now)
                entry["updated_at"] = now
                entry["usage_count"] = int(entry.get("usage_count") or 0)
                entry["usage_events"] = dict(entry.get("usage_events") or {})
                db[key] = entry
                self._save_db(db)
            return True
        except Exception as exc:
            logger.error("Failed to update file location %s: %s", file_path, exc)
            return False

    def update_file_locations(self, file_paths: List[str]) -> int:
        updated = 0
        for file_path in file_paths or []:
            normalized_path = self._normalize_path_value(file_path)
            file_name = self._normalize_name(normalized_path)
            if not file_name:
                continue
            if self.update_file_location(file_name, normalized_path):
                updated += 1
        return updated

    def update_summary_metadata(self, file_identifier: str, **metadata: Any) -> bool:
        try:
            if not str(file_identifier or "").strip():
                return False

            with self._lock:
                db = self._load_db()
                target_key = self._normalize_path_value(file_identifier)
                if not target_key or target_key not in db:
                    match = self._find_best_entry(db, file_identifier)
                    if match is None:
                        return False
                    target_key = self._normalize_path_value(match.get("file_path") or "") or self._normalize_name(
                        match.get("file_name") or file_identifier
                    )
                if target_key not in db:
                    return False

                entry = dict(db[target_key] or {})
                changed = False
                for metadata_key, value in metadata.items():
                    if value is None:
                        if metadata_key in entry:
                            entry.pop(metadata_key, None)
                            changed = True
                        continue
                    if entry.get(metadata_key) != value:
                        entry[metadata_key] = value
                        changed = True

                if not changed:
                    return True

                entry["updated_at"] = datetime.now().isoformat()
                db[target_key] = entry
                self._save_db(db)
            return True
        except Exception as exc:
            logger.error("Failed to update file summary metadata %s: %s", file_identifier, exc)
            return False

    def record_usage(self, file_identifier: str, event: str = "open") -> bool:
        try:
            if not str(file_identifier or "").strip():
                return False

            event_name = str(event or "open").strip().lower()
            if event_name not in {"open", "retrieval", "citation", "download", "export"}:
                event_name = "open"

            with self._lock:
                db = self._load_db()
                target_key = self._normalize_path_value(file_identifier)
                if not target_key or target_key not in db:
                    match = self._find_best_entry(db, file_identifier)
                    if match is None:
                        logger.warning("Cannot record usage; file not found: %s", file_identifier)
                        return False
                    target_key = self._normalize_path_value(match.get("file_path") or "") or self._normalize_name(
                        match.get("file_name") or file_identifier
                    )
                if target_key not in db:
                    logger.warning("Cannot record usage; file not found: %s", file_identifier)
                    return False

                entry = db[target_key]
                events = dict(entry.get("usage_events") or {})
                events[event_name] = int(events.get(event_name) or 0) + 1
                entry["usage_events"] = events
                entry["usage_count"] = sum(max(0, int(value or 0)) for value in events.values())
                now = datetime.now().isoformat()
                entry["last_used_at"] = now
                if event_name == "open":
                    entry["last_accessed_at"] = now
                entry["updated_at"] = now
                self._save_db(db)
                logger.info("Usage recorded: %s event=%s total=%s", target_key, event_name, entry["usage_count"])
                return True
        except Exception as exc:
            logger.error("Failed to record usage %s: %s", file_identifier, exc)
            return False

    def increment_usage_count(self, file_identifier: str) -> bool:
        """Record a user-open event for older call sites."""
        return self.record_usage(file_identifier, "open")

    def find_by_content_hash(
        self,
        content_sha256: str,
        *,
        exclude_path: str = "",
        allowed_roots: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        digest = str(content_sha256 or "").strip().lower()
        if not digest:
            return []
        excluded = self._normalize_path_value(exclude_path)
        roots = tuple(
            f"{self._normalize_path_value(root).rstrip('/')}/"
            for root in (allowed_roots or [])
            if self._normalize_path_value(root)
        )
        matches: List[Dict[str, Any]] = []
        for entry in self._load_db().values():
            if not isinstance(entry, dict):
                continue
            path = self._normalize_path_value(entry.get("file_path") or "")
            if not path or path == excluded:
                continue
            if roots and not any(path.startswith(root) for root in roots):
                continue
            if str(entry.get("content_sha256") or "").strip().lower() == digest:
                matches.append(dict(entry))
        matches.sort(key=self._entry_rank, reverse=True)
        return matches

    def get_top_used_files(self, n: int = 5) -> List[Dict[str, Any]]:
        try:
            db = self._load_db()
            files_with_usage = [
                {
                    "file_path": data.get("file_path", ""),
                    "file_name": data.get("file_name") or self._normalize_name(key),
                    "file_type": data.get("file_type", ""),
                    "usage_count": int(data.get("usage_count") or 0),
                }
                for key, data in db.items()
                if isinstance(data, dict) and int(data.get("usage_count") or 0) > 0
            ]
            files_with_usage.sort(
                key=lambda item: (
                    int(item.get("usage_count") or 0),
                    str(item.get("file_path") or ""),
                ),
                reverse=True,
            )
            return files_with_usage[:n]
        except Exception as exc:
            logger.error("Failed to get top used files: %s", exc)
            return []

    def remove_summary(self, file_identifier: str) -> bool:
        try:
            if not str(file_identifier or "").strip():
                return False

            db = self._load_db()
            if self._looks_like_path(file_identifier):
                key = self._normalize_path_value(file_identifier)
                if key in db:
                    del db[key]
                    self._save_db(db)
                    logger.info("Removed file summary: %s", key)
                    return True
                return False

            matches = self._find_entries_by_name(db, file_identifier)
            if len(matches) != 1:
                # Ambiguous basename; require a path-specific delete so siblings are preserved.
                return False

            key = self._normalize_path_value(matches[0].get("file_path") or "") or self._normalize_name(file_identifier)
            if key in db:
                del db[key]
                self._save_db(db)
                logger.info("Removed file summary: %s", key)
                return True
            return False
        except Exception as exc:
            logger.error("Failed to remove file summary %s: %s", file_identifier, exc)
            return False

    def get_summaries_by_type(self, file_types: List[str]) -> Dict[str, Dict[str, Any]]:
        db = self._load_db()
        result: Dict[str, Dict[str, Any]] = {}
        for key, summary_data in db.items():
            if isinstance(summary_data, dict) and summary_data.get("file_type") in file_types:
                result[key] = dict(summary_data)
        return result

    def get_all_summaries(self) -> Dict[str, Dict[str, Any]]:
        return self._load_db()

    def cleanup_missing_files(self, existing_files: List[str]) -> int:
        try:
            db = self._load_db()
            existing_set = {
                self._normalize_path_value(path)
                for path in (existing_files or [])
                if self._normalize_path_value(path)
            }
            removed_count = 0
            files_to_remove: List[str] = []

            for key, summary_data in db.items():
                if not isinstance(summary_data, dict):
                    files_to_remove.append(key)
                    continue
                file_path = self._normalize_path_value(summary_data.get("file_path") or key)
                if not file_path or file_path not in existing_set:
                    files_to_remove.append(key)

            for key in files_to_remove:
                if key in db:
                    del db[key]
                    removed_count += 1

            if removed_count > 0:
                self._save_db(db)
                logger.info("Cleaned %s missing file summaries", removed_count)

            return removed_count
        except Exception as exc:
            logger.error("Failed to clean missing files: %s", exc)
            return 0

    def get_stats(self) -> Dict[str, Any]:
        db = self._load_db()
        stats = {
            "total_summaries": len(db),
            "file_types": {},
            "db_path": self.db_path,
        }
        for summary_data in db.values():
            if not isinstance(summary_data, dict):
                continue
            file_type = summary_data.get("file_type", "unknown")
            stats["file_types"][file_type] = stats["file_types"].get(file_type, 0) + 1

        return stats


file_summary_manager = FileSummaryManager()
