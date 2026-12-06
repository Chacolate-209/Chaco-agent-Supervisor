from __future__ import annotations

"""Persistent library of generated / user source packs under data/topic_news/source_packs/."""

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from server.app.extend_util.source_hub.paths import project_root

from .text_utils import normalize_space, stable_id


def source_packs_library_dir() -> Path:
    path = project_root() / "data" / "topic_news" / "source_packs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def normalize_pack_id(value: str) -> str:
    raw = str(value or "").strip().lower()
    if not raw:
        return ""
    raw = re.sub(r"\s+", "-", raw)
    raw = re.sub(r"[^a-z0-9_.-]+", "-", raw)
    raw = re.sub(r"-{2,}", "-", raw).strip("-._")
    return raw[:80]


def list_library_packs() -> List[Dict[str, Any]]:
    root = source_packs_library_dir()
    out: List[Dict[str, Any]] = []
    for path in sorted(root.glob("*.json")):
        pack = load_library_pack(path.stem)
        if pack:
            out.append(pack)
    return out


def library_packs_map() -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for pack in list_library_packs():
        pack_id = normalize_pack_id(str(pack.get("pack_id") or ""))
        if pack_id:
            out[pack_id] = pack
    return out


def load_library_pack(pack_id: str) -> Optional[Dict[str, Any]]:
    safe = normalize_pack_id(pack_id)
    if not safe:
        return None
    path = source_packs_library_dir() / f"{safe}.json"
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    data["pack_id"] = safe
    data.setdefault("name", safe)
    data["builtin"] = False
    data["source"] = "library"
    return data


def save_library_pack(pack: Dict[str, Any], *, pack_id: str = "") -> Dict[str, Any]:
    data = dict(pack or {})
    safe = normalize_pack_id(pack_id or str(data.get("pack_id") or data.get("id") or data.get("name") or ""))
    if not safe:
        safe = stable_id("pack", str(data.get("name") or "topic"))[:24]
        safe = normalize_pack_id(safe) or f"pack-{safe}"
    data["pack_id"] = safe
    data["name"] = normalize_space(data.get("name") or safe) or safe
    data["builtin"] = False
    data["source"] = "library"
    # Strip host-only fields not needed on disk.
    payload = {
        key: value
        for key, value in data.items()
        if key
        not in {
            "feed_count",
            "rsshub_feed_count",
            "google_query_count",
            "trusted_domain_count",
        }
    }
    path = source_packs_library_dir() / f"{safe}.json"
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
    return payload


def delete_library_pack(pack_id: str) -> bool:
    safe = normalize_pack_id(pack_id)
    if not safe:
        return False
    path = source_packs_library_dir() / f"{safe}.json"
    if not path.exists():
        return False
    path.unlink()
    return True
