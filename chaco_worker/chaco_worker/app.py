from __future__ import annotations

import asyncio
import hmac
import json
import mimetypes
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from inspect import isawaitable
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import unquote, urlparse

import requests
from quart import Quart, jsonify, request, send_file, websocket

from chaco_worker import WORKER_PROTOCOL, WORKER_VERSION
from chaco_worker import local_cli, panel_store
from chaco_worker.terminal_session import terminal_manager
from chaco_worker.cli_detect import detect_local_clis, summarize_cli_ids
from chaco_worker.config import WorkerConfig
from chaco_worker.executor import _master_cli_enabled, execute_run
from chaco_worker.job_manifest import (
    build_result_manifest,
    normalize_relative_path,
    sha256_file,
    sign_manifest,
    validate_job_manifest,
    verify_manifest_signature,
)
from chaco_worker.panel_media import PanelMediaError, ask_image, local_ocr, translate_text
from chaco_worker.run_store import RunStore
from chaco_worker.workspace import (
    MAX_FILE_BYTES,
    ensure_workspace,
    list_files as list_workspace_files,
    resolve_in_zone,
    summarize_workspace,
    zone_dir,
    write_file as write_workspace_file,
    write_file_stream as write_workspace_file_stream,
)



def _worker_http_session() -> "requests.Session":
    """Direct HTTP for master links: never route private addresses via a proxy."""
    import requests as _requests

    session = _requests.Session()
    session.trust_env = False
    session.proxies = {"http": None, "https": None}
    session.headers["Connection"] = "close"
    return session


_WORKER_HTTP = _worker_http_session()

