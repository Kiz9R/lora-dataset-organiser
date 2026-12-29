"""Backward-compatible import path for the PySide6 application."""

from lora_organiser.ui.app import MainWindow, run_gui

LoRAApp = MainWindow

__all__ = ["LoRAApp", "MainWindow", "run_gui"]
