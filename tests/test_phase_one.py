"""Phase 1 regression cases. All files and the application database live under tmp_path."""
import json
import threading
from dataclasses import replace
from pathlib import Path

import pytest
from PIL import Image
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from lora_organiser import operations as ops
from lora_organiser.domain import ProjectConfig, TaskStatus
from lora_organiser.indexer import scan_project
from lora_organiser.storage import AppRepository
from lora_organiser.tasks import TaskManager
from lora_organiser.ui import app
from lora_organiser.validation import validate_dataset


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("LORA_ORGANISER_DATA_DIR", str(tmp_path / "data"))
    application = QApplication.instance() or QApplication([])
    yield
    application.processEvents()


def dataset(base, names=("one", "two")):
    base.mkdir(parents=True)
    for i, name in enumerate(names):
        (base / name).parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (20+i, 25)).save(base / f"{name}.png")
        (base / f"{name}.txt").write_text(name, encoding="utf-8")
    return ProjectConfig.create(base.name, str(base))


def settle(manager):
    for _ in range(500):
        QTest.qWait(10)
        if not manager.active_tasks():
            return
    pytest.fail("Worker did not settle")


@pytest.fixture
def window(tmp_path, monkeypatch):
    repo = AppRepository()
    project = dataset(tmp_path / "A")
    repo.save_project(project)
    items = scan_project(project)
    repo.replace_items(project.id, items)
    win = app.MainWindow(repo)
    win.current_project = project
    win.items = items
    win._apply_dataset_state()
    win.workspace.grid.setCurrentIndex(win.workspace.proxy.index(0, 0))
    monkeypatch.setattr(app, "failure", lambda *args: None)
    yield win
    settle(win.task_manager)
    win.deleteLater()
    QApplication.processEvents()


def test_immediate_close(window, tmp_path):
    window.workspace.caption_edit.setPlainText("last edit")
    window.close()
    settle(window.task_manager)
    assert (tmp_path / "A/one.txt").read_text() == "last edit"


def test_workspace_switch(window, tmp_path):
    other = dataset(tmp_path / "B")
    window.repository.save_project(other)
    window.export_selection = [window.items[0]]
    window.workspace.caption_edit.setPlainText("belongs to A")
    window._open_project(other)
    settle(window.task_manager)
    assert (tmp_path / "A/one.txt").read_text() == "belongs to A"
    assert (tmp_path / "B/one.txt").read_text() == "one"
    assert window.current_project == other
    assert not window.export.selected_items and not window.export_selection


def test_late_scan_and_selection(window, tmp_path, monkeypatch):
    origin = window.current_project
    items = window.items
    other = dataset(tmp_path / "B")
    window.repository.save_project(other)
    callbacks = []
    monkeypatch.setattr(window, "_submit", lambda *args: callbacks.append(args[-1]))
    window._start_scan()
    window.export_selection = [items[0]]
    window._open_project(other)
    second = scan_project(other)
    callbacks[1](second)
    callbacks[0](items)
    assert window.items == second
    assert not window.export_selection
    assert all(i.project_id == other.id for i in window.repository.list_items(other.id))
    with pytest.raises(ValueError):
        window.repository.replace_items(origin.id, second)


def test_ambiguous_pair(tmp_path):
    project = dataset(tmp_path / "A", ("a/same", "b/same"))
    (tmp_path / "A/b/same.txt").unlink()
    first, second = scan_project(project)
    assert first.caption_text == "a/same"
    assert second.caption_path is None
    assert "captions.ambiguous" in {i.code for i in validate_dataset(project, [first, second])}
    assert not ops.save_caption(second, project, "unsafe").success
    assert not ops.trash_items(project, [second], AppRepository()).success
    assert (tmp_path / "A/a/same.txt").read_text() == "a/same"


