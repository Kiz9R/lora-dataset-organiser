from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QSpinBox,
    QScrollArea,
    QFrame,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ..domain import CaptionLocationMode, PreparationProfile, ProjectConfig, utc_now
from ..indexer import discover_layout
from ..history import preview_batch
from .history import Comparison
from .motion import Button, Combo, DeleteIndicator, HoldButton
from .accents import Emblem, Heading, glyph, line, text_label, refresh_glyphs


class WorkspaceEditorDialog(QDialog):
    """Create or update a complete, validated workspace configuration."""

    def __init__(self, project: ProjectConfig | None = None, parent=None):
        super().__init__(parent)
        self.project = project
        self.result_project: ProjectConfig | None = None
        self.setWindowTitle("Edit workspace" if project else "Create workspace")
        self.setMinimumWidth(680)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)

        layout.addWidget(Heading(
            "sliders" if project else "folder-plus",
            "Workspace settings" if project else "New workspace",
            "Choose your folders and quality checks." if project else
            "Start with a name. You can connect folders later.",
        ))
        layout.addWidget(line())
        form = QFormLayout()
        form.setSpacing(10)
        self.name_edit = QLineEdit(project.name if project else "")
        self.name_edit.setPlaceholderText("Character portraits")
        self.image_edit = QLineEdit(project.image_root or "" if project else "")
        self.image_edit.setPlaceholderText("Optional — assign later")
        self.caption_mode = Combo()
        self.caption_mode.addItem("Not assigned yet", CaptionLocationMode.UNASSIGNED)
        self.caption_mode.addItem("Captions beside images", CaptionLocationMode.ALONGSIDE_IMAGES)
        self.caption_mode.addItem("Separate caption folder", CaptionLocationMode.SEPARATE)
        mode = project.caption_mode if project else CaptionLocationMode.UNASSIGNED
        self.caption_mode.setCurrentIndex(self.caption_mode.findData(mode))
        self.caption_edit = QLineEdit(project.caption_root or "" if project else "")
        self.caption_edit.setPlaceholderText("Required only for a separate caption folder")
        self.output_edit = QLineEdit(project.default_output_root or "" if project else "")
        self.output_edit.setPlaceholderText("Optional default export parent")
        self.target_width = QSpinBox()
        self.target_width.setRange(64, 8192)
        self.target_width.setValue(project.profile.target_width if project else 1024)
        self.target_height = QSpinBox()
        self.target_height.setRange(64, 8192)
        self.target_height.setValue(project.profile.target_height if project else 1024)
        self.target_width.setAccessibleName("Target width")
        self.target_height.setAccessibleName("Target height")
        self.duplicate_distance = QSpinBox()
        self.duplicate_distance.setToolTip("Higher values include more loosely matched images in duplicate review.")
        self.duplicate_distance.setRange(0, 16)
        self.duplicate_distance.setValue(project.profile.near_duplicate_distance if project else 5)

        dimensions = QWidget()
        dimensions_layout = QHBoxLayout(dimensions)
        dimensions_layout.setContentsMargins(0, 0, 0, 0)
        dimensions_layout.addWidget(self.target_width)
        dimensions_layout.addWidget(QLabel("×"))
        dimensions_layout.addWidget(self.target_height)
        dimensions_layout.addStretch()

        form.addRow("Workspace name", self.name_edit)
        form.addRow("Images folder", self._path_row(self.image_edit, self._browse_images))
        form.addRow("Caption location", self.caption_mode)
        self.locations = form
        self.caption_folder_row = self._path_row(self.caption_edit, self._browse_captions)
        form.addRow("Captions folder", self.caption_folder_row)
        form.addRow("Default export folder", self._path_row(self.output_edit, self._browse_output))
        layout.addLayout(form)
        layout.addWidget(line())
        checks = QHBoxLayout()
        checks.addWidget(Emblem("quality", "violet", 38))
        checks.addWidget(text_label("Target size", "Strong"))
        checks.addWidget(dimensions)
        checks.addStretch()
        checks.addWidget(text_label("Duplicate threshold", "Strong"))
        self.duplicate_distance.setAccessibleName("Near-duplicate threshold")
        checks.addWidget(self.duplicate_distance)
        layout.addLayout(checks)

        self.preflight = QLabel("Choose an image folder to check image and caption counts.")
        self.preflight.setTextFormat(Qt.TextFormat.PlainText)
        self.preflight.setObjectName("Muted")
        self.preflight.setWordWrap(True)
        layout.addWidget(self.preflight)

        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Ok)
        save_button = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        save_button.setText("Save workspace" if project else "Create workspace")
        save_button.setProperty("primary", True)
        save_button.setProperty("large", True)
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setProperty("large", True)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

        self.caption_mode.currentIndexChanged.connect(self._update_caption_controls)
        self.preflight_timer = QTimer(self, interval=200, singleShot=True)
        self.preflight_timer.timeout.connect(self._update_preflight)
        self.image_edit.textChanged.connect(lambda: self.preflight_timer.start())
        self._update_caption_controls()
        refresh_glyphs(self)

    def _path_row(self, edit: QLineEdit, browse_callback) -> QWidget:
        container = QWidget()
        row = QHBoxLayout(container)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(edit, 1)
        purpose = {self.image_edit: "image folder", self.caption_edit: "caption folder",
                   self.output_edit: "export folder"}[edit]
        edit.setAccessibleName(purpose)
        browse = glyph(Button("Browse"), "projects", "primary")
        browse.setProperty("soft", True)
        browse.setAccessibleName("Browse for " + purpose)
        browse.clicked.connect(browse_callback)
        clear = glyph(Button(""), "close")
        clear.setToolTip("Clear " + purpose)
        clear.setAccessibleName("Clear " + purpose)
        clear.clicked.connect(edit.clear)
        row.addWidget(browse)
        row.addWidget(clear)
        return container

    def _browse_images(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose images folder")
        if folder:
            self.image_edit.setText(folder)
            if not self.name_edit.text().strip():
                self.name_edit.setText(Path(folder).name)
            if self.caption_mode.currentData() == CaptionLocationMode.UNASSIGNED:
                self.caption_mode.setCurrentIndex(
                    self.caption_mode.findData(CaptionLocationMode.ALONGSIDE_IMAGES)
                )

    def _browse_captions(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose captions folder")
        if folder:
            self.caption_edit.setText(folder)

    def _browse_output(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose default export folder")
        if folder:
            self.output_edit.setText(folder)

    def _update_caption_controls(self):
        separate = self.caption_mode.currentData() == CaptionLocationMode.SEPARATE
        self.caption_folder_row.setEnabled(separate)
        self.locations.setRowVisible(self.caption_folder_row, separate)
        if not separate:
            self.caption_edit.clear()

    def _update_preflight(self):
        path = self.image_edit.text().strip()
        if not path:
            self.preflight.setText("Images are not assigned. The workspace will open with setup actions.")
            return
        info = discover_layout(path)
        if not info.get("valid"):
            self.preflight.setText(str(info.get("error")))
            return
        self.preflight.setText(
            f"Detected {info['images']:,} image(s), {info['captions']:,} caption(s), "
            f"{info['pairs']:,} direct pair(s), and {info['orphan_captions']:,} orphan caption(s)."
        )

    @staticmethod
    def _validated_directory(value: str, label: str) -> str | None:
        if not value:
            return None
        path = Path(value).expanduser().resolve()
        if not path.is_dir() or not os.access(path, os.R_OK):
            raise ValueError(f"{label} must be an accessible folder.")
        return str(path)

    def accept(self):
        try:
            name = self.name_edit.text().strip()
            if not name:
                raise ValueError("Workspace name is required.")
            image_root = self._validated_directory(self.image_edit.text().strip(), "Images folder")
            mode = CaptionLocationMode(self.caption_mode.currentData())
            caption_root = None
            if mode == CaptionLocationMode.ALONGSIDE_IMAGES and not image_root:
                raise ValueError("Assign an images folder before storing captions beside images.")
            if mode == CaptionLocationMode.SEPARATE:
                caption_root = self._validated_directory(
                    self.caption_edit.text().strip(), "Captions folder"
                )
                if not caption_root:
                    raise ValueError("Choose a separate captions folder.")
            output_root = self._validated_directory(
                self.output_edit.text().strip(), "Default export folder"
            )
            profile = replace(
                self.project.profile if self.project else PreparationProfile(),
                target_width=self.target_width.value(),
                target_height=self.target_height.value(),
                near_duplicate_distance=self.duplicate_distance.value(),
            )
            if self.project:
                self.result_project = replace(
                    self.project,
                    name=name,
                    image_root=image_root,
                    caption_mode=mode,
                    caption_root=caption_root,
                    default_output_root=output_root,
                    profile=profile,
                    updated_at=utc_now(),
                )
            else:
                self.result_project = ProjectConfig.create(
                    name,
                    image_root=image_root,
                    caption_root=caption_root,
                    default_output_root=output_root,
                    caption_mode=mode,
                )
                self.result_project = replace(self.result_project, profile=profile)
        except ValueError as error:
            self.preflight.setText(str(error))
            return
        super().accept()

    def values(self) -> ProjectConfig | None:
        return self.result_project


# Kept as a source-compatible name for integrations importing the v2.0 dialog.
ProjectImportDialog = WorkspaceEditorDialog


class BatchCaptionDialog(QDialog):
    def __init__(self, selected_count, parent=None, exclusions=None):
        super().__init__(parent)
        self.setWindowTitle("Batch edit captions")
        self.exclusions = exclusions or {}
        self.items = [] if isinstance(selected_count, int) else list(selected_count)
        selected_count = selected_count if isinstance(selected_count, int) else len(self.items)
        self.resize(740, 578)
        self.setMinimumWidth(520)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)
        layout.addWidget(Heading("stack", "Edit captions",
                                 f"Apply one change to {selected_count:,} selected images.", "violet"))
        layout.addWidget(line())
        form = QFormLayout()
        self.form = form
        form.setSpacing(10)
        self.mode = Combo()
        for label, mode in (("Add to beginning", "prepend"), ("Add to end", "append"), ("Find and replace", "replace")):
            self.mode.addItem(label, mode)
        self.value = QTextEdit()
        self.value.setAcceptRichText(False)
        self.value.setFixedHeight(64)
        self.value.setPlaceholderText("Enter caption text…")
        self.replacement = QTextEdit()
        self.replacement.setAcceptRichText(False)
        self.replacement.setFixedHeight(64)
        self.replacement.setPlaceholderText("Leave empty to remove matching text.")
        form.addRow("Operation", self.mode)
        form.addRow("Text / find", self.value)
        form.addRow("Replacement", self.replacement)
        layout.addLayout(form)
        self.preview = QLabel("No text entered yet.")
        self.preview.setObjectName("Muted")
        self.preview.setWordWrap(True)
        self.preview.setTextFormat(Qt.TextFormat.PlainText)
        self.preview.setMaximumHeight(78)
        layout.addWidget(self.preview)
        self.compare = Comparison()
        layout.addWidget(self.compare, 1)
        self.refresh = QTimer(self, interval=110, singleShot=True)
        self.refresh.timeout.connect(self._render)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Ok)
        self.apply = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.apply.setText("Apply batch edit")
        buttons.button(QDialogButtonBox.StandardButton.Ok).setProperty("primary", True)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setProperty("large", True)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setProperty("large", True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.value.textChanged.connect(self._preview)
        self.mode.currentTextChanged.connect(self._preview)
        self.replacement.textChanged.connect(self._preview)
        self._preview()

    def _preview(self):
        value = self.value.toPlainText()
        replacing = self.mode.currentData() == "replace"
        self.replacement.setEnabled(replacing)
        self.form.setRowVisible(self.replacement, replacing)
        self.apply.setEnabled(False)
        self.refresh.stop()
        if value:
            self.refresh.start()
        else:
            self._render()

    def _render(self):
        mode, value, replacement = self.values()
        rows = preview_batch(self.items, mode, value, replacement, self.exclusions)
        changed = [row for row in rows if not row.reason]
        excluded = [row for row in rows if row.reason]
        self.compare.set_rows(changed + excluded)
        self.preview.setText(
            f"{len(changed):,} captions will change   ·   {len(excluded):,} excluded"
            if value else "Enter text to preview the changes. Files are checked again when you apply."
        )
        self.apply.setText(f"Apply to {len(changed):,} captions" if changed else "Apply batch edit")
        self.apply.setEnabled(bool(changed))

    def values(self) -> tuple[str, str, str]:
        return self.mode.currentData(), self.value.toPlainText(), self.replacement.toPlainText()


class ActionDialog(QDialog):
    """Shared confirmation, feedback and rename layout with a safe default action."""

    def __init__(self, parent, title, message, *, symbol="info", tone="primary", action=None, name=None, dismiss="Cancel"):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setFixedWidth(490)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 26)
        layout.setSpacing(14)
        self.symbol = Emblem(symbol, tone, 76)
        layout.addWidget(self.symbol, 0, Qt.AlignmentFlag.AlignHCenter)
        heading = text_label(title, "Title")
        heading.setWordWrap(True)
        heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(heading)
        detail = text_label(message)
        detail.setAlignment(Qt.AlignmentFlag.AlignCenter)
        detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse |
                                       Qt.TextInteractionFlag.TextSelectableByKeyboard)
        detail.setWordWrap(True)
        if len(message) > 270:
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setMaximumHeight(200)
            scroll.setWidget(detail)
            layout.addWidget(scroll)
        else:
            layout.addWidget(detail)
        if name is not None:
            self.name = QLineEdit(name)
            self.name.setAccessibleName("Workspace name")
            self.name.selectAll()
            self.name.setFocus()
            layout.addWidget(self.name)
        layout.addSpacing(4)
        row = QHBoxLayout()
        row.setSpacing(10)
        if action:
            cancel = Button(dismiss)
            cancel.setProperty("large", True)
            cancel.setDefault(name is None)
            cancel.clicked.connect(self.reject)
            row.addWidget(cancel, 1)
        self.commit = Button(action or "Done")
        self.commit.setAutoDefault(False)
        self.commit.setDefault(not action or name is not None)
        self.commit.setProperty("large", True)
        self.commit.setProperty("danger" if action and tone == "danger" else "primary", True)
        self.commit.clicked.connect(self.accept)
        row.addWidget(self.commit, 2)
        layout.addLayout(row)
        self.setAccessibleDescription(message)
        self.finished.connect(self.deleteLater)

    def showEvent(self, event):
        super().showEvent(event)
        if self.symbol.name == "check":
            self.symbol.set_progress(1.)


