from __future__ import annotations

"""Process-local QR login session state for the bilibili channel."""

import threading
from pathlib import Path
from typing import Any, Dict, Optional

from .bridge import channel_data_dir, credentials_env_path, ensure_bilinote_path, load_host_config

_lock = threading.Lock()
_state: Dict[str, Any] = {
    "state": "idle",  # idle|scan|confirm|done|timeout|error
    "message": "未开始",
    "qr_path": "",
    "error": "",
    "user": None,
}
_worker: Optional[threading.Thread] = None


def get_state() -> Dict[str, Any]:
    with _lock:
        return dict(_state)


def _set(**kwargs) -> None:
    with _lock:
        _state.update(kwargs)


def qr_path() -> Path:
    path = channel_data_dir() / "login_qrcode.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def auth_status() -> Dict[str, Any]:
    ensure_bilinote_path()
    cfg = load_host_config()
    logged_in = cfg.bilibili.is_logged_in()
    user = None
    if logged_in:
        try:
            from bilinote.bilibili.client import BiliClient

            user = BiliClient(cfg).get_self()
        except Exception as exc:
            user = {"error": str(exc)}
    return {
        "logged_in": logged_in,
        "user": user,
        "session": get_state(),
        "qr_path": str(qr_path()) if qr_path().exists() else "",
        "credentials_env": str(credentials_env_path()),
    }


def start_qr_login() -> Dict[str, Any]:
    global _worker
    ensure_bilinote_path()
    with _lock:
        if _worker and _worker.is_alive():
            return get_state()

    def _run() -> None:
        try:
            import asyncio

            from bilinote.bilibili.auth import qr_login_async, save_credential_to_env

            _set(state="scan", message="等待扫码…", error="", user=None, qr_path=str(qr_path()))

            def on_qr(info: dict) -> None:
                path = str((info or {}).get("path") or qr_path())
                _set(state="scan", message="请使用哔哩哔哩 App 扫码", qr_path=path)

            def on_status(status) -> None:
                name = str(getattr(status, "name", status) or "")
                if "CONF" in name or name == "CONF":
                    _set(state="confirm", message="已扫码，请在手机确认…")
                elif "SCAN" in name:
                    _set(state="scan", message="等待扫码…")

            async def _job():
                result = await qr_login_async(
                    qr_path=qr_path(),
                    open_image=False,
                    show_terminal_qr=False,
                    on_qr=on_qr,
                    on_status=on_status,
                )
                sessdata = ""
                bili_jct = ""
                buvid3 = ""
                dede = ""
                for k, v in (result or {}).items():
                    lk = str(k).lower()
                    if lk == "sessdata":
                        sessdata = str(v or "")
                    elif lk == "bili_jct":
                        bili_jct = str(v or "")
                    elif lk == "buvid3":
                        buvid3 = str(v or "")
                    elif lk in {"dedeuserid", "dede_user_id"}:
                        dede = str(v or "")
                save_credential_to_env(
                    sessdata=sessdata,
                    bili_jct=bili_jct,
                    buvid3=buvid3,
                    dedeuserid=str(dede),
                    env_path=credentials_env_path(),
                )
                _set(state="done", message="登录成功", error="")
                try:
                    cfg = load_host_config()
                    from bilinote.bilibili.client import BiliClient

                    user = BiliClient(cfg).get_self()
                    _set(user=user)
                except Exception:
                    pass

            asyncio.run(_job())
        except TimeoutError as exc:
            _set(state="timeout", message="二维码超时", error=str(exc))
        except Exception as exc:
            _set(state="error", message="登录失败", error=str(exc))

    t = threading.Thread(target=_run, name="bili-qr-login", daemon=True)
    with _lock:
        _worker = t
    t.start()
    return get_state()


def set_cookie(cookie: str) -> Dict[str, Any]:
    ensure_bilinote_path()
    from bilinote.bilibili.auth import parse_cookie_header, save_credential_to_env

    parsed = parse_cookie_header(cookie)
    sessdata = parsed.get("SESSDATA") or parsed.get("sessdata") or ""
    if not sessdata:
        raise ValueError("Cookie 中缺少 SESSDATA")
    save_credential_to_env(
        sessdata=sessdata,
        bili_jct=parsed.get("bili_jct") or parsed.get("bili_jct".upper()) or parsed.get("bili_jct") or "",
        buvid3=parsed.get("buvid3") or "",
        dedeuserid=parsed.get("DedeUserID") or parsed.get("dedeuserid") or "",
        env_path=credentials_env_path(),
    )
    _set(state="done", message="Cookie 已保存", error="")
    return auth_status()


def logout() -> Dict[str, Any]:
    ensure_bilinote_path()
    from bilinote.bilibili.auth import clear_credential_env

    clear_credential_env(env_path=credentials_env_path())
    # also clear process env
    for k in ("BILI_SESSDATA", "BILI_JCT", "BILI_BUVID3", "BILI_DEDEUSERID"):
        import os

        os.environ.pop(k, None)
    _set(state="idle", message="已退出登录", user=None, error="", qr_path="")
    return auth_status()
