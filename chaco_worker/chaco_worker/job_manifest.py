"""Signed, file-centred job manifests for the Worker v2 transport.

The master is the control plane.  A worker accepts only a bounded, signed job
package and returns files declared by its result manifest; it never receives a
path into the master's filesystem.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List


JOB_PROTOCOL = "worker-file/v2"
MAX_JOB_BYTES = 50 * 1024 * 1024
_JOB_ID = re.compile(r"^wjob-[A-Za-z0-9][A-Za-z0-9_-]{7,63}$")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def canonical_json(value: Dict[str, Any]) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def sign_manifest(manifest: Dict[str, Any], secret: str) -> str:
    if not str(secret or ""):
        raise ValueError("worker shared token is required to sign a job")
    return hmac.new(str(secret).encode("utf-8"), canonical_json(manifest), hashlib.sha256).hexdigest()


def verify_manifest_signature(manifest: Dict[str, Any], signature: str, secret: str) -> bool:
    if not str(signature or "") or not str(secret or ""):
        return False
    expected = sign_manifest(manifest, secret)
    return hmac.compare_digest(expected, str(signature).strip().lower())


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def normalize_relative_path(value: Any) -> str:
    text = str(value or "").replace("\\", "/").strip().lstrip("/")
    parts = [part for part in text.split("/") if part and part != "."]
    if not parts or any(part == ".." for part in parts):
        raise ValueError("illegal relative path")
    return "/".join(parts)


def _as_positive_size(value: Any, *, name: str) -> int:
    try:
        size = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be an integer") from exc
    if size < 0 or size > MAX_JOB_BYTES:
        raise ValueError(f"{name} out of range")
    return size


def _validate_files(files: Any, *, require_field: bool) -> List[Dict[str, Any]]:
    if not isinstance(files, list):
        raise ValueError("inputs must be a list")
    normalized: List[Dict[str, Any]] = []
    seen_paths = set()
    for index, item in enumerate(files):
        if not isinstance(item, dict):
            raise ValueError(f"inputs[{index}] must be an object")
        path = normalize_relative_path(item.get("path"))
        if path in seen_paths:
            raise ValueError("duplicate input path")
        seen_paths.add(path)
        digest = str(item.get("sha256") or "").strip().lower()
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError(f"inputs[{index}].sha256 must be a SHA-256 hex digest")
        entry = {"path": path, "sha256": digest, "size": _as_positive_size(item.get("size"), name="input size")}
        if require_field:
            field = str(item.get("field") or "").strip()
            if not re.fullmatch(r"input_[0-9]{1,3}", field):
                raise ValueError(f"inputs[{index}].field is invalid")
            entry["field"] = field
        normalized.append(entry)
    if sum(item["size"] for item in normalized) > MAX_JOB_BYTES:
        raise ValueError("total input size exceeds limit")
    return normalized


def validate_job_manifest(value: Any, *, now: datetime | None = None) -> Dict[str, Any]:
    """Validate and normalize the external job contract without changing it."""
    if not isinstance(value, dict):
        raise ValueError("manifest must be an object")
    if str(value.get("protocol") or "") != JOB_PROTOCOL:
        raise ValueError("unsupported job protocol")
    job_id = str(value.get("job_id") or "").strip()
    if not _JOB_ID.fullmatch(job_id):
        raise ValueError("invalid job_id")
    task = value.get("task")
    if not isinstance(task, dict) or not str(task.get("goal") or "").strip():
        raise ValueError("task.goal is required")
    issued_at = str(value.get("issued_at") or "").strip()
    expires_at = str(value.get("expires_at") or "").strip()
    try:
        expiry = datetime.fromisoformat(expires_at.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("expires_at must be ISO-8601") from exc
    current = now or datetime.now(timezone.utc)
    if expiry.tzinfo is None:
        raise ValueError("expires_at must include timezone")
    if expiry <= current.astimezone(timezone.utc):
        raise ValueError("job manifest has expired")
    permissions = value.get("permissions") if isinstance(value.get("permissions"), dict) else {}
    if str(permissions.get("read_scope") or "computer_readonly") != "computer_readonly":
        raise ValueError("read_scope must be computer_readonly")
    if str(permissions.get("write_scope") or "job_sandbox") != "job_sandbox":
        raise ValueError("write_scope must be job_sandbox")
    output_policy = value.get("output_policy") if isinstance(value.get("output_policy"), dict) else {}
    max_output_bytes = _as_positive_size(output_policy.get("max_bytes", MAX_JOB_BYTES), name="output max_bytes")
    return {
        "protocol": JOB_PROTOCOL,
        "job_id": job_id,
        "issued_at": issued_at,
        "expires_at": expires_at,
        "task": {
            "goal": str(task.get("goal") or "").strip(),
            **({"context": task["context"]} if isinstance(task.get("context"), dict) else {}),
            **({"tools_policy": task["tools_policy"]} if isinstance(task.get("tools_policy"), dict) else {}),
        },
        "inputs": _validate_files(value.get("inputs") or [], require_field=True),
        "permissions": {
            "read_scope": "computer_readonly",
            "write_scope": "job_sandbox",
            "allow_shell": bool(permissions.get("allow_shell", False)),
            "allow_cli": list(permissions.get("allow_cli") or []) if isinstance(permissions.get("allow_cli"), list) else [],
        },
        "output_policy": {"max_bytes": max_output_bytes},
    }


def build_result_manifest(*, job_id: str, artifacts: Iterable[Dict[str, Any]], status: str, result_text: str = "", error: str = "") -> Dict[str, Any]:
    files = []
    for item in artifacts:
        if not isinstance(item, dict):
            continue
        files.append({
            "path": normalize_relative_path(item.get("path")),
            "size": _as_positive_size(item.get("size"), name="artifact size"),
            "sha256": str(item.get("sha256") or "").strip().lower(),
        })
    return {
        "protocol": JOB_PROTOCOL,
        "kind": "result",
        "job_id": job_id,
        "finished_at": utc_now_iso(),
        "status": status,
        "result_text": str(result_text or ""),
        "error": str(error or ""),
        "artifacts": files,
    }
