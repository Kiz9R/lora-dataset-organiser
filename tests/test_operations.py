from pathlib import Path

from PIL import Image

from lora_organiser.domain import ProjectConfig
from lora_organiser.indexer import scan_project
from lora_organiser.operations import (
    create_missing_captions,
    execute_rename,
    export_dataset,
    plan_sequential_rename,
    restore_operation,
    save_caption,
    trash_items,
)
from lora_organiser.storage import AppRepository
from modules.captions import create_captions as legacy_create_captions
from modules.collector import collect_images_from_folder
from modules.resizer import resize_images as legacy_resize_images


def make_dataset(root: Path, names=("cat", "dog")) -> None:
    root.mkdir(parents=True, exist_ok=True)
    for index, name in enumerate(names):
        Image.new("RGB", (80 + index, 72), (30 * index, 60, 120)).save(root / f"{name}.png")


def test_missing_caption_creation_never_overwrites(tmp_path, monkeypatch):
    monkeypatch.setenv("LORA_ORGANISER_DATA_DIR", str(tmp_path / "appdata"))
    root = tmp_path / "dataset"
    make_dataset(root)
    (root / "cat.txt").write_text("keep me", encoding="utf-8")
    project = ProjectConfig.create("Safe captions", str(root))
    items = scan_project(project, include_hashes=False)
    result = create_missing_captions(project, items)
    assert result.success
    assert (root / "cat.txt").read_text(encoding="utf-8") == "keep me"
    assert (root / "dog.txt").exists()


def test_atomic_caption_save(tmp_path, monkeypatch):
    monkeypatch.setenv("LORA_ORGANISER_DATA_DIR", str(tmp_path / "appdata"))
    root = tmp_path / "dataset"
    make_dataset(root, ("cat",))
    project = ProjectConfig.create("Caption", str(root))
    item = scan_project(project, include_hashes=False)[0]
    result = save_caption(item, project, "cat, green eyes")
    assert result.success
    assert (root / "cat.txt").read_text(encoding="utf-8") == "cat, green eyes"


def test_trash_and_restore_pair(tmp_path, monkeypatch):
    monkeypatch.setenv("LORA_ORGANISER_DATA_DIR", str(tmp_path / "appdata"))
    root = tmp_path / "dataset"
    make_dataset(root, ("cat",))
    (root / "cat.txt").write_text("cat", encoding="utf-8")
    project = ProjectConfig.create("Trash", str(root))
    item = scan_project(project, include_hashes=False)[0]
    repository = AppRepository(tmp_path / "state.db")
    trashed = trash_items(project, [item], repository)
    assert trashed.success and trashed.undo_token
    assert not (root / "cat.png").exists()
    restored = restore_operation(trashed.undo_token, repository)
    assert restored.success
    assert (root / "cat.png").exists() and (root / "cat.txt").exists()


def test_sequential_rename_is_pair_safe(tmp_path, monkeypatch):
    monkeypatch.setenv("LORA_ORGANISER_DATA_DIR", str(tmp_path / "appdata"))
    root = tmp_path / "dataset"
    make_dataset(root)
    (root / "cat.txt").write_text("cat", encoding="utf-8")
    (root / "dog.txt").write_text("dog", encoding="utf-8")
    project = ProjectConfig.create("Rename", str(root))
    repository = AppRepository(tmp_path / "state.db")
    plan = plan_sequential_rename(project, scan_project(project, include_hashes=False))
    assert not plan.conflicts
    result = execute_rename(plan, repository)
    assert result.success
    assert (root / "01.png").exists() and (root / "01.txt").exists()
    assert (root / "02.png").exists() and (root / "02.txt").exists()


def test_export_is_versioned_and_manifested(tmp_path, monkeypatch):
    monkeypatch.setenv("LORA_ORGANISER_DATA_DIR", str(tmp_path / "appdata"))
    root = tmp_path / "dataset"
    make_dataset(root)
    for name in ("cat", "dog"):
        (root / f"{name}.txt").write_text(name, encoding="utf-8")
    project = ProjectConfig.create("Export", str(root))
    items = scan_project(project, include_hashes=False)
    destination = tmp_path / "output"
    first = export_dataset(project, items, destination, naming="sequential", transform_mode="pad")
    second = export_dataset(project, items, destination, naming="sequential")
    assert first.success and second.success
    assert Path(first.output_path, "export-manifest.json").exists()
    assert Path(second.output_path).name == "output-v2"
    assert Image.open(Path(first.output_path, "01.png")).size == (1024, 1024)


def test_cancelled_export_does_not_commit(tmp_path, monkeypatch):
    import threading
    monkeypatch.setenv("LORA_ORGANISER_DATA_DIR", str(tmp_path / "appdata"))
    root = tmp_path / "dataset"
    make_dataset(root, ("one",))
    (root / "one.txt").write_text("one", encoding="utf-8")
    project = ProjectConfig.create("Cancel", str(root))
    cancel = threading.Event(); cancel.set()
    destination = tmp_path / "cancelled-output"
    result = export_dataset(project, scan_project(project, include_hashes=False), destination, cancel_event=cancel)
    assert not result.success
    assert not destination.exists()


def test_cli_compatibility_services_return_structured_results(tmp_path):
    source = tmp_path / "source"
    make_dataset(source, ("one", "two"))
    captions = tmp_path / "captions"
    caption_result = legacy_create_captions(str(source), str(captions))
    assert caption_result.success and len(caption_result.committed) == 2

    nested = tmp_path / "nested"
    make_dataset(nested / "a", ("first",))
    make_dataset(nested / "b", ("second",))
    collected = tmp_path / "collected"
    first_collect = collect_images_from_folder(str(nested), str(collected))
    second_collect = collect_images_from_folder(str(nested), str(collected))
    assert first_collect.success and second_collect.success
    assert {path.name for path in collected.iterdir()} == {"1.png", "2.png", "3.png", "4.png"}

    resized = tmp_path / "resized"
    resize_result = legacy_resize_images(str(source), str(resized), 128, 128)
    assert resize_result.success
    assert Image.open(resized / "one.png").size == (128, 128)
