"""Build the standalone Windows app with python build_windows.py."""

import argparse
import hashlib
import re
import subprocess
import sys
import sysconfig
from pathlib import Path
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parent
NAME = "LoRA Dataset Organiser"
ICONS = ROOT / "lora_organiser" / "ui" / "icons"
ISCC = ROOT / "build" / "inno" / "ISCC.exe"
SLUG = NAME.replace(" ", "-")


def release_version(tag: str | None = None) -> str:
    if sys.version_info >= (3, 11):
        import tomllib
    else:
        import tomli as tomllib
    from lora_organiser import __version__

    with (ROOT / "pyproject.toml").open("rb") as project:
        version = tomllib.load(project)["project"]["version"]
    if not re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", version):
        raise ValueError("Windows releases require a numeric major.minor.patch version.")
    if version != __version__ or (tag is not None and tag != f"v{version}"):
        raise ValueError(f"Expected package version {version} and release tag v{version}.")
    return version


def write_checksums(directory: Path, assets: list[Path]) -> Path:
    lines = []
    for asset in assets:
        digest = hashlib.sha256()
        with asset.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        lines.append(f"{digest.hexdigest()}  {asset.name}\n")
    manifest = directory / "SHA256SUMS.txt"
    manifest.write_text("".join(lines), encoding="ascii", newline="\n")
    return manifest


def package_release(stage: Path, executable: Path, icon: Path, version: str) -> Path:
    assets = stage / "assets"
    assets.mkdir()
    portable = assets / f"{SLUG}-Portable-{version}.exe"
    executable.replace(portable)
    subprocess.run([
        str(ISCC), "/Qp", f"/DAppVersion={version}", f"/DPayload={portable}",
        f"/DBrandIcon={icon}", f"/O{assets}", str(ROOT / "windows" / "installer.iss"),
    ], check=True)
    setup = assets / f"{SLUG}-Setup-{version}.exe"
    checksums = write_checksums(assets, [setup, portable])
    output = ROOT / "dist" / "windows" / version
    output.mkdir(parents=True, exist_ok=True)
    for source in (setup, portable, checksums):
        source.replace(output / source.name)
    return output


def write_icon(destination: Path) -> None:
    from PIL import Image
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer

    logo = QSvgRenderer(str(ICONS / "brand.svg"))
    if not logo.isValid():
        raise ValueError("Cannot load the application logo")
    image = QImage(256, 256, QImage.Format.Format_RGBA8888)
    image.fill(0)
    with QPainter(image) as painter:
        logo.render(painter)
    Image.frombytes("RGBA", (256, 256), bytes(image.constBits())).save(destination)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", action="store_true", help="Build installer, portable EXE and SHA-256 manifest.")
    parser.add_argument("--tag", help="Require a matching vX.Y.Z release tag.")
    args = parser.parse_args()
    if sys.platform != "win32":
        raise SystemExit("Run this build on Windows.")
    if args.tag and not args.release:
        parser.error("--tag requires --release")
    if args.release:
        version = release_version(args.tag)
        if sysconfig.get_platform() != "win-amd64":
            raise SystemExit("Build Windows releases with x64 Python.")
        if not ISCC.is_file():
            raise SystemExit("Run .\\windows\\get-inno.ps1 before building a release.")
    output = ROOT / f"{NAME}.exe"
    # Stage beside the project so a failed build leaves the last working EXE intact.
    with TemporaryDirectory(prefix="win-build-", dir=ROOT) as temp:
        stage = Path(temp)
        icon = stage / "brand.ico"
        write_icon(icon)
        subprocess.run([
            sys.executable, "-m", "PyInstaller", "--onefile", "--windowed", "--noupx",
            "--name", NAME, "--icon", str(icon), "--specpath", str(stage),
            "--workpath", str(stage / "work"), "--distpath", str(stage / "dist"),
            "--add-data", f"{ICONS};lora_organiser/ui/icons",
            "--hidden-import", "PySide6.QtSvg",
            "--exclude-module", "numpy", "--exclude-module", "tkinter",
            str(ROOT / "launch_gui.pyw"),
        ], cwd=ROOT, check=True)
        executable = stage / "dist" / output.name
        if args.release:
            print(f"Release files: {package_release(stage, executable, icon, version)}")
            return
        try:
            executable.replace(output)
        except PermissionError as error:
            raise SystemExit(f"Close {NAME} before replacing {output}.\n{error}") from error
    print(f"Built {output}")


if __name__ == "__main__":
    main()
