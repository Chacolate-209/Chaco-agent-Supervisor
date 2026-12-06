"""B 站登录：扫码 / Cookie 导入 / 持久化到 .env."""

from __future__ import annotations

import asyncio
import os
import re
import time
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qs, unquote, urlparse

from bilinote.config import PROJECT_ROOT, AppConfig, BilibiliCredConfig, load_config


def credential_from_config(cfg: AppConfig):
    from bilibili_api import Credential

    b = cfg.bilibili
    if not b.sessdata:
        return None
    return Credential(
        sessdata=b.sessdata or None,
        bili_jct=b.bili_jct or None,
        buvid3=b.buvid3 or None,
        dedeuserid=b.dedeuserid or None,
    )


def _dotenv_quote(value: str) -> str:
    """SESSDATA 等常含 , % = 等字符，写入 .env 时必须加引号."""
    value = value or ""
    # 统一用双引号，内部转义
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    return f'"{escaped}"'


def _dotenv_unquote(value: str) -> str:
    value = (value or "").strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
        value = value[1:-1]
        value = value.replace("\\\"", '"').replace("\\\\", "\\")
    return value


def _update_dotenv(pairs: dict[str, str], env_path: Optional[Path] = None) -> Path:
    """写入/更新 .env 中的键，保留其余内容与注释."""
    env_path = env_path or (PROJECT_ROOT / ".env")
    lines: list[str] = []
    if env_path.is_file():
        raw = env_path.read_text(encoding="utf-8", errors="ignore")
        lines = raw.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        while lines and lines[-1] == "":
            lines.pop()

    keys_done = set()
    new_lines: list[str] = []
    for line in lines:
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$", line)
        if m and m.group(1) in pairs:
            k = m.group(1)
            new_lines.append(f"{k}={_dotenv_quote(pairs[k])}")
            keys_done.add(k)
        else:
            new_lines.append(line)

    missing = [k for k in pairs if k not in keys_done]
    if missing:
        if new_lines and new_lines[-1].strip():
            new_lines.append("")
        new_lines.append("# BiliNote B站 Cookie（auth login / auth set 写入）")
        for k in missing:
            new_lines.append(f"{k}={_dotenv_quote(pairs[k])}")

    env_path.parent.mkdir(parents=True, exist_ok=True)
    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    return env_path


def save_credential_to_env(
    sessdata: str,
    bili_jct: str = "",
    buvid3: str = "",
    dedeuserid: str = "",
    env_path: Optional[Path] = None,
) -> Path:
    # 规范化：URL 解码一次（避免双重编码）
    sessdata = unquote(sessdata or "")
    bili_jct = unquote(bili_jct or "")
    buvid3 = unquote(buvid3 or "")
    dedeuserid = str(dedeuserid or "").strip()

    if not sessdata:
        raise ValueError(
            "SESSDATA 为空，无法保存登录态。请重新扫码，或使用 auth set 粘贴浏览器 Cookie。"
        )

    pairs = {
        "BILI_SESSDATA": sessdata,
        "BILI_JCT": bili_jct,
        "BILI_BUVID3": buvid3,
        "BILI_DEDEUSERID": dedeuserid,
    }
    path = _update_dotenv(pairs, env_path)
    for k, v in pairs.items():
        os.environ[k] = v
    return path


def clear_credential_env(env_path: Optional[Path] = None) -> Path:
    return save_credential_to_env("", "", "", "", env_path=env_path)


def parse_cookie_header(cookie: str) -> dict[str, str]:
    """解析浏览器 Cookie 字符串或 document.cookie 输出."""
    out: dict[str, str] = {}
    for part in cookie.replace("\n", ";").split(";"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        k, v = part.split("=", 1)
        k = k.strip()
        v = unquote(v.strip().strip('"'))
        if k:
            out[k] = v
    return out


def parse_netscape_cookies(text: str) -> dict[str, str]:
    """解析 Netscape cookies.txt."""
    out: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) >= 7:
            name, value = parts[5], parts[6]
            out[name] = unquote(value)
    return out


