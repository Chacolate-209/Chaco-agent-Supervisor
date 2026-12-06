"""Local device identity and remote helper-worker inventory.

Remote computers are lightweight ``chaco_worker`` helpers connected through
the signed Worker protocol. This module exposes only device identity, local
providers, and one-way remote Worker execution.
"""

from __future__ import annotations

import getpass
import os
import platform
import socket
from dataclasses import dataclass
from typing import Any, Dict, List

from server.app.core_tool.delegate_agent.children import load_children_registry, redact_child
from server.app.core_tool.delegate_agent.cli_install import detect_cli_installs
from server.app.core_tool.delegate_agent.provider_skills import (
    build_provider_skill_profiles,
    summarize_skill_profiles,
)


def _text(value: Any) -> str:
    return str(value or "").strip()


def _text_list(value: Any) -> List[str]:
    if isinstance(value, list):
        raw = value
    elif isinstance(value, str):
        raw = value.replace("，", ",").split(",")
    else:
        raw = []
    result: List[str] = []
    for item in raw:
        text = _text(item)
        if text and text not in result:
            result.append(text)
    return result


DEVICE_FIELDS = (
    "deviceId",
    "displayName",
    "siteName",
    "username",
    "description",
    "location",
    "owner",
    "purpose",
    "tags",
)


def normalize_device_config(value: Any, *, current: Dict[str, Any] | None = None) -> Dict[str, Any]:
    """Accept only local identity fields; transport settings belong to Workers."""

    incoming = value if isinstance(value, dict) else {}
    normalized = dict(current or {})
    for field in DEVICE_FIELDS:
        if field not in incoming:
            continue
        normalized[field] = _text_list(incoming[field]) if field == "tags" else _text(incoming[field])
    if not _text(normalized.get("deviceId")):
        normalized["deviceId"] = "local-chaco"
    if not _text(normalized.get("displayName")):
        normalized["displayName"] = "Local Chaco"
    if not _text(normalized.get("purpose")):
        normalized["purpose"] = "mixed"
    return normalized


def resolve_local_provider(config: Dict[str, Any], target_id: str) -> Dict[str, Any]:
    """Resolve a local CLI target without consulting any network registry."""

    raw_target = _text(target_id)
    provider_name = raw_target[6:] if raw_target.startswith("local-") else raw_target
    providers = config.get("providers") if isinstance(config.get("providers"), dict) else {}
    provider = providers.get(provider_name) if isinstance(providers.get(provider_name), dict) else None
    if not provider_name or provider is None or provider.get("enabled") is False:
        return {}
    return {
        "target_id": f"local-{provider_name}",
        "target_kind": "local_provider",
        "provider_name": provider_name,
        "provider": provider,
    }


def _system_profile() -> Dict[str, Any]:
    return {
        "platform": platform.system(),
        "platform_release": platform.release(),
        "machine": platform.machine(),
        "hostname": socket.gethostname(),
        "python": platform.python_version(),
    }


def _system_summary(profile: Dict[str, Any]) -> str:
    parts = [
        _text(profile.get("platform")),
        _text(profile.get("platform_release")),
        _text(profile.get("machine")),
    ]
    return " · ".join(part for part in parts if part)


def build_provider_profiles(providers: Dict[str, Any] | None) -> List[Dict[str, Any]]:
    installs = detect_cli_installs()
    rows: List[Dict[str, Any]] = []
    for name, raw in (providers or {}).items():
        if not isinstance(raw, dict) or raw.get("enabled") is False:
            continue
        install = installs.get(str(name), {})
        required_env = _text_list(raw.get("requiredEnv"))
        missing_env = [key for key in required_env if not os.getenv(key)]
        skills = build_provider_skill_profiles(str(name), raw)
        rows.append(
            {
                "name": str(name),
                "enabled": True,
                "available": bool(install.get("binary_available")) and not missing_env,
                "binary": _text(install.get("binary")),
                "binary_path": _text(install.get("binary_path")),
                "timeout_sec": int(raw.get("timeoutSec") or 300),
                "workdir": _text(raw.get("workdir")),
                "required_env": required_env,
                "missing_env": missing_env,
                "skills": skills,
                "skill_count": len(skills),
                "skill_summary": summarize_skill_profiles(skills),
            }
        )
    rows.sort(key=lambda item: item["name"])
    return rows


