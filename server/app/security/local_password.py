"""The local file-download password.

User login was removed, but hand-off surfaces still ask the human to confirm a
download: the mobile client, the phone download URL and the Worker panel's
"pull from main system".  They all share this single local password
(``data/password.json``), not an account system.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

from server.app.core_tool.core.global_params import DATA_PATH
from server.app.runtime import get_project_root
from server.app.security.passwords import hash_password, verify_password

PASSWORD_FILE = os.path.join(DATA_PATH, "password.json")
PROJECT_PASSWORD_FILE = Path(get_project_root()) / "data" / "password.json"


def _build_password_data(password_hash: str) -> dict:
    return {
        "password": password_hash,
        "reset_token": None,
        "reset_token_expiry": None,
        "refresh_token_hash": None,
        "refresh_token_expiry": None,
    }


def _normalize_password_data(data: dict) -> dict:
    if not isinstance(data, dict):
        raise ValueError("Password data must be a JSON object")

    password_hash = str(data.get("password") or "").strip()
    if not password_hash:
        raise ValueError("Password hash is missing")

    return {
        "password": password_hash,
        "reset_token": data.get("reset_token"),
        "reset_token_expiry": data.get("reset_token_expiry"),
        "refresh_token_hash": data.get("refresh_token_hash"),
        "refresh_token_expiry": data.get("refresh_token_expiry"),
    }


def _write_password_data_file(data: dict) -> dict:
    password_data = _normalize_password_data(data)
    password_path = Path(PASSWORD_FILE)
    password_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = password_path.with_suffix(f"{password_path.suffix}.tmp")

    with open(temp_path, "w", encoding="utf-8") as file:
        json.dump(password_data, file, indent=4)
        file.flush()
        os.fsync(file.fileno())

    os.replace(temp_path, password_path)
    return password_data


def _load_password_data_file(path: Path) -> dict | None:
    try:
        if not path.exists() or not path.is_file():
            return None
        raw = path.read_text(encoding="utf-8")
        if not raw.strip():
            return None
        return _normalize_password_data(json.loads(raw))
    except Exception:
        return None


def _backup_invalid_password_file() -> None:
    password_path = Path(PASSWORD_FILE)
    if not password_path.exists():
        return

    timestamp = datetime.now(tz=timezone.utc).strftime("%Y%m%d%H%M%S")
    backup_path = password_path.with_name(f"{password_path.stem}.corrupt-{timestamp}{password_path.suffix}")

    try:
        os.replace(password_path, backup_path)
    except Exception:
        try:
            password_path.unlink(missing_ok=True)
        except Exception:
            pass


def _default_password_data() -> tuple[dict, str]:
    default_password = os.getenv("CHACO_DEFAULT_PASSWORD", "123")
    return _build_password_data(hash_password(default_password)), default_password


def _recover_password_data() -> dict:
    password_path = Path(PASSWORD_FILE).resolve()

    for candidate in (PROJECT_PASSWORD_FILE,):
        try:
            resolved = candidate.resolve()
        except Exception:
            resolved = candidate
        if resolved == password_path:
            continue

        seeded = _load_password_data_file(candidate)
        if seeded:
            _backup_invalid_password_file()
            print(f"Recovered password file from seed: {candidate}")
            return _write_password_data_file(seeded)

    _backup_invalid_password_file()
    password_data, default_password = _default_password_data()
    recovered = _write_password_data_file(password_data)
    print("Recovered password file using default password configuration")
    if default_password == "123":
        print("Warning: default password is still 123, please change it soon.")
    return recovered


def init_password_file() -> None:
    if not os.path.exists(PASSWORD_FILE):
        default_password = os.getenv("CHACO_DEFAULT_PASSWORD", "123")
        _write_password_data_file(_build_password_data(hash_password(default_password)))
        if default_password == "123":
            print("警告: 正在使用默认密码，请尽快修改。")
        print("已创建默认密码文件")


init_password_file()


def get_password_data() -> dict:
    if not os.path.exists(PASSWORD_FILE):
        init_password_file()

    data = _load_password_data_file(Path(PASSWORD_FILE))
    if data is None:
        data = _recover_password_data()
    return data


def save_password_data(data: dict) -> None:
    _write_password_data_file(data)


def verify_download_password(password: str) -> bool:
    stored = str((get_password_data() or {}).get("password") or "")
    valid, _ = verify_password(str(password or ""), stored)
    return bool(valid)


def set_download_password(new_password: str) -> None:
    data = get_password_data()
    data["password"] = hash_password(str(new_password or ""))
    data["reset_token"] = None
    data["reset_token_expiry"] = None
    data["refresh_token_hash"] = None
    data["refresh_token_expiry"] = None
    save_password_data(data)
