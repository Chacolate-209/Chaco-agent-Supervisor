"""Filesystem commands available to the supervisor.

The supervisor gets four roots:

``work``       conversation-private scratch/working directory (read/write)
``diary``      global private notes directory (read/write)
``library``    formal Chaco file library (read-only)
``materials``  fixed material library (read-only)
``exchange``   shared exchange zone (read-only; home conversation only)

The command surface is deliberately small and shell-free.  Commands are parsed
with :mod:`shlex` and dispatched directly; nothing is passed to a shell.
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import shlex
import shutil
import threading
import tempfile
from collections import deque
from concurrent.futures import ThreadPoolExecutor
import io
from datetime import datetime
from pathlib import Path, PureWindowsPath
from typing import Any, Dict, List, Optional, Tuple

from server.app.core_tool.core.global_params import (
    CHACO_DATA_PATH,
    CHACO_INTERNAL_DIR,
    CHACO_SUPERVISOR_DIR,
    DATA_PATH,
)
from server.app.core_tool.core.library_policy import is_library_manager_conversation


ROOT_NAMES = ("work", "diary", "library", "materials", "exchange")
WRITABLE_ROOTS = frozenset({"work", "diary"})
READ_COMMANDS = frozenset({"ls", "cat", "head", "tail", "extract", "grep", "find", "stat"})
PARALLEL_SAFE_COMMANDS = frozenset(READ_COMMANDS | {"pwd"})
MAX_FILE_BATCH = 8
FILE_BATCH_WORKERS = 4
_MAX_READ_CHARS = 12000
_MAX_LIST_ENTRIES = 200
_MAX_GREP_MATCHES = 200
_MAX_GREP_CHARS = 10000
_CWD_STATE_PATH = Path(CHACO_INTERNAL_DIR).resolve() / "supervisor_fs_cwd.json"
_CWD_LOCK = threading.RLock()
_SHARED_FILE_WRITE = threading.RLock()
_INVALID_PART_CHARS = set('<>:"|?*\\')
_SKIP_WALK_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv"}


def _safe_segment(value: Any, *, fallback: str = "default") -> str:
    raw = str(value or "").strip() or fallback
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", raw).strip("._")[:48]
    if safe != raw or len(raw) > 48:
        safe = f"{safe or fallback}-{hashlib.sha1(raw.encode('utf-8')).hexdigest()[:8]}"
    return safe or fallback


def supervisor_work_dir(conversation_id: Any) -> Path:
    """Conversation-private supervisor working directory."""
    path = (
        Path(CHACO_SUPERVISOR_DIR).expanduser().resolve()
        / "work"
        / _safe_segment(conversation_id, fallback="global")
    )
    path.mkdir(parents=True, exist_ok=True)
    return path


def supervisor_diary_dir() -> Path:
    """Global private diary.  This is the old session-memory directory."""
    path = (Path(DATA_PATH).expanduser().resolve() / "supervisor_library").resolve()
    path.mkdir(parents=True, exist_ok=True)
    return path


def supervisor_file_library_dir() -> Path:
    """Read-only view of the formal Chaco file library."""
    return (Path(CHACO_DATA_PATH).expanduser().resolve() / "library").resolve()


def supervisor_materials_dir() -> Path:
    """Read-only fixed materials area."""
    return (Path(CHACO_SUPERVISOR_DIR).expanduser().resolve() / "materials").resolve()


def supervisor_exchange_dir() -> Path:
    """Shared exchange zone used by CLIs, roles and devices."""
    path = (Path(CHACO_DATA_PATH).expanduser().resolve() / "temp" / "exchange").resolve()
    path.mkdir(parents=True, exist_ok=True)
    return path


def supervisor_roots(conversation_id: Any) -> Dict[str, Path]:
    roots = {
        "work": supervisor_work_dir(conversation_id),
        "diary": supervisor_diary_dir(),
        "library": supervisor_file_library_dir(),
        "materials": supervisor_materials_dir(),
    }
    if is_library_manager_conversation(conversation_id):
        roots["exchange"] = supervisor_exchange_dir()
    return roots


def _cwd_state() -> Dict[str, str]:
    try:
        raw = json.loads(_CWD_STATE_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}
    if not isinstance(raw, dict):
        return {}
    return {str(key): str(value) for key, value in raw.items() if isinstance(value, str)}


def _save_cwd_state(state: Dict[str, str]) -> None:
    try:
        _CWD_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        temp = _CWD_STATE_PATH.with_suffix(".tmp")
        temp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(_CWD_STATE_PATH)
    except OSError:
        pass


def _scope_key(conversation_id: Any) -> str:
    return str(conversation_id or "").strip() or "global"


def get_cwd(conversation_id: Any) -> List[str]:
    """Return the persistent current directory as root/parts tokens."""
    key = _scope_key(conversation_id)
    with _CWD_LOCK:
        raw = _cwd_state().get(key, "work")
    parts = [part for part in str(raw).strip("/").split("/") if part]
    roots = supervisor_roots(conversation_id)
    if not parts or parts[0] not in roots:
        parts = ["work"]
    return parts


def _set_cwd(conversation_id: Any, parts: List[str]) -> None:
    key = _scope_key(conversation_id)
    with _CWD_LOCK:
        state = _cwd_state()
        state[key] = "/".join(parts)
        _save_cwd_state(state)


def _parts(raw: Any) -> List[str]:
    text = str(raw or "").replace("\\", "/").strip()
    if not text:
        return []
    result: List[str] = []
    for token in text.split("/"):
        if token in {"", "."}:
            continue
        if token == "..":
            raise ValueError("不支持路径穿越 ..，请使用根目录内的相对路径")
        if (
            token in {".", ".."}
            or token.endswith((" ", "."))
            or any(ch in _INVALID_PART_CHARS or ord(ch) < 32 for ch in token)
            or PureWindowsPath(token).is_reserved()
        ):
            raise ValueError(f"路径片段无效：{token}")
        result.append(token)
    return result


def _resolve(
    conversation_id: Any,
    raw: Any,
    *,
    base_cwd: Optional[List[str]] = None,
) -> Tuple[str, List[str], Path, Path]:
    """Resolve a user path to one of the four roots.

    Absolute-looking paths must start with an allowed root name.  Other paths
    are relative to the persisted cwd.
    """
    roots = supervisor_roots(conversation_id)
    text = str(raw or "").strip()
    cwd = list(base_cwd or get_cwd(conversation_id))
    if text.startswith("/"):
        parts = _parts(text)
        if not parts:
            raise ValueError("路径不能是根目录")
        root = parts[0]
        relative = parts[1:]
    else:
        parts = _parts(text)
        if not parts:
            root = cwd[0]
            relative = cwd[1:]
        elif parts[0] in roots:
            root = parts[0]
            relative = parts[1:]
        else:
            root = cwd[0]
            relative = cwd[1:] + parts
        while ".." in relative:  # already rejected by _parts; harmless defense
            relative.remove("..")
    if root not in roots:
        allowed = "、".join(f"{name}/" for name in roots)
        raise ValueError(f"只允许访问当前会话可用的根目录：{allowed}")
    base = roots[root].resolve()
    target = base
    for part in relative:
        target = target / part
    resolved = target.resolve()
    if resolved != base and base not in resolved.parents:
        raise ValueError("路径超出允许的根目录")
    return root, relative, resolved, base


def _display(root: str, relative: List[str]) -> str:
    return "/".join([root, *relative]) if relative else f"{root}/"


def _ensure_writable(root: str, what: str = "目标") -> None:
    if root not in WRITABLE_ROOTS:
        raise PermissionError(f"{root}/ 只读；只能写入 work/ 或 diary/")


def resolve_handoff_file(conversation_id: str, reference: str) -> Path:
    """Resolve only an explicit supervisor reference, never a project or host path."""
    ref = reference.strip().replace("\\", "/")
    if ref.partition("/")[0] not in {"work", "materials", "library"}:
        raise ValueError("派单资料须使用 work/、materials/ 或 library/ 下的文件")
    root, parts, path, base = _resolve(conversation_id, ref)
    if root == "work" and (path.is_relative_to((base / "logs").resolve())
                           or (parts and parts[0].casefold() == "logs")):
        raise ValueError("不能向智能体下发内部日志")
    if not path.is_file():
        raise ValueError(f"指定的资料不存在或不是文件：{ref}")
    return path


def _text_lines(path: Path):
    # Bound memory even for a compact, one-line JSON tool receipt.
    with path.open("rb") as handle:
        if b"\x00" in handle.read(4096):
            raise ValueError("这是二进制文件，请交给 CLI 处理")
        handle.seek(0)
        with io.TextIOWrapper(handle, encoding="utf-8", errors="replace") as stream:
            number = 1
            while chunk := stream.readline(_MAX_READ_CHARS):
                yield number, chunk
                if chunk.endswith("\n"):
                    number += 1


def _read_text(path: Path, verb: str, count: int) -> str:
    if verb == "tail":
        lines = deque()
        length = 0
        for number, chunk in _text_lines(path):
            lines.append((number, chunk))
            length += len(chunk)
            while lines and (number - lines[0][0] >= count or length - len(lines[0][1]) >= _MAX_READ_CHARS):
                length -= len(lines.popleft()[1])
        text = "".join(chunk for _, chunk in lines).rstrip("\n")
        return ("…（前文已截断）\n" if len(text) > _MAX_READ_CHARS else "") + text[-_MAX_READ_CHARS:]
    text = ""
    for number, chunk in _text_lines(path):
        if verb == "head" and number > count:
            break
        text += chunk
        if len(text) > _MAX_READ_CHARS:
            return text[:_MAX_READ_CHARS] + "\n…（已截断，可用 tail/grep 查看）"
    return text if verb == "cat" else text.rstrip("\n")


def _replace_text(path: Path, old: str, new: str) -> int:
    # Do not write a display preview back to disk. Preserve untouched bytes and line endings.
    with path.open("r", encoding="utf-8", newline="") as stream:
        text = stream.read(2_000_001)
    if len(text) > 2_000_000 or "\x00" in text:
        raise ValueError("replace 仅支持 200 万字符以内的 UTF-8 文本，原文件未改动")
    count = text.count(old)
    if not count:
        raise ValueError("未找到 old_text，未修改文件")
    if len(text) + count * (len(new) - len(old)) > 2_000_000:
        raise ValueError("替换后文本过长，原文件未改动")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        tmp = Path(temp.name)
    try:
        tmp.write_text(text.replace(old, new), encoding="utf-8", newline="")
        shutil.copymode(path, tmp)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
    return count


def _format_size(size: int) -> str:
    if size < 1024:
        return f"{size}B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f}K"
    return f"{size / (1024 * 1024):.1f}M"


def _list_entries(root: str, path: Path, *, show_all: bool = False, limit: int = _MAX_LIST_ENTRIES) -> str:
    if path.is_file():
        stat = path.stat()
        return f"- {path.name} ({_format_size(stat.st_size)})"
    if not path.is_dir():
        raise FileNotFoundError("路径不存在")
    lines: List[str] = []
    entries = sorted(path.iterdir(), key=lambda item: (not item.is_dir(), item.name.casefold()))
    for entry in entries:
        if entry.name.startswith(".") and not show_all:
            continue
        suffix = "/" if entry.is_dir() else ""
        size = "" if entry.is_dir() else f" ({_format_size(entry.stat().st_size)})"
        lines.append(f"- {entry.name}{suffix}{size}")
        if len(lines) >= limit:
            lines.append("…（条目过多，已截断；可用 find/grep 缩小范围）")
            break
    if not lines:
        return "（空目录）"
    return "\n".join(lines)


def _walk_files(root: str, path: Path, limit: int = 400) -> List[Tuple[str, Path]]:
    if path.is_file():
        return [(root, path)]
    result: List[Tuple[str, Path]] = []
    for directory, dirnames, filenames in os.walk(path, followlinks=False):
        dirnames[:] = sorted(
            name for name in dirnames
            if name not in _SKIP_WALK_DIRS and (Path(directory) / name).resolve().is_relative_to(path)
            and not os.path.islink(os.path.join(directory, name))
        )
        for filename in sorted(filenames):
            full = Path(directory) / filename
            try:
                if not full.resolve().is_relative_to(path):
                    continue
                relative = full.relative_to(path).as_posix()
            except ValueError:
                continue
            result.append((relative, full))
            if len(result) >= limit:
                return result
    return result


def _pop_option(arguments: List[str], names: Tuple[str, ...]) -> bool:
    for index, argument in enumerate(arguments):
        if argument in names:
            arguments.pop(index)
            return True
    return False


def _pop_value_option(arguments: List[str], names: Tuple[str, ...], default: str = "") -> str:
    for index, argument in enumerate(arguments):
        if argument in names:
            if index + 1 >= len(arguments):
                return default
            arguments.pop(index)
            return arguments.pop(index)
        for name in names:
            if argument.startswith(name + "="):
                arguments.pop(index)
                return argument.split("=", 1)[1]
            if name == "-n" and argument.startswith("-n") and argument[2:].isdigit():
                arguments.pop(index)
                return argument[2:]
    return default


def run_file_command(
    conversation_id: Any,
    command: Any,
    *,
    content: Optional[str] = None,
    old_text: Optional[str] = None,
    new_text: Optional[str] = None,
) -> Dict[str, Any]:
    """Execute one restricted filesystem command.

    Returns ``{"success", "message", "read_result", "command"}``.  Reading
    commands set ``read_result`` so the supervisor can turn the output into a
    regular data block.
    """
    raw_command = str(command or "").strip()
    if not raw_command or "\n" in raw_command or "\r" in raw_command:
        return {
            "success": False,
            "message": "command 必须是单行命令，例如：ls work、cat diary/notes.md、grep 关键词 work。",
            "read_result": False,
            "command": raw_command,
        }
    try:
        tokens = shlex.split(raw_command, posix=True)
    except ValueError as exc:
        tokens = []
        parse_error = f"命令引号不匹配：{exc}"
    else:
        parse_error = ""
    if parse_error:
        return {"success": False, "message": parse_error, "read_result": False, "command": raw_command}
    if not tokens:
        return {"success": False, "message": "命令为空。", "read_result": False, "command": raw_command}
    if any(token in {";", "&&", "||", "|", ">", ">>", "<", "`"} for token in tokens):
        return {
            "success": False,
            "message": "一次只能执行一个文件命令，不支持管道、重定向或链式命令。",
            "read_result": False,
            "command": raw_command,
        }
    verb = tokens.pop(0).lower()
    if verb not in {
        "pwd", "cd", "ls", "cat", "head", "tail", "extract", "grep", "find", "stat",
        "mkdir", "touch", "write", "append", "replace", "rm", "mv", "cp",
    }:
        return {
            "success": False,
            "message": (
                "不支持的命令。file 是程序内部的受限文件命令，不是 Linux shell；可用："
                "pwd、cd、ls、cat、head、tail、extract、grep、find、stat、"
                "mkdir、touch、write、append、replace、rm、mv、cp。"
            ),
            "read_result": False,
            "command": raw_command,
        }
    # Separate conversations can edit the same global diary. Serialize file
    # mutations only, never hold this lock across a model or CLI invocation.
    if verb not in READ_COMMANDS and verb not in {"cd", "pwd"}:
        with _SHARED_FILE_WRITE:
            return _execute_command(conversation_id, raw_command, verb, tokens, content, old_text, new_text)
    return _execute_command(conversation_id, raw_command, verb, tokens, content, old_text, new_text)


def normalize_file_batch(commands: Any) -> List[Dict[str, Any]]:
    """Validate a bounded batch of file command objects.

    A string entry is shorthand for ``{"command": "<command>"}``.  Object
    entries may carry their own ``content``/``old_text``/``new_text`` so writes
    can be mixed with reads; the list order is the model-visible order.
    """
    if not isinstance(commands, list):
        raise ValueError("commands 必须是数组")
    if not commands:
        raise ValueError("commands 不能为空")
    if len(commands) > MAX_FILE_BATCH:
        raise ValueError(f"一次最多批量执行 {MAX_FILE_BATCH} 条命令")
    normalized: List[Dict[str, Any]] = []
    for index, raw in enumerate(commands, 1):
        if isinstance(raw, str):
            entry = {"command": raw.strip()}
        elif isinstance(raw, dict):
            entry = {"command": str(raw.get("command") or "").strip()}
            for key in ("content", "old_text", "new_text"):
                if key in raw and raw.get(key) is not None:
                    entry[key] = raw.get(key)
        else:
            raise ValueError(f"第 {index} 条命令必须是字符串或对象")
        command = entry["command"]
        if not command:
            raise ValueError(f"第 {index} 条命令缺少 command")
        if "\n" in command or "\r" in command:
            raise ValueError(f"第 {index} 条命令必须是单行")
        normalized.append(entry)
    return normalized


def _batch_entry_is_parallel_safe(entry: Dict[str, Any]) -> bool:
    command = str(entry.get("command") or "").strip()
    if not command:
        return False
    try:
        tokens = shlex.split(command, posix=True)
    except ValueError:
        return False
    if not tokens or any(
        token in {";", "&&", "||", "|", ">", ">>", "<", "`"} for token in tokens
    ):
        return False
    return tokens[0].lower() in PARALLEL_SAFE_COMMANDS


def _run_batch_entry(conversation_id: Any, entry: Dict[str, Any]) -> Dict[str, Any]:
    return run_file_command(
        conversation_id,
        entry["command"],
        content=entry.get("content"),
        old_text=entry.get("old_text"),
        new_text=entry.get("new_text"),
    )


def run_file_batch(conversation_id: Any, commands: Any) -> List[Dict[str, Any]]:
    """Execute file commands in order, parallelizing only safe read runs.

    Consecutive read-only/pwd commands form a concurrent group.  Every cd or
    write command is an exclusive barrier: earlier groups finish before it and
    later groups start only after it.  The returned list follows the input
    order, independent of completion order.
    """
    entries = normalize_file_batch(commands)
    results: List[Dict[str, Any]] = [{} for _ in entries]
    index = 0
    while index < len(entries):
        if not _batch_entry_is_parallel_safe(entries[index]):
            results[index] = _run_batch_entry(conversation_id, entries[index])
            index += 1
            continue
        end = index
        while end < len(entries) and _batch_entry_is_parallel_safe(entries[end]):
            end += 1
        group = entries[index:end]
        if len(group) == 1:
            results[index] = _run_batch_entry(conversation_id, group[0])
        else:
            with ThreadPoolExecutor(
                max_workers=min(FILE_BATCH_WORKERS, len(group)),
                thread_name_prefix="file-batch",
            ) as pool:
                futures = [
                    pool.submit(_run_batch_entry, conversation_id, entry)
                    for entry in group
                ]
                for offset, future in enumerate(futures):
                    try:
                        results[index + offset] = future.result()
                    except Exception as exc:  # defensive: run_file_command normally returns errors
                        results[index + offset] = {
                            "success": False,
                            "message": f"file 批处理执行失败：{exc}",
                            "read_result": False,
                            "command": group[offset].get("command", ""),
                        }
        index = end
    return results


def _execute_command(conversation_id, raw_command, verb, tokens, content, old_text, new_text):
    arguments = list(tokens)
    read_result = verb in READ_COMMANDS
    try:
        if verb == "pwd":
            return {
                "success": True,
                "message": "/" + "/".join(get_cwd(conversation_id)),
                "read_result": False,
                "command": raw_command,
            }
        if verb == "cd":
            raw_target = arguments[0] if arguments else "work"
            root, relative, target, _ = _resolve(conversation_id, raw_target)
            if not target.exists() or not target.is_dir():
                raise FileNotFoundError("目标目录不存在")
            _set_cwd(conversation_id, [root, *relative])
            return {
                "success": True,
                "message": "当前目录：/" + "/".join([root, *relative]),
                "read_result": False,
                "command": raw_command,
            }
        if verb == "ls":
            show_all = _pop_option(arguments, ("-a", "-la", "-al"))
            _pop_option(arguments, ("-l",))
            raw_target = arguments[0] if arguments else "."
            root, relative, target, _ = _resolve(conversation_id, raw_target)
            if not target.exists():
                raise FileNotFoundError(f"路径不存在：{_display(root, relative)}")
            heading = _display(root, relative)
            return {
                "success": True,
                "message": f"{heading}\n" + _list_entries(root, target, show_all=show_all),
                "read_result": read_result,
                "command": raw_command,
            }
        if verb in {"cat", "head", "tail"}:
            if not arguments:
                raise ValueError(f"{verb} 需要文件路径")
            raw_path = arguments[-1]
            line_count = 20
            if verb in {"head", "tail"}:
                parsed = _pop_value_option(arguments, ("-n",))
                if parsed:
                    try:
                        line_count = max(1, min(1000, int(parsed)))
                    except ValueError as exc:
                        raise ValueError("-n 需要正整数") from exc
                if not parsed and arguments and arguments[-1].lstrip("-").isdigit():
                    line_count = max(1, min(1000, int(arguments.pop())))
                if not arguments:
                    raise ValueError(f"{verb} 需要文件路径")
                raw_path = arguments[-1]
            root, relative, target, _ = _resolve(conversation_id, raw_path)
            if not target.exists() or not target.is_file():
                raise FileNotFoundError(f"文件不存在：{_display(root, relative)}")
            text = _read_text(target, verb, line_count)
            return {
                "success": True,
                "message": text,
                "read_result": True,
                "command": raw_command,
            }
        if verb == "extract":
            if not arguments:
                raise ValueError("extract 需要文件路径")
            root, relative, target, _ = _resolve(conversation_id, arguments[-1])
            if not target.exists() or not target.is_file():
                raise FileNotFoundError(f"文件不存在：{_display(root, relative)}")
            from server.app.core_tool.file.file_agent.tools.file_text_reader import read_file_text

            text, source = read_file_text(
                target,
                max_chars=_MAX_READ_CHARS,
                max_bytes=12_000_000,
            )
            if not str(text or "").strip():
                return {
                    "success": False,
                    "message": f"没有从 {_display(root, relative)} 提取到文本（{source}）；该格式可能不支持或需要 OCR。",
                    "read_result": False,
                    "command": raw_command,
                }
            return {
                "success": True,
                "message": f"提取：{_display(root, relative)}（{source}）\n{text}",
                "read_result": True,
                "extract_source": source,
                "command": raw_command,
            }
        if verb == "grep":
            ignore_case = _pop_option(arguments, ("-i",))
            with_number = _pop_option(arguments, ("-n",))
            recursive = _pop_option(arguments, ("-r", "-R"))
            for index in list(range(len(arguments) - 1, -1, -1)):
                token = arguments[index]
                if token.startswith("-") and len(token) > 2 and set(token[1:]) <= {"i", "n", "r", "R"}:
                    flags = token[1:]
                    ignore_case = ignore_case or "i" in flags
                    with_number = with_number or "n" in flags
                    recursive = recursive or "r" in flags or "R" in flags
                    arguments.pop(index)
            if not arguments:
                raise ValueError("grep 需要 pattern")
            pattern = arguments.pop(0)
            raw_target = arguments[0] if arguments else "."
            root, relative, target, _ = _resolve(conversation_id, raw_target)
            if not target.exists():
                raise FileNotFoundError(f"路径不存在：{_display(root, relative)}")
            try:
                regex = re.compile(pattern, re.IGNORECASE if ignore_case else 0)
            except re.error:
                regex = re.compile(re.escape(pattern), re.IGNORECASE if ignore_case else 0)
            files = _walk_files(root, target) if target.is_dir() else [("", target)]
            matches: List[str] = []
            total_chars = 0
            for label, file_path in files:
                try:
                    for line_number, line in _text_lines(file_path):
                        match = regex.search(line)
                        if not match:
                            continue
                        start = max(0, match.start() - 120)
                        entry = (
                            f"{label + ':' if label else ''}{line_number if with_number else ''}"
                            f"{':' if with_number else ''}{line[start:start + 400].rstrip()}"
                        )
                        matches.append(entry)
                        total_chars += len(entry) + 1
                        if len(matches) >= _MAX_GREP_MATCHES or total_chars >= _MAX_GREP_CHARS:
                            break
                except (OSError, ValueError):
                    continue
                if len(matches) >= _MAX_GREP_MATCHES or total_chars >= _MAX_GREP_CHARS:
                    break
            if not matches:
                return {
                    "success": True,
                    "message": "（无匹配）",
                    "read_result": True,
                    "command": raw_command,
                }
            if total_chars >= _MAX_GREP_CHARS or len(matches) >= _MAX_GREP_MATCHES:
                matches.append("…（结果过多，已截断）")
            return {
                "success": True,
                "message": "\n".join(matches),
                "read_result": True,
                "command": raw_command,
            }
        if verb == "find":
            raw_target = "."
            pattern = ""
            if arguments:
                if arguments[0] not in ROOT_NAMES and arguments[0].startswith("-"):
                    raise ValueError("find 用法：find [路径] [名称模式]")
                raw_target = arguments.pop(0)
            if arguments:
                pattern = arguments.pop(0)
            root, relative, target, _ = _resolve(conversation_id, raw_target)
            if not target.exists():
                raise FileNotFoundError(f"路径不存在：{_display(root, relative)}")
            entries = _walk_files(root, target, limit=500)
            lines = []
            for entry_relative, full in entries:
                name = full.name
                if pattern and not fnmatch.fnmatch(name, pattern):
                    continue
                lines.append(entry_relative)
                if len(lines) >= _MAX_LIST_ENTRIES:
                    lines.append("…（结果过多，已截断）")
                    break
            return {
                "success": True,
                "message": "\n".join(lines) if lines else "（无匹配）",
                "read_result": True,
                "command": raw_command,
            }
        if verb == "stat":
            raw_path = arguments[0] if arguments else "."
            root, relative, target, _ = _resolve(conversation_id, raw_path)
            if not target.exists():
                raise FileNotFoundError(f"路径不存在：{_display(root, relative)}")
            stat = target.stat()
            kind = "目录" if target.is_dir() else "文件"
            return {
                "success": True,
                "message": (
                    f"{_display(root, relative)}\n类型：{kind}\n"
                    f"大小：{stat.st_size}\n修改时间：{datetime.fromtimestamp(stat.st_mtime).isoformat(timespec='seconds')}"
                ),
                "read_result": True,
                "command": raw_command,
            }
        if verb == "mkdir":
            parents = _pop_option(arguments, ("-p",))
            if not arguments:
                raise ValueError("mkdir 需要目录路径")
            root, relative, target, _ = _resolve(conversation_id, arguments[0])
            if not relative:
                raise ValueError("不能创建根目录")
            _ensure_writable(root)
            if target.exists():
                if not parents:
                    raise FileExistsError("目录已存在")
                return {"success": True, "changed": False, "message": f"已存在：{_display(root, relative)}", "read_result": False, "command": raw_command}
            if parents:
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.mkdir()
            return {"success": True, "message": f"已创建目录：{_display(root, relative)}", "read_result": False, "command": raw_command}
        if verb == "touch":
            if not arguments:
                raise ValueError("touch 需要文件路径")
            root, relative, target, _ = _resolve(conversation_id, arguments[0])
            if not relative:
                raise ValueError("touch 需要文件路径")
            _ensure_writable(root)
            if target.exists():
                if target.is_dir():
                    raise IsADirectoryError("目标是目录")
                target.touch()
            else:
                target.touch()
            return {"success": True, "message": f"已更新：{_display(root, relative)}", "read_result": False, "command": raw_command}
        if verb in {"write", "append"}:
            if not arguments:
                raise ValueError(f"{verb} 需要文件路径")
            if content is None:
                raise ValueError(f"{verb} 需要 content 字段（正文）")
            text = str(content)
            if len(text) > 200_000:
                raise ValueError("单次写入内容过长（上限 200000 字符）")
            root, relative, target, _ = _resolve(conversation_id, arguments[0])
            if not relative:
                raise ValueError("不能写入根目录")
            _ensure_writable(root)
            if target.exists() and target.is_dir():
                raise IsADirectoryError("目标是目录")
            target.parent.mkdir(parents=True, exist_ok=True)
            if verb == "write":
                raw = text.encode("utf-8")
                if target.is_file() and target.stat().st_size == len(raw) and target.read_bytes() == raw:
                    return {"success": True, "changed": False, "message": "文件内容未变", "command": raw_command}
                target.write_text(text, encoding="utf-8", newline="\n")
                message = f"已写入：{_display(root, relative)}（{len(text)} 字符）"
            else:
                with target.open("a", encoding="utf-8", newline="\n") as handle:
                    handle.write(text)
                message = f"已追加：{_display(root, relative)}（{len(text)} 字符）"
            return {"success": True, "message": message, "read_result": False, "command": raw_command}
        if verb == "replace":
            if not arguments:
                raise ValueError("replace 需要文件路径")
            if old_text is None or new_text is None:
                raise ValueError("replace 需要 old_text 和 new_text 字段")
            if not old_text:
                raise ValueError("old_text 不能为空")
            root, relative, target, _ = _resolve(conversation_id, arguments[0])
            if not target.exists() or not target.is_file():
                raise FileNotFoundError(f"文件不存在：{_display(root, relative)}")
            _ensure_writable(root)
            if old_text == new_text:
                return {"success": True, "changed": False, "message": "文件内容未变", "command": raw_command}
            count = _replace_text(target, old_text, new_text)
            return {
                "success": True,
                "message": f"已替换 {count} 处：{_display(root, relative)}",
                "read_result": False,
                "command": raw_command,
            }
        if verb == "rm":
            combined = _pop_option(arguments, ("-rf", "-fr"))
            recursive = combined or _pop_option(arguments, ("-r", "-R"))
            force = combined or _pop_option(arguments, ("-f",))
            if not arguments:
                raise ValueError("rm 需要路径")
            messages = []
            changed = False
            for raw_path in arguments:
                root, relative, target, _ = _resolve(conversation_id, raw_path)
                if not relative:
                    raise ValueError("拒绝删除根目录")
                _ensure_writable(root)
                if target.is_symlink() or target.is_file():
                    target.unlink()
                    changed = True
                    messages.append(f"已删除：{_display(root, relative)}")
                elif target.is_dir():
                    if not recursive:
                        raise IsADirectoryError("目标是非空目录，请加 -r")
                    shutil.rmtree(target)
                    changed = True
                    messages.append(f"已删除目录：{_display(root, relative)}")
                elif force:
                    messages.append(f"不存在：{_display(root, relative)}")
                else:
                    raise FileNotFoundError(f"路径不存在：{_display(root, relative)}")
            return {
                "success": True,
                "message": "\n".join(messages),
                "read_result": False,
                "changed": changed,
                "command": raw_command,
            }
        if verb in {"mv", "cp"}:
            recursive = _pop_option(arguments, ("-r", "-R")) if verb == "cp" else False
            if len(arguments) < 2:
                raise ValueError(f"{verb} 需要源路径和目标路径")
            source_root, source_relative, source, _ = _resolve(conversation_id, arguments[0])
            dest_root, dest_relative, dest, dest_base = _resolve(conversation_id, arguments[1])
            if not source.exists():
                raise FileNotFoundError(f"源路径不存在：{_display(source_root, source_relative)}")
            _ensure_writable(dest_root)
            if verb == "mv":
                _ensure_writable(source_root)
                if source == supervisor_roots(conversation_id).get(source_root):
                    raise ValueError("不能移动根目录")
            else:
                if source.is_dir() and not recursive:
                    raise IsADirectoryError("复制目录需要 -r")
            if dest.exists() and dest.is_dir():
                dest = dest / source.name
            if not dest.resolve().is_relative_to(dest_base):
                raise ValueError("目标路径超出允许的根目录")
            if source.is_dir() and verb == "cp":
                if dest.resolve().is_relative_to(source):
                    raise ValueError("不能将目录复制到自身内部")
                for entry in source.rglob("*"):
                    if entry.is_symlink() or not entry.resolve().is_relative_to(source):
                        raise ValueError("复制目录不能包含链接或越界文件")
            if dest.resolve() == source.resolve():
                raise ValueError("源路径和目标路径相同")
            dest.parent.mkdir(parents=True, exist_ok=True)
            if verb == "mv":
                shutil.move(str(source), str(dest))
                message = f"已移动：{_display(source_root, source_relative)} → {_display(dest_root, dest_relative)}"
            elif source.is_dir():
                shutil.copytree(source, dest)
                message = f"已复制目录：{_display(source_root, source_relative)} → {_display(dest_root, dest_relative)}"
            else:
                shutil.copy2(source, dest)
                message = f"已复制：{_display(source_root, source_relative)} → {_display(dest_root, dest_relative)}"
            return {"success": True, "message": message, "read_result": False, "command": raw_command}
    except Exception as exc:  # noqa: BLE001 - command errors are returned to the model
        return {
            "success": False,
            "message": f"file 命令失败：{exc}",
            "read_result": False,
            "command": raw_command,
        }
    return {"success": False, "message": "未识别的 file 命令。", "read_result": False, "command": raw_command}


def _root_listing(root_name: str, path: Path, *, limit: int = 30) -> str:
    if not path.exists():
        return "（目录不存在）"
    entries: List[str] = []
    for entry in sorted(path.iterdir(), key=lambda item: (not item.is_dir(), item.name.casefold())):
        if entry.name.startswith("."):
            continue
        entries.append(f"{entry.name}{'/' if entry.is_dir() else ''}")
        if len(entries) >= limit:
            entries.append("…")
            break
    return "、".join(entries) if entries else "（空）"


def render_fs_context(conversation_id: Any) -> str:
    """Compact state for the supervisor prompt (paths + private listings)."""
    roots = supervisor_roots(conversation_id)
    cwd = get_cwd(conversation_id)
    root_names = "、".join(f"{name}/" for name in roots)
    lines = [
        f"file 使用虚拟路径 {root_names} 或当前目录下的相对路径。",
        "当前目录：/" + "/".join(cwd),
        "work/ 顶层：" + _root_listing("work", roots["work"]),
        "diary/、library/ 和 materials/ 的内容按需用 ls/find/grep 查。",
    ]
    if "exchange" in roots:
        lines.append(
            "exchange/ 是共享交换区（只读）；文件交接和文件库整理使用 library 工具。"
        )
    return "\n".join(lines)


def render_work_log_path(conversation_id: Any, turn_seq: int) -> str:
    """Return the root-relative full log path for one supervisor turn."""
    return f"work/logs/dialog-{int(turn_seq)}.md"


def turn_log_path(conversation_id: Any, filename: str) -> Path:
    work = supervisor_work_dir(conversation_id)
    path = work / "logs" / filename
    if path.resolve() != path:
        raise ValueError("日志目录或文件不能是链接")
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def write_turn_log_file(conversation_id: Any, turn_seq: int, text: str) -> str:
    path = turn_log_path(conversation_id, f"dialog-{int(turn_seq)}.md")
    path.write_text(str(text or ""), encoding="utf-8", newline="\n")
    return render_work_log_path(conversation_id, turn_seq)


__all__ = [
    "ROOT_NAMES",
    "WRITABLE_ROOTS",
    "READ_COMMANDS",
    "PARALLEL_SAFE_COMMANDS",
    "MAX_FILE_BATCH",
    "run_file_command",
    "run_file_batch",
    "normalize_file_batch",
    "resolve_handoff_file",
    "render_fs_context",
    "supervisor_work_dir",
    "supervisor_diary_dir",
    "supervisor_file_library_dir",
    "supervisor_materials_dir",
    "supervisor_exchange_dir",
    "supervisor_roots",
    "get_cwd",
    "write_turn_log_file",
    "render_work_log_path",
]
