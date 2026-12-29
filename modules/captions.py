import os
import time

from .constants import IMAGE_EXTENSIONS
from lora_organiser.domain import OperationResult


def validate_image_dir(folder_path, folder_name="folder"):
    if not os.path.isdir(folder_path):
        print(f"Error: '{folder_name}' folder not found at {folder_path}")
        return False
    files = os.listdir(folder_path)
    images = [f for f in files if os.path.splitext(f)[1].lower() in IMAGE_EXTENSIONS]
    if not images:
        print(f"Error: No image files found in '{folder_name}' folder.")
        return False
    print(f"Validated: {len(images)} images found in '{folder_name}' folder.")
    return True


def create_captions(input_folder=None, output_folder=None, on_progress=None):
    from .constants import ASSET_DIR, CAPTIONS_DIR

    if input_folder is None:
        input_folder = ASSET_DIR
    if output_folder is None:
        output_folder = CAPTIONS_DIR

    if not validate_image_dir(input_folder, "input"):
        return OperationResult(False, "create_captions", errors=("Input folder validation failed.",))

    os.makedirs(output_folder, exist_ok=True)

    images = [f for f in os.listdir(input_folder) if os.path.splitext(f)[1].lower() in IMAGE_EXTENSIONS]
    total = len(images)

    started = time.monotonic()
    count = 0
    skipped = []
    committed = []
    for i, filename in enumerate(images, start=1):
        name, ext = os.path.splitext(filename)
        txt_path = os.path.join(output_folder, f"{name}.txt")
        try:
            with open(txt_path, "x", encoding="utf-8"):
                pass
            print(f"Created: {name}.txt")
            committed.append(txt_path)
            count += 1
        except FileExistsError:
            print(f"Skipped existing caption: {name}.txt")
            skipped.append(txt_path)
        if on_progress:
            on_progress(i, total)

    print(f"\nDone! Created {count} caption files and preserved {len(skipped)} existing files in '{os.path.basename(output_folder)}'.")
    return OperationResult(
        True, "create_captions", tuple(committed), tuple(skipped),
        elapsed_seconds=time.monotonic() - started,
    )
