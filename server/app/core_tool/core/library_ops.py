"""Managed file-library operations for the home conversation.

The supervisor's ordinary ``file`` tool is deliberately read-only for the
formal library.  This module exposes a narrower, managed path for the one
home conversation: exchange handoff and approved library organization.  It
reuses the warehouse service routines so summaries, vector rows, manual
knowledge entries and trash records stay in sync with the files.
"""

from __future__ import annotations

import json
import re
import secrets
import shutil
import threading
import time
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List

from server.app.core_tool.core.global_params import CHACO_DATA_PATH, CHACO_INTERNAL_DIR
from server.app.core_tool.core.library_policy import is_library_manager_conversation
from server.app.core_tool.file.file_summary_manager import file_summary_manager


_PLAN_TTL_SECONDS = 24 * 60 * 60
_PLAN_MAX_ACTIONS = 50
_PLAN_PATH = Path(CHACO_INTERNAL_DIR).resolve() / "library_manager" / "pending_plan.json"
_PLAN_LOCK = threading.RLock()
_APPROVAL_RE = re.compile(
    r"^(?:(?:好的|可以|好|行|是的|对)\s*)?(?:确认|批准|同意|执行)"
    r"(?:整理|整理方案|方案|执行)?(?:吧|了|呀)?$"
)
_NEGATIVE_MARKERS = ("不要", "不用", "别", "取消", "算了", "先别", "不确认", "不批准", "不同意")


def _chaco_root() -> Path:
    return Path(CHACO_DATA_PATH).resolve()


def _require_manager(conversation_id: object) -> None:
    if not is_library_manager_conversation(conversation_id):
        raise PermissionError("文件库管理仅主页会话可用")


def _normalize_rel_path(value: Any) -> str:
    text = str(value or "").strip().replace("\\", "/")
    text = re.sub(r"/+", "/", text).strip("/")
    if not text:
        raise ValueError("路径不能为空")
    return text


def _canonical_library_path(value: Any, *, allow_root: bool = False) -> str:
    text = _normalize_rel_path(value)
    if text == "library":
        if allow_root:
            return text
        raise ValueError("路径必须指向 library/ 下的文件")
    if not text.startswith("library/"):
        raise ValueError("文件库路径必须使用 library/...")
    parts = text.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise ValueError("路径不合法")
    return text


def _canonical_exchange_path(value: Any) -> str:
    text = _normalize_rel_path(value)
    if text.startswith("exchange/"):
        text = "temp/exchange/" + text[len("exchange/"):]
    if not text.startswith("temp/exchange/"):
        raise ValueError("交换区路径必须使用 exchange/... 或 temp/exchange/...")
    parts = text.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise ValueError("路径不合法")
    return text


def _resolve_library_file(value: Any):
    from server.app.views import workspace as ws

    requested = _canonical_library_path(value)
    abs_path, rel_path = ws._resolve_path_in_chaco(requested, must_exist=True)
    rel_path = str(rel_path).replace("\\", "/")
    if not rel_path.startswith("library/"):
        raise ValueError("路径必须留在 file library 内")
    if not abs_path.is_file():
        raise ValueError(f"不是文件：{rel_path}")
    return rel_path, abs_path


def _resolve_library_dir(value: Any):
    from server.app.views import workspace as ws

    requested = _canonical_library_path(value, allow_root=True)
    abs_dir, rel_path = ws._resolve_path_in_chaco(requested, must_exist=False)
    rel_path = str(rel_path).replace("\\", "/")
    if rel_path != "library" and not rel_path.startswith("library/"):
        raise ValueError("目标目录必须在 file library 内")
    library_root = (_chaco_root() / "library").resolve()
    resolved = abs_dir.resolve()
    if resolved != library_root and library_root not in resolved.parents:
        raise ValueError("目标目录必须在 file library 内")
    if resolved.exists() and not resolved.is_dir():
        raise ValueError(f"目标不是目录：{rel_path}")
    return rel_path, resolved


def _file_signature(abs_path: Path) -> Dict[str, int]:
    stat = abs_path.stat()
    return {"size": int(stat.st_size), "mtime_ns": int(stat.st_mtime_ns)}


