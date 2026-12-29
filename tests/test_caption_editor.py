import time
from dataclasses import replace
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QItemSelectionModel
from PySide6.QtWidgets import QApplication

from lora_organiser.domain import CaptionLocationMode, ProjectConfig
from lora_organiser.indexer import scan_project
from lora_organiser.operations import save_caption
from lora_organiser.storage import AppRepository
from lora_organiser.ui.app import MainWindow, WorkspacePage


_APP: QApplication | None = None


def _application() -> QApplication:
    global _APP
    _APP = QApplication.instance() or QApplication([])
    return _APP


def _select_row(page: WorkspacePage, row: int) -> None:
    page.grid.selectionModel().select(
        page.proxy.index(row, 0),
        QItemSelectionModel.SelectionFlag.ClearAndSelect,
    )
    _application().processEvents()


def _wait_until(predicate, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    application = _application()
    while time.monotonic() < deadline:
        application.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    application.processEvents()
    return bool(predicate())


def _make_nested_project(tmp_path: Path):
    images = tmp_path / "images"
    captions = tmp_path / "captions"
    nested = images / "people"
    nested.mkdir(parents=True)
    captions.mkdir()
    Image.new("RGB", (80, 72), (30, 60, 120)).save(nested / "portrait.png")
    project = ProjectConfig.create(
        "Nested captions",
        str(images),
        str(captions),
        caption_mode=CaptionLocationMode.SEPARATE,
    )
    return project, images, captions


def test_save_caption_creates_nested_file_in_separate_caption_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("LORA_ORGANISER_DATA_DIR", str(tmp_path / "appdata"))
    project, _, captions = _make_nested_project(tmp_path)
    item = scan_project(project, include_hashes=False)[0]

    result = save_caption(item, project, "portrait, studio lighting")

    target = captions / "people" / "portrait.txt"
    assert result.success
    assert target.read_text(encoding="utf-8") == "portrait, studio lighting"


def test_missing_caption_editor_state_and_selection_bound_flush(tmp_path, monkeypatch):
    monkeypatch.setenv("LORA_ORGANISER_DATA_DIR", str(tmp_path / "appdata"))
    _application()
    images = tmp_path / "images"
    images.mkdir()
    for name in ("first", "second"):
        Image.new("RGB", (80, 72), (30, 60, 120)).save(images / f"{name}.png")
    project = ProjectConfig.create("Selection safety", str(images))
    items = scan_project(project, include_hashes=False)
    page = WorkspacePage()
    requests = []
    page.save_caption_requested.connect(
        lambda item, text, revision: requests.append((item.id, text, revision))
    )
    page.set_data(project, items)

    _select_row(page, 0)
    assert page.caption_edit.isEnabled()
    assert page.save_button.text() == "Create caption"
    assert "start typing" in page.caption_status.text()
    assert requests == []

    first = page.current_item
    page.caption_edit.setPlainText("first caption")
    _select_row(page, 1)
    second = page.current_item

    assert requests[0][0] == first.id
    assert requests[0][1] == "first caption"
    assert second.id != first.id
    assert page.caption_edit.toPlainText() == ""
    page.deleteLater()
    _application().processEvents()


def test_caption_failure_keeps_draft_and_exposes_recovery_actions(tmp_path, monkeypatch):
    monkeypatch.setenv("LORA_ORGANISER_DATA_DIR", str(tmp_path / "appdata"))
    _application()
    project, _, _ = _make_nested_project(tmp_path)
    item = scan_project(project, include_hashes=False)[0]
    page = WorkspacePage()
    requests = []
    page.save_caption_requested.connect(
        lambda selected, text, revision: requests.append((selected, text, revision))
    )
    page.set_data(project, [item])
    _select_row(page, 0)
    page.caption_edit.setPlainText("draft survives")
    page._save_caption()
    selected, text, revision = requests[0]

    page.caption_save_failed(selected.id, revision, "Permission denied")

    assert page.caption_edit.toPlainText() == "draft survives"
    assert "Permission denied" in page.caption_status.text()
    assert page.caption_retry_button.isVisibleTo(page)
    assert page.caption_settings_button.isVisibleTo(page)
    page.deleteLater()
    _application().processEvents()


def test_typing_missing_caption_autosaves_and_refreshes_workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("LORA_ORGANISER_DATA_DIR", str(tmp_path / "appdata"))
    _application()
    project, _, captions = _make_nested_project(tmp_path)
    repository = AppRepository(tmp_path / "ui.db")
    repository.save_project(project)
    items = scan_project(project, include_hashes=False)
    repository.replace_items(project.id, items)
    window = MainWindow(repository)
    window.current_project = project
    window.items = items
    window._apply_dataset_state()
    _select_row(window.workspace, 0)

    window.workspace.caption_edit.setPlainText("person, detailed portrait")

    target = captions / "people" / "portrait.txt"
    assert _wait_until(
        lambda: target.exists()
        and window.items[0].caption_exists
        and window.items[0].caption_text == "person, detailed portrait"
    )
    assert target.read_text(encoding="utf-8") == "person, detailed portrait"
    assert window.workspace.caption_label.text() == "1 captions ready"
    assert "captions.missing" not in {issue.code for issue in window.issues}
    persisted = repository.list_items(project.id)[0]
    assert persisted.caption_path == str(target)
    assert persisted.caption_text == "person, detailed portrait"

    window.deleteLater()
    _application().processEvents()


def test_successful_save_does_not_replace_newer_visible_draft(tmp_path, monkeypatch):
    monkeypatch.setenv("LORA_ORGANISER_DATA_DIR", str(tmp_path / "appdata"))
    _application()
    project, _, _ = _make_nested_project(tmp_path)
    item = scan_project(project, include_hashes=False)[0]
    page = WorkspacePage()
    requests = []
    page.save_caption_requested.connect(
        lambda selected, text, revision: requests.append((selected, text, revision))
    )
    page.set_data(project, [item])
    _select_row(page, 0)
    page.caption_edit.setPlainText("first draft")
    page._save_caption()
    _, first_text, first_revision = requests[0]
    page.caption_edit.setPlainText("newer draft")

    updated = replace(
        item,
        caption_path=str(project.resolved_caption_root() / "people" / "portrait.txt"),
        caption_relative_path="people/portrait.txt",
        caption_exists=True,
        caption_empty=False,
        caption_text=first_text,
    )
    page.caption_save_succeeded(updated, first_text, first_revision, created=True)

    assert page.caption_edit.toPlainText() == "newer draft"
    assert len(requests) == 2
    assert requests[1][1] == "newer draft"
    page.deleteLater()
    _application().processEvents()
