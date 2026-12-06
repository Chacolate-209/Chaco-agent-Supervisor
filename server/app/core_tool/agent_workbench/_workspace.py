from __future__ import annotations

import logging
import os
import re
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from server.app.core_tool.agent_workbench._chaco import (
    ensure_chaco_layout,
    write_role_documents,
)
from server.app.core_tool.core.global_params import CHACO_AGENT_DIR, CHACO_DATA_PATH
from server.app.core_tool.core.task_io import normalize_text_list
from server.app.core_tool.file.exchange_zone import store_exchange_files

logger = logging.getLogger("AgentWorkbenchService")

class WorkspaceMixin:
    def list_profile_results(self, agent_id: str) -> Dict[str, Any]:
        profile = self._get_profile(agent_id)
        if not profile:
            raise ValueError("智能体不存在")
        dirs = self._ensure_profile_workspace(profile)
        files = self._list_files_under(dirs["results_dir"])
        return {
            "success": True,
            "agent_id": str(profile.get("id") or agent_id),
            "results_dir": str(dirs["results_dir"]),
            "workspace_root": str(dirs["workspace_root"]),
            "files": files,
        }

    def import_profile_materials(
        self,
        agent_id: str,
        files: Any,
        *,
        inbox: bool = False,
    ) -> Dict[str, Any]:
        profile = self._get_profile(agent_id)
        if not profile:
            raise ValueError("智能体不存在")
        dirs = self._ensure_profile_workspace(profile)
        materials_dir = dirs["materials_dir"]
        target_dir = materials_dir / "inbox" if inbox else materials_dir
        file_list = files.getlist("files") if hasattr(files, "getlist") else []
        if not file_list and hasattr(files, "items"):
            try:
                file_list = [item for _, item in files.items(multi=True)]
            except TypeError:
                file_list = list(files.values())
        if not file_list and not hasattr(files, "getlist"):
            file_list = list(files.values())
        if not file_list:
            raise ValueError("missing files")

        imported: List[Dict[str, Any]] = []
        invalid_files: List[str] = []
        for file_storage in file_list:
            raw_name = str(getattr(file_storage, "filename", "") or "").strip()
            if not raw_name:
                invalid_files.append("")
                continue
            safe_name = self._safe_filename(raw_name)
            target = self._unique_child_path(target_dir, safe_name)
            data = file_storage.read()
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            stat = target.stat()
            imported.append(
                {
                    "path": target.relative_to(materials_dir).as_posix(),
                    "workspace_path": f"materials/{target.relative_to(materials_dir).as_posix()}",
                    "name": target.name,
                    "size": stat.st_size,
                    "updated_at": datetime.fromtimestamp(stat.st_mtime).astimezone().isoformat(timespec="seconds"),
                }
            )
        return {
            "success": bool(imported),
            "agent_id": str(profile.get("id") or agent_id),
            "materials_dir": str(materials_dir),
            "inbox": bool(inbox),
            "imported": imported,
            "imported_count": len(imported),
            "invalid_files": invalid_files,
        }

    def cleanup_expired_inbox_files(
        self,
        *,
        retention_days: Optional[int] = None,
        now_ts: Optional[float] = None,
    ) -> Dict[str, Any]:
        days = self._safe_positive_int(
            retention_days if retention_days is not None else os.getenv("CHACO_AGENT_INBOX_RETENTION_DAYS"),
            self.DEFAULT_INBOX_RETENTION_DAYS,
        )
        cutoff = float(now_ts if now_ts is not None else time.time()) - days * 86400
        agent_root = Path(CHACO_AGENT_DIR).resolve()
        if not agent_root.exists():
            return {
                "success": True,
                "retention_days": days,
                "scanned_count": 0,
                "deleted_count": 0,
                "failed_count": 0,
                "deleted": [],
                "failed": [],
            }

        scanned = 0
        deleted: List[str] = []
        failed: List[Dict[str, str]] = []
        for inbox_dir in agent_root.glob("*/materials/inbox"):
            if not inbox_dir.is_dir():
                continue
            try:
                inbox_dir.resolve().relative_to(agent_root)
            except Exception:
                continue
            for path in inbox_dir.rglob("*"):
                if not path.is_file():
                    continue
                scanned += 1
                try:
                    stat = path.stat()
                    if stat.st_mtime > cutoff:
                        continue
                    relative = path.resolve().relative_to(agent_root).as_posix()
                    path.unlink()
                    deleted.append(relative)
                except Exception as exc:
                    failed.append({"path": str(path), "error": str(exc)})
            self._remove_empty_inbox_subdirs(inbox_dir)

        return {
            "success": True,
            "retention_days": days,
            "scanned_count": scanned,
            "deleted_count": len(deleted),
            "failed_count": len(failed),
            "deleted": deleted[:100],
            "failed": failed[:50],
        }

    def start_inbox_cleanup_scheduler(self, *, interval_seconds: Optional[float] = None) -> Dict[str, Any]:
        interval = interval_seconds
        if interval is None:
            try:
                interval = float(os.getenv("CHACO_AGENT_INBOX_CLEANUP_INTERVAL_SECONDS") or "")
            except Exception:
                interval = None
        if not interval or interval <= 0:
            interval = float(self.DEFAULT_INBOX_CLEANUP_INTERVAL_SECONDS)
        interval = max(300.0, float(interval))
        self._inbox_cleanup_interval_seconds = interval
        if self._inbox_cleanup_thread is not None and self._inbox_cleanup_thread.is_alive():
            return {"success": True, "running": True, "interval_seconds": interval}
        self._inbox_cleanup_stop.clear()
        self._inbox_cleanup_thread = threading.Thread(
            target=self._inbox_cleanup_loop,
            name="agent-workbench-inbox-cleanup",
            daemon=True,
        )
        self._inbox_cleanup_thread.start()
        return {"success": True, "running": True, "interval_seconds": interval}

    def stop_inbox_cleanup_scheduler(self) -> Dict[str, Any]:
        thread = self._inbox_cleanup_thread
        if thread is None:
            return {"success": True, "running": False}
        self._inbox_cleanup_stop.set()
        thread.join(timeout=2)
        return {"success": True, "running": thread.is_alive()}

    def submit_profile_results(self, agent_id: str, paths: Any) -> Dict[str, Any]:
        profile = self._get_profile(agent_id)
        if not profile:
            raise ValueError("智能体不存在")
        dirs = self._ensure_profile_workspace(profile)
        results_dir = dirs["results_dir"]
        selected = normalize_text_list(paths)
        if not selected:
            raise ValueError("missing result paths")

        submitted: List[Dict[str, Any]] = []
        invalid_paths: List[str] = []
        selected_sources: List[Path] = []

        for raw in selected:
            try:
                source = self._resolve_result_path(results_dir, raw)
                if not source.exists() or not source.is_file():
                    invalid_paths.append(str(raw))
                    continue
                selected_sources.append(source)
                submitted_item = {
                    "source": source.relative_to(results_dir).as_posix(),
                    "name": source.name,
                    "size": source.stat().st_size,
                }
                submitted.append(submitted_item)
            except Exception:
                invalid_paths.append(str(raw))

        exchange: Dict[str, Any] = {}
        if selected_sources:
            recent_runs = self.list_runs(agent_id=str(profile.get("id") or agent_id), limit=60)
            latest_run = self._match_result_source_run(selected_sources, recent_runs)
            task_title = str(
                latest_run.get("user_message")
                or latest_run.get("task")
                or latest_run.get("task_goal_title")
                or f"{str(profile.get('name') or 'Workbench 角色')}交付"
            ).strip()
            exchange = store_exchange_files(
                selected_sources,
                source=f"workbench:{str(profile.get('name') or agent_id)}",
                note=task_title,
            )
        return {
            "success": bool(exchange.get("success")),
            "agent_id": str(profile.get("id") or agent_id),
            "submitted": [
                {"name": item.get("name"), "path": item.get("path"), "size": item.get("size")}
                for item in (exchange.get("files") or [])
            ],
            "submitted_count": len(exchange.get("files") or []),
            "invalid_paths": [*invalid_paths, *(exchange.get("invalid_paths") or [])],
            "exchange_batch": str(exchange.get("batch_id") or ""),
            "exchange_dir": str(exchange.get("dir") or ""),
            "message": str(exchange.get("message") or ""),
        }

    @staticmethod
    def _match_result_source_run(sources: List[Path], runs: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Match result files to the run that actually produced them.

        A user may run a later validation turn before submitting an older
        result.  Using the latest run unconditionally would then attach the
        wrong task title and run id to the warehouse delivery.
        """
        if not runs:
            return {}
        try:
            file_timestamp = min(source.stat().st_mtime for source in sources)
        except OSError:
            return dict(runs[0])

        def _timestamp(value: Any) -> Optional[float]:
            text = str(value or "").strip()
            if not text:
                return None
            try:
                return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
            except (TypeError, ValueError):
                return None

        matches: List[Tuple[float, Dict[str, Any]]] = []
        for run in runs:
            if not isinstance(run, dict):
                continue
            started = _timestamp(run.get("started_at") or run.get("created_at"))
            finished = _timestamp(run.get("finished_at") or run.get("updated_at"))
            if started is None:
                continue
            upper = (finished if finished is not None else started) + 120.0
            if started - 5.0 <= file_timestamp <= upper:
                matches.append((started, run))
        if matches:
            matches.sort(key=lambda item: item[0], reverse=True)
            return dict(matches[0][1])
        return dict(runs[0])

    def reveal_profile_path(self, agent_id: str, path_kind: str = "root", path: str = "") -> Dict[str, Any]:
        profile = self._get_profile(agent_id)
        if not profile:
            raise ValueError("智能体不存在")
        dirs = self._ensure_profile_workspace(profile)
        target = self._resolve_profile_visible_path(dirs, path_kind, path)
        self._reveal_local_path(target)
        return {"success": True, "revealed": str(target)}

    def open_profile_result(self, agent_id: str, path: str) -> Dict[str, Any]:
        profile = self._get_profile(agent_id)
        if not profile:
            raise ValueError("智能体不存在")
        dirs = self._ensure_profile_workspace(profile)
        target = self._resolve_result_path(dirs["results_dir"], path)
        if not target.exists() or not target.is_file():
            raise ValueError("result file not found")
        self._open_local_path(target)
        return {"success": True, "opened": target.relative_to(dirs["results_dir"]).as_posix()}

    def _ensure_run_workspace(
        self,
        profile: Dict[str, Any],
        *,
        task_goals: Optional[List[Dict[str, Any]]] = None,
        task_goal: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Resolve the one filesystem layout shared by every run of this role.

        A conversation, task module or selected CLI is only an execution
        context and must not create a second workspace.
        """
        role_workspace = self._ensure_profile_workspace(profile)
        dirs = {
            **role_workspace,
            "file_system_read_paths": list(self.DEFAULT_FILE_READ_PATHS),
            "file_system_write_paths": list(self.DEFAULT_FILE_WRITE_PATHS),
        }
        schedule = profile.get("schedule") if isinstance(profile.get("schedule"), dict) else {}
        warehouse_scope = str(schedule.get("warehouse_scope") or "").strip().strip("/\\")
        if warehouse_scope or str(profile.get("result_archive_root") or "") == "weekly_reports":
            warehouse_root = Path(CHACO_DATA_PATH).resolve()
            source_root = (warehouse_root / warehouse_scope).resolve() if warehouse_scope else warehouse_root
            try:
                source_root.relative_to(warehouse_root)
            except ValueError:
                source_root = warehouse_root
            dirs["warehouse_source_paths"] = [str(source_root)]
        memory_paths = self._ensure_agent_memory_files(dirs.get("workspace_root"))
        dirs.update(memory_paths)
        return dirs

    def _ensure_agent_memory_files(self, workspace_root: Any) -> Dict[str, str]:
        """Ensure the canonical role-global memory files."""
        root = Path(str(workspace_root or "")).expanduser()
        if not str(root):
            return {}
        try:
            from server.app.core_tool.agent_workbench._role_context import ensure_role_memory_files

            return ensure_role_memory_files(root)
        except Exception:
            logger.exception("failed to ensure role memory files")
            return {}

    def _write_role_definition_file(self, profile: Dict[str, Any]) -> str:
        """Ensure ``.chaco/persona.md`` exists; never overwrite user edits."""
        dirs = self._ensure_profile_workspace(profile)
        return str(dirs.get("persona_path") or "")

    def _sync_role_documents(self, profile: Dict[str, Any]) -> Dict[str, str]:
        """Overwrite persona/rules from the role config on an explicit save."""
        dirs = self._ensure_profile_workspace(profile)
        root = str(dirs.get("workspace_root") or "")
        if not root:
            return {}
        return write_role_documents(root, profile)

    def _write_legacy_role_markdown(self, profile: Dict[str, Any]) -> str:
        """Unused legacy ROLE.md writer (kept out of the new .chaco layout)."""
        dirs = self._ensure_profile_workspace(profile)
        root = Path(str(dirs.get("workspace_root") or "")).expanduser()
        if not str(root):
            return ""
        path = root / "ROLE.md"
        name = str(profile.get("name") or "角色").strip() or "角色"
        goal = str(profile.get("core_goal") or profile.get("task_template") or "").strip()
        persona = str(profile.get("persona") or "").strip()
        system_prompt = str(profile.get("system_prompt") or "").strip()
        content = [f"# {name}", "", "## 任务目标", goal or "尚未设置。", "", "## 角色设定", persona or "按专业助手执行。"]
        allowed_cli = [str(item).strip() for item in profile.get("allowed_cli_providers") or [] if str(item).strip()]
        default_cli = str(profile.get("cli_provider") or "").strip()
        content.extend(
            [
                "",
                "## 执行载体",
                f"- 可用 CLI：{', '.join(allowed_cli) if allowed_cli else '尚未配置'}",
                f"- 默认 CLI：{default_cli or '尚未配置'}",
            ]
        )
        task_goals = profile.get("task_goals") if isinstance(profile.get("task_goals"), list) else []
        if task_goals:
            content.extend(["", "## 任务模块"])
            for item in task_goals:
                if not isinstance(item, dict):
                    continue
                title = str(item.get("title") or item.get("id") or "任务模块").strip()
                module_goal = str(item.get("goal") or item.get("description") or "").strip()
                guidance = str(item.get("guidance") or "").strip()
                content.append(f"### {title}")
                if module_goal:
                    content.append(module_goal)
                if guidance:
                    content.extend(["", "执行指导：" + guidance])
        if system_prompt:
            content.extend(["", "## 补充提示", system_prompt])
        content.extend([
            "",
            "## 使用说明",
            "本文件由角色配置维护。执行任务时应遵循它，但不要把日常过程记录写入本文件。",
        ])
        try:
            path.write_text("\n".join(content).strip() + "\n", encoding="utf-8")
            return str(path)
        except Exception:
            logger.exception("failed to write role definition")
            return ""

    def _build_materials_inventory_block(
        self,
        dirs: Dict[str, Any],
        *,
        limit: int = 24,
    ) -> str:
        """List materials available to the processor (paths relative to materials root)."""
        materials_dir = Path(str((dirs or {}).get("materials_dir") or "")).expanduser()
        try:
            materials_dir = materials_dir.resolve()
        except Exception:
            return ""
        if not materials_dir.exists() or not materials_dir.is_dir():
            return "本轮可用资料（materials/）：\n- （资料目录为空或尚不存在）"

        files = [p for p in materials_dir.rglob("*") if p.is_file()]
        files.sort(key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True)
        if not files:
            return "本轮可用资料（materials/）：\n- （暂无文件；用户可通过工作台导入资料）"

        lines = [
            "本轮可用资料（materials/，已放入处理器可读范围；请优先用 file_system 读取）：",
        ]
        for path in files[: max(1, int(limit or 24))]:
            try:
                rel_mat = path.relative_to(materials_dir).as_posix()
            except Exception:
                rel_mat = path.name
            size = 0
            try:
                size = int(path.stat().st_size)
            except Exception:
                size = 0
            tool_path = f"materials/{rel_mat}"
            lines.append(f"- {tool_path} ({size} bytes)")
        leftover = len(files) - max(1, int(limit or 24))
        if leftover > 0:
            lines.append(f"- … 另有 {leftover} 个文件未列出，可用 list_files 查看 materials/")
        return "\n".join(lines)

    @staticmethod
    def _remove_empty_inbox_subdirs(inbox_dir: Path) -> None:
        try:
            children = sorted(
                [path for path in inbox_dir.rglob("*") if path.is_dir()],
                key=lambda path: len(path.parts),
                reverse=True,
            )
            for child in children:
                try:
                    child.rmdir()
                except OSError:
                    pass
        except Exception:
            return

    def _profile_workspace_root(self, profile: Dict[str, Any]) -> Path:
        """The one workspace this role owns.

        A user-chosen ``workspace_dir`` wins; roles created before that option
        keep the managed ``data/chaco/agent/<id>`` fallback until they are
        edited.
        """
        custom = str(profile.get("workspace_dir") or "").strip()
        if custom:
            return Path(custom).expanduser().resolve()
        agent_id = str(profile.get("id") or "").strip() or f"agent-{int(time.time() * 1000)}"
        return self._agent_workspace_root(agent_id)

    def _ensure_profile_workspace(self, profile: Dict[str, Any]) -> Dict[str, Path]:
        workspace_root = self._profile_workspace_root(profile)
        workspace_root.mkdir(parents=True, exist_ok=True)
        chaco = ensure_chaco_layout(workspace_root, profile)
        chaco_root = chaco["chaco_root"]
        memory_paths = self._ensure_agent_memory_files(chaco_root)
        return {
            "workspace_root": workspace_root,
            "chaco_root": chaco_root,
            "persona_path": chaco["persona_path"],
            "rules_path": chaco["rules_path"],
            "session_path": chaco["session_path"],
            "runtime_skills_root": "",
            "materials_dir": chaco["files_dir"],
            "work_dir": chaco["work_dir"],
            "results_dir": chaco["results_dir"],
            **memory_paths,
        }

    def _write_task_brief_file(self, profile: Dict[str, Any]) -> str:
        """Task briefs are part of persona.md now; nothing to write separately."""
        return ""

    def _agent_workspace_root(self, agent_id: str) -> Path:
        safe_id = self._safe_agent_id(agent_id)
        root = Path(CHACO_AGENT_DIR).resolve()
        workspace_root = (root / safe_id).resolve()
        try:
            workspace_root.relative_to(root)
        except Exception:
            raise ValueError("invalid agent workspace")
        return workspace_root

    @staticmethod
    def _safe_agent_id(agent_id: str) -> str:
        text = str(agent_id or "").strip()
        text = re.sub(r"[^A-Za-z0-9_.-]+", "-", text).strip(".-")
        return text or f"agent-{int(time.time() * 1000)}"

    @staticmethod
    def _safe_filename(value: Any, *, fallback: str = "material") -> str:
        text = Path(str(value or "").replace("\\", "/")).name.strip()
        text = re.sub(r"[\x00-\x1f<>:\"/\\|?*]+", "_", text).strip(" ._")
        return text or fallback

    @staticmethod
    def _unique_child_path(parent: Path, filename: str) -> Path:
        safe_name = WorkspaceMixin._safe_filename(filename)
        stem = Path(safe_name).stem or "material"
        suffix = Path(safe_name).suffix
        candidate = (parent / safe_name).resolve()
        parent_resolved = parent.resolve()
        try:
            candidate.relative_to(parent_resolved)
        except Exception:
            raise ValueError("invalid material file name")
        if not candidate.exists():
            return candidate
        timestamp = time.strftime("%Y%m%d-%H%M%S")
        for index in range(1, 1000):
            next_name = f"{stem}_{timestamp}_{index}{suffix}"
            candidate = (parent / next_name).resolve()
            try:
                candidate.relative_to(parent_resolved)
            except Exception:
                raise ValueError("invalid material file name")
            if not candidate.exists():
                return candidate
        raise ValueError("cannot allocate material file path")

    def _list_files_under(self, root: Path) -> List[Dict[str, Any]]:
        root = root.resolve()
        items: List[Dict[str, Any]] = []
        if not root.exists():
            return items
        for path in root.rglob("*"):
            if not path.is_file():
                continue
            try:
                rel_path = path.resolve().relative_to(root).as_posix()
            except Exception:
                continue
            stat = path.stat()
            items.append(
                {
                    "path": rel_path,
                    "name": path.name,
                    "size": stat.st_size,
                    "updated_at": datetime.fromtimestamp(stat.st_mtime).astimezone().isoformat(timespec="seconds"),
                    "preview": self._safe_read_preview(path),
                }
            )
        items.sort(key=lambda item: str(item.get("updated_at") or ""), reverse=True)
        return items

    def _resolve_result_path(self, results_dir: Path, path_text: str) -> Path:
        raw = str(path_text or "").strip().replace("\\", "/")
        if not raw:
            raise ValueError("missing result path")
        target = (results_dir / raw.lstrip("/")).resolve()
        try:
            target.relative_to(results_dir.resolve())
        except Exception:
            raise ValueError("result path must stay inside results directory")
        return target

    def _resolve_profile_visible_path(self, dirs: Dict[str, Path], path_kind: str, path: str = "") -> Path:
        key = str(path_kind or "root").strip().lower()
        base_map = {
            "root": dirs["workspace_root"],
            "workspace": dirs["workspace_root"],
            "chaco": dirs.get("chaco_root") or (dirs["workspace_root"] / ".chaco"),
            "materials": dirs["materials_dir"],
            "work": dirs["work_dir"],
            "results": dirs["results_dir"],
        }
        base = base_map.get(key)
        if base is None:
            raise ValueError("invalid path kind")
        raw = str(path or "").strip().replace("\\", "/")
        target = (base / raw.lstrip("/")).resolve() if raw else base.resolve()
        try:
            target.relative_to(base.resolve())
        except Exception:
            raise ValueError("path must stay inside selected role directory")
        return target