def _action_preview(action: Dict[str, Any]) -> str:
    kind = action.get("action")
    source = action.get("path") or ""
    if kind == "move":
        return f"移动：{source} → {action.get('target')}"
    if kind == "rename":
        return f"改名：{source} → {action.get('target')}"
    if kind == "delete":
        return f"删除（进回收站）：{source}"
    if kind == "restore":
        return f"从回收站恢复：{source}（{action.get('trash_id')}）"
    return f"{kind}: {source}"


def _build_plan_actions(raw_actions: Any) -> List[Dict[str, Any]]:
    from server.app.views import workspace as ws

    if isinstance(raw_actions, dict):
        raw_actions = [raw_actions]
    if not isinstance(raw_actions, list) or not raw_actions:
        raise ValueError("actions 必须是非空数组")
    if len(raw_actions) > _PLAN_MAX_ACTIONS:
        raise ValueError(f"一个方案最多 {_PLAN_MAX_ACTIONS} 个动作")

    normalized: List[Dict[str, Any]] = []
    seen_sources: set[str] = set()
    seen_targets: set[str] = set()
    seen_restores: set[str] = set()
    for index, raw in enumerate(raw_actions, 1):
        if not isinstance(raw, dict):
            raise ValueError(f"第 {index} 个动作不是对象")
        action = str(raw.get("action") or "").strip().lower()
        if action == "restore":
            trash_id = str(raw.get("trash_id") or "").strip()
            if not trash_id:
                raise ValueError(f"第 {index} 个动作缺少 trash_id")
            record = _find_library_trash_record(trash_id)
            if not record or not record.get("exists"):
                raise ValueError(f"回收站记录不存在或文件已丢失：{trash_id}")
            trash_key = trash_id.casefold()
            if trash_key in seen_restores:
                raise ValueError(f"同一个回收站文件不能在方案里恢复两次：{trash_id}")
            seen_restores.add(trash_key)
            normalized.append(
                {
                    "action": "restore",
                    "trash_id": trash_id,
                    "path": str(record.get("original_path") or ""),
                    "target": "",
                }
            )
            continue
        source_ref = raw.get("path") or raw.get("source")
        if not source_ref:
            raise ValueError(f"第 {index} 个动作缺少 path")
        rel_path, abs_path = _resolve_library_file(source_ref)
        source_key = rel_path.casefold()
        if source_key in seen_sources:
            raise ValueError(f"同一文件不能在同一个方案里出现两次：{rel_path}")
        seen_sources.add(source_key)
        record: Dict[str, Any] = {
            "action": action,
            "path": rel_path,
            "target": "",
            "stat": _file_signature(abs_path),
        }
        if action == "move":
            to_dir = raw.get("to_dir") or raw.get("to")
            if not to_dir:
                raise ValueError(f"第 {index} 个动作缺少 to_dir")
            dir_rel, _dir_abs = _resolve_library_dir(to_dir)
            target = f"{dir_rel}/{PurePosixPath(rel_path).name}"
            if target.casefold() == rel_path.casefold():
                raise ValueError(f"源和目标相同：{rel_path}")
            target_abs = (_chaco_root() / target).resolve()
            if target_abs.exists():
                raise ValueError(f"目标已存在：{target}")
            record.update({"to_dir": dir_rel, "target": target})
        elif action == "rename":
            new_name = ws._validate_rename_basename(raw.get("new_name") or raw.get("name") or "")
            target = PurePosixPath(rel_path).with_name(new_name).as_posix()
            if target.casefold() == rel_path.casefold():
                raise ValueError(f"源和目标相同：{rel_path}")
            target_abs = (_chaco_root() / target).resolve()
            if target_abs.exists():
                raise ValueError(f"目标已存在：{target}")
            record.update({"new_name": new_name, "target": target})
        elif action == "delete":
            summary = file_summary_manager.get_summary(rel_path) or {}
            if bool(summary.get("retained")):
                raise ValueError(f"文件已标记长期保留，不能删除：{rel_path}")
        else:
            raise ValueError(f"第 {index} 个动作不支持：{action or '空'}")

        if record.get("target"):
            target_key = str(record["target"]).casefold()
            if target_key in seen_targets:
                raise ValueError(f"同一个目标被多个动作使用：{record['target']}")
            seen_targets.add(target_key)
        normalized.append(record)
    return normalized