def notice(parent, title, message, symbol="info", tone="primary"):
    dialog = ActionDialog(parent, title, message, symbol=symbol, tone=tone)
    dialog.exec()


def warning(parent, title, message):
    notice(parent, title, message, "alert", "warning")


def failure(parent, title, message):
    notice(parent, title, message, "alert", "danger")


class DeleteWorkspaceDialog(QDialog):
    """Confirm removal of workspace records with an uninterrupted hold."""

    def __init__(self, name, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Delete workspace")
        self.setProperty("lightTheme", bool(parent and parent.window().property("lightTheme")))
        self.setFixedWidth(470)
        self.setStyleSheet("QPushButton { min-height: 48px; max-height: 48px; border-radius: 13px; }")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 26)
        layout.setSpacing(12)
        self.hold = HoldButton()
        self.hold.completed.connect(self.accept)
        layout.addWidget(DeleteIndicator(self.hold), 0, Qt.AlignmentFlag.AlignHCenter)
        for text, style in (
            (f"Delete “{name}”?", "Title"),
            ("This permanently removes the workspace index, cache, caption versions, task history and undo records.", "Secondary"),
            ("Your images, captions, trash and exports stay on disk.", "Secondary"),
        ):
            label = QLabel(text)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setObjectName(style)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setWordWrap(True)
            layout.addWidget(label)
        layout.addSpacing(4)
        buttons = QHBoxLayout()
        buttons.setSpacing(10)
        cancel = Button("Cancel")
        cancel.setDefault(True)
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel, 1)
        buttons.addWidget(self.hold, 2)
        layout.addLayout(buttons)
        hint = QLabel("Hold for 1.3 seconds. Release early to cancel.")
        hint.setObjectName("Muted")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(hint)


