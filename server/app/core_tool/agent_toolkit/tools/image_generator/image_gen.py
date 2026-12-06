import os
from types import SimpleNamespace
from typing import Any, Dict

from server.app.core_tool.agent_toolkit.common.types import Tool
from server.app.core_tool.agent_toolkit.tools.base import ToolBase


def _ensure_namespace(data: Any) -> Any:
    if isinstance(data, dict):
        return SimpleNamespace(**{k: _ensure_namespace(v) for k, v in data.items()})
    return data


class ImageGenerator(ToolBase):
    SERVER_NAME = "image_generator"

    def __init__(self, config: Any):
        super().__init__(config)
        self.result_dir = os.path.join(self.output_dir, "generated", "images")
        image_cfg = self._get_image_config()
        self.generator_type = str(getattr(image_cfg, "type", "dashscope")).strip().lower()
        self.generator = None

    def _get_image_config(self) -> Any:
        tools_cfg = getattr(self.config, "tools", None)
        image_cfg = getattr(tools_cfg, "image_generator", None) if tools_cfg else None
        if image_cfg is None:
            image_cfg = getattr(self.config, "image_generator", None)
        if image_cfg is None:
            image_cfg = SimpleNamespace(type="dashscope")
            if tools_cfg is None:
                setattr(self.config, "tools", SimpleNamespace())
                tools_cfg = getattr(self.config, "tools")
            setattr(tools_cfg, "image_generator", image_cfg)
            setattr(self.config, "image_generator", image_cfg)
        image_cfg = _ensure_namespace(image_cfg)
        setattr(getattr(self.config, "tools"), "image_generator", image_cfg)
        setattr(self.config, "image_generator", image_cfg)
        return image_cfg

    async def connect(self) -> None:
        return None

    def _ensure_generator(self) -> Any:
        if self.generator is not None:
            return self.generator

        os.makedirs(self.result_dir, exist_ok=True)
        if self.generator_type == "modelscope":
            from .ms_image_gen import MSImageGenerator

            self.generator = MSImageGenerator(self.config, self.result_dir)
        elif self.generator_type == "dashscope":
            from .ds_image_gen import DSImageGenerator

            self.generator = DSImageGenerator(self.config, self.result_dir)
        elif self.generator_type == "google":
            from .google_image_gen import GoogleImageGenerator

            self.generator = GoogleImageGenerator(self.config, self.result_dir)
        else:
            raise ValueError(f"Unsupported image generator type: {self.generator_type}")
        return self.generator

    async def _get_tools_inner(self) -> Dict[str, Any]:
        return {
            self.SERVER_NAME: [
                Tool(
                    tool_name="generate_image",
                    server_name=self.SERVER_NAME,
                    description=(
                        "根据文本提示词生成图片，返回图片路径。用于：用户要求画图、生成插图、创意图片。"
                    ),
                    parameters={
                        "type": "object",
                        "properties": {
                            "positive_prompt": {
                                "type": "string",
                                "description": "The prompt for image generation.",
                            },
                            "negative_prompt": {
                                "type": "string",
                                "description": "Optional negative prompt.",
                            },
                            "size": {
                                "type": "string",
                                "description": "Optional output size, e.g. 1024x1024.",
                            },
                            "ratio": {
                                "type": "string",
                                "description": "Optional aspect ratio for providers that support it.",
                            },
                        },
                        "required": ["positive_prompt"],
                        "additionalProperties": True,
                    },
                )
            ]
        }

    async def generate_image(
        self,
        positive_prompt: str,
        negative_prompt: str = None,
        size: str = None,
        ratio: str = None,
        **kwargs,
    ) -> str:
        generator = self._ensure_generator()
        return await generator.generate_image(
            positive_prompt=positive_prompt,
            negative_prompt=negative_prompt,
            size=size,
            ratio=ratio,
            **kwargs,
        )

    async def call_tool(self, server_name: str, *, tool_name: str, tool_args: dict) -> str:
        if tool_name != "generate_image":
            return f"Unknown image_generator tool: {tool_name}"
        try:
            return await self.generate_image(**(tool_args or {}))
        except Exception as e:
            return f"Generate image failed: {e}"
