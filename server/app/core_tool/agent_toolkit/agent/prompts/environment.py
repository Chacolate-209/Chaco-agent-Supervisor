from __future__ import annotations

import platform as _platform
from datetime import datetime, timezone
from typing import Optional


def build_environment_section(
    *,
    work_dir: str = "",
    model_name: str = "",
    platform_info: Optional[str] = None,
) -> str:
    """构建环境上下文 section，参考 claude-code 的 computeSimpleEnvInfo 模式。

    包含：工作目录、操作系统、当前日期、模型信息。
    """
    cwd = str(work_dir or "").strip() or "."
    plat = (
        str(platform_info or "").strip()
        or f"{_platform.system()} {_platform.release()}"
    ).strip()
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    blocks = [
        "## 环境信息",
        f"- 工作目录: {cwd}（调度器路径下这是 toolkit 专用材料区；写/改/删/建目录与 shell 工作目录限此处，"
        "其他执行器通过任务包副本获取文件，不直接写这里；查找/阅读/复制进工作区可访问本机其他路径）",
        f"- 平台: {plat}",
        f"- 日期: {today}",
    ]
    if model_name:
        blocks.append(f"- 模型: {model_name}")

    return "\n".join(blocks).strip()
