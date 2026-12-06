"""BiliNote CLI."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table

from bilinote import __version__
from bilinote.bilibili.client import BiliClient, parse_bvid
from bilinote.config import load_config, save_profile_section
from bilinote.media.pipeline import MediaPipeline
from bilinote.models import VideoMeta, VideoSource, VideoStatus
from bilinote.notes.organizer import NoteOrganizer
from bilinote.recommend.engine import RecommendEngine
from bilinote.recommend.profile_learn import apply_learn
from bilinote.warehouse.store import Warehouse

app = typer.Typer(
    name="bilinote",
    help="B站视频搜索推荐 · 仓库管理 · 转写笔记",
    no_args_is_help=True,
)
console = Console()


def _cfg(config: Optional[Path] = None):
    return load_config(config)


def _wh(cfg) -> Warehouse:
    return Warehouse(cfg.warehouse_db)


@app.callback()
def main_callback(
    ctx: typer.Context,
    config: Optional[Path] = typer.Option(None, "--config", "-c", help="配置文件路径"),
):
    ctx.ensure_object(dict)
    ctx.obj["config_path"] = config


@app.command("version")
def version_cmd():
    """显示版本."""
    console.print(f"BiliNote {__version__}")


# ── auth ──────────────────────────────────────────────
auth_app = typer.Typer(help="登录凭证（扫码 / Cookie）")
app.add_typer(auth_app, name="auth")


@auth_app.command("status")
def auth_status(ctx: typer.Context):
    """检查 Cookie 是否配置且有效."""
    cfg = _cfg(ctx.obj.get("config_path"))
    b = cfg.bilibili
    console.print(f"SESSDATA: {'已配置' if b.sessdata else '[red]未配置[/red]'}")
    console.print(f"bili_jct: {'已配置' if b.bili_jct else '未配置'}")
    console.print(f"buvid3: {'已配置' if b.buvid3 else '未配置'}")
    console.print(f"DedeUserID: {b.dedeuserid or '未配置'}")
    if not b.sessdata:
        console.print(
            "\n[yellow]未登录。[/yellow] 请执行:\n"
            "  python -m bilinote auth login\n"
            "  python -m bilinote auth set --cookie 'SESSDATA=xxx; bili_jct=xxx; ...'"
        )
        return
    client = BiliClient(cfg)
    try:
        info = client.get_self()
        if info:
            name = info.get("name") or info.get("uname") or "?"
            mid = info.get("mid") or b.dedeuserid
            console.print(f"[green]登录有效[/green]: {name} (mid={mid})")
        else:
            console.print(
                "[yellow]已配置 Cookie，但未能获取用户信息（可能过期，请重新 auth login）[/yellow]"
            )
    except Exception as e:
        console.print(f"[yellow]校验失败: {e}[/yellow]")


@auth_app.command("login")
def auth_login(
    ctx: typer.Context,
    timeout: int = typer.Option(180, "--timeout", help="扫码超时秒数"),
    no_open: bool = typer.Option(
        False, "--no-open", help="不自动打开图片（只生成文件）"
    ),
    terminal_qr: bool = typer.Option(
        False, "--terminal-qr", help="同时在终端打印字符二维码（默认关闭）"
    ),
    output: Optional[Path] = typer.Option(
        None, "--output", "-o", help="二维码 PNG 保存路径（默认 data/login_qrcode.png）"
    ),
):
    """手机 B 站扫码登录：生成 PNG 图片（可用 Windows 打开），Cookie 写入 .env."""
    from bilinote.bilibili.auth import (
        default_qrcode_path,
        qr_login,
        save_credential_to_env,
        windows_path_hint,
    )
    from bilibili_api.login_v2 import QrCodeLoginEvents

    qr_file = output or default_qrcode_path()
    console.print("[bold]B 站扫码登录[/bold]")
    console.print("将生成 [cyan]真实 PNG 二维码图片[/cyan]，请用手机 B 站 App 扫描。\n")

    def on_qr(info: dict):
        path = info["path"]
        win = info.get("windows_path") or windows_path_hint(path)
        console.print(f"[green]二维码已保存[/green]")
        console.print(f"  Linux 路径: {path}")
        console.print(f"  Windows 路径: [bold]{win}[/bold]")
        if info.get("opened"):
            console.print("  已尝试用系统默认程序打开图片")
        else:
            console.print(
                "  请在资源管理器中双击打开上述图片（WSL 用户可粘贴 Windows 路径）"
            )
        if terminal_qr and info.get("terminal"):
            console.print("\n" + info["terminal"])
        console.print("\n[yellow]等待扫码中…[/yellow]（扫码后请在手机点确认）")

    def on_status(state):
        mapping = {
            QrCodeLoginEvents.SCAN: "等待扫码…",
            QrCodeLoginEvents.CONF: "[cyan]已扫码，请在手机上确认…[/cyan]",
            QrCodeLoginEvents.DONE: "[green]登录成功[/green]",
            QrCodeLoginEvents.TIMEOUT: "[red]二维码超时[/red]",
        }
        console.print(mapping.get(state, str(state)))

    try:
        fields = qr_login(
            timeout_sec=timeout,
            qr_path=qr_file,
            open_image=not no_open,
            show_terminal_qr=terminal_qr,
            on_qr=on_qr,
            on_status=on_status,
        )
    except Exception as e:
        console.print(f"[red]登录失败: {e}[/red]")
        console.print(
            "也可改用 Cookie：\n"
            "  python -m bilinote auth set --cookie 'SESSDATA=...; bili_jct=...'"
        )
        raise typer.Exit(1)

    try:
        path = save_credential_to_env(
            sessdata=fields["sessdata"],
            bili_jct=fields.get("bili_jct", ""),
            buvid3=fields.get("buvid3", ""),
            dedeuserid=fields.get("dedeuserid", ""),
        )
    except ValueError as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(1)

    console.print(f"[green]凭证已写入[/green] {path}")
    console.print(
        f"SESSDATA 长度={len(fields['sessdata'])}, "
        f"bili_jct 长度={len(fields.get('bili_jct') or '')}, "
        f"DedeUserID={fields.get('dedeuserid') or '无'}"
    )

    from dotenv import load_dotenv
    from bilinote.config import PROJECT_ROOT

    load_dotenv(PROJECT_ROOT / ".env", override=True)
    cfg = _cfg(ctx.obj.get("config_path"))
    info = BiliClient(cfg).get_self()
    if info:
        console.print(
            f"[green]已登录为[/green] {info.get('name')} (mid={info.get('mid')})"
        )
    else:
        console.print(
            "[red]Cookie 已写入但校验仍失败。[/red]\n"
            "请检查 .env 中 BILI_SESSDATA 是否非空；或改用浏览器 Cookie：\n"
            "  python -m bilinote auth set --cookie 'SESSDATA=...; bili_jct=...; DedeUserID=...'"
        )


@auth_app.command("set")
def auth_set(
    ctx: typer.Context,
    cookie: Optional[str] = typer.Option(
        None, "--cookie", "-c", help="浏览器 Cookie 整串，如 SESSDATA=..; bili_jct=.."
    ),
    sessdata: Optional[str] = typer.Option(None, "--sessdata"),
    bili_jct: Optional[str] = typer.Option(None, "--bili-jct"),
    buvid3: Optional[str] = typer.Option(None, "--buvid3"),
    dedeuserid: Optional[str] = typer.Option(None, "--dedeuserid"),
    file: Optional[Path] = typer.Option(
        None, "--file", "-f", help="Netscape cookies.txt 或纯文本 cookie 文件"
    ),
):
    """手动设置 Cookie（浏览器 F12 → Application → Cookies）."""
    from bilinote.bilibili.auth import (
        cookies_to_cred_fields,
        parse_cookie_header,
        parse_netscape_cookies,
        save_credential_to_env,
    )

    fields = {"sessdata": "", "bili_jct": "", "buvid3": "", "dedeuserid": ""}
    if file:
        text = file.read_text(encoding="utf-8", errors="ignore")
        if "SESSDATA" in text and "\t" in text:
            raw = parse_netscape_cookies(text)
        else:
            raw = parse_cookie_header(text)
        fields.update(cookies_to_cred_fields(raw))
    if cookie:
        fields.update(cookies_to_cred_fields(parse_cookie_header(cookie)))
    if sessdata:
        fields["sessdata"] = sessdata
    if bili_jct:
        fields["bili_jct"] = bili_jct
    if buvid3:
        fields["buvid3"] = buvid3
    if dedeuserid:
        fields["dedeuserid"] = dedeuserid

    if not fields["sessdata"]:
        console.print(
            "[red]缺少 SESSDATA[/red]\n"
            "示例:\n"
            "  python -m bilinote auth set --cookie 'SESSDATA=xxx; bili_jct=yyy; DedeUserID=123; buvid3=zzz'"
        )
        raise typer.Exit(1)

    path = save_credential_to_env(
        sessdata=fields["sessdata"],
        bili_jct=fields.get("bili_jct", ""),
        buvid3=fields.get("buvid3", ""),
        dedeuserid=fields.get("dedeuserid", ""),
    )
    console.print(f"[green]已写入[/green] {path}")
    from dotenv import load_dotenv
    from bilinote.config import PROJECT_ROOT

    load_dotenv(PROJECT_ROOT / ".env", override=True)
    cfg = _cfg(ctx.obj.get("config_path"))
    info = BiliClient(cfg).get_self()
    if info:
        console.print(f"[green]登录有效[/green]: {info.get('name')} mid={info.get('mid')}")
    else:
        console.print("[yellow]已保存，但用户信息校验失败（Cookie 可能无效/过期）[/yellow]")


@auth_app.command("logout")
def auth_logout():
    """清除本地保存的 B 站 Cookie."""
    from bilinote.bilibili.auth import clear_credential_env

    path = clear_credential_env()
    console.print(f"已清除 Cookie → {path}")


# ── profile ───────────────────────────────────────────
profile_app = typer.Typer(help="用户画像")
app.add_typer(profile_app, name="profile")


@profile_app.command("show")
def profile_show(ctx: typer.Context):
    cfg = _cfg(ctx.obj.get("config_path"))
    p = cfg.profile
    console.print_json(data=p.model_dump())


@profile_app.command("set-tag")
def profile_set_tag(
    ctx: typer.Context,
    name: str = typer.Argument(...),
    weight: float = typer.Argument(3.0),
):
    cfg = _cfg(ctx.obj.get("config_path"))
    cfg.profile.tags[name] = weight
    path = save_profile_section(cfg.profile)
    console.print(f"已设置标签 {name}={weight} → {path}")


@profile_app.command("add-keyword")
def profile_add_kw(ctx: typer.Context, keyword: str = typer.Argument(...)):
    cfg = _cfg(ctx.obj.get("config_path"))
    if keyword not in cfg.profile.keywords:
        cfg.profile.keywords.append(keyword)
    path = save_profile_section(cfg.profile)
    console.print(f"已添加关键词 {keyword} → {path}")


# ── search / recommend ────────────────────────────────
@app.command("search")
def search_cmd(
    ctx: typer.Context,
    keyword: str = typer.Argument(...),
    page: int = typer.Option(1, "--page", "-p"),
    limit: int = typer.Option(10, "--limit", "-n"),
    add: bool = typer.Option(False, "--add", help="结果全部入库"),
):
    """搜索 B 站视频."""
    cfg = _cfg(ctx.obj.get("config_path"))
    client = BiliClient(cfg)
    items = client.search_videos(keyword, page=page, page_size=limit)
    table = Table(title=f"搜索: {keyword}")
    table.add_column("BV")
    table.add_column("标题")
    table.add_column("UP")
    table.add_column("播放")
    for v in items:
        table.add_row(v.bvid, v.title[:40], v.owner_name, str(v.view))
    console.print(table)
    if add and items:
        wh = _wh(cfg)
        for v in items:
            v.source = VideoSource.SEARCH
            wh.add(v)
        console.print(f"[green]已入库 {len(items)} 条[/green]")


@app.command("recommend")
def recommend_cmd(
    ctx: typer.Context,
    top_k: int = typer.Option(None, "--top", "-k"),
    add: bool = typer.Option(False, "--add", help="推荐结果入库"),
):
    """基于画像推荐."""
    cfg = _cfg(ctx.obj.get("config_path"))
    wh = _wh(cfg)
    engine = RecommendEngine(cfg)
    items = engine.recommend(exclude_bvids=wh.all_bvids(), top_k=top_k)
    table = Table(title="推荐结果")
    table.add_column("分数")
    table.add_column("BV")
    table.add_column("标题")
    table.add_column("理由")
    for it in items:
        table.add_row(
            f"{it.score:.3f}",
            it.video.bvid,
            it.video.title[:36],
            "; ".join(it.reasons[:2])[:50],
        )
    console.print(table)
    if add and items:
        for it in items:
            it.video.source = VideoSource.RECOMMEND
            it.video.score = it.score
            it.video.extra = {**(it.video.extra or {}), "reasons": it.reasons, "breakdown": it.breakdown}
            wh.add(it.video)
        console.print(f"[green]已入库 {len(items)} 条[/green]")


# ── sync ──────────────────────────────────────────────
sync_app = typer.Typer(help="同步历史/收藏")
app.add_typer(sync_app, name="sync")


@sync_app.command("history")
def sync_history(
    ctx: typer.Context,
    pages: int = typer.Option(3, "--pages", help="拉取页数"),
    page_size: int = typer.Option(20, "--page-size", help="每页条数"),
    add_all: bool = typer.Option(False, "--add-all", help="全部入库"),
    add: Optional[str] = typer.Option(
        None,
        "--add",
        help="按序号入库，如 1,3,5 或 1-10",
    ),
    learn: bool = typer.Option(True, "--learn/--no-learn"),
):
    """读取观看历史（需登录）."""
    cfg = _cfg(ctx.obj.get("config_path"))
    client = BiliClient(cfg)
    try:
        items = client.get_history(page_size=page_size, max_pages=pages)
    except Exception as e:
        console.print(f"[red]获取历史失败: {e}[/red]")
        raise typer.Exit(1)

    table = Table(title=f"历史记录 ({len(items)})")
    table.add_column("#", style="cyan")
    table.add_column("BV")
    table.add_column("UP")
    table.add_column("标题")
    for i, v in enumerate(items, 1):
        table.add_row(str(i), v.bvid, (v.owner_name or "")[:12], v.title[:44])
    console.print(table)

    if add or add_all:
        selected = items if add_all else _select_by_spec(items, add or "")
        if selected:
            n = _wh(cfg).add_batch(selected)
            console.print(f"[green]已入库 {n} 条[/green]")
        else:
            console.print("[yellow]未选中任何视频[/yellow]")

    if learn and cfg.profile.auto_learn and items:
        apply_learn(cfg.profile, items, cfg.recommend, kind="history")
        path = save_profile_section(cfg.profile)
        console.print(f"已从历史学习画像 → {path}")


def _select_by_spec(items: list[VideoMeta], spec: str) -> list[VideoMeta]:
    """解析 1,3,5 或 1-5 或 BV 号列表."""
    if not spec:
        return []
    selected: list[VideoMeta] = []
    seen: set[str] = set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if part.upper().startswith("BV"):
            for v in items:
                if v.bvid == part and v.bvid not in seen:
                    selected.append(v)
                    seen.add(v.bvid)
            continue
        if "-" in part:
            try:
                a, b = part.split("-", 1)
                lo, hi = int(a), int(b)
            except ValueError:
                continue
            for i in range(lo, hi + 1):
                if 1 <= i <= len(items):
                    v = items[i - 1]
                    if v.bvid not in seen:
                        selected.append(v)
                        seen.add(v.bvid)
            continue
        try:
            i = int(part)
            if 1 <= i <= len(items):
                v = items[i - 1]
                if v.bvid not in seen:
                    selected.append(v)
                    seen.add(v.bvid)
        except ValueError:
            continue
    return selected


@sync_app.command("favorites")
def sync_favorites(
    ctx: typer.Context,
    folder: Optional[int] = typer.Option(
        None, "--folder", "-f", help="收藏夹 media_id；省略则列出全部夹"
    ),
    pages: int = typer.Option(5, "--pages", help="每个收藏夹最多拉几页"),
    add_all: bool = typer.Option(False, "--add-all", help="将选中夹内视频全部入库"),
    add: Optional[str] = typer.Option(
        None, "--add", help="按序号入库，如 1,3 或 1-10（需配合 --folder）"
    ),
    list_only: bool = typer.Option(False, "--list-only", help="只列收藏夹，不拉视频"),
    learn: bool = typer.Option(True, "--learn/--no-learn"),
):
    """读取收藏夹列表与内容（需登录）."""
    cfg = _cfg(ctx.obj.get("config_path"))
    client = BiliClient(cfg)
    try:
        folders = client.list_favorite_folders()
    except Exception as e:
        console.print(f"[red]获取收藏夹失败: {e}[/red]")
        raise typer.Exit(1)

    if not folders:
        console.print("无收藏夹")
        raise typer.Exit(0)

    table = Table(title="收藏夹")
    table.add_column("#", style="cyan")
    table.add_column("media_id")
    table.add_column("标题")
    table.add_column("数量")
    for i, f in enumerate(folders, 1):
        table.add_row(str(i), str(f.media_id), f.title, str(f.media_count))
    console.print(table)

    if list_only:
        console.print(
            "指定夹内容: python -m bilinote sync favorites --folder <media_id>"
        )
        return

    targets = [folder] if folder else [f.media_id for f in folders]
    all_videos: list[VideoMeta] = []
    for mid in targets:
        try:
            vids = client.list_favorite_videos(mid, max_pages=pages)
        except Exception as e:
            console.print(f"[yellow]收藏夹 {mid} 失败: {e}[/yellow]")
            continue
        all_videos.extend(vids)
        fname = next((f.title for f in folders if f.media_id == mid), str(mid))
        console.print(f"\n[bold]{fname}[/bold] ({mid}): {len(vids)} 个视频")
        vt = Table()
        vt.add_column("#")
        vt.add_column("BV")
        vt.add_column("标题")
        for i, v in enumerate(vids, 1):
            vt.add_row(str(i), v.bvid, v.title[:48])
        console.print(vt)

        if add and folder == mid:
            selected = _select_by_spec(vids, add)
            if selected:
                n = _wh(cfg).add_batch(selected)
                console.print(f"[green]已入库 {n} 条[/green]")

    if add_all and all_videos:
        n = _wh(cfg).add_batch(all_videos)
        console.print(f"[green]已入库 {n} 条[/green]")

    if learn and cfg.profile.auto_learn and all_videos:
        apply_learn(cfg.profile, all_videos, cfg.recommend, kind="favorite")
        path = save_profile_section(cfg.profile)
        console.print(f"已从收藏学习画像 → {path}")


# ── warehouse ─────────────────────────────────────────
wh_app = typer.Typer(help="视频仓库")
app.add_typer(wh_app, name="warehouse")


@wh_app.command("list")
def wh_list(
    ctx: typer.Context,
    status: Optional[str] = typer.Option(None),
    source: Optional[str] = typer.Option(None),
    q: Optional[str] = typer.Option(None, "--q"),
    limit: int = typer.Option(50, "--limit", "-n"),
):
    cfg = _cfg(ctx.obj.get("config_path"))
    wh = _wh(cfg)
    items = wh.list(status=status, source=source, q=q, limit=limit)
    table = Table(title=f"仓库 ({wh.count()} total, showing {len(items)})")
    table.add_column("BV")
    table.add_column("状态")
    table.add_column("来源")
    table.add_column("标题")
    for v in items:
        table.add_row(v.bvid, v.status.value, v.source.value, v.title[:40])
    console.print(table)


@wh_app.command("add")
def wh_add(
    ctx: typer.Context,
    bvid: str = typer.Argument(..., help="BVxxxx 或链接"),
):
    cfg = _cfg(ctx.obj.get("config_path"))
    client = BiliClient(cfg)
    bvid = parse_bvid(bvid) or bvid
    try:
        meta = client.get_video(bvid)
    except Exception as e:
        console.print(f"[yellow]拉取详情失败，仅登记 BV: {e}[/yellow]")
        meta = VideoMeta(bvid=bvid, title=bvid, source=VideoSource.MANUAL)
    meta.source = VideoSource.MANUAL
    meta.status = VideoStatus.IN_WAREHOUSE
    _wh(cfg).add(meta)
    console.print(f"[green]已入库[/green] {meta.bvid} {meta.title}")


@wh_app.command("show")
def wh_show(ctx: typer.Context, bvid: str = typer.Argument(...)):
    cfg = _cfg(ctx.obj.get("config_path"))
    bvid = parse_bvid(bvid) or bvid
    meta = _wh(cfg).get(bvid)
    if not meta:
        console.print("[red]不存在[/red]")
        raise typer.Exit(1)
    console.print_json(data=meta.model_dump(mode="json"))


@wh_app.command("set-path")
def wh_set_path(
    ctx: typer.Context,
    bvid: str = typer.Argument(...),
    audio: Optional[Path] = typer.Option(None, "--audio"),
    video: Optional[Path] = typer.Option(None, "--video"),
):
    cfg = _cfg(ctx.obj.get("config_path"))
    bvid = parse_bvid(bvid) or bvid
    meta = _wh(cfg).update_paths(
        bvid,
        video=str(video) if video else None,
        audio=str(audio) if audio else None,
    )
    if not meta:
        console.print("[red]视频不在仓库，请先 warehouse add[/red]")
        raise typer.Exit(1)
    console.print(f"已更新路径: audio={meta.local_audio_path} video={meta.local_video_path}")


@wh_app.command("remove")
def wh_remove(ctx: typer.Context, bvid: str = typer.Argument(...)):
    cfg = _cfg(ctx.obj.get("config_path"))
    bvid = parse_bvid(bvid) or bvid
    ok = _wh(cfg).remove(bvid)
    console.print("已删除" if ok else "不存在")


# ── media ─────────────────────────────────────────────
@app.command("doctor")
def doctor_cmd(ctx: typer.Context):
    """检查 ffmpeg / yt-dlp / ASR / Cookie."""
    cfg = _cfg(ctx.obj.get("config_path"))
    info = MediaPipeline(cfg).doctor()
    for k, v in info.items():
        console.print(f"{k}: {v}")


@app.command("fetch-audio")
def fetch_audio_cmd(ctx: typer.Context, bvid: str = typer.Argument(...)):
    """仅下载音频到 data/audio."""
    cfg = _cfg(ctx.obj.get("config_path"))
    path = MediaPipeline(cfg).fetch_audio_only(bvid)
    console.print(f"[green]音频已保存[/green] {path}")


@app.command("transcribe")
def transcribe_cmd(
    ctx: typer.Context,
    bvid: str = typer.Argument(...),
    local: Optional[Path] = typer.Option(None, "--local", help="本地音视频路径"),
    engine: Optional[str] = typer.Option(None, "--engine"),
    model: Optional[str] = typer.Option(None, "--model"),
    skip_subtitle: bool = typer.Option(False, "--skip-subtitle"),
):
    """字幕优先，否则下载音频并 ASR."""
    cfg = _cfg(ctx.obj.get("config_path"))
    with console.status("转写中..."):
        tr = MediaPipeline(cfg).transcribe(
            bvid,
            local_path=str(local) if local else None,
            engine=engine,
            model=model,
            skip_subtitle=skip_subtitle,
        )
    console.print(f"[green]完成[/green] engine={tr.engine} source={tr.source}")
    console.print(f"文稿: {cfg.transcript_dir / (parse_bvid(bvid) or bvid)}.json")
    preview = tr.full_text[:400].replace("\n", " ")
    console.print(preview + ("..." if len(tr.full_text) > 400 else ""))


@app.command("note")
def note_cmd(
    ctx: typer.Context,
    bvid: str = typer.Argument(...),
    style: Optional[str] = typer.Option(None, "--style"),
):
    """根据文稿生成 AI 笔记."""
    cfg = _cfg(ctx.obj.get("config_path"))
    bvid = parse_bvid(bvid) or bvid
    with console.status("整理笔记..."):
        doc = NoteOrganizer(cfg).organize(bvid, style=style)
    path = cfg.notes_dir / f"{bvid}.md"
    console.print(f"[green]笔记已生成[/green] {path}")
    console.print(doc.content_md[:500])


@app.command("web")
def web_cmd(
    ctx: typer.Context,
    host: Optional[str] = typer.Option(None),
    port: Optional[int] = typer.Option(None),
):
    """启动本地 Web UI."""
    import uvicorn

    from bilinote.web.app import create_app

    cfg = _cfg(ctx.obj.get("config_path"))
    h = host or cfg.web.host
    p = port or cfg.web.port
    console.print(f"Open http://{h}:{p}")
    uvicorn.run(create_app(cfg), host=h, port=p, log_level="info")


if __name__ == "__main__":
    app()
