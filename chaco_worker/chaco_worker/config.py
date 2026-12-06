from __future__ import annotations

import json
import os
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Optional


def _env(name: str, default: str = "") -> str:
    return str(os.getenv(name, default) or "").strip()


def _env_int(name: str, default: int) -> int:
    raw = _env(name, str(default))
    try:
        return int(raw)
    except Exception:
        return default


def _env_bool(name: str, default: bool = False) -> bool:
    raw = _env(name, "1" if default else "0").lower()
    if raw in {"1", "true", "yes", "y", "on"}:
        return True
    if raw in {"0", "false", "no", "n", "off"}:
        return False
    return default


def _persistent_worker_id(data_root: Path, configured_id: str = "") -> str:
    """Return a stable node identity without putting it in user settings.

    A Worker used to derive its identity from its process id.  That made every
    restart look like a new device to the main system and broke the pairing
    record.  The identity is deliberately stored beside Worker data instead:
    a copied Worker data directory remains the same device, while a fresh
    install gets a fresh id.  ``CHACO_WORKER_ID`` remains an explicit override
    for managed deployments.
    """
    explicit = str(configured_id or "").strip()
    if explicit:
        return explicit
    identity_file = data_root / "node-identity.json"
    try:
        if identity_file.is_file():
            payload = json.loads(identity_file.read_text(encoding="utf-8"))
            saved = str(payload.get("worker_id") or "").strip() if isinstance(payload, dict) else ""
            if saved:
                return saved
    except (OSError, ValueError, TypeError):
        # A damaged optional identity file must not stop the local Worker.
        pass

    worker_id = f"worker-{uuid.uuid4().hex[:12]}"
    try:
        identity_file.parent.mkdir(parents=True, exist_ok=True)
        temporary = identity_file.with_name(f".{identity_file.name}.part")
        temporary.write_text(json.dumps({"worker_id": worker_id}, ensure_ascii=False) + "\n", encoding="utf-8")
        temporary.replace(identity_file)
    except OSError:
        # Still provide one stable identity for the lifetime of this process
        # when the data directory is temporarily unwritable.
        pass
    return worker_id


def _user_data_root() -> Path:
    """Stable per-user location for a Worker that is not part of a checkout.

    Worker identity, run history and the panel config live in the data root.
    Deriving it from the current directory meant a shortcut started from a
    different folder produced a new identity, which the main system sees as a
    brand-new device.  A standalone node therefore gets one fixed location.
    """
    if os.name == "nt":
        base = _env("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "ChacoWorker"
    base = _env("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "chaco-worker"


def _default_data_root(repo_root: Path | None = None) -> Path:
    """Resolve the default data root without importing the server.

    Resolution order:
    1. ``CHACO_DATA_PATH`` (deployment parity with the main system) → ``worker/``
    2. a real monorepo checkout → ``<repo>/data/worker`` (same-device dev)
    3. a stable per-user directory (standalone node)

    A bundle/installed Worker never accidentally writes into whatever directory
    it happened to be started from.
    """
    explicit = _env("CHACO_DATA_PATH")
    if explicit:
        return Path(explicit).expanduser() / "worker"
    root = Path(repo_root) if repo_root is not None else Path(__file__).resolve().parents[2]
    try:
        if (root / "server" / "app").is_dir() and (root / "data").is_dir():
            return root / "data" / "worker"
    except OSError:
        pass
    return _user_data_root()


@dataclass
class WorkerConfig:
    """Runtime config for a helper worker process."""

    host: str = "0.0.0.0"
    port: int = 7100
    shared_token: str = ""
    worker_id: str = ""
    display_name: str = ""
    data_root: Path = Path("data/worker")
    max_concurrent_runs: int = 1
    default_timeout_sec: int = 1800
    allow_cli: bool = False
    allow_shell: bool = False
    dry_run_default: bool = False
    # The floating desktop panel talks to the local Worker first.  The Worker
    # then uses this optional master address to retrieve a read-only panel
    # snapshot and to proxy explicitly requested file transfers.
    master_base_url: str = ""
    master_child_id: str = ""
    master_token: str = ""
    # Installed by the local Worker HTTP app.  It returns the paired main
    # system's agent runtime profile immediately before a native task starts.
    # The profile is intentionally process-local: it must never be written to
    # the desktop panel's localStorage or shown in a panel snapshot.
    master_runtime_profile_fetcher: Optional[Callable[[], Dict[str, Any]]] = field(
        default=None,
        repr=False,
        compare=False,
    )

    @property
    def runs_dir(self) -> Path:
        return (self.data_root / "runs").resolve()

    @property
    def workspace_dir(self) -> Path:
        return (self.data_root / "workspace").resolve()

    @classmethod
    def from_env(cls) -> "WorkerConfig":
        data_raw = _env("CHACO_WORKER_DATA", "")
        if data_raw:
            data_root = Path(data_raw).expanduser()
        else:
            data_root = _default_data_root()
        if not data_root.is_absolute():
            data_root = (Path.cwd() / data_root).resolve()
        worker_id = _persistent_worker_id(data_root, _env("CHACO_WORKER_ID"))
        return cls(
            host=_env("CHACO_WORKER_HOST", "0.0.0.0") or "0.0.0.0",
            port=_env_int("CHACO_WORKER_PORT", 7100),
            shared_token=_env("CHACO_WORKER_SHARED_TOKEN"),
            worker_id=worker_id,
            display_name=_env("CHACO_WORKER_NAME") or worker_id,
            data_root=data_root,
            max_concurrent_runs=max(1, _env_int("CHACO_WORKER_MAX_CONCURRENT", 1)),
            default_timeout_sec=max(30, _env_int("CHACO_WORKER_TIMEOUT_SEC", 1800)),
            allow_cli=_env_bool("CHACO_WORKER_ALLOW_CLI", False),
            allow_shell=_env_bool("CHACO_WORKER_ALLOW_SHELL", False),
            dry_run_default=_env_bool("CHACO_WORKER_DRY_RUN", False),
            master_base_url=_env("CHACO_WORKER_MASTER_URL"),
            master_child_id=_env("CHACO_WORKER_MASTER_CHILD_ID"),
            master_token=_env("CHACO_WORKER_MASTER_TOKEN"),
        )