def snapshot(folder):
    return {p.relative_to(folder): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def test_rename_restore_overlap(tmp_path):
    folder = tmp_path / "A"
    project = dataset(folder, ("02", "z"))
    before = snapshot(folder)
    repo = AppRepository()
    result = ops.execute_rename(ops.plan_sequential_rename(project, scan_project(project)), repo)
    assert result.success
    assert ops.restore_operation(result.undo_token, repo).success
    assert snapshot(folder) == before
    assert not ops.restore_operation(result.undo_token, repo).success
    assert snapshot(folder) == before


def test_external_edit(tmp_path):
    project = dataset(tmp_path / "A")
    items = scan_project(project)
    path = Path(items[0].caption_path)
    path.write_text("external", encoding="utf-8")
    result = ops.batch_update_captions(project, items, "append", "!")
    assert not result.success and result.errors
    assert path.read_text() == "external"
    assert Path(items[1].caption_path).read_text() == "two!"


def test_export_cancel_final_progress(tmp_path):
    project = dataset(tmp_path / "A")
    cancel = threading.Event()
    destination = tmp_path / "export"
    result = ops.export_dataset(project, scan_project(project), destination,
                                progress=lambda n, total, *_: cancel.set() if n == total else None,
                                cancel_event=cancel)
    assert not result.success and not destination.exists()
    assert not list(tmp_path.glob(".*staging*"))


def test_recovery_after_interrupt_and_failed_retry(window, tmp_path, monkeypatch):
    # Re-open the database from a second session before the debounce even fires.
    window.workspace.caption_edit.setPlainText("unsaved text")
    window.workspace._autosave.stop()
    project = window.current_project
    second = app.MainWindow(AppRepository(window.repository.db_path))
    second._open_project(project)
    settle(second.task_manager)
    page = second.workspace
    assert not page.recovery.isHidden()
    page.grid.setCurrentIndex(page.proxy.index(0, 0))
    assert page.caption_edit.toPlainText() == "unsaved text"
    assert "Recovered" in page.caption_status.text()
    page.grid.setCurrentIndex(page.proxy.index(1, 0))
    assert not second.task_manager.active_tasks()
    assert (tmp_path / "A/one.txt").read_text() == "one"
    page.grid.setCurrentIndex(page.proxy.index(0, 0))
    with monkeypatch.context() as patch:
        patch.setattr(app, "save_caption", lambda *_: ops.OperationResult(False, "save_caption", errors=("Disk full",)))
        page._retry_caption()
        settle(second.task_manager)
        assert "Disk full" in page.caption_status.text()
        assert second.repository.list_drafts(project.id)[0]["text"] == "unsaved text"
    page._retry_caption()
    settle(second.task_manager)
    assert not second.repository.list_drafts(project.id)
    assert (tmp_path / "A/one.txt").read_text() == "unsaved text"
    second.deleteLater()


def test_failed_save_switch_and_path_scoped_recovery(window, tmp_path, monkeypatch):
    old = window.current_project
    other = dataset(tmp_path / "other")
    window.repository.save_project(other)
    window.workspace.caption_edit.setPlainText("retain")
    monkeypatch.setattr(app, "save_caption", lambda *_: ops.OperationResult(False, "save_caption", errors=("Denied",)))
    window._open_project(other)
    settle(window.task_manager)
    assert window.current_project.id == other.id
    assert window.repository.list_drafts(old.id)[0]["text"] == "retain"
    changed = replace(old, image_root=other.image_root)
    window.repository.update_project(changed)
    window.repository.clear_project_items(old.id)
    window._open_project(changed)
    settle(window.task_manager)
    window.workspace.grid.setCurrentIndex(window.workspace.proxy.index(0, 0))
    assert window.workspace.caption_edit.toPlainText() == "one"
    assert not window.workspace.recovery.isHidden()


def test_folder_edit_flushes_original_location(window, tmp_path, monkeypatch):
    new_root = tmp_path / "separate"
    new_root.mkdir()
    updated = replace(window.current_project, caption_mode=app.CaptionLocationMode.SEPARATE, caption_root=str(new_root))
    monkeypatch.setattr(app.WorkspaceEditorDialog, "exec", lambda self: app.QDialog.DialogCode.Accepted)
    monkeypatch.setattr(app.WorkspaceEditorDialog, "values", lambda self: updated)
    window.workspace.caption_edit.setPlainText("original folder")
    window._edit_current_workspace()
    settle(window.task_manager)
    assert window.current_project == updated
    assert (tmp_path / "A/one.txt").read_text() == "original folder"
    assert not (new_root / "one.txt").exists()


def test_queued_revision_before_batch(window, tmp_path, monkeypatch):
    monkeypatch.setattr(app.BatchCaptionDialog, "exec", lambda self: app.QDialog.DialogCode.Accepted)
    monkeypatch.setattr(app.BatchCaptionDialog, "values", lambda self: ("append", "!", ""))
    page = window.workspace
    page.caption_edit.setPlainText("first")
    page._save_caption()
    page.caption_edit.setPlainText("second")
    window._batch_captions([window.items[0]])
    settle(window.task_manager)
    assert (tmp_path / "A/one.txt").read_text() == "second!"
    assert window.items[0].caption_text == "second!"
    assert not window.repository.list_drafts(window.current_project.id)


def test_overlapping_and_reassigned_scans(window, tmp_path, monkeypatch):
    project = window.current_project
    callbacks = []
    monkeypatch.setattr(window, "_submit", lambda *args: callbacks.append(args[-1]))
    window._start_scan()
    window._start_scan()
    original = list(window.items)
    window.export_selection = original
    callbacks[1](original[1:])
    callbacks[0](original)
    assert window.items == window.export_selection == original[1:]
    assert window.repository.list_items(project.id) == original[1:]
    window._start_scan()
    new = dataset(tmp_path / "new")
    changed = replace(project, image_root=new.image_root)
    window.repository.update_project(changed)
    window.repository.clear_project_items(project.id)
    callbacks[2](original)
    assert not window.repository.list_items(project.id)


def test_nested_separate_pairs_and_unique_fallback(tmp_path):
    project = dataset(tmp_path / "A", ("one/same", "two/same", "three/unique"))
    caps = tmp_path / "captions"
    for rel in ("one/same", "two/same", "unique"):
        path = caps / f"{rel}.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(rel)
    project = ProjectConfig.create("separate", project.image_root, str(caps))
    items = scan_project(project)
    assert {item.image_relative_path: item.caption_text for item in items} == {
        "one/same.png": "one/same", "two/same.png": "two/same", "three/unique.png": "unique",
    }
    (caps / "other").mkdir()
    (caps / "other/unique.txt").write_text("other")
    assert next(i for i in scan_project(project) if i.stem == "unique").caption_ambiguous


@pytest.mark.parametrize("existing", [True, False])
def test_shared_stem_different_extensions(tmp_path, existing):
    root = tmp_path / "A"
    project = dataset(root, ("same",))
    Image.new("RGB", (20, 20)).save(root / "same.jpg")
    if not existing:
        (root / "same.txt").unlink()
    before = snapshot(root)
    items = scan_project(project)
    assert all(item.caption_ambiguous and not item.caption_path for item in items)
    assert ops.plan_sequential_rename(project, items).conflicts
    assert not ops.create_missing_captions(project, items).success
    assert not ops.save_caption(items[0], project, "unsafe").success
    assert before == snapshot(root)


@pytest.mark.parametrize("failure", ["stage", "publish", "journal", "cancel"])
def test_rename_rolls_back_on_failure(tmp_path, monkeypatch, failure):
    root = tmp_path / "A"
    project = dataset(root, ("02", "z"))
    before = snapshot(root)
    plan = ops.plan_sequential_rename(project, scan_project(project))
    repo = AppRepository()
    cancel = threading.Event()

    def fail(*args):
        raise OSError("simulated failure")

    def progress(current, total, *_):
        if (failure == "stage" and current == 1) or (failure == "publish" and current == total - 1):
            fail()
        if failure == "cancel" and current == total:
            cancel.set()

    if failure == "journal":
        monkeypatch.setattr(repo, "save_journal", fail)
    result = ops.execute_rename(plan, repo, progress, cancel)
    assert not result.success and result.cancelled == (failure == "cancel")
    assert snapshot(root) == before


def test_restore_conflicts_and_journal_failure(tmp_path, monkeypatch):
    root = tmp_path / "A"
    project = dataset(root)
    repo = AppRepository()
    plan = ops.plan_sequential_rename(project, scan_project(project))
    conflict = root / "01.png"
    conflict.write_bytes(b"unrelated")
    before = snapshot(root)
    assert not ops.execute_rename(plan, repo).success
    assert snapshot(root) == before
    conflict.unlink()
    result = ops.execute_rename(plan, repo)
    original = root / "two.txt"
    original.write_text("unrelated")
    before = snapshot(root)
    assert not ops.restore_operation(result.undo_token, repo).success
    assert snapshot(root) == before
    original.unlink()
    before = snapshot(root)
    with monkeypatch.context() as patch:
        def fail(token):
            raise OSError("journal locked")
        patch.setattr(repo, "consume_journal", fail)
        assert not ops.restore_operation(result.undo_token, repo).success
        assert snapshot(root) == before
    assert ops.restore_operation(result.undo_token, repo).success


def test_legacy_rename_journal(tmp_path):
    repo = AppRepository()
    current, original = tmp_path / "01.txt", tmp_path / "name.txt"
    current.write_text("existing")
    repo.save_journal("legacy", "a", "rename", {"moves": [[str(current), str(original)]]})
    assert ops.restore_operation("legacy", repo).success
    assert original.read_text() == "existing"


def test_caption_changed_while_staging(tmp_path, monkeypatch):
    project = dataset(tmp_path / "A")
    items = scan_project(project)
    target = Path(items[0].caption_path)
    real = ops.os.fsync

    def edit(fd):
        real(fd)
        target.write_text("newer")

    monkeypatch.setattr(ops.os, "fsync", edit)
    result = ops.batch_update_captions(project, items[:1], "prepend", "test")
    assert not result.success and not result.committed and target.read_text() == "newer"
    assert not list(target.parent.glob("*.tmp"))


def test_batch_partial_cancellation_and_worker_history(tmp_path):
    project = dataset(tmp_path / "A", ("a", "b", "c", "d"))
    items = scan_project(project)
    Path(items[1].caption_path).write_text("changed")
    Path(items[2].caption_path).unlink()
    items[2] = replace(items[2], caption_exists=False, caption_path=None)
    manager = TaskManager(AppRepository())
    results = []
    manager.task_finished.connect(lambda _, result: results.append(result))

    def work(progress, cancel):
        def stop(n, *args):
            progress(n, *args)
            if n == 3:
                cancel.set()
        return ops.batch_update_captions(project, items, "append", "!", progress=stop, cancel_event=cancel)

    task_id = manager.submit("Batch", "caption_batch", work, project.id, True)
    settle(manager)
    task = manager.tasks[task_id]
    assert task.status == TaskStatus.CANCELLED and "Partially completed" in task.result_summary
    result = results[0]
    assert result.cancelled and len(result.committed) == len(result.errors) == len(result.skipped) == 1
    assert Path(items[3].caption_path).read_text() == "d"
    log = json.loads(Path(task.diagnostic_log_path).read_text())
    assert log["committed"] and log["errors"] and log["skipped"]
    assert manager.repository.list_tasks()[0].result_summary == task.result_summary


@pytest.mark.parametrize("when", ["before", "during", "boundary", "late"])
def test_export_commit_boundary(tmp_path, monkeypatch, when):
    project = dataset(tmp_path / "A")
    destination = tmp_path / "out"
    items = scan_project(project)
    before = snapshot(tmp_path / "A")
    manager = TaskManager(AppRepository())
    results = []
    manager.task_finished.connect(lambda _, result: results.append(result))

    def work(progress, cancel):
        if when == "before":
            cancel.set()

        def report(*args):
            progress(*args)
            if when == "during":
                cancel.set()

        with monkeypatch.context() as patch:
            if when == "boundary":
                write = Path.write_text

                def interrupt(path, *args, **kwargs):
                    value = write(path, *args, **kwargs)
                    if path.name == "EXPORT-SUMMARY.md":
                        cancel.set()
                    return value

                patch.setattr(Path, "write_text", interrupt)
            result = ops.export_dataset(project, items, destination, progress=report, cancel_event=cancel)
        if when == "late":
            cancel.set()
        return result

    task_id = manager.submit("Export", "export", work, project.id, True)
    settle(manager)
    task = manager.tasks[task_id]
    assert task.status == (TaskStatus.COMPLETED if when == "late" else TaskStatus.CANCELLED)
    assert destination.exists() == (when == "late")
    assert not list(tmp_path.glob(".*staging*"))
    assert snapshot(tmp_path / "A") == before
    if when == "late":
        assert results[0].output_path == str(destination)
        assert "Completed before cancellation" in task.result_summary
    else:
        assert results[0].cancelled and not results[0].committed


def test_disconnected_draft_can_be_saved_without_overwrite(window, tmp_path):
    page = window.workspace
    item, project = window.items[0], window.current_project
    window.repository.save_draft(item, str(tmp_path / "old/one.txt"), "orphan text")
    page._recover_drafts()
    assert not page.recovery.isHidden()
    row = window.repository.list_drafts(project.id)[0]
    with pytest.raises(FileExistsError):
        page._save_recovered_copy(row, Path(item.caption_path))
    assert Path(item.caption_path).read_text() == "one"
    assert window.repository.list_drafts(project.id)
    page._save_recovered_copy(row, tmp_path / "recovered.txt")
    assert (tmp_path / "recovered.txt").read_text() == "orphan text"
    assert not window.repository.list_drafts(project.id)


def test_switch_during_two_inline_saves(window, tmp_path):
    other = dataset(tmp_path / "B")
    window.repository.save_project(other)
    page = window.workspace
    page.caption_edit.setPlainText("first image")
    page.grid.setCurrentIndex(page.proxy.index(1, 0))
    page.caption_edit.setPlainText("second image")
    window._open_project(other)
    settle(window.task_manager)
    assert (tmp_path / "A/one.txt").read_text() == "first image"
    assert (tmp_path / "A/two.txt").read_text() == "second image"
    assert window.current_project == other


def test_old_index_and_draft_cannot_redirect_after_repair(window, tmp_path):
    project = window.current_project
    item = window.items[0]
    window.repository.save_draft(item, item.caption_path, "old")
    window.workspace._recover_drafts()
    moved = tmp_path / "A/other/one.txt"
    moved.parent.mkdir()
    Path(item.caption_path).rename(moved)
    window._start_scan()
    settle(window.task_manager)
    assert item.id not in window.workspace._caption_drafts
    assert window.repository.list_drafts(project.id)[0]["target"] == item.caption_path
    assert moved.read_text() == "one"


def test_renamed_paths_invalidated_even_if_refresh_cancelled(window, monkeypatch):
    project = window.current_project
    window.export_selection = list(window.items)
    monkeypatch.setattr(window, "_start_scan", lambda: None)
    window._refresh_after_write(project, ops.OperationResult(True, "sequential_rename"))
    assert not window.items and not window.repository.list_items(project.id)
    assert not window.export_selection and not window.export.selected_items


def test_batch_interrupted_before_first_write_and_after_last(tmp_path):
    project = dataset(tmp_path / "A")
    items = scan_project(project)
    cancel = threading.Event()
    cancel.set()
    result = ops.batch_update_captions(project, items, "prepend", "!", cancel_event=cancel)
    assert result.cancelled and not result.committed
    cancel.clear()
    result = ops.batch_update_captions(project, items, "prepend", "!",
                                       progress=lambda n, total, *_: cancel.set() if n == total else None,
                                       cancel_event=cancel)
    assert result.success and not result.cancelled and len(result.committed) == 2


def test_rename_collision_appears_after_staging(tmp_path):
    root = tmp_path / "A"
    project = dataset(root)
    before = snapshot(root)
    plan = ops.plan_sequential_rename(project, scan_project(project))

    def interrupt(n, total, *_):
        if n == total // 2:
            (root / "02.txt").write_bytes(b"unrelated")

    result = ops.execute_rename(plan, AppRepository(), interrupt)
    assert not result.success
    assert snapshot(root) == {**before, Path("02.txt"): b"unrelated"}


def test_open_recovered_draft_from_filtered_compact_workspace(window, monkeypatch):
    page = window.workspace
    item = window.items[1]
    window.repository.save_draft(item, item.caption_path, "review this")
    page._recover_drafts()
    page.set_compact(True)
    page.search.setText("one")

    def open_editor(dialog):
        button = next(b for b in dialog.findChildren(app.Button) if b.text() == "Open in editor")
        assert button.isEnabled()
        button.click()

    monkeypatch.setattr(app.QDialog, "exec", open_editor)
    page._review_drafts()
    assert page.current_item == item and page.caption_edit.toPlainText() == "review this"
    assert not page.inspector.isHidden()
    assert not window.task_manager.active_tasks()
    assert Path(item.caption_path).read_text() == "two"


def test_cancel_worker_before_start_does_not_run(tmp_path):
    from lora_organiser.tasks import TaskWorker

    cancel = threading.Event()
    cancel.set()
    seen = []
    worker = TaskWorker("queued", lambda *_: seen.append("ran"), cancel)
    worker.signals.cancelled.connect(seen.append)
    worker.run()
    assert seen == ["queued"]


def test_batch_cannot_use_reassigned_folder(tmp_path):
    project = dataset(tmp_path / "A")
    other = dataset(tmp_path / "B")
    items = scan_project(project)
    stale = replace(project, image_root=other.image_root)
    assert not ops.batch_update_captions(stale, items, "append", "!").success
    assert (tmp_path / "A/one.txt").read_text() == (tmp_path / "B/one.txt").read_text() == "one"


def test_rename_restore_true_cycle(tmp_path):
    from lora_organiser.domain import OperationPlan

    project = dataset(tmp_path / "A")
    items = scan_project(project)
    paths = [item.caption_path for item in items]
    plan = OperationPlan("cycle", "rename", project.id, moves=((paths[0], paths[1]), (paths[1], paths[0])))
    repo = AppRepository()
    result = ops.execute_rename(plan, repo)
    assert result.success and [Path(path).read_text() for path in paths] == ["two", "one"]
    assert ops.restore_operation(result.undo_token, repo).success
    assert [Path(path).read_text() for path in paths] == ["one", "two"]
