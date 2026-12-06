# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import logging
import os
import re
import subprocess
from typing import Any, Dict

from server.app.core_tool.agent_toolkit.common.types import Tool
from server.app.core_tool.agent_toolkit.tools.base import ToolBase

logger = logging.getLogger(__name__)

_TOOL_DESCRIPTION = (
    "克隆 Git 项目仓库到本地。用于：用户要求下载/克隆 GitHub、GitLab、Gitee 等平台的代码仓库。\n"
    "\n"
    "支持功能：\n"
    "- 完整克隆或浅克隆（depth 参数控制深度，默认浅克隆 depth=1）\n"
    "- 指定分支克隆\n"
    "- 自定义本地文件夹名\n"
    "\n"
    "项目保存在独立的 projects/ 目录下，不会被自动归档整理。"
)

_REPO_URL_PATTERN = re.compile(
    r"^(https?://|git@)[^\s]+\.git$|"
    r"^(https?://)(github\.com|gitlab\.com|gitee\.com|bitbucket\.org)/[^\s]+$"
)


def _extract_repo_name(repo_url: str) -> str:
    """从仓库 URL 中提取仓库名。"""
    url = repo_url.rstrip("/")
    if url.endswith(".git"):
        url = url[:-4]
    return url.rsplit("/", 1)[-1] or "project"


class GitCloneTool(ToolBase):
    """Agent toolkit tool for cloning Git repositories."""

    SERVER = "git_project"
    TOOL_NAME = "clone"

    def __init__(self, config: Any) -> None:
        super().__init__(config)
        self._projects_dir = os.path.join(self.output_dir, "projects")

    @classmethod
    def tool_key(cls) -> str:
        return f"{cls.SERVER}---{cls.TOOL_NAME}"

    async def connect(self) -> None:
        return None

    async def _get_tools_inner(self) -> Dict[str, Any]:
        return {
            self.SERVER: [
                Tool(
                    tool_name=self.TOOL_NAME,
                    server_name=self.SERVER,
                    description=_TOOL_DESCRIPTION,
                    parameters={
                        "type": "object",
                        "properties": {
                            "repo_url": {
                                "type": "string",
                                "description": "Git 仓库地址，如 https://github.com/user/repo",
                            },
                            "branch": {
                                "type": "string",
                                "description": "要克隆的分支名。不指定则使用仓库默认分支。",
                            },
                            "depth": {
                                "type": "integer",
                                "description": "浅克隆深度。默认 1（只取最新提交，节省空间）。设为 0 表示完整克隆。",
                            },
                            "folder_name": {
                                "type": "string",
                                "description": "本地文件夹名。默认使用仓库名。",
                            },
                        },
                        "required": ["repo_url"],
                        "additionalProperties": False,
                    },
                )
            ]
        }

    async def call_tool(self, server_name: str, *, tool_name: str, tool_args: dict) -> str:
        if tool_name != self.TOOL_NAME:
            return json.dumps({"success": False, "message": f"Unknown tool: {tool_name}"}, ensure_ascii=False)

        repo_url = str(tool_args.get("repo_url") or "").strip()
        if not repo_url:
            return json.dumps({"success": False, "message": "repo_url 不能为空"}, ensure_ascii=False)

        branch = str(tool_args.get("branch") or "").strip() or None
        depth = tool_args.get("depth")
        if depth is None:
            depth = 1
        else:
            depth = int(depth)
        folder_name = str(tool_args.get("folder_name") or "").strip() or _extract_repo_name(repo_url)

        target_dir = os.path.join(self._projects_dir, folder_name)

        # 目录已存在则提示
        if os.path.exists(target_dir):
            return json.dumps({
                "success": False,
                "message": f"目标目录已存在: {target_dir}。如需重新克隆，请先删除该目录。",
            }, ensure_ascii=False)

        os.makedirs(self._projects_dir, exist_ok=True)

        # 构建 git clone 命令
        cmd = ["git", "clone"]
        if depth > 0:
            cmd += ["--depth", str(depth)]
        if branch:
            cmd += ["--branch", branch]
        cmd += [repo_url, target_dir]

        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=300,
                cwd=self._projects_dir,
            )
        except subprocess.TimeoutExpired:
            return json.dumps({
                "success": False,
                "message": f"克隆超时（5分钟限制）: {repo_url}",
            }, ensure_ascii=False)
        except FileNotFoundError:
            return json.dumps({
                "success": False,
                "message": "git 命令未找到，请确认系统已安装 Git。",
            }, ensure_ascii=False)

        if result.returncode != 0:
            stderr = (result.stderr or "").strip()
            return json.dumps({
                "success": False,
                "message": f"git clone 失败 (exit {result.returncode}): {stderr}",
            }, ensure_ascii=False)

        # 统计克隆结果
        file_count = 0
        total_size = 0
        for root, dirs, files in os.walk(target_dir):
            # 跳过 .git 目录
            if ".git" in root.split(os.sep):
                continue
            file_count += len(files)
            for f in files:
                try:
                    total_size += os.path.getsize(os.path.join(root, f))
                except OSError:
                    pass

        size_mb = round(total_size / (1024 * 1024), 2)

        return json.dumps({
            "success": True,
            "path": target_dir,
            "repo_url": repo_url,
            "repo_name": folder_name,
            "branch": branch or "(default)",
            "depth": depth if depth > 0 else "full",
            "file_count": file_count,
            "size_mb": size_mb,
            "message": f"项目已克隆到 {target_dir}（{file_count} 个文件，{size_mb} MB）",
        }, ensure_ascii=False)
