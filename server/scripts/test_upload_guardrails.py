from __future__ import annotations

import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.file.chaco_file_manager import chaco_manager


def main() -> None:
    blocked = chaco_manager.upload_file(b"fake-binary", "dangerous.exe", target_dir="current_work/mobile_uploads")
    if blocked.get("success") is not False:
        raise AssertionError(f"expected blocked executable upload, got {blocked!r}")
    if blocked.get("error") != "blocked_file_type":
        raise AssertionError(f"expected blocked_file_type, got {blocked!r}")

    empty = chaco_manager.upload_file(b"", "empty.txt", target_dir="current_work/mobile_uploads")
    if empty.get("success") is not False:
        raise AssertionError(f"expected empty upload rejection, got {empty!r}")
    if empty.get("error") != "empty_file":
        raise AssertionError(f"expected empty_file, got {empty!r}")

    print("upload guardrail tests passed")


if __name__ == "__main__":
    main()
