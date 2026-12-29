import hashlib
from pathlib import Path

import pytest

import build_windows as builder
from lora_organiser import __version__


def test_tag_must_match_project_and_package():
    assert builder.release_version(f"v{__version__}") == __version__
    with pytest.raises(ValueError, match="release tag"):
        builder.release_version(f"v{__version__}-other")


def test_package_stages_matching_binaries_and_checksums(tmp_path, monkeypatch):
    monkeypatch.setattr(builder, "ROOT", tmp_path)
    stage = tmp_path / "build stage"
    stage.mkdir()
    exe = stage / "app.exe"
    exe.write_bytes(b"test application")
    icon = stage / "brand.ico"
    version = "3.2.1"

    def compile_installer(command, check):
        assert check
        assert f"/DAppVersion={version}" in command
        assert f"/DBrandIcon={icon}" in command
        payload = Path(next(arg.split("=", 1)[1] for arg in command if arg.startswith("/DPayload=")))
        assert payload.read_bytes() == b"test application"
        assert f"/O{payload.parent}" in command
        (payload.parent / "LoRA-Dataset-Organiser-Setup-3.2.1.exe").write_bytes(b"installer")

    monkeypatch.setattr(builder.subprocess, "run", compile_installer)
    output = builder.package_release(stage, exe, icon, version)
    assert output == tmp_path / "dist" / "windows" / version
    files = {
        "LoRA-Dataset-Organiser-Setup-3.2.1.exe": b"installer",
        "LoRA-Dataset-Organiser-Portable-3.2.1.exe": b"test application",
    }
    assert {path.name for path in output.iterdir()} == set(files) | {"SHA256SUMS.txt"}
    for name, data in files.items():
        assert (output / name).read_bytes() == data
    assert (output / "SHA256SUMS.txt").read_bytes() == b"".join(
        f"{hashlib.sha256(data).hexdigest()}  {name}\n".encode("ascii") for name, data in files.items()
    )


def test_failed_compile_preserves_previous_release(tmp_path, monkeypatch):
    monkeypatch.setattr(builder, "ROOT", tmp_path)
    output = tmp_path / "dist" / "windows" / "2.0.0"
    output.mkdir(parents=True)
    previous = output / "LoRA-Dataset-Organiser-Portable-2.0.0.exe"
    previous.write_bytes(b"previous")
    exe = tmp_path / "app.exe"
    exe.write_bytes(b"new")
    monkeypatch.setattr(builder, "ISCC", tmp_path / "missing-compiler.exe")
    with pytest.raises(FileNotFoundError):
        builder.package_release(tmp_path, exe, tmp_path / "icon.ico", "2.0.0")
    assert previous.read_bytes() == b"previous"
