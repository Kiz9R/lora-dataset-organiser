from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path

from .domain import DatasetItem, ProjectConfig, ReadinessState, Severity, ValidationIssue


def hamming_distance(left: str, right: str) -> int:
    return (int(left, 16) ^ int(right, 16)).bit_count()


def validate_dataset(project: ProjectConfig, items: list[DatasetItem]) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    if not project.image_root:
        issues.append(ValidationIssue(
            "workspace.images-unassigned", Severity.BLOCKER, "Images folder not assigned",
            "This workspace does not know where its training images are stored.",
            "Edit the workspace and choose an images folder.",
        ))
    elif not Path(project.image_root).is_dir():
        issues.append(ValidationIssue(
            "workspace.images-unavailable", Severity.BLOCKER, "Images folder unavailable",
            "The configured images folder cannot currently be accessed.",
            "Reconnect the folder or edit the workspace to choose its new location.",
        ))
    caption_root = project.resolved_caption_root()
    if project.profile.require_captions and caption_root is None:
        issues.append(ValidationIssue(
            "workspace.captions-unassigned", Severity.BLOCKER, "Captions not configured",
            "The workspace has no location for reading or saving captions.",
            "Edit the workspace and choose captions beside images or a separate folder.",
        ))
    elif caption_root is not None and not caption_root.is_dir():
        issues.append(ValidationIssue(
            "workspace.captions-unavailable", Severity.BLOCKER, "Caption folder unavailable",
            "The configured caption folder cannot currently be accessed.",
            "Reconnect the folder or update the caption location.",
        ))
    unreadable = tuple(item.id for item in items if not item.image_readable)
    ambiguous = tuple(item.id for item in items if item.caption_ambiguous)
    if ambiguous:
        issues.append(ValidationIssue(
            "captions.ambiguous", Severity.BLOCKER, f"{len(ambiguous)} ambiguous caption match(es)",
            "The filename could refer to multiple images or captions. These pairs are protected from edits.",
            "Use unique image stems in each folder and mirror the image subfolders in the caption folder, then rescan.",
            ambiguous,
        ))
    missing = tuple(item.id for item in items if not item.caption_exists and not item.caption_ambiguous)
    empty = tuple(item.id for item in items if item.caption_exists and item.caption_empty)

    if project.image_root and Path(project.image_root).is_dir() and not items:
        issues.append(ValidationIssue(
            "dataset.empty", Severity.BLOCKER, "No images found",
            "The selected image folder does not contain supported images.",
            "Choose another folder or add PNG, JPG, JPEG, BMP, or WebP images.",
        ))
    if unreadable:
        issues.append(ValidationIssue(
            "images.unreadable", Severity.BLOCKER, f"{len(unreadable)} unreadable image(s)",
            "These files could not be decoded and cannot be prepared reliably.",
            "Replace or remove the affected files.", unreadable,
        ))
    if project.profile.require_captions and caption_root is not None and missing:
        issues.append(ValidationIssue(
            "captions.missing", Severity.BLOCKER, f"{len(missing)} missing caption(s)",
            "These images do not have matching text files.",
            "Create missing caption files, then describe each image.", missing,
        ))
    if project.profile.require_captions and caption_root is not None and empty:
        issues.append(ValidationIssue(
            "captions.empty", Severity.BLOCKER, f"{len(empty)} empty caption(s)",
            "Caption files exist but contain no training description.",
            "Open the caption workspace and add meaningful captions.", empty,
        ))

    exact_groups: dict[str, list[str]] = defaultdict(list)
    for item in items:
        if item.sha256:
            exact_groups[item.sha256].append(item.id)
    exact = [tuple(ids) for ids in exact_groups.values() if len(ids) > 1]
    for group in exact:
        issues.append(ValidationIssue(
            "duplicates.exact", Severity.WARNING, f"Exact duplicate group ({len(group)} images)",
            "Identical images can unintentionally over-weight the same example.",
            "Compare the files and keep only intentional duplicates.", group,
        ))

    # A BK-tree finds every hash within the configured Hamming radius without
    # an O(n²) comparison pass or prefix-bucket false negatives.
    tree: dict | None = None

    def insert(node: dict, item: DatasetItem) -> None:
        distance = hamming_distance(node["items"][0].difference_hash, item.difference_hash)
        if distance == 0:
            node["items"].append(item)
            return
        child = node["children"].get(distance)
        if child is None:
            node["children"][distance] = {"items": [item], "children": {}}
        else:
            insert(child, item)

    def search(node: dict, item: DatasetItem, radius: int, matches: list[DatasetItem]) -> None:
        distance = hamming_distance(node["items"][0].difference_hash, item.difference_hash)
        if distance <= radius:
            matches.extend(node["items"])
        for edge, child in node["children"].items():
            if distance - radius <= edge <= distance + radius:
                search(child, item, radius, matches)

    exact_ids = {item_id for group in exact for item_id in group}
    seen: set[tuple[str, str]] = set()
    for item in (candidate for candidate in items if candidate.difference_hash):
        if tree is None:
            tree = {"items": [item], "children": {}}
            continue
        matches: list[DatasetItem] = []
        search(tree, item, project.profile.near_duplicate_distance, matches)
        for match in matches:
            pair = tuple(sorted((match.id, item.id)))
            if pair in seen or (match.id in exact_ids and match.sha256 == item.sha256):
                continue
            seen.add(pair)
            issues.append(ValidationIssue(
                "duplicates.near", Severity.WARNING, "Possible near-duplicate pair",
                "These images look structurally similar and may repeat the same example.",
                "Compare them side by side before deciding whether to remove one.", pair,
            ))
        insert(tree, item)

    referenced = {Path(item.caption_path).resolve() for item in items if item.caption_path}
    orphans = tuple(
        str(path) for path in caption_root.rglob("*")
        if path.suffix.lower() == ".txt" and path.is_file()
        and ".lora-organiser-trash" not in path.parts and path.resolve() not in referenced
    ) if caption_root and caption_root.is_dir() else ()
    if orphans:
        issues.append(ValidationIssue(
            "captions.orphan", Severity.WARNING, f"{len(orphans)} caption file(s) without images",
            "These text files do not match an indexed image and will not contribute to training.",
            "Review or remove the orphan captions before export.", paths=orphans,
        ))

    small = tuple(
        item.id for item in items
        if item.width and item.height
        and (item.width < project.profile.target_width or item.height < project.profile.target_height)
    )
    if small:
        issues.append(ValidationIssue(
            "images.below-target", Severity.WARNING, f"{len(small)} image(s) below the target size",
            f"At least one dimension is below the {project.profile.target_width}×{project.profile.target_height} profile.",
            "Review the originals before enlarging; upscaling does not restore missing detail.", small,
        ))

    stems = Counter(item.stem.casefold() for item in items)
    duplicate_names = tuple(item.id for item in items if stems[item.stem.casefold()] > 1)
    if duplicate_names:
        issues.append(ValidationIssue(
            "names.duplicate-stems", Severity.WARNING, "Repeated filenames in different folders",
            "Flattening or sequential export could create ambiguous source names.",
            "Use the export preview to confirm the generated mapping.", duplicate_names,
        ))
    return issues


def readiness_state(issues: list[ValidationIssue]) -> ReadinessState:
    if any(issue.severity == Severity.BLOCKER for issue in issues):
        return ReadinessState.BLOCKED
    if any(issue.severity == Severity.WARNING and issue.code.startswith("duplicates") for issue in issues):
        return ReadinessState.NEEDS_REVIEW
    if any(issue.severity == Severity.WARNING for issue in issues):
        return ReadinessState.READY_WITH_WARNINGS
    return ReadinessState.READY


def caption_term_counts(items: list[DatasetItem], limit: int = 12) -> list[tuple[str, int]]:
    terms: Counter[str] = Counter()
    for item in items:
        text = item.caption_text.replace(",", " ").replace(";", " ")
        terms.update(word.casefold().strip(".()[]{}") for word in text.split() if len(word) > 2)
    return terms.most_common(limit)
