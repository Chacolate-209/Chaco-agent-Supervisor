"""Master-side registry of lightweight helper workers (Tailscale IP bound)."""

from __future__ import annotations

import copy
import hashlib
import hmac
import io
import ipaddress
import json
import os
import re
import shutil
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, BinaryIO, Dict, List, Optional
from urllib.parse import urlparse

import requests

from server.app.core_tool.core.global_params import DATA_PATH
# Retired review cache compatibility (new handovers use temp/exchange).
def delivery_metadata_by_path():
    return {}


def is_registered_transfer_path(_path):
    return True


def register_existing_staging_file(*_args, **_kwargs):
    return {}


def mark_delivery_file_deleted(*_args, **_kwargs):
    return None



try:
    from server.app.core_tool.core.global_params import CHACO_TEMP_DIR
except ImportError:
    CHACO_TEMP_DIR = str(Path(DATA_PATH) / "chaco" / "temp")
# Keep in sync with chaco_worker.WORKER_PROTOCOL (helper package lives at repo root).
WORKER_PROTOCOL = "chaco-worker/v1"

# Windows proxy auto-detection (WinINET registry / env vars) routes LAN and
# Tailscale traffic through a local HTTP proxy, which answers 502 for private
# addresses.  Worker links are direct socket connections, so the session must
# ignore every ambient proxy setting.
def _new_worker_session() -> requests.Session:
    session = requests.Session()
    session.trust_env = False
    session.proxies = {"http": None, "https": None}
    # Hypercorn closes idle keep-alive sockets; reusing a pooled connection then
    # fails with RemoteDisconnected.  Worker links are low-frequency, so a fresh
    # socket per request is cheaper than these spurious failures.
    session.headers["Connection"] = "close"
    return session


_WORKER_HTTP = _new_worker_session()

WORKER_FILE_PROTOCOL = "worker-file/v2"
# Shared files are deliberately capped at 2 GiB.  Every panel/workspace path
# streams in chunks; callers must not turn this into an in-memory bytes limit.
MAX_TRANSFER_BYTES = 2 * 1024 * 1024 * 1024
# A signed v2 job declares its own output budget, and the Worker rejects a
# manifest whose budget exceeds its job limit.  Use the Worker's constant when
# it is importable so the two sides cannot drift.
try:
    from chaco_worker.job_manifest import MAX_JOB_BYTES as WORKER_JOB_MAX_BYTES
except Exception:  # pragma: no cover - worker package absent on a bare server
    WORKER_JOB_MAX_BYTES = 50 * 1024 * 1024
TRANSFER_CHUNK_BYTES = 1024 * 1024
# Worker uploads deliberately have a lifecycle separate from generic scratch
# files.  The host can tune it without changing the agent-workbench inbox rule.
DEFAULT_WORKER_UPLOAD_RETENTION_DAYS = 30
DEFAULT_WORKER_UPLOAD_CLEANUP_INTERVAL_SECONDS = 6 * 60 * 60
_CHILD_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_ALLOWED_ZONES = frozenset({"temp", "storage", "runs"})
_PANEL_PRIVATE_SUFFIXES = frozenset({".env", ".key", ".pem", ".pfx", ".p12", ".kdbx"})
_PANEL_PRIVATE_NAMES = frozenset({"credentials", "secrets", "token", "tokens", "id_rsa", "id_ed25519"})
_BLOCKED_NETWORKS = (
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("0.0.0.0/8"),
)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _canonical_manifest(manifest: Dict[str, Any]) -> bytes:
    return json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _sign_manifest(manifest: Dict[str, Any], token: str) -> str:
    if not str(token or ""):
        raise ValueError("worker token is required for v2 job signing")
    return hmac.new(str(token).encode("utf-8"), _canonical_manifest(manifest), hashlib.sha256).hexdigest()


def _verify_manifest(manifest: Any, signature: Any, token: str) -> bool:
    if not isinstance(manifest, dict) or not str(signature or "") or not str(token or ""):
        return False
    return hmac.compare_digest(_sign_manifest(manifest, token), str(signature).strip().lower())


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _normalize_job_rel(value: Any) -> str:
    text = str(value or "").replace("\\", "/").strip().lstrip("/")
    parts = [part for part in text.split("/") if part and part != "."]
    if not parts or any(part == ".." for part in parts):
        raise ValueError("illegal relative path")
    return "/".join(parts)


def children_registry_path() -> Path:
    return (Path(DATA_PATH).resolve() / "remote_devices" / "workers.json").resolve()


DEFAULT_CHILD: Dict[str, Any] = {
    "child_id": "",
    "name": "",
    "enabled": True,
    "role": "helper",
    "kind": "worker",
    "transport": {
        "scheme": "http",
        "host": "",
        "port": 7100,
        "base_url": "",
        "timeout_sec": 120,
    },
    "auth": {"token": "", "token_env": "CHACO_WORKER_SHARED_TOKEN"},
    "caps": {},
    "metadata": {},
    "last_probe": {},
    "last_heartbeat": {},
}


def sanitize_child_id(value: Any, *, fallback: str = "") -> str:
    text = str(value or "").strip()
    if _CHILD_ID_RE.match(text):
        return text
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "", text)[:64].strip(".-")
    if _CHILD_ID_RE.match(cleaned):
        return cleaned
    return fallback or f"child-{uuid.uuid4().hex[:10]}"


def sanitize_zone(value: Any, *, default: str = "storage") -> str:
    text = str(value or default).strip().lower()
    if text in _ALLOWED_ZONES:
        return text
    return default


def _parse_bind_target(value: Any, *, default_port: int = 7100) -> Dict[str, Any]:
    text = str(value or "").strip()
    scheme = "http"
    host = text
    port = default_port
    if "://" in text:
        parsed = urlparse(text)
        scheme = str(parsed.scheme or "http").lower()
        host = str(parsed.hostname or "").strip()
        port = int(parsed.port or default_port)
    elif text.count(":") == 1 and not text.startswith("["):
        host, _, port_text = text.partition(":")
        host = host.strip()
        try:
            port = int(port_text)
        except Exception:
            port = default_port
    host = host.strip().strip("[]").lower()
    return {"scheme": scheme, "host": host, "port": port}


def _host_blocked(host: str) -> str:
    raw = str(host or "").strip().lower()
    if not raw or "/" in raw or "\\" in raw or ".." in raw or " " in raw:
        return "invalid host"
    if raw in {"localhost"}:
        return ""
    try:
        ip = ipaddress.ip_address(raw)
    except ValueError:
        if not re.match(r"^[A-Za-z0-9][A-Za-z0-9.-]{0,253}$", raw):
            return "invalid host"
        return ""
    for network in _BLOCKED_NETWORKS:
        if ip in network:
            return f"blocked address: {raw}"
    return ""


