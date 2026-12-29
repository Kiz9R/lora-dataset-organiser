from __future__ import annotations

import os
from pathlib import Path


APP_NAME = "LoRADatasetOrganiser"


def app_data_dir() -> Path:
    override = os.environ.get("LORA_ORGANISER_DATA_DIR")
    if override:
        path = Path(override)
    elif os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        path = Path(os.environ["LOCALAPPDATA"]) / APP_NAME
    else:
        path = Path.home() / ".local" / "share" / APP_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def cache_dir() -> Path:
    path = app_data_dir() / "cache"
    path.mkdir(parents=True, exist_ok=True)
    return path


def logs_dir() -> Path:
    path = app_data_dir() / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path
