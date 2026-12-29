from __future__ import annotations

import os
import sqlite3
import sys
from dataclasses import dataclass, replace
from pathlib import Path

from PySide6.QtCore import QUrl, QEvent, QEasingCurve, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QDesktopServices, QColor, QCloseEvent, QIcon, QKeySequence, QPainter, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QPlainTextEdit,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from ..domain import CaptionLocationMode, DatasetItem, OperationResult, ProjectConfig, ReadinessState, Severity, TaskStatus, ValidationIssue, utc_now
from ..indexer import scan_project
from ..operations import (
    batch_update_captions,
    caption_target,
    create_missing_captions,
    execute_rename,
    export_dataset,
    plan_sequential_rename,
    restore_operation,
    retry_items,
    save_caption,
    trash_items,
)
from ..history import batch_exclusions, restore_conflicts
from ..storage import AppRepository
from .history import HistoryPage
from .monitor import DatasetMonitor
from ..tasks import TaskManager
from ..validation import caption_term_counts, readiness_state, validate_dataset
from .dialogs import (
    ActionDialog, BatchCaptionDialog, DeleteWorkspaceDialog, WorkspaceEditorDialog,
    failure, notice, warning,
)
from .models import AssetFilterProxy, AssetListModel, IssueTableModel, ITEM_ROLE
from .theme import colors, icon, stylesheet
from .motion import ActionButton, Button, Combo, Fade, Rail, Search, Switch, Tween, system_motion
from .views import AssetGrid, CardDelegate, PROJECT_ROLE, ProjectCover, SeverityDelegate
from .accents import Emblem, Heading, Segments, glyph, line, refresh_glyphs, text_label
from .widgets import DatasetContextBar, ImagePreview, PathLabel, StatCard, Surface, TaskCenter


@dataclass
class _CaptionDraft:
    item: DatasetItem
    text: str
    revision: int
    saving: bool = False
    error: str | None = None
    backed_up: bool = False
    recovered: bool = False


def _context(project: ProjectConfig | None):
    if project:
        return project.id, project.image_root, project.caption_mode, project.caption_root
    return None


class ProjectsPage(QWidget):
    create_requested = Signal()
    open_requested = Signal(str)
    rename_requested = Signal(str)
    edit_requested = Signal(str)
    delete_requested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 18)
        layout.setSpacing(14)
        heading = QHBoxLayout()
        title = Heading("projects", "Projects")
        self.subtitle = title.subtitle
        self.subtitle.show()
        heading.addWidget(title, 1)
        self.create = Button("New project")
        self.create.setProperty("primary", True)
        self.create.setProperty("large", True)
        self.create.clicked.connect(self.create_requested)
        heading.addWidget(self.create)
        layout.addLayout(heading)

        self.empty = Surface()
        welcome = QVBoxLayout(self.empty)
        welcome.setContentsMargins(24, 18, 24, 20)
        welcome.setSpacing(12)
        welcome.addStretch()
        art = ProjectCover()
        art.setFixedWidth(310)
        art.setFixedHeight(146)
        heading = text_label("Create your first project", "Hero")
        help_text = text_label("Choose a name now. You can connect your image and caption folders later.")
        start = Button("New project")
        start.setProperty("primary", True)
        start.setProperty("large", True)
        start.setMinimumWidth(194)
        start.clicked.connect(self.create_requested)
        self.new_buttons = (start, self.create)
        for widget in (art, heading, help_text, start):
            if widget is start:
                welcome.addSpacing(6)
            welcome.addWidget(widget, 0, Qt.AlignmentFlag.AlignHCenter)
        welcome.addStretch()
        welcome.addWidget(line())
        steps = QHBoxLayout()
        steps.addStretch()
        for name, title, tone in (("images", "Browse and caption", "primary"),
                                  ("quality", "Review quality", "violet"), ("export", "Export a copy", "success")):
            steps.addWidget(Emblem(name, tone, 40))
            steps.addWidget(text_label(title, "Strong"))
            steps.addStretch()
        welcome.addLayout(steps)

        self.library = QWidget()
        library = QHBoxLayout(self.library)
        library.setContentsMargins(0, 0, 0, 0)
        library.setSpacing(18)
        self.list = QListWidget()
        self.list.setObjectName("Projects")
        self.list.setAccessibleName("Recent projects")
        self.list.setItemDelegate(CardDelegate(self.list))
        self.list.setMouseTracking(True)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list.itemActivated.connect(lambda item: self.open_requested.emit(item.data(Qt.ItemDataRole.UserRole)))
        self.stats = {}
        self.list.currentItemChanged.connect(self._summarize)
        layout.addWidget(self.empty, 1)
        layout.addWidget(self.library, 1)
        library.addWidget(self.list, 4)
        self.actions = Surface()
        library.addWidget(self.actions, 5)
        summary = QVBoxLayout(self.actions)
        summary.setContentsMargins(20, 20, 20, 20)
        summary.setSpacing(12)
        self.cover = ProjectCover()
        summary.addWidget(self.cover, 1)
        name_row = QHBoxLayout()
        self.project_name = PathLabel()
        self.project_name.setMinimumWidth(60)
        self.project_name.setObjectName("Title")
        self.project_name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.status = text_label("", "Badge")
        name_row.addWidget(self.project_name, 1)
        name_row.addWidget(self.status, 0, Qt.AlignmentFlag.AlignVCenter)
        summary.addLayout(name_row)
        self.location = PathLabel()
        self.location.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.location.setObjectName("Muted")
        summary.addWidget(self.location)
        summary.addWidget(line())
        self.caption_summary = Heading("caption", "Captions", " ", "success", compact=True)
        summary.addWidget(self.caption_summary)
        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.delete = glyph(Button("Delete"), "trash", "danger")
        self.delete.setAccessibleName("Delete workspace")
        self.delete.setProperty("danger", True)
        self.delete.clicked.connect(self._delete)
        self.rename = glyph(Button("Rename"), "edit")
        self.rename.clicked.connect(self._rename)
        self.edit = glyph(Button("Settings"), "sliders")
        self.edit.clicked.connect(self._edit)
        self.open = glyph(Button("Open workspace"), "arrow", "ink")
        self.open.setProperty("large", True)
        self.open.setProperty("primary", True)
        self.open.clicked.connect(self._open)
        summary.addWidget(self.open)
        actions.addWidget(self.rename, 1)
        actions.addWidget(self.edit, 1)
        actions.addWidget(self.delete, 1)
        summary.addLayout(actions)

    def _summarize(self, item):
        if not item:
            return
        name, count, status, photos = item.data(PROJECT_ROLE)
        self.cover.set_photos(photos)
        self.project_name.setText(name)
        self.project_name.setToolTip(name)
        self.status.setText(status)
        self.status.setProperty("tone", "success" if status == "Available" else "warning")
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        path = item.text().rsplit("\n", 1)[-1]
        self.location.setText(path)
        self.location.setToolTip(path)
        ready = self.stats.get(item.data(Qt.ItemDataRole.UserRole), (0, ()))[0]
        self.caption_summary.title.setText(f"{ready:,} of {count:,} captions ready" if count else "No images indexed")
        self.caption_summary.subtitle.setText(
            "Open the workspace to review captions." if count else
            "Open the workspace to scan your folder." if status == "Available" else
            "Choose an image folder in Settings.")
        self.caption_summary.emblem.set_symbol("caption" if count else "images", "success" if count else "primary")
        self.caption_summary.emblem.set_progress(ready / count if count else 0.)

    def set_projects(self, projects: list[ProjectConfig], counts: dict[str, int], stats=None) -> None:
        self.stats = stats or {}
        previous = self._selected_id()
        self.list.clear()
        for project in projects:
            if not project.image_root:
                status = "Setup needed · images not assigned"
                location = "No images folder assigned"
            elif Path(project.image_root).is_dir():
                status = "Available"
                location = project.image_root
            else:
                status = "Folder unavailable"
                location = project.image_root
            item = QListWidgetItem(
                f"{project.name}\n{counts.get(project.id, 0):,} indexed images · {status}\n{location}"
            )
            item.setData(Qt.ItemDataRole.UserRole, project.id)
            photos = self.stats.get(project.id, (0, ()))[1]
            item.setData(PROJECT_ROLE, (project.name, counts.get(project.id, 0), status.split(" · ")[0], photos))
            if photos:
                item.setIcon(QIcon(photos[0]))
            item.setSizeHint(QSize(260, 92))
            item.setToolTip(item.text())
            self.list.addItem(item)
            if project.id == previous:
                self.list.setCurrentItem(item)
        if projects and self.list.currentRow() == -1:
            self.list.setCurrentRow(0)
        self.subtitle.setText("Select a project to preview it, or double-click to open." if projects else
                              "Your local library for LoRA training datasets.")
        self.library.setVisible(bool(projects))
        self.create.setVisible(bool(projects))
        self.actions.setVisible(bool(projects))
        self.empty.setVisible(not projects)
        self.list.setVisible(bool(projects))
        self.open.setEnabled(bool(projects))
        self.delete.setEnabled(bool(projects))
        self.rename.setEnabled(bool(projects))
        self.edit.setEnabled(bool(projects))

    def update_caption_count(self, project_id, items):
        if project_id in self.stats:
            ready = sum(item.caption_exists and not item.caption_empty for item in items)
            self.stats[project_id] = (ready, self.stats[project_id][1])
            if self._selected_id() == project_id:
                self.caption_summary.title.setText(f"{ready:,} of {len(items):,} captions ready")
                self.caption_summary.emblem.set_progress(ready / max(len(items), 1))

    def _selected_id(self) -> str | None:
        item = self.list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _open(self):
        project_id = self._selected_id()
        if project_id:
            self.open_requested.emit(project_id)

    def _rename(self):
        project_id = self._selected_id()
        if project_id:
            self.rename_requested.emit(project_id)

    def _edit(self):
        project_id = self._selected_id()
        if project_id:
            self.edit_requested.emit(project_id)

    def _delete(self):
        project_id = self._selected_id()
        if project_id:
            self.delete_requested.emit(project_id)


