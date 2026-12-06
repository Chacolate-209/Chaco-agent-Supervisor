from __future__ import annotations

from pathlib import Path
from typing import Tuple

__all__ = ["normalize_path"]


def normalize_path(path: str, project_dir: Path) -> Tuple[Path, str]:
    """
    规范化路径，返回绝对路径和相对路径。

    Args:
        path: 用户提供的路径（可以是相对路径或绝对路径）
        project_dir: 项目根目录（通常是 chaco_folder）

    Returns:
        (abs_path, rel_path): 绝对路径（Path对象）和相对路径（字符串）

    Examples:
        >>> normalize_path("test.txt", Path("/home/user/chaco"))
        (Path("/home/user/chaco/test.txt"), "test.txt")

        >>> normalize_path("/tmp/file.py", Path("/home/user/chaco"))
        (Path("/tmp/file.py"), "/tmp/file.py")
    """
    path_obj = Path(path)

    # 如果是绝对路径，直接返回
    if path_obj.is_absolute():
        abs_path = path_obj.resolve()
        # 尝试计算相对于项目目录的相对路径
        try:
            rel_path = str(abs_path.relative_to(project_dir))
        except ValueError:
            # 如果不在项目目录下，返回绝对路径字符串
            rel_path = str(abs_path)
        return abs_path, rel_path

    # 相对路径，相对于项目目录
    abs_path = (project_dir / path_obj).resolve()

    # 计算相对路径
    try:
        rel_path = str(abs_path.relative_to(project_dir))
    except ValueError:
        # 理论上不会发生，但以防万一
        rel_path = path

    return abs_path, rel_path

