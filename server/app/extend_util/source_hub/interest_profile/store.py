from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from server.app.extend_util.source_hub.paths import (
    channel_specialty_path,
    global_interest_profile_path,
    interest_profile_dir,
)

from .models import ChannelSpecialty, GlobalInterestProfile


DEFAULT_GLOBAL_PROFILE = GlobalInterestProfile(
    skills=["Python", "web development"],
    interests=["AI agent", "开源工具", "开发者工具"],
    core_interests=["AI agent", "开源工具", "开发者工具"],
    interest_weights={"AI agent": 0.9, "开源工具": 0.75, "开发者工具": 0.6},
    goal="发现值得跟进的开源项目与工具",
    level="intermediate",
    content_preferences=["project", "product", "model"],
    preferred_sources=["github"],
)


class InterestProfileStore:
    def ensure_defaults(self) -> GlobalInterestProfile:
        path = global_interest_profile_path()
        if not path.exists():
            self.save_global(DEFAULT_GLOBAL_PROFILE)
            return DEFAULT_GLOBAL_PROFILE
        return self.get_global()

    def get_global(self) -> GlobalInterestProfile:
        path = global_interest_profile_path()
        if not path.exists():
            return GlobalInterestProfile.from_dict(DEFAULT_GLOBAL_PROFILE.to_dict())
        data = _read_json(path)
        return GlobalInterestProfile.from_dict(data)

    def save_global(self, payload: GlobalInterestProfile | Dict[str, Any]) -> GlobalInterestProfile:
        profile = (
            payload
            if isinstance(payload, GlobalInterestProfile)
            else GlobalInterestProfile.from_dict(payload)
        )
        # Keep core_interests aligned when empty.
        if not profile.core_interests and profile.interests:
            profile.core_interests = list(profile.interests)
        if not profile.interests and profile.core_interests:
            profile.interests = list(profile.core_interests)
        _write_json(global_interest_profile_path(), profile.to_dict())
        return profile

    def get_specialty(self, channel_id: str) -> ChannelSpecialty:
        cid = str(channel_id or "").strip()
        path = channel_specialty_path(cid)
        if not path.exists():
            return ChannelSpecialty(channel_id=cid)
        data = _read_json(path)
        return ChannelSpecialty.from_dict(data, channel_id=cid)

    def save_specialty(
        self,
        channel_id: str,
        payload: ChannelSpecialty | Dict[str, Any],
    ) -> ChannelSpecialty:
        cid = str(channel_id or "").strip()
        if not cid:
            raise ValueError("channel_id is required")
        specialty = (
            payload
            if isinstance(payload, ChannelSpecialty)
            else ChannelSpecialty.from_dict(payload, channel_id=cid)
        )
        specialty.channel_id = cid
        _write_json(channel_specialty_path(cid), specialty.to_dict())
        return specialty

    def list_specialties(self) -> List[ChannelSpecialty]:
        root = interest_profile_dir() / "channels"
        if not root.exists():
            return []
        rows: List[ChannelSpecialty] = []
        for path in sorted(root.glob("*.json")):
            data = _read_json(path)
            rows.append(ChannelSpecialty.from_dict(data, channel_id=path.stem))
        return rows

    def delete_specialty(self, channel_id: str) -> bool:
        path = channel_specialty_path(channel_id)
        if not path.exists():
            return False
        path.unlink()
        return True


def _read_json(path: Path) -> Dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _write_json(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


interest_profile_store = InterestProfileStore()
