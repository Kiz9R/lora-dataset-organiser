from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..domain import DatasetItem, ProjectConfig, ReadinessState, TaskSnapshot, TaskStatus
from .motion import Button
from .accents import Emblem, Heading, glyph
from .theme import colors, icon


def readiness_tone(label, state):
    tone = {
        ReadinessState.READY: "success", ReadinessState.BLOCKED: "danger",
        ReadinessState.NEEDS_REVIEW: "warning", ReadinessState.READY_WITH_WARNINGS: "warning",
    }.get(state, "")
    if tone != label.property("tone"):
        label.setProperty("tone", tone)
        label.style().unpolish(label)
        label.style().polish(label)


class Surface(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Surface")


class StatCard(Surface):
    def __init__(self, label: str, name: str, tone: str, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 14, 12, 14)
        layout.setSpacing(10)
        self.emblem = Emblem(name, tone, 46)
        layout.addWidget(self.emblem)
        copy = QVBoxLayout()
        copy.setSpacing(1)
        self.value = QLabel("—")
        self.value.setObjectName("Heading" if label == "Readiness" else "Title")
        self.value.setWordWrap(True)
        self.label = QLabel(label)
        self.label.setObjectName("Muted")
        self.label.setWordWrap(True)
        copy.addWidget(self.value)
        copy.addWidget(self.label)
        layout.addLayout(copy, 1)

    def set_state(self, state):
        readiness_tone(self.value, state)
        self.emblem.set_symbol("quality", self.value.property("tone") or "primary")

    def set_value(self, value: str | int) -> None:
        self.value.setText(str(value))


class PathLabel(QLabel):
    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setPen(self.palette().windowText().color())
        text = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideMiddle, self.width())
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignVCenter, text)


class DatasetContextBar(Surface):
    task_center_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Bar")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(24, 12, 22, 12)
        labels = QVBoxLayout()
        self.name_label = PathLabel("Local library")
        self.name_label.setObjectName("Heading")
        self.path_label = PathLabel("Stored on this device")
        self.path_label.setObjectName("Muted")
        for label in (self.name_label, self.path_label):
            label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        labels.addWidget(self.name_label)
        labels.addWidget(self.path_label)
        layout.addLayout(labels, 1)
        self.count_label = QLabel("0 images")
        self.count_label.setObjectName("Secondary")
        layout.addWidget(self.count_label)
        self.readiness_label = QLabel("Not checked")
        self.readiness_label.setObjectName("Badge")
        self.readiness_label.setFixedHeight(31)
        layout.setSpacing(12)
        labels.setSpacing(2)
        self.set_context(None, 0, None)
        layout.addWidget(self.readiness_label)
        self.task_button = glyph(Button("Tasks"), "activity", "primary")
        self.task_button.setFixedWidth(132)
        self.task_button.clicked.connect(self.task_center_requested)
        layout.addWidget(self.task_button)

    def set_context(self, project: ProjectConfig | None, count: int, readiness: ReadinessState | None) -> None:
        self.count_label.setVisible(bool(project))
        self.readiness_label.setVisible(bool(project))
        if not project:
            self.name_label.setToolTip("")
            self.path_label.setToolTip("")
            self.name_label.setText("Local library")
            self.path_label.setText("Stored on this device")
            self.count_label.setText("0 images")
            self.readiness_label.setText("Not checked")
            return
        self.name_label.setText(project.name)
        self.name_label.setToolTip(project.name)
        path_text = project.image_root or "Images not assigned"
        self.path_label.setText(path_text)
        self.path_label.setToolTip(project.image_root or "Assign an images folder from Edit workspace")
        self.count_label.setText(f"{count:,} images")
        self.set_scanning(False, readiness)

    def set_scanning(self, scanning, readiness):
        readiness_tone(self.readiness_label, None if scanning else readiness)
        self.readiness_label.setText("Scanning…" if scanning else readiness.value if readiness else "Checking…")

    def set_task(self, task: TaskSnapshot | None) -> None:
        text = "Tasks"
        if task:
            text += f"  {task.current / task.total:.0%}" if task.total else "  Busy"
        self.task_button.setText(text)
        self.task_button.setToolTip(task.title if task else "Open or close Task Center")


