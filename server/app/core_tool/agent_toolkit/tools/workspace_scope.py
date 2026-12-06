from pathlib import Path
from typing import Any, Literal

ResolveMode = Literal["read", "write"]


class WorkspaceScope:
    """Workspace-rooted path helper.

    - write: must stay under the work directory
    - read: may resolve absolute / home / escaped paths outside the work directory
    """

    def __init__(self, root_dir: str) -> None:
        root_text = str(root_dir or "").strip()
        self.root = Path(root_text or ".").resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def root_str(self) -> str:
        return str(self.root)

    def is_within(self, value: Path) -> bool:
        try:
            value.resolve().relative_to(self.root)
            return True
        except Exception:
            return False

    def ensure_within_scope(self, value: Path) -> Path:
        target = value.resolve()
        try:
            target.relative_to(self.root)
        except Exception as exc:  # pragma: no cover - defensive
            raise ValueError(
                f"path is outside workspace scope: {target} (root={self.root})"
            ) from exc
        return target

    def resolve(
        self,
        value: Any,
        *,
        default_to_root: bool = True,
        mode: ResolveMode = "write",
    ) -> Path:
        raw = str(value or "").strip()
        if not raw:
            if not default_to_root:
                raise ValueError("path is required")
            return self.root

        path = Path(raw).expanduser()
        if not path.is_absolute():
            path = self.root / path

        if mode == "read":
            # Host-wide lookup / read / copy-source is allowed.
            return path.resolve()
        return self.ensure_within_scope(path)
