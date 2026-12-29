<p align="center">
  <img src="assets/icon.png" alt="Twitter & Instagram Downloader icon" width="96" height="96" />
</p>

<h1 align="center">X / Twitter &amp; Instagram Media Downloader</h1>

<p align="center">
  A sleek, standalone Windows desktop app to download GIFs and videos (with audio) from <strong>X / Twitter</strong> and <strong>Instagram</strong> links.
</p>

<p align="center">
  <a href="https://github.com/Rahul678678/x-instagram-media-downloader/releases/latest">
    <img src="https://img.shields.io/badge/Download-Windows%20.exe%20(v1.0.0)-1D9BF0?style=for-the-badge&logo=windows" alt="Download Windows EXE" />
  </a>
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/License-MIT-22C55E?style=for-the-badge" alt="MIT License" />
</p>

---

## Download (No Python Required)

Grab the ready-to-run standalone Windows executable from the [**Releases page**](https://github.com/Rahul678678/x-instagram-media-downloader/releases/latest):

- **`TwitterAndInstagramDownloader.exe`** (~74.5 MB) — bundles Python, the modern GUI (`customtkinter`), `yt-dlp`, Pillow, and FFmpeg. Nothing else to install!

> **Note:** Because the `.exe` is unsigned, Windows Defender SmartScreen may show *"Windows protected your PC"* on first launch. Click **More info → Run anyway** (or build it yourself from source using the instructions below).

---

## Features

- **One-step download** — Paste any supported X / Twitter or Instagram URL (or click **Paste**) and hit **Enter** or **Download**.
- **Smart `Auto` mode** — Automatically saves Twitter GIFs as infinitely looping `.gif` files and Twitter / Instagram videos as `.mp4` (with audio).
- **Flexible format choices** — Switch between **Auto**, **GIF**, **MP4**, and **Both**.
- **Video quality presets** — **Best**, **1080p**, **720p**, **480p**, or **360p**:
  - Prefers progressive MP4 (with audio) when available.
  - Automatically downloads and losslessly merges separate **1080p DASH video + M4A audio** streams for Instagram (`-c copy -movflags +faststart`).
  - Automatically remuxes **HLS (`.m3u8`)** video streams via bundled FFmpeg when needed.
- **High-quality looping GIF conversion** — Uses FFmpeg two-stage `palettegen` (`stats_mode=diff`) + `paletteuse` (Bayer dithering) with infinite looping (`-loop 0`). Presets:
  - `Original (15 fps)`
  - `High (24 fps)`
  - `Medium (480px)`
  - `Compact (320px)`
- **Multi-fallback extraction**:
  - **X / Twitter:** `fxtwitter` → `vxtwitter` → Twitter public syndication API → `yt-dlp` (plus direct `video.twimg.com` MP4 links).
  - **Instagram:** `yt-dlp` (Reels, Posts, TV, carousel video slides, DASH video+audio pairing) → public embed fallback (`instagram.com/p/<code>/embed/captioned/`).
- **Live in-app preview** — Plays animated GIF previews directly inside the app and shows first-frame thumbnails for MP4 videos, along with platform, resolution, duration, and caption metadata.
- **Recent downloads & quick actions** — Color-coded `GIF` / `MP4` badges with one-click **Open File**, **Show in Folder** (highlights the file in File Explorer), and **Copy Path**.
- **Modern Dark / Light UI** — Built with `customtkinter`, remembers your theme, output folder, format, and quality presets in `%APPDATA%\TwitterGifDownloader\settings.json`.
- **Safe cancellation & file naming** — Cancel in-progress downloads or FFmpeg conversions cleanly; filenames never silently overwrite existing files (`_2`, `_3`, ...).

---

## Supported Links

| Platform | Example URLs |
|---|---|
| **X / Twitter** | `https://x.com/user/status/1234567890` |
| | `https://twitter.com/user/status/1234567890` |
| | `https://mobile.twitter.com/i/web/status/1234567890` |
| | `https://fxtwitter.com/...` / `https://vxtwitter.com/...` / `https://fixupx.com/...` |
| | Direct `https://video.twimg.com/tweet_video/*.mp4` |
| **Instagram** | `https://www.instagram.com/reel/<code>/` (and `/reels/<code>/`) |
| | `https://www.instagram.com/p/<code>/` (including carousel posts — downloads all video slides) |
| | `https://www.instagram.com/tv/<code>/` |
| | `https://instagram.com/<user>/reel/<code>/` |
| | `https://instagr.am/p/<code>/` / `ddinstagram.com` / `vxinstagram.com` / `kkinstagram.com` |

> **Limitations:** Private accounts, age-restricted/login-gated posts, and Instagram Stories require authentication and are not supported.

---

## Installation & Usage

See [**INSTALL.md**](INSTALL.md) for detailed step-by-step instructions covering:
1. Running the standalone `.exe`
2. Running from Python source
3. Rebuilding the `.exe` with PyInstaller
4. Troubleshooting common issues

### Quick start from source

```powershell
git clone https://github.com/Rahul678678/x-instagram-media-downloader.git
cd x-instagram-media-downloader
pip install -r requirements.txt
python app.py
```

### Rebuild the standalone `.exe`

```powershell
python build_exe.py
```

The compiled executable will be placed at `dist\TwitterAndInstagramDownloader.exe`.

---

## Project Structure

```text
x-instagram-media-downloader/
├── app.py                                 # Modern Windows GUI (customtkinter)
├── core.py                                # URL parsing, extractors, downloading, FFmpeg mux & GIF conversion
├── build_exe.py                           # PyInstaller one-file Windows build script
├── make_icon.py                           # Generates assets/icon.ico and assets/icon.png
├── TwitterAndInstagramDownloader.spec     # PyInstaller spec file
├── requirements.txt                       # Python dependencies
├── assets/
│   ├── icon.ico                           # Multi-size Windows app icon
│   └── icon.png                           # PNG icon used in GUI header and README
├── INSTALL.md                             # Detailed install, build, and troubleshooting guide
├── LICENSE                                # MIT License
├── .gitignore
└── README.md
```

---

## Architecture Overview

```mermaid
flowchart LR
    A["Paste URL (X / Twitter or Instagram)"] --> B["detect_platform()"]
    B -->|Twitter / X| C["fxtwitter → vxtwitter → syndication → yt-dlp"]
    B -->|Instagram| D["yt-dlp (with DASH audio) → public embed"]
    C --> E["MediaItem + VideoVariant list"]
    D --> E
    E --> F["select_variant(max_height)"]
    F --> G{"Download"}
    G -->|Progressive MP4| H["Streaming requests download"]
    G -->|HLS .m3u8| I["FFmpeg remux (-c copy)"]
    G -->|Separate video + audio| J["Download both + FFmpeg mux"]
    H --> K{"Output Format"}
    I --> K
    J --> K
    K -->|MP4 / Both| L["Save .mp4"]
    K -->|GIF / Both| M["FFmpeg palettegen + paletteuse → looping .gif"]
```

---

## Settings Location

User preferences (theme, output folder, format mode, GIF quality, and video quality) are persisted automatically at:

```text
%APPDATA%\TwitterGifDownloader\settings.json
```

---

## Contributing & License

Licensed under the [MIT License](LICENSE).

> **Disclaimer:** This tool is intended for downloading publicly available media for personal, lawful use. Please respect creators' rights and the terms of service of X / Twitter and Instagram.
