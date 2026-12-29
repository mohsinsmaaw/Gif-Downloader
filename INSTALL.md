# Installation Guide

This guide covers all three ways to run **X / Twitter & Instagram Media Downloader** on Windows.

---

## System Requirements

- **OS:** Windows 10 or Windows 11 (64-bit)
- **Internet connection:** Required to fetch media from X / Twitter and Instagram
- **Disk space:**
  - Standalone `.exe`: ~75 MB (no extra software needed)
  - From source: ~270 MB including Python packages (`customtkinter`, `imageio-ffmpeg`, etc.)

---

## Option 1: Standalone `.exe` (Easiest — Recommended)

1. Go to the [**Latest Release**](https://github.com/Rahul678678/x-instagram-media-downloader/releases/latest).
2. Download **`TwitterAndInstagramDownloader.exe`**.
3. Save it anywhere convenient (e.g., `Desktop` or a `Tools` folder) and double-click to launch.
4. *(First run only)* If Windows SmartScreen displays *"Windows protected your PC"*, click **More info → Run anyway**. This happens because the executable is open-source and not commercially code-signed.
5. Wait ~5 seconds while the single-file bundle unpacks and the app window opens.

> **Uninstall:** Delete `TwitterAndInstagramDownloader.exe` (and optionally `%APPDATA%\TwitterGifDownloader` to remove saved preferences).

---

## Option 2: Run from Source (Python)

1. Install **Python 3.10+** from [python.org](https://www.python.org/downloads/windows/) (check **"Add Python to PATH"** during setup).
2. Clone or download this repository:
   ```powershell
   git clone https://github.com/Rahul678678/x-instagram-media-downloader.git
   cd x-instagram-media-downloader
   ```
3. *(Optional)* Create and activate a virtual environment:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```
4. Install dependencies:
   ```powershell
   pip install -r requirements.txt
   ```
5. Launch the app:
   ```powershell
   python app.py
   ```

> `imageio-ffmpeg` bundles a static `ffmpeg.exe` automatically, so you do **not** need to install FFmpeg separately.

---

## Option 3: Build the Standalone `.exe` Yourself

After completing steps 1–4 of Option 2:

```powershell
python build_exe.py
```

This runs PyInstaller with the app icon, `customtkinter` theme files, `imageio_ffmpeg`'s bundled `ffmpeg.exe`, and `yt-dlp` included, producing:

```text
dist\TwitterAndInstagramDownloader.exe
```

If you want to regenerate the app icon before building:

```powershell
python make_icon.py
```

---

## Updating `yt-dlp`

If X / Twitter or Instagram changes its site structure and downloads stop working, updating `yt-dlp` usually fixes it:

```powershell
pip install --upgrade yt-dlp
```

If you use the standalone `.exe`, rebuild it afterward with `python build_exe.py`.

---

## Troubleshooting

| Issue | Solution |
|---|---|
| **"Windows protected your PC" popup** | Click **More info → Run anyway**, or build the `.exe` locally from source. |
| **Antivirus flags the `.exe`** | Common false positive with PyInstaller `--onefile` bundles. Add an exclusion or run `python app.py` directly from source. |
| **"Instagram requires login for this post"** | The post is private, age-restricted, or temporarily rate-limited by Instagram. Public Reels/Posts generally work without login. |
| **"Instagram Stories require login"** | Stories are not supported without authentication; use a public Reel or Post URL instead. |
| **"No GIF or video was found"** | The post only contains text or static images. |
| **First launch of `.exe` takes ~5 seconds** | Normal for PyInstaller `--onefile` executables, which unpack bundled libraries and FFmpeg into a temporary folder on launch. |
| **GIF file size is large** | Switch **GIF Quality** to `Medium (480px)` or `Compact (320px)`, or save videos as **MP4** (or use **Auto** mode). |
| **Permission error when rebuilding `.exe`** | Close any running `TwitterAndInstagramDownloader.exe` window before running `python build_exe.py`. |
