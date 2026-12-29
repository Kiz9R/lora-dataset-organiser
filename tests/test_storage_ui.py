from pathlib import Path

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from lora_organiser.domain import OperationResult, ProjectConfig, TaskStatus
from lora_organiser.storage import AppRepository
from lora_organiser.tasks import TaskManager
from lora_organiser.ui.app import MainWindow


def test_project_round_trip(tmp_path):
    repository = AppRepository(tmp_path / "state.db")
    root = tmp_path / "images"; root.mkdir()
    project = ProjectConfig.create("Round trip", str(root))
    repository.save_project(project)
    loaded = repository.get_project(project.id)
    assert loaded == project


def test_ui_smoke(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("LORA_ORGANISER_DATA_DIR", str(tmp_path / "appdata"))
    application = QApplication.instance() or QApplication([])
    window = MainWindow(AppRepository(tmp_path / "ui.db"))
    assert window.windowTitle() == "LoRA Dataset Organiser"
    assert window.stack.count() == 5
    assert window.minimumWidth() == 960
    window.deleteLater()
    application.processEvents()


def test_task_manager_persists_completed_task(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("LORA_ORGANISER_DATA_DIR", str(tmp_path / "appdata"))
    application = QApplication.instance() or QApplication([])
    repository = AppRepository(tmp_path / "tasks.db")
    manager = TaskManager(repository)
    event_loop = QEventLoop()
    result_box = []

    def work(progress, cancel):
        progress(1, 1, "one.png", "Testing")
        return OperationResult(True, "test", ("one.png",))

    manager.task_finished.connect(lambda task_id, result: (result_box.append(result), event_loop.quit()))
    task_id = manager.submit("Test task", "test", work, "project", False)
    QTimer.singleShot(3000, event_loop.quit)
    event_loop.exec()
    assert result_box
    assert manager.tasks[task_id].status == TaskStatus.COMPLETED
    assert repository.list_tasks()[0].id == task_id
    application.processEvents()
