import json
import sqlite3
from dataclasses import replace
from pathlib import Path

from PySide6.QtWidgets import QApplication

from lora_organiser.domain import (
    CaptionLocationMode,
    ProjectConfig,
    TaskSnapshot,
)
from lora_organiser.paths import cache_dir
from lora_organiser.storage import AppRepository
from lora_organiser.ui.app import MainWindow, ProjectsPage
from lora_organiser.ui.dialogs import WorkspaceEditorDialog


def test_empty_workspace_can_be_persisted_and_configured_later(tmp_path, monkeypatch):
    monkeypatch.setenv("LORA_ORGANISER_DATA_DIR", str(tmp_path / "appdata"))
    repository = AppRepository(tmp_path / "state.db")
    project = ProjectConfig.create("Empty workspace")
    repository.save_project(project)

    loaded = repository.get_project(project.id)
    assert loaded.image_root is None
    assert loaded.caption_mode == CaptionLocationMode.UNASSIGNED
    assert loaded.resolved_caption_root() is None

    images = tmp_path / "images"
    images.mkdir()
    updated = replace(
        loaded,
        image_root=str(images.resolve()),
        caption_mode=CaptionLocationMode.ALONGSIDE_IMAGES,
    )
    repository.update_project(updated)
    configured = repository.get_project(project.id)
    assert configured.id == project.id
    assert configured.resolved_caption_root() == images.resolve()


def test_caption_location_modes_resolve_explicitly(tmp_path):
    images = tmp_path / "images"; images.mkdir()
    captions = tmp_path / "captions"; captions.mkdir()
    alongside = ProjectConfig.create("Alongside", str(images))
    separate = ProjectConfig.create("Separate", str(images), str(captions))
    empty = ProjectConfig.create("Unassigned")
    assert alongside.caption_mode == CaptionLocationMode.ALONGSIDE_IMAGES
    assert alongside.resolved_caption_root() == images.resolve()
    assert separate.caption_mode == CaptionLocationMode.SEPARATE
    assert separate.resolved_caption_root() == captions.resolve()
    assert empty.resolved_caption_root() is None


def test_workspace_names_are_case_insensitively_unique(tmp_path):
    repository = AppRepository(tmp_path / "state.db")
    repository.save_project(ProjectConfig.create("Portraits"))
    try:
        repository.save_project(ProjectConfig.create("portraits"))
    except ValueError as error:
        assert "already exists" in str(error)
    else:
        raise AssertionError("Duplicate workspace name was accepted")


def test_delete_workspace_removes_only_application_state(tmp_path, monkeypatch):
    monkeypatch.setenv("LORA_ORGANISER_DATA_DIR", str(tmp_path / "appdata"))
    repository = AppRepository(tmp_path / "state.db")
    images = tmp_path / "user-dataset"; images.mkdir()
    source = images / "keep.png"; source.write_bytes(b"user data")
    project = ProjectConfig.create("Delete record", str(images))
    repository.save_project(project)
    repository.save_task(TaskSnapshot("task", project.id, "scan", "Scan"))
    repository.save_journal("journal", project.id, "trash", {"moves": []})
    project_cache = cache_dir() / project.id
    project_cache.mkdir(parents=True)
    (project_cache / "thumb.jpg").write_bytes(b"cache")

    repository.delete_workspace(project.id)

    assert repository.get_project(project.id) is None
    assert repository.list_tasks() == []
    assert not project_cache.exists()
    assert source.read_bytes() == b"user data"


def test_legacy_database_migrates_caption_modes(tmp_path):
    database = tmp_path / "legacy.db"
    profile = json.dumps({
        "name": "General 1024", "target_width": 1024, "target_height": 1024,
        "require_captions": True, "near_duplicate_distance": 5,
    })
    with sqlite3.connect(database) as connection:
        connection.execute(
            """CREATE TABLE projects (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, image_root TEXT NOT NULL,
                caption_root TEXT, default_output_root TEXT, profile_json TEXT NOT NULL,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL, last_opened_at TEXT NOT NULL
            )"""
        )
        connection.execute(
            "INSERT INTO projects VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("one", "Alongside", "C:/images", "C:/images", None, profile, "a", "a", "a"),
        )
        connection.execute(
            "INSERT INTO projects VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("two", "Separate", "C:/images2", "C:/captions2", None, profile, "a", "a", "a"),
        )
    repository = AppRepository(database)
    projects = {project.id: project for project in repository.list_projects()}
    assert projects["one"].caption_mode == CaptionLocationMode.ALONGSIDE_IMAGES
    assert projects["one"].caption_root is None
    assert projects["two"].caption_mode == CaptionLocationMode.SEPARATE
    with sqlite3.connect(database) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 2


def test_workspace_editor_and_empty_workspace_ui(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("LORA_ORGANISER_DATA_DIR", str(tmp_path / "appdata"))
    application = QApplication.instance() or QApplication([])

    editor = WorkspaceEditorDialog()
    editor.name_edit.setText("Created empty")
    editor.accept()
    project = editor.values()
    assert project and project.image_root is None

    repository = AppRepository(tmp_path / "ui.db")
    repository.save_project(project)
    window = MainWindow(repository)
    window._open_project(project)
    assert not window.workspace.setup_panel.isHidden()
    assert window.workspace.splitter.isHidden()
    assert not window.export.run_button.isEnabled()
    assert not window.task_manager.active_tasks()

    projects_page = ProjectsPage()
    projects_page.set_projects([project], {project.id: 0})
    assert projects_page.rename.isEnabled()
    assert projects_page.edit.isEnabled()
    assert projects_page.delete.isEnabled()
    window.deleteLater(); editor.deleteLater(); projects_page.deleteLater()
    application.processEvents()