class ImagePreview(Surface):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        self.prompt = Heading("images", "Image preview", "Select a thumbnail to inspect it.", compact=True)
        layout.addWidget(self.prompt, 1, Qt.AlignmentFlag.AlignCenter)
        self.image = QLabel("Select an image")
        self.image.hide()
        self.image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumHeight(122)
        self.image.setMinimumHeight(42)
        self.image.setObjectName("Secondary")
        self.image.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.name = PathLabel("")
        self.name.setObjectName("Heading")
        self.name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.meta = QLabel("")
        self.meta.setObjectName("Muted")
        self.meta.setWordWrap(False)
        self.meta.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(self.image, 1)
        layout.addWidget(self.name)
        layout.addWidget(self.meta)
        self._item: DatasetItem | None = None
        self.set_item(None)

    def set_item(self, item: DatasetItem | None) -> None:
        self._item = item
        self.prompt.setVisible(not item)
        for widget in (self.image, self.name, self.meta):
            widget.setVisible(item is not None)
        if not item:
            self.image.setPixmap(QPixmap())
            self.image.setText("Select an image")
            self.name.clear()
            self.source = QPixmap()
            self.meta.clear()
            return
        self.name.setText(item.image_relative_path)
        self.name.setToolTip(item.image_relative_path)
        dimensions = f"{item.width} × {item.height}" if item.width and item.height else "Unreadable image"
        self.meta.setText(f"{dimensions} · {item.size_bytes / 1024:.1f} KB · {item.extension.upper().lstrip('.')}")
        pixmap = QPixmap(item.thumbnail_path or item.image_path)
        self.source = pixmap
        self._fit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._item:
            self._fit()

    def _fit(self):
        if self.source.isNull():
            self.image.setText("Preview unavailable")
            return
        self.image.setPixmap(self.source.scaled(
            max(1, self.image.width() - 6), max(1, self.image.height() - 6),
            Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation,
        ))


