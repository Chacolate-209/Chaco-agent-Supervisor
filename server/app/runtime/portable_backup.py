"""Portable backup for Chaco memory and workbench role definitions.

The archive deliberately contains canonical, portable data only. Derived
local search indexes, file-warehouse content, CLI-native sessions, credentials and
machine-local paths are rebuilt or configured on the destination machine.
"""

from __future__ import annotations

import copy
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any, Dict, Iterable, List, Mapping, Tuple

from server.app.core_tool.core.global_params import CHACO_AGENT_DIR, DATA_PATH


BACKUP_FORMAT = "chaco-portable-backup"
BACKUP_VERSION = 1
MAX_ARCHIVE_BYTES = 256 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 512 * 1024 * 1024
MAX_ARCHIVE_FILES = 10_000
MAX_SINGLE_FILE_BYTES = 192 * 1024 * 1024

_MEMORY_FIXED_FILES = (
    "graphbase/knowledge_base.json",
    "graphbase/id_counter.json",
    "chat_history.db",
)
_ROLE_ROOT_FILES = ("ROLE.md", "PREFERENCES.md", "WORK_LOG.jsonl", "任务说明.md")
_MACHINE_PROFILE_KEYS = {
    "workspace_root",
    "materials_dir",
    "process_dir",
    "results_dir",
    "work_dir",
    "task_brief_path",
    "preferences_path",
    "work_log_path",
    "role_skills_root",
    "role_definition_path",
}
_SAFE_ROLE_ID_RE = re.compile(r"[^A-Za-z0-9_.-]+")
_SAFE_PACKAGE_ID_RE = re.compile(r"[^\w.\-]+", flags=re.UNICODE)
_SECRET_FIELD_NAMES = {
    "api_key",
    "apikey",
    "access_token",
    "refresh_token",
    "authorization",
    "password",
    "secret",
    "token",
}


class PortableBackupError(ValueError):
    """Raised when an uploaded backup is unsafe or incompatible."""