def cookies_to_cred_fields(cookies: dict[str, str]) -> dict[str, str]:
    return {
        "sessdata": cookies.get("SESSDATA") or cookies.get("sessdata") or "",
        "bili_jct": cookies.get("bili_jct") or cookies.get("bili_JCT") or "",
        "buvid3": cookies.get("buvid3") or cookies.get("BUVID3") or "",
        "dedeuserid": cookies.get("DedeUserID")
        or cookies.get("dedeuserid")
        or cookies.get("DedeUserId")
        or "",
    }


def default_qrcode_path() -> Path:
    """登录二维码默认保存路径（可从 Windows 资源管理器直接打开）."""
    path = PROJECT_ROOT / "data" / "login_qrcode.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def save_qrcode_picture(picture, dest: Optional[Path] = None) -> Path:
    """把 bilibili_api Picture 存成 PNG 文件."""
    dest = Path(dest) if dest else default_qrcode_path()
    dest.parent.mkdir(parents=True, exist_ok=True)
    # Picture.to_file / content
    try:
        if hasattr(picture, "to_file"):
            picture.to_file(str(dest))
        elif getattr(picture, "content", None):
            dest.write_bytes(picture.content)
        else:
            raise RuntimeError("无法从 Picture 对象写出文件")
    except Exception:
        # 兜底：content 字节
        content = getattr(picture, "content", b"") or b""
        if not content:
            raise
        dest.write_bytes(content)
    return dest.resolve()


