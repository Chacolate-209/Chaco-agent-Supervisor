from dataclasses import dataclass
from typing import Any, Dict, Optional


@dataclass
class Runtime:
    should_stop: bool = False
    tag: Optional[str] = None
    round: int = 0
    def to_dict(self) -> Dict[str, Any]:
        return {
            "should_stop": self.should_stop,
            "tag": self.tag,
            "round": self.round,
        }
    def from_dict(self, data: Dict[str, Any]) -> None:
        self.should_stop = bool(data.get("should_stop", False))
        self.tag = data.get("tag")
        self.round = int(data.get("round", 0))
