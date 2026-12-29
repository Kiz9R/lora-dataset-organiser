"""Offscreen interaction tests. No destructive service is invoked."""
from pathlib import Path

import pytest
from PIL import Image
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QFontDatabase
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QPushButton

from lora_organiser.domain import CaptionLocationMode, ProjectConfig, TaskSnapshot, TaskStatus
from lora_organiser.indexer import scan_project
from lora_organiser.storage import AppRepository
from lora_organiser.ui import app
from lora_organiser.ui.dialogs import ActionDialog, BatchCaptionDialog, DeleteWorkspaceDialog, WorkspaceEditorDialog
from lora_organiser.ui.motion import HOLD, Tween


@pytest.fixture
def window(tmp_path, monkeypatch):
    monkeypatch.setenv("LORA_ORGANISER_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(app, "system_motion", lambda: True)
    application = QApplication.instance() or QApplication([])
    old_style = application.styleSheet()
    if not QFontDatabase.families() and Path("C:/Windows/Fonts/segoeui.ttf").exists():
        QFontDatabase.addApplicationFont("C:/Windows/Fonts/segoeui.ttf")
    root = tmp_path / "images"
    root.mkdir()
    instance = app.MainWindow(AppRepository(tmp_path / "test.db"))
    instance.current_project = ProjectConfig.create("Sample", str(root))
    instance._apply_dataset_state()
    instance._show_page(1)
    instance.show()
    QTest.qWait(30)
    yield instance
    instance.close()
    instance.deleteLater()
    application.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    application.setStyleSheet(old_style)


def test_nav_reverse_theme_resize_and_reduced_motion(window):
    for index in (2, 3, 0, 2, 1):
        window.nav_buttons[index][0].click()
        QTest.qWait(25)
    window.toggle_tasks()
    QTest.qWait(40)
    window.toggle_tasks()
    window.motion_button.click()
    assert not window.motion_enabled
    assert not window.task_container.isVisible()
    assert not window.page_fade.isVisible()
    assert window.nav.indicator.geometry() == window.nav_buttons[1][0].geometry()
    assert not any(t.state() == t.State.Running for t in window.findChildren(Tween))
    for theme, width in (("light", 960), ("system", 1190), ("dark", 1440)):
        window._cycle_theme()
        window.resize(width, 640)
        QTest.qWait(20)
        assert window.theme_name == theme
        assert window.nav.indicator.geometry() == window.nav_buttons[1][0].geometry()
        assert window.workspace.inspector_button.isVisible() == (width < 1280)
        assert window.nav_buttons[1][0].accessibleName() == "Workspace"
    window.motion_button.click()
    window.toggle_tasks()
    QTest.qWait(270)
    assert window.task_container.height() == 418
    QTest.keyClick(window.task_center.close_button, Qt.Key.Key_Escape)
    QTest.qWait(190)
    assert not window.task_container.isVisible()


def test_keyboard_marker_clears_on_click_without_losing_focus(window):
    first = window.nav_buttons[0][0]
    workspace = window.nav_buttons[1][0]
    first.setFocus()
    QTest.keyClick(first, Qt.Key.Key_Tab)
    assert workspace.hasFocus() and workspace.marker.visible
    QTest.mouseClick(workspace, Qt.MouseButton.LeftButton)
    assert workspace.hasFocus() and not workspace.marker.visible
    assert workspace.isChecked()


def test_os_preference_stops_running_motion(window, monkeypatch):
    window.toggle_tasks()
    monkeypatch.setattr(app, "system_motion", lambda: False)
    window._sync_motion()
    assert not window.motion_button.isChecked()
    assert not window.motion_enabled
    assert not window.motion_button.isEnabled()
    assert window.task_container.height() == 418
    window.toggle_tasks()
    assert not window.task_container.isVisible()


def test_search_escape_preserves_query_and_combo_selection(window):
    page = window.workspace
    QTest.keyClick(window, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
    assert page.search.hasFocus()
    QTest.keyClicks(page.search, "forest")
    QTest.keyClick(page.search, Qt.Key.Key_Escape)
    assert page.proxy.query == "forest"
    combo = page.filter_combo
    combo.showPopup()
    QTest.qWait(50)
    combo.hidePopup()
    combo.showPopup()
    QTest.qWait(210)
    assert combo.view().window().isVisible()
    QTest.keyClick(combo.view(), Qt.Key.Key_Down)
    QTest.keyClick(combo.view(), Qt.Key.Key_Return)
    assert page.proxy.state_filter == "missing"
    assert not combo.view().window().isVisible()
    assert page.search.text() == "forest"


def test_delayed_skeleton_handoff_and_cached_refresh(window):
    page = window.workspace
    grid = page.grid
    task = TaskSnapshot("scan", window.current_project.id, "index", "Scan")
    window._task_updated(task)
    assert grid.loading and grid.alpha == 0 and grid.delay.isActive()
    task.status = TaskStatus.CANCELLED
    window._task_updated(task)
    assert not grid.delay.isActive() and not grid.alpha
    task.status = TaskStatus.RUNNING
    window._task_updated(task)
    QTest.qWait(420)
    assert grid.alpha == 1 and grid.pulse.isActive()
    window.motion_button.click()
    assert not grid.pulse.isActive()
    window.motion_button.click()
    task.status = TaskStatus.COMPLETED
    window._task_updated(task)
    Image.new("RGB", (60, 80)).save(Path(window.current_project.image_root) / "forest.png")
    window.items = scan_project(window.current_project)
    window._apply_dataset_state()
    QTest.qWait(270)
    assert grid.alpha == 0 and not grid.pulse.isActive()
    task.status = TaskStatus.RUNNING
    window._task_updated(task)
    assert not grid.loading and page.proxy.rowCount() == 1
    page.mode.setCurrentIndex(1)
    assert page.grid.caption_view
    page.search.setText("no matches")
    assert page.proxy.rowCount() == 0 and not grid.loading


def test_action_progress_availability_and_other_project(window):
    button = window.workspace.rescan_button
    attempts = []
    button.clicked.connect(lambda: attempts.append(1))
    task = TaskSnapshot("scan", window.current_project.id, "index", "Scan")
    window._task_updated(task)
    assert button.busy and button.progress is None and button.loop.isActive()
    button.setEnabled(True)
    button.click()
    assert not attempts and not button.isEnabled()
    task.current, task.total = 2, 8
    window._task_updated(task)
    assert button.progress == .25 and button.message == "25%" and not button.loop.isActive()
    other = TaskSnapshot("other", "another", "index", "Other", TaskStatus.COMPLETED)
    window._task_updated(other)
    assert button.busy and button.progress == .25
    task.status = TaskStatus.FAILED
    window._task_updated(task)
    assert button.message == "Failed" and button.isEnabled()
    button.setEnabled(False)
    task.status = TaskStatus.COMPLETED
    window._task_updated(task)
    assert button.message == "Completed" and not button.isEnabled()
    QTest.qWait(1450)
    assert not button.message and not button.isEnabled()


def test_hold_interruption_and_single_confirmation(window):
    dialog = DeleteWorkspaceDialog("Mock only", window)
    dialog.show()
    QTest.qWait(20)
    held = dialog.hold
    events = []
    held.completed.connect(lambda: events.append(True))
    QTest.mousePress(held, Qt.MouseButton.LeftButton)
    held.hold.setCurrentTime(700)
    assert 0 < held.level < 1
    QTest.mouseRelease(held, Qt.MouseButton.LeftButton)
    QTest.qWait(220)
    assert not events and held.level == 0
    held.setFocus()
    QTest.keyPress(held, Qt.Key.Key_Space)
    held.hold.setCurrentTime(HOLD - 50)
    QApplication.sendEvent(held, QEvent(QEvent.Type.WindowDeactivate))
    QTest.qWait(100)
    QTest.keyRelease(held, Qt.Key.Key_Space)
    assert not events
    QTest.keyPress(held, Qt.Key.Key_Space)
    QTest.qWait(HOLD + 120)
    QTest.keyRelease(held, Qt.Key.Key_Space)
    assert events == [True]
    assert dialog.result() == QDialog.DialogCode.Accepted


def test_delete_requires_hold_even_with_reduced_motion(window):
    window.motion_button.click()
    dialog = DeleteWorkspaceDialog("Mock only", window)
    dialog.show()
    assert {button.text() for button in dialog.findChildren(QPushButton)} == {"Cancel", "Hold to delete"}
    QTest.mouseClick(dialog.hold, Qt.MouseButton.LeftButton)
    assert dialog.isVisible() and not dialog.hold.confirmed
    QTest.mousePress(dialog.hold, Qt.MouseButton.LeftButton)
    dialog.hold.hold.setCurrentTime(HOLD - 50)
    QTest.mouseRelease(dialog.hold, Qt.MouseButton.LeftButton)
    assert dialog.hold.level == 0 and dialog.isVisible()
    QTest.keyClick(dialog, Qt.Key.Key_Escape)
    assert dialog.result() == QDialog.DialogCode.Rejected


def test_actual_scan_refresh_and_keyboard_selection(window):
    project = window.current_project
    window.repository.save_project(project)
    root = Path(project.image_root)
    for i in range(12):
        Image.new("RGB", (64, 64), (i, 120, 60)).save(root / f"{i}.png")
    page = window.workspace
    page.rescan_button.click()
    assert not page.rescan_button.isEnabled()
    assert window.context.readiness_label.text() == "Scanning…"
    for _ in range(250):
        QTest.qWait(20)
        if not window.task_manager.active_tasks():
            break
    assert page.rescan_button.isEnabled() and page.model.rowCount() == 12
    assert window.context.readiness_label.text() == window.readiness.value
    page.grid.setCurrentIndex(page.proxy.index(0, 0))
    QTest.keyClick(page.grid, Qt.Key.Key_Right)
    assert page.current_item and page.current_item.id == page.model.items[1].id
    assert page.batch_button.isEnabled() and page.export_selection_button.isEnabled()
    page.rescan_button.click()
    assert not page.grid.loading and page.proxy.rowCount() == 12
    for _ in range(250):
        QTest.qWait(20)
        if not window.task_manager.active_tasks():
            break
    assert not page.current_item and not page.batch_button.isEnabled()
    assert "Select an image" in page.caption_status.text()
    assert not window.task_manager.active_tasks()


def test_project_preview_tracks_selection_and_caption_updates(window):
    project = window.current_project
    other = ProjectConfig.create("Empty")
    folder = Path(project.image_root)
    for index in range(4):
        Image.new("RGB", (64, 48), (50, 40, index)).save(folder / f"{index}.png")
    window.repository.save_project(project)
    window.repository.save_project(other)
    window.repository.replace_items(project.id, scan_project(project))
    window._refresh_projects()
    window._show_page(0)
    page = window.projects
    for row in (0, 1, 0, 1):
        page.list.setCurrentRow(row)
        current = page._selected_id()
        if current == project.id:
            assert page.project_name.text() == project.name
            assert len(page.cover.images) == 3
            assert page.caption_summary.title.text() == "0 of 4 captions ready"
        else:
            assert page.project_name.text() == other.name and not page.cover.images
    (folder / "0.txt").write_text("forest", encoding="utf-8")
    page.update_caption_count(project.id, scan_project(project))
    if page._selected_id() != project.id:
        page.list.setCurrentRow(0)
    assert page.caption_summary.title.text() == "1 of 4 captions ready"


def test_grid_segments_reduced_motion_and_compact_inspector(window):
    folder = Path(window.current_project.image_root)
    Image.new("RGB", (80, 120)).save(folder / "sample.png")
    window.items = scan_project(window.current_project)
    window._apply_dataset_state()
    window.resize(960, 640)
    page = window.workspace
    page.inspector_button.click()
    page.grid.setCurrentIndex(page.proxy.index(0, 0))
    for index in (1, 0, 1):
        page.mode.group.button(index).click()
    window.motion_button.click()
    QTest.qWait(50)
    assert page.grid.caption_view and page.mode.currentIndex() == 1
    assert page.mode.handle.geometry() == page.mode.group.button(1).geometry()
    assert page.preview.image.geometry().bottom() < page.preview.name.geometry().top()
    assert page.preview.name.geometry().bottom() < page.preview.meta.geometry().top()
    assert page.grid.viewport().width() >= page.grid.gridSize().width()


def test_dialog_fields_and_confirmation_defaults(window):
    editor = WorkspaceEditorDialog(parent=window)
    editor.show()
    assert not editor.caption_folder_row.isVisible()
    editor.caption_mode.setCurrentIndex(editor.caption_mode.findData(CaptionLocationMode.SEPARATE))
    assert editor.caption_folder_row.isVisible()
    editor.reject()
    batch = BatchCaptionDialog(2, window)
    batch.show()
    assert not batch.replacement.isVisible()
    batch.mode.setCurrentIndex(2)
    assert batch.replacement.isVisible()
    batch.value.setPlainText("before")
    batch.replacement.setPlainText("after")
    assert batch.values() == ("replace", "before", "after")
    batch.reject()
    confirmation = ActionDialog(window, "Move to trash?", "Mock only", symbol="trash", action="Move to trash")
    confirmation.show()
    QTest.keyClick(confirmation, Qt.Key.Key_Return)
    assert confirmation.result() == QDialog.DialogCode.Rejected and not confirmation.isVisible()


def test_export_summary_reflects_selected_files(window):
    folder = Path(window.current_project.image_root)
    for name in ("one", "two"):
        Image.new("RGB", (60, 120)).save(folder / f"{name}.png")
    (folder / "one.txt").write_text("portrait", encoding="utf-8")
    items = scan_project(window.current_project)
    page = window.export
    page.set_data(window.current_project, items, [item for item in items if item.caption_exists])
    assert "All captions ready" in page.preflight.text()
    page.content.setCurrentIndex(0)
    assert "1 missing" in page.preflight.text()
    assert not page.width.isEnabled()
    page.transform.setCurrentIndex(page.transform.findData("crop"))
    assert page.width.isEnabled() and "trimming" in page.framing_note.text()