def _normalize_child(value: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(value, dict):
        return None
    transport_in = value.get("transport") if isinstance(value.get("transport"), dict) else {}
    raw_host = str(transport_in.get("host") or value.get("host") or "").strip()
    raw_base = str(transport_in.get("base_url") or value.get("base_url") or "").strip()
    try:
        default_port = int(transport_in.get("port") or value.get("port") or 7100)
    except Exception:
        default_port = 7100
    parsed = _parse_bind_target(raw_host or raw_base, default_port=default_port)
    host = parsed["host"]
    if not host or _host_blocked(host):
        return None

    child_id = sanitize_child_id(value.get("child_id") or value.get("id") or "")
    scheme = str(transport_in.get("scheme") or value.get("scheme") or parsed["scheme"] or "http").strip().lower() or "http"
    if scheme not in {"http", "https"}:
        scheme = "http"
    port = int(parsed["port"] or default_port)
    if port < 1 or port > 65535:
        port = 7100
    base_url = f"{scheme}://{host}:{port}"
    timeout_sec = int(transport_in.get("timeout_sec") or value.get("timeout_sec") or 120)

    auth_in = value.get("auth") if isinstance(value.get("auth"), dict) else {}
    entry = copy.deepcopy(DEFAULT_CHILD)
    entry.update(
        {
            "child_id": child_id,
            "name": str(value.get("name") or child_id).strip() or child_id,
            "enabled": bool(value.get("enabled", True)),
            "role": "helper",
            "kind": "worker",
            "transport": {
                "scheme": scheme,
                "host": host,
                "port": port,
                "base_url": base_url,
                "timeout_sec": timeout_sec,
            },
            "auth": {
                "token": str(auth_in.get("token") or value.get("token") or "").strip(),
                "token_env": str(auth_in.get("token_env") or "CHACO_WORKER_SHARED_TOKEN").strip()
                or "CHACO_WORKER_SHARED_TOKEN",
            },
            "caps": dict(value.get("caps") or {}) if isinstance(value.get("caps"), dict) else {},
            "metadata": dict(value.get("metadata") or {}) if isinstance(value.get("metadata"), dict) else {},
            "last_probe": dict(value.get("last_probe") or {}) if isinstance(value.get("last_probe"), dict) else {},
            "last_heartbeat": dict(value.get("last_heartbeat") or {}) if isinstance(value.get("last_heartbeat"), dict) else {},
        }
    )
    return entry


def load_children_registry() -> Dict[str, Any]:
    path = children_registry_path()
    if not path.is_file():
        return {"version": 1, "updated_at": "", "children": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {"version": 1, "updated_at": "", "children": []}
    if not isinstance(data, dict):
        return {"version": 1, "updated_at": "", "children": []}
    children = []
    for item in data.get("children") or []:
        normalized = _normalize_child(item)
        if normalized:
            children.append(normalized)
    return {
        "version": int(data.get("version") or 1),
        "updated_at": str(data.get("updated_at") or ""),
        "children": children,
    }


def save_children_registry(registry: Dict[str, Any]) -> Dict[str, Any]:
    path = children_registry_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    children = []
    for item in registry.get("children") or []:
        normalized = _normalize_child(item)
        if normalized:
            children.append(normalized)
    payload = {
        "version": int(registry.get("version") or 1),
        "updated_at": utc_now_iso(),
        "children": children,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return payload


def upsert_child(entry: Dict[str, Any]) -> Dict[str, Any]:
    normalized = _normalize_child(entry)
    if not normalized:
        raise ValueError("invalid child entry (host or base_url required)")
    registry = load_children_registry()
    children = list(registry.get("children") or [])
    replaced = False
    host = str((normalized.get("transport") or {}).get("host") or "")
    port = int((normalized.get("transport") or {}).get("port") or 0)

    def _merge_existing(item: Dict[str, Any]) -> None:
        if not normalized.get("last_probe") and item.get("last_probe"):
            normalized["last_probe"] = item.get("last_probe")
        if not normalized.get("last_heartbeat") and item.get("last_heartbeat"):
            normalized["last_heartbeat"] = item.get("last_heartbeat")
        if not (normalized.get("auth") or {}).get("token") and (item.get("auth") or {}).get("token"):
            normalized["auth"]["token"] = item["auth"]["token"]
        if not normalized.get("caps") and item.get("caps"):
            normalized["caps"] = item.get("caps")
        normalized["child_id"] = item.get("child_id") or normalized["child_id"]

    for idx, item in enumerate(children):
        if item.get("child_id") == normalized["child_id"]:
            _merge_existing(item)
            children[idx] = normalized
            replaced = True
            break
    if not replaced and host:
        for idx, item in enumerate(children):
            transport = item.get("transport") if isinstance(item.get("transport"), dict) else {}
            if str(transport.get("host") or "") == host and int(transport.get("port") or 0) == port:
                _merge_existing(item)
                children[idx] = normalized
                replaced = True
                break
    if not replaced:
        children.append(normalized)
    registry["children"] = children
    return save_children_registry(registry)


def redact_child(child: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not isinstance(child, dict):
        return {}
    out = copy.deepcopy(child)
    auth = dict(out.get("auth") or {})
    stored = bool(str(auth.get("token") or "").strip())
    env_name = str(auth.get("token_env") or "CHACO_WORKER_SHARED_TOKEN")
    from_env = bool(os.getenv(env_name, ""))
    auth["token"] = ""
    auth["has_token"] = stored or from_env
    out["auth"] = auth
    return out


def public_registry(registry: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    data = registry if isinstance(registry, dict) else load_children_registry()
    return {
        "version": int(data.get("version") or 1),
        "updated_at": str(data.get("updated_at") or ""),
        "children": [redact_child(item) for item in (data.get("children") or []) if isinstance(item, dict)],
    }


def delete_child(child_id: str) -> Dict[str, Any]:
    cid = str(child_id or "").strip()
    registry = load_children_registry()
    registry["children"] = [c for c in (registry.get("children") or []) if c.get("child_id") != cid]
    return save_children_registry(registry)


def get_child(child_id: str) -> Optional[Dict[str, Any]]:
    cid = str(child_id or "").strip()
    for item in load_children_registry().get("children") or []:
        if item.get("child_id") == cid:
            return item
    return None


def register_child_from_pairing_target(*, address: str, token: str) -> Dict[str, Any]:
    """Register a Worker from the only two pieces a user should type.

    The main system probes the standard Worker port, reads the persistent
    ``worker_id`` from node-info, and uses that identity as the registry key.
    This replaces the old form that exposed an arbitrary display name, port,
    and manually copied device id during ordinary Tailscale pairing.
    """
    raw_address = str(address or "").strip()
    pairing_token = str(token or "").strip()
    if not raw_address:
        return {"success": False, "error": "worker address is required"}
    if not pairing_token:
        return {"success": False, "error": "pairing token is required"}
    parsed = _parse_bind_target(raw_address, default_port=7100)
    host = str(parsed.get("host") or "").strip()
    blocked = _host_blocked(host)
    if not host or blocked:
        return {"success": False, "error": blocked or "invalid worker address"}
    scheme = str(parsed.get("scheme") or "http").lower()
    if scheme not in {"http", "https"}:
        return {"success": False, "error": "invalid worker address scheme"}
    try:
        port = int(parsed.get("port") or 7100)
    except (TypeError, ValueError):
        port = 7100
    if port < 1 or port > 65535:
        return {"success": False, "error": "invalid worker port"}
    base_url = f"{scheme}://{host}:{port}"
    try:
        response = _WORKER_HTTP.get(
            f"{base_url}/v1/node-info",
            headers={
                "Authorization": f"Bearer {pairing_token}",
                "X-Chaco-Master": "1",
            },
            timeout=40,
        )
        node_info = response.json() if response.content else {}
    except requests.exceptions.Timeout:
        # TCP handshake or response never arrived: normally a firewall/ACL drop,
        # not a wrong address.
        return {"success": False, "error": "worker_timeout"}
    except requests.exceptions.ConnectionError:
        return {"success": False, "error": "worker_unreachable"}
    except Exception:
        return {"success": False, "error": "worker_unreachable"}
    if not isinstance(node_info, dict):
        return {"success": False, "error": "worker probe returned invalid JSON"}
    if response.status_code in {401, 403}:
        return {"success": False, "error": "worker_auth_failed"}
    if response.status_code != 200 or node_info.get("success") is not True:
        return {
            "success": False,
            "error": "worker_probe_rejected",
            "status_code": response.status_code,
            "detail": str(response.text or "")[:300],
            "url": f"{base_url}/v1/node-info",
        }
    if str(node_info.get("protocol") or "") != WORKER_PROTOCOL:
        return {"success": False, "error": "worker_incompatible"}
    worker_id = str(node_info.get("worker_id") or "").strip()
    if not _CHILD_ID_RE.match(worker_id):
        return {"success": False, "error": "worker_identity_invalid"}
    entry = {
        "child_id": worker_id,
        "name": str(node_info.get("display_name") or worker_id).strip() or worker_id,
        "enabled": True,
        "transport": {
            "scheme": scheme,
            "host": host,
            "port": port,
            "base_url": base_url,
            "timeout_sec": 120,
        },
        "auth": {"token": pairing_token, "token_env": "CHACO_WORKER_SHARED_TOKEN"},
        "caps": node_info.get("caps") if isinstance(node_info.get("caps"), dict) else {},
        "last_probe": {
            "ok": True,
            "at": utc_now_iso(),
            "status_code": response.status_code,
            "protocol": WORKER_PROTOCOL,
            "protocol_match": True,
            "url": f"{base_url}/v1/node-info",
            "worker_id": worker_id,
            "display_name": str(node_info.get("display_name") or worker_id),
        },
    }
    registry = upsert_child(entry)
    child = get_child(worker_id)
    return {"success": True, "child": redact_child(child), "registry": registry, "node_info": node_info}


def resolve_child_panel_pairing(worker_id: str, authorization: str) -> Dict[str, Any]:
    """Resolve a Worker identity after an authenticated simple pairing call."""
    child_id = str(worker_id or "").strip()
    if not _CHILD_ID_RE.match(child_id):
        return {"success": False, "error": "invalid_worker_id"}
    if not verify_child_panel_token(child_id, authorization):
        return {"success": False, "error": "unauthorized"}
    return {"success": True, "child_id": child_id}


def record_child_panel_heartbeat(child_id: str) -> Dict[str, Any]:
    """Record a successful authenticated Worker → main-system heartbeat.

    The Worker asks for its narrow panel snapshot periodically.  Updating this
    separately from a manual ``probe_child`` makes the registry reflect the
    actual long-lived pairing state without having the server poll every
    remote Worker itself.
    """
    child = get_child(child_id)
    if not child:
        return {"success": False, "error": "child_not_found"}
    previous = child.get("last_heartbeat") if isinstance(child.get("last_heartbeat"), dict) else {}
    previous_at = str(previous.get("at") or "")
    if previous_at and str(previous.get("source") or "") == "worker_panel":
        try:
            recorded_at = datetime.fromisoformat(previous_at.replace("Z", "+00:00"))
            if (datetime.now(timezone.utc) - recorded_at).total_seconds() < 45:
                # The Worker heartbeats more often than the registry needs to
                # be persisted.  Throttling writes avoids contention with
                # registration/probe updates while still giving a useful
                # liveness window to the main system.
                return {"success": True, "child_id": child_id, "updated_at": previous_at, "throttled": True}
        except (TypeError, ValueError):
            pass
    child["last_heartbeat"] = {
        "ok": True,
        "at": utc_now_iso(),
        "source": "worker_panel",
    }
    saved = upsert_child(child)
    return {"success": True, "child_id": child_id, "updated_at": saved.get("updated_at")}


def _resolve_token(child: Dict[str, Any]) -> str:
    auth = child.get("auth") if isinstance(child.get("auth"), dict) else {}
    token = str(auth.get("token") or "").strip()
    if token:
        return token
    import os

    env_name = str(auth.get("token_env") or "CHACO_WORKER_SHARED_TOKEN").strip()
    return str(os.getenv(env_name, "") or "").strip()


def child_base_url(child: Dict[str, Any]) -> str:
    transport = child.get("transport") if isinstance(child.get("transport"), dict) else {}
    return str(transport.get("base_url") or "").rstrip("/")


def _child_headers(child: Dict[str, Any], *, json_body: bool = False) -> Dict[str, str]:
    token = _resolve_token(child)
    headers: Dict[str, str] = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if json_body:
        headers["Content-Type"] = "application/json"
    return headers


def _child_timeout(child: Dict[str, Any], *, minimum: int = 120) -> int:
    transport = child.get("transport") if isinstance(child.get("transport"), dict) else {}
    try:
        timeout = int(transport.get("timeout_sec") or 120)
    except Exception:
        timeout = 120
    return max(timeout, minimum)


def host_temp_root() -> Path:
    return Path(CHACO_TEMP_DIR).expanduser().resolve()


def host_worker_upload_root() -> Path:
    """Master-owned Worker reception area, kept under temp until curated."""
    return (host_temp_root() / "worker_uploads").resolve()


def worker_upload_retention_days() -> int:
    """Read the independent retention rule for Worker-uploaded files."""
    try:
        value = int(os.getenv("CHACO_WORKER_UPLOAD_RETENTION_DAYS", DEFAULT_WORKER_UPLOAD_RETENTION_DAYS))
    except (TypeError, ValueError):
        value = DEFAULT_WORKER_UPLOAD_RETENTION_DAYS
    return max(1, min(value, 3650))


def cleanup_expired_worker_uploads(
    *,
    retention_days: Optional[int] = None,
    now_ts: Optional[float] = None,
) -> Dict[str, Any]:
    """Remove only expired files from the dedicated Worker reception area."""
    days = worker_upload_retention_days() if retention_days is None else max(1, min(int(retention_days), 3650))
    root = host_worker_upload_root()
    if not root.is_dir():
        return {"success": True, "retention_days": days, "scanned_count": 0, "deleted_count": 0}

    cutoff = float(now_ts if now_ts is not None else time.time()) - days * 86400
    scanned = 0
    deleted = 0
    failed = 0
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        try:
            path.resolve().relative_to(root)
            scanned += 1
            if path.stat().st_mtime > cutoff:
                continue
            try:

                mark_delivery_file_deleted(f"temp/worker_uploads/{path.relative_to(root).as_posix()}")
            except Exception:
                pass
            path.unlink()
            deleted += 1
        except (OSError, ValueError):
            failed += 1
    for directory in sorted((item for item in root.rglob("*") if item.is_dir()), key=lambda item: len(item.parts), reverse=True):
        try:
            directory.rmdir()
        except OSError:
            pass
    return {
        "success": True,
        "retention_days": days,
        "scanned_count": scanned,
        "deleted_count": deleted,
        "failed_count": failed,
    }


_worker_upload_cleanup_stop = threading.Event()
_worker_upload_cleanup_thread: Optional[threading.Thread] = None
_worker_upload_cleanup_interval_seconds = float(DEFAULT_WORKER_UPLOAD_CLEANUP_INTERVAL_SECONDS)


def _worker_upload_cleanup_loop() -> None:
    while not _worker_upload_cleanup_stop.is_set():
        try:
            cleanup_expired_worker_uploads()
        except Exception:
            # Upload acceptance must never depend on optional housekeeping.
            pass
        _worker_upload_cleanup_stop.wait(_worker_upload_cleanup_interval_seconds)


def start_worker_upload_cleanup_scheduler(*, interval_seconds: Optional[float] = None) -> Dict[str, Any]:
    """Start the dedicated Worker-upload retention cleanup loop."""
    global _worker_upload_cleanup_thread, _worker_upload_cleanup_interval_seconds
    interval = interval_seconds
    if interval is None:
        try:
            interval = float(os.getenv("CHACO_WORKER_UPLOAD_CLEANUP_INTERVAL_SECONDS") or "")
        except (TypeError, ValueError):
            interval = None
    _worker_upload_cleanup_interval_seconds = max(300.0, float(interval or DEFAULT_WORKER_UPLOAD_CLEANUP_INTERVAL_SECONDS))
    if _worker_upload_cleanup_thread is not None and _worker_upload_cleanup_thread.is_alive():
        return {"success": True, "running": True, "interval_seconds": _worker_upload_cleanup_interval_seconds}
    _worker_upload_cleanup_stop.clear()
    _worker_upload_cleanup_thread = threading.Thread(
        target=_worker_upload_cleanup_loop,
        name="worker-upload-cleanup",
        daemon=True,
    )
    _worker_upload_cleanup_thread.start()
    return {"success": True, "running": True, "interval_seconds": _worker_upload_cleanup_interval_seconds}


def stop_worker_upload_cleanup_scheduler() -> Dict[str, Any]:
    global _worker_upload_cleanup_thread
    thread = _worker_upload_cleanup_thread
    if thread is None:
        return {"success": True, "running": False}
    _worker_upload_cleanup_stop.set()
    thread.join(timeout=2)
    return {"success": True, "running": thread.is_alive()}


def list_worker_upload_inbox(*, limit: int = 100) -> Dict[str, Any]:
    """List master-side Worker uploads for the Source Hub receiving surface."""
    root = host_worker_upload_root()
    days = worker_upload_retention_days()
    child_names = {
        str(item.get("child_id") or ""): str(item.get("name") or item.get("child_id") or "")
        for item in (load_children_registry().get("children") or [])
        if isinstance(item, dict)
    }
    files: List[Dict[str, Any]] = []
    if root.is_dir():
        for path in root.rglob("*"):
            if not path.is_file() or path.name.startswith("."):
                continue
            try:
                resolved = path.resolve()
                rel = resolved.relative_to(root).as_posix()
                worker_id = rel.split("/", 1)[0] if "/" in rel else "unknown-worker"
                stat = resolved.stat()
                received = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).replace(microsecond=0)
                expires = received + timedelta(days=days)
                files.append(
                    {
                        "name": path.name,
                        "path": rel,
                        "host_temp_rel": f"temp/worker_uploads/{rel}",
                        "worker_id": worker_id,
                        "worker_name": child_names.get(worker_id) or worker_id,
                        "source_label": f"来自 {child_names.get(worker_id) or worker_id} Worker",
                        "size": int(stat.st_size),
                        "received_at": received.isoformat().replace("+00:00", "Z"),
                        "expires_at": expires.isoformat().replace("+00:00", "Z"),
                    }
                )
            except (OSError, ValueError):
                continue
    files.sort(key=lambda item: str(item.get("received_at") or ""), reverse=True)
    return {"success": True, "retention_days": days, "files": files[: max(1, min(int(limit), 200))]}


def host_workspace_import_dir(child_id: str, zone: str = "", rel_path: str = "") -> Path:
    """Return the canonical master receipt location for Worker-origin files.

    A Worker may proactively upload a file or the master may explicitly pull
    one (including a task artifact).  Both are arrivals from that Worker and
    must therefore land in the same receipt queue for provenance, retention
    and later archival instead of splitting between ``worker_uploads`` and the
    legacy ``worker_imports`` tree.
    """
    safe_id = sanitize_child_id(child_id, fallback="child")
    dest = host_worker_upload_root() / safe_id / "pulled"
    if zone:
        dest = dest / sanitize_zone(zone, default="storage")
    rel = str(rel_path or "").replace("\\", "/").lstrip("/")
    parts = [part for part in rel.split("/") if part and part not in {".", ".."}]
    if parts:
        dest = dest / Path(*parts)
    return dest


def _unique_path(dest: Path) -> Path:
    if not dest.exists():
        return dest
    stem = dest.stem
    suffix = dest.suffix
    idx = 1
    while dest.exists():
        dest = dest.with_name(f"{stem}_{idx}{suffix}")
        idx += 1
    return dest


def _allowed_host_source(path: Path) -> bool:
    resolved = path.expanduser().resolve()
    roots = [
        host_temp_root(),
        (Path(DATA_PATH).resolve() / "chaco" / "library"),
        (Path(DATA_PATH).resolve() / "chaco" / "notes"),
        (Path(DATA_PATH).resolve() / "chaco" / "source_hub"),
    ]
    for root in roots:
        try:
            resolved.relative_to(root.resolve())
            return True
        except ValueError:
            continue
    return False


def _host_source_roots() -> Dict[str, Path]:
    """The only master folders a Worker panel may browse or request."""
    return {
        "library": (Path(DATA_PATH).resolve() / "chaco" / "library"),
        "notes": (Path(DATA_PATH).resolve() / "chaco" / "notes"),
        "source_hub": (Path(DATA_PATH).resolve() / "chaco" / "source_hub"),
    }


def _child_warehouse_root() -> Path:
    return (Path(DATA_PATH).resolve() / "chaco").resolve()


def list_child_warehouse_files(child_id: str, path: str = "") -> Dict[str, Any]:
    """Read-only warehouse browser for a paired Worker panel."""
    child = get_child(child_id)
    if not child or not child.get("enabled", True):
        return {"success": False, "error": "child_not_found"}
    root = _child_warehouse_root()
    relative = str(path or "").strip().replace("\\", "/").strip("/")
    target = (root / relative).resolve()
    try:
        target.relative_to(root)
    except ValueError:
        return {"success": False, "error": "path_outside_warehouse"}
    if not target.is_dir():
        return {"success": False, "error": "directory_not_found"}
    directories: List[str] = []
    files: List[Dict[str, Any]] = []
    try:
        for entry in os.scandir(target):
            if entry.name.startswith(".") or entry.name.lower() in _PANEL_PRIVATE_NAMES:
                continue
            if entry.is_dir():
                directories.append(entry.name)
                continue
            if not entry.is_file() or entry.suffix.lower() in _PANEL_PRIVATE_SUFFIXES:
                continue
            stat = entry.stat()
            rel = (Path(relative) / entry.name).as_posix() if relative else entry.name
            files.append(
                {
                    "name": entry.name,
                    "path": rel,
                    "size": int(stat.st_size),
                    "modified_at": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
                }
            )
    except OSError as exc:
        return {"success": False, "error": str(exc)}
    rel_dir = target.relative_to(root).as_posix()
    parent = ""
    if rel_dir not in {"", "."}:
        parent = Path(rel_dir).parent.as_posix()
        if parent == ".":
            parent = ""
    return {
        "success": True,
        "path": "" if rel_dir == "." else rel_dir,
        "parent": parent,
        "directories": sorted(directories),
        "files": sorted(files, key=lambda item: item["name"].lower()),
    }


def copy_child_file_to_exchange(child_id: str, path: str) -> Dict[str, Any]:
    child = get_child(child_id)
    if not child or not child.get("enabled", True):
        return {"success": False, "error": "child_not_found"}
    root = _child_warehouse_root()
    relative = str(path or "").strip().replace("\\", "/").strip("/")
    source = (root / relative).resolve()
    try:
        source.relative_to(root)
    except ValueError:
        return {"success": False, "error": "path_outside_warehouse"}
    if not source.is_file():
        return {"success": False, "error": "path_must_be_file"}
    from server.app.core_tool.file.exchange_zone import store_exchange_files

    result = store_exchange_files(
        [source],
        source=f"worker:{child_id}",
        note="worker panel copy",
    )
    result["source_path"] = relative
    return result


def resolve_child_exchange_file(child_id: str, path: str) -> Path:
    child = get_child(child_id)
    if not child or not child.get("enabled", True):
        raise ValueError("child_not_found")
    root = _child_warehouse_root()
    relative = str(path or "").strip().replace("\\", "/").strip("/")
    if not relative.startswith("temp/exchange/"):
        raise ValueError("path_outside_exchange")
    target = (root / relative).resolve()
    try:
        target.relative_to((root / "temp" / "exchange").resolve())
    except ValueError as exc:
        raise ValueError("path_outside_exchange") from exc
    if not target.is_file():
        raise ValueError("file_not_found")
    return target


def list_host_transfer_sources(*, limit: int = 80) -> List[Dict[str, Any]]:
    """Return a compact, non-secret master file catalogue for one Worker.

    Source ids are opaque-ish scoped relative paths rather than absolute host
    paths.  They can only be resolved again beneath the four approved roots.
    """
    items: List[Dict[str, Any]] = []
    # Staging is opt-in: expose only files registered in the shared transfer
    # cache, never supervisor task-record folders.
    chaco_root = (Path(DATA_PATH).resolve() / "chaco").resolve()
    for rel, meta in delivery_metadata_by_path().items():
        if str(meta.get("delivery_status") or "") in {"deleted", "rejected"}:
            continue
        try:
            path = (chaco_root / rel).resolve()
            path.relative_to(chaco_root)
            if not path.is_file() or path.stat().st_size > MAX_TRANSFER_BYTES:
                continue
            items.append(
                {
                    "source_id": f"transfer:{rel}",
                    "name": path.name,
                    "scope": "transfer",
                    "path": rel,
                    "size": int(path.stat().st_size),
                    "mtime": datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
                    "task_title": str(meta.get("task_title") or ""),
                    "source_label": str(meta.get("source_label") or ""),
                    "review_status": str(meta.get("delivery_status") or ""),
                }
            )
        except (OSError, ValueError):
            continue
    for scope, root in _host_source_roots().items():
        if not root.is_dir():
            continue
        try:
            candidates = root.rglob("*")
        except OSError:
            continue
        scanned = 0
        for path in candidates:
            try:
                if not path.is_file():
                    continue
                scanned += 1
                if scanned > 400:
                    break
                # A convenience panel must not turn into a credential browser.
                lowered = path.name.lower()
                if lowered in _PANEL_PRIVATE_NAMES or path.suffix.lower() in _PANEL_PRIVATE_SUFFIXES:
                    continue
                size = path.stat().st_size
                if size > MAX_TRANSFER_BYTES:
                    continue
                rel = path.relative_to(root).as_posix()
                if not rel or rel.startswith("."):
                    continue
                items.append(
                    {
                        "source_id": f"{scope}:{rel}",
                        "name": path.name,
                        "scope": scope,
                        "path": rel,
                        "size": int(size),
                        "mtime": datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
                    }
                )
            except (OSError, ValueError):
                continue
    items.sort(key=lambda item: str(item.get("mtime") or ""), reverse=True)
    return items[: max(1, min(int(limit), 200))]


def resolve_host_transfer_source(source_id: str) -> Optional[Path]:
    scope, sep, rel = str(source_id or "").partition(":")
    if sep and scope == "transfer":
        normalized = str(rel or "").replace("\\", "/").strip("/")
        if not normalized or not is_registered_transfer_path(normalized):
            return None
        root = (Path(DATA_PATH).resolve() / "chaco").resolve()
        try:
            target = (root / _normalize_job_rel(normalized)).resolve()
            target.relative_to(root)
        except (OSError, ValueError):
            return None
        if not target.is_file():
            return None
        try:
            return target if target.stat().st_size <= MAX_TRANSFER_BYTES else None
        except OSError:
            return None
    root = _host_source_roots().get(scope)
    if not sep or root is None:
        return None
    try:
        safe_rel = _normalize_job_rel(rel)
        target = (root / safe_rel).resolve()
        target.relative_to(root.resolve())
    except (OSError, ValueError):
        return None
    if not target.is_file() or not _allowed_host_source(target):
        return None
    try:
        if target.stat().st_size > MAX_TRANSFER_BYTES:
            return None
    except OSError:
        return None
    return target


def receive_worker_panel_upload_stream(
    child_id: str,
    *,
    filename: str,
    source: BinaryIO,
) -> Dict[str, Any]:
    """Stream one explicitly selected Worker file into the master reception inbox."""
    child = get_child(child_id)
    if not child:
        return {"success": False, "error": "child_not_found"}
    safe_name = Path(str(filename or "upload.bin")).name.replace("..", "_") or "upload.bin"
    safe_child_id = sanitize_child_id(child_id, fallback="child")
    dest = _unique_path(host_worker_upload_root() / safe_child_id / safe_name)
    dest.parent.mkdir(parents=True, exist_ok=True)
    partial = dest.with_name(f".{dest.name}.part")
    written = 0
    try:
        with partial.open("wb") as handle:
            while True:
                chunk = source.read(TRANSFER_CHUNK_BYTES)
                if not chunk:
                    break
                written += len(chunk)
                if written > MAX_TRANSFER_BYTES:
                    raise ValueError("file too large")
                handle.write(chunk)
        if written <= 0:
            raise ValueError("empty file")
        partial.replace(dest)
    except ValueError as exc:
        partial.unlink(missing_ok=True)
        return {"success": False, "error": str(exc)}
    except Exception as exc:
        partial.unlink(missing_ok=True)
        return {"success": False, "error": str(exc)}
    # The supervisor-side toolkit reads from its shared workspace, so every
    # Worker/panel drop is also placed in the supervisor intake folder.
    supervisor_inbox_path = ""
    try:
        from server.app.core_tool.core.workspace_layout import ensure_supervisor_workspace

        inbox = ensure_supervisor_workspace() / "materials" / "inbox" / safe_child_id
        inbox.mkdir(parents=True, exist_ok=True)
        inbox_target = _unique_path(inbox / dest.name)
        shutil.copy2(dest, inbox_target)
        supervisor_inbox_path = str(inbox_target)
    except Exception:
        supervisor_inbox_path = ""

    received_at = datetime.now(timezone.utc).replace(microsecond=0)
    expires_at = received_at + timedelta(days=worker_upload_retention_days())
    worker_name = str(child.get("name") or safe_child_id)
    delivery_id = ""
    try:
        registered = register_existing_staging_file(
            dest,
            task_id=f"worker-{safe_child_id}-{uuid.uuid4().hex[:10]}",
            task_title=f"{worker_name} Worker 上传 · {dest.name}",
            source_type="worker",
            source_id=safe_child_id,
            source_name=worker_name,
            source_label=f"来自 {worker_name} Worker",
        )
        delivery_id = str((registered.get("delivery") or {}).get("delivery_id") or "")
    except Exception as exc:
        dest.unlink(missing_ok=True)
        return {"success": False, "error": f"delivery registration failed: {exc}"}
    return {
        "success": True,
        "child_id": child_id,
        "saved_path": str(dest),
        "supervisor_inbox_path": supervisor_inbox_path,
        "host_temp_rel": f"temp/{dest.relative_to(host_temp_root()).as_posix()}",
        "source": {
            "kind": "worker",
            "worker_id": safe_child_id,
            "worker_name": worker_name,
            "label": f"来自 {worker_name} Worker",
        },
        "delivery_id": delivery_id,
        "review_status": "pending_review",
        "retention_days": worker_upload_retention_days(),
        "received_at": received_at.isoformat().replace("+00:00", "Z"),
        "expires_at": expires_at.isoformat().replace("+00:00", "Z"),
        "size": written,
    }


def receive_worker_panel_upload(child_id: str, *, filename: str, data: bytes) -> Dict[str, Any]:
    """Compatibility wrapper for callers that still provide a small byte payload."""
    return receive_worker_panel_upload_stream(child_id, filename=filename, source=io.BytesIO(bytes(data or b"")))


def verify_child_panel_token(child_id: str, authorization: str) -> bool:
    """Authenticate the Worker desktop to its own narrow master panel API."""
    child = get_child(child_id)
    if not child or not child.get("enabled", True):
        return False
    header = str(authorization or "").strip()
    if not header.lower().startswith("bearer "):
        return False
    supplied = header.split(" ", 1)[1].strip()
    expected = _resolve_token(child)
    if not supplied or not expected:
        return False
    return hmac.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8"))


def build_child_panel_snapshot(child_id: str, *, hours: int = 36) -> Dict[str, Any]:
    """Read-only data intentionally exposed to an already paired Worker."""
    child = get_child(child_id)
    if not child:
        return {"success": False, "error": "child_not_found"}
    bounded_hours = max(1, min(int(hours), 72))
    try:
        from server.app.core_tool.core.main_manager.schedule_manager import schedule_manager

        schedules = schedule_manager.list_upcoming(hours=bounded_hours)
    except Exception as exc:
        return {"success": False, "error": f"schedule_unavailable: {exc}"}
    agenda = [
        {
            "id": str(item.get("id") or ""),
            "time": str(item.get("date") or ""),
            "title": str(item.get("affairs") or "日程"),
            "priority": str(item.get("priority") or "normal"),
            "action": str(item.get("action") or "reminder"),
        }
        for item in schedules
        if isinstance(item, dict)
    ]
    return {
        "success": True,
        "worker_id": child_id,
        "synced_at": utc_now_iso(),
        "agenda": agenda,
        "host_files": list_host_transfer_sources(),
        "roles": list_child_visible_roles(child_id),
    }


def list_child_visible_roles(child_id: str) -> List[Dict[str, Any]]:
    """Minimal role directory exposed to a paired Worker panel."""
    child = get_child(child_id)
    if not child or not child.get("enabled", True):
        return []
    try:
        from server.app.core_tool.agent_workbench.service import agent_workbench_service

        roles: List[Dict[str, Any]] = []
        for item in agent_workbench_service._read_agents():
            if not isinstance(item, dict):
                continue
            role_id = str(item.get("id") or "").strip()
            if not role_id:
                continue
            roles.append(
                {
                    "id": role_id,
                    "name": str(item.get("name") or role_id),
                    "cli_provider": str(item.get("cli_provider") or ""),
                    "duties": str(item.get("duties") or item.get("core_goal") or "")[:160],
                    "schedule_enabled": bool((item.get("schedule") or {}).get("enabled")),
                }
            )
        return roles
    except Exception:
        return []


def submit_child_role_message(
    child_id: str,
    role_id: str,
    message: str,
    *,
    conversation_id: str = "",
) -> Dict[str, Any]:
    """Start a workbench run on a master role from a paired Worker panel."""
    child = get_child(child_id)
    if not child:
        return {"success": False, "error": "child_not_found"}
    if not child.get("enabled", True):
        return {"success": False, "error": "child_disabled"}
    text = str(message or "").strip()
    if not text:
        return {"success": False, "error": "message_required"}
    if len(text) > 8000:
        return {"success": False, "error": "message_too_long"}
    role_key = str(role_id or "").strip()
    from server.app.core_tool.agent_workbench.service import agent_workbench_service

    profile = next(
        (
            item for item in agent_workbench_service._read_agents()
            if isinstance(item, dict) and str(item.get("id") or "").strip() == role_key
        ),
        None,
    )
    if not profile:
        return {"success": False, "error": "role_not_found"}
    target_conversation = str(conversation_id or profile.get("conversation_id") or f"role-{role_key}").strip()
    try:
        run = agent_workbench_service.start_run(
            {
                "agent_id": role_key,
                "message": text,
                "conversation_id": target_conversation,
                "source_context": {"source": "worker_child", "child_id": str(child_id)},
            }
        )
    except ValueError as exc:
        return {"success": False, "error": str(exc)}
    return {
        "success": True,
        "run": {
            "run_id": str((run or {}).get("run_id") or ""),
            "agent_id": role_key,
            "status": str((run or {}).get("status") or "queued"),
            "conversation_id": str((run or {}).get("conversation_id") or ""),
        },
    }


def build_child_agent_runtime_profile(child_id: str) -> Dict[str, Any]:
    """Return the main system's current model profile to one paired Worker.

    This narrow response is for the Worker process immediately before it
    creates a local ``ProjectOpenAILLMAdapter``.  The desktop panel never
    receives it and the Worker must keep it in memory only.  Keeping the
    model configuration at the main system prevents duplicate model settings
    and means a save in Settings takes effect for the next Worker task.
    """
    child = get_child(child_id)
    if not child:
        return {"success": False, "error": "child_not_found"}
    if not child.get("enabled", True):
        return {"success": False, "error": "child_disabled"}

    # Keep the established Agent Toolkit resolution order so main-host and
    # Worker-native execution use the same configured provider by default.
    model_name = (
        os.getenv("AGENT_TOOLKIT_LLM_MODEL_NAME")
        or os.getenv("SYSTEM_LLM_MODEL_NAME")
        or os.getenv("TOOL_LLM_MODEL_NAME")
        or "qwen3.5-plus"
    )
    base_url = (
        os.getenv("AGENT_TOOLKIT_LLM_BASE_URL")
        or os.getenv("SYSTEM_LLM_BASE_URL")
        or os.getenv("TOOL_LLM_BASE_URL")
        or os.getenv("LLM_BASE_URL")
        or "https://dashscope.aliyuncs.com/compatible-mode/v1"
    )
    api_key = (
        os.getenv("AGENT_TOOLKIT_LLM_API_KEY")
        or os.getenv("SYSTEM_LLM_API_KEY")
        or os.getenv("TOOL_LLM_API_KEY")
        or os.getenv("LLM_API_KEY")
        or ""
    )
    if not api_key:
        return {"success": False, "error": "main_model_not_configured"}
    vision_model = os.getenv("VISION_LLM_MODEL_NAME") or "Qwen/Qwen3-VL-8B-Instruct"
    vision_base_url = os.getenv("VISION_LLM_BASE_URL") or os.getenv("LLM_BASE_URL") or "https://api.siliconflow.cn/v1"
    vision_api_key = os.getenv("VISION_LLM_API_KEY") or os.getenv("LLM_API_KEY") or ""
    return {
        "success": True,
        "profile": {
            "model_name": str(model_name),
            "base_url": str(base_url),
            "api_key": str(api_key),
            "vision": {
                "model_name": str(vision_model),
                "base_url": str(vision_base_url),
                "api_key": str(vision_api_key),
            },
        },
        "synced_at": utc_now_iso(),
    }


def probe_child(child_id: str) -> Dict[str, Any]:
    child = get_child(child_id)
    if not child:
        return {"success": False, "error": "child_not_found"}
    if not child.get("enabled", True):
        return {"success": False, "error": "child_disabled", "child_id": child_id}

    base = child_base_url(child)
    if not base:
        return {"success": False, "error": "missing_base_url"}
    token = _resolve_token(child)
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    headers["X-Chaco-Master"] = "1"
    timeout = int((child.get("transport") or {}).get("timeout_sec") or 120)
    url = f"{base}/v1/node-info"
    try:
        resp = _WORKER_HTTP.get(url, headers=headers, timeout=timeout)
        body = resp.json() if resp.content else {}
    except Exception as exc:
        probe = {
            "ok": False,
            "at": utc_now_iso(),
            "error": str(exc),
            "url": url,
        }
        child["last_probe"] = probe
        upsert_child(child)
        return {"success": False, "error": str(exc), "last_probe": probe}

    protocol = str(body.get("protocol") or "")
    protocol_match = protocol == WORKER_PROTOCOL
    ok = resp.status_code == 200 and bool(body.get("success", True)) and protocol_match
    probe = {
        "ok": ok,
        "at": utc_now_iso(),
        "status_code": resp.status_code,
        "protocol": protocol,
        "protocol_match": protocol_match,
        "url": url,
        "caps": body.get("caps") if isinstance(body.get("caps"), dict) else {},
        "worker_id": body.get("worker_id"),
        "display_name": body.get("display_name"),
    }
    if ok and isinstance(body.get("caps"), dict):
        child["caps"] = body.get("caps")
    if ok and body.get("display_name"):
        child["name"] = str(body.get("display_name") or child.get("name") or child_id)
    if not protocol_match:
        probe["error"] = f"protocol mismatch: {protocol or 'missing'}"
    child["last_probe"] = probe
    upsert_child(child)
    return {
        "success": ok,
        "child": redact_child(get_child(child_id)),
        "node_info": body,
        "last_probe": probe,
    }


def run_on_child(
    child_id: str,
    *,
    goal: str,
    payload: Optional[Dict[str, Any]] = None,
    sync: bool = True,
) -> Dict[str, Any]:
    child = get_child(child_id)
    if not child:
        return {"success": False, "error": "child_not_found"}
    if not child.get("enabled", True):
        return {"success": False, "error": "child_disabled"}

    base = child_base_url(child)
    token = _resolve_token(child)
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    headers["Content-Type"] = "application/json"
    timeout = int((child.get("transport") or {}).get("timeout_sec") or 120)
    body = dict(payload or {})
    body["goal"] = str(goal or body.get("goal") or "").strip()
    body["sync"] = bool(sync)
    if not body["goal"]:
        return {"success": False, "error": "goal is required"}

    url = f"{base}/v1/runs"
    try:
        resp = _WORKER_HTTP.post(url, headers=headers, json=body, timeout=timeout if sync else min(timeout, 30))
        data = resp.json() if resp.content else {}
    except Exception as exc:
        return {"success": False, "error": str(exc), "url": url}

    return {
        "success": bool(data.get("success")) and resp.status_code < 400,
        "status_code": resp.status_code,
        "response": data,
        "child_id": child_id,
        "url": url,
    }


def open_child_terminal(
    child_id: str,
    *,
    cli_id: str,
    rows: int = 30,
    cols: int = 100,
) -> Dict[str, Any]:
    """Ask a Worker to open a streamed PTY for one of its local CLIs."""
    child = get_child(child_id)
    if not child:
        return {"success": False, "error": "child_not_found"}
    if not child.get("enabled", True):
        return {"success": False, "error": "child_disabled"}
    base = child_base_url(child)
    token = _resolve_token(child)
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    headers["Content-Type"] = "application/json"
    url = f"{base}/v1/panel/terminal/session"
    body = {"cli_id": str(cli_id or "").strip(), "rows": int(rows), "cols": int(cols)}
    try:
        resp = _WORKER_HTTP.post(url, headers=headers, json=body, timeout=30)
        data = resp.json() if resp.content else {}
    except Exception as exc:
        return {"success": False, "error": str(exc), "url": url}
    if not isinstance(data, dict):
        return {"success": False, "error": "invalid worker response", "url": url}
    data["success"] = bool(data.get("success")) and resp.status_code < 400
    data["status_code"] = resp.status_code
    data["child_id"] = child_id
    return data


def list_child_terminal_history(child_id: str) -> Dict[str, Any]:
    child = get_child(child_id)
    if not child:
        return {"success": False, "error": "child_not_found"}
    base = child_base_url(child)
    token = _resolve_token(child)
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        resp = _WORKER_HTTP.get(f"{base}/v1/panel/terminal/history", headers=headers, timeout=30)
        data = resp.json() if resp.content else {}
    except Exception as exc:
        return {"success": False, "error": str(exc)}
    if not isinstance(data, dict):
        return {"success": False, "error": "invalid worker response"}
    data["success"] = bool(data.get("success")) and resp.status_code < 400
    return data


def list_child_terminal_files(child_id: str, terminal_id: str) -> Dict[str, Any]:
    child = get_child(child_id)
    if not child:
        return {"success": False, "error": "child_not_found"}
    base = child_base_url(child)
    token = _resolve_token(child)
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    url = f"{base}/v1/panel/terminal/{terminal_id}/files"
    try:
        resp = _WORKER_HTTP.get(url, headers=headers, timeout=30)
        data = resp.json() if resp.content else {}
    except Exception as exc:
        return {"success": False, "error": str(exc)}
    if not isinstance(data, dict):
        return {"success": False, "error": "invalid worker response"}
    data["success"] = bool(data.get("success")) and resp.status_code < 400
    return data


def download_child_terminal_file(child_id: str, terminal_id: str, path: str) -> Dict[str, Any]:
    child = get_child(child_id)
    if not child:
        return {"success": False, "error": "child_not_found"}
    base = child_base_url(child)
    token = _resolve_token(child)
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    url = f"{base}/v1/panel/terminal/{terminal_id}/files/download"
    try:
        resp = _WORKER_HTTP.get(url, headers=headers, params={"path": path}, timeout=300)
    except Exception as exc:
        return {"success": False, "error": str(exc)}
    if resp.status_code >= 400:
        try:
            detail = resp.json()
        except Exception:
            detail = {}
        return {"success": False, "error": detail.get("error") or f"worker {resp.status_code}"}
    return {"success": True, "content": resp.content, "filename": path.rsplit("/", 1)[-1]}


def push_child_terminal_file(
    child_id: str,
    terminal_id: str,
    *,
    filename: str,
    data: bytes,
    subdir: str = "",
) -> Dict[str, Any]:
    child = get_child(child_id)
    if not child:
        return {"success": False, "error": "child_not_found"}
    base = child_base_url(child)
    token = _resolve_token(child)
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    url = f"{base}/v1/panel/terminal/{terminal_id}/files"
    try:
        resp = _WORKER_HTTP.post(
            url,
            headers=headers,
            files={"file": (filename, data, "application/octet-stream")},
            data={"subdir": subdir} if subdir else {},
            timeout=120,
        )
        payload = resp.json() if resp.content else {}
    except Exception as exc:
        return {"success": False, "error": str(exc)}
    if not isinstance(payload, dict):
        return {"success": False, "error": "invalid worker response"}
    payload["success"] = bool(payload.get("success")) and resp.status_code < 400
    payload["status_code"] = resp.status_code
    return payload


def child_terminal_ws_url(child_id: str, terminal_id: str, ticket: str) -> str:
    child = get_child(child_id)
    if not child:
        return ""
    base = child_base_url(child)
    if base.startswith("https://"):
        base = "wss://" + base[len("https://"):]
    elif base.startswith("http://"):
        base = "ws://" + base[len("http://"):]
    return f"{base}/v1/panel/terminal/{terminal_id}/ws?ticket={ticket}"


def get_child_run(child_id: str, run_id: str) -> Dict[str, Any]:
    child = get_child(child_id)
    if not child:
        return {"success": False, "error": "child_not_found"}
    base = child_base_url(child)
    token = _resolve_token(child)
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    timeout = int((child.get("transport") or {}).get("timeout_sec") or 120)
    url = f"{base}/v1/runs/{run_id}"
    try:
        resp = _WORKER_HTTP.get(url, headers=headers, timeout=timeout)
        data = resp.json() if resp.content else {}
    except Exception as exc:
        return {"success": False, "error": str(exc), "url": url}
    return {
        "success": bool(data.get("success")) and resp.status_code == 200,
        "status_code": resp.status_code,
        "response": data,
        "url": url,
    }


def download_child_artifact(child_id: str, run_id: str, rel_path: str) -> Dict[str, Any]:
    """Fetch artifact bytes from a worker into the master's receipt area."""
    child = get_child(child_id)
    if not child:
        return {"success": False, "error": "child_not_found"}
    safe_rel = str(rel_path or "").replace("\\", "/").lstrip("/")
    if not safe_rel or ".." in safe_rel.split("/"):
        return {"success": False, "error": "illegal path"}
    base = child_base_url(child)
    token = _resolve_token(child)
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    timeout = int((child.get("transport") or {}).get("timeout_sec") or 120)
    url = f"{base}/v1/runs/{run_id}/artifacts/{safe_rel}"
    try:
        resp = _WORKER_HTTP.get(url, headers=headers, timeout=max(timeout, 300), stream=True)
    except Exception as exc:
        return {"success": False, "error": str(exc), "url": url}
    if resp.status_code != 200:
        return {
            "success": False,
            "error": f"download_failed:{resp.status_code}",
            "status_code": resp.status_code,
            "url": url,
        }

    dest = _unique_path(host_workspace_import_dir(child_id, "runs", f"{run_id}/{safe_rel}"))
    dest.parent.mkdir(parents=True, exist_ok=True)
    written = 0
    with dest.open("wb") as handle:
        for chunk in resp.iter_content(chunk_size=1024 * 256):
            if not chunk:
                continue
            written += len(chunk)
            if written > MAX_TRANSFER_BYTES:
                handle.close()
                dest.unlink(missing_ok=True)
                return {"success": False, "error": "file too large", "url": url}
            handle.write(chunk)
    try:
        child_name = str(child.get("name") or child_id)
        registered = register_existing_staging_file(
            dest,
            task_id=f"worker-pull-{sanitize_child_id(child_id, fallback='child')}-{uuid.uuid4().hex[:10]}",
            task_title=f"从 {child_name} Worker 拉回 · {dest.name}",
            source_type="worker",
            source_id=str(child_id),
            source_name=child_name,
            source_label=f"从 {child_name} Worker 拉回",
        )
        delivery_id = str((registered.get("delivery") or {}).get("delivery_id") or "")
    except Exception as exc:
        dest.unlink(missing_ok=True)
        return {"success": False, "error": f"delivery registration failed: {exc}", "url": url}
    return {
        "success": True,
        "child_id": child_id,
        "run_id": run_id,
        "source_path": safe_rel,
        "saved_path": str(dest),
        "host_temp_path": str(dest),
        "size": dest.stat().st_size if dest.exists() else 0,
        "delivery_id": delivery_id,
        "review_status": "pending_review",
        "url": url,
    }


def list_child_workspace(child_id: str, *, zone: str = "storage", path: str = "", recursive: bool = True) -> Dict[str, Any]:
    child = get_child(child_id)
    if not child:
        return {"success": False, "error": "child_not_found"}
    base = child_base_url(child)
    if not base:
        return {"success": False, "error": "missing_base_url"}
    params = {"zone": sanitize_zone(zone), "path": path or "", "recursive": "1" if recursive else "0"}
    url = f"{base}/v1/workspace/files"
    try:
        resp = _WORKER_HTTP.get(
            url,
            headers=_child_headers(child),
            params=params,
            timeout=_child_timeout(child),
        )
        data = resp.json() if resp.content else {}
    except Exception as exc:
        return {"success": False, "error": str(exc), "url": url}
    ok = resp.status_code == 200 and bool(data.get("success", True))
    return {
        "success": ok,
        "status_code": resp.status_code,
        "child_id": child_id,
        "url": url,
        **(data if isinstance(data, dict) else {"response": data}),
    }


def upload_to_child_workspace(
    child_id: str,
    *,
    zone: str = "storage",
    dest_path: str = "",
    filename: str = "",
    data: bytes = b"",
    source: Optional[BinaryIO] = None,
    source_size: Optional[int] = None,
    overwrite: bool = True,
) -> Dict[str, Any]:
    child = get_child(child_id)
    if not child:
        return {"success": False, "error": "child_not_found"}
    base = child_base_url(child)
    if not base:
        return {"success": False, "error": "missing_base_url"}
    if source_size is not None and int(source_size) > MAX_TRANSFER_BYTES:
        return {"success": False, "error": "file too large"}
    if source is None and len(data or b"") > MAX_TRANSFER_BYTES:
        return {"success": False, "error": "file too large"}
    name = str(filename or Path(dest_path).name or "upload.bin")
    url = f"{base}/v1/workspace/files"
    files = {"file": (name, data)}
    form = {
        "zone": zone or "storage",
        "path": dest_path or name,
        "overwrite": "1" if overwrite else "0",
    }
    try:
        if source is not None:
            files = {"file": (name, source, "application/octet-stream")}
        resp = _WORKER_HTTP.post(
            url,
            headers=_child_headers(child),
            data=form,
            files=files,
            timeout=(15, max(_child_timeout(child, minimum=300), 60 * 60)),
        )
        body = resp.json() if resp.content else {}
    except Exception as exc:
        return {"success": False, "error": str(exc), "url": url}
    ok = resp.status_code < 400 and bool(body.get("success", True))
    return {
        "success": ok,
        "status_code": resp.status_code,
        "child_id": child_id,
        "url": url,
        **(body if isinstance(body, dict) else {"response": body}),
    }


def send_host_file_to_child(
    child_id: str,
    *,
    source_path: str,
    zone: str = "storage",
    dest_path: str = "",
    overwrite: bool = True,
) -> Dict[str, Any]:
    src = Path(str(source_path or "")).expanduser()
    if not src.is_absolute():
        src = host_temp_root() / src
    src = src.resolve()
    if not src.is_file():
        return {"success": False, "error": "source_not_found", "source_path": str(src)}
    if not _allowed_host_source(src):
        return {"success": False, "error": "source_not_allowed", "source_path": str(src)}
    rel = dest_path or src.name
    with src.open("rb") as handle:
        return upload_to_child_workspace(
            child_id,
            zone=zone,
            dest_path=rel,
            filename=src.name,
            source=handle,
            source_size=src.stat().st_size,
            overwrite=overwrite,
        )


def import_child_workspace_file(
    child_id: str,
    *,
    zone: str = "storage",
    path: str = "",
) -> Dict[str, Any]:
    """Download a worker workspace file into the host temp zone."""
    child = get_child(child_id)
    if not child:
        return {"success": False, "error": "child_not_found"}
    rel = str(path or "").replace("\\", "/").lstrip("/")
    if not rel or ".." in rel.split("/"):
        return {"success": False, "error": "path is required"}
    base = child_base_url(child)
    if not base:
        return {"success": False, "error": "missing_base_url"}
    url = f"{base}/v1/workspace/file"
    try:
        resp = _WORKER_HTTP.get(
            url,
            headers=_child_headers(child),
            params={"zone": sanitize_zone(zone), "path": rel},
            timeout=_child_timeout(child, minimum=300),
            stream=True,
        )
    except Exception as exc:
        return {"success": False, "error": str(exc), "url": url}
    if resp.status_code != 200:
        return {
            "success": False,
            "error": f"download_failed:{resp.status_code}",
            "status_code": resp.status_code,
            "url": url,
        }
    dest = _unique_path(host_workspace_import_dir(child_id, sanitize_zone(zone), rel))
    dest.parent.mkdir(parents=True, exist_ok=True)
    written = 0
    with dest.open("wb") as handle:
        for chunk in resp.iter_content(chunk_size=1024 * 256):
            if not chunk:
                continue
            written += len(chunk)
            if written > MAX_TRANSFER_BYTES:
                handle.close()
                dest.unlink(missing_ok=True)
                return {"success": False, "error": "file too large", "url": url}
            handle.write(chunk)
    rel_host = ""
    try:
        rel_host = dest.relative_to(host_temp_root()).as_posix()
    except ValueError:
        rel_host = str(dest)
    child_name = str(child.get("name") or child_id)
    try:
        registered = register_existing_staging_file(
            dest,
            task_id=f"worker-pull-{sanitize_child_id(child_id, fallback='child')}-{uuid.uuid4().hex[:10]}",
            task_title=f"从 {child_name} Worker 拉取 · {dest.name}",
            source_type="worker",
            source_id=str(child_id),
            source_name=child_name,
            source_label=f"从 {child_name} Worker 拉取",
        )
        delivery_id = str((registered.get("delivery") or {}).get("delivery_id") or "")
    except Exception as exc:
        dest.unlink(missing_ok=True)
        return {"success": False, "error": f"delivery registration failed: {exc}", "url": url}
    return {
        "success": True,
        "child_id": child_id,
        "zone": zone or "storage",
        "source_path": rel,
        "saved_path": str(dest),
        "host_temp_path": str(dest),
        "host_temp_rel": f"temp/{rel_host}" if not rel_host.startswith("temp/") else rel_host,
        "size": dest.stat().st_size if dest.exists() else 0,
        "delivery_id": delivery_id,
        "review_status": "pending_review",
        "url": url,
    }


def build_child_job_manifest(
    child_id: str,
    *,
    goal: str,
    input_files: List[Dict[str, Any]],
    context: Optional[Dict[str, Any]] = None,
    allow_shell: bool = False,
    allow_cli: Optional[List[str]] = None,
    expires_in_minutes: int = 60,
    max_output_bytes: Optional[int] = None,
) -> Dict[str, Any]:
    """Create the master-owned v2 job manifest and resolve permitted inputs.

    `input_files` entries contain a master-controlled `source_path` and optional
    `path` (the relative name visible to the Worker).  Source paths stay within
    the same approved host roots as the existing manual transfer API.
    """
    child = get_child(child_id)
    if not child:
        raise ValueError("child_not_found")
    token = _resolve_token(child)
    if not token:
        raise ValueError("worker token is required for v2 jobs")
    goal = str(goal or "").strip()
    if not goal:
        raise ValueError("goal is required")
    files: List[Dict[str, Any]] = []
    resolved_inputs: List[Dict[str, Any]] = []
    used_paths = set()
    total = 0
    for index, item in enumerate(input_files or []):
        if not isinstance(item, dict):
            raise ValueError("input_files entries must be objects")
        source = Path(str(item.get("source_path") or "")).expanduser()
        if not source.is_absolute():
            source = (host_temp_root() / source).resolve()
        else:
            source = source.resolve()
        if not source.is_file():
            raise ValueError(f"input file not found: {source}")
        if not _allowed_host_source(source):
            raise ValueError(f"input file not allowed: {source}")
        rel = _normalize_job_rel(item.get("path") or source.name)
        if rel in used_paths:
            raise ValueError("duplicate input path")
        used_paths.add(rel)
        size = source.stat().st_size
        total += size
        if total > MAX_TRANSFER_BYTES:
            raise ValueError("total input size exceeds limit")
        field = f"input_{index}"
        files.append({"field": field, "path": rel, "size": size, "sha256": _sha256_file(source)})
        resolved_inputs.append({"field": field, "source": source})
    now = datetime.now(timezone.utc)
    expiry = now + timedelta(minutes=max(1, min(int(expires_in_minutes), 24 * 60)))
    manifest = {
        "protocol": WORKER_FILE_PROTOCOL,
        "job_id": f"wjob-{uuid.uuid4().hex[:16]}",
        "issued_at": now.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "expires_at": expiry.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "task": {"goal": goal, **({"context": dict(context)} if isinstance(context, dict) else {})},
        "inputs": files,
        "permissions": {
            "read_scope": "computer_readonly",
            "write_scope": "job_sandbox",
            "allow_shell": bool(allow_shell),
            "allow_cli": [str(item).strip().lower() for item in (allow_cli or []) if str(item).strip()],
        },
        "output_policy": {
            # Default to the largest budget a Worker accepts instead of the
            # 2 GiB transfer ceiling, which every Worker would reject.
            "max_bytes": max(
                0,
                min(
                    int(max_output_bytes) if max_output_bytes is not None else WORKER_JOB_MAX_BYTES,
                    MAX_TRANSFER_BYTES,
                    WORKER_JOB_MAX_BYTES,
                ),
            )
        },
    }
    return {"manifest": manifest, "signature": _sign_manifest(manifest, token), "inputs": resolved_inputs}


WORKER_JOB_STORE_PROTOCOL = "worker-file/v2-pull"
_WORKER_JOB_LOCK = threading.RLock()


def _worker_job_root() -> Path:
    return (Path(DATA_PATH).resolve() / "worker_jobs").resolve()


def _worker_job_dir(child_id: str, job_id: str) -> Path:
    return _worker_job_root() / sanitize_child_id(child_id, fallback="worker") / sanitize_child_id(job_id, fallback="job")


def _worker_job_record_path(child_id: str, job_id: str) -> Path:
    return _worker_job_dir(child_id, job_id) / "job.json"


def _write_worker_job_record(path: Path, record: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    temporary.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def _read_worker_job_record(child_id: str, job_id: str) -> Optional[Dict[str, Any]]:
    path = _worker_job_record_path(child_id, job_id)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    return payload if isinstance(payload, dict) else None


def _job_time() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _job_public(record: Dict[str, Any]) -> Dict[str, Any]:
    manifest = record.get("manifest") if isinstance(record.get("manifest"), dict) else {}
    result = record.get("result_manifest") if isinstance(record.get("result_manifest"), dict) else {}
    return {
        "job_id": str(record.get("job_id") or ""),
        "status": str(record.get("status") or "queued"),
        "created_at": str(record.get("created_at") or ""),
        "updated_at": str(record.get("updated_at") or ""),
        "goal": str((manifest.get("task") or {}).get("goal") or ""),
        "result_text": str(record.get("result_text") or ""),
        "error": str(record.get("error") or ""),
        "artifacts": list(result.get("artifacts") or []),
        "task": manifest.get("task") if isinstance(manifest.get("task"), dict) else {},
    }


def enqueue_child_job(child_id: str, *, manifest: Dict[str, Any], signature: str, inputs: List[Dict[str, Any]]) -> Dict[str, Any]:
    job_id = str(manifest.get("job_id") or "").strip()
    if not job_id:
        raise ValueError("job_id is required")
    job_dir = _worker_job_dir(child_id, job_id)
    input_dir = job_dir / "input"
    input_dir.mkdir(parents=True, exist_ok=True)
    stored_inputs: List[Dict[str, Any]] = []
    for item in inputs:
        field = str(item.get("field") or "").strip()
        source = item.get("source")
        if not field or not isinstance(source, Path):
            raise ValueError("invalid input entry")
        target = input_dir / field
        shutil.copy2(source, target)
        stored_inputs.append(
            {
                "field": field,
                "path": str(item.get("path") or source.name),
                "size": int(item.get("size") or target.stat().st_size),
                "sha256": str(item.get("sha256") or _sha256_file(target)),
            }
        )
    record = {
        "protocol": WORKER_JOB_STORE_PROTOCOL,
        "job_id": job_id,
        "child_id": child_id,
        "status": "queued",
        "manifest": manifest,
        "signature": signature,
        "inputs": stored_inputs,
        "created_at": _job_time(),
        "updated_at": _job_time(),
        "claimed_at": "",
        "lease_until": 0.0,
        "result_manifest": None,
        "result_signature": "",
        "result_text": "",
        "error": "",
    }
    with _WORKER_JOB_LOCK:
        _write_worker_job_record(_worker_job_record_path(child_id, job_id), record)
    return record


def child_job_input_file(child_id: str, job_id: str, field: str) -> Optional[Path]:
    name = str(field or "").strip()
    if not name or "/" in name or "\\" in name or name.startswith("."):
        return None
    path = _worker_job_dir(child_id, job_id) / "input" / name
    return path if path.is_file() else None


def claim_child_job(child_id: str, *, lease_seconds: int = 120) -> Dict[str, Any]:
    child = get_child(child_id)
    if not child:
        return {"success": False, "error": "child_not_found"}
    now = time.time()
    root = _worker_job_root() / sanitize_child_id(child_id, fallback="worker")
    with _WORKER_JOB_LOCK:
        candidates = sorted(root.glob("*/job.json")) if root.is_dir() else []
        for path in candidates:
            try:
                record = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                continue
            if not isinstance(record, dict):
                continue
            status = str(record.get("status") or "queued")
            lease_until = float(record.get("lease_until") or 0)
            if status not in {"queued", "claimed", "running"}:
                continue
            if status != "queued" and lease_until > now:
                continue
            record["status"] = "claimed"
            record["claimed_at"] = _job_time()
            record["lease_until"] = now + max(30, min(int(lease_seconds), 600))
            record["updated_at"] = _job_time()
            _write_worker_job_record(path, record)
            return {
                "success": True,
                "job": {
                    "job_id": record["job_id"],
                    "manifest": record.get("manifest") or {},
                    "signature": record.get("signature") or "",
                    "inputs": record.get("inputs") or [],
                },
            }
    return {"success": True, "job": None}


def release_child_job(child_id: str, job_id: str, *, reason: str = "") -> Dict[str, Any]:
    with _WORKER_JOB_LOCK:
        record = _read_worker_job_record(child_id, job_id)
        if not record:
            return {"success": False, "error": "job_not_found"}
        if str(record.get("status") or "") in {"succeeded", "failed", "cancelled"}:
            return {"success": True, "status": record.get("status")}
        record["status"] = "queued"
        record["lease_until"] = 0.0
        record["error"] = str(reason or "")[:500]
        record["updated_at"] = _job_time()
        _write_worker_job_record(_worker_job_record_path(child_id, job_id), record)
    return {"success": True, "status": "queued"}


def record_child_job_result(child_id: str, job_id: str, *, result_manifest: Dict[str, Any], result_signature: str, artifacts: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    child = get_child(child_id)
    if not child:
        return {"success": False, "error": "child_not_found"}
    if not _verify_manifest(result_manifest, result_signature, _resolve_token(child)):
        return {"success": False, "error": "invalid_result_signature"}
    status = str(result_manifest.get("status") or "").strip().lower()
    if status not in {"succeeded", "failed", "cancelled"}:
        return {"success": False, "error": "invalid_result_status"}
    with _WORKER_JOB_LOCK:
        record = _read_worker_job_record(child_id, job_id)
        if not record:
            return {"success": False, "error": "job_not_found"}
        output_dir = _worker_job_dir(child_id, job_id) / "output"
        output_dir.mkdir(parents=True, exist_ok=True)
        for artifact in artifacts or []:
            field = str(artifact.get("field") or "").strip()
            rel_path = str(artifact.get("path") or "").strip().replace("\\", "/").lstrip("/")
            if not field or not rel_path:
                continue
            try:
                safe_rel = _normalize_job_rel(rel_path)
            except ValueError:
                continue
            source = artifact.get("source")
            if not isinstance(source, Path) or not source.is_file():
                continue
            target = (output_dir / safe_rel).resolve()
            try:
                target.relative_to(output_dir.resolve())
            except ValueError:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            expected_size = int(artifact.get("size") or target.stat().st_size)
            expected_hash = str(artifact.get("sha256") or "")
            if target.stat().st_size != expected_size:
                target.unlink(missing_ok=True)
                continue
            if expected_hash and _sha256_file(target) != expected_hash:
                target.unlink(missing_ok=True)
                continue
        record["status"] = status
        record["result_manifest"] = result_manifest
        record["result_signature"] = result_signature
        record["result_text"] = str(result_manifest.get("result_text") or "")
        record["error"] = str(result_manifest.get("error") or "")
        record["updated_at"] = _job_time()
        record["lease_until"] = 0.0
        _write_worker_job_record(_worker_job_record_path(child_id, job_id), record)
        return {"success": True, "status": status, "job": _job_public(record)}


def _wait_child_job(child_id: str, job_id: str, *, timeout: int) -> Dict[str, Any]:
    deadline = time.time() + max(1, int(timeout))
    while time.time() < deadline:
        record = _read_worker_job_record(child_id, job_id)
        if record and str(record.get("status") or "") in {"succeeded", "failed", "cancelled"}:
            return record
        time.sleep(0.5)
    return _read_worker_job_record(child_id, job_id) or {}


def submit_child_job(child_id: str, *, goal: str, input_files: Optional[List[Dict[str, Any]]] = None, context: Optional[Dict[str, Any]] = None, allow_shell: bool = False, allow_cli: Optional[List[str]] = None, expires_in_minutes: int = 60, sync: bool = False, dry_run: bool = False) -> Dict[str, Any]:
    child = get_child(child_id)
    if not child:
        return {"success": False, "error": "child_not_found"}
    try:
        package = build_child_job_manifest(
            child_id,
            goal=goal,
            input_files=list(input_files or []),
            context=context,
            allow_shell=allow_shell,
            allow_cli=allow_cli,
            expires_in_minutes=expires_in_minutes,
        )
        record = enqueue_child_job(
            child_id,
            manifest=package["manifest"],
            signature=package["signature"],
            inputs=package["inputs"],
        )
    except (TypeError, ValueError) as exc:
        return {"success": False, "error": str(exc)}
    job_id = str(record.get("job_id") or "")
    if sync:
        final = _wait_child_job(child_id, job_id, timeout=_child_timeout(child, minimum=300))
        public = _job_public(final) if final else {}
        response = {
            "success": str(final.get("status") or "") == "succeeded",
            "run": public,
            "job": public,
            "result_manifest": final.get("result_manifest") if final else None,
            "result_signature": final.get("result_signature") if final else "",
        }
        return {
            "success": bool(response["success"]),
            "child_id": child_id,
            "job_id": job_id,
            "manifest": package["manifest"],
            "response": response,
            "queued": True,
        }
    response = {"success": True, "queued": True, "run": _job_public(record), "job": _job_public(record)}
    return {
        "success": True,
        "child_id": child_id,
        "job_id": job_id,
        "manifest": package["manifest"],
        "response": response,
        "queued": True,
    }


def get_child_job(child_id: str, job_id: str) -> Dict[str, Any]:
    child = get_child(child_id)
    if not child:
        return {"success": False, "error": "child_not_found"}
    record = _read_worker_job_record(child_id, job_id)
    if not record:
        return {"success": False, "error": "job_not_found", "child_id": child_id, "job_id": job_id}
    response = {
        "success": True,
        "job": _job_public(record),
        "result_manifest": record.get("result_manifest"),
        "result_signature": record.get("result_signature") or "",
    }
    return {
        "success": True,
        "child_id": child_id,
        "job_id": job_id,
        "status": record.get("status"),
        "response": response,
        **response,
    }


def download_child_job_output(child_id: str, job_id: str, rel_path: str) -> Dict[str, Any]:
    state = get_child_job(child_id, job_id)
    if not state.get("success"):
        return state
    result = state.get("result_manifest")
    if not isinstance(result, dict):
        return {"success": False, "error": "job_not_finished", "job_id": job_id}
    try:
        safe_rel = _normalize_job_rel(rel_path)
    except ValueError as exc:
        return {"success": False, "error": str(exc)}
    artifact = next((item for item in result.get("artifacts") or [] if item.get("path") == safe_rel), None)
    if not isinstance(artifact, dict):
        return {"success": False, "error": "output_not_declared", "job_id": job_id}
    if str(state.get("status") or "") not in {"succeeded", "failed", "cancelled"}:
        return {"success": False, "error": "job_not_finished", "job_id": job_id}
    source = _worker_job_dir(child_id, job_id) / "output" / safe_rel
    if not source.is_file():
        return {"success": False, "error": "output_not_found", "job_id": job_id}
    dest = _unique_path(host_workspace_import_dir(child_id, "runs", f"{job_id}/{safe_rel}"))
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, dest)
    if dest.stat().st_size != int(artifact.get("size") or -1) or _sha256_file(dest) != str(artifact.get("sha256") or ""):
        dest.unlink(missing_ok=True)
        return {"success": False, "error": "output hash or size mismatch", "job_id": job_id}
    return {
        "success": True,
        "child_id": child_id,
        "job_id": job_id,
        "path": str(dest),
        "rel_path": safe_rel,
        "size": dest.stat().st_size,
        "sha256": _sha256_file(dest),
    }




# ---------------------------------------------------------------------------
# Worker workspace file manager
# ---------------------------------------------------------------------------

def _child_request_headers(child: Dict[str, Any]) -> Dict[str, str]:
    token = _resolve_token(child)
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return headers


def list_child_workspace_files(child_id: str, path: str = "", internal: bool = False) -> Dict[str, Any]:
    """List one directory inside the Worker workspace."""
    child = get_child(child_id)
    if not child:
        return {"success": False, "error": "child_not_found"}
    url = f"{child_base_url(child)}/v1/panel/workspace/files"
    params = {"path": path, "internal": "1" if internal else "0"}
    try:
        resp = _WORKER_HTTP.get(url, headers=_child_request_headers(child), params=params, timeout=30)
        data = resp.json() if resp.content else {}
    except Exception as exc:
        return {"success": False, "error": str(exc)}
    if not isinstance(data, dict):
        return {"success": False, "error": "invalid_response"}
    if resp.status_code >= 400:
        data.setdefault("status_code", resp.status_code)
        return data
    return data


def download_child_workspace_file(child_id: str, path: str) -> Dict[str, Any]:
    """Fetch one file from the Worker workspace into host temp storage."""
    child = get_child(child_id)
    if not child:
        return {"success": False, "error": "child_not_found"}
    rel = str(path or "").replace("\\", "/").strip("/")
    if not rel:
        return {"success": False, "error": "path is required"}
    url = f"{child_base_url(child)}/v1/panel/workspace/files/download"
    try:
        resp = _WORKER_HTTP.get(url, headers=_child_request_headers(child), params={"path": rel}, timeout=120)
    except Exception as exc:
        return {"success": False, "error": str(exc)}
    if resp.status_code >= 400:
        return {"success": False, "error": f"worker_http_{resp.status_code}"}
    return {"success": True, "filename": Path(rel).name, "content": resp.content, "rel_path": rel}


def upload_child_workspace_file(
    child_id: str,
    path: str,
    filename: str,
    content: bytes,
    conflict: str = "error",
) -> Dict[str, Any]:
    """Push one file into a directory of the Worker workspace."""
    child = get_child(child_id)
    if not child:
        return {"success": False, "error": "child_not_found"}
    url = f"{child_base_url(child)}/v1/panel/workspace/files"
    files = {"file": (str(filename or "upload.bin"), content, "application/octet-stream")}
    data = {"path": path, "conflict": str(conflict or "error")}
    try:
        resp = _WORKER_HTTP.post(url, headers=_child_request_headers(child), data=data, files=files, timeout=120)
        data = resp.json() if resp.content else {}
    except Exception as exc:
        return {"success": False, "error": str(exc)}
    if not isinstance(data, dict):
        return {"success": False, "error": "invalid_response"}
    if resp.status_code >= 400:
        data.setdefault("status_code", resp.status_code)
        return data
    return data


def create_child_workspace_dir(child_id: str, path: str) -> Dict[str, Any]:
    """Create one directory inside the Worker workspace."""
    child = get_child(child_id)
    if not child:
        return {"success": False, "error": "child_not_found"}
    url = f"{child_base_url(child)}/v1/panel/workspace/files/mkdir"
    try:
        resp = _WORKER_HTTP.post(
            url, headers=_child_request_headers(child), json={"path": path}, timeout=30
        )
        data = resp.json() if resp.content else {}
    except Exception as exc:
        return {"success": False, "error": str(exc)}
    if not isinstance(data, dict):
        return {"success": False, "error": "invalid_response"}
    if resp.status_code >= 400:
        data.setdefault("status_code", resp.status_code)
    return data


def move_child_workspace_entry(
    child_id: str, from_path: str, to_path: str, *, overwrite: bool = False
) -> Dict[str, Any]:
    """Rename or move one entry inside the Worker workspace."""
    child = get_child(child_id)
    if not child:
        return {"success": False, "error": "child_not_found"}
    url = f"{child_base_url(child)}/v1/panel/workspace/files/move"
    try:
        resp = _WORKER_HTTP.post(
            url,
            headers=_child_request_headers(child),
            json={"from": from_path, "to": to_path, "overwrite": bool(overwrite)},
            timeout=60,
        )
        data = resp.json() if resp.content else {}
    except Exception as exc:
        return {"success": False, "error": str(exc)}
    if not isinstance(data, dict):
        return {"success": False, "error": "invalid_response"}
    if resp.status_code >= 400:
        data.setdefault("status_code", resp.status_code)
    return data


def delete_child_workspace_entry(child_id: str, path: str) -> Dict[str, Any]:
    child = get_child(child_id)
    if not child:
        return {"success": False, "error": "child_not_found"}
    url = f"{child_base_url(child)}/v1/panel/workspace/files/delete"
    try:
        resp = _WORKER_HTTP.post(url, headers=_child_request_headers(child), json={"path": path}, timeout=30)
        data = resp.json() if resp.content else {}
    except Exception as exc:
        return {"success": False, "error": str(exc)}
    if not isinstance(data, dict):
        return {"success": False, "error": "invalid_response"}
    if resp.status_code >= 400:
        data.setdefault("status_code", resp.status_code)
        return data
    return data
