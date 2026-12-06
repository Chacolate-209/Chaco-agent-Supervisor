"""Popup list to switch / create notes."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from floatmd.services.notes_store import NoteMeta


class NoteSwitcherPopup(QWidget):
    note_chosen = Signal(str)
    external_chosen = Signal(str)
    create_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent, Qt.WindowType.Popup)
        self.setObjectName("noteSwitcherPopup")
        self.setMinimumWidth(260)
        self.setMaximumHeight(360)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        row = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索")
        self.search.textChanged.connect(self._filter)
        row.addWidget(self.search)
        self.new_btn = QPushButton("新建")
        self.new_btn.clicked.connect(self.create_requested.emit)
        row.addWidget(self.new_btn)
        layout.addLayout(row)

        self.list = QListWidget()
        self.list.itemActivated.connect(self._activate)
        self.list.itemClicked.connect(self._activate)
        layout.addWidget(self.list)

        self._all: list[dict[str, str]] = []
        self.setStyleSheet(
            """
            #noteSwitcherPopup {
                background: #2a2a2c;
                border: 1px solid #3c3c3c;
                border-radius: 8px;
            }
            QLineEdit, QPushButton, QListWidget {
                background: #1e1e1e;
                color: #cccccc;
                border: 1px solid #3c3c3c;
                border-radius: 5px;
                padding: 5px 8px;
                font-size: 12px;
            }
            QPushButton { background: #0e639c; border: none; color: #fff; }
            QPushButton:hover { background: #1177bb; }
            QListWidget::item { padding: 4px 6px; }
            QListWidget::item:selected { background: #0e639c; }
            QListWidget::item:hover { background: #333336; }
            """
        )

    def set_notes(self, notes: list[NoteMeta], current: str | None = None) -> None:
        self.set_sources(notes, warehouse_root=None, current=current)

    def set_sources(
        self,
        notes: list[NoteMeta],
        *,
        warehouse_root: Path | None,
        current: str | None = None,
        current_external: Path | None = None,
    ) -> None:
        rows: list[dict[str, str]] = [
            {
                "kind": "note",
                "value": meta.name,
                "title": meta.title,
                "subtitle": f"笔记 · {meta.name}",
            }
            for meta in notes
        ]
        root = Path(warehouse_root).resolve() if warehouse_root else None
        if root is not None and root.exists():
            ignored = {".git", ".trash", "_internal", "agent", "teamwork", "projects"}
            candidates: list[Path] = []
            try:
                for current, dir_names, file_names in os.walk(root):
                    dir_names[:] = [
                        name for name in dir_names
                        if name not in ignored and not name.startswith(".chaco_agent_")
                    ]
                    current_path = Path(current)
                    try:
                        current_relative = current_path.resolve().relative_to(root)
                    except (OSError, ValueError):
                        continue
                    if current_relative.parts and current_relative.parts[0] == "notes":
                        dir_names[:] = []
                        continue
                    for file_name in file_names:
                        if len(candidates) >= 800:
                            break
                        path = current_path / file_name
                        if path.suffix.lower() in {".md", ".markdown", ".txt"}:
                            candidates.append(path.resolve())
                    if len(candidates) >= 800:
                        break
            except OSError:
                candidates = []
            candidates.sort(key=lambda path: path.stat().st_mtime if path.exists() else 0, reverse=True)
            for path in candidates:
                try:
                    relative_text = path.relative_to(root).as_posix()
                except ValueError:
                    relative_text = str(path)
                rows.append(
                    {
                        "kind": "warehouse",
                        "value": str(path),
                        "title": path.stem,
                        "subtitle": f"仓库 · {relative_text}",
                    }
                )
        self._all = rows
        self._filter(self.search.text())
        current_external_text = str(current_external.resolve()) if current_external else ""
        if current or current_external_text:
            for i in range(self.list.count()):
                item = self.list.item(i)
                data = item.data(Qt.ItemDataRole.UserRole) if item else None
                if item and isinstance(data, tuple) and (
                    (data[0] == "note" and data[1] == current)
                    or (data[0] == "warehouse" and data[1] == current_external_text)
                ):
                    self.list.setCurrentItem(item)
                    break

    def _filter(self, text: str = "") -> None:
        q = (text or "").strip().lower()
        self.list.clear()
        for row in self._all:
            hay = f"{row.get('title', '')} {row.get('subtitle', '')}".lower()
            if q and q not in hay:
                continue
            item = QListWidgetItem(f"{row.get('title', '')}\n{row.get('subtitle', '')}")
            item.setData(Qt.ItemDataRole.UserRole, (row.get("kind", "note"), row.get("value", "")))
            self.list.addItem(item)

    def _activate(self, item: QListWidgetItem) -> None:
        data = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(data, tuple) and len(data) == 2 and data[1]:
            if data[0] == "warehouse":
                self.external_chosen.emit(str(data[1]))
            else:
                self.note_chosen.emit(str(data[1]))
            self.hide()

    def popup_at(self, global_pos) -> None:  # noqa: ANN001
        self.adjustSize()
        self.move(global_pos)
        self.show()
        self.search.setFocus()
        self.raise_()
