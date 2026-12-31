from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.core.library_ops import _is_explicit_approval
from server.app.core_tool.core.library_policy import is_library_manager_conversation
from server.app.prompt.supervisor_prompt_v2 import render_task_processing_prompt


def verify_policy_and_prompt() -> None:
    assert is_library_manager_conversation("single_user_main")
    assert not is_library_manager_conversation("project-conversation")
    assert _is_explicit_approval("确认整理 ABCD1234", "ABCD1234")
    assert _is_explicit_approval("好的，确认整理 ABCD1234", "ABCD1234")
    assert not _is_explicit_approval("不要执行 ABCD1234", "ABCD1234")
    assert not _is_explicit_approval("确认一下 ABCD1234", "ABCD1234")

    home = render_task_processing_prompt(["file", "library"], library_manager=True)
    other = render_task_processing_prompt(["file"], library_manager=False)
    assert "library(operation" in home
    assert "文件库管理（仅主页会话）" in home
    for marker in ("promote", "restore", "trash", "duplicates", "refresh"):
        assert marker in home
    assert "library(operation" not in other
    assert "文件库管理（仅主页会话）" not in other


def verify_ops_in_isolated_data_root() -> None:
    code = r'''
import json
import os
from pathlib import Path
from server.app.core_tool.core.library_ops import (
    apply_plan, clear_pending_plan, create_plan, list_duplicate_groups,
    list_library_trash, promote_exchange_files, refresh_library_indexes,
)

root = Path(os.environ["CHACO_DATA_PATH"]).resolve()
library = root / "chaco" / "library"
exchange = root / "chaco" / "temp" / "exchange" / "batch1"
library.mkdir(parents=True, exist_ok=True)
exchange.mkdir(parents=True, exist_ok=True)
(library / "a.md").write_text("hello\n", encoding="utf-8")
(exchange / "x.md").write_text("exchange\n", encoding="utf-8")
(exchange / "meta.json").write_text('{"files":[{"name":"x.md"}]}', encoding="utf-8")

plan = create_plan("single_user_main", [{"action": "rename", "path": "library/a.md", "new_name": "b.md"}])
assert (library / "a.md").is_file()
blocked = apply_plan("single_user_main", plan["plan_id"], "整理文件库")
assert blocked.get("approval_required") is True
assert (library / "a.md").is_file()
applied = apply_plan("single_user_main", plan["plan_id"], "确认整理 " + plan["plan_id"])
assert applied["success"] is True and (library / "b.md").is_file()

plan = create_plan("single_user_main", [{"action": "move", "path": "library/b.md", "to_dir": "library/papers"}])
applied = apply_plan("single_user_main", plan["plan_id"], "确认整理 " + plan["plan_id"])
assert applied["success"] is True and (library / "papers" / "b.md").is_file()

plan = create_plan("single_user_main", [{"action": "delete", "path": "library/papers/b.md"}])
applied = apply_plan("single_user_main", plan["plan_id"], "确认整理 " + plan["plan_id"])
assert applied["success"] is True and not (library / "papers" / "b.md").exists()
trash_id = applied["applied"][0]["trash_id"]
assert trash_id
trash = list_library_trash("single_user_main")
assert any(item["trash_id"] == trash_id for item in trash["items"])
plan = create_plan("single_user_main", [{"action": "restore", "trash_id": trash_id}])
applied = apply_plan("single_user_main", plan["plan_id"], "确认整理 " + plan["plan_id"])
assert applied["success"] is True and (library / "papers" / "b.md").is_file()
assert not list_library_trash("single_user_main")["items"]

import shutil
from server.app.core_tool.file.chaco_file_manager import chaco_manager
shutil.copyfile(library / "papers" / "b.md", library / "b-copy.md")
chaco_manager._register_file_after_move(library / "b-copy.md")
duplicates = list_duplicate_groups("single_user_main")
assert any(
    "library/b-copy.md" in group["paths"]
    for group in duplicates["groups"]
), duplicates
refreshed = refresh_library_indexes("single_user_main")
assert refreshed["success"] is True
plan = create_plan("single_user_main", [{"action": "delete", "path": "library/b-copy.md"}])
assert clear_pending_plan() is True
try:
    apply_plan("single_user_main", plan["plan_id"], "确认整理 " + plan["plan_id"])
except ValueError:
    pass
else:
    raise AssertionError("cleared plan should not apply")
assert (library / "b-copy.md").is_file()

promoted = promote_exchange_files("single_user_main", ["exchange/batch1/x.md"])
assert promoted["success"] is True
assert any(path.name.startswith("x") and path.is_file() for path in library.iterdir())
try:
    create_plan("other-conversation", [{"action": "delete", "path": "library/whatever.md"}])
except PermissionError:
    pass
else:
    raise AssertionError("non-home conversation should not create plans")
print(json.dumps({"ok": True}))
'''
    with TemporaryDirectory() as temp_dir:
        env = dict(os.environ)
        env["CHACO_DATA_PATH"] = temp_dir
        completed = subprocess.run(
            [sys.executable, "-c", code],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
        )
        if completed.returncode != 0:
            raise AssertionError(completed.stderr or completed.stdout)
        payload = json.loads(completed.stdout.strip().splitlines()[-1])
        assert payload.get("ok") is True


if __name__ == "__main__":
    verify_policy_and_prompt()
    verify_ops_in_isolated_data_root()
    print("library manager tests passed")