def _save_plan(plan: Dict[str, Any]) -> None:
    _PLAN_PATH.parent.mkdir(parents=True, exist_ok=True)
    temp_path = _PLAN_PATH.with_suffix(".tmp")
    temp_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp_path.replace(_PLAN_PATH)


def _load_plan() -> Dict[str, Any] | None:
    try:
        raw = json.loads(_PLAN_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None
    return raw if isinstance(raw, dict) else None


def _clear_plan() -> None:
    try:
        _PLAN_PATH.unlink()
    except OSError:
        pass


def _plan_expired(plan: Dict[str, Any]) -> bool:
    try:
        created_at = float(plan.get("created_at") or 0)
    except (TypeError, ValueError):
        return True
    return created_at <= 0 or time.time() - created_at > _PLAN_TTL_SECONDS


def clear_pending_plan() -> bool:
    """Drop the home conversation's pending organization plan, if any."""
    with _PLAN_LOCK:
        existed = _PLAN_PATH.exists()
        _clear_plan()
    return existed


def _library_trash_records() -> List[Dict[str, Any]]:
    from server.app.core_tool.file.trash_store import list_trash

    rows = list_trash(limit=1000)
    return [
        row
        for row in rows
        if isinstance(row, dict)
        and str(row.get("original_path") or "").replace("\\", "/").strip("/").startswith("library/")
    ]


def _find_library_trash_record(trash_id: Any) -> Dict[str, Any] | None:
    wanted = str(trash_id or "").strip()
    if not wanted:
        return None
    return next(
        (row for row in _library_trash_records() if str(row.get("trash_id") or "") == wanted),
        None,
    )


def list_library_trash(conversation_id: object, limit: int = 100) -> Dict[str, Any]:
    _require_manager(conversation_id)
    rows = _library_trash_records()
    items = [
        {
            "trash_id": str(row.get("trash_id") or ""),
            "path": str(row.get("original_path") or ""),
            "name": str(row.get("name") or ""),
            "size": int(row.get("size") or 0),
            "trashed_at": str(row.get("trashed_at") or ""),
            "exists": bool(row.get("exists")),
        }
        for row in rows[: max(1, min(int(limit or 100), 300))]
    ]
    return {"items": items, "total": len(rows)}


def list_duplicate_groups(conversation_id: object, limit: int = 20) -> Dict[str, Any]:
    """Read-only duplicate groups among formal-library files."""
    _require_manager(conversation_id)
    groups: Dict[str, List[str]] = {}
    root = _chaco_root()
    for entry in (file_summary_manager.get_all_summaries() or {}).values():
        if not isinstance(entry, dict):
            continue
        path = str(entry.get("file_path") or "").replace("\\", "/").strip("/")
        digest = str(entry.get("content_sha256") or "").strip().lower()
        if not path.startswith("library/") or not digest:
            continue
        if not (root / path).is_file():
            continue
        groups.setdefault(digest, []).append(path)
    rows = [
        {"sha256": digest, "paths": sorted(set(paths))}
        for digest, paths in groups.items()
        if len(set(paths)) > 1
    ]
    rows.sort(key=lambda row: (-len(row["paths"]), row["paths"][0]))
    return {
        "groups": rows[: max(1, min(int(limit or 20), 100))],
        "total_groups": len(rows),
    }


def refresh_library_indexes(conversation_id: object) -> Dict[str, Any]:
    """Refresh summaries/vectors and enrolled manual-knowledge files."""
    _require_manager(conversation_id)
    from server.app.core_tool.file.chaco_file_manager import chaco_manager
    from server.app.core_tool.file.manual_knowledge_base import manual_knowledge_base

    index_result = chaco_manager.maintain_library_indexes()
    knowledge_result = manual_knowledge_base.refresh_enrolled_files()
    return {
        "success": bool(index_result.get("success")),
        "index": index_result,
        "knowledge": knowledge_result,
    }


def _is_explicit_approval(user_input: Any, plan_id: str) -> bool:
    text = str(user_input or "").strip()
    if not text:
        return False
    if any(marker in text for marker in _NEGATIVE_MARKERS):
        return False
    if plan_id.casefold() not in text.casefold():
        return False
    compact = re.sub(r"[\s，。,.!！?？:：、]+", "", text)
    compact = re.sub(re.escape(plan_id), "", compact, count=1, flags=re.IGNORECASE)
    compact = re.sub(r"[\s，。,.!！?？:：、]+", "", compact)
    return bool(_APPROVAL_RE.fullmatch(compact))


def _validate_plan_state(actions: List[Dict[str, Any]]) -> None:
    for action in actions:
        if not isinstance(action, dict):
            raise ValueError("方案内容损坏，请重新生成")
        if action.get("action") == "restore":
            record = _find_library_trash_record(action.get("trash_id"))
            if not record or not record.get("exists"):
                raise ValueError(f"回收站记录不存在或文件已丢失：{action.get('trash_id')}")
            continue
        rel_path = str(action.get("path") or "")
        _current_rel, abs_path = _resolve_library_file(rel_path)
        if _current_rel.casefold() != rel_path.casefold():
            raise ValueError(f"路径已变化：{rel_path}")
        if _file_signature(abs_path) != action.get("stat"):
            raise ValueError(f"文件在方案生成后发生变化：{rel_path}")
        target = str(action.get("target") or "")
        if target:
            if (_chaco_root() / target).exists():
                raise ValueError(f"目标已出现：{target}")
        if action.get("action") == "delete":
            summary = file_summary_manager.get_summary(rel_path) or {}
            if bool(summary.get("retained")):
                raise ValueError(f"文件已标记长期保留，不能删除：{rel_path}")


def _finish_relocation(ws, old_rel: str, new_abs: Path) -> str:
    from server.app.core_tool.file.manual_knowledge_base import manual_knowledge_base
    from server.app.core_tool.file.workspace_state_store import (
        update_delivered_target_path,
        update_recent_import_path,
    )

    new_rel = ws._reindex_after_path_change(old_rel=old_rel, new_abs=new_abs)
    update_delivered_target_path(old_rel, new_rel)
    update_recent_import_path(old_rel, new_rel)
    try:
        manual_knowledge_base.relocate(old_rel, new_rel)
    except Exception:
        pass
    ws._clear_file_search_cache()
    return str(new_rel)


def _apply_one_action(ws, action: Dict[str, Any], index: int) -> Dict[str, Any]:
    kind = str(action.get("action") or "")
    if kind == "restore":
        from server.app.core_tool.file.chaco_file_manager import chaco_manager
        from server.app.core_tool.file.manual_knowledge_base import manual_knowledge_base
        from server.app.core_tool.file.trash_store import restore_from_trash

        trash_id = str(action.get("trash_id") or "")
        restored = restore_from_trash(trash_id)
        restored_rel = str(restored.get("restored_path") or "").replace("\\", "/").strip("/")
        if not restored_rel.startswith("library/"):
            raise ValueError("回收站文件恢复到了文件库之外")
        restored_abs, _current_rel = ws._resolve_path_in_chaco(restored_rel, must_exist=True)
        snapshot = restored.get("summary_snapshot") if isinstance(restored.get("summary_snapshot"), dict) else {}
        chaco_manager._register_file_after_move(Path(restored_abs), metadata=snapshot)
        if bool(restored.get("knowledge_enabled")):
            try:
                manual_knowledge_base.enroll(restored_rel)
            except Exception:
                pass
        ws._clear_file_search_cache()
        return {
            "index": index,
            "action": "restore",
            "path": restored_rel,
            "from_trash": trash_id,
        }
    rel_path = str(action.get("path") or "")
    source_abs, _current_rel = ws._resolve_path_in_chaco(rel_path, must_exist=True)
    source_abs = Path(source_abs)
    if kind == "delete":
        record = ws._delete_workspace_file_record(
            source_abs,
            rel_path,
            reason="library_manager_delete",
        )
        ws._clear_file_search_cache()
        return {
            "index": index,
            "action": "delete",
            "path": rel_path,
            "trash_id": str((record or {}).get("trash_id") or ""),
        }
    if kind not in {"move", "rename"}:
        raise ValueError(f"不支持的动作：{kind}")
    target_rel = str(action.get("target") or "")
    if not target_rel:
        raise ValueError(f"动作缺少目标：{index}")
    target_abs = (_chaco_root() / target_rel).resolve()
    if target_abs.exists():
        raise ValueError(f"目标已存在：{target_rel}")
    target_abs.parent.mkdir(parents=True, exist_ok=True)
    if kind == "move":
        shutil.move(str(source_abs), str(target_abs))
    else:
        source_abs.rename(target_abs)
    final_rel = _finish_relocation(ws, rel_path, target_abs)
    return {
        "index": index,
        "action": kind,
        "from": rel_path,
        "to": final_rel,
    }


def create_plan(conversation_id: object, raw_actions: Any) -> Dict[str, Any]:
    """Validate and store an organization plan without touching any file."""
    _require_manager(conversation_id)
    actions = _build_plan_actions(raw_actions)
    plan_id = secrets.token_hex(4).upper()
    plan = {
        "plan_id": plan_id,
        "created_at": time.time(),
        "actions": actions,
        "preview": [_action_preview(action) for action in actions],
    }
    with _PLAN_LOCK:
        _save_plan(plan)
    return {
        "plan_id": plan_id,
        "preview": plan["preview"],
        "count": len(actions),
        "expires_at": int(plan["created_at"] + _PLAN_TTL_SECONDS),
    }


def apply_plan(conversation_id: object, plan_id: Any, user_input: Any) -> Dict[str, Any]:
    """Apply a stored plan only after the user approves its exact code."""
    _require_manager(conversation_id)
    requested_id = str(plan_id or "").strip().upper()
    if not requested_id:
        raise ValueError("缺少确认码 plan_id")
    with _PLAN_LOCK:
        plan = _load_plan()
        if not plan:
            raise ValueError("没有待确认的整理方案；请先生成方案")
        stored_id = str(plan.get("plan_id") or "").upper()
        if requested_id != stored_id:
            raise ValueError("确认码不匹配；当前方案不是这个编号")
        if _plan_expired(plan):
            _clear_plan()
            raise ValueError("整理方案已过期，请重新生成")
        actions = plan.get("actions") if isinstance(plan.get("actions"), list) else []
        if not actions:
            _clear_plan()
            raise ValueError("方案为空，请重新生成")
        if not _is_explicit_approval(user_input, stored_id):
            return {
                "success": False,
                "approval_required": True,
                "plan_id": stored_id,
                "message": (
                    f"还没有用户批准。请让用户回复包含确认码 {stored_id} 的明确确认，"
                    f"例如「确认整理 {stored_id}」；不要自己代填。"
                ),
            }
        try:
            _validate_plan_state(actions)
        except Exception:
            _clear_plan()
            raise

        ws = __import__("server.app.views.workspace", fromlist=["workspace"])
        completed: List[Dict[str, Any]] = []
        failure: str = ""
        for index, action in enumerate(actions, 1):
            try:
                completed.append(_apply_one_action(ws, action, index))
            except Exception as exc:
                failure = str(exc)
                break
        _clear_plan()
        if failure:
            return {
                "success": False,
                "plan_id": stored_id,
                "applied": completed,
                "message": f"方案执行到第 {len(completed) + 1} 项失败：{failure}",
            }
        return {
            "success": True,
            "plan_id": stored_id,
            "applied": completed,
            "message": f"已执行 {len(completed)} 项文件库整理。",
        }


def promote_exchange_files(conversation_id: object, raw_paths: Any) -> Dict[str, Any]:
    """Move files from the shared exchange zone into the formal library."""
    _require_manager(conversation_id)
    if isinstance(raw_paths, str):
        raw_paths = [raw_paths]
    if not isinstance(raw_paths, list) or not raw_paths:
        raise ValueError("paths 必须是非空数组")
    from server.app.views import workspace as ws

    results: List[Dict[str, Any]] = []
    for raw in raw_paths[:50]:
        try:
            exchange_path = _canonical_exchange_path(raw)
            result = ws._promote_exchange_path(exchange_path)
            ok = bool(result.get("success"))
            results.append(
                {
                    "from": exchange_path,
                    "success": ok,
                    "to": str(result.get("to") or ""),
                    "error": "" if ok else str(result.get("message") or result.get("error") or "入库失败"),
                }
            )
        except Exception as exc:
            results.append({"from": str(raw), "success": False, "to": "", "error": str(exc)})
    success_count = sum(1 for item in results if item.get("success"))
    return {
        "success": success_count == len(results),
        "results": results,
        "message": f"文件交接完成 {success_count}/{len(results)} 个。",
    }
