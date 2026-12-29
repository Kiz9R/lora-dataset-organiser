import os
import shutil
import time

from .constants import IMAGE_EXTENSIONS
from lora_organiser.domain import OperationResult, ProjectConfig
from lora_organiser.indexer import scan_project
from lora_organiser.operations import execute_rename, plan_sequential_rename
from lora_organiser.storage import AppRepository


def validate_dataset_dir(dataset_path):
    if not os.path.isdir(dataset_path):
        print(f"Error: 'dataset' folder not found at {dataset_path}")
        return False
    images = [f for f in os.listdir(dataset_path) if os.path.splitext(f)[1].lower() in IMAGE_EXTENSIONS]
    if not images:
        print("Error: No image files found in 'dataset' folder.")
        return False
    captions = [f for f in os.listdir(dataset_path) if f.lower().endswith(".txt")]
    if not captions:
        print("Error: No text files found in 'dataset' folder.")
        return False
    print(f"Validated: {len(images)} images and {len(captions)} text files found in 'dataset' folder.")
    return True


def rename_dataset(dataset_folder=None, on_progress=None):
    from .constants import DATASET_DIR

    if dataset_folder is None:
        dataset_folder = DATASET_DIR

    if not validate_dataset_dir(dataset_folder):
        return OperationResult(False, "sequential_rename", errors=("Dataset validation failed.",))

    project = ProjectConfig.create(os.path.basename(dataset_folder), dataset_folder, dataset_folder)
    items = scan_project(project, include_hashes=False)
    plan = plan_sequential_rename(project, items)
    if plan.conflicts:
        print("Error: Rename conflicts must be resolved before files can be changed.")
        for conflict in plan.conflicts:
            print(f"Conflict: {conflict}")
        return OperationResult(False, "sequential_rename", errors=("Rename conflicts detected.",), details={"conflicts": plan.conflicts})

    progress = None
    if on_progress:
        progress = lambda current, total, filename, stage: on_progress(current, total)
    result = execute_rename(plan, AppRepository(), progress=progress)
    if result.success:
        print(f"\nDone! Safely renamed {len(items)} file pairs in '{os.path.basename(dataset_folder)}'.")
        print(f"Undo journal: {result.undo_token}")
    else:
        print("Error: " + "; ".join(result.errors))
    return result


def split_dataset_to_folders(dataset_folder=None, images_folder=None, captions_folder=None, on_progress=None):
    from .constants import ASSET_DIR, CAPTIONS_DIR, DATASET_DIR

    if dataset_folder is None:
        dataset_folder = DATASET_DIR
    if images_folder is None:
        images_folder = ASSET_DIR
    if captions_folder is None:
        captions_folder = CAPTIONS_DIR

    if not validate_dataset_dir(dataset_folder):
        return OperationResult(False, "split_dataset", errors=("Dataset validation failed.",))

    os.makedirs(images_folder, exist_ok=True)
    os.makedirs(captions_folder, exist_ok=True)

    all_files = os.listdir(dataset_folder)
    total = len(all_files)

    img_count = 0
    txt_count = 0
    committed = []
    skipped = []
    started = time.monotonic()
    for i, filename in enumerate(all_files, start=1):
        src = os.path.join(dataset_folder, filename)
        if os.path.splitext(filename)[1].lower() in IMAGE_EXTENSIONS:
            target = os.path.join(images_folder, filename)
            if os.path.exists(target):
                print(f"Skipped existing image: {filename}")
                skipped.append(target)
            else:
                shutil.copy2(src, target)
                print(f"Copied image: {filename} -> {os.path.basename(images_folder)}/")
                img_count += 1
                committed.append(target)
        elif filename.lower().endswith(".txt"):
            target = os.path.join(captions_folder, filename)
            if os.path.exists(target):
                print(f"Skipped existing caption: {filename}")
                skipped.append(target)
            else:
                shutil.copy2(src, target)
                print(f"Copied text:  {filename} -> {os.path.basename(captions_folder)}/")
                txt_count += 1
                committed.append(target)
        if on_progress:
            on_progress(i, total)

    print(f"\nDone! Copied {img_count} images and {txt_count} text files.")
    return OperationResult(
        True, "split_dataset", tuple(committed), tuple(skipped),
        elapsed_seconds=time.monotonic() - started,
    )
