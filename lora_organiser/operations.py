from __future__ import annotations

import errno
import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
import time
from pathlib import Path
from typing import Callable, Iterable
from uuid import uuid4

from PIL import Image, ImageOps

from .domain import DatasetItem, OperationPlan, OperationResult, ProjectConfig
from .storage import AppRepository
from .history import file_identity, restore_conflicts, transform_caption


ProgressCallback = Callable[[int, int, str, str], None]


def _cancelled(cancel_event) -> bool:
    return cancel_event is not None and cancel_event.is_set()


def _pair_error(item: DatasetItem, project: ProjectConfig) -> str | None:
    if item.project_id != project.id:
        return "Item belongs to another workspace."
    if not project.image_root or Path(item.image_path) != Path(project.image_root) / item.image_relative_path:
        return "The image folder changed. Rescan this workspace."
    root = project.resolved_caption_root()
    if item.caption_path and (not root or not Path(item.caption_path).is_relative_to(root)):
        return "The caption folder changed. Rescan this workspace."
    try:
        current = Path(item.image_path).stat()
    except OSError as exc:
        return str(exc)
    if (current.st_size, current.st_mtime_ns) != (item.size_bytes, item.modified_ns):
        return "Image changed. Rescan before editing this pair."
    if item.caption_ambiguous:
        return f"Ambiguous caption for {item.image_relative_path}. Resolve the pairing and rescan."
    return None


def caption_target(item: DatasetItem, project: ProjectConfig) -> Path:
    root = project.resolved_caption_root()
    if root is None:
        raise ValueError("Caption location is not configured.")
    return Path(item.caption_path) if item.caption_path else root / Path(item.image_relative_path).with_suffix(".txt")


def _digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


class _Cancelled(Exception):
    """The operation stopped at an explicit cancellation boundary."""


def _check_cancel(cancel_event) -> None:
    if _cancelled(cancel_event):
        raise _Cancelled("Cancelled before commit.")


