"""FloatMD application entrypoint."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QSharedMemory, QTimer
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMessageBox, QSystemTrayIcon

from floatmd.services.chaco_bridge import apply_host_env
from floatmd.services.config import AppConfig
from floatmd.ui.fonts import apply_app_font
from floatmd.ui.main_window import MainWindow
from floatmd.ui.tray import AppTray, make_app_icon


SINGLE_INSTANCE_KEY = "FloatMD-single-instance-v1"
SINGLE_INSTANCE_SERVER = "FloatMD-control-v1"


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="floatmd", add_help=True)
    parser.add_argument(
        "--notes-dir",
        type=str,
        default="",
        help="Override notes directory (also via FLOATMD_NOTES_DIR)",
    )
    parser.add_argument(
        "--open",
        type=str,
        default="",
        help="Open a note basename under the notes directory (e.g. foo.md)",
    )
    parser.add_argument(
        "--open-path",
        type=str,
        default="",
        help="Open an absolute/relative Markdown file path for in-place edit",
    )
    return parser.parse_args(argv[1:])


def _acquire_single_instance() -> QSharedMemory | None:
    """Return shared memory segment if we are the primary instance, else None."""
    mem = QSharedMemory(SINGLE_INSTANCE_KEY)
    if mem.attach():
        # Another instance holds the segment
        mem.detach()
        return None
    if not mem.create(1):
        # Stale segment from crash — try again
        mem.attach()
        mem.detach()
        if not mem.create(1):
            return None
    return mem


def _request_running_instance(open_path: str = "") -> bool:
    """Ask the running FloatMD process to reveal itself or open one document."""
    socket = QLocalSocket()
    socket.connectToServer(SINGLE_INSTANCE_SERVER)
    if not socket.waitForConnected(700):
        return False
    payload = {"command": "open" if open_path else "show", "path": str(open_path or "")}
    socket.write(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
    socket.flush()
    socket.waitForBytesWritten(700)
    socket.disconnectFromServer()
    return True


def _start_instance_control_server(window: MainWindow) -> QLocalServer:
    """Expose the minimal single-instance action used by Worker launches."""
    # A prior crash can leave the named-pipe entry behind.  We only remove it
    # after owning the shared-memory lock, so a live instance is never touched.
    QLocalServer.removeServer(SINGLE_INSTANCE_SERVER)
    server = QLocalServer()

    def show_window() -> None:
        window.show_from_tray()
        window.raise_()
        window.activateWindow()

    def on_connection() -> None:
        socket = server.nextPendingConnection()
        if socket is None:
            return

        def receive_command() -> None:
            command = bytes(socket.readAll()).decode("utf-8", errors="ignore").strip()
            try:
                payload = json.loads(command)
            except (TypeError, ValueError):
                payload = {"command": command}
            if str(payload.get("command") or "") == "open" and str(payload.get("path") or "").strip():
                window.open_absolute_path(Path(str(payload.get("path"))).expanduser())
            show_window()
            socket.disconnectFromServer()
            socket.deleteLater()

        socket.readyRead.connect(receive_command)

    server.newConnection.connect(on_connection)
    if not server.listen(SINGLE_INSTANCE_SERVER):
        raise RuntimeError("FloatMD control server could not start")
    return server


def _ensure_webengine_flags() -> None:
    """Chromium refuses to start as root without --no-sandbox (dev / CI)."""
    import os

    flags = os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "")
    extras: list[str] = []
    if hasattr(os, "geteuid") and os.geteuid() == 0 and "--no-sandbox" not in flags:
        extras.append("--no-sandbox")
    if "--disable-gpu" not in flags and sys.platform.startswith("linux"):
        # Avoid noisy Vulkan init failures on minimal Linux desktops.
        extras.append("--disable-gpu")
    if extras:
        os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = (flags + " " + " ".join(extras)).strip()


def _profile_setting(name: str) -> str:
    """Private opt-in diagnostic hook; normal launches never enter this path."""
    return str(os.environ.get(name, "") or "").strip().lower()


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    args = _parse_args(argv)
    if str(args.notes_dir or "").strip():
        import os

        os.environ["FLOATMD_NOTES_DIR"] = str(Path(args.notes_dir).expanduser())

    _ensure_webengine_flags()
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )

    app = QApplication(argv)
    app.setApplicationName("FloatMD")
    app.setOrganizationName("FloatMD")
    app.setWindowIcon(make_app_icon())
    app.setQuitOnLastWindowClosed(False)
    family = apply_app_font(app)
    print(f"[FloatMD] UI font: {family}", flush=True)

    shared = _acquire_single_instance()
    if shared is None:
        # Worker calls FloatMD repeatedly.  A second invocation is not an
        # error: it means bring the existing reader back to the foreground.
        _request_running_instance(str(args.open_path or "").strip())
        return 0

    # Keep reference so segment lives for process lifetime
    app._floatmd_shared = shared  # type: ignore[attr-defined]

    if not QSystemTrayIcon.isSystemTrayAvailable():
        QMessageBox.warning(
            None,
            "FloatMD",
            "系统托盘不可用。窗口关闭时将直接退出。",
        )
        app.setQuitOnLastWindowClosed(True)

    config = AppConfig()
    applied = apply_host_env(config)
    if applied:
        print(f"[FloatMD] host bridge: {applied}", flush=True)

    open_name = str(args.open or "").strip()
    open_path = str(args.open_path or "").strip()
    # FloatMD is now a standalone Markdown reader/editor. The Worker desktop
    # panel owns all always-on-top controls and launches this window on demand.
    window = MainWindow(config)
    if open_path:
        window.open_absolute_path(Path(open_path).expanduser())
    elif open_name:
        window.open_note(open_name if open_name.endswith(".md") else f"{open_name}.md")
    tray = AppTray(window, window_only=True)
    tray.show()
    app._floatmd_tray = tray  # type: ignore[attr-defined]
    app._floatmd_window = window  # type: ignore[attr-defined]
    app._floatmd_control = _start_instance_control_server(window)  # type: ignore[attr-defined]
    window.show_from_tray()

    # Opt-in performance profiling for development.  It deliberately uses an
    # environment variable rather than a visible product preference, and exits
    # itself so the measurement helper never needs to kill a user process.
    profile_stage = _profile_setting("FLOATMD_PROFILE_STAGE")
    if profile_stage == "preview":
        window._on_mode("display")
    try:
        profile_exit_ms = int(_profile_setting("FLOATMD_PROFILE_EXIT_MS") or "0")
    except ValueError:
        profile_exit_ms = 0
    if profile_exit_ms > 0:
        def finish_profile() -> None:
            # QSystemTrayIcon can otherwise keep a hidden Qt process around on
            # Windows after the event loop has been asked to quit.
            tray.hide()
            window.prepare_quit()
            window.close()
            app.exit(0)

        QTimer.singleShot(profile_exit_ms, finish_profile)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
