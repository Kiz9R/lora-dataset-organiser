from __future__ import annotations

import json
import threading
import time
import traceback
from pathlib import Path
from collections.abc import Callable
from uuid import uuid4

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from dataclasses import asdict

from .domain import OperationResult, StageStatus, TaskSnapshot, TaskStage, TaskStatus, utc_now
from .paths import logs_dir
from .storage import AppRepository


class WorkerSignals(QObject):
    started = Signal(str)
    progress = Signal(str, int, int, str, str)
    succeeded = Signal(str, object)
    failed = Signal(str, str)
    cancelled = Signal(str)


class TaskWorker(QRunnable):
    def __init__(self, task_id: str, function: Callable, cancel_event: threading.Event):
        super().__init__()
        self.task_id = task_id
        self.function = function
        self.cancel_event = cancel_event
        self.signals = WorkerSignals()

    def run(self) -> None:
        last_emit = 0.0

        def progress(current: int, total: int, filename: str = "", stage: str = "Processing"):
            nonlocal last_emit
            now = time.monotonic()
            if now - last_emit >= 0.1 or current >= total:
                last_emit = now
                self.signals.progress.emit(self.task_id, current, total, filename, stage)

        try:
            self.signals.started.emit(self.task_id)
            if self.cancel_event.is_set():
                self.signals.cancelled.emit(self.task_id)
                return
            result = self.function(progress, self.cancel_event)
            # A returned operation has crossed its own commit or cancellation boundary.
            if self.cancel_event.is_set() and not isinstance(result, OperationResult):
                self.signals.cancelled.emit(self.task_id)
            else:
                self.signals.succeeded.emit(self.task_id, result)
        except Exception:
            self.signals.failed.emit(self.task_id, traceback.format_exc())


