from __future__ import annotations

# Backward-compatibility shim.
# New code should import:
# - file_text_reader.read_file_text
# - file_reference_builder.build_reference_report

from server.app.core_tool.file.file_agent.tools.file_text_reader import *  # noqa: F401,F403
from server.app.core_tool.file.file_agent.tools.file_reference_builder import build_reference_report

__all__ = [name for name in globals() if not name.startswith("_")]
