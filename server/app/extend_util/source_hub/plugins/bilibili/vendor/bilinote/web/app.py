"""最小 FastAPI Web UI."""

from __future__ import annotations

import asyncio
import threading
import time
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, Form, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from bilinote.bilibili.client import BiliClient, parse_bvid
from bilinote.config import AppConfig
from bilinote.media.pipeline import MediaPipeline
from bilinote.models import VideoSource, VideoStatus
from bilinote.notes.organizer import NoteOrganizer
from bilinote.recommend.engine import RecommendEngine
from bilinote.warehouse.store import Warehouse

TEMPLATES_DIR = Path(__file__).parent / "templates"

# 进程内扫码登录状态（本地单用户）
_login_state: dict[str, Any] = {
    "state": "idle",  # idle|scan|confirm|done|timeout|error
    "message": "未开始",
    "qr_path": None,
    "error": None,
}
_login_lock = threading.Lock()


def create_app(config: Optional[AppConfig] = None) -> FastAPI:
    from bilinote.config import load_config

    cfg = config or load_config()
    app = FastAPI(title="BiliNote", docs_url="/api/docs")
    templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

    def wh() -> Warehouse:
        return Warehouse(cfg.warehouse_db)

    def _live_cfg() -> AppConfig:
        return load_config()

    @app.get("/", response_class=HTMLResponse)
    def index(request: Request, q: Optional[str] = None, status: Optional[str] = None):
        items = wh().list(q=q, status=status, limit=100)
        return templates.TemplateResponse(
            "index.html",
            {
                "request": request,
                "items": items,
                "q": q or "",
                "status": status or "",
                "total": wh().count(),
                "logged_in": cfg.bilibili.is_logged_in(),
            },
        )

    @app.post("/warehouse/add")
    def add_video(bvid: str = Form(...)):
        bvid = parse_bvid(bvid) or bvid
        client = BiliClient(cfg)
        try:
            meta = client.get_video(bvid)
        except Exception:
            from bilinote.models import VideoMeta

            meta = VideoMeta(bvid=bvid, title=bvid)
        meta.source = VideoSource.MANUAL
        meta.status = VideoStatus.IN_WAREHOUSE
        wh().add(meta)
        return RedirectResponse("/", status_code=303)

    @app.get("/recommend", response_class=HTMLResponse)
    def recommend_page(request: Request):
        engine = RecommendEngine(cfg)
        items = engine.recommend(exclude_bvids=wh().all_bvids())
        return templates.TemplateResponse(
            "recommend.html",
            {"request": request, "items": items},
        )

    @app.post("/recommend/add")
    def recommend_add(bvid: str = Form(...)):
        engine = RecommendEngine(cfg)
        # 重新打分单条：拉详情入库
        client = BiliClient(cfg)
        try:
            meta = client.get_video(bvid)
        except Exception:
            from bilinote.models import VideoMeta

            meta = VideoMeta(bvid=bvid, title=bvid)
        meta.source = VideoSource.RECOMMEND
        wh().add(meta)
        return RedirectResponse("/recommend", status_code=303)

    @app.get("/sync", response_class=HTMLResponse)
    def sync_page(request: Request):
        return templates.TemplateResponse(
            "sync.html",
            {"request": request, "logged_in": cfg.bilibili.is_logged_in(), "msg": ""},
        )

    @app.get("/login", response_class=HTMLResponse)
    def login_page(request: Request, msg: str = ""):
        live = _live_cfg()
        user_name = user_mid = None
        if live.bilibili.is_logged_in():
            try:
                info = BiliClient(live).get_self()
                if info:
                    user_name = info.get("name")
                    user_mid = info.get("mid")
            except Exception:
                pass
        from bilinote.bilibili.auth import default_qrcode_path, windows_path_hint

        qr_path = default_qrcode_path()
        has_qr = qr_path.is_file() and _login_state["state"] in (
            "scan",
            "confirm",
            "idle",
        )
        # 进行中的会话才显示二维码
        has_qr = qr_path.is_file() and _login_state["state"] in ("scan", "confirm")
        win_path = windows_path_hint(qr_path) if has_qr else ""
        status_map = {
            "idle": "未开始",
            "scan": "等待扫码…",
            "confirm": "已扫码，请在手机确认…",
            "done": "登录成功",
            "timeout": "二维码超时，请重新生成",
            "error": f"错误: {_login_state.get('error') or ''}",
        }
        return templates.TemplateResponse(
            "login.html",
            {
                "request": request,
                "user_name": user_name,
                "user_mid": user_mid,
                "has_qr": has_qr,
                "win_path": win_path,
                "status_text": status_map.get(
                    _login_state["state"], _login_state.get("message", "")
                ),
                "ts": int(time.time()),
                "msg": msg,
            },
        )

    @app.get("/login/qrcode.png")
    def login_qrcode_png():
        from bilinote.bilibili.auth import default_qrcode_path

        path = default_qrcode_path()
        if not path.is_file():
            return JSONResponse({"error": "no qrcode"}, status_code=404)
        return FileResponse(path, media_type="image/png")

    @app.get("/login/status")
    def login_status():
        return {
            "state": _login_state["state"],
            "message": _login_state.get("message") or _login_state["state"],
        }

    def _run_qr_login_bg(timeout_sec: int = 180):
        from bilibili_api.login_v2 import QrCodeLoginEvents
        from bilinote.bilibili.auth import (
            default_qrcode_path,
            qr_login_async,
            save_credential_to_env,
        )

        def on_status(st):
            mapping = {
                QrCodeLoginEvents.SCAN: ("scan", "等待扫码…"),
                QrCodeLoginEvents.CONF: ("confirm", "已扫码，请在手机确认…"),
                QrCodeLoginEvents.DONE: ("done", "登录成功"),
                QrCodeLoginEvents.TIMEOUT: ("timeout", "二维码超时"),
            }
            state, msg = mapping.get(st, ("scan", str(st)))
            with _login_lock:
                _login_state.update(state=state, message=msg)

        def on_qr(info):
            with _login_lock:
                _login_state.update(
                    state="scan",
                    message="等待扫码…",
                    qr_path=str(info.get("path") or default_qrcode_path()),
                    error=None,
                )

        async def _job():
            try:
                fields = await qr_login_async(
                    timeout_sec=timeout_sec,
                    open_image=False,
                    on_qr=on_qr,
                    on_status=on_status,
                )
                save_credential_to_env(
                    sessdata=fields["sessdata"],
                    bili_jct=fields.get("bili_jct", ""),
                    buvid3=fields.get("buvid3", ""),
                    dedeuserid=fields.get("dedeuserid", ""),
                )
                with _login_lock:
                    _login_state.update(state="done", message="登录成功", qr_path=None)
            except Exception as e:
                with _login_lock:
                    _login_state.update(state="error", message=str(e), error=str(e))

        asyncio.run(_job())

    @app.post("/login/start")
    def login_start():
        if _login_state["state"] in ("scan", "confirm"):
            # 已在进行中，直接回到页面
            return RedirectResponse("/login", status_code=303)
        with _login_lock:
            _login_state.update(state="scan", message="正在生成二维码…", error=None)
        t = threading.Thread(target=_run_qr_login_bg, kwargs={"timeout_sec": 180}, daemon=True)
        t.start()
        # 等文件写出
        from bilinote.bilibili.auth import default_qrcode_path

        for _ in range(40):
            if default_qrcode_path().is_file():
                break
            time.sleep(0.1)
        return RedirectResponse("/login", status_code=303)

    @app.post("/login/logout")
    def login_logout():
        from bilinote.bilibili.auth import clear_credential_env

        clear_credential_env()
        with _login_lock:
            _login_state.update(state="idle", message="已退出", qr_path=None)
        return RedirectResponse("/login", status_code=303)

    @app.post("/sync/history")
    def sync_history(request: Request):
        msg = ""
        live = _live_cfg()
        try:
            client = BiliClient(live)
            items = client.get_history(max_pages=2)
            Warehouse(live.warehouse_db).add_batch(items)
            msg = f"已同步历史 {len(items)} 条并入库"
        except Exception as e:
            msg = f"失败: {e}"
        return templates.TemplateResponse(
            "sync.html",
            {"request": request, "logged_in": live.bilibili.is_logged_in(), "msg": msg},
        )

    @app.post("/sync/favorites")
    def sync_favorites(request: Request):
        msg = ""
        live = _live_cfg()
        try:
            client = BiliClient(live)
            store = Warehouse(live.warehouse_db)
            folders = client.list_favorite_folders()
            total = 0
            for f in folders:
                vids = client.list_favorite_videos(f.media_id, max_pages=3)
                store.add_batch(vids)
                total += len(vids)
            msg = f"已同步 {len(folders)} 个收藏夹，共 {total} 条视频入库"
        except Exception as e:
            msg = f"失败: {e}"
        return templates.TemplateResponse(
            "sync.html",
            {"request": request, "logged_in": live.bilibili.is_logged_in(), "msg": msg},
        )

    @app.post("/action/transcribe")
    def action_transcribe(bvid: str = Form(...)):
        try:
            MediaPipeline(cfg, warehouse=wh()).transcribe(bvid)
        except Exception as e:
            return HTMLResponse(f"转写失败: {e}", status_code=500)
        return RedirectResponse("/", status_code=303)

    @app.post("/action/note")
    def action_note(bvid: str = Form(...)):
        try:
            NoteOrganizer(cfg, warehouse=wh()).organize(bvid)
        except Exception as e:
            return HTMLResponse(f"笔记失败: {e}", status_code=500)
        return RedirectResponse("/", status_code=303)

    @app.get("/health")
    def health():
        return {"ok": True, "warehouse": wh().count()}

    return app