@dataclass(frozen=True)
class LocalDeviceInfo:
    device_id: str
    display_name: str
    site_name: str
    username: str
    description: str
    location: str
    owner: str
    purpose: str
    tags: List[str]
    system_profile: Dict[str, Any]
    system_summary: str
    provider_profiles: List[Dict[str, Any]]
    provider_summary: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "device_id": self.device_id,
            "display_name": self.display_name,
            "site_name": self.site_name,
            "username": self.username,
            "description": self.description,
            "location": self.location,
            "owner": self.owner,
            "purpose": self.purpose,
            "tags": list(self.tags),
            "system_profile": dict(self.system_profile),
            "system_summary": self.system_summary,
            "provider_profiles": [dict(item) for item in self.provider_profiles],
            "provider_summary": self.provider_summary,
        }


def build_local_device_info(config: Dict[str, Any] | None) -> LocalDeviceInfo:
    root = config if isinstance(config, dict) else {}
    device = root.get("device") if isinstance(root.get("device"), dict) else {}
    providers = root.get("providers") if isinstance(root.get("providers"), dict) else {}
    profile = _system_profile()
    provider_profiles = build_provider_profiles(providers)
    provider_summary = ", ".join(
        f"{item['name']}:{'ready' if item.get('available') else 'configured'}"
        for item in provider_profiles
    )
    device_id = _text(device.get("deviceId") or device.get("device_id")) or "local-chaco"
    return LocalDeviceInfo(
        device_id=device_id,
        display_name=_text(device.get("displayName") or device.get("display_name")) or "Local Chaco",
        site_name=_text(device.get("siteName") or device.get("site_name")),
        username=_text(device.get("username")) or getpass.getuser(),
        description=_text(device.get("description")),
        location=_text(device.get("location")),
        owner=_text(device.get("owner")),
        purpose=_text(device.get("purpose")) or "mixed",
        tags=_text_list(device.get("tags")),
        system_profile=profile,
        system_summary=_system_summary(profile),
        provider_profiles=provider_profiles,
        provider_summary=provider_summary,
    )


def list_remote_workers() -> List[Dict[str, Any]]:
    return [
        redact_child(item)
        for item in (load_children_registry().get("children") or [])
        if isinstance(item, dict)
    ]


def build_workbench_inventory(config: Dict[str, Any], *, selected_target: str = "") -> Dict[str, Any]:
    local = build_local_device_info(config).to_dict()
    local_targets: List[Dict[str, Any]] = []
    for profile in local.get("provider_profiles") or []:
        name = _text(profile.get("name"))
        if not name:
            continue
        target_id = f"local-{name}"
        local_targets.append(
            {
                "target_id": target_id,
                "target_kind": "local_provider",
                "provider_name": name,
                "name": name,
                "enabled": bool(profile.get("enabled")),
                "available": bool(profile.get("available")),
                "summary": local.get("provider_summary") or local.get("system_summary"),
                "skills": list(profile.get("skills") or []),
                "skill_count": int(profile.get("skill_count") or 0),
                "selected": selected_target == target_id,
                "metadata": {"provider_profile": profile},
            }
        )

    workers = list_remote_workers()
    worker_targets: List[Dict[str, Any]] = []
    for worker in workers:
        worker_id = _text(worker.get("child_id"))
        if not worker_id:
            continue
        target_id = f"worker:{worker_id}"
        caps = worker.get("caps") if isinstance(worker.get("caps"), dict) else {}
        worker_targets.append(
            {
                "target_id": target_id,
                "target_kind": "remote_worker",
                "worker_id": worker_id,
                "child_id": worker_id,
                "name": _text(worker.get("name")) or worker_id,
                "enabled": worker.get("enabled") is not False,
                "available": worker.get("enabled") is not False,
                "site_name": _text((worker.get("transport") or {}).get("base_url")),
                "purpose": "helper",
                "summary": "toolkit" + (f" · cli:{','.join(caps.get('cli') or [])}" if caps.get("cli") else ""),
                "caps": caps,
                "last_probe": worker.get("last_probe") if isinstance(worker.get("last_probe"), dict) else {},
                "selected": selected_target in {target_id, f"child:{worker_id}"},
            }
        )
    return {
        "local_device": local,
        "targets": local_targets + worker_targets,
        "local_targets": local_targets,
        "remote_workers": worker_targets,
    }
