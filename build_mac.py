"""Build Twitter & Instagram Downloader as a macOS .app bundle and .dmg installer."""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
APP_DISPLAY_NAME = "TwitterAndInstagramDownloader"
BUNDLE_ID = "com.local.twitterinstagramdownloader"
DIST_DIR = ROOT / "dist"
BUILD_DIR = ROOT / "build"
APP_BUNDLE = DIST_DIR / f"{APP_DISPLAY_NAME}.app"
DMG_PATH = DIST_DIR / f"{APP_DISPLAY_NAME}.dmg"


def build_icns() -> Path | None:
    """Create assets/icon.icns on macOS from icon.ico (256px) or icon.png."""
    icns_path = ROOT / "assets" / "icon.icns"
    if icns_path.exists():
        return icns_path

    if not shutil.which("sips") or not shutil.which("iconutil"):
        print("Note: sips/iconutil not found; building without custom .icns icon.")
        return None

    ico_path = ROOT / "assets" / "icon.ico"
    png_path = ROOT / "assets" / "icon.png"
    source_png: Path | None = None

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)

        # Prefer the largest frame inside icon.ico (256x256) if Pillow is available
        if ico_path.exists():
            try:
                from PIL import Image

                ico = Image.open(ico_path)
                if hasattr(ico, "n_frames") and ico.n_frames > 1:
                    best = None
                    for i in range(ico.n_frames):
                        ico.seek(i)
                        frame = ico.convert("RGBA")
                        if best is None or frame.width > best.width:
                            best = frame
                    if best is not None:
                        extracted = tmp_path / "base_icon.png"
                        best.save(extracted, format="PNG")
                        source_png = extracted
                else:
                    extracted = tmp_path / "base_icon.png"
                    ico.convert("RGBA").save(extracted, format="PNG")
                    source_png = extracted
            except Exception:
                source_png = None

        if source_png is None and png_path.exists():
            source_png = png_path

        if source_png is None:
            print("Note: no icon source found; building without custom .icns icon.")
            return None

        iconset = tmp_path / "icon.iconset"
        iconset.mkdir()

        sizes = [16, 32, 128, 256, 512]
        for sz in sizes:
            out_1x = iconset / f"icon_{sz}x{sz}.png"
            subprocess.check_call(
                ["sips", "-z", str(sz), str(sz), str(source_png), "--out", str(out_1x)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            out_2x = iconset / f"icon_{sz}x{sz}@2x.png"
            subprocess.check_call(
                ["sips", "-z", str(sz * 2), str(sz * 2), str(source_png), "--out", str(out_2x)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

        subprocess.check_call(
            ["iconutil", "-c", "icns", str(iconset), "-o", str(icns_path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    print(f"Created icon: {icns_path}")
    return icns_path


def build_app(icns_path: Path | None) -> None:
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        "--name",
        APP_DISPLAY_NAME,
        "--osx-bundle-identifier",
        BUNDLE_ID,
        "--add-data",
        f"{ROOT / 'assets'}:assets",
        "--collect-all",
        "customtkinter",
        "--collect-all",
        "imageio_ffmpeg",
        "--hidden-import",
        "PIL._tkinter_finder",
        "--hidden-import",
        "yt_dlp",
    ]
    if icns_path and icns_path.exists():
        cmd.extend(["--icon", str(icns_path)])
    cmd.append(str(ROOT / "app.py"))

    print("Running PyInstaller...")
    subprocess.check_call(cmd, cwd=str(ROOT))

    if not APP_BUNDLE.exists():
        raise RuntimeError(f"Expected app bundle was not created: {APP_BUNDLE}")

    # Ad-hoc sign so Apple Silicon Macs launch the bundle cleanly
    if shutil.which("codesign"):
        print("Ad-hoc signing app bundle...")
        subprocess.run(
            ["codesign", "--force", "--deep", "--sign", "-", str(APP_BUNDLE)],
            check=False,
        )


def build_dmg() -> None:
    if not shutil.which("hdiutil"):
        print("Warning: hdiutil not found; skipping .dmg creation.")
        return

    print("Creating .dmg installer...")
    if DMG_PATH.exists():
        DMG_PATH.unlink()

    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp) / "dmg_stage"
        stage.mkdir()

        # Preserve symlinks and macOS bundle metadata when copying .app
        subprocess.check_call(["cp", "-R", str(APP_BUNDLE), str(stage / APP_BUNDLE.name)])
        (stage / "Applications").symlink_to("/Applications")

        subprocess.check_call(
            [
                "hdiutil",
                "create",
                "-volname",
                APP_DISPLAY_NAME,
                "-srcfolder",
                str(stage),
                "-ov",
                "-format",
                "UDZO",
                str(DMG_PATH),
            ]
        )

    print(f"Created DMG: {DMG_PATH}")


def main() -> None:
    if sys.platform != "darwin":
        print(
            "ERROR: macOS .app and .dmg bundles must be built on macOS.\n"
            "Run this script on your MacBook (or use .github/workflows/build-macos.yml on GitHub Actions).",
            file=sys.stderr,
        )
        sys.exit(1)

    icns_path = None
    try:
        icns_path = build_icns()
    except Exception as exc:
        print(f"Note: could not generate .icns icon ({exc}); continuing without it.")

    build_app(icns_path)
    build_dmg()

    print("\nBuild complete!")
    print(f"  App: {APP_BUNDLE}")
    if DMG_PATH.exists():
        print(f"  DMG: {DMG_PATH}")


if __name__ == "__main__":
    main()
