from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class SystemPromptSection:
    """A single section of the system prompt, identified by name and ordered by priority."""

    name: str
    content: str
    priority: int = 0

    def as_block(self) -> str:
        return str(self.content or "").strip()


class SystemPromptBuilder:
    """Collect sections from multiple layers (base, tools, env, custom) and merge into
    a single system prompt string.

    Usage::

        builder = SystemPromptBuilder()
        builder.add_section(SystemPromptSection("base", BASE, priority=0))
        builder.add_sections(tool_manager.collect_tool_prompt_sections())
        builder.add_section(SystemPromptSection("env", env_section, priority=99))
        prompt = builder.build()
    """

    def __init__(self) -> None:
        self._sections: List[SystemPromptSection] = []

    def add_section(self, section: Optional[SystemPromptSection]) -> None:
        if section is None:
            return
        text = section.as_block()
        if not text:
            return
        self._sections.append(
            SystemPromptSection(
                name=section.name,
                content=text,
                priority=section.priority,
            )
        )

    def add_sections(self, sections: Optional[List[SystemPromptSection]]) -> None:
        if not sections:
            return
        for section in sections:
            self.add_section(section)

    def build(self) -> str:
        """Sort sections by priority and join with double-newline separators."""
        sorted_sections = sorted(self._sections, key=lambda s: (s.priority, s.name))
        blocks: List[str] = []
        for section in sorted_sections:
            text = section.as_block()
            if text:
                blocks.append(text)
        return "\n\n".join(blocks).strip()

    def collect_metadata(self) -> Dict[str, Any]:
        """Return metadata about assembled sections for debugging."""
        return {
            "section_count": len(self._sections),
            "sections": [
                {"name": s.name, "priority": s.priority, "chars": len(s.content)}
                for s in sorted(self._sections, key=lambda s: (s.priority, s.name))
            ],
        }
