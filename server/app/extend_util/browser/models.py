from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


TaskType = Literal["search", "extract_product", "login", "fill_form", "custom"]


class BrowserTask(BaseModel):
    task_type: TaskType = "custom"
    instruction: str = ""
    start_url: Optional[str] = None
    query: Optional[str] = None
    product_hint: Optional[str] = None
    login_username: Optional[str] = None
    login_password: Optional[str] = None
    form_data: Dict[str, str] = Field(default_factory=dict)
    max_steps: Optional[int] = None
    use_vision: bool = False
    step_timeout: Optional[int] = None
    max_failures: Optional[int] = None
    session_id: Optional[str] = None
    save_conversation_path: Optional[str] = None
    output_model_schema: Any = None


class BrowserRunResult(BaseModel):
    success: bool
    message: str
    final_result: str = ""
    structured_output: Any = None
    urls: List[str] = Field(default_factory=list)
    actions: List[str] = Field(default_factory=list)
    errors: List[str] = Field(default_factory=list)
    steps: int = 0
    duration_seconds: float = 0.0
    raw_history: Any = None
