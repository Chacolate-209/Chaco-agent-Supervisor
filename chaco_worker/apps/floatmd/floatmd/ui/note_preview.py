"""Beautified Markdown preview via QWebEngineView (local assets)."""

from __future__ import annotations

import json
from html import escape
from pathlib import Path

import markdown
from PySide6.QtCore import QUrl, Signal, Slot
from PySide6.QtWidgets import QTextBrowser, QVBoxLayout, QWidget

PREVIEW_DIR = Path(__file__).resolve().parent.parent / "resources" / "preview"
SHELL_HTML = PREVIEW_DIR / "shell.html"

_READER_CSS = """
body { margin: 0; padding: 20px 22px 28px; background: #fffefa; color: #252a2d;
       font-family: 'Microsoft YaHei UI', 'Segoe UI', sans-serif; line-height: 1.7; }
h1, h2, h3 { color: #204a59; margin: 1.1em 0 .45em; }
h1 { border-bottom: 1px solid #d7ddd9; padding-bottom: .3em; }
a { color: #18758b; } blockquote { margin: 1em 0; padding: .35em 1em;
  border-left: 3px solid #64aaa2; color: #546064; background: #f1f5f3; }
code { color: #8b5221; background: #f3f1eb; padding: 1px 4px; border-radius: 3px; }
pre { padding: 12px; color: #273437; background: #f5f5f1; border: 1px solid #dadfd9; white-space: pre-wrap; }
table { border-collapse: collapse; } th, td { border: 1px solid #cfd7d2; padding: 6px 9px; }
th { background: #edf3f0; } img { max-width: 100%; } hr { border: 0; border-top: 1px solid #d7ddd9; }
"""


def _render_markdown(text: str) -> str:
    """Use Qt-native HTML instead of creating a heavy Chromium process."""
    try:
        body = markdown.markdown(text, extensions=["extra", "sane_lists", "nl2br"], output_format="html5")
    except Exception:
        body = f"<pre>{escape(text)}</pre>"
    return f"<!doctype html><html><head><meta charset='utf-8'><style>{_READER_CSS}</style></head><body>{body}</body></html>"


def webengine_available() -> bool:
    try:
        from PySide6.QtWebEngineWidgets import QWebEngineView  # noqa: F401

        return True
    except Exception:
        return False


class NotePreview(QWidget):
    """Display-mode pane. Uses WebEngine when available; otherwise a plain fallback."""

    ready = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("notePreview")
        self._pending: str | None = None
        self._page_ready = False
        self._view = None
        self._native_reader = True

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # QWebEngine creates a Chromium subprocess on the first click of
        # "阅读". It can hang indefinitely on some Windows WebView setups;
        # QTextBrowser is immediate and sufficient for normal Markdown use.
        if False and webengine_available() and SHELL_HTML.is_file():
            from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
            from PySide6.QtWebEngineWidgets import QWebEngineView

            self._view = QWebEngineView(self)
            page = QWebEnginePage(self._view)
            settings = page.settings()
            settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True)
            settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled, True)
            settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False)
            self._view.setPage(page)
            self._view.loadFinished.connect(self._on_load_finished)
            layout.addWidget(self._view)
            self._view.load(QUrl.fromLocalFile(str(SHELL_HTML.resolve())))
        else:
            self._view = QTextBrowser(self)
            self._view.setOpenExternalLinks(True)
            self._view.setReadOnly(True)
            self._view.setStyleSheet("QTextBrowser { border: 0; background: #fffefa; }")
            layout.addWidget(self._view)
            self._page_ready = True

    def set_markdown(self, text: str) -> None:
        self._pending = text
        if self._view is None:
            return
        if self._native_reader:
            self._view.setHtml(_render_markdown(text))
            return
        if not self._page_ready:
            return
        self._push(text)

    def _push(self, text: str) -> None:
        assert self._view is not None
        payload = json.dumps(text, ensure_ascii=False)
        js = f"window.setMarkdown && window.setMarkdown({payload});"
        self._view.page().runJavaScript(js)

    @Slot(bool)
    def _on_load_finished(self, ok: bool) -> None:
        if not ok or self._view is None:
            return

        def _check(ready: object) -> None:
            self._page_ready = bool(ready)
            self.ready.emit()
            if self._pending is not None and self._page_ready:
                self._push(self._pending)

        self._view.page().runJavaScript(
            "!!(window.__floatmd_ready && window.setMarkdown)",
            _check,
        )
