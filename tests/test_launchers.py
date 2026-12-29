import importlib.machinery
import os
import subprocess
import sys
import types
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]


def load_bootstrap():
    module = types.ModuleType("launch_gui_bootstrap")
    loader = importlib.machinery.SourceFileLoader("launch_gui_bootstrap", str(ROOT / "launch_gui.pyw"))
    loader.exec_module(module)
    return module


def test_bootstrap_writes_startup_diagnostics(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    bootstrap = load_bootstrap()
    log = bootstrap.report_startup_error("synthetic startup failure", show_dialog=False)
    assert log == tmp_path / "LoRADatasetOrganiser" / "startup-error.log"
    assert log.read_text(encoding="utf-8") == "synthetic startup failure"


def test_batch_launcher_runs_gui_with_console_diagnostics():
    batch = (ROOT / "launch.bat").read_text(encoding="utf-8")
    assert 'cd /d "%~dp0"' in batch
    assert "python -m gui" in batch
    assert "py -3 -m gui" in batch
    assert "pythonw -m gui" not in batch


def test_installer_check_requires_isolated_data(monkeypatch):
    from lora_organiser.ui.app import run_gui

    monkeypatch.setattr(sys, "argv", ["app", "--installer-smoke-test"])
    monkeypatch.delenv("LORA_ORGANISER_DATA_DIR", raising=False)
    with pytest.raises(ValueError, match="isolated"):
        run_gui()


def test_installer_check_acknowledges_close_and_exits(tmp_path):
    request = tmp_path / "close.request"
    request.touch()
    subprocess.run(
        [sys.executable, "-B", "-m", "lora_organiser", "--installer-smoke-test"],
        cwd=ROOT,
        env={**os.environ, "LORA_ORGANISER_DATA_DIR": str(tmp_path), "QT_QPA_PLATFORM": "offscreen"},
        timeout=30,
        check=True,
    )
    assert (tmp_path / "projects.db").is_file()
    assert not request.exists()
    assert (tmp_path / "close.accepted").is_file()