class TaskManager(QObject):
    task_updated = Signal(object)
    task_finished = Signal(str, object)

    def __init__(self, repository: AppRepository, parent=None):
        super().__init__(parent)
        self.repository = repository
        self.pool = QThreadPool.globalInstance()
        self.tasks: dict[str, TaskSnapshot] = {}
        self._cancel_events: dict[str, threading.Event] = {}
        self._started: dict[str, float] = {}
        self._pending: dict[str, TaskWorker] = {}
        self._scopes: dict[str, tuple[str, tuple[Path, ...]]] = {}
        self._mutating_task_ids: set[str] = set()
        for task in self.repository.list_tasks():
            if task.status not in self._terminal_statuses():
                task.status = TaskStatus.FAILED
                task.result_summary = "Interrupted when the application previously closed"
                task.error_count += 1
                self.repository.save_task(task)
            self.tasks[task.id] = task

    def submit(
        self,
        title: str,
        operation_type: str,
        function: Callable,
        project_id: str | None = None,
        mutating: bool = False,
    ) -> str:
        task_id = str(uuid4())
        task = TaskSnapshot(
            task_id, project_id, operation_type, title,
            stages=[TaskStage("Preparing", StageStatus.QUEUED)],
            diagnostic_log_path=str(logs_dir() / f"{task_id}.log"),
        )
        self.tasks[task_id] = task
        cancel_event = threading.Event()
        self._cancel_events[task_id] = cancel_event
        self._started[task_id] = time.monotonic()
        if mutating:
            self._mutating_task_ids.add(task_id)
        if project_id:
            project = self.repository.get_project(project_id)
            roots = (project.image_root, project.resolved_caption_root()) if project else ()
            self._scopes[task_id] = project_id, tuple(Path(root).resolve() for root in roots if root)
        worker = TaskWorker(task_id, function, cancel_event)
        worker.signals.started.connect(self._on_started)
        worker.signals.progress.connect(self._on_progress)
        worker.signals.succeeded.connect(self._on_succeeded)
        worker.signals.failed.connect(self._on_failed)
        worker.signals.cancelled.connect(self._on_cancelled)
        self._publish(task)
        self._pending[task_id] = worker
        self._dispatch()
        return task_id

    def _dispatch(self) -> None:
        # Reserve overlapping folders in submission order, without blocking pool threads.
        occupied = []
        for task_id, (project_id, roots) in self._scopes.items():
            if task_id not in self._pending:
                occupied.append((project_id, roots))
        for task_id, worker in list(self._pending.items()):
            scope = self._scopes.get(task_id)
            if scope:
                project_id, roots = scope
                busy = any(
                    project_id == other_id or any(
                        a.is_relative_to(b) or b.is_relative_to(a) for a in roots for b in other_roots
                    )
                    for other_id, other_roots in occupied
                )
                occupied.append(scope)
                if busy:
                    continue
            self._pending.pop(task_id)
            self.pool.start(worker)

    def _finish(self, task_id: str, result) -> None:
        self._mutating_task_ids.discard(task_id)
        self._cancel_events.pop(task_id, None)
        self._started.pop(task_id, None)
        self.task_finished.emit(task_id, result)
        self._scopes.pop(task_id, None)
        self._dispatch()

    def cancel(self, task_id: str) -> None:
        event = self._cancel_events.get(task_id)
        task = self.tasks.get(task_id)
        if event and task and task.status not in self._terminal_statuses():
            event.set()
            task.status = TaskStatus.CANCELLING
            self._publish(task)
            if self._pending.pop(task_id, None):
                self._on_cancelled(task_id)

    def active_tasks(self) -> list[TaskSnapshot]:
        terminal = self._terminal_statuses()
        return [task for task in self.tasks.values() if task.status not in terminal]

    def has_active_mutating_task(self, project_id: str) -> bool:
        terminal = self._terminal_statuses()
        return any(
            task_id in self._mutating_task_ids
            and task.project_id == project_id
            and task.status not in terminal
            for task_id, task in self.tasks.items()
        )

    def has_active_task(self, project_id: str) -> bool:
        terminal = self._terminal_statuses()
        return any(
            task.project_id == project_id and task.status not in terminal
            for task in self.tasks.values()
        )

    def forget_project_history(self, project_id: str) -> None:
        for task_id in [
            task_id for task_id, task in self.tasks.items()
            if task.project_id == project_id and task.status in self._terminal_statuses()
        ]:
            self.tasks.pop(task_id, None)
            self._cancel_events.pop(task_id, None)
            self._started.pop(task_id, None)
            self._mutating_task_ids.discard(task_id)

    @staticmethod
    def _terminal_statuses() -> set[TaskStatus]:
        return {TaskStatus.COMPLETED, TaskStatus.COMPLETED_WARNINGS, TaskStatus.FAILED, TaskStatus.CANCELLED}

    def _on_progress(self, task_id: str, current: int, total: int, filename: str, stage: str) -> None:
        task = self.tasks[task_id]
        if task.status != TaskStatus.CANCELLING:
            task.status = TaskStatus.RUNNING
        task.current = current
        task.total = total
        task.current_file = filename
        task.result_summary = stage
        if not task.stages or task.stages[-1].name != stage:
            if task.stages:
                task.stages[-1].status = StageStatus.COMPLETED
            task.stages.append(TaskStage(stage, StageStatus.ACTIVE, current, total))
        else:
            task.stages[-1].status = StageStatus.ACTIVE
            task.stages[-1].current = current
            task.stages[-1].total = total
        self._publish(task)

    def _on_started(self, task_id: str) -> None:
        task = self.tasks[task_id]
        if task.status != TaskStatus.CANCELLING:
            task.status = TaskStatus.PREPARING
        task.stages[0].status = StageStatus.ACTIVE
        self._publish(task)

    def _on_succeeded(self, task_id: str, result) -> None:
        task = self.tasks[task_id]
        warnings = len(result.warnings) if isinstance(result, OperationResult) else 0
        success = result.success if isinstance(result, OperationResult) else True
        cancelled = isinstance(result, OperationResult) and result.cancelled
        late = success and self._cancel_events[task_id].is_set()
        task.warning_count = warnings
        task.status = (
            TaskStatus.CANCELLED if cancelled else TaskStatus.FAILED if not success
            else TaskStatus.COMPLETED_WARNINGS if warnings
            else TaskStatus.COMPLETED
        )
        task.error_count = len(result.errors) if isinstance(result, OperationResult) else 0
        if isinstance(result, OperationResult):
            task.changed_count = len(result.committed)
            task.skipped_count = len(result.skipped)
            task.failed_count = len(result.errors)
            task.output_path = result.output_path
            retry = result.details.get("retry")
            if retry and retry.get("items"):
                task.retry = retry
        task.result_summary = _result_summary(result) + (" · Completed before cancellation" if late else "")
        if task.stages:
            task.stages[-1].status = (
                StageStatus.CANCELLED if cancelled else StageStatus.COMPLETED if success else StageStatus.FAILED
            )
        self._write_log(task, result)
        self._publish(task)
        self._finish(task_id, result)

    def _on_failed(self, task_id: str, error: str) -> None:
        task = self.tasks[task_id]
        task.status = TaskStatus.FAILED
        task.error_count = 1
        task.result_summary = error.strip().splitlines()[-1]
        if task.stages:
            task.stages[-1].status = StageStatus.FAILED
        self._write_log(task, error)
        self._publish(task)
        self._finish(task_id, error)

    def _on_cancelled(self, task_id: str) -> None:
        task = self.tasks[task_id]
        task.status = TaskStatus.CANCELLED
        task.result_summary = "Cancelled safely"
        if task.stages:
            task.stages[-1].status = StageStatus.CANCELLED
        self._write_log(task, "Cancelled safely")
        self._publish(task)
        self._finish(task_id, None)

    def _publish(self, task: TaskSnapshot) -> None:
        task.cancellable = task.status not in self._terminal_statuses() and task.status != TaskStatus.CANCELLING
        task.elapsed_seconds = max(0.0, time.monotonic() - self._started.get(task.id, time.monotonic()))
        task.updated_at = utc_now()
        self.repository.save_task(task)
        self.task_updated.emit(task)

    def _write_log(self, task: TaskSnapshot, result) -> None:
        if not task.diagnostic_log_path:
            return
        payload = asdict(result) if isinstance(result, OperationResult) else result
        if isinstance(result, OperationResult):
            payload["details"].pop("retry", None)
        elif isinstance(result, list):
            payload = {"indexed": len(result)}
        try:
            with open(task.diagnostic_log_path, "w", encoding="utf-8") as stream:
                stream.write(json.dumps(payload, indent=2, default=str) if not isinstance(payload, str) else payload)
        except OSError:
            pass


def _result_summary(result) -> str:
    if isinstance(result, OperationResult):
        counts = f"{len(result.committed)} completed, {len(result.skipped)} skipped"
        if result.errors:
            counts += f", {len(result.errors)} failed · {result.errors[0]}"
        if result.cancelled:
            outcome = "Partially completed" if result.committed else "Cancelled before commit"
            return f"{outcome} · {counts}"
        if result.output_path:
            counts += f" · {result.output_path}"
        return counts
    if isinstance(result, list):
        return f"{len(result)} items indexed"
    return "Completed"
