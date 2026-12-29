"""Coalesce filesystem hints and compare a background snapshot with the active index."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QObject, QRunnable, QThreadPool, QTimer, Signal

from ..indexer import IMAGE_EXTENSIONS


class _Signals(QObject):
    finished = Signal(int, object)


class _Probe(QRunnable):
    def __init__(self, revision, project, previous, dirty):
        super().__init__()
        self.revision, self.project = revision, project
        self.previous, self.dirty = previous, dirty
        self.signals = _Signals()

    def run(self):
        images = Path(self.project.image_root)
        captions = self.project.resolved_caption_root()
        folders, files = set(), {}
        for root in {images, captions} - {None}:
            for base, dirs, names in os.walk(root):
                dirs[:] = [name for name in dirs if name != ".lora-organiser-trash"]
                parent = Path(base)
                folders.add(str(parent))
                for name in names:
                    path = parent / name
                    suffix = path.suffix.lower()
                    caption = suffix == ".txt" and captions and path.is_relative_to(captions)
                    if not caption and not (suffix in IMAGE_EXTENSIONS and path.is_relative_to(images)):
                        continue
                    try:
                        stat = path.stat()
                        stamp = (stat.st_size, stat.st_mtime_ns, stat.st_ino)
                        prior = self.previous.get(path)
                        if caption and (not prior or stamp != prior[0] or path in self.dirty):
                            digest = hashlib.sha256(path.read_bytes()).hexdigest()
                        else:
                            digest = prior[1] if caption else None
                        files[path] = (stamp, digest)
                    except OSError:
                        continue
        self.signals.finished.emit(self.revision, (folders, files))


class DatasetMonitor(QObject):
    changed = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.native = QFileSystemWatcher(self)
        self.native.directoryChanged.connect(self.schedule)
        self.native.fileChanged.connect(self.schedule)
        self.debounce = QTimer(self, singleShot=True, interval=320)
        self.debounce.timeout.connect(self.probe)
        # Some platforms impose watch limits or drop a watch on atomic replacement.
        self.poll = QTimer(self, interval=15000)
        self.poll.timeout.connect(self.probe)
        self.revision = 0
        self.project = None
        self.running = self.paused = self.notified = False
        self.previous = {}
        self.dirty = set()

    def reset(self, project=None, items=(), orphans=None):
        self.revision += 1
        self.debounce.stop()
        self.poll.stop()
        self.project = project
        self.notified = False
        self.previous = {}
        self.dirty.clear()
        self.expected = {}
        self.initial = True
        self.orphans = None if orphans is None else {Path(path) for path in orphans}
        self._watch(set())
        if not project or not project.image_root:
            return
        for item in items:
            self.expected[Path(item.image_path)] = (item.size_bytes, item.modified_ns)
            if item.caption_path:
                self.expected[Path(item.caption_path)] = item.caption_digest
        self.poll.start()
        self.schedule()

    def _watch(self, wanted):
        current = set(self.native.directories() + self.native.files())
        if current - wanted:
            self.native.removePaths(list(current - wanted))
        if wanted - current:
            self.native.addPaths(list(wanted - current))

    def saved(self, item):
        if self.project and self.project.id == item.project_id:
            self.expected[Path(item.caption_path)] = item.caption_digest
            self.revision += 1
            self.schedule(item.caption_path)

    def set_paused(self, paused):
        if paused != self.paused:
            self.paused = paused
            self.revision += 1
            if not paused:
                self.schedule()

    def schedule(self, path=""):
        if self.project and self.project.image_root and not self.notified:
            if path:
                self.dirty.add(Path(path))
            self.debounce.start()

    def probe(self):
        if self.running:
            self.schedule()
            return
        if self.paused or self.notified or not self.project or not self.project.image_root:
            return
        self.running = True
        worker = _Probe(self.revision, self.project, self.previous, self.dirty)
        self.dirty = set()
        worker.signals.finished.connect(self._finish)
        QThreadPool.globalInstance().start(worker)

    def _finish(self, revision, snapshot):
        self.running = False
        if revision != self.revision:
            self.schedule()
            return
        folders, files = snapshot
        watches = folders | {str(path) for path in files if path.suffix.lower() == ".txt"}
        self._watch(watches)
        actual = {path: (digest if digest else stamp[:2]) for path, (stamp, digest) in files.items()}
        if self.initial:
            # Existing orphan captions are legitimate baseline entries.
            for path, signature in actual.items():
                if path.suffix.lower() == ".txt" and (self.orphans is None or path in self.orphans):
                    self.expected.setdefault(path, signature)
            self.initial = False
        self.previous = files
        roots = [self.project.image_root, self.project.resolved_caption_root()]
        if actual != self.expected or any(str(Path(root)) not in folders for root in roots if root):
            self.notified = True
            self.poll.stop()
            self.changed.emit()
