"""Build the standalone Windows app with python build_windows.py."""

import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parent
NAME = "LoRA Dataset Organiser"
ICONS = ROOT / "lora_organiser" / "ui" / "icons"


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
    if sys.platform != "win32":
        raise SystemExit("Run this build on Windows.")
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
        try:
            (stage / "dist" / output.name).replace(output)
        except PermissionError as error:
            raise SystemExit(f"Close {NAME} before replacing {output}.\n{error}") from error
    print(f"Built {output}")


if __name__ == "__main__":
    main()