def _atomic_text_write(path: Path, text: str, expected: str | None, cancel_event=None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        if expected is None:
            _check_cancel(cancel_event)
            _move_new(Path(temporary_name), path)
        else:
            if _digest(path.read_bytes()) != expected:
                raise ValueError("Caption changed since preview. Rescan and review before retrying.")
            _check_cancel(cancel_event)
            os.replace(temporary_name, path)
    except Exception:
        try:
            os.unlink(temporary_name)
        except OSError:
            pass
        raise


def _write_revision(repository, token, item, path, text, expected, operation, cancel_event=None):
    # Record before publication, so a history failure cannot destroy the previous text.
    raw = path.read_bytes() if expected is not None else None
    if raw is not None and _digest(raw) != expected:
        raise ValueError("Caption changed since preview. Rescan and review before retrying.")
    prior = raw.decode("utf-8") if raw is not None else None
    if prior == text:
        return False
    repository.record_caption(token, item, path, prior, text, operation)
    try:
        _atomic_text_write(path, text, expected, cancel_event)
    except Exception:
        repository.forget_unwritten_caption(token, path)
        raise
    return True


def save_caption(item: DatasetItem, project: ProjectConfig, text: str,
                 repository: AppRepository | None = None) -> OperationResult:
    started = time.monotonic()
    caption_root = project.resolved_caption_root()
    if caption_root is None:
        return OperationResult(False, "save_caption", errors=("Caption location is not configured.",))
    if error := _pair_error(item, project):
        return OperationResult(False, "save_caption", errors=(error,))
    target = caption_target(item, project)
    try:
        expected = item.caption_digest or (_digest(item.caption_text.encode()) if item.caption_exists else None)
        token = str(uuid4())
        changed = _write_revision(repository or AppRepository(), token, item, target, text, expected, "save_caption")
        return OperationResult(
            True, "save_caption", (str(target),) if changed else (), skipped=() if changed else (str(target),),
            undo_token=token if changed else None, elapsed_seconds=time.monotonic() - started,
            details={"caption_path": str(target), "digest": _digest(text.encode())},
        )
    except Exception as exc:
        return OperationResult(False, "save_caption", errors=(str(exc),), elapsed_seconds=time.monotonic() - started)


def create_missing_captions(
    project: ProjectConfig,
    items: Iterable[DatasetItem],
    progress: ProgressCallback | None = None,
    cancel_event=None,
) -> OperationResult:
    started = time.monotonic()
    missing = [item for item in items if not item.caption_exists]
    committed: list[str] = []
    skipped: list[str] = []
    caption_root = project.resolved_caption_root()
    if caption_root is None:
        return OperationResult(False, "create_missing_captions", errors=("Caption location is not configured.",))
    errors: list[str] = []
    retry = {"kind": "captions", "items": []}
    for index, item in enumerate(missing, 1):
        if _cancelled(cancel_event):
            return OperationResult(
                False, "create_missing_captions", tuple(committed), tuple(skipped),
                cancelled=True, errors=tuple(errors), details={"retry": retry}, elapsed_seconds=time.monotonic() - started,
            )
        target = caption_root / Path(item.image_relative_path).with_suffix(".txt")
        if error := _pair_error(item, project):
            errors.append(error)
            continue
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("x", encoding="utf-8"):
                pass
            committed.append(str(target))
        except FileExistsError:
            skipped.append(str(target))
        except OSError as exc:
            errors.append(f"{target}: {exc}")
            retry["items"].append([item.id, item.image_path, str(target), None])
        if progress:
            progress(index, len(missing), item.image_relative_path, "Creating missing captions")
    return OperationResult(
        not errors, "create_missing_captions", tuple(committed), tuple(skipped), errors=tuple(errors),
        details={"retry": retry}, elapsed_seconds=time.monotonic() - started,
    )


def batch_update_captions(
    project: ProjectConfig,
    items: Iterable[DatasetItem],
    mode: str,
    value: str,
    replacement: str = "",
    progress: ProgressCallback | None = None,
    cancel_event=None,
    repository: AppRepository | None = None,
) -> OperationResult:
    started = time.monotonic()
    repository = repository or AppRepository()
    token = str(uuid4())
    retry = {"kind": "caption_batch", "mode": mode, "value": value, "replacement": replacement, "items": []}
    candidates = list(items)
    if mode not in {"prepend", "append", "replace"}:
        raise ValueError(f"Unsupported caption batch mode: {mode}")
    committed, skipped, errors = [], [], []
    cancelled = False
    for index, item in enumerate(candidates, 1):
        try:
            _check_cancel(cancel_event)
            if error := _pair_error(item, project):
                raise ValueError(error)
            if not item.caption_exists or not item.caption_path:
                skipped.append(item.image_relative_path)
            else:
                path = Path(item.caption_path)
                raw = path.read_bytes()
                expected = item.caption_digest or _digest(item.caption_text.encode())
                if _digest(raw) != expected:
                    raise ValueError("Caption changed since preview. Rescan and review before retrying.")
                current = raw.decode("utf-8")
                updated = transform_caption(current, mode, value, replacement)
                if updated == current:
                    skipped.append(str(path))
                else:
                    _write_revision(repository, token, item, path, updated, expected, "caption_batch", cancel_event)
                    committed.append(str(path))
        except _Cancelled:
            cancelled = True
            break
        except (OSError, ValueError, sqlite3.Error) as exc:
            errors.append(f"{item.caption_path or item.image_relative_path}: {exc}")
            if isinstance(exc, OSError) and item.caption_digest:
                retry["items"].append([item.id, item.image_path, item.caption_path, item.caption_digest])
        if progress:
            progress(index, len(candidates), item.image_relative_path, "Updating captions")
    return OperationResult(
        not errors and not cancelled, "batch_update_captions", tuple(committed), tuple(skipped),
        errors=tuple(errors), elapsed_seconds=time.monotonic() - started, cancelled=cancelled,
        undo_token=token if committed else None, details={"retry": retry},
    )


def _move_conflicts(items, caption_root) -> tuple[str, ...]:
    """Revalidate the indexed pair inside the scheduled worker, before any moves."""
    conflicts = []
    for item in items:
        try:
            stat = Path(item.image_path).stat()
            if (stat.st_size, stat.st_mtime_ns) != (item.size_bytes, item.modified_ns):
                conflicts.append(f"Image changed. Rescan before moving {item.image_relative_path}.")
            if item.caption_path:
                raw = Path(item.caption_path).read_bytes()
                if _digest(raw) != (item.caption_digest or _digest(item.caption_text.encode())):
                    conflicts.append(f"Caption changed. Rescan before moving {item.image_relative_path}.")
            elif caption_root and (Path(caption_root) / Path(item.image_relative_path).with_suffix(".txt")).exists():
                conflicts.append(f"New caption found. Rescan before moving {item.image_relative_path}.")
        except OSError as exc:
            conflicts.append(str(exc))
    return tuple(conflicts)


def trash_items(
    project: ProjectConfig,
    items: Iterable[DatasetItem],
    repository: AppRepository,
    progress: ProgressCallback | None = None,
    cancel_event=None,
) -> OperationResult:
    started = time.monotonic()
    selected = list(items)
    token = str(uuid4())
    if not project.image_root:
        return OperationResult(False, "trash", errors=("Image folder is not configured.",))
    for item in selected:
        if error := _pair_error(item, project):
            return OperationResult(False, "trash", errors=(error,))
    if conflicts := _move_conflicts(selected, project.resolved_caption_root()):
        return OperationResult(False, "trash", errors=conflicts)
    trash_root = Path(project.image_root) / ".lora-organiser-trash" / token
    moves: list[tuple[str, str]] = []
    committed: list[str] = []
    try:
        for index, item in enumerate(selected, 1):
            if _cancelled(cancel_event):
                raise _Cancelled("Cancelled before all items were moved.")
            sources = [Path(item.image_path)]
            if item.caption_path:
                sources.append(Path(item.caption_path))
            for source in sources:
                if not source.is_file():
                    raise FileNotFoundError(f"Source is missing: {source}")
                category = "images" if source == Path(item.image_path) else "captions"
                destination = trash_root / category / source.name
                destination.parent.mkdir(parents=True, exist_ok=True)
                counter = 1
                while destination.exists():
                    destination = destination.with_stem(f"{source.stem}-{counter}")
                    counter += 1
                _move_new(source, destination)
                moves.append((str(source), str(destination)))
                committed.append(str(source))
            if progress:
                progress(index, len(selected), item.image_relative_path, "Moving to project trash")
        _check_cancel(cancel_event)
        repository.save_journal(token, project.id, "trash", _move_record(moves))
        return OperationResult(
            True, "trash", tuple(committed), elapsed_seconds=time.monotonic() - started,
            undo_token=token,
        )
    except Exception as exc:
        rollback_errors = []
        for source, destination in reversed(moves):
            try:
                Path(source).parent.mkdir(parents=True, exist_ok=True)
                _move_new(Path(destination), Path(source))
            except Exception as rollback_exc:
                rollback_errors.append(str(rollback_exc))
        return OperationResult(
            False, "trash", errors=tuple(rollback_errors) if isinstance(exc, _Cancelled) else (str(exc), *rollback_errors),
            cancelled=isinstance(exc, _Cancelled) and not rollback_errors,
            elapsed_seconds=time.monotonic() - started,
        )


def _move_new(source: Path, target: Path) -> None:
    """Move without replacing a file that appeared after preflight."""
    try:
        if os.name == "nt":
            source.rename(target)  # On Windows rename fails when the target exists.
            return
        os.link(source, target)
    except OSError as exc:
        if exc.errno != errno.EXDEV and getattr(exc, "winerror", None) != 17:
            raise
        # A separate caption folder can be on a different drive from project trash.
        with source.open("rb") as reader, target.open("xb") as writer:
            try:
                shutil.copyfileobj(reader, writer)
                writer.flush()
                os.fsync(writer.fileno())
            except Exception:
                writer.close()
                target.unlink()
                raise
    try:
        source.unlink()
    except Exception:
        target.unlink()
        raise


def _staged_moves(moves, operation, finalize, progress=None, cancel_event=None) -> OperationResult:
    """Stage every source, then publish. Roll back in two passes for cycles and swaps."""
    started = time.monotonic()
    staged: list[tuple[Path, Path, Path]] = []
    published = 0
    try:
        pairs = [(Path(src), Path(dst)) for src, dst in moves]
        total = len(pairs)
        sources = {src for src, _ in pairs}
        if not total or len(sources) != total or len({dst for _, dst in pairs}) != total:
            raise ValueError("Expected a non-empty, one-to-one file mapping.")
        for src, dst in pairs:
            if not src.is_file():
                raise FileNotFoundError(f"Source is missing: {src}")
            if os.path.lexists(dst) and dst not in sources:
                raise FileExistsError(f"Destination already exists: {dst}")
        for src, dst in pairs:
            _check_cancel(cancel_event)
            tmp = src.with_name(f".lora-{uuid4().hex}.tmp")
            _move_new(src, tmp)
            staged.append((src, tmp, dst))
            if progress:
                progress(len(staged), total * 2, src.name, "Staging rename")
        for src, tmp, dst in staged:
            _check_cancel(cancel_event)
            dst.parent.mkdir(parents=True, exist_ok=True)
            _move_new(tmp, dst)
            published += 1
            if progress:
                progress(total + published, total * 2, dst.name, "Committing rename")
        _check_cancel(cancel_event)
        token = finalize()
        return OperationResult(True, operation, tuple(str(dst) for _, dst in pairs),
                               undo_token=token, elapsed_seconds=time.monotonic() - started)
    except Exception as exc:
        errors = [] if isinstance(exc, _Cancelled) else [str(exc)]
        # Never guess which files belong to us by checking destination existence.
        for _, tmp, dst in reversed(staged[:published]):
            try:
                _move_new(dst, tmp)
            except OSError as rollback:
                errors.append(f"Rollback failed for {dst}: {rollback}")
        for src, tmp, _ in reversed(staged):
            try:
                _move_new(tmp, src)
            except OSError as rollback:
                errors.append(f"Rollback failed for {src}. Check {tmp}: {rollback}")
        return OperationResult(False, operation, errors=tuple(errors), cancelled=not errors,
                               elapsed_seconds=time.monotonic() - started)


def _move_record(moves) -> dict:
    return {"version": 2, "moves": moves,
            "identities": {str(dst): file_identity(Path(dst)) for _, dst in moves}}


def _undo_captions(entry, repository, progress, cancel_event):
    started = time.monotonic()
    restored = []
    try:
        for edit in entry["edits"]:
            _check_cancel(cancel_event)
            target = Path(edit["target"])
            expected = _digest(edit["after_text"].encode())
            old = edit["before_text"]
            if old is None:
                if _digest(target.read_bytes()) != expected:
                    raise ValueError(f"Caption changed: {target}")
                # Preserve a newly created file in private trash as well as in history.
                archived = target.parent / ".lora-organiser-trash" / entry["token"] / target.name
                archived.parent.mkdir(parents=True, exist_ok=True)
                _move_new(target, archived)
            else:
                _atomic_text_write(target, old, expected, cancel_event)
            restored.append(edit)
            if progress:
                progress(len(restored), len(entry["edits"]), target.name, "Undoing captions")
        _check_cancel(cancel_event)
        repository.mark_captions_restored(entry["token"])
        return OperationResult(True, "restore", tuple(row["target"] for row in restored),
                               elapsed_seconds=time.monotonic() - started)
    except Exception as exc:
        errors = [] if isinstance(exc, _Cancelled) else [str(exc)]
        remaining = []
        for edit in reversed(restored):
            target = Path(edit["target"])
            try:
                if edit["before_text"] is None:
                    _move_new(target.parent / ".lora-organiser-trash" / entry["token"] / target.name, target)
                else:
                    _atomic_text_write(target, edit["after_text"], _digest(edit["before_text"].encode()))
            except Exception as rollback:
                errors.append(f"Rollback failed for {target}: {rollback}")
                remaining.append(str(target))
        return OperationResult(False, "restore", tuple(remaining), errors=tuple(errors),
                               cancelled=not errors, elapsed_seconds=time.monotonic() - started)


def restore_operation(token: str, repository: AppRepository, progress=None, cancel_event=None,
                      project: ProjectConfig | None = None) -> OperationResult:
    entry = repository.history_entry(token)
    errors = restore_conflicts(entry, project)
    if errors:
        return OperationResult(False, "restore", errors=tuple(errors))
    if "edits" in entry:
        return _undo_captions(entry, repository, progress, cancel_event)
    moves = [(current, original) for original, current in entry["moves"]]
    return _staged_moves(moves, "restore", lambda: repository.consume_journal(token), progress, cancel_event)


def retry_items(project: ProjectConfig, items: list[DatasetItem], retry: dict) -> list[DatasetItem]:
    """Exclude successes, conflicts, missing pairs and anything changed since the failure."""
    if retry.get("kind") not in {"captions", "caption_batch"}:
        return []
    indexed = {item.id: item for item in items}
    eligible = []
    for item_id, image, caption, digest in retry["items"]:
        item = indexed.get(item_id)
        if not item or item.image_path != image or _pair_error(item, project):
            continue
        if not project.resolved_caption_root() or caption_target(item, project) != Path(caption):
            continue
        if retry["kind"] == "captions" and not item.caption_exists and not Path(caption).exists():
            eligible.append(item)
        elif retry["kind"] == "caption_batch" and digest and item.caption_digest == digest:
            eligible.append(item)
    return eligible


def plan_sequential_rename(project: ProjectConfig, items: Iterable[DatasetItem]) -> OperationPlan:
    selected = sorted(items, key=lambda item: item.image_relative_path.casefold())
    digits = max(2, len(str(len(selected))))
    moves: list[tuple[str, str]] = []
    conflicts: list[str] = []
    if not project.image_root:
        raise ValueError("Image folder is not configured.")
    image_root = Path(project.image_root)
    caption_root = project.resolved_caption_root()
    source_paths = {Path(item.image_path).resolve() for item in selected}
    source_paths.update(Path(item.caption_path).resolve() for item in selected if item.caption_path)
    for index, item in enumerate(selected, 1):
        if error := _pair_error(item, project):
            conflicts.append(error)
        new_stem = f"{index:0{digits}d}"
        image_target = image_root / f"{new_stem}{item.extension}"
        moves.append((item.image_path, str(image_target)))
        if image_target.exists() and image_target.resolve() not in source_paths:
            conflicts.append(str(image_target))
        if item.caption_path and caption_root:
            caption_target = caption_root / f"{new_stem}.txt"
            moves.append((item.caption_path, str(caption_target)))
            if caption_target.exists() and caption_target.resolve() not in source_paths:
                conflicts.append(str(caption_target))
    return OperationPlan(
        str(uuid4()), "sequential_rename", project.id, moves=tuple(moves),
        conflicts=tuple(conflicts), estimated_items=len(selected),
        source_items=tuple(selected), caption_root=str(caption_root) if caption_root else None,
    )


def execute_rename(
    plan: OperationPlan,
    repository: AppRepository,
    progress: ProgressCallback | None = None,
    cancel_event=None,
) -> OperationResult:
    if plan.conflicts:
        return OperationResult(False, plan.operation_type, errors=("Resolve destination conflicts before renaming.",),
                               details={"conflicts": plan.conflicts})

    if conflicts := _move_conflicts(plan.source_items, plan.caption_root):
        return OperationResult(False, plan.operation_type, errors=conflicts)

    def write_journal():
        token = str(uuid4())
        repository.save_journal(token, plan.project_id, "rename", _move_record(plan.moves))
        return token

    return _staged_moves(plan.moves, plan.operation_type, write_journal, progress, cancel_event)


def _versioned_destination(destination: Path) -> Path:
    if not destination.exists():
        return destination
    counter = 2
    while True:
        candidate = destination.with_name(f"{destination.name}-v{counter}")
        if not candidate.exists():
            return candidate
        counter += 1


def transform_image(source: Path, destination: Path, width: int, height: int, mode: str) -> None:
    with Image.open(source) as image:
        if mode == "stretch":
            transformed = image.resize((width, height), Image.Resampling.LANCZOS)
        elif mode == "crop":
            transformed = ImageOps.fit(image, (width, height), Image.Resampling.LANCZOS)
        elif mode == "pad":
            transformed = ImageOps.pad(image, (width, height), Image.Resampling.LANCZOS, color=(24, 24, 24))
        elif mode == "fit":
            transformed = ImageOps.contain(image, (width, height), Image.Resampling.LANCZOS)
        else:
            image.copy().save(destination)
            return
        if transformed.mode in {"RGBA", "LA"} and destination.suffix.lower() in {".jpg", ".jpeg"}:
            background = Image.new("RGB", transformed.size, (24, 24, 24))
            background.paste(transformed, mask=transformed.getchannel("A"))
            transformed = background
        transformed.save(destination)


def export_dataset(
    project: ProjectConfig,
    items: Iterable[DatasetItem],
    destination: str | Path,
    layout: str = "combined",
    naming: str = "preserve",
    transform_mode: str = "none",
    width: int = 1024,
    height: int = 1024,
    progress: ProgressCallback | None = None,
    cancel_event=None,
) -> OperationResult:
    started = time.monotonic()
    selected = list(items)
    final_destination = _versioned_destination(Path(destination).resolve())
    staging = final_destination.parent / f".{final_destination.name}.staging-{uuid4().hex}"
    committed: list[str] = []
    warnings: list[str] = []
    manifest_items: list[dict] = []
    digits = max(2, len(str(len(selected))))
    try:
        staging.mkdir(parents=True, exist_ok=False)
        for index, item in enumerate(selected, 1):
            if _cancelled(cancel_event):
                raise _Cancelled("Export cancelled before commit.")
            if error := _pair_error(item, project):
                raise ValueError(error)
            stem = item.stem if naming == "preserve" else f"{index:0{digits}d}"
            image_dir = staging if layout == "combined" else staging / "images"
            caption_dir = staging if layout == "combined" else staging / "captions"
            image_dir.mkdir(parents=True, exist_ok=True)
            caption_dir.mkdir(parents=True, exist_ok=True)
            image_target = image_dir / f"{stem}{item.extension}"
            caption_target = caption_dir / f"{stem}.txt"
            if image_target.exists() or caption_target.exists():
                raise FileExistsError(f"Generated export name is not unique: {stem}")
            if transform_mode == "none":
                shutil.copy2(item.image_path, image_target)
            else:
                transform_image(Path(item.image_path), image_target, width, height, transform_mode)
            if item.caption_path and Path(item.caption_path).exists():
                shutil.copy2(item.caption_path, caption_target)
            else:
                warnings.append(f"Missing caption: {item.image_relative_path}")
            committed.append(str(image_target))
            manifest_items.append({
                "source_image": item.image_path,
                "source_caption": item.caption_path,
                "output_image": image_target.relative_to(staging).as_posix(),
                "output_caption": caption_target.relative_to(staging).as_posix() if item.caption_path else None,
            })
            if progress:
                progress(index, len(selected), item.image_relative_path, "Exporting dataset")

        manifest = {
            "project_id": project.id,
            "project_name": project.name,
            "layout": layout,
            "naming": naming,
            "transform": {"mode": transform_mode, "width": width, "height": height},
            "items": manifest_items,
            "warnings": warnings,
        }
        (staging / "export-manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        (staging / "EXPORT-SUMMARY.md").write_text(
            f"# Export summary\n\n- Project: {project.name}\n- Images: {len(selected)}\n"
            f"- Layout: {layout}\n- Naming: {naming}\n- Warnings: {len(warnings)}\n",
            encoding="utf-8",
        )
        # Publication is the commit boundary. Later cancellation cannot retract an output.
        _check_cancel(cancel_event)
        os.replace(staging, final_destination)
        final_files = tuple(
            str(final_destination / Path(path).relative_to(staging)) for path in committed
        )
        return OperationResult(
            True, "export", final_files, warnings=tuple(warnings),
            elapsed_seconds=time.monotonic() - started, output_path=str(final_destination),
            details={"manifest": str(final_destination / "export-manifest.json")},
        )
    except Exception as exc:
        shutil.rmtree(staging, ignore_errors=True)
        return OperationResult(False, "export", errors=() if isinstance(exc, _Cancelled) else (str(exc),),
                               warnings=tuple(warnings), cancelled=isinstance(exc, _Cancelled),
                               elapsed_seconds=time.monotonic() - started)
