"""Compatibility entry point for the PySide6 application.

The previous CustomTkinter implementation remains in :mod:`gui.app` during the
migration, but normal launches use the new workspace.
"""

from lora_organiser.ui.app import run_gui

__all__ = ["run_gui"]
