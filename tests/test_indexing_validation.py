from pathlib import Path

from PIL import Image

from lora_organiser.domain import ProjectConfig, ReadinessState
from lora_organiser.indexer import discover_layout, scan_project
from lora_organiser.validation import readiness_state, validate_dataset


def make_image(path: Path, color=(120, 60, 20), size=(96, 80)) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)


def test_discover_and_scan_combined_dataset(tmp_path, monkeypatch):
    monkeypatch.setenv("LORA_ORGANISER_DATA_DIR", str(tmp_path / "appdata"))
    root = tmp_path / "dataset"
    make_image(root / "one.png")
    make_image(root / "nested" / "two.jpg", color=(10, 30, 80))
    (root / "one.txt").write_text("portrait, studio light", encoding="utf-8")

    preflight = discover_layout(root)
    assert preflight["images"] == 1
    assert preflight["pairs"] == 1

    project = ProjectConfig.create("Example", str(root))
    items = scan_project(project)
    assert len(items) == 2
    assert items[0].sha256
    assert items[0].difference_hash
    assert Path(items[0].thumbnail_path).exists()
    assert sum(item.caption_exists for item in items) == 1

    issues = validate_dataset(project, items)
    assert readiness_state(issues) == ReadinessState.BLOCKED
    assert any(issue.code == "captions.missing" for issue in issues)


def test_exact_duplicates_are_reported(tmp_path, monkeypatch):
    monkeypatch.setenv("LORA_ORGANISER_DATA_DIR", str(tmp_path / "appdata"))
    root = tmp_path / "dataset"
    make_image(root / "one.png")
    (root / "two.png").write_bytes((root / "one.png").read_bytes())
    (root / "one.txt").write_text("one", encoding="utf-8")
    (root / "two.txt").write_text("two", encoding="utf-8")
    project = ProjectConfig.create("Duplicates", str(root))
    issues = validate_dataset(project, scan_project(project))
    assert any(issue.code == "duplicates.exact" for issue in issues)


def test_corrupt_image_is_a_blocker(tmp_path, monkeypatch):
    monkeypatch.setenv("LORA_ORGANISER_DATA_DIR", str(tmp_path / "appdata"))
    root = tmp_path / "dataset"
    root.mkdir()
    (root / "broken.png").write_bytes(b"not an image")
    (root / "broken.txt").write_text("broken", encoding="utf-8")
    project = ProjectConfig.create("Broken", str(root))
    items = scan_project(project)
    assert not items[0].image_readable
    assert any(issue.code == "images.unreadable" for issue in validate_dataset(project, items))