def create_worker_app(config: Optional[WorkerConfig] = None) -> Quart:
    cfg = config or WorkerConfig.from_env()
    cfg.runs_dir.mkdir(parents=True, exist_ok=True)
    ensure_workspace(cfg.data_root)
    store = RunStore(cfg.runs_dir)
    app = Quart("chaco-worker")
    # The floating panel lives on its own webview origin (`tauri.localhost` in a
    # packaged build, `localhost:<port>` during development) and talks to this
    # loopback Worker, so every panel request is cross-origin.  Only the panel
    # origins are echoed back; the bearer token stays the actual boundary.
    panel_origin_hosts = {"tauri.localhost", "localhost", "127.0.0.1", "::1"}

    def _panel_origin_allowed(origin: str) -> bool:
        try:
            parsed = urlparse(origin)
        except ValueError:
            return False
        if parsed.scheme not in {"http", "https", "tauri"}:
            return False
        return (parsed.hostname or "").lower() in panel_origin_hosts

    @app.after_request
    async def _panel_cors_headers(response):
        origin = str(request.headers.get("Origin") or "").strip()
        if origin and _panel_origin_allowed(origin):
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type"
            response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
            response.headers["Access-Control-Max-Age"] = "600"
            response.headers["Vary"] = "Origin"
        return response

    # The Worker accepts large files only through multipart streaming routes.
    # JSON payloads remain a convenience path and are not used by the panel.
    app.config["MAX_CONTENT_LENGTH"] = MAX_FILE_BYTES + 1024 * 1024
    app.config["WORKER_CONFIG"] = cfg
    app.config["WORKER_STORE"] = store
    running_lock = threading.Semaphore(cfg.max_concurrent_runs)
    active_runs = {"count": 0}
    active_lock = threading.Lock()
    # This state is intentionally local and contains no pairing secret.  It
    # lets the desktop panel distinguish "the local Worker is reachable" from
    # "the paired main system is currently reachable".
    master_link_lock = threading.Lock()
    master_link: Dict[str, Any] = {
        "configured": False,
        "state": "unconfigured",
        "last_attempt_at": "",
        "last_success_at": "",
        "last_error": "",
        "failure_count": 0,
        "next_retry_in_sec": 0,
    }
    master_heartbeat_started = False
    master_heartbeat_start_lock = threading.Lock()

    def _master_panel_url(suffix: str = "") -> str:
        base = str(cfg.master_base_url or "").strip().rstrip("/")
        child_id = str(cfg.master_child_id or "").strip()
        if not base or not child_id:
            return ""
        return f"{base}/api/agent/children/{child_id}/panel{suffix}"

    def _normalize_master_base_url(value: Any) -> str:
        """Accept a bare Tailscale IP and apply the main-system default port."""
        raw = str(value or "").strip().rstrip("/")
        if not raw:
            return ""
        candidate = raw if "://" in raw else f"http://{raw}"
        parsed = urlparse(candidate)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            return ""
        host = parsed.hostname
        # Chaco's standalone backend defaults to 7000.  A user can still
        # append :port for an Electron instance that selected another port.
        try:
            port = parsed.port or 7000
        except ValueError:
            return ""
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        return f"{parsed.scheme}://{host}:{port}"

    def _master_headers() -> Dict[str, str]:
        token = str(cfg.master_token or cfg.shared_token or "").strip()
        return {"Authorization": f"Bearer {token}"} if token else {}

    def _now_iso() -> str:
        return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    def _link_status() -> Dict[str, Any]:
        with master_link_lock:
            result = dict(master_link)
            result["configured"] = bool(_master_panel_url())
            result.pop("retry_after_monotonic", None)
            return result

    def _mark_master_link(*, ok: bool, error: str = "") -> None:
        now_monotonic = time.monotonic()
        with master_link_lock:
            master_link["configured"] = bool(_master_panel_url())
            master_link["last_attempt_at"] = _now_iso()
            if ok:
                master_link.update(
                    {
                        "state": "connected",
                        "last_success_at": _now_iso(),
                        "last_error": "",
                        "failure_count": 0,
                        "next_retry_in_sec": 0,
                        "retry_after_monotonic": 0.0,
                    }
                )
                return
            failures = int(master_link.get("failure_count") or 0) + 1
            # A short exponential backoff prevents a stopped master from being
            # hammered while still recovering promptly when it returns.
            delay = min(60, 2 ** min(failures, 5))
            master_link.update(
                {
                    "state": "backoff",
                    "last_error": str(error or "master_unreachable"),
                    "failure_count": failures,
                    "next_retry_in_sec": delay,
                    "retry_after_monotonic": now_monotonic + delay,
                }
            )

    def _fetch_master_panel(*, force: bool = False) -> Dict[str, Any]:
        url = _master_panel_url()
        if not url:
            with master_link_lock:
                master_link.update(
                    {
                        "configured": False,
                        "state": "unconfigured",
                        "last_error": "",
                        "failure_count": 0,
                        "next_retry_in_sec": 0,
                        "retry_after_monotonic": 0.0,
                    }
                )
            return {"success": False, "error": "master_not_configured"}
        with master_link_lock:
            retry_after = float(master_link.get("retry_after_monotonic") or 0.0)
        if not force and retry_after > time.monotonic():
            remaining = max(1, int(retry_after - time.monotonic() + 0.999))
            status = _link_status()
            status["next_retry_in_sec"] = remaining
            return {"success": False, "error": "master_backoff", "link": status}
        try:
            response = _WORKER_HTTP.get(url, headers=_master_headers(), timeout=12)
            body = response.json() if response.content else {}
            if response.status_code >= 400:
                error = str(body.get("error") or f"master_http_{response.status_code}") if isinstance(body, dict) else f"master_http_{response.status_code}"
                _mark_master_link(ok=False, error=error)
                return {"success": False, "error": error, "link": _link_status()}
            if not isinstance(body, dict):
                _mark_master_link(ok=False, error="invalid_master_response")
                return {"success": False, "error": "invalid_master_response", "link": _link_status()}
            if body.get("success") is not True:
                error = str(body.get("error") or "master_rejected_snapshot")
                _mark_master_link(ok=False, error=error)
                return {"success": False, "error": error, "link": _link_status()}
            _mark_master_link(ok=True)
            body["link"] = _link_status()
            return body
        except Exception as exc:
            _mark_master_link(ok=False, error=str(exc))
            return {"success": False, "error": str(exc), "link": _link_status()}

    def _start_master_heartbeat() -> None:
        """Maintain a lightweight control-plane heartbeat after pairing.

        The main system receives the panel request and records the observed
        heartbeat.  This survives a desktop UI being collapsed or closed, and
        applies the same backoff as on-demand panel refreshes.
        """
        nonlocal master_heartbeat_started
        with master_heartbeat_start_lock:
            if master_heartbeat_started:
                return
            master_heartbeat_started = True

        def _loop() -> None:
            while True:
                result = _fetch_master_panel()
                if result.get("success"):
                    delay = 20
                else:
                    link = result.get("link") if isinstance(result.get("link"), dict) else {}
                    delay = max(2, min(60, int(link.get("next_retry_in_sec") or 5)))
                time.sleep(delay)

        threading.Thread(target=_loop, name="worker-master-heartbeat", daemon=True).start()
        _start_master_pull()

    master_pull_started = False
    master_pull_lock = threading.Lock()

    def _master_worker_url(suffix: str = "") -> str:
        base = str(cfg.master_base_url or "").strip().rstrip("/")
        child = str(cfg.master_child_id or "").strip()
        if not base or not child:
            return ""
        return f"{base}/api/agent/children/{child}/jobs{suffix}"

    def _worker_auth_headers() -> Dict[str, str]:
        token = str(cfg.shared_token or "").strip()
        return {"Authorization": f"Bearer {token}"} if token else {}

    def _release_pulled_job(job_id: str, reason: str) -> None:
        url = _master_worker_url(f"/{job_id}/release")
        if not url:
            return
        try:
            _WORKER_HTTP.post(url, headers=_master_headers(), json={"reason": reason}, timeout=20)
        except Exception:
            pass

    def _upload_pulled_result(job_id: str, result: Dict[str, Any], signature: str) -> bool:
        url = _master_worker_url(f"/{job_id}/result")
        if not url or not signature:
            return False
        record = store.get(job_id)
        root = Path(str((record.meta or {}).get("run_root") or "")).expanduser() if record else Path("")
        handles = []
        try:
            files = {}
            for index, artifact in enumerate(result.get("artifacts") or []):
                if not isinstance(artifact, dict):
                    continue
                rel = str(artifact.get("path") or "").strip()
                source = (root / "out" / normalize_relative_path(rel)).resolve() if str(root) and rel else None
                if source is None or not source.is_file():
                    continue
                handle = source.open("rb")
                handles.append(handle)
                files[f"artifact_{index}"] = (source.name, handle, "application/octet-stream")
            response = _WORKER_HTTP.post(
                url,
                headers=_master_headers(),
                data={"manifest": json.dumps(result, ensure_ascii=False), "signature": signature},
                files=files,
                timeout=300,
            )
            return response.status_code < 400
        except Exception:
            return False
        finally:
            for handle in handles:
                handle.close()

    def _watch_pulled_job(job_id: str) -> None:
        local_url = f"http://127.0.0.1:{cfg.port}/v2/jobs/{job_id}"
        terminal = {"succeeded", "failed", "cancelled"}
        for _ in range(3600):
            try:
                response = _WORKER_HTTP.get(local_url, headers=_worker_auth_headers(), timeout=30)
                body = response.json() if response.content else {}
            except Exception:
                time.sleep(2)
                continue
            record = body.get("job") if isinstance(body, dict) else {}
            status = str((record or {}).get("status") or "")
            if status not in terminal:
                time.sleep(2)
                continue
            result = body.get("result_manifest")
            signature = str(body.get("result_signature") or "")
            if isinstance(result, dict):
                for _attempt in range(5):
                    if _upload_pulled_result(job_id, result, signature):
                        return
                    time.sleep(3)
            return

    def _run_pulled_job(job: Dict[str, Any]) -> None:
        job_id = str(job.get("job_id") or "").strip()
        manifest = job.get("manifest") if isinstance(job.get("manifest"), dict) else {}
        signature = str(job.get("signature") or "")
        if not job_id or not manifest or not signature:
            return
        existing = store.get(job_id)
        if existing is not None:
            # The claim was retried (lease expiry) but this Worker already has
            # the run; just resume watching it instead of creating a duplicate.
            threading.Thread(target=_watch_pulled_job, args=(job_id,), name=f"worker-pull-watch-{job_id}", daemon=True).start()
            return
        work = Path(tempfile.mkdtemp(prefix=f"chaco-pull-{job_id}-"))
        handles = []
        try:
            files = {}
            for item in job.get("inputs") or []:
                if not isinstance(item, dict):
                    continue
                field = str(item.get("field") or "").strip()
                if not field:
                    continue
                url = _master_worker_url(f"/{job_id}/inputs/{field}")
                response = _WORKER_HTTP.get(url, headers=_master_headers(), timeout=300)
                if response.status_code != 200:
                    _release_pulled_job(job_id, "input_download_failed")
                    return
                target = work / field
                target.write_bytes(response.content)
                if target.stat().st_size != int(item.get("size") or -1):
                    _release_pulled_job(job_id, "input_size_mismatch")
                    return
                if sha256_file(target) != str(item.get("sha256") or ""):
                    _release_pulled_job(job_id, "input_hash_mismatch")
                    return
                handle = target.open("rb")
                handles.append(handle)
                files[field] = (str(item.get("path") or field), handle, "application/octet-stream")
            local_url = f"http://127.0.0.1:{cfg.port}/v2/jobs"
            response = _WORKER_HTTP.post(
                local_url,
                headers=_worker_auth_headers(),
                data={
                    "manifest": json.dumps(manifest, ensure_ascii=False),
                    "signature": signature,
                    "sync": "0",
                },
                files=files,
                timeout=300,
            )
            if response.status_code >= 400:
                _release_pulled_job(job_id, f"local_accept_failed:{response.status_code}")
                return
            threading.Thread(target=_watch_pulled_job, args=(job_id,), name=f"worker-pull-watch-{job_id}", daemon=True).start()
        except Exception as exc:
            _release_pulled_job(job_id, f"pull_failed:{exc}")
        finally:
            for handle in handles:
                handle.close()
            shutil.rmtree(work, ignore_errors=True)

    def _start_master_pull() -> None:
        nonlocal master_pull_started
        with master_pull_lock:
            if master_pull_started:
                return
            master_pull_started = True

        def _loop() -> None:
            while True:
                try:
                    if running_lock.locked():
                        time.sleep(3)
                        continue
                    url = _master_worker_url("/claim")
                    if not url:
                        time.sleep(10)
                        continue
                    response = _WORKER_HTTP.post(
                        url,
                        headers=_master_headers(),
                        json={"lease_seconds": 120},
                        timeout=30,
                    )
                    body = response.json() if response.content else {}
                    job = body.get("job") if isinstance(body, dict) else None
                    if not isinstance(job, dict):
                        time.sleep(3)
                        continue
                    _run_pulled_job(job)
                except Exception:
                    time.sleep(5)

        threading.Thread(target=_loop, name="worker-master-pull", daemon=True).start()

    def _fetch_master_runtime_profile() -> Dict[str, Any]:
        """Fetch one-use LLM settings for a locally executed native task.

        The secret stays in the Worker process only.  This helper is never
        called by panel snapshots, and its payload is not retained in config
        or exposed through any Worker API response.
        """
        url = _master_panel_url("/runtime-profile")
        if not url:
            return {"success": False, "error": "master_not_configured"}
        try:
            response = _WORKER_HTTP.get(url, headers=_master_headers(), timeout=12)
            body = response.json() if response.content else {}
            if response.status_code >= 400:
                return {"success": False, "error": str(body.get("error") or f"master_http_{response.status_code}")}
            if not isinstance(body, dict) or not isinstance(body.get("profile"), dict):
                return {"success": False, "error": "invalid_master_runtime_profile"}
            return body
        except Exception as exc:
            return {"success": False, "error": str(exc)}

    def _resolve_master_pairing(master_base_url: str, pairing_token: str) -> Dict[str, Any]:
        """Ask the main system to match this persistent Worker identity."""
        base = _normalize_master_base_url(master_base_url)
        token = str(pairing_token or "").strip()
        if not base:
            return {"success": False, "error": "invalid master address"}
        if not token:
            return {"success": False, "error": "pairing token is required"}
        try:
            response = _WORKER_HTTP.post(
                f"{base}/api/agent/children/pairing/resolve",
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                json={"worker_id": cfg.worker_id},
                timeout=12,
            )
            body = response.json() if response.content else {}
        except Exception:
            return {"success": False, "error": "main_unreachable"}
        if not isinstance(body, dict):
            return {"success": False, "error": "invalid_pairing_response"}
        if response.status_code in {401, 403}:
            # Do not disclose whether a device id exists for a supplied token.
            return {"success": False, "error": "pairing_not_authorized"}
        if response.status_code >= 400 or body.get("success") is not True:
            return {"success": False, "error": "pairing_rejected"}
        child_id = str(body.get("child_id") or "").strip()
        if not child_id:
            return {"success": False, "error": "pairing_identity_missing"}
        return {"success": True, "master_base_url": base, "child_id": child_id}

    from datetime import datetime, timezone

    def _now_iso() -> str:
        return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

    _LAST_MASTER_SEEN: Dict[str, str] = {"at": ""}

    @app.before_request
    async def _record_master_contact():
        """Remember when the main system last authenticated against us."""
        if request.headers.get("X-Chaco-Master"):
            _LAST_MASTER_SEEN["at"] = _now_iso()
        return None

    cfg.master_runtime_profile_fetcher = _fetch_master_runtime_profile
    if _master_panel_url():
        _start_master_heartbeat()

    def _unauthorized(message: str = "unauthorized"):
        return jsonify({"success": False, "error": message}), 401

    def _check_auth() -> Optional[Any]:
        token = str(cfg.shared_token or "").strip()
        if not token:
            # Dev convenience: allow empty token only when explicitly enabled.
            if str(__import__("os").getenv("CHACO_WORKER_ALLOW_EMPTY_TOKEN", "")).strip() in {
                "1",
                "true",
                "yes",
            }:
                return None
            return _unauthorized("worker token not configured")
        header = request.headers.get("Authorization") or ""
        if not header.lower().startswith("bearer "):
            return _unauthorized("missing bearer token")
        got = header.split(" ", 1)[1].strip()
        got_b = got.encode("utf-8")
        want_b = token.encode("utf-8")
        if len(got_b) != len(want_b) or not hmac.compare_digest(got_b, want_b):
            return _unauthorized("invalid token")
        return None

    def _reject_too_large():
        length = request.content_length
        if length is None:
            return None
        try:
            size = int(length)
        except Exception:
            return None
        if size > MAX_FILE_BYTES + 1024 * 1024:
            return jsonify({"success": False, "error": "file too large"}), 413
        return None

    def _start_job(record, payload: Dict[str, Any], *, sync: bool, acquire_lock: bool = True):
        """Run one already-persisted record under the existing concurrency gate.

        ``acquire_lock=False`` is for callers that already hold the gate (the
        panel's own "run here" action reserves it before creating the record).
        """
        if acquire_lock and not running_lock.acquire(blocking=False):
            return None

        def _begin():
            with active_lock:
                active_runs["count"] += 1

        def _end():
            with active_lock:
                active_runs["count"] = max(0, active_runs["count"] - 1)
            running_lock.release()

        def _job():
            _begin()
            try:
                execute_run(store=store, config=cfg, run_id=record.run_id, payload=payload)
            finally:
                _end()

        if sync:
            _begin()
            try:
                return execute_run(store=store, config=cfg, run_id=record.run_id, payload=payload)
            finally:
                _end()
        threading.Thread(target=_job, name=f"worker-{record.run_id}", daemon=True).start()
        return {"success": True, "accepted": True, "run": record.to_dict()}

    async def _read_upload(upload) -> bytes:
        """Quart provides an async reader; its test FileStorage is sync."""
        value = upload.read()
        return await value if isawaitable(value) else value

    @app.get("/health")
    async def health():
        return jsonify({"ok": True, "protocol": WORKER_PROTOCOL, "version": WORKER_VERSION})

    @app.get("/v1/node-info")
    async def node_info():
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        clis = detect_local_clis()
        # Tell the main system which CLIs can drive an interactive terminal;
        # DeepSeek Harness has no TUI and only supports one-shot runs.
        launchable = {
            item["id"]: bool(item.get("launchable"))
            for item in local_cli.describe_executors(
                default_cli=panel_store.default_cli(cfg.data_root)
            )
        }
        clis = [{**item, "terminal": launchable.get(item["id"], True)} for item in clis]
        workspace = summarize_workspace(cfg.data_root)
        return jsonify(
            {
                "success": True,
                "protocol": WORKER_PROTOCOL,
                "version": WORKER_VERSION,
                "role": "helper",
                "kind": "worker",
                "worker_id": cfg.worker_id,
                "display_name": cfg.display_name,
                "caps": {
                    "local_cli": True,
                    "executors": [item["id"] for item in local_cli.describe_executors(
                        default_cli=panel_store.default_cli(cfg.data_root)
                    ) if item.get("executable")],
                    "allow_master_cli": _master_cli_enabled(cfg),
                    "shell": False,
                    "cli": summarize_cli_ids(clis),
                    "cli_details": clis,
                    "cli_execution_enabled": _master_cli_enabled(cfg),
                    "coding_cli_tools": True,
                    "artifacts_download": True,
                    "workspace": True,
                    "workspace_zones": ["temp", "storage"],
                    "workspace_summary": workspace,
                    "panel_upload_to_master": True,
                    "remote_tui": True,
                    "warehouse": False,
                    "long_term_memory": False,
                    "run_memory": True,
                    "max_concurrent_runs": cfg.max_concurrent_runs,
                    "active_runs": int(active_runs["count"]),
                    "max_file_bytes": MAX_FILE_BYTES,
                    "job_file_protocol": "worker-file/v2",
                    "job_sandbox": True,
                    "computer_readonly": True,
                    "privileged_tools_require_v2": True,
                    "master_panel_configured": bool(_master_panel_url()),
                    "master_link": _link_status(),
                },
            }
        )

    @app.post("/v1/panel/config")
    async def configure_panel():
        """Configure the optional master bridge for this running Worker.

        The desktop shell keeps these pairing values locally and only sends
        them to its loopback Worker after the user connects.  They are never
        exposed by node-info or panel snapshots.
        """
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        payload = await request.get_json(silent=True) or {}
        if not isinstance(payload, dict):
            return jsonify({"success": False, "error": "payload must be object"}), 400
        base_url = str(payload.get("master_base_url") or "").strip().rstrip("/")
        child_id = str(payload.get("master_child_id") or "").strip()
        token = str(payload.get("master_token") or "").strip()
        if base_url:
            parsed = urlparse(base_url)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                return jsonify({"success": False, "error": "invalid master_base_url"}), 400
        if (base_url and not child_id) or (child_id and not base_url):
            return jsonify({"success": False, "error": "master_base_url and master_child_id must be set together"}), 400
        cfg.master_base_url = base_url
        cfg.master_child_id = child_id
        cfg.master_token = token
        if _master_panel_url():
            _start_master_heartbeat()
            master = await asyncio.to_thread(_fetch_master_panel, force=True)
        else:
            master = {"success": False, "error": "master_not_configured"}
        return jsonify(
            {
                "success": True,
                "master_configured": bool(_master_panel_url()),
                "master": master,
                "link": _link_status(),
            }
        )

    @app.post("/v1/panel/auto-pair")
    async def auto_pair_panel():
        """Pair from just main Tailscale address + a shared pairing token."""
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        payload = await request.get_json(silent=True) or {}
        if not isinstance(payload, dict):
            return jsonify({"success": False, "error": "payload must be object"}), 400
        result = await asyncio.to_thread(
            _resolve_master_pairing,
            str(payload.get("master_base_url") or ""),
            str(payload.get("pairing_token") or ""),
        )
        if not result.get("success"):
            return jsonify(result), 400
        cfg.master_base_url = str(result["master_base_url"])
        cfg.master_child_id = str(result["child_id"])
        cfg.master_token = str(payload.get("pairing_token") or "").strip()
        _start_master_heartbeat()
        master = await asyncio.to_thread(_fetch_master_panel, force=True)
        return jsonify(
            {
                "success": True,
                "master_configured": True,
                "worker_id": cfg.worker_id,
                "master": master,
                "link": _link_status(),
            }
        )

    @app.get("/v1/panel/snapshot")
    async def panel_snapshot():
        """Small local control-plane snapshot for the Worker floating panel."""
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        master = await asyncio.to_thread(_fetch_master_panel)
        default_cli = panel_store.default_cli(cfg.data_root)
        executors = local_cli.describe_executors(default_cli=default_cli)
        return jsonify(
            {
                "success": True,
                "worker": {
                    "worker_id": cfg.worker_id,
                    "display_name": cfg.display_name,
                    "workspace": summarize_workspace(cfg.data_root),
                    "jobs": store.list_runs(limit=12),
                    "agents": executors,
                    "default_cli": next(
                        (item["id"] for item in executors if item.get("default")), ""
                    ),
                    "allow_master_cli": _master_cli_enabled(cfg),
                },
                "master": master,
                "link": _link_status(),
            }
        )

    @app.post("/v1/panel/master/roles/<role_id>/messages")
    async def panel_send_master_role_message(role_id: str):
        """Forward one panel message to a role on the paired master system."""
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        payload = await request.get_json(silent=True) or {}
        if not isinstance(payload, dict):
            return jsonify({"success": False, "error": "payload must be object"}), 400
        message = str(payload.get("message") or "").strip()
        if not message:
            return jsonify({"success": False, "error": "message_required"}), 400
        url = _master_panel_url(f"/roles/{role_id}/messages")
        if not url:
            return jsonify({"success": False, "error": "master_not_configured"}), 400
        try:
            response = await asyncio.to_thread(
                requests.post,
                url,
                headers=_master_headers(),
                json={"message": message},
                timeout=25,
            )
            body = response.json() if response.content else {}
            if response.status_code >= 400 or not isinstance(body, dict) or body.get("success") is not True:
                error = str((body or {}).get("error") or f"master_http_{response.status_code}")
                return jsonify({"success": False, "error": error}), 400
            return jsonify(
                {
                    "success": True,
                    "run": body.get("run") or {},
                }
            )
        except Exception as exc:
            return jsonify({"success": False, "error": str(exc)}), 502

    @app.get("/v1/panel/executors/diagnose")
    async def panel_executor_diagnose():
        """Explain why the panel does or does not see local CLIs."""
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        from chaco_worker import cli_detect

        detected = cli_detect.detect_local_clis()
        return jsonify({
            "success": True,
            "python": sys.executable,
            "platform": sys.platform,
            "env": {
                key: (str(os.environ.get(key) or "")[:200])
                for key in ("APPDATA", "LOCALAPPDATA", "USERPROFILE", "PATH", "PATHEXT", "NVM_HOME")
            },
            "extra_dirs": [str(item) for item in cli_detect._extra_binary_dirs()],
            "candidates": {
                "codex": cli_detect._which("codex"),
                "claude": cli_detect._which("claude"),
                "opencode": cli_detect._which("opencode"),
                "dsh": cli_detect._which("dsh") or cli_detect._deepseek_harness_desktop_cli(),
            },
            "detected": detected,
        })

    @app.post("/v1/panel/executors/default")
    async def panel_set_default_executor():
        """Remember which local CLI runs a master job that names no executor."""
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        payload = await request.get_json(silent=True) or {}
        if not isinstance(payload, dict):
            return jsonify({"success": False, "error": "payload must be object"}), 400
        cli_id = local_cli.canonical(payload.get("cli_id"))
        if not local_cli.is_executor_available(cli_id):
            return jsonify({"success": False, "error": f"{cli_id or 'cli'} 不是本机可用的执行器"}), 400
        panel_store.save_default_cli(cfg.data_root, cli_id)
        return jsonify(
            {
                "success": True,
                "default_cli": cli_id,
                "agents": local_cli.describe_executors(default_cli=cli_id),
            }
        )

    @app.post("/v1/panel/executors/master-cli")
    async def panel_set_master_cli():
        """Owner consent switch for master-issued CLI work on this device."""
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        payload = await request.get_json(silent=True) or {}
        if not isinstance(payload, dict) or not isinstance(payload.get("enabled"), bool):
            return jsonify({"success": False, "error": "enabled must be a boolean"}), 400
        panel_store.save_panel_config(cfg.data_root, {"allow_master_cli": bool(payload["enabled"])})
        return jsonify({"success": True, "allow_master_cli": _master_cli_enabled(cfg)})

    @app.post("/v1/panel/executors/terminal")
    async def panel_open_executor_terminal():
        """Open an interactive terminal for one discovered local CLI.

        The Worker resolves the absolute binary itself so the panel never
        supplies a command line.
        """
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        payload = await request.get_json(silent=True) or {}
        if not isinstance(payload, dict):
            return jsonify({"success": False, "error": "payload must be object"}), 400
        cli_id = local_cli.canonical(payload.get("cli_id"))
        opened, detail = local_cli.open_terminal(cli_id)
        if not opened:
            return jsonify({"success": False, "error": detail}), 400
        return jsonify({"success": True, "cli_id": cli_id, "binary": detail})

    @app.post("/v1/panel/terminal/session")
    async def panel_open_terminal_session():
        """Open a streamed PTY for one discovered CLI (master-driven TUI)."""
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        payload = await request.get_json(silent=True) or {}
        if not isinstance(payload, dict):
            return jsonify({"success": False, "error": "payload must be object"}), 400
        result = terminal_manager.open(
            cli_id=str(payload.get("cli_id") or ""),
            cwd=str(cfg.workspace_dir),
            rows=int(payload.get("rows") or 30),
            cols=int(payload.get("cols") or 100),
        )
        return jsonify(result), (200 if result.get("success") else 400)

    @app.get("/v1/panel/endpoint")
    async def panel_endpoint():
        """How the main system should reach this Worker, plus last contact."""
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        import socket as _socket

        urls = []
        try:
            hostname = _socket.gethostname()
            for info in _socket.getaddrinfo(hostname, None, _socket.AF_INET):
                addr = str(info[4][0])
                if addr.startswith(("127.", "169.254.")) or addr in urls:
                    continue
                urls.append(addr)
        except OSError:
            pass
        try:
            for info in _socket.getaddrinfo(None, 0, _socket.AF_INET):
                addr = str(info[4][0])
                if addr.startswith(("127.", "169.254.")) or addr in urls:
                    continue
                urls.append(addr)
        except OSError:
            pass
        port = int(getattr(cfg, "port", 7100) or 7100)
        return jsonify(
            {
                "success": True,
                "worker_id": cfg.worker_id,
                "host": str(getattr(cfg, "host", "") or ""),
                "port": port,
                "addresses": [f"{addr}:{port}" for addr in urls[:6]],
                "last_master_seen_at": _LAST_MASTER_SEEN.get("at", ""),
            }
        )

    @app.get("/v1/panel/credentials")
    async def panel_credentials():
        """Connection credentials for the pairing flow (masked by default)."""
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        token = str(cfg.shared_token or "")
        masked = (token[:4] + "•" * max(0, min(len(token) - 8, 20)) + token[-4:]) if len(token) > 12 else ("•" * len(token))
        return jsonify({
            "success": True,
            "master_url": str(getattr(cfg, "master_base_url", "") or ""),
            "token_set": bool(token),
            "token_masked": masked,
        })

    @app.post("/v1/panel/credentials/reveal")
    async def panel_credentials_reveal():
        """Explicit reveal: only reachable from the local owner panel."""
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        return jsonify({"success": True, "token": str(cfg.shared_token or "")})

    @app.get("/v1/panel/terminal/history")
    async def panel_terminal_history():
        """Session folders under the Worker workspace, newest first."""
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        return jsonify({"success": True, "sessions": terminal_manager.list_history(str(cfg.workspace_dir))})

    @app.get("/v1/panel/terminal/<terminal_id>/files")
    async def panel_terminal_files(terminal_id: str):
        """List files pushed into this session's working folder."""
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        session = terminal_manager.resolve(terminal_id, str(cfg.workspace_dir))
        if session is None:
            return jsonify({"success": False, "error": "终端会话不存在"}), 404
        root = Path(session.folder)
        items = []
        if root.is_dir():
            for path in sorted(root.rglob("*")):
                if not path.is_file():
                    continue
                if path.name in {"AGENTS.md", "CLAUDE.md"} or ".chaco" in path.parts:
                    continue
                try:
                    stat = path.stat()
                except OSError:
                    continue
                items.append({
                    "path": str(path.relative_to(root)).replace("\\", "/"),
                    "size": stat.st_size,
                    "mtime": stat.st_mtime,
                })
        return jsonify({"success": True, "folder": session.folder, "files": items})

    @app.get("/v1/panel/terminal/<terminal_id>/files/download")
    async def panel_terminal_download(terminal_id: str):
        """Send one file from the session folder back to the master."""
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        session = terminal_manager.resolve(terminal_id, str(cfg.workspace_dir))
        if session is None:
            return jsonify({"success": False, "error": "终端会话不存在"}), 404
        rel = str(request.args.get("path") or "").strip().lstrip("/\\")
        if not rel:
            return jsonify({"success": False, "error": "path is required"}), 400
        root = Path(session.folder).resolve()
        target = (root / rel).resolve()
        try:
            target.relative_to(root)
        except ValueError:
            return jsonify({"success": False, "error": "invalid path"}), 400
        if not target.is_file():
            return jsonify({"success": False, "error": "file not found"}), 404
        return await send_file(str(target), as_attachment=True, attachment_filename=target.name)

    @app.post("/v1/panel/terminal/<terminal_id>/files")
    async def panel_terminal_push_file(terminal_id: str):
        """Push one file into the session folder the CLI is running in."""
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        session = terminal_manager.resolve(terminal_id, str(cfg.workspace_dir))
        if session is None:
            return jsonify({"success": False, "error": "终端会话不存在"}), 404
        form = await request.form
        upload = (await request.files).get("file")
        if upload is None:
            return jsonify({"success": False, "error": "file is required"}), 400
        subdir = str(form.get("subdir") or "").strip().strip("/\\")
        name = str(upload.filename or "upload.bin").strip() or "upload.bin"
        name = Path(name).name
        root = Path(session.folder).resolve()
        target_dir = (root / subdir).resolve() if subdir else root
        try:
            target_dir.relative_to(root)
        except ValueError:
            return jsonify({"success": False, "error": "invalid subdir"}), 400
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / name
        if target.exists():
            return jsonify({"success": False, "error": f"{name} 已存在"}), 409
        try:
            await upload.save(str(target))
        except Exception as exc:
            return jsonify({"success": False, "error": str(exc)}), 500
        return jsonify({
            "success": True,
            "folder": session.folder,
            "path": str(target.relative_to(root)).replace("\\", "/"),
            "size": target.stat().st_size,
        })

    # ------------------------------------------------ workspace file manager

    def _workspace_root() -> Path:
        root = Path(str(cfg.workspace_dir)).expanduser().resolve()
        root.mkdir(parents=True, exist_ok=True)
        return root

    def _workspace_target(raw: str) -> Optional[Path]:
        """Resolve one path inside the workspace, refusing escapes."""
        rel = str(raw or "").strip().replace("\\", "/").strip("/")
        root = _workspace_root()
        target = (root / rel).resolve() if rel else root
        try:
            target.relative_to(root)
        except ValueError:
            return None
        return target

    def _workspace_entry(root: Path, path: Path) -> Dict[str, Any]:
        rel = str(path.relative_to(root)).replace("\\", "/")
        is_dir = path.is_dir()
        try:
            stat = path.stat()
            size = 0 if is_dir else stat.st_size
            mtime = stat.st_mtime
        except OSError:
            size, mtime = 0, 0
        return {"name": path.name, "path": rel, "is_dir": is_dir, "size": size, "mtime": mtime}

    @app.get("/v1/panel/workspace/files")
    async def panel_workspace_files():
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        target = _workspace_target(str(request.args.get("path") or ""))
        if target is None:
            return jsonify({"success": False, "error": "invalid path"}), 400
        if not target.is_dir():
            return jsonify({"success": False, "error": "not a directory"}), 404
        root = _workspace_root()
        internal = str(request.args.get("internal") or "").strip().lower() in {"1", "true", "yes"}
        hidden = {".chaco"}
        if not internal:
            hidden.add("inbox")
            if target == root:
                hidden |= {"storage", "temp", "AGENTS.md", "CLAUDE.md"}
            if target == root / "sessions":
                hidden |= {"AGENTS.md", "CLAUDE.md"}
        items: List[Dict[str, Any]] = []
        try:
            for child in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
                if child.name in hidden:
                    continue
                items.append(_workspace_entry(root, child))
        except OSError as exc:
            return jsonify({"success": False, "error": str(exc)}), 500
        rel = "" if target == root else str(target.relative_to(root)).replace("\\", "/")
        parent = ""
        if rel:
            parent = str(Path(rel).parent).replace("\\", "/")
            if parent == ".":
                parent = ""
        return jsonify({
            "success": True,
            "root": str(root),
            "path": rel,
            "parent": parent,
            "entries": items,
        })

    @app.get("/v1/panel/workspace/files/download")
    async def panel_workspace_download():
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        target = _workspace_target(str(request.args.get("path") or ""))
        if target is None:
            return jsonify({"success": False, "error": "invalid path"}), 400
        if not target.is_file():
            return jsonify({"success": False, "error": "file not found"}), 404
        return await send_file(str(target), as_attachment=True, attachment_filename=target.name)

    @app.post("/v1/panel/workspace/files")
    async def panel_workspace_upload():
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        form = await request.form
        upload = (await request.files).get("file")
        if upload is None:
            return jsonify({"success": False, "error": "file is required"}), 400
        target_dir = _workspace_target(str(form.get("path") or ""))
        if target_dir is None:
            return jsonify({"success": False, "error": "invalid path"}), 400
        if not target_dir.is_dir():
            return jsonify({"success": False, "error": "not a directory"}), 404
        conflict = str(form.get("conflict") or "error").strip().lower()
        if conflict not in {"error", "overwrite", "rename"}:
            conflict = "error"
        name = Path(str(upload.filename or "upload.bin")).name or "upload.bin"
        target = target_dir / name
        if target.exists():
            if conflict == "overwrite" and target.is_file():
                pass
            elif conflict == "rename":
                stem = Path(name).stem or "file"
                suffix = Path(name).suffix
                index = 1
                while target.exists():
                    target = target_dir / f"{stem} ({index}){suffix}"
                    index += 1
            else:
                return jsonify({
                    "success": False,
                    "error": f"{name} 已存在",
                    "code": "exists",
                    "name": name,
                }), 409
        try:
            await upload.save(str(target))
        except Exception as exc:
            return jsonify({"success": False, "error": str(exc)}), 500
        return jsonify({
            "success": True,
            "name": target.name,
            "path": str(target.relative_to(_workspace_root())).replace("\\", "/"),
        })

    @app.post("/v1/panel/workspace/files/mkdir")
    async def panel_workspace_mkdir():
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        payload = await request.get_json(silent=True) or {}
        raw = str((payload or {}).get("path") or "").strip()
        if not raw.strip("/\\"):
            return jsonify({"success": False, "error": "folder name is required"}), 400
        target = _workspace_target(raw)
        if target is None:
            return jsonify({"success": False, "error": "invalid path"}), 400
        if target.exists():
            if target.is_dir():
                return jsonify({"success": True, "path": str(target.relative_to(_workspace_root())).replace("\\", "/")})
            return jsonify({"success": False, "error": "同名文件已存在"}), 409
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return jsonify({"success": False, "error": str(exc)}), 500
        return jsonify({"success": True, "path": str(target.relative_to(_workspace_root())).replace("\\", "/")})

    @app.post("/v1/panel/workspace/files/move")
    async def panel_workspace_move():
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        payload = await request.get_json(silent=True) or {}
        raw_from = str((payload or {}).get("from") or "").strip()
        raw_to = str((payload or {}).get("to") or "").strip()
        overwrite = bool((payload or {}).get("overwrite"))
        if not raw_from.strip("/\\") or not raw_to.strip("/\\"):
            return jsonify({"success": False, "error": "from and to are required"}), 400
        source = _workspace_target(raw_from)
        target = _workspace_target(raw_to)
        if source is None or target is None:
            return jsonify({"success": False, "error": "invalid path"}), 400
        root = _workspace_root()
        if source == root or target == root:
            return jsonify({"success": False, "error": "cannot move the workspace root"}), 400
        if not source.exists():
            return jsonify({"success": False, "error": "source not found"}), 404
        if source.is_dir():
            try:
                target.relative_to(source)
                return jsonify({"success": False, "error": "cannot move a folder into itself"}), 400
            except ValueError:
                pass
        if target == source:
            return jsonify({"success": True, "path": str(target.relative_to(root)).replace("\\", "/")})
        if not target.parent.is_dir():
            return jsonify({"success": False, "error": "destination folder does not exist"}), 404
        if target.exists() and not (overwrite and target.is_file()):
            return jsonify({"success": False, "error": f"{target.name} 已存在"}), 409
        try:
            if target.exists():
                target.unlink()
            shutil.move(str(source), str(target))
        except OSError as exc:
            return jsonify({"success": False, "error": str(exc)}), 500
        return jsonify({
            "success": True,
            "from": str(source.relative_to(root)).replace("\\", "/"),
            "to": str(target.relative_to(root)).replace("\\", "/"),
        })

    @app.post("/v1/panel/workspace/files/delete")
    async def panel_workspace_delete():
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        payload = await request.get_json(silent=True) or {}
        raw = str((payload or {}).get("path") or "")
        if not raw.strip("/\\"):
            return jsonify({"success": False, "error": "refuse to delete the workspace root"}), 400
        target = _workspace_target(raw)
        if target is None:
            return jsonify({"success": False, "error": "invalid path"}), 400
        try:
            if target.is_dir():
                shutil.rmtree(target)
            elif target.exists():
                target.unlink()
            else:
                return jsonify({"success": False, "error": "not found"}), 404
        except OSError as exc:
            return jsonify({"success": False, "error": str(exc)}), 500
        return jsonify({"success": True})

    @app.websocket("/v1/panel/terminal/<terminal_id>/ws")
    async def panel_terminal_ws(terminal_id: str):
        """Stream one PTY session; the ticket comes from the open route."""
        session = None
        try:
            session = terminal_manager.attach(terminal_id, str(websocket.args.get("ticket") or ""))
        except (LookupError, PermissionError, RuntimeError) as exc:
            return
        try:
            while not session.queue.empty():
                try:
                    session.queue.get_nowait()
                except asyncio.QueueEmpty:
                    break
            await websocket.send(json.dumps({"type": "ready"}, ensure_ascii=False))
            if session.backlog:
                await websocket.send(json.dumps({"type": "output", "data": session.backlog}, ensure_ascii=False))

            async def send_output():
                while True:
                    payload = await session.queue.get()
                    await websocket.send(json.dumps(payload, ensure_ascii=False))
                    if payload.get("type") == "exit":
                        return

            async def receive_input():
                while True:
                    raw = await websocket.receive()
                    try:
                        payload = json.loads(str(raw or ""))
                    except Exception:
                        payload = {"type": "input", "data": str(raw or "")}
                    kind = str(payload.get("type") or "input")
                    if kind == "input":
                        terminal_manager.write(session, str(payload.get("data") or ""))
                    elif kind == "resize":
                        terminal_manager.resize(
                            session,
                            int(payload.get("rows") or 30),
                            int(payload.get("cols") or 100),
                        )
                    elif kind == "close":
                        terminal_manager.close(terminal_id)
                        return

            sender = asyncio.create_task(send_output())
            receiver = asyncio.create_task(receive_input())
            done, pending = await asyncio.wait({sender, receiver}, return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
        finally:
            if session is not None:
                terminal_manager.detach(session)

    @app.post("/v1/panel/agents/run")
    async def panel_run_local_agent():
        """Start one task on this device with a chosen local CLI.

        This is an owner action on the local loopback Worker, so it needs no
        master signature.  It still runs as a normal run record: the panel sees
        the same status, artifacts and output text as a signed job.
        """
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        payload = await request.get_json(silent=True) or {}
        if not isinstance(payload, dict):
            return jsonify({"success": False, "error": "payload must be object"}), 400
        goal = str(payload.get("goal") or payload.get("task") or "").strip()
        if not goal:
            return jsonify({"success": False, "error": "goal is required"}), 400
        cli_id = local_cli.canonical(payload.get("cli_id"))
        if not local_cli.is_executor_available(cli_id):
            return jsonify({"success": False, "error": f"{cli_id or 'cli'} 不是本机可用的执行器"}), 400
        if not running_lock.acquire(blocking=False):
            return jsonify({"success": False, "error": "worker_busy", "active_runs": active_runs["count"]}), 429
        record = store.create_run(
            goal=goal,
            meta={"origin": "local_panel", "cli_id": cli_id},
        )
        try:
            # Hand the already-created record to the shared job runner.
            started = _start_job(
                record,
                {
                    "goal": goal,
                    "cli_id": cli_id,
                    "context": {
                        "source": "panel",
                        **(
                            {"scratch_seed": str(payload.get("scratch_seed") or "")}
                            if str(payload.get("scratch_seed") or "").strip()
                            else {}
                        ),
                    },
                    "task_input": {"goal": goal},
                    "tools_policy": {},
                    "dry_run": bool(payload.get("dry_run", False)),
                },
                sync=False,
                acquire_lock=False,
            )
            if started is None:
                store.update(record.run_id, status="failed", error="worker_busy")
                return jsonify({"success": False, "error": "worker_busy"}), 429
        except Exception:
            running_lock.release()
            store.update(record.run_id, status="failed", error="worker_busy")
            raise
        return jsonify({"success": True, "accepted": True, "run": record.to_dict()})

    async def _proxy_panel_capture(suffix: str):
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        too_large = _reject_too_large()
        if too_large is not None:
            return too_large
        files = await request.files
        upload = files.get("image")
        if upload is None:
            return jsonify({"success": False, "error": "image is required"}), 400
        form = await request.form
        prompt = str(form.get("prompt") or "")
        target_language = str(form.get("target_language") or "简体中文")
        content = await _read_upload(upload)
        profile_response = await asyncio.to_thread(_fetch_master_runtime_profile)
        profile = profile_response.get("profile") if isinstance(profile_response, dict) else None

        if suffix == "/capture/ask":
            try:
                answer = await asyncio.to_thread(
                    ask_image,
                    content,
                    prompt,
                    profile=profile if isinstance(profile, dict) else None,
                )
                return jsonify({"success": True, "answer": answer, "processor": "worker-vision"})
            except PanelMediaError as exc:
                return jsonify({"success": False, "error": str(exc)}), 400

        # Translation prefers the main-system OCR whenever the paired route is
        # reachable.  If it is unavailable, the Worker performs lightweight
        # RapidOCR locally and sends only extracted text to its text model.
        url = _master_panel_url(suffix)
        if url:
            def _post_master_ocr():
                return _WORKER_HTTP.post(
                    url,
                    headers=_master_headers(),
                    data={"target_language": target_language},
                    files={"image": (str(upload.filename or "capture.png"), content, "image/png")},
                    timeout=(15, 180),
                )

            try:
                response = await asyncio.to_thread(_post_master_ocr)
                body = response.json() if response.content else {}
                if response.status_code < 400 and isinstance(body, dict) and body.get("success") is True:
                    return jsonify(body)
            except Exception:
                # The local fallback below is intentionally available offline.
                pass

        try:
            source, engine = await asyncio.to_thread(local_ocr, content)
            translation = await asyncio.to_thread(
                translate_text,
                source,
                target_language,
                profile=profile if isinstance(profile, dict) else None,
            )
            return jsonify({"success": True, "source": source, "translation": translation, "ocr_engine": engine, "processor": "worker-local"})
        except PanelMediaError as exc:
            return jsonify({"success": False, "error": str(exc)}), 400

    @app.post("/v1/panel/capture/ask")
    async def panel_capture_ask():
        return await _proxy_panel_capture("/capture/ask")

    @app.post("/v1/panel/capture/translate")
    async def panel_capture_translate():
        return await _proxy_panel_capture("/capture/translate")

    @app.get("/v1/panel/files")
    async def panel_master_files():
        """Read-only master warehouse browser for this paired Worker."""
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        url = _master_panel_url("/files")
        if not url:
            return jsonify({"success": False, "error": "master_not_configured"}), 400
        path = str(request.args.get("path") or "").strip()
        try:
            response = await asyncio.to_thread(
                requests.get, url, headers=_master_headers(), params={"path": path}, timeout=20
            )
            body = response.json() if response.content else {}
            return jsonify(body), response.status_code
        except Exception as exc:
            return jsonify({"success": False, "error": str(exc)}), 502

    @app.post("/v1/panel/upload")
    async def panel_upload_to_master():
        """Stream one owner-selected local file into the master's review queue."""
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        url = _master_panel_url("/upload")
        if not url:
            return jsonify({"success": False, "error": "master_not_configured"}), 400
        upload = (await request.files).get("file")
        if upload is None:
            return jsonify({"success": False, "error": "file is required"}), 400
        filename = Path(str(upload.filename or "upload.bin")).name or "upload.bin"

        def _post():
            return _WORKER_HTTP.post(
                url,
                headers=_master_headers(),
                files={"file": (filename, upload.stream, "application/octet-stream")},
                timeout=(15, 60 * 60),
            )

        try:
            response = await asyncio.to_thread(_post)
            body = response.json() if response.content else {}
        except Exception as exc:
            _mark_master_link(ok=False, error=str(exc))
            return jsonify({"success": False, "error": str(exc)}), 502
        if response.status_code >= 400:
            error = str((body or {}).get("error") or f"master_http_{response.status_code}")
            _mark_master_link(ok=False, error=error)
            return jsonify(body if isinstance(body, dict) else {"success": False, "error": error}), response.status_code
        _mark_master_link(ok=True)
        return jsonify(body if isinstance(body, dict) else {"success": False, "error": "invalid_master_response"})

    @app.post("/v1/panel/exchange/copy")
    async def panel_copy_to_exchange():
        """Copy one master file into temp/exchange after password confirmation."""
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        payload = await request.get_json(silent=True) or {}
        url = _master_panel_url("/exchange/copy")
        if not url:
            return jsonify({"success": False, "error": "master_not_configured"}), 400
        try:
            response = await asyncio.to_thread(
                requests.post,
                url,
                headers=_master_headers(),
                json={"path": str(payload.get("path") or ""), "password": str(payload.get("password") or "")},
                timeout=30,
            )
            body = response.json() if response.content else {}
            return jsonify(body), response.status_code
        except Exception as exc:
            return jsonify({"success": False, "error": str(exc)}), 502

    @app.post("/v1/panel/exchange/download")
    async def panel_download_exchange_file():
        """Download one exchange file into the Worker storage zone."""
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        url = _master_panel_url("/exchange/download")
        if not url:
            return jsonify({"success": False, "error": "master_not_configured"}), 400
        payload = await request.get_json(silent=True) or {}
        path = str(payload.get("path") or "").strip()
        password = str(payload.get("password") or "")
        if not path or not password:
            return jsonify({"success": False, "error": "path and password are required"}), 400

        def _download():
            response = _WORKER_HTTP.post(
                url,
                headers=_master_headers(),
                json={"path": path, "password": password},
                stream=True,
                timeout=(15, 60 * 60),
            )
            try:
                if response.status_code >= 400:
                    body = response.json() if response.content else {}
                    error = str((body or {}).get("error") or f"master_http_{response.status_code}")
                    return None, error, response.status_code
                response.raw.decode_content = True
                saved = write_workspace_file_stream(
                    cfg.data_root,
                    "storage",
                    f"exchange/{Path(path).name or 'exchange-file'}",
                    response.raw,
                    overwrite=False,
                )
                return saved, "", 200
            finally:
                response.close()

        try:
            saved, error, status = await asyncio.to_thread(_download)
            if saved is None:
                return jsonify({"success": False, "error": error}), status
            target = zone_dir(cfg.data_root, "storage") / str(saved.get("path") or "")
            return jsonify({
                "success": True,
                "path": str(target),
                "name": saved.get("name"),
                "size": saved.get("size"),
            })
        except Exception as exc:
            return jsonify({"success": False, "error": str(exc)}), 502

    @app.post("/v1/panel/pull")
    async def panel_pull_from_master():
        """Ask the master to deliver an approved source into this Worker zone."""
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        url = _master_panel_url("/pull")
        if not url:
            return jsonify({"success": False, "error": "master_not_configured"}), 400
        payload = await request.get_json(silent=True) or {}
        if not isinstance(payload, dict) or not str(payload.get("source_id") or "").strip():
            return jsonify({"success": False, "error": "source_id is required"}), 400

        def _post():
            return _WORKER_HTTP.post(url, headers=_master_headers(), json={
                "source_id": str(payload.get("source_id") or "").strip(),
                "zone": str(payload.get("zone") or "temp").strip(),
                # Ephemeral confirmation only; never persist the main-system password.
                "password": str(payload.get("password") or ""),
            }, timeout=120)

        try:
            response = await asyncio.to_thread(_post)
            body = response.json() if response.content else {}
        except Exception as exc:
            return jsonify({"success": False, "error": str(exc)}), 502
        status = response.status_code if response.status_code >= 400 else 200
        return jsonify(body if isinstance(body, dict) else {"success": False, "error": "invalid_master_response"}), status

    @app.post("/v2/jobs")
    async def create_job_v2():
        """Accept a signed master-owned job and its file package.

        The public v1 routes remain during migration.  New desktop/master code
        must use this endpoint so each run has isolated input/work/output dirs.
        """
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        too_large = _reject_too_large()
        if too_large is not None:
            return too_large
        # A job with no input files is submitted as a plain form: a zero-file
        # `files=` mapping makes requests urlencode it instead of using
        # multipart.  Both encodings are accepted; the manifest signature and
        # the per-input file/hash checks below remain the actual contract.
        form = await request.form
        files = await request.files
        try:
            raw_manifest = str(form.get("manifest") or "")
            manifest = validate_job_manifest(json.loads(raw_manifest))
            signature = str(form.get("signature") or "")
            if not verify_manifest_signature(manifest, signature, cfg.shared_token):
                return jsonify({"success": False, "error": "invalid_manifest_signature"}), 403
            expected = {item["field"]: item for item in manifest["inputs"]}
            supplied_fields = set(files.keys())
            if supplied_fields != set(expected):
                return jsonify({"success": False, "error": "input files do not match manifest"}), 400
            record = store.create_run(
                goal=manifest["task"]["goal"],
                run_id=manifest["job_id"],
                meta={"job_manifest": manifest, "manifest_signature": signature, "transport": "worker-file/v2"},
            )
            input_root = Path(str(record.meta["run_root"])) / "input"
            for field, expected_file in expected.items():
                upload = files.get(field)
                if upload is None:
                    raise ValueError(f"missing input {field}")
                data = await _read_upload(upload)
                if len(data) != expected_file["size"]:
                    raise ValueError(f"input size mismatch: {expected_file['path']}")
                dest = (input_root / normalize_relative_path(expected_file["path"])).resolve()
                try:
                    dest.relative_to(input_root.resolve())
                except ValueError as exc:
                    raise ValueError("input path outside job") from exc
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)
                if sha256_file(dest) != expected_file["sha256"]:
                    raise ValueError(f"input hash mismatch: {expected_file['path']}")
            payload = {
                "goal": manifest["task"]["goal"],
                "context": manifest["task"].get("context") or {},
                "tools_policy": {
                    "allow_shell": manifest["permissions"]["allow_shell"],
                    "allow_cli": manifest["permissions"]["allow_cli"],
                },
                "job_manifest": manifest,
                "dry_run": str(form.get("dry_run") or "").strip().lower() in {"1", "true", "yes"},
            }
            sync = str(form.get("sync") or "").strip().lower() in {"1", "true", "yes"}
            started = _start_job(record, payload, sync=sync)
            if started is None:
                store.update(record.run_id, status="failed", error="worker_busy")
                return jsonify({"success": False, "error": "worker_busy"}), 429
            if sync:
                status = 200 if started.get("success") else 500
                return jsonify({"success": bool(started.get("success")), "run": started.get("run"), "error": started.get("error")}), status
            return jsonify({"success": True, "accepted": True, "job": record.to_dict()}), 202
        except (ValueError, FileExistsError, json.JSONDecodeError) as exc:
            return jsonify({"success": False, "error": str(exc)}), 400

    @app.get("/v2/jobs/<job_id>")
    async def get_job_v2(job_id: str):
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        record = store.get(job_id)
        if not record or not isinstance(record.meta.get("job_manifest"), dict):
            return jsonify({"success": False, "error": "job_not_found"}), 404
        result = None
        signature = ""
        if record.status in {"succeeded", "failed", "cancelled"}:
            result = build_result_manifest(
                job_id=job_id,
                artifacts=record.artifacts,
                status=record.status,
                result_text=record.result_text,
                error=record.error,
            )
            signature = sign_manifest(result, cfg.shared_token)
        return jsonify({"success": True, "job": record.to_dict(), "result_manifest": result, "result_signature": signature})

    @app.get("/v2/jobs/<job_id>/outputs/<path:rel_path>")
    async def download_job_output_v2(job_id: str, rel_path: str):
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        record = store.get(job_id)
        if not record or not isinstance(record.meta.get("job_manifest"), dict):
            return jsonify({"success": False, "error": "job_not_found"}), 404
        root = Path(str(record.meta.get("run_root") or "")).expanduser().resolve()
        out_dir = (root / "out").resolve()
        try:
            target = (out_dir / normalize_relative_path(unquote(rel_path))).resolve()
            target.relative_to(out_dir)
        except ValueError:
            return jsonify({"success": False, "error": "illegal path"}), 403
        if not target.is_file():
            return jsonify({"success": False, "error": "output_not_found"}), 404
        mime, _ = mimetypes.guess_type(str(target))
        return await send_file(str(target), mimetype=mime or "application/octet-stream", as_attachment=True, attachment_filename=target.name)

    @app.get("/v1/workspace")
    async def workspace_info():
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        return jsonify({"success": True, **summarize_workspace(cfg.data_root)})

    @app.get("/v1/workspace/files")
    async def workspace_list():
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        zone = request.args.get("zone") or "storage"
        rel = request.args.get("path") or ""
        recursive_raw = str(request.args.get("recursive") or "1").strip().lower()
        recursive = recursive_raw not in {"0", "false", "no"}
        try:
            listing = list_workspace_files(cfg.data_root, zone, rel, recursive=recursive)
        except ValueError as exc:
            return jsonify({"success": False, "error": str(exc)}), 400
        return jsonify({"success": True, **listing})

    @app.get("/v1/workspace/file")
    async def workspace_download():
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        zone = request.args.get("zone") or "storage"
        rel = request.args.get("path") or ""
        try:
            target = resolve_in_zone(cfg.data_root, zone, rel, must_exist=True)
        except ValueError as exc:
            return jsonify({"success": False, "error": str(exc)}), 400
        except FileNotFoundError:
            return jsonify({"success": False, "error": "file_not_found"}), 404
        if not target.is_file():
            return jsonify({"success": False, "error": "not_a_file"}), 400
        mime, _ = mimetypes.guess_type(str(target))
        return await send_file(
            str(target),
            mimetype=mime or "application/octet-stream",
            as_attachment=True,
            attachment_filename=target.name,
        )

    @app.post("/v1/workspace/files")
    async def workspace_upload():
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        too_large = _reject_too_large()
        if too_large is not None:
            return too_large
        content_type = str(request.content_type or "")
        zone = "storage"
        rel = ""
        overwrite = True
        payload: bytes = b""
        upload_stream = None
        filename = ""
        try:
            if "multipart/form-data" in content_type:
                form = await request.form
                files = await request.files
                zone = str(form.get("zone") or "storage")
                rel = str(form.get("path") or form.get("dest_path") or "")
                overwrite = str(form.get("overwrite") or "1").strip().lower() not in {"0", "false", "no"}
                upload = files.get("file")
                if upload is None:
                    return jsonify({"success": False, "error": "file is required"}), 400
                filename = str(upload.filename or "upload.bin")
                upload_stream = upload.stream
            else:
                body = await request.get_json(silent=True) or {}
                if not isinstance(body, dict):
                    return jsonify({"success": False, "error": "payload must be object"}), 400
                zone = str(body.get("zone") or "storage")
                rel = str(body.get("path") or body.get("dest_path") or "")
                overwrite = bool(body.get("overwrite", True))
                filename = str(body.get("name") or "upload.bin")
                import base64

                raw = body.get("content_base64") or body.get("content") or ""
                if body.get("content_base64"):
                    payload = base64.b64decode(str(raw))
                else:
                    payload = str(raw).encode("utf-8")
            if not rel:
                rel = filename
            elif rel.endswith("/"):
                rel = f"{rel}{filename}"
            if upload_stream is not None:
                saved = await asyncio.to_thread(
                    write_workspace_file_stream,
                    cfg.data_root,
                    zone,
                    rel,
                    upload_stream,
                    overwrite=overwrite,
                )
            else:
                saved = write_workspace_file(
                    cfg.data_root,
                    zone,
                    rel,
                    payload,
                    overwrite=overwrite,
                )
        except ValueError as exc:
            return jsonify({"success": False, "error": str(exc)}), 400
        except Exception as exc:
            return jsonify({"success": False, "error": str(exc)}), 500
        return jsonify({"success": True, "file": saved, "workspace": summarize_workspace(cfg.data_root)})

    @app.get("/v1/runs")
    async def list_runs():
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        limit_raw = request.args.get("limit") or "50"
        try:
            limit = int(limit_raw)
        except Exception:
            limit = 50
        return jsonify({"success": True, "items": store.list_runs(limit=limit)})

    @app.post("/v1/runs")
    async def create_run():
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        payload = await request.get_json(silent=True) or {}
        if not isinstance(payload, dict):
            return jsonify({"success": False, "error": "payload must be object"}), 400
        goal = str(payload.get("goal") or payload.get("task") or "").strip()
        if not goal:
            return jsonify({"success": False, "error": "goal is required"}), 400

        if not running_lock.acquire(blocking=False):
            return jsonify({"success": False, "error": "worker_busy", "active_runs": active_runs["count"]}), 429

        record = store.create_run(goal=goal, meta={"request": {"has_attachments": bool(payload.get("attachments"))}})
        sync = bool(payload.get("sync", True))

        def _begin():
            with active_lock:
                active_runs["count"] += 1

        def _end():
            with active_lock:
                active_runs["count"] = max(0, active_runs["count"] - 1)
            running_lock.release()

        def _job():
            _begin()
            try:
                execute_run(store=store, config=cfg, run_id=record.run_id, payload=payload)
            finally:
                _end()

        if sync:
            _begin()
            try:
                result = execute_run(store=store, config=cfg, run_id=record.run_id, payload=payload)
            finally:
                _end()
            status = 200 if result.get("success") else 500
            return jsonify({"success": bool(result.get("success")), "run": result.get("run"), "error": result.get("error")}), status

        threading.Thread(target=_job, name=f"worker-{record.run_id}", daemon=True).start()
        return jsonify({"success": True, "accepted": True, "run": record.to_dict()}), 202

    @app.get("/v1/runs/<run_id>")
    async def get_run(run_id: str):
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        record = store.get(run_id)
        if not record:
            return jsonify({"success": False, "error": "run_not_found"}), 404
        return jsonify({"success": True, "run": record.to_dict()})

    @app.post("/v1/runs/<run_id>/cancel")
    async def cancel_run(run_id: str):
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        record = store.get(run_id)
        if not record:
            return jsonify({"success": False, "error": "run_not_found"}), 404
        if record.status in {"succeeded", "failed", "cancelled"}:
            return jsonify({"success": True, "run": record.to_dict(), "unchanged": True})
        # A CLI task is a real child process, so cancellation is a real kill
        # rather than a status-only marker.
        killed = local_cli.cancel_run(run_id)
        updated = store.update(run_id, status="cancelled", error="cancelled_by_master")
        store.append_event(run_id, {"type": "run_cancelled", "process_killed": killed})
        return jsonify({"success": True, "run": updated.to_dict() if updated else record.to_dict(), "process_killed": killed})

    @app.get("/v1/runs/<run_id>/artifacts")
    async def list_artifacts(run_id: str):
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        record = store.get(run_id)
        if not record:
            return jsonify({"success": False, "error": "run_not_found"}), 404
        return jsonify({"success": True, "run_id": run_id, "artifacts": list(record.artifacts or [])})

    @app.get("/v1/runs/<run_id>/artifacts/<path:rel_path>")
    async def download_artifact(run_id: str, rel_path: str):
        auth_err = _check_auth()
        if auth_err is not None:
            return auth_err
        record = store.get(run_id)
        if not record:
            return jsonify({"success": False, "error": "run_not_found"}), 404
        root = Path(str(record.meta.get("run_root") or "")).expanduser().resolve()
        out_dir = (root / "out").resolve()
        safe_rel = unquote(str(rel_path or "")).replace("\\", "/").lstrip("/")
        if not safe_rel or ".." in safe_rel.split("/"):
            return jsonify({"success": False, "error": "illegal path"}), 403
        target = (out_dir / safe_rel).resolve()
        try:
            target.relative_to(out_dir)
        except Exception:
            return jsonify({"success": False, "error": "path outside artifacts"}), 403
        if not target.is_file():
            return jsonify({"success": False, "error": "artifact_not_found"}), 404
        mime, _ = mimetypes.guess_type(str(target))
        return await send_file(
            str(target),
            mimetype=mime or "application/octet-stream",
            as_attachment=True,
            attachment_filename=target.name,
        )

    return app


def build_app() -> Quart:
    return create_worker_app()
