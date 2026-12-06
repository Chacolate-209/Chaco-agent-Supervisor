from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Union

from typing_extensions import Literal, Required, TypedDict


class ToolCall(TypedDict, total=False):
    id: str
    index: int
    type: str
    tool_name: str
    arguments: str


class Tool(TypedDict, total=False):
    server_name: str
    tool_name: Required[str]
    description: Required[str]
    parameters: Dict[str, Any]


@dataclass
class Message:
    role: Literal["system", "user", "assistant", "tool"]
    content: Union[str, List[Dict[str, str]]] = ""
    tool_calls: List[ToolCall] = field(default_factory=list)
    tool_call_id: Optional[str] = None
    name: Optional[str] = None
    reasoning_content: str = ""
    id: str = ""
    partial: bool = False
    prefix: bool = False
    resources: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    completion_tokens: int = 0
    prompt_tokens: int = 0
    cached_tokens: int = 0
    cache_creation_input_tokens: int = 0
    api_calls: int = 1


@dataclass
class ToolResult:
    text: str
    resources: List[str] = field(default_factory=list)
    extra: Dict[str, Any] = field(default_factory=dict)

    @staticmethod
    def from_raw(raw: Any) -> "ToolResult":
        if isinstance(raw, str):
            return ToolResult(text=raw)
        if isinstance(raw, dict):
            return ToolResult(
                text=str(raw.get("text", "")),
                resources=list(raw.get("resources", [])),
                extra={k: v for k, v in raw.items() if k not in ["text", "resources"]},
            )
        raise TypeError("tool_call_result must be str or dict")
