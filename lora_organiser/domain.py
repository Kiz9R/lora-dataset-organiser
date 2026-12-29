from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any
from uuid import uuid4


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Severity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    BLOCKER = "blocker"


class ReadinessState(str, Enum):
    BLOCKED = "Blocked"
    NEEDS_REVIEW = "Needs review"
    READY_WITH_WARNINGS = "Ready with warnings"
    READY = "Ready"


class CaptionLocationMode(str, Enum):
    UNASSIGNED = "unassigned"
    ALONGSIDE_IMAGES = "alongside_images"
    SEPARATE = "separate"


class TaskStatus(str, Enum):
    QUEUED = "queued"
    PREPARING = "preparing"
    RUNNING = "running"
    WAITING_INPUT = "waiting for input"
    CANCELLING = "cancelling"
    COMPLETED = "completed"
    COMPLETED_WARNINGS = "completed with warnings"
    FAILED = "failed"
    CANCELLED = "cancelled"


class StageStatus(str, Enum):
    QUEUED = "queued"
    ACTIVE = "active"
    COMPLETED = "completed"
    SKIPPED = "skipped"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass(frozen=True)
class PreparationProfile:
    name: str = "General 1024"
    target_width: int = 1024
    target_height: int = 1024
    require_captions: bool = True
    near_duplicate_distance: int = 5


@dataclass(frozen=True)
class ProjectConfig:
    id: str
    name: str
    image_root: str | None = None
    caption_mode: CaptionLocationMode = CaptionLocationMode.UNASSIGNED
    caption_root: str | None = None
    default_output_root: str | None = None
    profile: PreparationProfile = field(default_factory=PreparationProfile)
    created_at: str = field(default_factory=utc_now)
    updated_at: str = field(default_factory=utc_now)
    last_opened_at: str = field(default_factory=utc_now)

    @classmethod
    def create(
        cls,
        name: str,
        image_root: str | None = None,
        caption_root: str | None = None,
        default_output_root: str | None = None,
        caption_mode: CaptionLocationMode | None = None,
    ) -> "ProjectConfig":
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Workspace name is required.")
        image_path = str(Path(image_root).resolve()) if image_root else None
        if caption_mode is None:
            if caption_root:
                resolved_caption = str(Path(caption_root).resolve())
                caption_mode = (
                    CaptionLocationMode.ALONGSIDE_IMAGES
                    if image_path and resolved_caption.casefold() == image_path.casefold()
                    else CaptionLocationMode.SEPARATE
                )
            elif image_path:
                caption_mode = CaptionLocationMode.ALONGSIDE_IMAGES
            else:
                caption_mode = CaptionLocationMode.UNASSIGNED
        else:
            caption_mode = CaptionLocationMode(caption_mode)
        if caption_mode == CaptionLocationMode.ALONGSIDE_IMAGES:
            if not image_path:
                raise ValueError("An image folder is required when captions are stored beside images.")
            caption_path = None
        elif caption_mode == CaptionLocationMode.SEPARATE:
            if not caption_root:
                raise ValueError("A separate caption folder is required.")
            caption_path = str(Path(caption_root).resolve())
        else:
            caption_path = None
        return cls(
            id=str(uuid4()),
            name=clean_name,
            image_root=image_path,
            caption_mode=caption_mode,
            caption_root=caption_path,
            default_output_root=str(Path(default_output_root).resolve()) if default_output_root else None,
        )

    def resolved_caption_root(self) -> Path | None:
        if self.caption_mode == CaptionLocationMode.ALONGSIDE_IMAGES:
            return Path(self.image_root) if self.image_root else None
        if self.caption_mode == CaptionLocationMode.SEPARATE and self.caption_root:
            return Path(self.caption_root)
        return None


@dataclass(frozen=True)
class DatasetItem:
    id: str
    project_id: str
    image_path: str
    image_relative_path: str
    caption_path: str | None
    caption_relative_path: str | None
    stem: str
    extension: str
    size_bytes: int
    modified_ns: int
    width: int | None = None
    height: int | None = None
    image_readable: bool = True
    caption_exists: bool = False
    caption_empty: bool = True
    caption_text: str = ""
    sha256: str | None = None
    difference_hash: str | None = None
    thumbnail_path: str | None = None
    flagged: bool = False
    caption_ambiguous: bool = False
    caption_digest: str | None = None

    @property
    def aspect_ratio(self) -> float | None:
        if not self.width or not self.height:
            return None
        return self.width / self.height


@dataclass(frozen=True)
class ValidationIssue:
    code: str
    severity: Severity
    title: str
    explanation: str
    recommendation: str
    affected_item_ids: tuple[str, ...] = ()
    resolved: bool = False
    paths: tuple[str, ...] = ()


@dataclass(frozen=True)
class OperationPlan:
    id: str
    operation_type: str
    project_id: str
    writes: tuple[tuple[str, str], ...] = ()
    moves: tuple[tuple[str, str], ...] = ()
    deletes: tuple[str, ...] = ()
    conflicts: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    estimated_items: int = 0
    created_at: str = field(default_factory=utc_now)
    source_items: tuple[DatasetItem, ...] = ()
    caption_root: str | None = None


@dataclass(frozen=True)
class OperationResult:
    success: bool
    operation: str
    committed: tuple[str, ...] = ()
    skipped: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()
    elapsed_seconds: float = 0.0
    undo_token: str | None = None
    output_path: str | None = None
    details: dict[str, Any] = field(default_factory=dict)
    cancelled: bool = False


@dataclass
class TaskStage:
    name: str
    status: StageStatus = StageStatus.QUEUED
    current: int = 0
    total: int = 0


@dataclass
class TaskSnapshot:
    id: str
    project_id: str | None
    operation_type: str
    title: str
    status: TaskStatus = TaskStatus.QUEUED
    stages: list[TaskStage] = field(default_factory=list)
    current: int = 0
    total: int = 0
    current_file: str = ""
    elapsed_seconds: float = 0.0
    warning_count: int = 0
    error_count: int = 0
    cancellable: bool = True
    result_summary: str = ""
    diagnostic_log_path: str | None = None
    created_at: str = field(default_factory=utc_now)
    updated_at: str = field(default_factory=utc_now)
    output_path: str | None = None
    changed_count: int = 0
    skipped_count: int = 0
    failed_count: int = 0
    retry: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["status"] = self.status.value
        for stage in data["stages"]:
            if isinstance(stage["status"], Enum):
                stage["status"] = stage["status"].value
        return data