def _json_bytes(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _safe_role_id(value: Any) -> str:
    text = _SAFE_ROLE_ID_RE.sub("-", str(value or "").strip()).strip(".-")
    if not text:
        raise PortableBackupError("角色 ID 为空或不合法")
    return text


def _safe_package_id(value: Any) -> str:
    text = _SAFE_PACKAGE_ID_RE.sub("_", str(value or "").strip())[:120]
    if not text:
        raise PortableBackupError("功能包 ID 为空或不合法")
    return text


def _safe_archive_path(value: str) -> str:
    text = str(value or "").replace("\\", "/").strip()
    path = PurePosixPath(text)
    if not text or path.is_absolute() or ".." in path.parts or "" in path.parts:
        raise PortableBackupError(f"备份包含不安全路径：{value}")
    return path.as_posix()


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temp_path.write_bytes(data)
    os.replace(temp_path, path)


def _read_json_file(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, TypeError, ValueError):
        return copy.deepcopy(default)


def _sqlite_snapshot(path: Path) -> bytes:
    """Return a consistent SQLite snapshot, including data currently in WAL."""
    with tempfile.TemporaryDirectory(prefix="chaco-backup-sqlite-") as temp_dir:
        target = Path(temp_dir) / path.name
        source_conn = sqlite3.connect(str(path), timeout=10)
        target_conn = sqlite3.connect(str(target))
        try:
            source_conn.backup(target_conn)
        finally:
            target_conn.close()
            source_conn.close()
        return target.read_bytes()


def _sanitize_profile(raw: Mapping[str, Any]) -> Dict[str, Any]:
    profile = copy.deepcopy(dict(raw or {}))
    for key in _MACHINE_PROFILE_KEYS:
        profile.pop(key, None)

    # Native CLI session ids and provider-side histories are machine-owned.
    profile["cli_sessions"] = []

    def redact(value: Any) -> Any:
        if isinstance(value, dict):
            cleaned = {}
            for key, nested in value.items():
                normalized = str(key or "").strip().lower()
                cleaned[key] = "" if normalized in _SECRET_FIELD_NAMES else redact(nested)
            return cleaned
        if isinstance(value, list):
            return [redact(item) for item in value]
        return value

    profile = redact(profile)

    # Retired workbench schemas must not come back through an archive made on
    # an older installation.
    for key in (
        "knowledgeBases",
        "knowledge_bases",
        "capabilities",
        "selected_skill_ids",
        "skills",
        "skill_text",
        "model_config",
        "can_delegate",
        "private_kb",
        "private_kb_ready",
    ):
        profile.pop(key, None)
    profile["result_archive_root"] = ""

    goals = profile.get("task_goals")
    if isinstance(goals, list):
        clean_goals = []
        for raw_goal in goals:
            if not isinstance(raw_goal, dict):
                continue
            goal = copy.deepcopy(raw_goal)
            # Never restore retired per-task workspace settings from an older archive.
            goal.pop("workspace", None)
            clean_goals.append(goal)
        profile["task_goals"] = clean_goals

    # It is derived from the role goal and destination workspace.  Rebuilding
    # it avoids carrying nested absolute paths and stale material references.
    profile.pop("default_task_package", None)
    return profile


class PortableBackupService:
    def __init__(
        self,
        data_root: Path | str = DATA_PATH,
        role_root: Path | str = CHACO_AGENT_DIR,
        *,
        refresh_runtime: bool = True,
    ):
        self.data_root = Path(data_root).resolve()
        self.role_root = Path(role_root).resolve()
        self.rollback_root = self.data_root / "portable_backups"
        self.refresh_runtime = bool(refresh_runtime)
        self._lock = threading.RLock()

    @property
    def agents_file(self) -> Path:
        return self.data_root / "agents.json"

    @property
    def avatar_upload_root(self) -> Path:
        return self.data_root / "agent_workbench" / "avatars" / "uploads"

    @property
    def vector_rebuild_marker(self) -> Path:
        return self.data_root / "memory" / "local_search_rebuild_required.json"

    def status(self) -> Dict[str, Any]:
        profiles = self._portable_profiles()
        memory_files = list(self._iter_memory_files())
        long_term_facts = 0
        graph_path = self.data_root / "graphbase" / "knowledge_base.json"
        graph_data = _read_json_file(graph_path, {})
        if isinstance(graph_data, dict):
            facts = graph_data.get("memory_facts") or {}
            if isinstance(facts, dict):
                long_term_facts = len(facts)
            elif isinstance(facts, list):
                long_term_facts = len(facts)
        return {
            "format": BACKUP_FORMAT,
            "format_version": BACKUP_VERSION,
            "role_count": len(profiles),
            "long_term_fact_count": long_term_facts,
            "memory_file_count": len(memory_files),
            "memory_bytes": sum(path.stat().st_size for _, path in memory_files if path.exists()),
            "includes": [
                "长期记忆、关系与属性",
                "对话和情节记忆",
                "短期工作记忆与待审核项",
                "角色定义、任务目标、调度配置、偏好、工作记录、角色 Skills、所绑定功能包和上传头像",
            ],
            "excludes": [
                "文件仓库、知识库源文件和角色任务产物",
                "API 密钥、绝对路径和 CLI 原生会话",
                "本地全文与向量派生索引（导入后自动重建）",
            ],
        }

    def export_archive(self) -> Tuple[bytes, Dict[str, Any]]:
        with self._lock:
            files, summary = self._collect_portable_files()
            manifest = self._build_manifest(files, summary)
            output = io.BytesIO()
            with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
                archive.writestr("manifest.json", _json_bytes(manifest))
                for name in sorted(files):
                    archive.writestr(name, files[name])
            payload = output.getvalue()
            if len(payload) > MAX_ARCHIVE_BYTES:
                raise PortableBackupError("备份超过 256 MB；请检查记忆库中是否混入了文件资料")
            return payload, manifest

    def import_archive(self, payload: bytes, *, keep_rollback: bool = True) -> Dict[str, Any]:
        if not isinstance(payload, (bytes, bytearray)) or not payload:
            raise PortableBackupError("备份文件为空")
        if len(payload) > MAX_ARCHIVE_BYTES:
            raise PortableBackupError("备份文件超过 256 MB")

        with self._lock:
            files, manifest = self._read_and_validate_archive(bytes(payload))
            rollback_path = ""
            if keep_rollback:
                rollback_payload, _ = self.export_archive()
                rollback_path = self._save_rollback(rollback_payload)

            try:
                applied = self._apply_files(files)
                self._mark_vector_rebuild_required()
                if self.refresh_runtime:
                    self._refresh_runtime_state()
            except Exception:
                if rollback_path:
                    try:
                        rollback_bytes = Path(rollback_path).read_bytes()
                        rollback_files, _ = self._read_and_validate_archive(rollback_bytes)
                        self._apply_files(rollback_files)
                        if self.refresh_runtime:
                            self._refresh_runtime_state()
                    except Exception:
                        pass
                raise

            return {
                "success": True,
                "message": "记忆库与角色资料已恢复",
                "format_version": manifest.get("format_version"),
                "created_at": manifest.get("created_at"),
                "role_count": applied["role_count"],
                "memory_file_count": applied["memory_file_count"],
                "rollback_path": rollback_path,
                "vector_index_rebuild": "scheduled",
            }

    def _portable_profiles(self) -> List[Dict[str, Any]]:
        raw = _read_json_file(self.agents_file, [])
        if not isinstance(raw, list):
            return []
        profiles = []
        seen_ids = set()
        seen_safe_ids = set()
        for item in raw:
            if not isinstance(item, dict):
                continue
            agent_id = str(item.get("id") or "").strip()
            name = str(item.get("name") or "").strip()
            if not agent_id or not name or agent_id in seen_ids:
                continue
            safe_id = _safe_role_id(agent_id)
            if safe_id in seen_safe_ids:
                raise PortableBackupError("角色 ID 在文件系统中发生冲突")
            seen_ids.add(agent_id)
            seen_safe_ids.add(safe_id)
            profiles.append(_sanitize_profile(item))
        return profiles

    def _iter_memory_files(self) -> Iterable[Tuple[str, Path]]:
        seen = set()
        for relative in _MEMORY_FIXED_FILES:
            path = (self.data_root / relative).resolve()
            if path.exists() and path.is_file():
                seen.add(path)
                yield relative, path

        memory_root = (self.data_root / "memory").resolve()
        if memory_root.exists():
            for path in sorted(memory_root.rglob("*")):
                if not path.is_file() or path.name == self.vector_rebuild_marker.name:
                    continue
                resolved = path.resolve()
                try:
                    relative = resolved.relative_to(self.data_root).as_posix()
                except ValueError:
                    continue
                if resolved not in seen:
                    yield relative, resolved

    def _read_data_file(self, relative: str, path: Path) -> bytes:
        if relative == "graphbase/knowledge_base.json":
            graph = _read_json_file(path, {})
            if isinstance(graph, dict):
                graph.pop("semantic_facts", None)
                return _json_bytes(graph)
        if path.suffix.lower() == ".db":
            try:
                return _sqlite_snapshot(path)
            except sqlite3.DatabaseError:
                return path.read_bytes()
        return path.read_bytes()

    def _collect_portable_files(self) -> Tuple[Dict[str, bytes], Dict[str, Any]]:
        files: Dict[str, bytes] = {}
        profiles = self._portable_profiles()
        function_package_root = (self.data_root / "function_packages").resolve()
        for profile in profiles:
            package_id = str(profile.get("function_package_id") or "").strip()
            if not package_id:
                continue
            safe_package_id = _safe_package_id(package_id)
            package_dir = (function_package_root / safe_package_id).resolve()
            try:
                package_dir.relative_to(function_package_root)
            except ValueError:
                profile["function_package_id"] = ""
                continue
            if not (package_dir / "package.json").is_file():
                profile["function_package_id"] = ""
                continue
            for path in sorted(package_dir.rglob("*")):
                if not path.is_file() or "__pycache__" in path.parts or path.suffix.lower() in {".pyc", ".pyo"}:
                    continue
                resolved = path.resolve()
                try:
                    relative = resolved.relative_to(package_dir).as_posix()
                except ValueError:
                    continue
                self._add_file(
                    files,
                    f"roles/function_packages/{safe_package_id}/{relative}",
                    resolved.read_bytes(),
                )

        files["roles/profiles.json"] = _json_bytes(profiles)

        for relative, path in self._iter_memory_files():
            data = self._read_data_file(relative, path)
            self._add_file(files, f"memory/{relative}", data)
        files.setdefault("memory/graphbase/knowledge_base.json", _json_bytes({}))

        for profile in profiles:
            agent_id = str(profile.get("id") or "")
            safe_id = _safe_role_id(agent_id)
            role_dir = (self.role_root / safe_id).resolve()
            try:
                role_dir.relative_to(self.role_root)
            except ValueError:
                continue
            for filename in _ROLE_ROOT_FILES:
                path = role_dir / filename
                if path.is_file():
                    self._add_file(files, f"roles/workspaces/{safe_id}/{filename}", path.read_bytes())
            skills_root = role_dir / "skills"
            if skills_root.is_dir():
                for path in sorted(skills_root.rglob("*")):
                    if not path.is_file():
                        continue
                    resolved = path.resolve()
                    try:
                        relative = resolved.relative_to(skills_root.resolve()).as_posix()
                    except ValueError:
                        continue
                    self._add_file(files, f"roles/workspaces/{safe_id}/skills/{relative}", resolved.read_bytes())

            if str(profile.get("avatar_type") or "").lower() == "upload":
                avatar_name = Path(str(profile.get("avatar_value") or "")).name
                avatar_path = (self.avatar_upload_root / avatar_name).resolve()
                try:
                    avatar_path.relative_to(self.avatar_upload_root.resolve())
                except ValueError:
                    continue
                if avatar_path.is_file():
                    self._add_file(files, f"roles/avatars/{avatar_name}", avatar_path.read_bytes())

        memory_count = sum(1 for name in files if name.startswith("memory/"))
        return files, {
            "role_count": len(profiles),
            "memory_file_count": memory_count,
        }

    @staticmethod
    def _add_file(files: Dict[str, bytes], name: str, data: bytes) -> None:
        safe_name = _safe_archive_path(name)
        if len(data) > MAX_SINGLE_FILE_BYTES:
            raise PortableBackupError(f"单个备份条目过大：{safe_name}")
        files[safe_name] = data

    def _build_manifest(self, files: Mapping[str, bytes], summary: Mapping[str, Any]) -> Dict[str, Any]:
        status = self.status()
        entries = [
            {"path": name, "size": len(data), "sha256": _sha256(data)}
            for name, data in sorted(files.items())
        ]
        return {
            "format": BACKUP_FORMAT,
            "format_version": BACKUP_VERSION,
            "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "summary": dict(summary),
            "includes": status["includes"],
            "excludes": status["excludes"],
            "files": entries,
        }

    def _read_and_validate_archive(self, payload: bytes) -> Tuple[Dict[str, bytes], Dict[str, Any]]:
        try:
            archive = zipfile.ZipFile(io.BytesIO(payload), "r")
        except (OSError, zipfile.BadZipFile) as exc:
            raise PortableBackupError("文件不是有效的 Chaco 备份") from exc

        with archive:
            infos = archive.infolist()
            if len(infos) > MAX_ARCHIVE_FILES:
                raise PortableBackupError("备份文件条目过多")
            total_size = sum(max(0, info.file_size) for info in infos)
            if total_size > MAX_UNCOMPRESSED_BYTES:
                raise PortableBackupError("备份解压后超过 512 MB")
            for info in infos:
                _safe_archive_path(info.filename)
                if info.file_size > MAX_SINGLE_FILE_BYTES:
                    raise PortableBackupError(f"备份条目过大：{info.filename}")
            names = [info.filename for info in infos]
            if len(names) != len(set(names)):
                raise PortableBackupError("备份包含重复文件名")
            try:
                manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
            except (KeyError, UnicodeDecodeError, TypeError, ValueError) as exc:
                raise PortableBackupError("备份缺少有效 manifest.json") from exc

            if not isinstance(manifest, dict) or manifest.get("format") != BACKUP_FORMAT:
                raise PortableBackupError("备份格式不受支持")
            if int(manifest.get("format_version") or 0) != BACKUP_VERSION:
                raise PortableBackupError("备份版本不受支持")
            entries = manifest.get("files")
            if not isinstance(entries, list):
                raise PortableBackupError("备份清单损坏")

            archive_names = {info.filename for info in infos if not info.is_dir()}
            expected_names = {"manifest.json"}
            files: Dict[str, bytes] = {}
            for entry in entries:
                if not isinstance(entry, dict):
                    raise PortableBackupError("备份清单条目损坏")
                name = _safe_archive_path(entry.get("path"))
                if name in files:
                    raise PortableBackupError(f"备份包含重复条目：{name}")
                expected_names.add(name)
                try:
                    data = archive.read(name)
                except KeyError as exc:
                    raise PortableBackupError(f"备份缺少文件：{name}") from exc
                if len(data) != int(entry.get("size") or -1) or _sha256(data) != str(entry.get("sha256") or ""):
                    raise PortableBackupError(f"备份文件校验失败：{name}")
                files[name] = data

            if archive_names != expected_names:
                raise PortableBackupError("备份包含未登记文件")
            self._validate_domain_payload(files)
            return files, manifest

    def _validate_domain_payload(self, files: Mapping[str, bytes]) -> None:
        required = {"roles/profiles.json", "memory/graphbase/knowledge_base.json"}
        missing = sorted(required - set(files))
        if missing:
            raise PortableBackupError(f"备份缺少必要资料：{', '.join(missing)}")
        try:
            profiles = json.loads(files["roles/profiles.json"].decode("utf-8"))
            graph = json.loads(files["memory/graphbase/knowledge_base.json"].decode("utf-8"))
        except (UnicodeDecodeError, TypeError, ValueError) as exc:
            raise PortableBackupError("角色或记忆主文件不是有效 JSON") from exc
        if not isinstance(profiles, list) or not isinstance(graph, dict):
            raise PortableBackupError("角色或记忆主文件结构错误")
        seen = set()
        safe_seen = set()
        package_ids = set()
        for profile in profiles:
            if not isinstance(profile, dict):
                raise PortableBackupError("角色配置结构错误")
            agent_id = str(profile.get("id") or "").strip()
            if not agent_id or not str(profile.get("name") or "").strip() or agent_id in seen:
                raise PortableBackupError("角色配置缺少名称、ID 重复或为空")
            safe_id = _safe_role_id(agent_id)
            if safe_id in safe_seen:
                raise PortableBackupError("角色 ID 在文件系统中发生冲突")
            seen.add(agent_id)
            safe_seen.add(safe_id)
            package_id = str(profile.get("function_package_id") or "").strip()
            if package_id:
                package_ids.add(_safe_package_id(package_id))
        for name in files:
            if name.startswith("roles/workspaces/"):
                parts = PurePosixPath(name).parts
                if len(parts) < 4 or parts[2] not in {_safe_role_id(value) for value in seen}:
                    raise PortableBackupError(f"备份包含未知角色目录：{name}")
            elif name.startswith("roles/function_packages/"):
                parts = PurePosixPath(name).parts
                if len(parts) < 4 or parts[2] not in package_ids:
                    raise PortableBackupError(f"备份包含未绑定的功能包：{name}")

        for name, data in files.items():
            if name.startswith("memory/") and name.endswith(".json"):
                try:
                    json.loads(data.decode("utf-8"))
                except (UnicodeDecodeError, TypeError, ValueError) as exc:
                    raise PortableBackupError(f"记忆 JSON 损坏：{name}") from exc
            if name.startswith("memory/") and name.endswith(".db"):
                self._validate_sqlite_bytes(name, data)

    @staticmethod
    def _validate_sqlite_bytes(name: str, data: bytes) -> None:
        with tempfile.TemporaryDirectory(prefix="chaco-validate-sqlite-") as temp_dir:
            path = Path(temp_dir) / "database.db"
            path.write_bytes(data)
            try:
                conn = sqlite3.connect(str(path))
                try:
                    result = conn.execute("PRAGMA integrity_check").fetchone()
                finally:
                    conn.close()
            except sqlite3.DatabaseError as exc:
                raise PortableBackupError(f"SQLite 记忆文件损坏：{name}") from exc
            if not result or str(result[0]).lower() != "ok":
                raise PortableBackupError(f"SQLite 记忆文件完整性检查失败：{name}")

    def _apply_files(self, files: Mapping[str, bytes]) -> Dict[str, int]:
        profiles = json.loads(files["roles/profiles.json"].decode("utf-8"))
        profile_ids = {_safe_role_id(item.get("id")) for item in profiles}
        package_ids = {
            _safe_package_id(item.get("function_package_id"))
            for item in profiles
            if str(item.get("function_package_id") or "").strip()
        }

        expected_memory = {
            name[len("memory/") :]
            for name in files
            if name.startswith("memory/")
        }
        for relative, path in list(self._iter_memory_files()):
            if relative not in expected_memory:
                try:
                    path.unlink()
                except OSError:
                    pass
        for relative in _MEMORY_FIXED_FILES:
            target = self.data_root / relative
            if relative not in expected_memory and target.exists():
                try:
                    target.unlink()
                except OSError:
                    pass
        for suffix in ("-wal", "-shm"):
            for relative in ("chat_history.db",):
                sidecar = Path(str(self.data_root / relative) + suffix)
                try:
                    sidecar.unlink()
                except OSError:
                    pass

        memory_count = 0
        for name, data in files.items():
            if not name.startswith("memory/"):
                continue
            relative = name[len("memory/") :]
            target = (self.data_root / Path(relative)).resolve()
            try:
                target.relative_to(self.data_root)
            except ValueError as exc:
                raise PortableBackupError(f"记忆路径越界：{relative}") from exc
            _atomic_write(target, data)
            memory_count += 1

        for name, data in files.items():
            if not name.startswith("roles/avatars/"):
                continue
            filename = Path(name).name
            target = (self.avatar_upload_root / filename).resolve()
            try:
                target.relative_to(self.avatar_upload_root.resolve())
            except ValueError as exc:
                raise PortableBackupError("头像路径越界") from exc
            _atomic_write(target, data)

        # Skills are part of the role definition.  Replace only this durable
        # subdirectory; materials/work/results are intentionally untouched.
        for safe_id in profile_ids:
            skills_dir = (self.role_root / safe_id / "skills").resolve()
            try:
                skills_dir.relative_to(self.role_root)
            except ValueError as exc:
                raise PortableBackupError("角色 Skills 路径越界") from exc
            if skills_dir.exists():
                shutil.rmtree(skills_dir)
            skills_dir.mkdir(parents=True, exist_ok=True)
            role_dir = (self.role_root / safe_id).resolve()
            present_root_files = {
                PurePosixPath(name).parts[3]
                for name in files
                if name.startswith(f"roles/workspaces/{safe_id}/")
                and len(PurePosixPath(name).parts) == 4
            }
            for filename in _ROLE_ROOT_FILES:
                path = role_dir / filename
                if filename not in present_root_files and path.exists():
                    try:
                        path.unlink()
                    except OSError:
                        pass

        function_package_root = (self.data_root / "function_packages").resolve()
        for package_id in package_ids:
            package_dir = (function_package_root / package_id).resolve()
            try:
                package_dir.relative_to(function_package_root)
            except ValueError as exc:
                raise PortableBackupError("功能包路径越界") from exc
            if package_dir.exists():
                shutil.rmtree(package_dir)
            package_dir.mkdir(parents=True, exist_ok=True)

        for name, data in files.items():
            if not name.startswith("roles/workspaces/"):
                continue
            parts = PurePosixPath(name).parts
            safe_id = parts[2]
            relative_parts = parts[3:]
            if safe_id not in profile_ids:
                raise PortableBackupError(f"未知角色目录：{safe_id}")
            if not relative_parts or not (
                relative_parts[0] in _ROLE_ROOT_FILES or relative_parts[0] == "skills"
            ):
                raise PortableBackupError(f"角色文件不在允许范围：{name}")
            target = (self.role_root / safe_id).joinpath(*relative_parts).resolve()
            role_dir = (self.role_root / safe_id).resolve()
            try:
                target.relative_to(role_dir)
            except ValueError as exc:
                raise PortableBackupError(f"角色文件路径越界：{name}") from exc
            _atomic_write(target, data)

        for name, data in files.items():
            if not name.startswith("roles/function_packages/"):
                continue
            parts = PurePosixPath(name).parts
            package_id = parts[2]
            if package_id not in package_ids or len(parts) < 4:
                raise PortableBackupError(f"未知功能包目录：{name}")
            target = (function_package_root / package_id).joinpath(*parts[3:]).resolve()
            package_dir = (function_package_root / package_id).resolve()
            try:
                target.relative_to(package_dir)
            except ValueError as exc:
                raise PortableBackupError(f"功能包文件路径越界：{name}") from exc
            _atomic_write(target, data)

        # Store path-neutral profiles.  Normal access formats destination paths
        # from the canonical role root, so the archive works on another PC.
        sanitized_profiles = [_sanitize_profile(item) for item in profiles]
        _atomic_write(self.agents_file, _json_bytes(sanitized_profiles))
        return {"role_count": len(sanitized_profiles), "memory_file_count": memory_count}

    def _mark_vector_rebuild_required(self) -> None:
        _atomic_write(
            self.vector_rebuild_marker,
            _json_bytes(
                {
                    "required": True,
                    "requested_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                    "reason": "portable_backup_import",
                }
            ),
        )

    @staticmethod
    def _refresh_runtime_state() -> None:
        try:
            from server.app.core_tool.core.tinydb_util import db_manager
            from tinydb import TinyDB

            # TinyDB table objects retain query caches, so replacing the JSON
            # file must also rebind each table in the running process.
            with db_manager.lock:
                try:
                    db_manager.db.close()
                except Exception:
                    pass
                db_manager.db = TinyDB(db_manager.db_file)
                db_manager.entities = db_manager.db.table("entities")
                db_manager.relationships = db_manager.db.table("relationships")
                db_manager.attributes = db_manager.db.table("attributes")
                db_manager.memory_facts = db_manager.db.table("memory_facts")
                db_manager._cache_clear()
                with db_manager._memory_fact_index_lock:
                    db_manager._memory_fact_slot_index = None
                    db_manager._memory_fact_slot_doc_keys = {}
                    db_manager._memory_fact_exact_index = None
                    db_manager._memory_fact_hash_index = None
                    db_manager._memory_fact_entity_ref_index = None
                    db_manager._memory_fact_bigram_index = None
                    db_manager._memory_fact_search_doc_state = {}
                    db_manager._memory_fact_search_rows = {}
                db_manager._defer_memory_fact_vector_sync = False
                db_manager._deferred_memory_fact_vector_upserts.clear()
                db_manager._deferred_memory_fact_vector_deletes.clear()
        except Exception:
            pass
        try:
            from server.app.core_tool.core.main_manager.id_manager import id_manager

            id_manager.reload_from_disk()
        except Exception:
            pass
        try:
            from server.app.core_tool.core.main_manager.memory_vector_warmup import (
                memory_vector_warmup_service,
            )

            memory_vector_warmup_service.start(force=True)
        except Exception:
            pass

    def _save_rollback(self, payload: bytes) -> str:
        self.rollback_root.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        target = self.rollback_root / f"before-import-{timestamp}.chaco-backup"
        _atomic_write(target, payload)
        existing = sorted(self.rollback_root.glob("before-import-*.chaco-backup"), key=lambda item: item.stat().st_mtime)
        for old in existing[:-3]:
            try:
                old.unlink()
            except OSError:
                pass
        return str(target)


portable_backup_service = PortableBackupService()

