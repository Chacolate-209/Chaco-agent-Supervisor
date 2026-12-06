from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.views.workspace import _delete_workspace_file_record


def main() -> int:
    source = Path("library/selected.md")
    trash_record = {"trash_id": "trash-test", "knowledge_enabled": True}

    with patch(
        "server.app.views.workspace.file_summary_manager.get_summary",
        return_value={"summary": "selected source"},
    ), patch(
        "server.app.views.workspace.file_summary_manager.remove_summary",
    ), patch(
        "server.app.views.workspace.manual_knowledge_base.enrolled_paths",
        return_value={"library/selected.md"},
    ), patch(
        "server.app.views.workspace.manual_knowledge_base.remove",
    ) as remove, patch(
        "server.app.views.workspace.move_to_trash",
        return_value=trash_record,
    ) as move, patch(
        "server.app.views.workspace._delete_vector_summary",
    ), patch(
        "server.app.views.workspace.remove_recent_import_path",
    ), patch(
        "server.app.views.workspace.mark_delivery_file_deleted",
    ):
        result = _delete_workspace_file_record(source, "library/selected.md")

    assert result == trash_record, result
    assert move.call_args.kwargs["knowledge_enabled"] is True, move.call_args
    remove.assert_called_once_with("library/selected.md")
    print("test_workspace_manual_knowledge_lifecycle: ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
