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


def test_vbs_launchers_use_one_quoted_diagnostic_bootstrap():
    canonical = (ROOT / "launch.vbs").read_text(encoding="utf-8")
    shortcut = (ROOT / "Lora Dataset Organiser.vbs").read_text(encoding="utf-8")
    batch = (ROOT / "launch.bat").read_text(encoding="utf-8")
    assert "where.exe pythonw.exe" in canonical
    assert 'Quote(bootstrap)' in canonical
    assert "launch_gui.pyw" in canonical
    assert "launch.vbs" in shortcut
    assert "python -m gui" in batch
    assert "pythonw -m gui" not in batch
