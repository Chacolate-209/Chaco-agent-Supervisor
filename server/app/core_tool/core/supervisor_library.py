"""File references exposed to the supervisor's session_memory tool."""

import os
import tempfile
from pathlib import Path, PureWindowsPath

from server.app.core_tool.core.global_params import DATA_PATH


_SKIP_DIRS = {"_tasks", "_internal", "node_modules", "__pycache__", "venv"}
_MAX_TEXT_CHARS = 12000


def _roots(workspace: str | Path | None) -> dict[str, Path]:
    data = Path(DATA_PATH).resolve()
    roots = {"shared": data / "supervisor_library"}
    if workspace:
        root = Path(workspace).expanduser().resolve()
        workspaces = data / "workspaces"
        if not root.is_relative_to(data) or (root != workspaces and root.is_relative_to(workspaces)):
            roots["workspace"] = root
    return roots


def _safe_path(root: Path, parts: list[str]) -> Path:
    if root.resolve() != root:
        raise ValueError("资料目录不可用")
    target = root
    data = Path(DATA_PATH).resolve()
    for part in parts:
        if (
            part in {"", ".", ".."}
            or part.startswith(".")
            or part.casefold() in _SKIP_DIRS
            or part.endswith((" ", "."))
            or any(c in ':*?"<>|\\' or ord(c) < 32 for c in part)
            or PureWindowsPath(part).is_reserved()
        ):
            raise ValueError("文件引用无效，请使用目录里列出的引用")
        target = target / part
        if target.resolve() != target or (not root.is_relative_to(data) and target.is_relative_to(data)):
            raise ValueError("文件引用不可用")
    return target


def is_library_reference(value: str) -> bool:
    return value.partition("/")[0] in {"shared", "workspace"} and "/" in value


def resolve_library_file(reference: str, workspace: str | Path | None) -> Path:
    scope, _, relative = reference.partition("/")
    root = _roots(workspace).get(scope)
    if root is None or not relative:
        raise ValueError("请使用目录中的 shared/ 或 workspace/ 文件引用")
    path = _safe_path(root, relative.split("/"))
    if not path.is_file():
        raise FileNotFoundError("文件已移动或不存在，请查看最新目录")
    return path


def render_library_inventory(workspace: str | Path | None, *, limit: int = 60) -> str:
    sections = []
    for scope, root in _roots(workspace).items():
        label = "主管共享仓库" if scope == "shared" else "项目工作区（由执行智能体读取）"
        lines = [f"【{label}文件目录】"]
        pending = [root]
        scanned = 0
        count = 0
        while pending and scanned < 600 and count < limit:
            directory = pending.pop()
            try:
                if directory.resolve() != directory:
                    continue
                with os.scandir(directory) as entries:
                    for entry in entries:
                        scanned += 1
                        try:
                            path = Path(entry.path)
                            relative = path.relative_to(root)
                            _safe_path(root, list(relative.parts))
                            if entry.is_dir(follow_symlinks=False) and len(relative.parts) <= 4:
                                pending.append(path)
                            elif entry.is_file(follow_symlinks=False):
                                lines.append(f"- {scope}/{relative.as_posix()}")
                                count += 1
                        except (OSError, ValueError, RuntimeError):
                            pass
                        if scanned >= 600 or count >= limit:
                            break
            except (OSError, RuntimeError):
                continue
        lines[1:] = sorted(lines[1:], key=str.casefold)
        if not count:
            lines.append("暂无可列出的文件")
        if pending or scanned >= 600 or count >= limit:
            lines.append("目录预览已达上限")
        section = "\n".join(lines)
        if len(section) > 5500:
            section = section[:5450].rsplit("\n", 1)[0] + "\n目录预览已达上限"
        sections.append(section)
    return "\n".join(sections)


def read_library_file(reference: str) -> str:
    from server.app.core_tool.file.file_agent.tools.file_text_reader import read_file_text

    if not reference.startswith("shared/"):
        raise ValueError("记忆工具只读 shared/ 仓库文件。工作区文件请交给执行智能体读取。")
    path = resolve_library_file(reference, None)
    if path.stat().st_size > 12_000_000:
        raise ValueError("文件超过 12 MB，请交给执行智能体分段处理")
    content, source = read_file_text(path, max_chars=_MAX_TEXT_CHARS, max_bytes=12_000_000)
    if not content and source != "missing_text":
        raise ValueError("此文件暂时无法提取正文")
    return content or "（文件暂无可读正文）"


def save_library_file(reference: str, content: str) -> str:
    scope, _, filename = reference.partition("/")
    if scope != "shared" or "/" in filename:
        raise ValueError("请使用 shared/文件名.md 或 shared/文件名.txt")
    root = _roots(None)["shared"]
    path = _safe_path(root, [filename])
    if path.suffix.lower() not in {".md", ".txt"} or len(filename) > 100:
        raise ValueError("共享仓库支持保存 .md 和 .txt，文件名最多 100 字符")
    if not content.strip() or len(content) > _MAX_TEXT_CHARS:
        raise ValueError("请提供正文，每份文档最多 12000 字符")
    root.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", suffix=".tmp",
            prefix=".", dir=root, delete=False,
        ) as handle:
            temp = Path(handle.name)
            handle.write(content)
        os.replace(temp, path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    return reference
