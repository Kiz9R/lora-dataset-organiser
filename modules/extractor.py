import os
import shutil
import time
from dataclasses import replace
from pathlib import Path

from .constants import IMAGE_EXTENSIONS
from lora_organiser.domain import OperationResult, ProjectConfig
from lora_organiser.history import restore_conflicts
from lora_organiser.indexer import scan_project
from lora_organiser.operations import restore_operation, trash_items
from lora_organiser.storage import AppRepository


def extract_images_by_numbers(source_folder, output_folder, numbers_str, on_progress=None):
    started = time.monotonic()
    if not os.path.isdir(source_folder):
        print(f"Error: Source folder not found at '{source_folder}'")
        return OperationResult(False, "extract_images", errors=("Source folder not found.",))

    if not output_folder:
        print("Error: No output folder specified.")
        return OperationResult(False, "extract_images", errors=("No output folder specified.",))

    try:
        numbers = [int(n.strip()) for n in numbers_str.split(",") if n.strip()]
    except ValueError:
        print("Error: Invalid input. Please enter comma-separated numbers (e.g., 1,5,12,23).")
        return OperationResult(False, "extract_images", errors=("Invalid number list.",))

    if not numbers:
        print("Error: No valid numbers provided.")
        return OperationResult(False, "extract_images", errors=("No valid numbers provided.",))

    print(f"Looking for images matching numbers: {numbers}")

    all_images = []
    for filename in sorted(os.listdir(source_folder)):
        name, ext = os.path.splitext(filename)
        if ext.lower() in IMAGE_EXTENSIONS:
            all_images.append((name, ext, filename))

    if not all_images:
        print("Error: No images found in source folder.")
        return OperationResult(False, "extract_images", errors=("No images found.",))

    number_to_image = {}
    for name, ext, filename in all_images:
        try:
            num = int(name)
            number_to_image[num] = (name, ext, filename)
        except ValueError:
            continue

    os.makedirs(output_folder, exist_ok=True)

    existing_numbers = []
    for filename in os.listdir(output_folder):
        name, ext = os.path.splitext(filename)
        if ext.lower() in IMAGE_EXTENSIONS:
            try:
                existing_numbers.append(int(name))
            except ValueError:
                continue
    start_number = max(existing_numbers, default=0) + 1

    if existing_numbers:
        print(f"Found {len(existing_numbers)} existing images. Starting from number {start_number}.")

    total = len(numbers)
    copied = 0
    not_found = []
    committed = []
    current_number = start_number
    for i, num in enumerate(numbers, start=1):
        if num in number_to_image:
            name, ext, original_filename = number_to_image[num]
            new_name = f"{current_number}{ext}"
            src = os.path.join(source_folder, original_filename)
            dst = os.path.join(output_folder, new_name)
            shutil.copy2(src, dst)
            print(f"Copied: {original_filename} -> {new_name}")
            copied += 1
            committed.append(dst)
            current_number += 1
        else:
            not_found.append(num)
            print(f"Warning: Image with number {num} not found.")
        if on_progress:
            on_progress(i, total)

    if not_found:
        print(f"\nWarning: {len(not_found)} image(s) not found: {not_found}")

    print(f"\nDone! Extracted {copied} image(s) to '{output_folder}'.")
    return OperationResult(
        True, "extract_images", tuple(committed),
        warnings=tuple(f"Image {number} was not found." for number in not_found),
        elapsed_seconds=time.monotonic() - started,
    )


def delete_images_by_numbers(source_folder, numbers_str, on_progress=None, *, caption_folder=None, repository=None):
    """Move complete numbered pairs to recoverable trash. Never guess duplicate numbers."""
    def error(message):
        print(f"Error: {message}")
        return OperationResult(False, "delete_images", errors=(message,))

    root = Path(source_folder).resolve()
    if not source_folder or not root.is_dir():
        return error("Source folder not found.")
    try:
        numbers = set(int(n.strip()) for n in numbers_str.split(",") if n.strip())
    except ValueError:
        return error("Invalid number list.")
    if not numbers:
        return error("No valid numbers provided.")
    repository = repository or AppRepository()
    matches = [p for p in repository.list_projects() if p.image_root and Path(p.image_root) == root]
    if caption_folder:
        matches = [p for p in matches if p.resolved_caption_root() == Path(caption_folder).resolve()]
    if len(matches) > 1:
        return error("Several workspaces use these folders. Move the pairs from the intended workspace.")
    project = matches[0] if matches else ProjectConfig.create(root.name or "CLI", str(root), caption_folder)
    captions = project.resolved_caption_root()
    if not captions or not captions.is_dir():
        return error("Choose an accessible caption folder before moving pairs.")
    if repository.list_drafts(project.id):
        return error("Review unsaved captions in this workspace first.")
    found = {}
    for item in scan_project(project, include_hashes=False):
        try:
            number = int(item.stem)
        except ValueError:
            continue
        if number not in numbers:
            continue
        if number in found or item.caption_ambiguous:
            return error(f"Ambiguous image or caption for number {number}. No files moved.")
        found[number] = item
    if not found:
        return error("No matching images found.")
    progress = (lambda current, total, *_: on_progress(current, total)) if on_progress else None
    result = trash_items(project, found.values(), repository, progress)
    missing = sorted(numbers - found.keys())
    if missing:
        result = replace(result, warnings=tuple(f"Image {n} was not found." for n in missing))
        print(f"Missing numbers: {missing}")
    if result.success:
        repository.clear_project_items(project.id)
        print(f"Moved {len(found)} images and matching captions to trash. Restore token: {result.undo_token}")
    else:
        print("Move failed: " + "; ".join(result.errors))
    return result


def restore_by_token(token, repository=None, confirm=None):
    repository = repository or AppRepository()
    entry = repository.history_entry(token)
    project = repository.get_project(entry["project_id"]) if entry else None
    conflicts = restore_conflicts(entry, project)
    if conflicts:
        print("Restore blocked: " + "; ".join(conflicts))
        return OperationResult(False, "restore", errors=tuple(conflicts))
    for original, current in entry.get("moves", []):
        print(f"{current} -> {original}")
    for edit in entry.get("edits", []):
        print(f"Undo caption edit: {edit['target']}")
    if confirm and not confirm():
        return OperationResult(False, "restore", cancelled=True)
    result = restore_operation(token, repository, project=project)
    if result.success:
        repository.clear_project_items(entry["project_id"])
        print(f"Restored {len(result.committed)} files.")
    else:
        print("Restore failed: " + "; ".join(result.errors))
    return result
