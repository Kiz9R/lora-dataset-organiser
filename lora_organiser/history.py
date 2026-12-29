"""Shared change previews and read-only restore checks."""
from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path

from .domain import DatasetItem, ProjectConfig


@dataclass(frozen=True)
class Preview:
    name: str
    before: str | None
    after: str | None
    reason: str = ""


def transform_caption(text: str, mode: str, value: str, replacement: str) -> str:
    if mode == "prepend":
        return value + text
    if mode == "append":
        return text + value
    if mode == "replace":
        return text.replace(value, replacement)
    raise ValueError(f"Unsupported caption batch mode: {mode}")


def batch_exclusions(items: list[DatasetItem], cancel_event=None) -> dict[str, str]:
    """Verify the text used for preview against disk once, off the GUI thread."""
    exclusions = {}
    for item in items:
        if cancel_event and cancel_event.is_set():
            break
        if item.caption_ambiguous:
            exclusions[item.id] = "Ambiguous caption"
        elif not item.caption_exists or not item.caption_path:
            exclusions[item.id] = "Missing caption"
        else:
            try:
                raw = Path(item.caption_path).read_bytes()
                if raw.decode("utf-8") != item.caption_text:
                    exclusions[item.id] = "Changed externally. Rescan first."
            except (OSError, UnicodeError):
                exclusions[item.id] = "Cannot read caption"
    return exclusions


def preview_batch(items: list[DatasetItem], mode: str, value: str, replacement: str,
                  exclusions: dict[str, str] | None = None) -> list[Preview]:
    changes = []
    for item in items:
        before = item.caption_text if item.caption_exists else None
        after = before
        reason = ""
        if exclusions and item.id in exclusions:
            reason = exclusions[item.id]
            if item.caption_exists:
                before = after = None
        elif item.caption_ambiguous:
            reason = "Ambiguous caption"
        elif not item.caption_exists or not item.caption_path:
            reason = "Missing caption"
        elif not value:
            reason = "Enter text to preview"
        else:
            after = transform_caption(before, mode, value, replacement)
            if after == before:
                reason = "No change"
        changes.append(Preview(item.image_relative_path, before, after, reason))
    return changes


def file_identity(path: Path) -> list[int] | str:
    if path.suffix.lower() == ".txt":
        return hashlib.sha256(path.read_bytes()).hexdigest()
    stat = path.stat()
    return [stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns]


def restore_conflicts(entry: dict | None, project: ProjectConfig | None = None) -> list[str]:
    """Check all files before moving even the first one. Repeat inside the worker."""
    if not entry or entry.get("restored"):
        return ["This operation is no longer available for undo."]
    if project and entry["project_id"] != project.id:
        return ["This operation belongs to a different workspace."]
    errors = []
    if "edits" in entry:
        for edit in entry["edits"]:
            target = Path(edit["target"])
            try:
                if project:
                    root = project.resolved_caption_root()
                    if not root or not target.is_relative_to(root):
                        raise ValueError("The configured caption folder has changed.")
                if not Path(edit["image_path"]).is_file():
                    raise ValueError("Original image missing. Restore its filename first.")
                if target.read_bytes() != edit["after_text"].encode("utf-8"):
                    raise ValueError("Caption changed since this edit. Undo newer edits first.")
            except (OSError, ValueError) as exc:
                errors.append(f"{target}: {exc}")
        return errors

    moves = [(Path(old), Path(current)) for old, current in entry["moves"]]
    sources = {current for _, current in moves}
    if not moves or len(sources) != len(moves) or len({old for old, _ in moves}) != len(moves):
        return ["The stored mapping is incomplete or ambiguous."]
    roots = [Path(path) for path in (project.image_root, project.resolved_caption_root()) if path] if project else []
    for old, current in moves:
        try:
            if project and not any(old.is_relative_to(root) for root in roots):
                errors.append(f"Original folder is no longer configured: {old}")
            if not current.is_file():
                errors.append(f"File missing: {current}")
            elif "identities" in entry and file_identity(current) != entry["identities"].get(str(current)):
                errors.append(f"File changed since the operation: {current}")
            if os.path.lexists(old) and old not in sources:
                errors.append(f"Destination already exists: {old}")
            if old.parent.exists() and not old.parent.is_dir():
                errors.append(f"Parent is not a folder: {old.parent}")
        except OSError as exc:
            errors.append(str(exc))
    return errors
