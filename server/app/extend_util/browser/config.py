from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Literal, Optional

from pydantic import BaseModel, Field


class LLMSettings(BaseModel):
    provider: Literal["browser_use", "openai", "project_chat_llm"] = "project_chat_llm"
    model: Optional[str] = None
    api_key_env: str = "OPENAI_API_KEY"
    extra: Dict[str, Any] = Field(default_factory=dict)


class BrowserSettings(BaseModel):
    headless: bool = False
    browser_type: str = "chromium"
    keep_alive: bool = True
    width: int = 1280
    height: int = 800
    executable_path: Optional[str] = None
    user_data_dir: Optional[str] = None
    profile_directory: Optional[str] = None
    record_video_dir: Optional[str] = None

    def normalized_video_dir(self) -> Optional[str]:
        if not self.record_video_dir:
            return None
        return str(Path(self.record_video_dir).expanduser())


class AutomationSettings(BaseModel):
    llm: LLMSettings = Field(default_factory=LLMSettings)
    browser: BrowserSettings = Field(default_factory=BrowserSettings)
    default_max_steps: int = 20
    default_step_timeout: int = 120
    default_max_failures: int = 3
