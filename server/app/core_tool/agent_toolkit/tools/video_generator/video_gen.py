import os
from types import SimpleNamespace
from typing import Any, Dict

from server.app.core_tool.agent_toolkit.common.types import Tool
from server.app.core_tool.agent_toolkit.tools.base import ToolBase


def _ensure_namespace(data: Any) -> Any:
    if isinstance(data, dict):
        return SimpleNamespace(**{k: _ensure_namespace(v) for k, v in data.items()})
    return data


class VideoGenerator(ToolBase):
    SERVER_NAME = "video_generator"

    def __init__(self, config: Any):
        super().__init__(config)
        self.result_dir = os.path.join(self.output_dir, "generated", "videos")
        video_cfg = self._get_video_config()
        self.generator_type = str(getattr(video_cfg, "type", "dashscope")).strip().lower()
        self.generator = None

    def _get_video_config(self) -> Any:
        tools_cfg = getattr(self.config, "tools", None)
        video_cfg = getattr(tools_cfg, "video_generator", None) if tools_cfg else None
        if video_cfg is None:
            video_cfg = getattr(self.config, "video_generator", None)
        if video_cfg is None:
            video_cfg = SimpleNamespace(type="dashscope")
            if tools_cfg is None:
                setattr(self.config, "tools", SimpleNamespace())
                tools_cfg = getattr(self.config, "tools")
            setattr(tools_cfg, "video_generator", video_cfg)
            setattr(self.config, "video_generator", video_cfg)
        video_cfg = _ensure_namespace(video_cfg)
        setattr(getattr(self.config, "tools"), "video_generator", video_cfg)
        setattr(self.config, "video_generator", video_cfg)
        return video_cfg

    async def connect(self) -> None:
        return None

    def _ensure_generator(self) -> Any:
        if self.generator is not None:
            return self.generator

        os.makedirs(self.result_dir, exist_ok=True)
        if self.generator_type == "dashscope":
            from .ds_video_gen import DSVideoGenerator

            self.generator = DSVideoGenerator(self.config, self.result_dir)
        else:
            raise ValueError(f"Unsupported video generator type: {self.generator_type}")
        return self.generator

    async def _get_tools_inner(self) -> Dict[str, Any]:
        return {
            self.SERVER_NAME: [
                Tool(
                    tool_name="generate_video",
                    server_name=self.SERVER_NAME,
                    description=(
                        "根据文本提示词生成视频，返回视频文件路径。用于：用户要求生成/制作视频片段。"
                    ),
                    parameters={
                        "type": "object",
                        "properties": {
                            "positive_prompt": {
                                "type": "string",
                                "description": "The prompt for video generation.",
                            },
                            "size": {
                                "type": "string",
                                "description": "Optional output size, e.g. 1280x720.",
                            },
                            "seconds": {
                                "type": "integer",
                                "description": "Video duration in seconds, e.g. 4/8/12.",
                            },
                        },
                        "required": ["positive_prompt"],
                        "additionalProperties": True,
                    },
                )
            ]
        }

    async def generate_video(
        self,
        positive_prompt: str,
        size: str = "1280x720",
        seconds: int = 4,
        **kwargs,
    ) -> str:
        generator = self._ensure_generator()
        return await generator.generate_video(
            positive_prompt=positive_prompt,
            size=size,
            seconds=seconds,
            **kwargs,
        )

    async def call_tool(self, server_name: str, *, tool_name: str, tool_args: dict) -> str:
        if tool_name != "generate_video":
            return f"Unknown video_generator tool: {tool_name}"
        try:
            return await self.generate_video(**(tool_args or {}))
        except Exception as e:
            return f"Generate video failed: {e}"
