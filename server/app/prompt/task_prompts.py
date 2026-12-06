"""Runtime prompts for the supervisor task router.

The canonical prompt lives in ``supervisor_prompt_v2``. This module remains as
the stable import path used by the task processor and verification scripts.
"""

from server.app.prompt.supervisor_prompt_v2 import (
    current_prompt_template,
    render_task_processing_prompt,
    task_processing_prompt,
)

__all__ = ["task_processing_prompt", "render_task_processing_prompt", "current_prompt_template"]
