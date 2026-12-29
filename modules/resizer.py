import os
import time
from pathlib import Path
from uuid import uuid4

from lora_organiser.operations import transform_image, _move_new

from .constants import IMAGE_EXTENSIONS
from lora_organiser.domain import OperationResult


def resize_images(source_folder, output_folder, width=1024, height=1024, on_progress=None, *, mode="stretch"):
    started = time.monotonic()
    if not os.path.isdir(source_folder):
        print(f"Error: Source folder not found at '{source_folder}'")
        return OperationResult(False, "resize_images", errors=("Source folder not found.",))

    if not output_folder:
        print("Error: No output folder specified.")
        return OperationResult(False, "resize_images", errors=("No output folder specified.",))

    if mode not in {"fit", "crop", "pad", "stretch"} or min(width, height) <= 0:
        print("Choose fit, crop, pad or stretch and positive dimensions.")
        return OperationResult(False, "resize_images", errors=("Invalid transform or size.",))
    images = []
    for filename in sorted(os.listdir(source_folder)):
        name, ext = os.path.splitext(filename)
        if ext.lower() in IMAGE_EXTENSIONS:
            images.append((name, ext, filename))

    if not images:
        print("Error: No images found in source folder.")
        return OperationResult(False, "resize_images", errors=("No images found.",))

    print(f"Found {len(images)} image(s) to resize.")

    os.makedirs(output_folder, exist_ok=True)

    total = len(images)
    resized = 0
    errors = []
    committed = []
    skipped = []
    for i, (name, ext, filename) in enumerate(images, start=1):
        src = os.path.join(source_folder, filename)
        dst = os.path.join(output_folder, filename)
        if os.path.exists(dst):
            print(f"Skipped existing output: {filename}")
            skipped.append(dst)
            if on_progress:
                on_progress(i, total)
            continue
        temporary = Path(output_folder) / f".resize-{uuid4().hex}{ext}"
        try:
            transform_image(Path(src), temporary, width, height, mode)
            _move_new(temporary, Path(dst))
            print(f"Resized: {filename} ({mode})")
            resized += 1
            committed.append(dst)
        except Exception as e:
            print(f"Error resizing {filename}: {str(e)}")
            errors.append(filename)
        finally:
            temporary.unlink(missing_ok=True)
        if on_progress:
            on_progress(i, total)

    if errors:
        print(f"\nWarning: {len(errors)} image(s) failed to resize: {errors}")

    print(f"\nDone! Resized {resized} image(s) using {mode} at {width}x{height} in '{output_folder}'.")
    return OperationResult(
        not errors, "resize_images", tuple(committed), tuple(skipped),
        warnings=tuple(f"Failed to resize {filename}." for filename in errors),
        errors=tuple(errors), elapsed_seconds=time.monotonic() - started,
    )
