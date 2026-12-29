import importlib.machinery
import types
from pathlib import Path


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