class WorkspacePage(QWidget):
    rescan_requested = Signal()
    create_captions_requested = Signal()
    save_caption_requested = Signal(object, str, int)
    batch_caption_requested = Signal(list)
    trash_requested = Signal(list)
    rename_requested = Signal()
    export_selection_requested = Signal(list)
    edit_workspace_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.project: ProjectConfig | None = None
        self.items: list[DatasetItem] = []
        self.current_item: DatasetItem | None = None
        self.repository: AppRepository | None = None
        self.writes_locked = False
        self._caption_ready = False
        self._caption_revision = 0
        self._caption_drafts: dict[str, _CaptionDraft] = {}
        self._saving_revisions: dict[str, int] = {}
        self._compact = False
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(12)
        self.reconcile_banner = Surface()
        banner_layout = QHBoxLayout(self.reconcile_banner)
        banner_layout.addWidget(Emblem("refresh", "warning", 38))
        banner_text = QLabel("Files changed outside the app. Rescan to see the latest version.")
        banner_text.setWordWrap(True)
        banner_layout.addWidget(banner_text, 1)
        rescan_banner = Button("Rescan now")
        rescan_banner.setProperty("soft", True)
        rescan_banner.clicked.connect(self.rescan_requested)
        banner_layout.addWidget(rescan_banner)
        self.reconcile_banner.hide()
        root.addWidget(self.reconcile_banner)
        self.recovery = glyph(Button("Review recovered captions"), "caption", "primary")
        self.recovery.setProperty("soft", True)
        self.recovery.clicked.connect(self._review_drafts)
        self.recovery.hide()
        root.addWidget(self.recovery)

        self.setup_panel = Surface()
        setup_layout = QVBoxLayout(self.setup_panel)
        self.setup_title = QLabel("Images not assigned")
        self.setup_title.setObjectName("Title")
        self.setup_title.setWordWrap(True)
        self.setup_message = QLabel(
            "This workspace is ready, but it does not have an images folder yet. "
            "Assign folders now or return later without losing the workspace."
        )
        self.setup_message.setObjectName("Secondary")
        self.setup_message.setWordWrap(True)
        add_images = glyph(Button("Choose folders"), "folder-plus", "ink")
        add_images.setProperty("primary", True)
        add_images.setProperty("large", True)
        add_images.setMinimumWidth(202)
        add_images.clicked.connect(self.edit_workspace_requested)
        setup_layout.setContentsMargins(32, 20, 32, 20)
        setup_layout.setSpacing(14)
        setup_layout.addStretch()
        setup_icon = Emblem("folder-plus", size=86)
        self.setup_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setup_message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setup_message.setMaximumWidth(470)
        self.setup_message.setTextFormat(Qt.TextFormat.PlainText)
        for widget in (setup_icon, self.setup_title, self.setup_message, add_images):
            setup_layout.addWidget(widget, 0, Qt.AlignmentFlag.AlignHCenter)
        setup_layout.addStretch()
        root.addWidget(self.setup_panel, 1)

        self.caption_setup_banner = Surface()
        caption_banner_layout = QHBoxLayout(self.caption_setup_banner)
        caption_banner_layout.addWidget(Emblem("caption", "violet", 38))
        caption_text = QLabel(
            "Choose where to save captions before you start editing."
        )
        caption_text.setWordWrap(True)
        caption_banner_layout.addWidget(caption_text, 1)
        caption_edit_settings = Button("Configure captions")
        caption_edit_settings.setProperty("soft", True)
        caption_edit_settings.clicked.connect(self.edit_workspace_requested)
        caption_banner_layout.addWidget(caption_edit_settings)
        self.caption_setup_banner.hide()
        root.addWidget(self.caption_setup_banner)

        self.toolbar = QWidget()
        toolbar = QHBoxLayout(self.toolbar)
        toolbar.setContentsMargins(0, 0, 0, 0)
        heading = Heading("images", "Workspace")
        toolbar.setSpacing(8)
        toolbar.addWidget(heading)
        toolbar.addStretch()
        self.inspector_button = glyph(Button("Inspector"), "panel")
        self.inspector_button.hide()
        self.inspector_button.setCheckable(True)
        self.inspector_button.setObjectName("InspectorButton")
        self.inspector_button.clicked.connect(lambda checked: self.inspector.setVisible(checked))
        toolbar.addWidget(self.inspector_button)
        edit_workspace = glyph(Button("Settings"), "sliders")
        edit_workspace.setAccessibleName("Edit workspace")
        edit_workspace.clicked.connect(self.edit_workspace_requested)
        self.create_button = glyph(ActionButton("Create missing captions"), "caption", "primary")
        self.create_button.setProperty("soft", True)
        self.create_button.clicked.connect(self.create_captions_requested)
        self.rescan_button = ActionButton("Rescan")
        self.rescan_button.setMinimumWidth(108)
        glyph(self.rescan_button, "refresh")
        self.banner_scan = rescan_banner
        self.rescan_button.clicked.connect(self.rescan_requested)
        toolbar.addWidget(edit_workspace)
        toolbar.addWidget(self.create_button)
        toolbar.addWidget(self.rescan_button)
        root.addWidget(self.toolbar)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.browser = self._build_browser()
        self.inspector = self._build_inspector()
        self.splitter.addWidget(self.browser)
        self.splitter.addWidget(self.inspector)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 0)
        self.splitter.setSizes([760, 340])
        root.addWidget(self.splitter, 1)

        self.batch_widget = Surface()
        self.batch_widget.setObjectName("Dock")
        batch = QHBoxLayout(self.batch_widget)
        batch.setContentsMargins(14, 9, 10, 9)
        batch.setSpacing(8)
        self.selection_label = QLabel("No images selected")
        self.selection_label.setObjectName("Secondary")
        batch.addWidget(self.selection_label)
        batch.addStretch()
        caption_batch = self.batch_button = glyph(ActionButton("Batch captions"), "stack")
        caption_batch.clicked.connect(lambda: self.batch_caption_requested.emit(self.selected_items()))
        export = self.export_selection_button = glyph(Button("Export selection"), "export", "primary")
        export.setProperty("soft", True)
        export.clicked.connect(lambda: self.export_selection_requested.emit(self.selected_items()))
        remove = self.trash_button = glyph(ActionButton("Move to trash"), "trash", "danger")
        remove.setProperty("danger", True)
        remove.clicked.connect(lambda: self.trash_requested.emit(self.selected_items()))
        self.rename_button = glyph(ActionButton("Rename all…"), "edit")
        self.rename_button.setToolTip("Sequentially rename all indexed image and caption pairs")
        self.rename_button.clicked.connect(self.rename_requested)
        batch.addWidget(self.rename_button)
        batch.addWidget(caption_batch)
        batch.addWidget(export)
        batch.addWidget(remove)
        root.addWidget(self.batch_widget)

        self._autosave = QTimer(self)
        self._autosave.setSingleShot(True)
        self._autosave.setInterval(750)
        self._autosave.timeout.connect(self._save_caption)
        self.caption_edit.textChanged.connect(self._caption_changed)
        QShortcut(QKeySequence.StandardKey.Save, self, activated=self._save_caption)
        QShortcut(QKeySequence("Ctrl+F"), self, activated=self.search.setFocus)

    def _build_browser(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        head = QHBoxLayout()
        self.search = Search()
        head.addWidget(self.search, 1)
        head.addStretch(0)
        self.filter_combo = Combo()
        self.filter_combo.setAccessibleName("Filter by caption or image state")
        self.filter_combo.addItem("All images", "all")
        self.filter_combo.addItem("Missing captions", "missing")
        self.filter_combo.addItem("Empty captions", "empty")
        self.filter_combo.addItem("Unreadable images", "unreadable")
        self.filter_combo.currentIndexChanged.connect(
            lambda: self.proxy.set_state_filter(self.filter_combo.currentData())
        )
        head.addWidget(self.filter_combo)
        self.mode = Segments()
        self.mode.setAccessibleName("Grid view")
        head.addWidget(self.mode)
        layout.addLayout(head)
        self.model = AssetListModel(self)
        self.proxy = AssetFilterProxy(self)
        self.proxy.setSourceModel(self.model)
        self.search.textChanged.connect(self.proxy.set_query)
        counts = QHBoxLayout()
        self.total_label = QLabel()
        self.total_label.setObjectName("Secondary")
        self.caption_label = QLabel()
        self.caption_label.setObjectName("Muted")
        self.caption_ring = Emblem("check", "success", 28)
        counts.addWidget(self.total_label)
        counts.addSpacing(8)
        counts.addWidget(self.caption_ring)
        counts.addWidget(self.caption_label)
        counts.addStretch()
        layout.addLayout(counts)
        self.grid = AssetGrid()
        self.mode.currentIndexChanged.connect(self.grid.set_caption_view)
        self.grid.setToolTip("Ctrl+A selects all visible images. Shift-click selects a range.")
        self.grid.setAccessibleDescription(self.grid.toolTip())
        self.grid.setModel(self.proxy)
        self.grid.setViewMode(QListView.ViewMode.IconMode)
        self.grid.setResizeMode(QListView.ResizeMode.Adjust)
        self.grid.setMovement(QListView.Movement.Static)
        self.grid.setIconSize(QSize(156, 116))
        self.grid.setGridSize(QSize(190, 198))
        self.grid.setSpacing(0)
        self.grid.setWordWrap(True)
        self.grid.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.grid.selectionModel().selectionChanged.connect(self._selection_changed)
        layout.addWidget(self.grid, 1)
        return panel

    def _build_inspector(self) -> QWidget:
        panel = QWidget()
        panel.setMinimumWidth(280)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        self.preview = ImagePreview()
        layout.setSpacing(10)
        layout.addWidget(self.preview, 5)
        caption_surface = Surface()
        caption_layout = QVBoxLayout(caption_surface)
        caption_layout.setContentsMargins(14, 10, 14, 12)
        caption_layout.setSpacing(8)
        caption_header = QHBoxLayout()
        self.caption_emblem = Emblem("caption", "violet", 34)
        caption_header.addWidget(self.caption_emblem)
        caption_title = QLabel("Caption")
        caption_title.setObjectName("Heading")
        caption_header.addWidget(caption_title)
        caption_header.addStretch()
        self.caption_retry_button = Button("Retry")
        self.caption_retry_button.clicked.connect(self._retry_caption)
        self.caption_retry_button.hide()
        self.caption_settings_button = glyph(Button(""), "sliders")
        self.caption_settings_button.setToolTip("Edit workspace")
        self.caption_settings_button.setAccessibleName("Edit workspace")
        self.caption_settings_button.clicked.connect(self.edit_workspace_requested)
        self.caption_settings_button.hide()
        caption_header.addWidget(self.caption_retry_button)
        caption_header.addWidget(self.caption_settings_button)
        self.caption_status = QLabel("Select an image to edit its caption")
        self.caption_status.setObjectName("Muted")
        self.caption_status.setWordWrap(True)
        self.caption_status.setMaximumHeight(54)
        self.caption_status.setTextFormat(Qt.TextFormat.PlainText)
        self.caption_edit = QPlainTextEdit()
        self.caption_edit.setPlaceholderText("Describe the image in clear training terms…")
        self.caption_edit.setMinimumHeight(54)
        self.caption_edit.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        self.save_button = glyph(ActionButton("Save caption"), "check", "ink")
        self.caption_edit.setAccessibleName("Image caption")
        self.caption_edit.setToolTip("Changes save automatically. Ctrl+S saves immediately.")
        self.save_button.setProperty("primary", True)
        self.save_button.clicked.connect(self._save_caption)
        caption_layout.addLayout(caption_header)
        caption_layout.addWidget(self.caption_status)
        caption_layout.addWidget(self.caption_edit, 1)
        caption_layout.addWidget(self.save_button)
        layout.addWidget(caption_surface, 6)
        return panel

    def set_data(self, project: ProjectConfig, items: list[DatasetItem]) -> None:
        self._flush_pending_caption()
        if _context(self.project) != _context(project):
            self._caption_drafts.clear()
            self._saving_revisions.clear()

        self.project = project
        self.items = items
        self.model.set_items(items)
        indexed = {item.id: item for item in items}
        for item_id in tuple(self._caption_drafts):
            draft = self._caption_drafts[item_id]
            item = indexed.get(item_id)
            if (item and not item.caption_ambiguous and item.image_path == draft.item.image_path
                    and project.resolved_caption_root()
                    and caption_target(item, project) == caption_target(draft.item, project)):
                draft.item = item
            else:
                self._caption_drafts.pop(item_id, None)
                self._saving_revisions.pop(item_id, None)
        self._recover_drafts()
        self.total_label.setText("1 image" if len(items) == 1 else f"{len(items):,} images")
        self._update_caption_count()
        self.reconcile_banner.hide()
        self.current_item = None
        self.caption_status.setText("Select an image to edit its caption")
        self.preview.set_item(None)
        self.caption_edit.blockSignals(True)
        self.caption_edit.clear()
        self.caption_edit.blockSignals(False)
        image_ready = bool(project.image_root and Path(project.image_root).is_dir())
        caption_root = project.resolved_caption_root()
        self._caption_ready = bool(caption_root and caption_root.is_dir())
        self.setup_panel.setVisible(not image_ready)
        self.splitter.setVisible(image_ready)
        self.batch_widget.setVisible(image_ready)
        self.toolbar.setVisible(image_ready)
        self._set_selection_actions(False)
        self.selection_label.setText("No images selected")
        self.caption_setup_banner.setVisible(image_ready and not self._caption_ready)
        self.create_button.setEnabled(image_ready and self._caption_ready)
        self.rescan_button.setEnabled(image_ready)
        self.rename_button.setEnabled(image_ready and bool(items))
        self._update_caption_controls()
        if not project.image_root:
            self.setup_title.setText("Images not assigned")
            self.setup_message.setText(
                "Add an image folder to start browsing. Choose where to store captions now or when you begin editing."
            )
        elif not Path(project.image_root).is_dir():
            self.setup_title.setText("Images folder unavailable")
            self.setup_message.setText(
                f"The configured folder cannot be accessed:\n{project.image_root}\n\n"
                "Reconnect it or edit the workspace to select a new location."
            )

    def _back_up(self, draft: _CaptionDraft) -> None:
        if not self.repository:
            return
        try:
            target = str(caption_target(draft.item, self.project))
            self.repository.save_draft(draft.item, target, draft.text)
            draft.backed_up = True
        except (sqlite3.Error, ValueError) as exc:
            draft.backed_up = False
            self.caption_status.setText(f"Draft backup failed. Keep this workspace open. {exc}")

    def _recover_drafts(self) -> None:
        if not self.repository or not self.project:
            return
        saved = self.repository.list_drafts(self.project.id)
        self.recovery.setVisible(bool(saved))
        if not saved or not self.project.resolved_caption_root():
            return
        by_image = {Path(item.image_path): item for item in self.items}
        for row in saved:
            item = by_image.get(Path(row["image_path"]))
            if (not item or item.id in self._caption_drafts or item.caption_ambiguous
                    or caption_target(item, self.project) != Path(row["target"])):
                continue
            self._caption_revision += 1
            self._caption_drafts[item.id] = _CaptionDraft(
                item, row["text"], self._caption_revision, backed_up=True,
                recovered=True,
            )

    def _review_drafts(self):
        rows = self.repository.list_drafts(self.project.id)
        if not rows:
            self.recovery.hide()
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Recovered captions")
        dialog.resize(600, 380)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(12)
        layout.addWidget(Heading("caption", "Recovered captions"))
        message = QLabel()
        message.setWordWrap(True)
        layout.addWidget(message)
        choices = Combo()
        choices.setAccessibleName("Image with an unsaved caption")
        for i, row in enumerate(rows):
            path = Path(row["image_path"])
            choices.addItem(f"{path.parent.name} / {path.name}")
            choices.setItemData(i, str(path), Qt.ItemDataRole.ToolTipRole)
        choices.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        layout.addWidget(choices)
        target = PathLabel()
        target.setObjectName("Muted")
        target.setTextFormat(Qt.TextFormat.PlainText)
        target.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(target)
        preview = QPlainTextEdit()
        preview.setReadOnly(True)
        layout.addWidget(preview)
        preview.setAccessibleName("Recovered caption text")
        action = Button()
        action.setProperty("primary", True)

        def matching_draft(row):
            return next((d for d in self._caption_drafts.values()
                         if Path(d.item.image_path) == Path(row["image_path"])
                         and caption_target(d.item, self.project) == Path(row["target"])), None)

        def show_draft(index):
            row = rows[index]
            attached = matching_draft(row)
            message.setText("Open the original image to review this draft before saving."
                            if attached else "This draft has no matching image and caption location. "
                            "Save it in a new file to finish recovery.")
            action.setText("Open in editor" if attached else "Save as new file…")
            action.setEnabled(not self.writes_locked)
            target.setText(row["target"])
            target.setToolTip(row["target"])
            preview.setPlainText(row["text"])

        def recover_copy():
            row = rows[choices.currentIndex()]
            if draft := matching_draft(row):
                source = self.model.index(self.items.index(draft.item), 0)
                if not self.proxy.mapFromSource(source).isValid():
                    self.search.clear()
                    self.filter_combo.setCurrentIndex(0)
                self.grid.setCurrentIndex(self.proxy.mapFromSource(source))
                if self._compact:
                    self.inspector_button.setChecked(True)
                    self.inspector.show()
                dialog.accept()
                self.caption_edit.setFocus()
                return
            filename, _ = QFileDialog.getSaveFileName(
                dialog, "Save recovered caption", Path(row["target"]).name, "Text files (*.txt)"
            )
            if not filename:
                return
            try:
                self._save_recovered_copy(row, Path(filename))
            except (OSError, sqlite3.Error) as exc:
                warning(dialog, "Draft retained", f"Choose a new, writable filename. {exc}")
                return
            dialog.accept()

        action.clicked.connect(recover_copy)
        choices.currentIndexChanged.connect(show_draft)
        show_draft(0)
        close = Button("Close")
        close.clicked.connect(dialog.reject)
        buttons = QHBoxLayout()
        buttons.addWidget(close)
        buttons.addWidget(action, 1)
        layout.addLayout(buttons)
        dialog.exec()

    def _save_recovered_copy(self, row: dict, path: Path) -> None:
        # Never overwrite a caption in a newly assigned folder.
        with path.open("x", encoding="utf-8", newline="") as stream:
            stream.write(row["text"])
            stream.flush()
            os.fsync(stream.fileno())
        self.repository.clear_draft(row["project_id"], row["image_path"], row["target"], row["text"])
        self.recovery.setVisible(bool(self.repository.list_drafts(row["project_id"])))

    def selected_items(self) -> list[DatasetItem]:
        selected: list[DatasetItem] = []
        for proxy_index in self.grid.selectionModel().selectedIndexes():
            source_index = self.proxy.mapToSource(proxy_index)
            selected.append(self.model.items[source_index.row()])
        return selected

    def _set_selection_actions(self, enabled):
        for button in (self.batch_button, self.export_selection_button, self.trash_button):
            button.setEnabled(enabled)

    def _selection_changed(self):
        selected = self.selected_items()
        self._set_selection_actions(bool(selected))
        self.selection_label.setText(f"{len(selected):,} selected" if selected else "No images selected")
        item = selected[0] if selected else None
        if self.current_item and (not item or item.id != self.current_item.id):
            self._flush_pending_caption()
        self.current_item = item
        self.preview.set_item(item)
        draft = self._caption_drafts.get(item.id) if item else None
        if draft and item:
            draft.item = item
        self.caption_edit.blockSignals(True)
        self.caption_edit.setPlainText(draft.text if draft else item.caption_text if item else "")
        self.caption_edit.blockSignals(False)
        if not item:
            self.caption_status.setText("Select an image to edit its caption")
        elif item.caption_ambiguous:
            self.caption_status.setText("Ambiguous caption. Check Quality for instructions, then rescan.")
        elif not self._caption_ready:
            self.caption_status.setText("Caption location unavailable — edit the workspace to choose a valid folder.")
        elif draft and draft.recovered:
            self.caption_status.setText("Recovered draft. Review it before saving.")
        elif draft and draft.error:
            self.caption_status.setText(f"Could not save: {draft.error}")
        elif draft and draft.saving:
            self.caption_status.setText("Creating caption…" if not item.caption_exists else "Saving…")
        elif draft:
            self.caption_status.setText("Unsaved changes · saving shortly…")
        elif not item.caption_exists:
            self.caption_status.setText("No caption yet — start typing to create one.")
        elif item.caption_empty:
            self.caption_status.setText("Caption is empty")
        else:
            self.caption_status.setText("Saved caption")
        self._update_caption_controls()

    def _caption_changed(self):
        if (not self.current_item or not self._caption_ready
                or self.current_item.caption_ambiguous or self.writes_locked):
            return
        self._caption_revision += 1
        draft = _CaptionDraft(
            self.current_item,
            self.caption_edit.toPlainText(),
            self._caption_revision,
        )
        self._caption_drafts[self.current_item.id] = draft
        self.caption_status.setText("Unsaved changes · saving shortly…")
        self._back_up(draft)
        self._autosave.start()
        self._update_caption_controls()

    def _save_caption(self):
        if (not self.current_item or not self._caption_ready
                or self.current_item.caption_ambiguous or self.writes_locked):
            return
        self._autosave.stop()
        draft = self._caption_drafts.get(self.current_item.id)
        if not draft:
            self._caption_revision += 1
            draft = _CaptionDraft(
                self.current_item,
                self.caption_edit.toPlainText(),
                self._caption_revision,
            )
            self._caption_drafts[self.current_item.id] = draft
            self._back_up(draft)
        if self.current_item.id in self._saving_revisions:
            self.caption_status.setText("Changes queued — finishing the previous save…")
            return
        self._emit_caption_save(draft)

    def _emit_caption_save(self, draft: _CaptionDraft) -> None:
        draft.recovered = False
        draft.saving = True
        draft.error = None
        self._saving_revisions[draft.item.id] = draft.revision
        if self.current_item and self.current_item.id == draft.item.id:
            self.caption_status.setText("Creating caption…" if not draft.item.caption_exists else "Saving…")
            self._update_caption_controls()
        self.save_caption_requested.emit(draft.item, draft.text, draft.revision)

    def _flush_pending_caption(self) -> None:
        self._autosave.stop()
        if not self.current_item:
            return
        draft = self._caption_drafts.get(self.current_item.id)
        if draft and not draft.error and not draft.recovered and self.current_item.id not in self._saving_revisions:
            self._emit_caption_save(draft)

    def _retry_caption(self) -> None:
        if not self.current_item:
            return
        draft = self._caption_drafts.get(self.current_item.id)
        if self.writes_locked or not draft or self.current_item.id in self._saving_revisions:
            return
        self._emit_caption_save(draft)

    def mark_caption_saved(self):
        self.caption_status.setText("Saved")

    def caption_save_succeeded(
        self,
        updated: DatasetItem,
        text: str,
        revision: int,
        created: bool,
    ) -> None:
        if self._saving_revisions.get(updated.id) == revision:
            self._saving_revisions.pop(updated.id, None)
        draft = self._caption_drafts.get(updated.id)
        completed_latest = bool(draft and draft.revision == revision and draft.text == text)
        if completed_latest:
            self._caption_drafts.pop(updated.id, None)
        elif draft:
            draft.item = updated

        for row, item in enumerate(self.model.items):
            if item.id == updated.id:
                self.model.items[row] = updated
                self.items = self.model.items
                index = self.model.index(row, 0)
                self.model.dataChanged.emit(index, index)
                break
        self.proxy.invalidateFilter()
        self._update_caption_count()

        if self.current_item and self.current_item.id == updated.id:
            self.current_item = updated
            if completed_latest:
                self.caption_status.setText("Caption created" if created else "Saved")
            elif draft and draft.saving:
                self.caption_status.setText("Saving latest changes…")
            elif draft:
                self.caption_status.setText("Unsaved changes · saving shortly…")
            self._update_caption_controls()
            if completed_latest:
                self.save_button.present("Saved", busy=False, tone="success")

        pending = self._caption_drafts.get(updated.id)
        if pending and updated.id not in self._saving_revisions and not pending.error and not pending.recovered:
            self._emit_caption_save(pending)

    def caption_save_failed(self, item_id: str, revision: int, error: str) -> None:
        if self._saving_revisions.get(item_id) == revision:
            self._saving_revisions.pop(item_id, None)
        draft = self._caption_drafts.get(item_id)
        if not draft or draft.revision < revision:
            return
        draft.saving = False
        draft.error = error.strip().splitlines()[-1] if error.strip() else "Unknown filesystem error"
        if self.current_item and self.current_item.id == item_id:
            self.caption_status.setText(f"Could not save: {draft.error}")
            self._update_caption_controls()
            self.save_button.present("Save failed", busy=False, tone="danger")

    def _update_caption_count(self) -> None:
        ready = sum(item.caption_exists and not item.caption_empty for item in self.model.items)
        self.caption_label.setText(f"{ready:,} captions ready")
        self.caption_ring.set_progress(ready / max(1, len(self.model.items)))

    def _update_caption_controls(self) -> None:
        item = self.current_item
        draft = self._caption_drafts.get(item.id) if item else None
        available = bool(item and self._caption_ready and not item.caption_ambiguous and not self.writes_locked)
        self.caption_edit.setEnabled(available)
        self.save_button.setEnabled(available)
        if draft and draft.saving:
            self.save_button.present("Saving…")
        else:
            self.save_button.clear_feedback(immediate=True)
        self.save_button.setText("Create caption" if item and not item.caption_exists else "Save caption")
        has_error = bool(draft and draft.error)
        self.caption_status.setToolTip(self.caption_status.text() if has_error else "")
        if has_error:
            self.caption_emblem.set_symbol("alert", "danger")
        elif draft:
            self.caption_emblem.set_symbol("edit", "warning")
        elif item and item.caption_exists and not item.caption_empty:
            self.caption_emblem.set_symbol("check", "success")
        else:
            self.caption_emblem.set_symbol("caption", "violet")
        self.caption_retry_button.setVisible(available and has_error)
        self.caption_settings_button.setVisible(not self._caption_ready or has_error)

    def show_external_change(self):
        self.reconcile_banner.show()

    def set_compact(self, compact: bool):
        if compact == self._compact:
            return
        self._compact = compact
        self.inspector_button.setVisible(compact)
        self.inspector_button.setChecked(not compact)
        self.inspector.setVisible(not compact)


class QualityPage(QWidget):
    issue_activated = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 22)
        layout.setSpacing(14)
        layout.addWidget(Heading("quality", "Quality & readiness",
                                 "Double-click an issue or press Enter to review the affected files.", "success"))
        cards = QHBoxLayout()
        cards.setSpacing(10)
        self.cards = {
            "readiness": StatCard("Readiness", "quality", "primary"),
            "paired": StatCard("Captions ready", "caption", "success"),
            "issues": StatCard("Blocking issues", "alert", "danger"),
            "duplicates": StatCard("Duplicate candidates", "copy", "violet"),
        }
        for card in self.cards.values():
            cards.addWidget(card, 1)
        layout.addLayout(cards)
        term_row = QHBoxLayout()
        term_row.addWidget(text_label("Common terms", "Strong"))
        self.guidance = PathLabel()
        self.guidance.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.guidance.setObjectName("Secondary")
        term_row.addSpacing(10)
        term_row.addWidget(self.guidance, 1)
        layout.addLayout(term_row)
        self.clear_panel = Surface()
        clear = QVBoxLayout(self.clear_panel)
        clear.addStretch()
        for widget in (Emblem("check", "success", 74), text_label("All checks passed", "Title"),
                       text_label("Your dataset is ready to review in Export.")):
            clear.addWidget(widget, 0, Qt.AlignmentFlag.AlignCenter)
        clear.addStretch()
        layout.addWidget(self.clear_panel, 1)
        self.clear_panel.hide()
        self.model = IssueTableModel(self)
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAccessibleName("Quality issues")
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.table.setShowGrid(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(60)
        self.table.setStyleSheet("QTableView::item { padding: 0 8px; }")
        self.table.setColumnWidth(0, 104)
        self.table.setColumnWidth(1, 228)
        self.table.setColumnWidth(2, 96)
        self.table.setItemDelegateForColumn(0, SeverityDelegate(self.table))
        self.table.setMouseTracking(True)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.activated.connect(self._activate)
        layout.addWidget(self.table, 1)

    def set_data(self, items: list[DatasetItem], issues: list[ValidationIssue], readiness: ReadinessState):
        ready = sum(item.caption_exists and not item.caption_empty for item in items)
        blockers = sum(issue.severity == Severity.BLOCKER for issue in issues)
        duplicates = sum(issue.code.startswith("duplicates") for issue in issues)
        self.cards["readiness"].set_value(readiness.value)
        self.cards["readiness"].set_state(readiness)
        self.cards["paired"].set_value(f"{ready}/{len(items)}")
        self.cards["paired"].emblem.set_progress(ready / max(1, len(items)))
        self.cards["issues"].set_value(blockers)
        self.cards["duplicates"].set_value(duplicates)
        terms = caption_term_counts(items, 8)
        self.guidance.setText("    ·    ".join(f"{term}  ({count})" for term, count in terms)
                              if terms else "Add captions to see the most frequent terms.")
        self.guidance.setToolTip(self.guidance.text())
        self.model.set_issues(issues)
        passed = bool(items) and not issues
        self.clear_panel.setVisible(passed)
        self.table.setVisible(not passed)

    def _activate(self, index):
        if index.isValid():
            self.issue_activated.emit(self.model.issues[index.row()])


class TransformCompare(QWidget):
    """Lightweight interactive before/after transform preview."""

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        layout.addWidget(Heading("images", "Framing preview", "Drag the divider to compare the images.",
                                 "violet", compact=True))
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.before_panel, self.before = self._panel("Before")
        self.after_panel, self.after = self._panel("After")
        self.splitter.addWidget(self.before_panel)
        self.splitter.addWidget(self.after_panel)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setSizes([1, 1])
        layout.addWidget(self.splitter)
        self.source_path: str | None = None

    def _panel(self, title: str) -> tuple[QWidget, QLabel]:
        panel = Surface()
        panel_layout = QVBoxLayout(panel)
        label = text_label(title, "Badge")
        label.setFixedHeight(28)
        image = QLabel("Choose a project to preview")
        image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        image.setMinimumHeight(140)
        image.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        panel_layout.addWidget(label, 0, Qt.AlignmentFlag.AlignLeft)
        panel_layout.addWidget(image, 1)
        return panel, image

    def set_source(self, path: str | None, mode: str, width: int, height: int) -> None:
        self.source_path = path
        if not path:
            self.before.setText("Choose a project to preview")
            self.after.setText("Choose a project to preview")
            return
        source = QPixmap(path)
        if source.isNull():
            self.before.setText("Preview unavailable")
            self.after.setText("Preview unavailable")
            return
        self.before.setText("")
        self.after.setText("")
        self.before.setPixmap(source.scaled(340, 190, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        ratio = width / max(1, height)
        canvas_width = 340
        canvas_height = max(80, min(190, int(canvas_width / ratio)))
        if canvas_height == 190 and ratio < canvas_width / canvas_height:
            canvas_width = max(80, int(canvas_height * ratio))
        if mode == "crop":
            scaled = source.scaled(canvas_width, canvas_height, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
            x = max(0, (scaled.width() - canvas_width) // 2)
            y = max(0, (scaled.height() - canvas_height) // 2)
            transformed = scaled.copy(x, y, canvas_width, canvas_height)
        elif mode == "pad":
            transformed = QPixmap(canvas_width, canvas_height)
            transformed.fill(QColor("#181D24"))
            fitted = source.scaled(canvas_width, canvas_height, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            painter = QPainter(transformed)
            painter.drawPixmap((canvas_width - fitted.width()) // 2, (canvas_height - fitted.height()) // 2, fitted)
            painter.end()
        elif mode == "fit":
            transformed = source.scaled(canvas_width, canvas_height, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        else:
            transformed = source.scaled(340, 190, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        self.after.setPixmap(transformed)


class ExportPage(QWidget):
    export_requested = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.project: ProjectConfig | None = None
        self.items: list[DatasetItem] = []
        self.selected_items: list[DatasetItem] = []
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content_widget = QWidget()
        content_widget.setObjectName("Canvas")
        scroll.setWidget(content_widget)
        outer.addWidget(scroll)
        layout = QVBoxLayout(content_widget)
        layout.setContentsMargins(26, 20, 26, 26)
        layout.setSpacing(16)
        layout.addWidget(Heading("export", "Export dataset",
                                 "Save a versioned copy with a manifest. Your originals stay in place.", "success"))
        settings = QHBoxLayout()
        settings.setSpacing(14)
        output, framing = Surface(), Surface()
        settings.addWidget(output, 6)
        settings.addWidget(framing, 5)
        layout.addLayout(settings)
        form = QFormLayout(output)
        sizing = QFormLayout(framing)
        for panel in (form, sizing):
            panel.setContentsMargins(16, 14, 16, 16)
            panel.setSpacing(10)
        form.addRow(Heading("projects", "Files and destination", compact=True))
        sizing.addRow(Heading("crop", "Image size", tone="violet", compact=True))
        self.content = Combo()
        self.content.setAccessibleName("Export content")
        self.content.addItem("All indexed images", "all")
        self.content.addItem("Current selection", "selected")
        self.destination = QLineEdit()
        self.destination.setAccessibleName("Export destination")
        browse = glyph(Button("Browse"), "projects", "primary")
        browse.setProperty("soft", True)
        browse.clicked.connect(self._browse)
        destination_row = QHBoxLayout()
        destination_row.addWidget(self.destination, 1)
        destination_row.addWidget(browse)
        self.layout_combo = Combo()
        self.layout_combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.layout_combo.addItem("Combined image + caption pairs", "combined")
        self.layout_combo.addItem("Separate image and caption folders", "split")
        self.naming = Combo()
        self.naming.addItem("Preserve source names", "preserve")
        self.naming.addItem("Sequential names", "sequential")
        self.transform = Combo()
        self.transform.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.transform.addItem("Keep originals", "none")
        self.transform.addItem("Fit inside target", "fit")
        self.transform.addItem("Crop to fill target", "crop")
        self.transform.addItem("Pad to target", "pad")
        dimensions = QHBoxLayout()
        self.width = QSpinBox(); self.width.setRange(64, 8192); self.width.setValue(1024)
        self.height = QSpinBox(); self.height.setRange(64, 8192); self.height.setValue(1024)
        self.width.setAccessibleName("Target width")
        self.height.setAccessibleName("Target height")
        dimensions.addWidget(self.width); dimensions.addWidget(QLabel("×")); dimensions.addWidget(self.height); dimensions.addStretch()
        form.addRow("Content", self.content)
        form.addRow("Destination", destination_row)
        form.addRow("Folder layout", self.layout_combo)
        form.addRow("Naming", self.naming)
        sizing.addRow("Transform", self.transform)
        sizing.addRow("Target size", dimensions)
        self.framing_note = text_label("", "Muted")
        self.framing_note.setWordWrap(True)
        sizing.addRow(self.framing_note)
        self.compare = TransformCompare()
        layout.addWidget(self.compare)
        self.setup_message = "Open a project to prepare an export."
        self.preflight = QLabel(self.setup_message)
        self.preflight.setObjectName("Secondary")
        self.preflight.setWordWrap(True)
        outer.setContentsMargins(0, 0, 0, 0)
        layout.addStretch()
        dock = Surface()
        dock.setObjectName("Dock")
        footer = QHBoxLayout(dock)
        footer.setContentsMargins(16, 10, 10, 10)
        self.export_indicator = Emblem("info", size=40)
        footer.addWidget(self.export_indicator)
        footer.addSpacing(6)
        self.preflight.setToolTip("Export creates a new versioned folder with a manifest and summary.")
        footer.addWidget(self.preflight, 1)
        self.run_button = glyph(ActionButton("Review and export"), "export", "ink")
        self.run_button.setProperty("large", True)
        self.run_button.setMinimumWidth(195)
        self.run_button.setProperty("primary", True)
        self.run_button.clicked.connect(self._run)
        footer.addWidget(self.run_button)
        strip = QHBoxLayout()
        strip.setContentsMargins(26, 0, 26, 16)
        strip.addWidget(dock)
        outer.addLayout(strip)
        self.transform.currentIndexChanged.connect(self._update_preview)
        self.content.currentIndexChanged.connect(self._update_preview)
        self.content.currentIndexChanged.connect(self._update_summary)
        self.width.valueChanged.connect(self._update_preview)
        self.height.valueChanged.connect(self._update_preview)

    def set_data(self, project: ProjectConfig | None, items: list[DatasetItem], selected: list[DatasetItem] | None = None):
        self.project = project
        self.items = items
        self.selected_items = selected or []
        if project and not self.destination.text():
            configured_base = project.default_output_root or project.image_root
            if configured_base:
                base = Path(configured_base) if project.default_output_root else Path(configured_base).parent
                self.destination.setText(str(base / f"{project.name}-export"))
        self.content.setItemText(1, f"Current selection ({len(self.selected_items)})")
        self.content.blockSignals(True)
        self.content.setCurrentIndex(1 if self.selected_items else 0)
        self.content.blockSignals(False)
        image_ready = bool(project and project.image_root and Path(project.image_root).is_dir())
        if not project:
            message = "Open a project to prepare an export."
        elif not project.image_root:
            message = "Images are not assigned. Edit the workspace before exporting."
        elif not image_ready:
            message = "The configured images folder is unavailable. Update the workspace before exporting."
        else:
            message = ""
        self.setup_message = message
        self._update_summary()
        self.run_button.setEnabled(image_ready and bool(items))
        self._update_preview()

    def _update_summary(self):
        scope = self.selected_items if self.content.currentData() == "selected" else self.items
        missing = sum(not item.caption_exists or item.caption_empty for item in scope)
        note = f"{missing:,} missing or empty captions" if missing else "All captions ready"
        message = f"{len(scope):,} images   ·   {note}" if scope else "No images in this selection."
        self.preflight.setText(self.setup_message or message)
        if self.setup_message or missing or not scope:
            self.export_indicator.set_symbol("alert", "warning")
        else:
            self.export_indicator.set_symbol("check", "success")

    def _update_preview(self):
        mode = self.transform.currentData()
        self.framing_note.setText({
            "none": "Keep each image at its original dimensions. Choose a transform to set a target size.",
            "crop": "Fill the frame by trimming the edges of the image.",
            "fit": "Keep the whole image within the target dimensions, preserving its aspect ratio.",
            "pad": "Add borders to fill the target dimensions without cropping.",
        }[mode])
        transform = mode != "none"
        self.width.setEnabled(transform)
        self.height.setEnabled(transform)
        preview_items = self.selected_items if self.content.currentData() == "selected" else self.items
        self.compare.set_source(
            preview_items[0].image_path if preview_items else None,
            self.transform.currentData(), self.width.value(), self.height.value(),
        )

    def _browse(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose export parent folder")
        if folder and self.project:
            self.destination.setText(str(Path(folder) / f"{self.project.name}-export"))

    def _run(self):
        selected = self.selected_items if self.content.currentData() == "selected" else self.items
        if not self.project or not selected or not self.destination.text().strip():
            warning(self, "Export needs more information", "Open a project, select content, and choose a destination.")
            return
        self.export_requested.emit({
            "items": selected, "destination": self.destination.text().strip(),
            "layout": self.layout_combo.currentData(), "naming": self.naming.currentData(),
            "transform_mode": self.transform.currentData(), "width": self.width.value(), "height": self.height.value(),
        })


class MainWindow(QMainWindow):
    def __init__(self, repository: AppRepository | None = None):
        super().__init__()
        self.repository = repository or AppRepository()
        self.task_manager = TaskManager(self.repository, self)
        self.task_manager.task_updated.connect(self._task_updated)
        self.task_manager.task_finished.connect(self._task_finished)
        self._callbacks: dict[str, callable] = {}
        self._scan_revisions: dict[str, int] = {}
        self._after_saves = None
        self.current_project: ProjectConfig | None = None
        self.items: list[DatasetItem] = []
        self.issues: list[ValidationIssue] = []
        self.readiness: ReadinessState | None = None
        self.export_selection: list[DatasetItem] = []
        self.theme_name = "dark"
        self.motion_enabled = system_motion()
        self._motion_preference = True
        self._system_motion = self.motion_enabled
        self.watcher = DatasetMonitor(self)
        self.setWindowTitle("LoRA Dataset Organiser")
        self.resize(1440, 900)
        self.setMinimumSize(960, 640)
        self._build_ui()
        self._refresh_projects()

    def _build_ui(self):
        root_widget = QWidget()
        root_widget.setObjectName("AppRoot")
        root = QHBoxLayout(root_widget)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.nav = Rail()
        self.nav.setFixedWidth(200)
        nav_layout = QVBoxLayout(self.nav)
        nav_layout.setContentsMargins(12, 18, 12, 12)
        nav_layout.setSpacing(6)
        brand_row = QHBoxLayout()
        mark = QLabel()
        mark.setPixmap(icon("brand").pixmap(40, 40))
        brand_row.addWidget(mark, 0, Qt.AlignmentFlag.AlignCenter)
        self.brand = QWidget()
        brand = QVBoxLayout(self.brand)
        brand.setContentsMargins(3, 0, 0, 0)
        brand.setSpacing(0)
        name = QLabel("LoRA")
        name.setObjectName("Brand")
        description = QLabel("Dataset Organiser")
        description.setObjectName("Muted")
        brand.addWidget(name)
        brand.addWidget(description)
        brand_row.addWidget(self.brand, 1)
        nav_layout.addLayout(brand_row)
        nav_layout.addSpacing(24)
        self.nav_label = QLabel("   LIBRARY")
        self.nav_label.setObjectName("Overline")
        nav_layout.addWidget(self.nav_label)
        self.nav_buttons = []
        for index, (label, glyph) in enumerate((
            ("Projects", "projects"), ("Workspace", "images"), ("Quality", "quality"), ("Export", "export"),
            ("History & Trash", "activity"),
        )):
            button = Button(label)
            button.setObjectName("Nav")
            button.setAccessibleName(label)
            button.setProperty("glyph", glyph)
            button.setIconSize(QSize(21, 21))
            button.setCheckable(True)
            button.setEnabled(index == 0)
            button.clicked.connect(lambda checked=False, page=index: self._show_page(page))
            button.installEventFilter(self.nav)
            nav_layout.addWidget(button)
            self.nav_buttons.append((button, label))
        nav_layout.addStretch()
        nav_layout.addWidget(line())
        nav_layout.addSpacing(4)
        self.theme_button = Button()
        self.theme_button.setObjectName("Theme")
        self.theme_button.clicked.connect(self._cycle_theme)
        nav_layout.addWidget(self.theme_button)
        self.motion_button = Switch("Motion")
        self.motion_button.show_state(self.motion_enabled)
        self.motion_button.setToolTip("Animate transitions and feedback")
        self.motion_button.toggled.connect(self._toggle_motion)
        nav_layout.addWidget(self.motion_button)
        root.addWidget(self.nav)
        body = QVBoxLayout()
        body.setSpacing(0)
        self.context = DatasetContextBar()
        self.setWindowIcon(icon("brand"))
        self.context.task_center_requested.connect(self.toggle_tasks)
        body.addWidget(self.context)
        self.stack = QStackedWidget()
        self.projects = ProjectsPage()
        self.workspace = WorkspacePage()
        self.workspace.repository = self.repository
        self.watcher.changed.connect(self.workspace.show_external_change)
        self.quality = QualityPage()
        self.export = ExportPage()
        self.history = HistoryPage(self.repository)
        self.history.restore_requested.connect(self._review_restore)
        for page in (self.projects, self.workspace, self.quality, self.export, self.history):
            self.stack.addWidget(page)
        body.addWidget(self.stack, 1)
        root.addLayout(body, 1)

        self.task_container = Surface(root_widget)
        self.task_container.hide()
        task_layout = QVBoxLayout(self.task_container)
        task_layout.setSizeConstraint(QVBoxLayout.SizeConstraint.SetNoConstraint)
        self.task_center = TaskCenter()
        self.task_center.close_button.clicked.connect(self.toggle_tasks)
        self.task_center.cancel_requested.connect(self.task_manager.cancel)
        self.task_center.action_requested.connect(self._task_action)
        task_layout.addWidget(self.task_center)
        for task in self.task_manager.tasks.values():
            self.task_center.update_task(task)
        self.task_animation = Tween(self.task_container, self._task_height)
        self._tasks_open = False
        self._drawer_height = 0
        QShortcut(QKeySequence("Escape"), self.task_container, activated=self.toggle_tasks,
                  context=Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.setCentralWidget(root_widget)
        self.page_fade = Fade(self.stack)
        self._actions = {
            "index": self.workspace.rescan_button, "captions": self.workspace.create_button,
            "caption_batch": self.workspace.batch_button, "trash": self.workspace.trash_button,
            "rename": self.workspace.rename_button, "export": self.export.run_button,
        }
        self._running = {}
        self._theme_changed()
        QApplication.styleHints().colorSchemeChanged.connect(self._system_theme)
        self.projects.create_requested.connect(self._create_project)
        self.projects.open_requested.connect(self._open_project_by_id)
        self.projects.rename_requested.connect(self._rename_project)
        self.projects.edit_requested.connect(self._edit_project_by_id)
        self.projects.delete_requested.connect(self._delete_project)
        self.workspace.rescan_requested.connect(self._start_scan)
        self.workspace.create_captions_requested.connect(self._create_missing_captions)
        self.workspace.save_caption_requested.connect(self._save_caption)
        self.workspace.batch_caption_requested.connect(self._batch_captions)
        self.workspace.trash_requested.connect(self._trash_items)
        self.workspace.rename_requested.connect(self._rename_dataset)
        self.workspace.export_selection_requested.connect(self._open_export_selection)
        self.workspace.edit_workspace_requested.connect(self._edit_current_workspace)
        self.quality.issue_activated.connect(self._show_issue)
        self.export.export_requested.connect(self._start_export)

    def _show_page(self, index: int):
        if index and not self.current_project:
            notice(self, "Open a project", "Create or open a dataset project first.")
            index = 0
        previous = self.stack.currentWidget()
        if self.stack.currentIndex() != index and self.motion_enabled and self.stack.isVisible():
            self.page_fade.cover(previous.grab(), self.stack.rect())
        self.stack.setCurrentIndex(index)
        self._select_nav(index)
        self.nav_buttons[index][0].setFocus()
        if self._tasks_open:
            self.toggle_tasks()
        if index == 2:
            self._refresh_quality()
        elif index == 3:
            self.export.set_data(self.current_project, self.items, self.export_selection)

        elif index == 4:
            self.history.reload(self.current_project)
            self._sync_actions()

    def _refresh_projects(self):
        projects = self.repository.list_projects()
        counts, stats = {}, {}
        for project in projects:
            items = self.repository.list_items(project.id)
            counts[project.id] = len(items)
            ready = sum(item.caption_exists and not item.caption_empty for item in items)
            previews = [item.thumbnail_path for item in items if item.thumbnail_path]
            stats[project.id] = (ready, previews[:3])
        self.projects.set_projects(projects, counts, stats)

    def _create_project(self):
        dialog = WorkspaceEditorDialog(parent=self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        project = dialog.values()
        if not project:
            return
        try:
            self.repository.save_project(project)
        except ValueError as error:
            warning(self, "Workspace name already used", str(error))
            return
        self._refresh_projects()
        self._open_project(project)

    def _open_project_by_id(self, project_id: str):
        project = self.repository.get_project(project_id)
        if not project:
            return
        self._open_project(project)

    def _wait_for_captions(self, resume) -> bool:
        """Finish every queued revision without blocking Qt or running a nested event loop."""
        page = self.workspace
        page._flush_pending_caption()
        if page._saving_revisions:
            self._after_saves = resume
            return True
        for draft in page._caption_drafts.values():
            if not draft.backed_up:
                page._back_up(draft)
                if not draft.backed_up:
                    warning(self, "Caption still unsaved",
                            "Neither the caption nor its recovery copy could be written. Retry before leaving.")
                    return True
        return False

    def _open_project(self, project: ProjectConfig):
        if self._wait_for_captions(lambda: self._open_project_by_id(project.id)):
            return
        if _context(self.current_project) != _context(project):
            self.export_selection = []
            self.export.destination.clear()
        self.current_project = project
        self.repository.mark_project_opened(project.id)
        self.items = self.repository.list_items(project.id)
        self._apply_dataset_state()
        self._show_page(1)
        if self.workspace.grid.isVisible():
            self.workspace.grid.setFocus()
        if project.image_root and Path(project.image_root).is_dir():
            self._start_scan()

    def _rename_project(self, project_id: str):
        project = self.repository.get_project(project_id)
        if not project:
            return
        dialog = ActionDialog(self, "Rename workspace", "This changes the name in your library. Files stay in place.",
                              symbol="edit", action="Rename", name=project.name)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        name = dialog.name.text()
        if name.strip() == project.name:
            return
        if not name.strip():
            warning(self, "Name required", "Workspace name cannot be empty.")
            return
        updated = replace(project, name=name.strip(), updated_at=utc_now())
        try:
            self.repository.update_project(updated)
        except ValueError as error:
            warning(self, "Workspace name already used", str(error))
            return
        if self.current_project and self.current_project.id == project_id:
            self.current_project = updated
            self.export.destination.clear()
            self._apply_dataset_state()
        self._refresh_projects()

    def _edit_project_by_id(self, project_id: str):
        project = self.repository.get_project(project_id)
        if project:
            self._edit_workspace(project)

    def _edit_current_workspace(self):
        if self.current_project:
            self._edit_workspace(self.current_project)

    def _edit_workspace(self, project: ProjectConfig):
        if (self.current_project and project.id == self.current_project.id
                and self._wait_for_captions(lambda: self._edit_project_by_id(project.id))):
            return
        if self.task_manager.has_active_mutating_task(project.id):
            notice(
                self, "Workspace is busy",
                "Wait for the current file-changing task to finish before editing workspace settings.",
            )
            return
        dialog = WorkspaceEditorDialog(project, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        updated = dialog.values()
        if not updated:
            return
        folder_changed = (
            project.image_root != updated.image_root
            or project.caption_mode != updated.caption_mode
            or project.caption_root != updated.caption_root
        )
        output_changed = project.default_output_root != updated.default_output_root
        if folder_changed and self.task_manager.has_active_task(project.id):
            notice(
                self, "Scan still running",
                "Wait for active scanning or analysis to finish before changing dataset folders.",
            )
            return
        try:
            self.repository.update_project(updated)
        except ValueError as error:
            warning(self, "Workspace name already used", str(error))
            return
        if folder_changed:
            self._invalidate_scan(project.id)
            self.repository.clear_project_items(project.id)
        if self.current_project and self.current_project.id == project.id:
            self.current_project = updated
            if output_changed:
                self.export.destination.clear()
            if folder_changed:
                self.items = []
                self.export_selection = []
            self._apply_dataset_state()
            if folder_changed and updated.image_root and Path(updated.image_root).is_dir():
                self._start_scan()
        self._refresh_projects()

    def _delete_project(self, project_id: str):
        if (self.current_project and project_id == self.current_project.id
                and self._wait_for_captions(lambda: self._delete_project(project_id))):
            return
        if self.repository.list_drafts(project_id):
            notice(self, "Unsaved captions", "Open the workspace and review recovered captions before deleting it.")
            return
        project = self.repository.get_project(project_id)
        if not project:
            return
        if self.task_manager.has_active_task(project_id):
            notice(
                self, "Workspace is busy", "Wait for active tasks to finish before deleting this workspace."
            )
            return
        if DeleteWorkspaceDialog(project.name, self).exec() == QDialog.DialogCode.Accepted:
            self._invalidate_scan(project_id)
            self.repository.delete_workspace(project_id)
            self.task_manager.forget_project_history(project_id)
            self.task_center.remove_project_tasks(project_id)
            if self.current_project and self.current_project.id == project_id:
                self.watcher.reset()
                self.history.reload(None)
                self.current_project = None
                self.items = []
                self.issues = []
                self.readiness = None
                self.export_selection = []
                self.context.set_context(None, 0, None)
                for button, _ in self.nav_buttons[1:]:
                    button.setEnabled(False)
                self._show_page(0)
            self._refresh_projects()

    def _invalidate_scan(self, project_id: str) -> int:
        revision = self._scan_revisions.get(project_id, 0) + 1
        self._scan_revisions[project_id] = revision
        return revision

    def _start_scan(self):
        if not self.current_project or not self.current_project.image_root:
            return
        if not Path(self.current_project.image_root).is_dir():
            return
        if self._wait_for_captions(self._start_scan):
            return
        project = self.current_project
        revision = self._invalidate_scan(project.id)

        def work(progress, cancel):
            return scan_project(project, progress, cancel, include_hashes=True)

        self._submit("Scan and analyze dataset", "index", work, project.id, False,
                     lambda result: self._scan_finished(project, revision, result))

    def _scan_finished(self, project: ProjectConfig, revision: int, result):
        if (not isinstance(result, list) or self._scan_revisions.get(project.id) != revision
                or _context(self.repository.get_project(project.id)) != _context(project)
                or any(not isinstance(item, DatasetItem) or item.project_id != project.id for item in result)):
            return
        self.repository.replace_items(project.id, result)
        if _context(self.current_project) == _context(project):
            self.items = result
            indexed = {item.id: item for item in result}
            self.export_selection = [indexed[item.id] for item in self.export_selection
                                     if item.project_id == project.id and item.id in indexed]
            self._apply_dataset_state()
        self._refresh_projects()

    def _apply_dataset_state(self):
        if not self.current_project:
            return
        self.issues = validate_dataset(self.current_project, self.items)
        self.readiness = readiness_state(self.issues)
        self.context.set_context(self.current_project, len(self.items), self.readiness)
        if self.workspace.project != self.current_project:
            for button in self._actions.values():
                button.clear_feedback(immediate=True)
        self.workspace.set_data(self.current_project, self.items)
        self.quality.set_data(self.items, self.issues, self.readiness)
        self.export.set_data(self.current_project, self.items, self.export_selection)
        image_ready = bool(
            self.current_project.image_root and Path(self.current_project.image_root).is_dir()
        )
        self.nav_buttons[1][0].setEnabled(True)
        self.nav_buttons[2][0].setEnabled(True)
        self.nav_buttons[3][0].setEnabled(image_ready)
        self.nav_buttons[4][0].setEnabled(True)
        orphans = [path for issue in self.issues if issue.code == "captions.orphan" for path in issue.paths]
        self.watcher.reset(self.current_project, self.items, orphans)
        if self.stack.currentWidget() is self.history:
            self.history.reload(self.current_project)
        self._sync_actions()

    def _ready_to_write(self, items, resume) -> bool:
        """Resolve inline edits before taking a batch snapshot or moving a pair."""
        project = self.current_project
        if not project or any(item.project_id != project.id for item in items):
            return False
        if self._wait_for_captions(resume):
            return False
        if self.workspace.writes_locked:
            notice(self, "Workspace is busy", "Wait for the current operation to finish, then try again.")
            return False
        if any(item.id in self.workspace._caption_drafts for item in items):
            notice(self, "Unsaved captions", "Review and save the affected drafts first.")
            return False
        return True

    def _refresh_after_write(self, project: ProjectConfig, result):
        self._invalidate_scan(project.id)
        if _context(self.repository.get_project(project.id)) != _context(project):
            return
        # An interrupted refresh must never leave old filenames actionable after a move.
        moved = isinstance(result, OperationResult) and result.operation in {"sequential_rename", "trash", "restore"}
        active = _context(self.current_project) == _context(project)
        if moved or not active:
            self.repository.clear_project_items(project.id)
            if active:
                self.export_selection = []
                self.items = []
                self._apply_dataset_state()
            self._refresh_projects()
        if active:
            self._start_scan()

    def _create_missing_captions(self):
        if not self.current_project:
            return
        if self.current_project.resolved_caption_root() is None:
            notice(
                self, "Configure captions",
                "Edit this workspace and choose where caption files should be stored.",
            )
            return
        if not self._ready_to_write(self.items, self._create_missing_captions):
            return
        missing = [item for item in self.items if not item.caption_exists]
        if not missing:
            notice(self, "Captions already exist", "Every indexed image already has a caption file.")
            return
        project = self.current_project
        work = lambda progress, cancel: create_missing_captions(project, missing, progress, cancel)
        self._submit("Create missing captions", "captions", work, project.id, True, lambda result: self._refresh_after_write(project, result))

    def _save_caption(self, item: DatasetItem, text: str, revision: int):
        project = (
            self.current_project
            if self.current_project and self.current_project.id == item.project_id
            else self.repository.get_project(item.project_id)
        )
        if not project or _context(project) != _context(self.workspace.project):
            self.workspace.caption_save_failed(item.id, revision, "Workspace is no longer available.")
            return
        if project.resolved_caption_root() is None:
            notice(self, "Configure captions", "Choose a caption location before saving.")
            self.workspace.caption_save_failed(item.id, revision, "Caption location is not configured.")
            return
        self._invalidate_scan(project.id)
        work = lambda progress, cancel: save_caption(item, project, text, self.repository)
        self._submit(
            "Save caption", "caption_save", work, project.id, True,
            lambda result: self._caption_saved(result, project.id, item, text, revision),
        )

    def _caption_saved(
        self,
        result,
        project_id: str,
        item: DatasetItem,
        text: str,
        revision: int,
    ):
        if isinstance(result, OperationResult) and result.success:
            self._invalidate_scan(project_id)
            caption_path = result.details.get("caption_path")
            self.repository.clear_draft(project_id, item.image_path, caption_path, text)
            project = self.repository.get_project(project_id)
            caption_root = project.resolved_caption_root() if project else None
            try:
                caption_relative = Path(caption_path).relative_to(caption_root).as_posix() if caption_root else Path(caption_path).name
            except ValueError:
                caption_relative = Path(caption_path).name
            updated = replace(
                item, caption_path=caption_path, caption_relative_path=caption_relative,
                caption_exists=True, caption_empty=not text.strip(), caption_text=text,
                caption_digest=result.details.get("digest"),
            )
            indexed_items = (
                self.items
                if self.current_project and self.current_project.id == project_id
                else self.repository.list_items(project_id)
            )
            indexed_items = [updated if candidate.id == item.id else candidate for candidate in indexed_items]
            self.repository.replace_items(project_id, indexed_items)
            if self.current_project and self.current_project.id == project_id:
                self.items = indexed_items
                self.export_selection = [
                    updated if candidate.id == item.id else candidate
                    for candidate in self.export_selection
                ]
                self.workspace.caption_save_succeeded(
                    updated, text, revision, created=not item.caption_exists
                )
                self.issues = validate_dataset(self.current_project, self.items)
                self.readiness = readiness_state(self.issues)
                self.context.set_context(self.current_project, len(self.items), self.readiness)
                self.quality.set_data(self.items, self.issues, self.readiness)
                self.export.set_data(self.current_project, self.items, self.export_selection)
                self.projects.update_caption_count(project_id, indexed_items)
                self.watcher.saved(updated)
                if self.stack.currentWidget() is self.history:
                    self.history.reload(self.current_project)
                self.workspace.recovery.setVisible(bool(self.repository.list_drafts(project_id)))
            return

        error = "Caption could not be saved."
        if isinstance(result, OperationResult) and result.errors:
            error = result.errors[0]
        elif isinstance(result, str):
            error = result
        if self.current_project and self.current_project.id == project_id:
            self.workspace.caption_save_failed(item.id, revision, error)
            self.workspace.recovery.setVisible(bool(self.repository.list_drafts(project_id)))

    def _current_items(self, selected: list[DatasetItem]) -> list[DatasetItem]:
        indexed = {item.id: item for item in self.items}
        if any(item.id not in indexed or indexed[item.id].image_path != item.image_path for item in selected):
            notice(self, "Selection changed", "Review the updated dataset and select the images again.")
            return []
        return [indexed[item.id] for item in selected]

    def _batch_captions(self, selected: list[DatasetItem]):
        if not selected or not self.current_project:
            notice(self, "Select images", "Select one or more images with captions first.")
            return
        if self.current_project.resolved_caption_root() is None:
            notice(self, "Configure captions", "Choose a caption location before editing captions.")
            return
        if not self._ready_to_write(selected, lambda: self._batch_captions(selected)):
            return
        selected = self._current_items(selected)
        if not selected:
            return
        project = self.current_project
        revision = self._scan_revisions.get(project.id)

        def preview(exclusions):
            if (not isinstance(exclusions, dict) or _context(project) != _context(self.current_project)
                    or revision != self._scan_revisions.get(project.id)):
                return
            dialog = BatchCaptionDialog(selected, self, exclusions)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            mode, value, replacement = dialog.values()
            if not value:
                return
            repository = self.repository
            eligible = [item for item in selected if item.id not in exclusions]
            skipped = tuple(item.image_relative_path for item in selected if item.id in exclusions)

            def work(progress, cancel):
                result = batch_update_captions(project, eligible, mode, value, replacement,
                                               progress, cancel, repository)
                return replace(result, skipped=result.skipped + skipped)

            self._submit("Batch edit captions", "caption_batch", work, project.id, True,
                         lambda result: self._refresh_after_write(project, result))

        self._submit("Check selected captions", "preflight",
                     lambda progress, cancel: batch_exclusions(selected, cancel), project.id, False, preview)

    def _trash_items(self, selected: list[DatasetItem]):
        if not selected or not self.current_project:
            notice(self, "Select images", "Select the images you want to move to project trash.")
            return
        if not self._ready_to_write(selected, lambda: self._trash_items(selected)):
            return
        selected = self._current_items(selected)
        if not selected:
            return
        dialog = ActionDialog(
            self, "Move to trash?",
            f"The selected images ({len(selected):,}) and their matching captions will move to recoverable project trash.",
            symbol="trash", tone="danger", action="Move to trash",
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        project = self.current_project
        work = lambda progress, cancel: trash_items(project, selected, self.repository, progress, cancel)
        self._submit("Move images to trash", "trash", work, project.id, True, lambda result: self._refresh_after_write(project, result))

    def _rename_dataset(self):
        if not self.current_project or not self.items:
            return
        if not self._ready_to_write(self.items, self._rename_dataset):
            return
        project = self.current_project
        try:
            plan = plan_sequential_rename(self.current_project, self.items)
        except ValueError as error:
            notice(self, "Workspace setup required", str(error))
            return
        if plan.conflicts:
            failure(self, "Rename conflicts", "Resolve the following caption or destination conflicts before renaming.\n\n" + "\n".join(plan.conflicts[:8]))
            return
        dialog = ActionDialog(
            self, "Rename all files?",
            f"This assigns sequential names to {plan.estimated_items:,} image and caption pairs. "
            "The app will save a record of the original names.",
            symbol="edit", tone="warning", action="Rename all",
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        work = lambda progress, cancel: execute_rename(plan, self.repository, progress, cancel)
        self._submit("Sequential rename", "rename", work, self.current_project.id, True, lambda result: self._refresh_after_write(project, result))

    def _open_export_selection(self, selected: list[DatasetItem]):
        if not selected:
            notice(self, "Select images", "Select one or more images to export.")
            return
        if not self.current_project or any(item.project_id != self.current_project.id for item in selected):
            return
        self.export_selection = selected
        self.export.set_data(self.current_project, self.items, selected)
        self._show_page(3)

    def _start_export(self, options: dict):
        if not self.current_project or not self.current_project.image_root:
            return
        project = self.current_project
        if not self._ready_to_write(options["items"], lambda: self._start_export(options)):
            return
        options = dict(options)
        items = self._current_items(options.pop("items"))
        if not items:
            return
        dialog = ActionDialog(
            self, "Export dataset?",
            f"Create a new versioned folder for {len(items):,} images and their available captions?\n\n"
            f"{options['destination']}",
            symbol="export", tone="success", action="Export dataset",
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        work = lambda progress, cancel: export_dataset(project, items, progress=progress, cancel_event=cancel, **options)
        self._submit("Export dataset", "export", work, project.id, True, self._export_finished)

    def _export_finished(self, result):
        if isinstance(result, OperationResult) and result.success:
            notice(self, "Export complete",
                   f"Your dataset is ready.\n\n{result.output_path}\n\nWarnings: {len(result.warnings)}",
                   "check", "success")

    def _refresh_quality(self):
        if self.current_project:
            self.issues = validate_dataset(self.current_project, self.items)
            self.readiness = readiness_state(self.issues)
            self.quality.set_data(self.items, self.issues, self.readiness)
            self.context.set_context(self.current_project, len(self.items), self.readiness)
            self.context.set_scanning(self.workspace.grid.loading, self.readiness)

    def _show_issue(self, issue: ValidationIssue):
        dialog = QDialog(self)
        dialog.setWindowTitle(issue.title)
        dialog.resize(760, 528)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(12)
        title = Heading("copy" if issue.code.startswith("duplicates") else "alert", issue.title,
                        tone="danger" if issue.severity == Severity.BLOCKER else "warning")
        explanation = QLabel(issue.explanation); explanation.setWordWrap(True)
        recommendation = QLabel("Recommended action: " + issue.recommendation); recommendation.setWordWrap(True); recommendation.setObjectName("Secondary")
        layout.addWidget(title); layout.addWidget(explanation); layout.addWidget(recommendation)
        by_id = {item.id: item for item in self.items}
        affected_items = [by_id[item_id] for item_id in issue.affected_item_ids if item_id in by_id]
        if issue.code.startswith("duplicates") and len(affected_items) >= 2:
            comparison = QHBoxLayout()
            for item in affected_items[:2]:
                card = Surface()
                card_layout = QVBoxLayout(card)
                image = QLabel()
                image.setAlignment(Qt.AlignmentFlag.AlignCenter)
                image.setMinimumHeight(220)
                pixmap = QPixmap(item.thumbnail_path or item.image_path)
                image.setPixmap(pixmap.scaled(
                    300, 220, Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                ))
                name = PathLabel(item.image_relative_path)
                name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
                name.setToolTip(item.image_relative_path)
                name.setObjectName("Heading")
                caption = QPlainTextEdit()
                caption.setReadOnly(True)
                caption.setAccessibleName("Caption for " + item.image_relative_path)
                caption.setPlainText(item.caption_text or "No caption")
                caption.setFixedHeight(78)
                card_layout.addWidget(image, 1)
                card_layout.addWidget(name)
                card_layout.addWidget(caption)
                comparison.addWidget(card)
            layout.addLayout(comparison, 1)
        else:
            affected = QListWidget()
            for item in affected_items:
                row = QListWidgetItem(item.image_relative_path)
                row.setIcon(QIcon(item.thumbnail_path or item.image_path))
                row.setSizeHint(QSize(400, 72))
                affected.addItem(row)
            layout.addWidget(affected, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject); buttons.accepted.connect(dialog.accept)
        layout.addWidget(buttons)
        dialog.exec()
        dialog.deleteLater()

    def _review_restore(self, token):
        project = self.current_project
        if not project or not token or not self._ready_to_write(self.items, lambda: self._review_restore(token)):
            return
        repository = self.repository

        def check(progress, cancel):
            return tuple(restore_conflicts(repository.history_entry(token), project))

        def confirm(errors):
            if not isinstance(errors, tuple) or _context(self.current_project) != _context(project):
                return
            if errors:
                warning(self, "Restore blocked", "No files were changed. Resolve these conflicts first.\n\n"
                        + "\n".join(errors[:8]))
                return
            if self.stack.currentWidget() is not self.history or self.history.token != token:
                return
            entry = repository.history_entry(token)
            if not entry:
                self.history.reload(project)
                return
            count = len(entry.get("moves", entry.get("edits", [])))
            action = "Undo edit" if "edits" in entry else "Restore files"
            dialog = ActionDialog(self, f"{action}?", f"All {count:,} files passed the conflict check. "
                                  "Restore their previous state? Files will be checked again before any changes.",
                                  symbol="refresh", tone="warning", action=action)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return

            def work(progress, cancel):
                return restore_operation(token, repository, progress, cancel, project)

            self._submit(action, "restore", work, project.id, True,
                         lambda result: self._refresh_after_write(project, result))

        self._submit("Check restore conflicts", "preflight", check, project.id, False, confirm)

    def _task_action(self, task_id: str, action: str):
        task = self.task_manager.tasks.get(task_id)
        if not task:
            return
        if action == "output" and task.output_path:
            path = Path(task.output_path)
            if not path.is_dir() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
                warning(self, "Output unavailable", "Check that the export folder is still accessible.")
        elif action == "log" and task.diagnostic_log_path:
            try:
                text = Path(task.diagnostic_log_path).read_text(encoding="utf-8")
            except OSError as exc:
                warning(self, "Log unavailable", str(exc))
                return
            dialog = QDialog(self)
            dialog.setWindowTitle(task.title)
            dialog.resize(680, 460)
            layout = QVBoxLayout(dialog)
            layout.addWidget(Heading("activity", task.title, task.result_summary, compact=True))
            log = QPlainTextEdit()
            log.setReadOnly(True)
            log.setPlainText(text)
            layout.addWidget(log, 1)
            close = Button("Close")
            close.clicked.connect(dialog.accept)
            layout.addWidget(close)
            dialog.exec()
        elif action == "retry" and task.retry:
            project = self.current_project
            if not project or project.id != task.project_id:
                notice(self, "Open the original workspace", "Retry from the workspace where this task ran.")
                return
            retry = task.retry
            selected = retry_items(project, self.items, retry)
            if not selected:
                notice(self, "No safe retries", "The files changed or are no longer available. Rescan and review them.")
                return
            if not self._ready_to_write(selected, lambda: self._task_action(task_id, action)):
                return
            confirm = ActionDialog(self, "Retry failed files?",
                                   f"Retry {len(selected)} eligible files from {task.title}. "
                                   "Successful files and conflicts will be skipped.",
                                   symbol="refresh", action="Retry")
            if confirm.exec() != QDialog.DialogCode.Accepted:
                return
            repository = self.repository

            def work(progress, cancel):
                if retry["kind"] == "captions":
                    return create_missing_captions(project, selected, progress, cancel)
                return batch_update_captions(project, selected, retry["mode"], retry["value"],
                                             retry["replacement"], progress, cancel, repository)

            self._submit("Retry failed files", retry["kind"], work, project.id, True,
                         lambda result: self._refresh_after_write(project, result))
            task.retry = {}
            repository.save_task(task)
            self.task_center.update_task(task)

    def _submit(self, title, operation_type, function, project_id, mutating, callback=None):
        if mutating and operation_type in {"caption_batch", "captions", "trash", "rename", "restore"}:
            self._invalidate_scan(project_id)
        task_id = self.task_manager.submit(title, operation_type, function, project_id, mutating)
        if callback:
            self._callbacks[task_id] = callback
        self.context.task_button.setAccessibleDescription(f"Started {title}")
        return task_id

    def _task_updated(self, task):
        self.task_center.update_task(task)
        terminal = task.status in {TaskStatus.COMPLETED, TaskStatus.COMPLETED_WARNINGS,
                                  TaskStatus.CANCELLED, TaskStatus.FAILED}
        if terminal:
            self._running.pop(task.id, None)
        else:
            self._running[task.id] = task
        self.context.set_task(next(reversed(self._running.values()), None))
        if self.current_project and task.project_id == self.current_project.id:
            if terminal and task.operation_type in self._actions:
                tone = {TaskStatus.COMPLETED: "success", TaskStatus.FAILED: "danger"}.get(task.status, "warning")
                message = "Warnings" if task.status == TaskStatus.COMPLETED_WARNINGS else task.status.value.title()
                self._actions[task.operation_type].present(message, busy=False, tone=tone)
            self._sync_actions()

    def _sync_actions(self):
        active = {task.operation_type: task for task in self._running.values()
                  if self.current_project and task.project_id == self.current_project.id}
        for key, button in self._actions.items():
            task = active.get(key)
            if task:
                progress = task.current / task.total if task.total > 0 else None
                text = f"{progress:.0%}" if progress is not None else "Working…"
                if task.status == TaskStatus.CANCELLING:
                    text = "Stopping…"
                button.present(text, progress)
            elif button.busy:
                button.clear_feedback(immediate=True)
        locked = bool(active.keys() & {"caption_batch", "captions", "trash", "rename", "index", "restore", "preflight"})
        self.watcher.set_paused(locked or "caption_save" in active)
        self.history.set_busy(locked or "caption_save" in active)
        if self.workspace.writes_locked != locked:
            self.workspace.writes_locked = locked
            self.workspace._update_caption_controls()
        self.workspace.banner_scan.setEnabled("index" not in active)
        self.workspace.grid.set_loading("index" in active)
        self.context.set_scanning(self.workspace.grid.loading, self.readiness)

    def _task_finished(self, task_id: str, result):
        callback = self._callbacks.pop(task_id, None)
        task = self.task_manager.tasks.get(task_id)
        handled_inline = bool(task and task.operation_type == "caption_save")
        if callback:
            callback(result)
        if isinstance(result, str) and not handled_inline:
            failure(self, "Task failed", result.strip().splitlines()[-1])
        elif (isinstance(result, OperationResult) and not result.success and not handled_inline
              and (result.errors or not result.cancelled)):
            failure(self, "Operation did not complete", "\n".join(result.errors) or "The operation did not complete.")
        if handled_inline and self._after_saves and not self.workspace._saving_revisions:
            resume, self._after_saves = self._after_saves, None
            resume()
        if not self._running:
            self.context.task_button.setAccessibleDescription("View task history")

    def _task_height(self, height):
        self._drawer_height = height
        width = min(500, self.width() - self.nav.width() - 32)
        self.task_container.setGeometry(self.width() - width - 16, self.context.height() + 4, width, height)
        if not height and not self._tasks_open:
            self.task_container.hide()

    def toggle_tasks(self):
        self._tasks_open = not self._tasks_open
        target = min(418, self.height()-145) if self._tasks_open else 0
        if self._tasks_open:
            self._task_height(self._drawer_height)
            self.task_container.show()
            self.task_container.raise_()
            if self.task_center.list.isVisible():
                self.task_center.list.setFocus()
            else:
                self.task_center.close_button.setFocus()
        else:
            self.context.task_button.setFocus()
        self.task_animation.move(self._drawer_height, target, 240 if target else 150,
                                 QEasingCurve.Type.OutCubic if target else QEasingCurve.Type.InQuad)

    def _select_nav(self, index, animate=True):
        p = colors(self)
        for i, (button, _) in enumerate(self.nav_buttons):
            button.setChecked(i == index)
            button.setIcon(icon(button.property("glyph"), p["primary" if i == index else "secondary"]))
        self.nav.select(self.nav_buttons[index][0], animate)

    def _cycle_theme(self):
        order = ["dark", "light", "system"]
        self.theme_name = order[(order.index(self.theme_name) + 1) % len(order)]
        self._theme_changed()

    def _system_theme(self, scheme):
        if self.theme_name == "system":
            self._theme_changed()

    def _theme_changed(self):
        applied = self.theme_name
        if applied == "system":
            applied = "dark" if QApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark else "light"
        self.setProperty("lightTheme", applied == "light")
        QApplication.instance().setStyleSheet(stylesheet(applied))
        self._select_nav(self.stack.currentIndex(), False)
        if self.stack.currentWidget() is self.history:
            self.history.reload(self.current_project)
        refresh_glyphs(self)
        self._rail_labels(self.width() < 1090)
        self.theme_button.setIcon(icon({"dark":"moon", "light":"sun", "system":"system"}[self.theme_name],
                                       colors(self)["secondary"]))
        for button in self.projects.new_buttons:
            button.setIcon(icon("plus", colors(self)["ink"]))

    def _toggle_motion(self, enabled):
        self._motion_preference = enabled
        self._sync_motion()

    def _sync_motion(self):
        allowed = system_motion()
        self._system_motion = allowed
        self.motion_enabled = allowed and self._motion_preference
        self.motion_button.show_state(self.motion_enabled)
        self.motion_button.setEnabled(allowed)
        self.motion_button.setToolTip("Animate interface feedback" if allowed else "Motion disabled by system settings")
        if not self.motion_enabled:
            for tween in self.findChildren(Tween):
                tween.settle()
        for control in [self.workspace.grid, *self.findChildren(ActionButton)]:
            control.sync_motion()

    def _rail_labels(self, compact):
        self.nav.setFixedWidth(78 if compact else 200)
        self.brand.setVisible(not compact)
        self.nav_label.setVisible(not compact)
        theme = self.theme_name.title() + " theme"
        self.theme_button.setAccessibleName(theme + ". Change theme")
        for button, label in [*self.nav_buttons, (self.theme_button, theme)]:
            button.setText("" if compact else "  " + label.replace("&", "&&"))
            button.setToolTip(label)
            if button.property("compact") != compact:
                button.setProperty("compact", compact)
                button.style().unpolish(button)
                button.style().polish(button)

    def resizeEvent(self, event):
        self.workspace.set_compact(event.size().width() < 1280)
        self._rail_labels(event.size().width() < 1090)
        self.page_fade.fade.settle()
        if self._tasks_open:
            self._task_height(self._drawer_height)
        super().resizeEvent(event)

    def changeEvent(self, event):
        super().changeEvent(event)
        if (event.type() == QEvent.Type.ActivationChange and self.isActiveWindow()
                and hasattr(self, "motion_button") and system_motion() != self._system_motion):
            self._sync_motion()

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_motion()
        self._select_nav(self.stack.currentIndex(), False)

    def closeEvent(self, event: QCloseEvent):
        if self._wait_for_captions(self.close):
            event.ignore()
            return
        active = self.task_manager.active_tasks()
        if not active:
            self.watcher.reset()
            event.accept(); return
        box = ActionDialog(
            self, "Background tasks are running",
            f"Active tasks: {len(active)}. Keep the app open until they finish, or request cancellation.",
            symbol="activity", tone="danger", action="Cancel tasks", dismiss="Keep open",
        )
        if box.exec() == QDialog.DialogCode.Accepted:
            for task in active:
                self.task_manager.cancel(task.id)
            notice(self, "Cancellation requested", "Tasks are stopping at safe boundaries. Close the application again after Task Center shows no active work.")
        event.ignore()


def run_gui() -> int:
    smoke_test = "--installer-smoke-test" in sys.argv
    if smoke_test and not os.environ.get("LORA_ORGANISER_DATA_DIR"):
        raise ValueError("Installer checks require an isolated data directory.")
    os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("LoRA Dataset Organiser")
    app.setOrganizationName("LoRADatasetOrganiser")
    window = MainWindow()
    window.show()
    if smoke_test:
        # The runner creates this file after observing a responsive native window.
        # Close on Qt's GUI thread, through the same closeEvent as a user request.
        request = Path(os.environ["LORA_ORGANISER_DATA_DIR"]) / "close.request"
        timer = QTimer(window)

        def close_when_requested():
            if request.is_file():
                timer.stop()
                if window.close():
                    request.rename(request.with_suffix(".accepted"))
                    app.quit()

        timer.timeout.connect(close_when_requested)
        timer.start(100)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(run_gui())
