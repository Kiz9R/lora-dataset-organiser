"""Phase 2 safety and desktop integration. All work stays in temporary folders."""
from pathlib import Path
from threading import Event

import pytest
from PIL import Image
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QPlainTextEdit

from lora_organiser import operations as ops
from lora_organiser.domain import ProjectConfig, TaskStatus
from lora_organiser.history import preview_batch, restore_conflicts
from lora_organiser.indexer import scan_project
from lora_organiser.storage import AppRepository
from lora_organiser.tasks import TaskManager
from lora_organiser.ui import app
from lora_organiser.ui.monitor import DatasetMonitor
from modules.extractor import delete_images_by_numbers, restore_by_token
from modules.resizer import resize_images


def make_dataset(root):
    for name in ("nested/01", "02", "03"):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (96, 48), "blue").save(path.with_suffix(".png"))
        if name != "03":
            path.with_suffix(".txt").write_bytes(f"blue, {path.name}\r\n".encode())
    return ProjectConfig.create(root.name, str(root))


@pytest.fixture
def dataset(tmp_path, monkeypatch):
    monkeypatch.setenv("LORA_ORGANISER_DATA_DIR", str(tmp_path / "appdata"))
    application = QApplication.instance() or QApplication([])
    repo = AppRepository()
    project = make_dataset(tmp_path / "images")
    repo.save_project(project)
    items = scan_project(project)
    repo.replace_items(project.id, items)
    yield repo, project, items
    application.processEvents()