class TaskCenter(QWidget):
    cancel_requested = Signal(str)
    action_requested = Signal(str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        header = QHBoxLayout()
        self.heading = Heading("activity", "Task Center", compact=True)
        self.summary = QLabel("No background work")
        self.summary.setObjectName("Muted")
        header.addWidget(self.heading)
        header.addStretch()
        header.addWidget(self.summary)
        self.close_button = glyph(Button(""), "close")
        self.close_button.setToolTip("Close Task Center (Esc)")
        self.close_button.setAccessibleName("Close Task Center")
        header.addWidget(self.close_button)
        layout.addLayout(header)
        self.list = QListWidget()
        self.list.setObjectName("Tasks")
        self.list.setAccessibleName("Task history")
        self.list.setIconSize(QSize(23, 23))
        self.list.setSpacing(3)
        self.empty = Heading("check", "No tasks yet", "Scans, saves and exports will appear here.", "success", compact=True)
        self.empty.setMinimumWidth(360)
        layout.addWidget(self.empty, 1, Qt.AlignmentFlag.AlignCenter)
        self.list.hide()
        layout.addWidget(self.list, 1)
        self.actions = QWidget()
        row = QHBoxLayout(self.actions)
        row.setContentsMargins(0, 0, 0, 0)
        self.buttons = {}
        for key, label in (("output", "Open folder"), ("log", "View log"), ("retry", "Retry failed")):
            button = Button(label)
            button.clicked.connect(lambda checked=False, action=key: self._perform(action))
            self.buttons[key] = button
            row.addWidget(button)
        self.actions.hide()
        layout.addWidget(self.actions)
        self._tasks = {}
        self.cancel_button = Button("Cancel selected task")
        self.cancel_button.setProperty("danger", True)
        self.cancel_button.clicked.connect(self._cancel)
        self.cancel_button.setEnabled(False)
        self.cancel_button.hide()
        self._active = set()
        self._progress = {}
        self.list.currentItemChanged.connect(self._availability)
        layout.addWidget(self.cancel_button)
        self._rows: dict[str, QListWidgetItem] = {}
        self._project_ids: dict[str, str | None] = {}

    def update_task(self, task: TaskSnapshot) -> None:
        self.empty.hide()
        self._tasks[task.id] = task
        self.actions.show()
        self.cancel_button.show()
        self.list.show()
        row = self._rows.get(task.id)
        if row is None:
            row = QListWidgetItem()
            row.setData(Qt.ItemDataRole.UserRole, task.id)
            self.list.insertItem(0, row)
            self._rows[task.id] = row
            if task.status == TaskStatus.QUEUED and not self.isVisible():
                self.list.setCurrentItem(row)
        self._project_ids[task.id] = task.project_id
        self._progress[task.id] = task.current / task.total if task.total else 0.
        progress = f"{task.current}/{task.total}" if task.total and task.cancellable else task.result_summary
        if task.changed_count or task.skipped_count or task.failed_count:
            progress = f"{task.changed_count} changed · {task.skipped_count} skipped · {task.failed_count} failed"
            if task.status == TaskStatus.CANCELLED and task.changed_count:
                progress = "Partial · " + progress
        symbol, tone = {
            TaskStatus.COMPLETED: ("check", "success"), TaskStatus.FAILED: ("alert", "danger"),
            TaskStatus.COMPLETED_WARNINGS: ("alert", "warning"), TaskStatus.CANCELLED: ("close", "muted"),
        }.get(task.status, ("activity", "primary"))
        row.setIcon(icon(symbol, colors(self)[tone]))
        details = "  ·  ".join(part for part in (task.status.value.title(), progress, f"{task.elapsed_seconds:.1f}s") if part)
        row.setText(f"{task.title}\n{details}")
        row.setToolTip(task.current_file if task.cancellable and task.current_file else task.result_summary)
        row.setData(Qt.ItemDataRole.UserRole + 1, task.cancellable)
        if task.status in (TaskStatus.COMPLETED, TaskStatus.COMPLETED_WARNINGS, TaskStatus.FAILED, TaskStatus.CANCELLED):
            self._active.discard(task.id)
        else:
            self._active.add(task.id)
        self.summary.setText(f"{len(self._active)} active" if self._active else "All tasks finished")
        if self.list.currentRow() < 0:
            self.list.setCurrentRow(0)
        self._availability()

    def _availability(self):
        row = self.list.currentItem()
        task_id = row.data(Qt.ItemDataRole.UserRole) if row else None
        active = task_id in self._active
        task = self._tasks.get(task_id)
        self.buttons["output"].setEnabled(bool(task and task.output_path))
        self.buttons["log"].setEnabled(bool(task and not active and task.diagnostic_log_path))
        self.buttons["retry"].setEnabled(bool(task and not active and task.retry))
        self.buttons["retry"].setToolTip("Retry only failed caption files whose source is unchanged.")
        self.cancel_button.setVisible(active)
        self.cancel_button.setEnabled(active and bool(row.data(Qt.ItemDataRole.UserRole + 1)))
        self.heading.emblem.set_progress(self._progress[task_id] if active else 0.)

    def _perform(self, action):
        row = self.list.currentItem()
        if row:
            self.action_requested.emit(row.data(Qt.ItemDataRole.UserRole), action)

    def remove_project_tasks(self, project_id: str) -> None:
        for task_id in [task_id for task_id, value in self._project_ids.items() if value == project_id]:
            row = self._rows.pop(task_id, None)
            self._project_ids.pop(task_id, None)
            self._progress.pop(task_id, None)
            self._tasks.pop(task_id, None)
            self._active.discard(task_id)
            if row:
                self.list.takeItem(self.list.row(row))

        if not self._rows:
            self.empty.show()
            self.actions.hide()
            self.list.hide()
            self.cancel_button.hide()
            self.summary.setText("No background work")

    def _cancel(self) -> None:
        row = self.list.currentItem()
        if row:
            self.cancel_requested.emit(row.data(Qt.ItemDataRole.UserRole))
