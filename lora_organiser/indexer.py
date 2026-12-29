from __future__ import annotations

import hashlib
from collections import Counter, defaultdict
from pathlib import Path
from typing import Callable
from uuid import NAMESPACE_URL, uuid5

from PIL import Image, ImageOps

from .domain import DatasetItem, ProjectConfig
from .paths import cache_dir


IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp", ".webp"}
ProgressCallback = Callable[[int, int, str, str], None]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _difference_hash(image: Image.Image) -> str:
    gray = image.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
    pixels = list(gray.getdata())
    value = 0
    for row in range(8):
        for column in range(8):
            left = pixels[row * 9 + column]
            right = pixels[row * 9 + column + 1]
            value = (value << 1) | int(left > right)
    return f"{value:016x}"


def _thumbnail(image: Image.Image, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    preview = ImageOps.contain(image.convert("RGB"), (320, 240), Image.Resampling.LANCZOS)
    preview.save(destination, "JPEG", quality=82, optimize=True)


def discover_layout(root: str | Path) -> dict[str, object]:
    root_path = Path(root).resolve()
    if not root_path.is_dir():
        return {"valid": False, "error": "The selected folder does not exist."}
    direct_images = [p for p in root_path.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS]
    direct_captions = [p for p in root_path.iterdir() if p.is_file() and p.suffix.lower() == ".txt"]
    nested_images = [
        p for p in root_path.rglob("*")
        if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS and ".lora-organiser-trash" not in p.parts
    ]
    image_stems = {p.stem.casefold() for p in direct_images}
    caption_stems = {p.stem.casefold() for p in direct_captions}
    return {
        "valid": True,
        "root": str(root_path),
        "layout": "combined" if direct_images else "nested",
        "images": len(direct_images) if direct_images else len(nested_images),
        "captions": len(direct_captions),
        "pairs": len(image_stems & caption_stems),
        "missing_captions": len(image_stems - caption_stems),
        "orphan_captions": len(caption_stems - image_stems),
    }


def scan_project(
    project: ProjectConfig,
    progress: ProgressCallback | None = None,
    cancel_event=None,
    include_hashes: bool = True,
) -> list[DatasetItem]:
    if not project.image_root:
        raise ValueError("Image folder is not assigned to this workspace.")
    image_root = Path(project.image_root)
    caption_root = project.resolved_caption_root()
    if not image_root.is_dir():
        raise FileNotFoundError(f"Image folder is not accessible: {image_root}")

    images = sorted(
        p for p in image_root.rglob("*")
        if p.is_file()
        and p.suffix.lower() in IMAGE_EXTENSIONS
        and ".lora-organiser-trash" not in p.parts
    )
    def key_for(path: Path, root: Path) -> str:
        return path.relative_to(root).with_suffix("").as_posix().casefold()

    image_keys = Counter(key_for(path, image_root) for path in images)
    stems = Counter(path.stem.casefold() for path in images)
    exact = defaultdict(list)
    by_stem = defaultdict(list)
    if caption_root and caption_root.is_dir():
        for caption in caption_root.rglob("*"):
            if ".lora-organiser-trash" in caption.parts or caption.suffix.lower() != ".txt" or not caption.is_file():
                continue
            exact[key_for(caption, caption_root)].append(caption)
            by_stem[caption.stem.casefold()].append(caption)

    thumb_root = cache_dir() / project.id / "thumbnails"
    items: list[DatasetItem] = []
    total = len(images)
    for index, image_path in enumerate(images, 1):
        if cancel_event is not None and cancel_event.is_set():
            break
        relative = image_path.relative_to(image_root)
        key = key_for(image_path, image_root)
        stem = image_path.stem.casefold()
        candidates = exact.get(key) or by_stem.get(stem, [])
        ambiguous = bool(caption_root and (
            image_keys[key] > 1 or len(candidates) > 1
            or (candidates and key not in exact and stems[stem] > 1)
        ))
        caption_path = candidates[0] if candidates and not ambiguous else None
        caption_text = ""
        caption_digest = None
        if caption_path:
            raw = caption_path.read_bytes()
            caption_digest = hashlib.sha256(raw).hexdigest()
            caption_text = raw.decode("utf-8", errors="replace")
        stat = image_path.stat()
        width = height = None
        readable = True
        sha = dhash = thumbnail_path = None
        try:
            with Image.open(image_path) as image:
                image.load()
                width, height = image.size
                dhash = _difference_hash(image) if include_hashes else None
                thumb_name = hashlib.sha1(str(image_path).encode("utf-8")).hexdigest() + ".jpg"
                thumbnail = thumb_root / thumb_name
                if not thumbnail.exists() or thumbnail.stat().st_mtime_ns < stat.st_mtime_ns:
                    _thumbnail(image, thumbnail)
                thumbnail_path = str(thumbnail)
            sha = _sha256(image_path) if include_hashes else None
        except Exception:
            readable = False

        item_id = str(uuid5(NAMESPACE_URL, f"{project.id}:{relative.as_posix().casefold()}"))
        items.append(
            DatasetItem(
                id=item_id,
                project_id=project.id,
                image_path=str(image_path),
                image_relative_path=relative.as_posix(),
                caption_path=str(caption_path) if caption_path else None,
                caption_relative_path=(
                    caption_path.relative_to(caption_root).as_posix() if caption_path and caption_root else None
                ),
                stem=image_path.stem,
                extension=image_path.suffix.lower(),
                size_bytes=stat.st_size,
                modified_ns=stat.st_mtime_ns,
                width=width,
                height=height,
                image_readable=readable,
                caption_exists=caption_path is not None,
                caption_empty=not caption_text.strip(),
                caption_text=caption_text,
                caption_digest=caption_digest,
                caption_ambiguous=ambiguous,
                sha256=sha,
                difference_hash=dhash,
                thumbnail_path=thumbnail_path,
            )
        )
        if progress:
            stage = "Reading metadata" if not include_hashes else "Analyzing images"
            progress(index, total, image_path.name, stage)
    return items
