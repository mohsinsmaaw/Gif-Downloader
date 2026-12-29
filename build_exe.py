"""Package Twitter GIF Downloader into a standalone Windows executable using PyInstaller."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main() -> None:
    # Ensure icon exists
    ico_path = ROOT / "assets" / "icon.ico"
    if not ico_path.exists():
        subprocess.check_call([sys.executable, str(ROOT / "make_icon.py")])

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        "--name",
        "TwitterAndInstagramDownloader",
        "--icon",
        str(ico_path),
        "--add-data",
        f"{ROOT / 'assets'};assets",
        "--collect-all",
        "customtkinter",
        "--collect-all",
        "imageio_ffmpeg",
        "--hidden-import",
        "PIL._tkinter_finder",
        "--hidden-import",
        "yt_dlp",
        str(ROOT / "app.py"),
    ]
    print("Running:", " ".join(cmd))
    subprocess.check_call(cmd, cwd=str(ROOT))
    exe = ROOT / "dist" / "TwitterAndInstagramDownloader.exe"
    print(f"\nBuild complete: {exe}")


if __name__ == "__main__":
    main()
