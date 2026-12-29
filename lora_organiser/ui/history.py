"""Workspace history and shared before/after file inspection."""
from __future__ import annotations

import re
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path

from PySide6.QtCore import Qt, Signal, QSize
from PySide6.QtGui import QColor, QTextCursor
from PySide6.QtWidgets import (
    QHBoxLayout, QListWidget, QListWidgetItem, QPlainTextEdit, QSizePolicy, QTextEdit, QVBoxLayout, QWidget,
)

from ..history import Preview
from .accents import Heading, glyph, line, text_label
from .motion import ActionButton, Combo
from .theme import colors, icon
from .widgets import Surface


class Comparison(QWidget):
    """Show actual plain text, including whitespace, with word-level change highlights."""

    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.choices = Combo()
        self.choices.setAccessibleName("Affected files")
        self.choices.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        layout.addWidget(self.choices)
        self.rows = []
        self.headings, self.panes = [], []
        columns = QHBoxLayout()
        for name in ("Before", "After"):
            group = QVBoxLayout()
            heading = text_label(name, "Strong")
            self.headings.append(heading)
            group.addWidget(heading)
            pane = QPlainTextEdit()
            pane.setAccessibleName(name)
            pane.setReadOnly(True)
            pane.setMinimumHeight(76)
            self.panes.append(pane)
            group.addWidget(pane, 1)
            columns.addLayout(group, 1)
        layout.addLayout(columns, 1)
        self.choices.currentIndexChanged.connect(self._show)

    def set_rows(self, rows: list[Preview], paths=False):
        self.rows = rows
        self.paths = paths
        self.choices.blockSignals(True)
        self.choices.clear()
        self.choices.addItems([row.name + (f"   ·   {row.reason}" if row.reason else "") for row in rows])
        self.choices.blockSignals(False)
        self.setVisible(bool(rows))
        self._show(0)

    def _show(self, index):
        if not self.rows or index < 0:
            return
        row = self.rows[index]
        self.choices.setToolTip(self.choices.itemData(index, Qt.ItemDataRole.ToolTipRole) or self.choices.currentText())
        texts = tuple(text.replace("\r\n", "\n").replace("\r", "\n") if text is not None else None
                      for text in (row.before, row.after))
        labels = ("Original path", "Current path") if self.paths else ("Before", "After")
        for i, text in enumerate(texts):
            pane = self.panes[i]
            self.headings[i].setText(labels[i])
            pane.setAccessibleName(labels[i])
            pane.setPlainText(text or "")
            pane.setPlaceholderText((row.reason or "No caption file") if text is None else "Empty caption")
            pane.setExtraSelections([])
        if self.paths or row.before == row.after:
            return
        parts = [re.findall(r"\s+|\w+|[^\w\s]+", text or "") for text in texts]
        # Qt cursor offsets count UTF-16 units, including surrogate pairs.
        offsets = []
        for words in parts:
            positions = [0]
            for word in words:
                positions.append(positions[-1] + len(word.encode("utf-16-le")) // 2)
            offsets.append(positions)
        spans = [[], []]
        for op, i, j, k, end in SequenceMatcher(None, *parts).get_opcodes():
            if op == "equal":
                continue
            for side, (a, b) in enumerate(((i, j), (k, end))):
                if a == b:
                    continue
                selection = QTextEdit.ExtraSelection()
                selection.cursor = self.panes[side].textCursor()
                selection.cursor.setPosition(offsets[side][a])
                selection.cursor.setPosition(offsets[side][b], QTextCursor.MoveMode.KeepAnchor)
                highlight = QColor(colors(self)["success" if side else "danger"])
                highlight.setAlpha(64)
                selection.format.setBackground(highlight)
                spans[side].append(selection)
        for pane, selections in zip(self.panes, spans):
            pane.setExtraSelections(selections)


TITLES = {"trash": "Moved to trash", "rename": "Sequential rename",
          "save_caption": "Caption edit", "caption_batch": "Batch caption edit"}


class HistoryPage(QWidget):
    restore_requested = Signal(str)

    def __init__(self, repository):
        super().__init__()
        self.repository = repository
        self.token = None
        self.busy = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(16)
        layout.addWidget(Heading("activity", "History & Trash",
                                 "Review changes and restore files in this workspace."))
        self.empty = Heading("stack", "No changes yet",
                             "Caption edits, renamed files and pairs moved to trash will appear here.", "violet")
        layout.addWidget(self.empty, 1, Qt.AlignmentFlag.AlignCenter)
        self.body = QWidget()
        layout.addWidget(self.body, 1)
        body = QHBoxLayout(self.body)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(14)
        self.events = QListWidget()
        self.events.setObjectName("Tasks")
        self.events.setAccessibleName("Workspace operations")
        self.events.setIconSize(QSize(22, 22))
        self.events.setMinimumWidth(240)
        self.events.setMaximumWidth(330)
        body.addWidget(self.events, 1)
        card = Surface()
        details = QVBoxLayout(card)
        details.setContentsMargins(18, 18, 18, 18)
        details.setSpacing(12)
        self.title = text_label("", "Heading")
        self.summary = text_label("")
        self.summary.setWordWrap(True)
        details.addWidget(self.title)
        details.addWidget(self.summary)
        details.addWidget(line())
        self.compare = Comparison()
        details.addWidget(self.compare, 1)
        self.note = text_label("", "Muted")
        self.note.setWordWrap(True)
        details.addWidget(self.note)
        self.restore = glyph(ActionButton("Review restore"), "refresh", "ink")
        self.restore.setProperty("primary", True)
        self.restore.clicked.connect(lambda: self.restore_requested.emit(self.token))
        details.addWidget(self.restore)
        body.addWidget(card, 2)
        self.events.currentRowChanged.connect(self._select)

    def reload(self, project):
        previous = self.token
        history = self.repository.list_history(project.id) if project else []
        self.events.blockSignals(True)
        self.events.clear()
        self.token = None
        selected = 0
        for index, event in enumerate(history):
            kind = event["operation_type"]
            title = TITLES.get(kind, kind)
            stamp = datetime.fromisoformat(event["created_at"]).astimezone().strftime("%b %d, %Y   %H:%M:%S")
            symbol = {"trash": "trash", "rename": "edit", "caption_batch": "stack"}.get(kind, "caption")
            if event["restored"]:
                stamp += "   ·   Undone"
                symbol = "check"
            row = QListWidgetItem(icon(symbol, colors(self)["primary"]), f"{title}\n{stamp}")
            row.setData(Qt.ItemDataRole.UserRole, event["token"])
            self.events.addItem(row)
            if event["token"] == previous:
                selected = index
        self.events.blockSignals(False)
        self.empty.setVisible(not history)
        self.body.setVisible(bool(history))
        if history:
            self.events.setCurrentRow(selected)

    def _select(self, index):
        if index < 0:
            return
        self.token = self.events.item(index).data(Qt.ItemDataRole.UserRole)
        entry = self.repository.history_entry(self.token)
        if not entry:
            self.token = None
            self.restore.setEnabled(False)
            return
        kind = entry["operation_type"]
        self.title.setText(TITLES[kind])
        moves = "moves" in entry
        if moves:
            rows = [Preview(Path(old).name, old, current) for old, current in entry["moves"]]
            images = sum(Path(row.before).suffix.lower() != ".txt" for row in rows)
            self.summary.setText(f"{images:,} images   ·   {len(rows) - images:,} captions")
        else:
            rows = [Preview(Path(row["image_path"]).name + "   ·   " + Path(row["target"]).name,
                            row["before_text"], row["after_text"]) for row in entry["edits"]]
            self.summary.setText("1 caption" if len(rows) == 1 else f"{len(rows):,} captions")
        self.compare.set_rows(rows, moves)
        if not moves:
            for i, row in enumerate(entry["edits"]):
                self.compare.choices.setItemData(i, row["target"], Qt.ItemDataRole.ToolTipRole)
            self.compare._show(0)
        self.undone = bool(entry.get("restored"))
        self.note.setText("This edit has already been undone." if self.undone else
                          "All files in this operation will be checked for conflicts before you confirm.")
        self.restore.setText("Review restore" if moves else "Review undo")
        self.set_busy(self.busy)

    def set_busy(self, busy):
        self.busy = busy
        self.restore.setEnabled(bool(self.token and not self.undone and not busy))
