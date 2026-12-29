"""Windows GUI bootstrap with visible startup diagnostics."""

from __future__ import annotations

import ctypes
import os
import traceback
from pathlib import Path


def startup_log_path() -> Path:
    base = os.environ.get("LOCALAPPDATA")
    root = Path(base) / "LoRADatasetOrganiser" if base else Path.home() / ".lora-dataset-organiser"
    root.mkdir(parents=True, exist_ok=True)
    return root / "startup-error.log"


def report_startup_error(error_text: str, show_dialog: bool = True) -> Path:
    log_path = startup_log_path()
    log_path.write_text(error_text, encoding="utf-8")
    message = (
        "LoRA Dataset Organiser could not start.\n\n"
        f"Diagnostic details were saved to:\n{log_path}"
    )
    if show_dialog:
        try:
            ctypes.windll.user32.MessageBoxW(None, message, "LoRA Dataset Organiser", 0x10)
        except Exception:
            pass
    return log_path


def main() -> int:
    try:
        from lora_organiser.ui.app import run_gui

        return run_gui()
    except Exception:
        report_startup_error(traceback.format_exc())
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
