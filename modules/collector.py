import os
import shutil
import time

from .constants import IMAGE_EXTENSIONS
from lora_organiser.domain import OperationResult


def collect_images_from_folder(source, destination, on_progress=None):
    started = time.monotonic()
    if not os.path.isdir(source):
        print(f"Error: Source folder not found at '{source}'")
        return OperationResult(False, "collect_images", errors=("Source folder not found.",))

    if not destination:
        print("Error: No destination folder specified.")
        return OperationResult(False, "collect_images", errors=("No destination folder specified.",))

    print(f"\nScanning '{source}' for images (including nested folders)...")

    found_images = []
    for root, dirs, files in os.walk(source):
        for filename in files:
            if os.path.splitext(filename)[1].lower() in IMAGE_EXTENSIONS:
                full_path = os.path.join(root, filename)
                found_images.append(full_path)

    if not found_images:
        print("No images found in the source folder or its subfolders.")
        return OperationResult(False, "collect_images", errors=("No images found.",))

    print(f"Found {len(found_images)} image(s).")

    os.makedirs(destination, exist_ok=True)

    existing_numbers = []
    for filename in os.listdir(destination):
        stem, ext = os.path.splitext(filename)
        if ext.lower() in IMAGE_EXTENSIONS:
            try:
                existing_numbers.append(int(stem))
            except ValueError:
                continue
    next_number = max(existing_numbers, default=0) + 1
    total = len(found_images)
    copied = 0
    committed = []
    for i, src_path in enumerate(found_images, start=1):
        ext = os.path.splitext(src_path)[1].lower()
        new_name = f"{next_number}{ext}"
        dst_path = os.path.join(destination, new_name)
        while os.path.exists(dst_path):
            next_number += 1
            new_name = f"{next_number}{ext}"
            dst_path = os.path.join(destination, new_name)
        shutil.copy2(src_path, dst_path)
        print(f"Copied: {os.path.basename(src_path)} -> {new_name}")
        copied += 1
        committed.append(dst_path)
        next_number += 1
        if on_progress:
            on_progress(i, total)

    print(f"\nDone! Copied {copied} image(s) to '{destination}'.")
    return OperationResult(
        True, "collect_images", tuple(committed),
        elapsed_seconds=time.monotonic() - started,
    )