def until(condition, timeout=5000):
    for _ in range(timeout // 10):
        QTest.qWait(10)
        if condition():
            return
    pytest.fail("Timed out waiting for Qt")


@pytest.fixture
def window(dataset, monkeypatch):
    repo, project, items = dataset
    win = app.MainWindow(repo)
    win.current_project = project
    win.items = items
    win._apply_dataset_state()
    win._show_page(1)
    win.resize(960, 640)
    win.show()
    win.messages = []
    for fn in ("warning", "failure", "notice"):
        monkeypatch.setattr(app, fn, lambda *args: win.messages.append(args[1:]))
    monkeypatch.setattr(app.ActionDialog, "exec", lambda self: QDialog.DialogCode.Accepted)
    yield win
    until(lambda: not win.task_manager.active_tasks())
    win.close()
    win.deleteLater()
    QApplication.processEvents()


def test_version_history_persists_and_undo_checks_latest(dataset):
    repo, project, items = dataset
    item = items[0]
    path = Path(item.caption_path)
    before = path.read_bytes()
    first = ops.save_caption(item, project, "first revision", repo)
    updated = scan_project(project)[0]
    second = ops.save_caption(updated, project, "second revision", repo)
    repo = AppRepository(repo.db_path)
    assert len(repo.list_history(project.id)) == 2
    assert not ops.restore_operation(first.undo_token, repo).success
    assert path.read_text() == "second revision"
    assert ops.restore_operation(second.undo_token, repo).success
    assert path.read_text() == "first revision"
    assert ops.restore_operation(first.undo_token, repo).success
    assert path.read_bytes() == before
    assert not ops.restore_operation(first.undo_token, repo).success
    assert all(event["restored"] for event in repo.list_history(project.id))


def test_new_caption_undo_preserves_original_missing_state(dataset):
    repo, project, items = dataset
    item = next(i for i in items if not i.caption_exists)
    result = ops.save_caption(item, project, "new", repo)
    target = Path(result.committed[0])
    assert ops.restore_operation(result.undo_token, repo).success
    assert not target.exists()
    assert repo.history_entry(result.undo_token)["edits"][0]["after_text"] == "new"


def test_caption_journal_failure_before_publication(dataset, monkeypatch):
    repo, project, items = dataset
    def fail(*args):
        raise OSError("history unavailable")
    monkeypatch.setattr(repo, "record_caption", fail)
    result = ops.save_caption(items[0], project, "do not write", repo)
    assert not result.success
    assert Path(items[0].caption_path).read_bytes() == items[0].caption_text.encode()


def test_batch_undo_conflict_cancel_and_retry(dataset):
    repo, project, items = dataset
    result = ops.batch_update_captions(project, items, "replace", "blue", "red", repository=repo)
    assert len(result.committed) == 2 and len(result.skipped) == 1
    first, second = map(Path, result.committed)
    modified = second.read_bytes()
    second.write_text("external")
    assert not ops.restore_operation(result.undo_token, repo).success
    assert first.read_text().startswith("red") and second.read_text() == "external"
    second.write_bytes(modified)
    cancel = Event()
    undo = ops.restore_operation(result.undo_token, repo, lambda *_: cancel.set(), cancel)
    assert undo.cancelled and first.read_text().startswith("red") and second.read_bytes() == modified
    assert ops.restore_operation(result.undo_token, repo).success
    for item in items:
        if item.caption_path:
            assert Path(item.caption_path).read_bytes() == item.caption_text.encode()


@pytest.mark.parametrize("kind", ["trash", "rename"])
def test_history_moves_and_conflicts(dataset, kind):
    repo, project, items = dataset
    if kind == "trash":
        result = ops.trash_items(project, [items[0]], repo)
    else:
        result = ops.execute_rename(ops.plan_sequential_rename(project, items), repo)
    entry = repo.history_entry(result.undo_token)
    assert entry["operation_type"] == kind and len(entry["moves"]) >= 2
    assert not restore_conflicts(entry, project)
    path = Path(entry["moves"][0][1])
    path.write_bytes(b"replaced")
    assert restore_conflicts(entry, project)
    assert not ops.restore_operation(result.undo_token, repo).success
    assert path.read_bytes() == b"replaced"


def test_live_preview_exact_changes_and_exclusions(dataset):
    repo, project, items = dataset
    dialog = app.BatchCaptionDialog(items)
    dialog.show()
    dialog.mode.setCurrentIndex(2)
    dialog.value.setPlainText("blue")
    dialog.replacement.setPlainText("orange")
    dialog.replacement.setPlainText("purple")
    until(dialog.apply.isEnabled)
    assert "2 captions" in dialog.preview.text() and "1 excluded" in dialog.preview.text()
    assert dialog.compare.panes[0].toPlainText().startswith("blue")
    assert dialog.compare.panes[1].toPlainText().startswith("purple")
    assert dialog.compare.panes[1].extraSelections()
    dialog.compare.choices.setCurrentIndex(2)
    assert "Missing caption" in dialog.compare.choices.currentText()
    dialog.value.setPlainText("no match")
    QTest.qWait(160)
    assert not dialog.apply.isEnabled()
    dialog.reject()
    assert not repo.list_history(project.id)


@pytest.mark.parametrize("mode", ["append", "prepend", "replace"])
def test_preview_matches_committed_bytes(dataset, mode):
    repo, project, items = dataset
    preview = preview_batch(items, mode, "blue", "gold")
    result = ops.batch_update_captions(project, items, mode, "blue", "gold", repository=repo)
    assert len(result.committed) == len([p for p in preview if not p.reason])
    for item, row in zip(items, preview):
        if not row.reason:
            assert Path(item.caption_path).read_bytes() == row.after.encode()


def test_visible_history_undo_and_refresh(window, dataset):
    repo, project, items = dataset
    item = items[0]
    result = ops.save_caption(item, project, "updated", repo)
    window._show_page(4)
    history = window.history
    assert history.token == result.undo_token
    assert history.compare.panes[1].toPlainText() == "updated"
    history.restore.click()
    until(lambda: not window.task_manager.active_tasks())
    assert not history.restore.isEnabled() and history.undone
    assert Path(item.caption_path).read_bytes() == item.caption_text.encode()
    assert window.items and not window.messages


def test_visible_trash_preflight_blocks_overwrite(window, dataset):
    repo, project, items = dataset
    result = ops.trash_items(project, [items[0]], repo)
    Path(items[0].image_path).write_bytes(b"keep")
    window._show_page(4)
    assert window.history.compare.choices.count() == 2
    window.history.restore.click()
    until(lambda: not window.task_manager.active_tasks())
    assert window.messages[0][0] == "Restore blocked"
    assert repo.history_entry(result.undo_token) and Path(items[0].image_path).read_bytes() == b"keep"


def test_overlapping_scans_and_writes_queue_but_other_roots_run(dataset, tmp_path):
    repo, project, items = dataset
    nested = ProjectConfig.create("nested", str(tmp_path / "images/nested"))
    repo.save_project(nested)
    other = make_dataset(tmp_path / "other")
    repo.save_project(other)
    manager = TaskManager(repo)
    gate, started = Event(), Event()
    ran = []

    def work(progress, cancel):
        started.set()
        gate.wait(4)
        ran.append("write")

    try:
        manager.submit("rename", "rename", work, project.id, True)
        until(started.is_set)
        for p in (project, nested, other):
            manager.submit("scan", "index", lambda *args, name=p.name: ran.append(name), p.id)
        queued = manager.submit("trash", "trash", lambda *_: ran.append("unsafe"), project.id, True)
        manager.cancel(queued)
        until(lambda: "other" in ran)
        assert ran == ["other"]
        assert manager.tasks[queued].status == TaskStatus.CANCELLED
    finally:
        gate.set()
    until(lambda: not manager.active_tasks())
    assert ran == ["other", "write", "images", "nested"]


def test_monitor_nested_text_replacement_and_coalescing(dataset, tmp_path):
    repo, project, items = dataset
    watcher = DatasetMonitor(None)
    notifications = []
    watcher.changed.connect(lambda: notifications.append(True))
    watcher.reset(project, items)
    watcher.probe()
    until(lambda: not watcher.initial)
    assert not notifications
    caption = tmp_path / "images/nested/01.txt"
    caption.write_text("first")
    caption.write_text("second")
    (caption.parent / "new.txt").write_text("third")
    until(lambda: bool(notifications))
    QTest.qWait(420)
    assert len(notifications) == 1
    watcher.reset(project, scan_project(project))
    watcher.probe()
    until(lambda: not watcher.initial)
    child = caption.parent / "child"
    child.mkdir()
    Image.new("RGB", (64, 64)).save(child / "added.png")
    until(lambda: len(notifications) == 2)
    watcher.reset()


def test_monitor_internal_saves_and_reconciliation(window, dataset):
    repo, project, items = dataset
    page = window.workspace
    page.grid.setCurrentIndex(page.proxy.index(0, 0))
    page.caption_edit.setPlainText("from app")
    page._save_caption()
    until(lambda: not window.task_manager.active_tasks())
    until(lambda: not window.watcher.initial)
    assert page.reconcile_banner.isHidden()
    Path(items[0].caption_path).write_text("from editor")
    until(lambda: not page.reconcile_banner.isHidden())
    page.banner_scan.click()
    until(lambda: not window.task_manager.active_tasks())
    assert page.reconcile_banner.isHidden()
    assert window.items[0].caption_text == "from editor"


def test_retry_only_failed_caption_and_persist_counts(window, dataset, monkeypatch):
    repo, project, items = dataset
    source = Path(items[0].caption_path)
    real = ops._atomic_text_write

    def fail(path, *args):
        if path == source:
            raise PermissionError("locked")
        return real(path, *args)

    with monkeypatch.context() as patch:
        patch.setattr(ops, "_atomic_text_write", fail)
        task_id = window._submit("Batch", "caption_batch", lambda *_: ops.batch_update_captions(
            project, items, "append", "!", repository=repo), project.id, True)
        until(lambda: not window.task_manager.active_tasks())
    task = next(t for t in repo.list_tasks() if t.id == task_id)
    assert (task.changed_count, task.skipped_count, task.failed_count) == (1, 1, 1)
    assert ops.retry_items(project, items, task.retry) == [items[0]]
    window._task_action(task.id, "retry")
    until(lambda: not window.task_manager.active_tasks())
    assert source.read_text().endswith("!")
    assert Path(items[2].caption_path).read_text().count("!") == 1
    assert not window.task_manager.tasks[task.id].retry
    assert not ops.retry_items(project, window.items, task.retry)


def test_task_folder_and_log_actions(window, dataset, tmp_path, monkeypatch):
    repo, project, items = dataset
    output = tmp_path / "out"
    task_id = window._submit("Export", "export", lambda *_: ops.export_dataset(project, items, output), project.id, True)
    until(lambda: not window.task_manager.active_tasks())
    opened, logs = [], []
    monkeypatch.setattr(app.QDesktopServices, "openUrl", lambda url: opened.append(url.toLocalFile()) or True)
    monkeypatch.setattr(QDialog, "exec", lambda d: logs.append(d.findChild(QPlainTextEdit).toPlainText()))
    center = window.task_center
    center.list.setCurrentItem(center._rows[task_id])
    center.buttons["output"].click()
    center.buttons["log"].click()
    assert Path(opened[0]) == output
    assert "export-manifest.json" in logs[0]
    assert not center.buttons["retry"].isEnabled()


def test_cli_trash_and_restore_pair(dataset):
    repo, project, items = dataset
    image, caption = Path(items[0].image_path), Path(items[0].caption_path)
    result = delete_images_by_numbers(project.image_root, "2,2,999", repository=repo)
    assert result.success and result.warnings and not image.exists() and not caption.exists()
    assert repo.list_history(project.id)[0]["token"] == result.undo_token
    assert restore_by_token(result.undo_token, repo).success
    assert image.exists() and caption.read_bytes() == items[0].caption_text.encode()


def test_cli_ambiguous_numeric_selection_keeps_files(dataset, tmp_path):
    repo, project, items = dataset
    path = tmp_path / "images/1.png"
    Image.new("RGB", (12, 24)).save(path)
    result = delete_images_by_numbers(project.image_root, "1", repository=repo)
    assert not result.success and path.exists() and Path(items[-1].image_path).exists()


@pytest.mark.parametrize("mode,size", [("fit", (80, 40)), ("crop", (80, 80)), ("pad", (80, 80))])
def test_cli_fit_crop_pad(dataset, tmp_path, mode, size):
    _, project, _ = dataset
    output = tmp_path / "resized"
    result = resize_images(project.image_root, output, 80, 80, mode=mode)
    assert result.success
    with Image.open(output / "02.png") as image:
        assert image.size == size
    assert resize_images(project.image_root, output, mode=mode).skipped


def test_batch_preview_excludes_newer_external_text(window, dataset, monkeypatch):
    _, project, items = dataset
    source = Path(items[0].caption_path)
    source.write_text("external")
    seen = []

    def accept(dialog):
        dialog.value.setPlainText("tag ")
        dialog._render()
        seen.extend(dialog.compare.rows)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(app.BatchCaptionDialog, "exec", accept)
    window._batch_captions(items)
    until(lambda: not window.task_manager.active_tasks())
    assert len(seen) == 3 and "Changed externally" in seen[1].reason
    assert source.read_text() == "external"
    assert Path(items[2].caption_path).read_text().startswith("tag blue")
    task = next(task for task in window.task_manager.tasks.values() if task.operation_type == "caption_batch")
    assert (task.changed_count, task.skipped_count) == (1, 2)


@pytest.mark.parametrize("kind", ["rename", "trash"])
def test_stale_move_refuses_changed_pairs(dataset, kind):
    repo, project, items = dataset
    plan = ops.plan_sequential_rename(project, items)
    path = Path(items[0].caption_path)
    path.write_text("outside the app")
    result = ops.execute_rename(plan, repo) if kind == "rename" else ops.trash_items(project, items, repo)
    assert not result.success and not repo.list_history(project.id)
    assert path.read_text() == "outside the app"
    assert all(Path(item.image_path).is_file() for item in items)


def test_retry_after_restart_excludes_changed_content(dataset, monkeypatch):
    repo, project, items = dataset
    with monkeypatch.context() as patch:
        def blocked(*args):
            raise PermissionError("locked")
        patch.setattr(ops, "_atomic_text_write", blocked)
        manager = TaskManager(repo)
        task_id = manager.submit("Batch", "caption_batch", lambda *_: ops.batch_update_captions(
            project, items, "append", "!", repository=repo), project.id, True)
        until(lambda: not manager.active_tasks())
    Path(items[0].caption_path).write_text("newer")
    current = scan_project(project)
    reopened = TaskManager(AppRepository(repo.db_path))
    assert ops.retry_items(project, current, reopened.tasks[task_id].retry) == [current[-1]]
    assert not repo.list_history(project.id)


def test_create_missing_retry_ignores_already_created_files(dataset, monkeypatch):
    _, project, items = dataset
    missing = next(item for item in items if not item.caption_exists)
    target = ops.caption_target(missing, project)
    original = Path.open

    def open_file(path, *args, **kwargs):
        if path == target:
            raise PermissionError("locked")
        return original(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "open", open_file)
        result = ops.create_missing_captions(project, items)
    assert ops.retry_items(project, items, result.details["retry"]) == [missing]
    target.write_text("keep this")
    assert not ops.retry_items(project, items, result.details["retry"])
    assert target.read_text() == "keep this"


def test_cli_separate_root_and_no_workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("LORA_ORGANISER_DATA_DIR", str(tmp_path / "data"))
    root = tmp_path / "images"
    caps = tmp_path / "captions"
    root.mkdir()
    caps.mkdir()
    Image.new("RGB", (20, 40)).save(root / "09.png")
    (caps / "09.txt").write_text("description")
    result = delete_images_by_numbers(root, "9", caption_folder=caps)
    assert result.success and not (caps / "09.txt").exists() and not (root / "09.png").exists()
    assert restore_by_token(result.undo_token).success
    assert (caps / "09.txt").read_text() == "description" and (root / "09.png").is_file()


def test_workspace_removal_clears_only_its_caption_versions(dataset, tmp_path):
    repo, project, items = dataset
    other = make_dataset(tmp_path / "more")
    repo.save_project(other)
    ops.save_caption(items[0], project, "new", repo)
    ops.save_caption(scan_project(other)[0], other, "other", repo)
    repo.delete_workspace(project.id)
    assert not repo.list_history(project.id) and repo.list_history(other.id)
    assert Path(items[0].caption_path).read_text() == "new"

