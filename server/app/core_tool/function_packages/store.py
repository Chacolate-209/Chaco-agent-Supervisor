"""Filesystem store for workbench function packages under data/function_packages."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from server.app.core_tool.core.global_params import DATA_PATH


def _safe_id(value: str) -> str:
    text = re.sub(r"[^\w.\-]+", "_", str(value or "").strip())
    return text[:120] or "package"


class FunctionPackageStore:
    def __init__(self, root: Path | None = None) -> None:
        self.root = (root or (Path(DATA_PATH).resolve() / "function_packages")).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def package_dir(self, package_id: str) -> Path:
        return self.root / _safe_id(package_id)

    def list_packages(self) -> List[Dict[str, Any]]:
        rows: List[Dict[str, Any]] = []
        if not self.root.exists():
            return rows
        for path in sorted(self.root.iterdir()):
            if not path.is_dir():
                continue
            meta = self.read_manifest(path.name)
            if not meta:
                continue
            rows.append(meta)
        return rows

    def read_manifest(self, package_id: str) -> Optional[Dict[str, Any]]:
        pkg_dir = self.package_dir(package_id)
        manifest_path = pkg_dir / "package.json"
        if not manifest_path.is_file():
            return None
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception:
            return None
        if not isinstance(data, dict):
            return None
        pid = str(data.get("id") or package_id).strip() or package_id
        tools = data.get("tools") if isinstance(data.get("tools"), list) else []
        return {
            "id": pid,
            "title": str(data.get("title") or pid).strip() or pid,
            "description": str(data.get("description") or "").strip(),
            "version": str(data.get("version") or "").strip(),
            "runtime": data.get("runtime") if isinstance(data.get("runtime"), dict) else {},
            "tools": [item for item in tools if isinstance(item, dict)],
            "tool_count": len([item for item in tools if isinstance(item, dict)]),
            "path": str(pkg_dir),
            "enabled": data.get("enabled") is not False,
        }

    def get(self, package_id: str) -> Optional[Dict[str, Any]]:
        return self.read_manifest(package_id)


function_package_store = FunctionPackageStore()