def windows_path_hint(path: Path) -> str:
    """尽量给出 Windows 可访问路径（含 WSL \\\\wsl.localhost\\...）."""
    path = path.resolve()
    try:
        import subprocess

        out = subprocess.run(
            ["wslpath", "-w", str(path)],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()
    except Exception:
        pass
    # 常见 WSL 回退
    s = str(path)
    if s.startswith("/home/"):
        return "\\\\wsl.localhost\\Ubuntu" + s.replace("/", "\\")
    if s.startswith("/mnt/"):
        # /mnt/c/Users/... -> C:\Users\...
        parts = s.split("/")
        if len(parts) >= 3 and len(parts[2]) == 1:
            drive = parts[2].upper()
            rest = "\\".join(parts[3:])
            return f"{drive}:\\{rest}"
    return s


def open_image_for_user(path: Path) -> bool:
    """尝试用系统默认程序打开图片（Windows / WSL / Linux）."""
    import shutil
    import subprocess

    path = path.resolve()
    # WSL → Windows 资源管理器
    try:
        win = windows_path_hint(path)
        if win.startswith("\\\\") or (len(win) >= 2 and win[1] == ":"):
            # explorer.exe 打开图片
            r = subprocess.run(
                ["explorer.exe", win],
                capture_output=True,
                timeout=10,
            )
            # explorer 有时返回非 0 但仍打开成功
            if r.returncode in (0, 1):
                return True
    except Exception:
        pass
    # cmd start
    try:
        win = windows_path_hint(path)
        subprocess.Popen(
            ["cmd.exe", "/c", "start", "", win],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return True
    except Exception:
        pass
    # Linux 桌面
    for cmd in ("xdg-open", "gio"):
        if shutil.which(cmd):
            try:
                subprocess.Popen(
                    [cmd, str(path)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return True
            except Exception:
                pass
    return False


def extract_cookies_from_redirect_url(url: str) -> dict[str, str]:
    """从扫码成功后的 crossDomain URL 中稳健提取 Cookie。

    bilibili-api 原实现用字符串切片，遇到编码/参数顺序变化时会得到空 SESSDATA。
    """
    if not url:
        return {}
    out: dict[str, str] = {}
    parsed = urlparse(url)
    # query + 可能嵌套在 gourl 里
    chunks = [parsed.query]
    qs = parse_qs(parsed.query, keep_blank_values=True)
    for key in ("gourl", "url", "redirect"):
        if key in qs and qs[key]:
            chunks.append(urlparse(unquote(qs[key][0])).query)

    for chunk in chunks:
        if not chunk:
            continue
        # 手工拆，避免 parse_qs 吞掉未编码的特殊字符时丢字段
        for part in chunk.split("&"):
            if "=" not in part:
                continue
            k, v = part.split("=", 1)
            k = unquote(k).strip()
            v = unquote(v).strip()
            if k:
                out[k] = v

    # 有时 cookie 直接写在整段 URL 文本里
    for name in ("SESSDATA", "bili_jct", "DedeUserID", "buvid3", "DedeUserID__ckMd5"):
        if name not in out:
            m = re.search(rf"(?:[?&]|^)({re.escape(name)})=([^&]+)", url)
            if m:
                out[m.group(1)] = unquote(m.group(2))
    return out


def extract_cookies_from_set_cookie(headers) -> dict[str, str]:
    """从 HTTP Set-Cookie 头提取."""
    out: dict[str, str] = {}
    raw_list = []
    try:
        # httpx Headers
        raw_list = headers.get_list("set-cookie")  # type: ignore[attr-defined]
    except Exception:
        sc = headers.get("set-cookie") if headers else None
        if sc:
            raw_list = [sc] if isinstance(sc, str) else list(sc)
    for item in raw_list or []:
        first = item.split(";", 1)[0]
        if "=" in first:
            k, v = first.split("=", 1)
            out[k.strip()] = unquote(v.strip())
    return out


async def qr_login_async(
    *,
    timeout_sec: int = 180,
    poll_interval: float = 1.5,
    qr_path: Optional[Path] = None,
    open_image: bool = True,
    show_terminal_qr: bool = False,
    on_qr=None,
    on_status=None,
) -> dict[str, str]:
    """扫码登录，返回 cookie 字段 dict。

    默认把二维码保存为 PNG（可用 Windows 图片查看器打开），不在终端刷字符画。
    Cookie 解析使用稳健逻辑，避免 SESSDATA 丢失。
    """
    import httpx
    import qrcode
    from bilibili_api.login_v2 import QrCodeLoginEvents

    # 1) 生成二维码
    async with httpx.AsyncClient(
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Referer": "https://www.bilibili.com",
        },
        timeout=30,
        follow_redirects=False,
    ) as client:
        gen = await client.get(
            "https://passport.bilibili.com/x/passport-login/web/qrcode/generate",
            params={"source": "main-fe-header"},
        )
        body = gen.json()
        if body.get("code") != 0:
            raise RuntimeError(f"获取二维码失败: {body.get('message') or body}")
        data = body.get("data") or {}
        qr_url = data.get("url") or ""
        qrcode_key = data.get("qrcode_key") or ""
        if not qr_url or not qrcode_key:
            raise RuntimeError(f"二维码数据不完整: {data}")

        # 画 PNG
        saved = Path(qr_path) if qr_path else default_qrcode_path()
        saved.parent.mkdir(parents=True, exist_ok=True)
        img = qrcode.make(qr_url)
        img.save(str(saved))
        saved = saved.resolve()

        term = ""
        if show_terminal_qr:
            try:
                import qrcode_terminal

                term = qrcode_terminal.qr_terminal_str(qr_url)
            except Exception:
                term = ""

        opened = open_image_for_user(saved) if open_image else False
        if on_qr:
            on_qr(
                {
                    "path": saved,
                    "windows_path": windows_path_hint(saved),
                    "opened": opened,
                    "terminal": term,
                }
            )

        deadline = time.time() + timeout_sec
        last = None
        while time.time() < deadline:
            poll = await client.get(
                "https://passport.bilibili.com/x/passport-login/web/qrcode/poll",
                params={"qrcode_key": qrcode_key, "source": "main-fe-header"},
            )
            pbody = poll.json()
            # 兼容两种结构：{code,data:{code,url}} 或 data 已展开
            pdata = pbody.get("data") if isinstance(pbody.get("data"), dict) else pbody
            if not isinstance(pdata, dict):
                pdata = {}
            inner_code = pdata.get("code")
            if inner_code is None:
                inner_code = pbody.get("code")

            if inner_code == 86101:
                state = QrCodeLoginEvents.SCAN
            elif inner_code == 86090:
                state = QrCodeLoginEvents.CONF
            elif inner_code == 86038:
                state = QrCodeLoginEvents.TIMEOUT
            elif inner_code == 0:
                state = QrCodeLoginEvents.DONE
            else:
                # 未知码：若已有 url 也当成功试解析
                if pdata.get("url") and "SESSDATA" in str(pdata.get("url")):
                    state = QrCodeLoginEvents.DONE
                else:
                    state = QrCodeLoginEvents.SCAN

            if on_status and state != last:
                on_status(state)
                last = state

            if state == QrCodeLoginEvents.TIMEOUT:
                raise TimeoutError("二维码已过期，请重试 auth login")

            if state == QrCodeLoginEvents.DONE:
                cred_url = pdata.get("url") or ""
                cookies = extract_cookies_from_redirect_url(cred_url)
                # 合并 Set-Cookie
                cookies.update(extract_cookies_from_set_cookie(poll.headers))
                # 再从 poll 响应 cookie jar
                try:
                    for name, value in poll.cookies.items():
                        cookies.setdefault(name, value)
                except Exception:
                    pass

                fields = cookies_to_cred_fields(cookies)
                # 有些返回里 refresh_token 在 data 中，不影响 SESSDATA

                if not fields["sessdata"]:
                    # 最后手段：整段 JSON 文本正则
                    raw = poll.text
                    m = re.search(r"SESSDATA=([^&\"'\s]+)", raw)
                    if m:
                        fields["sessdata"] = unquote(m.group(1))
                    m = re.search(r"bili_jct=([^&\"'\s]+)", raw)
                    if m:
                        fields["bili_jct"] = unquote(m.group(1))
                    m = re.search(r"DedeUserID=(\d+)", raw)
                    if m:
                        fields["dedeuserid"] = m.group(1)

                if not fields["sessdata"]:
                    raise RuntimeError(
                        "扫码成功但未解析到 SESSDATA。\n"
                        f"redirect_url 片段: {(cred_url or '')[:180]}\n"
                        "请改用: python -m bilinote auth set --cookie 'SESSDATA=...; bili_jct=...'"
                    )

                if not fields["buvid3"]:
                    try:
                        from bilibili_api.utils.network import get_buvid

                        fields["buvid3"], _ = await get_buvid()
                    except Exception:
                        pass

                # 校验登录
                ok = await _nav_check(
                    fields["sessdata"],
                    fields.get("bili_jct", ""),
                    fields.get("buvid3", ""),
                    fields.get("dedeuserid", ""),
                )
                if not ok:
                    raise RuntimeError(
                        "已拿到 SESSDATA，但 nav 接口仍显示未登录，Cookie 可能不完整。"
                    )

                try:
                    if saved.is_file():
                        saved.unlink()
                except Exception:
                    pass

                return fields

            await asyncio.sleep(poll_interval)

    raise TimeoutError(f"登录超时（{timeout_sec}s），请重试")


async def _nav_check(
    sessdata: str, bili_jct: str = "", buvid3: str = "", dedeuserid: str = ""
) -> bool:
    import httpx

    cookies = {"SESSDATA": sessdata}
    if bili_jct:
        cookies["bili_jct"] = bili_jct
    if buvid3:
        cookies["buvid3"] = buvid3
    if dedeuserid:
        cookies["DedeUserID"] = str(dedeuserid)
    async with httpx.AsyncClient(
        headers={
            "User-Agent": "Mozilla/5.0",
            "Referer": "https://www.bilibili.com",
        },
        cookies=cookies,
        timeout=20,
    ) as client:
        r = await client.get("https://api.bilibili.com/x/web-interface/nav")
        j = r.json()
        data = j.get("data") or {}
        return bool(j.get("code") == 0 and data.get("isLogin"))


def qr_login(**kwargs) -> dict[str, str]:
    return asyncio.run(qr_login_async(**kwargs))


async def verify_login_async(cfg: AppConfig) -> Optional[dict]:
    """校验当前 Cookie，返回用户信息 dict 或 None."""
    cred = credential_from_config(cfg)
    if not cred:
        return None
    from bilibili_api.user import get_self_info

    try:
        info = await get_self_info(cred)
        return info
    except Exception:
        return None


def verify_login(cfg: Optional[AppConfig] = None) -> Optional[dict]:
    cfg = cfg or load_config()
    return asyncio.run(verify_login_async(cfg))
