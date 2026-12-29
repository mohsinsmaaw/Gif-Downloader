"""Modern Windows desktop GUI for downloading X / Twitter & Instagram GIFs and videos."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import customtkinter as ctk
from PIL import Image, ImageSequence
from tkinter import filedialog

from core import (
    QUALITY_PRESETS,
    VIDEO_QUALITY_PRESETS,
    DownloadCancelledError,
    MediaItem,
    TwitterDownloaderError,
    build_filename_stem,
    convert_mp4_to_gif,
    detect_platform,
    download_variant_mp4,
    extract_mp4_frame_png,
    fetch_media,
    make_unique_path,
)

APP_NAME = "Twitter & Instagram Downloader"
UI_FONT = (
    "Helvetica Neue"
    if sys.platform == "darwin"
    else "Segoe UI"
    if os.name == "nt"
    else "TkDefaultFont"
)


def _default_settings_dir() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "TwitterGifDownloader"
    return Path(os.environ.get("APPDATA") or Path.home()) / "TwitterGifDownloader"


SETTINGS_DIR = _default_settings_dir()
SETTINGS_FILE = SETTINGS_DIR / "settings.json"

PREVIEW_MAX_W = 420
PREVIEW_MAX_H = 220
MAX_PREVIEW_FRAMES = 180
MAX_HISTORY = 5

# Accent palette inspired by classic Twitter blue
ACCENT = "#1D9BF0"
ACCENT_HOVER = "#1A8CD8"
SUCCESS = "#22C55E"
ERROR = "#EF4444"
WARNING = "#F59E0B"


def resource_path(relative: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / relative


def default_downloads_dir() -> Path:
    dl = Path.home() / "Downloads"
    return dl if dl.exists() else Path.home()


def load_settings() -> dict:
    defaults = {
        "output_dir": str(default_downloads_dir()),
        "format": "Auto",
        "quality": "Original (15 fps)",
        "video_quality": "Best",
        "appearance": "Dark",
    }
    try:
        if SETTINGS_FILE.exists():
            data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                defaults.update({k: v for k, v in data.items() if k in defaults and v})
    except Exception:
        pass
    if defaults["quality"] not in QUALITY_PRESETS:
        defaults["quality"] = "Original (15 fps)"
    if defaults["video_quality"] not in VIDEO_QUALITY_PRESETS:
        defaults["video_quality"] = "Best"
    if defaults["format"] not in ("Auto", "GIF", "MP4", "Both"):
        defaults["format"] = "Auto"
    if defaults["appearance"] not in ("Dark", "Light"):
        defaults["appearance"] = "Dark"
    return defaults


def save_settings(settings: dict) -> None:
    try:
        SETTINGS_DIR.mkdir(parents=True, exist_ok=True)
        SETTINGS_FILE.write_text(json.dumps(settings, indent=2), encoding="utf-8")
    except Exception:
        pass


def format_duration(seconds: float | None) -> str:
    if not seconds or seconds <= 0:
        return ""
    total = int(round(seconds))
    mins, secs = divmod(total, 60)
    hrs, mins = divmod(mins, 60)
    if hrs > 0:
        return f"{hrs}:{mins:02d}:{secs:02d}"
    return f"{mins}:{secs:02d}"


def format_size(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes / (1024 * 1024):.2f} MB"


def open_file(path: Path) -> None:
    if not path.exists():
        return
    if os.name == "nt":
        os.startfile(str(path))
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])


def reveal_in_folder(path: Path) -> None:
    if os.name == "nt":
        if path.exists():
            subprocess.Popen(["explorer", "/select,", str(path)])
        elif path.parent.exists():
            os.startfile(str(path.parent))
    elif sys.platform == "darwin":
        if path.exists():
            subprocess.Popen(["open", "-R", str(path)])
        else:
            folder = path.parent if path.parent.exists() else Path.home()
            subprocess.Popen(["open", str(folder)])
    else:
        folder = path.parent if path.parent.exists() else Path.home()
        subprocess.Popen(["xdg-open", str(folder)])


def open_folder(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        os.startfile(str(path))
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])


class TwitterGifDownloaderApp(ctk.CTk):
    def __init__(self) -> None:
        super().__init__()
        self.settings = load_settings()

        ctk.set_appearance_mode(self.settings["appearance"])
        ctk.set_default_color_theme("blue")

        self.title(APP_NAME)
        self.geometry("640x760")
        self.minsize(560, 660)

        self._set_window_icon()

        # Worker & animation state
        self._cancel_event: threading.Event | None = None
        self._worker_thread: threading.Thread | None = None
        self._anim_after_id: str | None = None
        self._anim_frames: list[tuple[ctk.CTkImage, int]] = []
        self._anim_idx = 0
        self._last_saved_path: Path | None = None
        self._history: list[tuple[Path, str]] = []  # (path, label)
        self._closing = False

        self.protocol("WM_DELETE_WINDOW", self._on_close)

        self._build_ui()
        self._refresh_quality_state()

    def _set_window_icon(self) -> None:
        if os.name == "nt":
            ico = resource_path("assets/icon.ico")
            if ico.exists():
                try:
                    self.iconbitmap(default=str(ico))
                except Exception:
                    pass
        else:
            png = resource_path("assets/icon.png")
            if png.exists():
                try:
                    from PIL import ImageTk

                    self._app_icon_photo = ImageTk.PhotoImage(Image.open(png))
                    self.iconphoto(True, self._app_icon_photo)
                except Exception:
                    pass

    def _build_ui(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(4, weight=1)

        # ---- Header ----
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, padx=22, pady=(18, 10), sticky="ew")
        header.grid_columnconfigure(1, weight=1)

        png_icon = resource_path("assets/icon.png")
        if png_icon.exists():
            try:
                icon_img = Image.open(png_icon)
                self._header_icon = ctk.CTkImage(light_image=icon_img, dark_image=icon_img, size=(42, 42))
                ctk.CTkLabel(header, text="", image=self._header_icon).grid(
                    row=0, column=0, rowspan=2, padx=(0, 12), sticky="w"
                )
            except Exception:
                pass

        ctk.CTkLabel(
            header,
            text="Twitter & Instagram Downloader",
            font=ctk.CTkFont(family=UI_FONT, size=20, weight="bold"),
        ).grid(row=0, column=1, sticky="w")
        ctk.CTkLabel(
            header,
            text="Paste an X / Twitter or Instagram link to save GIFs or videos",
            font=ctk.CTkFont(family=UI_FONT, size=12),
            text_color=("gray40", "gray65"),
        ).grid(row=1, column=1, sticky="w")

        self.theme_switch = ctk.CTkSwitch(
            header,
            text="Dark",
            width=46,
            command=self._toggle_theme,
            font=ctk.CTkFont(family=UI_FONT, size=12),
        )
        if self.settings["appearance"] == "Dark":
            self.theme_switch.select()
        else:
            self.theme_switch.deselect()
            self.theme_switch.configure(text="Light")
        self.theme_switch.grid(row=0, column=2, rowspan=2, sticky="e")

        # ---- URL Input Card ----
        input_card = ctk.CTkFrame(self, corner_radius=14)
        input_card.grid(row=1, column=0, padx=22, pady=(4, 10), sticky="ew")
        input_card.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            input_card,
            text="Post / Reel / Tweet URL",
            font=ctk.CTkFont(family=UI_FONT, size=12, weight="bold"),
        ).grid(row=0, column=0, columnspan=4, padx=16, pady=(12, 6), sticky="w")

        self.url_var = ctk.StringVar()
        self.url_entry = ctk.CTkEntry(
            input_card,
            textvariable=self.url_var,
            placeholder_text="https://x.com/... or https://instagram.com/reel/...",
            height=40,
            corner_radius=10,
            font=ctk.CTkFont(family=UI_FONT, size=13),
        )
        self.url_entry.grid(row=1, column=0, padx=(16, 8), pady=(0, 14), sticky="ew")
        self.url_entry.bind("<Return>", lambda _e: self._start_download())

        self.paste_btn = ctk.CTkButton(
            input_card,
            text="Paste",
            width=72,
            height=40,
            corner_radius=10,
            fg_color=("gray82", "gray25"),
            hover_color=("gray72", "gray32"),
            text_color=("gray10", "gray95"),
            font=ctk.CTkFont(family=UI_FONT, size=13),
            command=self._paste_from_clipboard,
        )
        self.paste_btn.grid(row=1, column=1, padx=(0, 6), pady=(0, 14))

        self.clear_btn = ctk.CTkButton(
            input_card,
            text="Clear",
            width=60,
            height=40,
            corner_radius=10,
            fg_color=("gray82", "gray25"),
            hover_color=("gray72", "gray32"),
            text_color=("gray10", "gray95"),
            font=ctk.CTkFont(family=UI_FONT, size=13),
            command=self._clear_url,
        )
        self.clear_btn.grid(row=1, column=2, padx=(0, 8), pady=(0, 14))

        self.download_btn = ctk.CTkButton(
            input_card,
            text="Download",
            width=110,
            height=40,
            corner_radius=10,
            fg_color=ACCENT,
            hover_color=ACCENT_HOVER,
            font=ctk.CTkFont(family=UI_FONT, size=13, weight="bold"),
            command=self._start_download,
        )
        self.download_btn.grid(row=1, column=3, padx=(0, 16), pady=(0, 14))

        # ---- Options Card ----
        opts_card = ctk.CTkFrame(self, corner_radius=14)
        opts_card.grid(row=2, column=0, padx=22, pady=(0, 10), sticky="ew")
        opts_card.grid_columnconfigure(1, weight=1)

        row_top = ctk.CTkFrame(opts_card, fg_color="transparent")
        row_top.grid(row=0, column=0, columnspan=3, padx=16, pady=(12, 6), sticky="ew")
        row_top.grid_columnconfigure(2, weight=1)

        ctk.CTkLabel(
            row_top,
            text="Format",
            font=ctk.CTkFont(family=UI_FONT, size=12, weight="bold"),
        ).grid(row=0, column=0, padx=(0, 8), sticky="w")

        self.format_var = ctk.StringVar(value=self.settings["format"])
        self.format_seg = ctk.CTkSegmentedButton(
            row_top,
            values=["Auto", "GIF", "MP4", "Both"],
            variable=self.format_var,
            selected_color=ACCENT,
            selected_hover_color=ACCENT_HOVER,
            command=self._on_format_change,
            height=30,
        )
        self.format_seg.grid(row=0, column=1, padx=(0, 12), sticky="w")

        self.format_hint_label = ctk.CTkLabel(
            row_top,
            text="Auto saves GIFs as .gif and videos as .mp4",
            font=ctk.CTkFont(family=UI_FONT, size=11),
            text_color=("gray45", "gray60"),
            anchor="e",
        )
        self.format_hint_label.grid(row=0, column=2, sticky="e")

        row_qual = ctk.CTkFrame(opts_card, fg_color="transparent")
        row_qual.grid(row=1, column=0, columnspan=3, padx=16, pady=(0, 10), sticky="ew")
        row_qual.grid_columnconfigure(1, weight=1)
        row_qual.grid_columnconfigure(3, weight=1)

        ctk.CTkLabel(
            row_qual,
            text="GIF Quality",
            font=ctk.CTkFont(family=UI_FONT, size=12, weight="bold"),
        ).grid(row=0, column=0, padx=(0, 8), sticky="w")

        self.quality_var = ctk.StringVar(value=self.settings["quality"])
        self.quality_menu = ctk.CTkOptionMenu(
            row_qual,
            values=list(QUALITY_PRESETS.keys()),
            variable=self.quality_var,
            command=self._on_quality_change,
            height=30,
            width=160,
            fg_color=("gray82", "gray25"),
            button_color=("gray72", "gray32"),
            button_hover_color=("gray62", "gray40"),
            text_color=("gray10", "gray95"),
        )
        self.quality_menu.grid(row=0, column=1, padx=(0, 18), sticky="ew")

        ctk.CTkLabel(
            row_qual,
            text="Video Quality",
            font=ctk.CTkFont(family=UI_FONT, size=12, weight="bold"),
        ).grid(row=0, column=2, padx=(0, 8), sticky="w")

        self.video_quality_var = ctk.StringVar(value=self.settings["video_quality"])
        self.video_quality_menu = ctk.CTkOptionMenu(
            row_qual,
            values=list(VIDEO_QUALITY_PRESETS.keys()),
            variable=self.video_quality_var,
            command=self._on_video_quality_change,
            height=30,
            width=130,
            fg_color=("gray82", "gray25"),
            button_color=("gray72", "gray32"),
            button_hover_color=("gray62", "gray40"),
            text_color=("gray10", "gray95"),
        )
        self.video_quality_menu.grid(row=0, column=3, sticky="ew")

        ctk.CTkLabel(
            opts_card,
            text="Save to",
            font=ctk.CTkFont(family=UI_FONT, size=12, weight="bold"),
        ).grid(row=2, column=0, padx=(16, 8), pady=(0, 12), sticky="w")

        self.folder_var = ctk.StringVar(value=self.settings["output_dir"])
        self.folder_entry = ctk.CTkEntry(
            opts_card,
            textvariable=self.folder_var,
            state="readonly",
            height=32,
            corner_radius=8,
            font=ctk.CTkFont(family=UI_FONT, size=12),
        )
        self.folder_entry.grid(row=2, column=1, padx=(0, 8), pady=(0, 12), sticky="ew")

        folder_btns = ctk.CTkFrame(opts_card, fg_color="transparent")
        folder_btns.grid(row=2, column=2, padx=(0, 16), pady=(0, 12), sticky="e")

        ctk.CTkButton(
            folder_btns,
            text="Browse...",
            width=82,
            height=32,
            corner_radius=8,
            fg_color=("gray82", "gray25"),
            hover_color=("gray72", "gray32"),
            text_color=("gray10", "gray95"),
            font=ctk.CTkFont(family=UI_FONT, size=12),
            command=self._browse_folder,
        ).pack(side="left", padx=(0, 6))

        ctk.CTkButton(
            folder_btns,
            text="Open",
            width=60,
            height=32,
            corner_radius=8,
            fg_color=("gray82", "gray25"),
            hover_color=("gray72", "gray32"),
            text_color=("gray10", "gray95"),
            font=ctk.CTkFont(family=UI_FONT, size=12),
            command=lambda: open_folder(Path(self.folder_var.get())),
        ).pack(side="left")

        # ---- Status & Progress ----
        status_frame = ctk.CTkFrame(self, fg_color="transparent")
        status_frame.grid(row=3, column=0, padx=24, pady=(0, 8), sticky="ew")
        status_frame.grid_columnconfigure(0, weight=1)

        self.status_label = ctk.CTkLabel(
            status_frame,
            text="Ready — paste a link and click Download.",
            font=ctk.CTkFont(family=UI_FONT, size=12),
            text_color=("gray40", "gray70"),
            anchor="w",
        )
        self.status_label.grid(row=0, column=0, sticky="ew")

        self.cancel_btn = ctk.CTkButton(
            status_frame,
            text="Cancel",
            width=72,
            height=26,
            corner_radius=8,
            fg_color=("gray75", "gray28"),
            hover_color=ERROR,
            text_color=("gray10", "gray95"),
            font=ctk.CTkFont(family=UI_FONT, size=11),
            command=self._cancel_download,
        )
        # Hidden until a download starts

        self.progress = ctk.CTkProgressBar(
            status_frame,
            height=8,
            corner_radius=4,
            progress_color=ACCENT,
        )
        self.progress.set(0)
        self.progress.grid(row=1, column=0, columnspan=2, pady=(6, 0), sticky="ew")

        # ---- Preview Card ----
        preview_card = ctk.CTkFrame(self, corner_radius=14)
        preview_card.grid(row=4, column=0, padx=22, pady=(2, 10), sticky="nsew")
        preview_card.grid_columnconfigure(0, weight=1)
        preview_card.grid_rowconfigure(1, weight=1)

        self.preview_meta = ctk.CTkLabel(
            preview_card,
            text="Preview",
            font=ctk.CTkFont(family=UI_FONT, size=12, weight="bold"),
            text_color=("gray35", "gray70"),
            anchor="w",
        )
        self.preview_meta.grid(row=0, column=0, padx=16, pady=(10, 4), sticky="ew")

        self.preview_box = ctk.CTkLabel(
            preview_card,
            text="Your downloaded GIF or video thumbnail will appear here",
            font=ctk.CTkFont(family=UI_FONT, size=12),
            text_color=("gray50", "gray55"),
            corner_radius=10,
            fg_color=("gray90", "gray17"),
        )
        self.preview_box.grid(row=1, column=0, padx=16, pady=(4, 10), sticky="nsew")

        action_bar = ctk.CTkFrame(preview_card, fg_color="transparent")
        action_bar.grid(row=2, column=0, padx=16, pady=(0, 12), sticky="ew")

        self.open_file_btn = ctk.CTkButton(
            action_bar,
            text="Open File",
            width=96,
            height=30,
            corner_radius=8,
            state="disabled",
            fg_color=ACCENT,
            hover_color=ACCENT_HOVER,
            font=ctk.CTkFont(family=UI_FONT, size=12, weight="bold"),
            command=self._open_last_file,
        )
        self.open_file_btn.pack(side="left", padx=(0, 8))

        self.reveal_btn = ctk.CTkButton(
            action_bar,
            text="Show in Folder",
            width=116,
            height=30,
            corner_radius=8,
            state="disabled",
            fg_color=("gray82", "gray25"),
            hover_color=("gray72", "gray32"),
            text_color=("gray10", "gray95"),
            font=ctk.CTkFont(family=UI_FONT, size=12),
            command=self._reveal_last_file,
        )
        self.reveal_btn.pack(side="left", padx=(0, 8))

        self.copy_path_btn = ctk.CTkButton(
            action_bar,
            text="Copy Path",
            width=92,
            height=30,
            corner_radius=8,
            state="disabled",
            fg_color=("gray82", "gray25"),
            hover_color=("gray72", "gray32"),
            text_color=("gray10", "gray95"),
            font=ctk.CTkFont(family=UI_FONT, size=12),
            command=self._copy_last_path,
        )
        self.copy_path_btn.pack(side="left")

        self.saved_info_label = ctk.CTkLabel(
            action_bar,
            text="",
            font=ctk.CTkFont(family=UI_FONT, size=11),
            text_color=("gray40", "gray65"),
            anchor="e",
        )
        self.saved_info_label.pack(side="right", fill="x", expand=True, padx=(10, 0))

        # ---- Recent Downloads ----
        history_card = ctk.CTkFrame(self, corner_radius=14)
        history_card.grid(row=5, column=0, padx=22, pady=(0, 16), sticky="ew")
        history_card.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            history_card,
            text="Recent Downloads",
            font=ctk.CTkFont(family=UI_FONT, size=12, weight="bold"),
        ).grid(row=0, column=0, padx=16, pady=(10, 4), sticky="w")

        self.history_container = ctk.CTkFrame(history_card, fg_color="transparent")
        self.history_container.grid(row=1, column=0, padx=12, pady=(0, 10), sticky="ew")
        self.history_container.grid_columnconfigure(0, weight=1)
        self._render_history()

    # ---- UI Handlers ----
    def _toggle_theme(self) -> None:
        is_dark = self.theme_switch.get() == 1
        mode = "Dark" if is_dark else "Light"
        self.theme_switch.configure(text=mode)
        ctk.set_appearance_mode(mode)
        self.settings["appearance"] = mode
        save_settings(self.settings)

    def _paste_from_clipboard(self) -> None:
        try:
            text = self.clipboard_get().strip()
        except Exception:
            text = ""
        if text:
            self.url_var.set(text)
            self.url_entry.focus_set()
            self.url_entry.icursor("end")
            self._set_status("Link pasted — press Enter or click Download.", ("gray40", "gray70"))
        else:
            self._set_status("Clipboard is empty.", WARNING)

    def _clear_url(self) -> None:
        self.url_var.set("")
        self.url_entry.focus_set()

    def _on_format_change(self, value: str) -> None:
        self.settings["format"] = value
        save_settings(self.settings)
        self._refresh_quality_state()

    def _on_quality_change(self, value: str) -> None:
        self.settings["quality"] = value
        save_settings(self.settings)

    def _on_video_quality_change(self, value: str) -> None:
        self.settings["video_quality"] = value
        save_settings(self.settings)

    def _refresh_quality_state(self) -> None:
        fmt = self.format_var.get()
        needs_gif = fmt in ("Auto", "GIF", "Both")
        needs_vid = fmt in ("Auto", "MP4", "Both")
        self.quality_menu.configure(state="normal" if needs_gif else "disabled")
        self.video_quality_menu.configure(state="normal" if needs_vid else "disabled")
        hints = {
            "Auto": "GIFs → .gif • Videos → .mp4 (with audio)",
            "GIF": "Saves all media as looping .gif",
            "MP4": "Saves original .mp4 (with audio)",
            "Both": "Saves both .mp4 and looping .gif",
        }
        self.format_hint_label.configure(text=hints.get(fmt, ""))

    def _browse_folder(self) -> None:
        chosen = filedialog.askdirectory(
            title="Choose Save Folder",
            initialdir=self.folder_var.get() or str(default_downloads_dir()),
        )
        if chosen:
            self.folder_var.set(chosen)
            self.settings["output_dir"] = chosen
            save_settings(self.settings)

    def _set_status(self, message: str, color: str | tuple[str, str] = ("gray40", "gray70")) -> None:
        self.status_label.configure(text=message, text_color=color)

    def _set_busy(self, busy: bool) -> None:
        if busy:
            self.download_btn.configure(state="disabled", text="Working...")
            self.url_entry.configure(state="disabled")
            self.paste_btn.configure(state="disabled")
            self.clear_btn.configure(state="disabled")
            self.format_seg.configure(state="disabled")
            self.quality_menu.configure(state="disabled")
            self.video_quality_menu.configure(state="disabled")
            self.cancel_btn.grid(row=0, column=1, padx=(8, 0), sticky="e")
        else:
            self.download_btn.configure(state="normal", text="Download")
            self.url_entry.configure(state="normal")
            self.paste_btn.configure(state="normal")
            self.clear_btn.configure(state="normal")
            self.format_seg.configure(state="normal")
            self._refresh_quality_state()
            self.cancel_btn.grid_forget()
            self.progress.stop()
            self.progress.configure(mode="determinate")

    def _set_progress(self, value: float | None) -> None:
        if value is None:
            if self.progress.cget("mode") != "indeterminate":
                self.progress.configure(mode="indeterminate")
                self.progress.start()
        else:
            if self.progress.cget("mode") == "indeterminate":
                self.progress.stop()
                self.progress.configure(mode="determinate")
            self.progress.set(max(0.0, min(1.0, value)))

    def _cancel_download(self) -> None:
        if self._cancel_event:
            self._cancel_event.set()
            self._set_status("Cancelling...", WARNING)
            self.cancel_btn.configure(state="disabled")

    def _start_download(self) -> None:
        if self._worker_thread and self._worker_thread.is_alive():
            return
        raw_url = self.url_var.get().strip()
        if not raw_url:
            self._set_status("Please paste an X / Twitter or Instagram link first.", ERROR)
            self.url_entry.focus_set()
            return

        output_dir = Path(self.folder_var.get().strip() or default_downloads_dir())
        fmt = self.format_var.get()
        quality_label = self.quality_var.get()
        max_width, fps = QUALITY_PRESETS.get(quality_label, (None, 15))
        max_video_height = VIDEO_QUALITY_PRESETS.get(self.video_quality_var.get(), None)

        try:
            platform = detect_platform(raw_url)
            lookup_msg = (
                "Looking up Instagram post..." if platform == "instagram" else "Looking up tweet..."
            )
        except TwitterDownloaderError:
            lookup_msg = "Looking up link..."

        self._cancel_event = threading.Event()
        self.cancel_btn.configure(state="normal")
        self._set_busy(True)
        self._set_progress(None)
        self._set_status(lookup_msg, ACCENT)

        self._worker_thread = threading.Thread(
            target=self._download_worker,
            args=(raw_url, output_dir, fmt, max_width, fps, max_video_height, self._cancel_event),
            daemon=True,
        )
        self._worker_thread.start()

    def _ui(self, fn, *args, **kwargs) -> None:
        if not self._closing:
            self.after(0, lambda: fn(*args, **kwargs))

    def _download_worker(
        self,
        raw_url: str,
        output_dir: Path,
        fmt: str,
        max_width: int | None,
        fps: int,
        max_video_height: int | None,
        cancel_event: threading.Event,
    ) -> None:
        temp_dir = Path(tempfile.mkdtemp(prefix="twgif_"))
        saved_paths: list[Path] = []
        preview_target: Path | None = None
        last_item: MediaItem | None = None
        try:
            items = fetch_media(raw_url)
            if cancel_event.is_set():
                raise DownloadCancelledError("Download cancelled.")

            for idx, item in enumerate(items, start=1):
                last_item = item
                prefix = f"[{idx}/{len(items)}] " if len(items) > 1 else ""
                is_gif = item.media_type == "gif"
                kind_label = "GIF" if is_gif else "video"
                stem = build_filename_stem(item)
                extra_headers = (
                    {"Referer": "https://www.instagram.com/"}
                    if item.platform == "instagram"
                    else None
                )

                if fmt == "Auto":
                    want_gif = is_gif
                    want_mp4 = not is_gif
                else:
                    want_gif = fmt in ("GIF", "Both")
                    want_mp4 = fmt in ("MP4", "Both")

                chosen = item.select_variant(max_height=None if is_gif else max_video_height)
                if chosen.width and chosen.height:
                    item.width = chosen.width
                    item.height = chosen.height

                res_tag = f" ({chosen.height}p)" if (not is_gif and chosen.height) else ""
                self._ui(
                    self._set_status,
                    f"{prefix}Found {kind_label}{res_tag} by @{item.author} — downloading...",
                    ACCENT,
                )

                if want_mp4:
                    mp4_path = make_unique_path(output_dir, stem, ".mp4")
                else:
                    mp4_path = temp_dir / f"{stem}.mp4"

                def _on_prog(msg: str, frac: float | None, _p: str = prefix) -> None:
                    self._ui(self._set_status, f"{_p}{msg}", ACCENT)
                    self._ui(self._set_progress, frac)

                download_variant_mp4(
                    chosen,
                    mp4_path,
                    progress_cb=_on_prog,
                    cancel_event=cancel_event,
                    extra_headers=extra_headers,
                )

                if want_mp4:
                    saved_paths.append(mp4_path)
                    if preview_target is None and not want_gif:
                        preview_target = mp4_path

                if want_gif:
                    self._ui(self._set_progress, None)
                    dur_hint = f" {format_duration(item.duration_sec)}" if item.duration_sec and not is_gif else ""
                    self._ui(
                        self._set_status,
                        f"{prefix}Converting{dur_hint} to looping GIF ({fps} fps)...",
                        ACCENT,
                    )
                    gif_path = make_unique_path(output_dir, stem, ".gif")
                    convert_mp4_to_gif(
                        mp4_path,
                        gif_path,
                        max_width=max_width,
                        fps=fps,
                        cancel_event=cancel_event,
                    )
                    saved_paths.append(gif_path)
                    preview_target = gif_path

            # Prepare preview image on background thread before handing to UI
            preview_frames_pil: list[tuple[Image.Image, int]] = []
            preview_is_anim = False
            if preview_target and preview_target.exists():
                if preview_target.suffix.lower() == ".gif":
                    preview_frames_pil = self._load_gif_frames_pil(preview_target)
                    preview_is_anim = len(preview_frames_pil) > 1
                elif preview_target.suffix.lower() == ".mp4":
                    png_tmp = temp_dir / "preview.png"
                    if extract_mp4_frame_png(preview_target, png_tmp):
                        img = Image.open(png_tmp).convert("RGBA")
                        img.thumbnail((PREVIEW_MAX_W, PREVIEW_MAX_H), Image.Resampling.LANCZOS)
                        preview_frames_pil = [(img, 0)]

            self._ui(
                self._on_download_success,
                saved_paths,
                preview_target,
                last_item,
                preview_frames_pil,
                preview_is_anim,
            )
        except DownloadCancelledError as exc:
            self._ui(self._on_download_error, str(exc), WARNING)
        except TwitterDownloaderError as exc:
            self._ui(self._on_download_error, str(exc), ERROR)
        except Exception as exc:
            self._ui(self._on_download_error, f"Unexpected error: {exc}", ERROR)
        finally:
            try:
                for p in temp_dir.glob("*"):
                    p.unlink(missing_ok=True)
                temp_dir.rmdir()
            except Exception:
                pass

    @staticmethod
    def _load_gif_frames_pil(gif_path: Path) -> list[tuple[Image.Image, int]]:
        frames: list[tuple[Image.Image, int]] = []
        with Image.open(gif_path) as im:
            total = getattr(im, "n_frames", 1)
            step = max(1, total // MAX_PREVIEW_FRAMES) if total > MAX_PREVIEW_FRAMES else 1
            for i, frame in enumerate(ImageSequence.Iterator(im)):
                if i % step != 0:
                    continue
                delay = int(frame.info.get("duration") or 66)
                delay = max(30, delay * step)
                rgba = frame.convert("RGBA")
                rgba.thumbnail((PREVIEW_MAX_W, PREVIEW_MAX_H), Image.Resampling.LANCZOS)
                frames.append((rgba.copy(), delay))
                if len(frames) >= MAX_PREVIEW_FRAMES:
                    break
        return frames

    def _on_download_success(
        self,
        saved_paths: list[Path],
        preview_target: Path | None,
        item: MediaItem | None,
        preview_frames_pil: list[tuple[Image.Image, int]],
        preview_is_anim: bool,
    ) -> None:
        self._set_busy(False)
        self.progress.set(1.0)

        primary = preview_target or (saved_paths[-1] if saved_paths else None)
        if primary:
            self._last_saved_path = primary
            self.open_file_btn.configure(state="normal")
            self.reveal_btn.configure(state="normal")
            self.copy_path_btn.configure(state="normal")
            size_text = format_size(primary.stat().st_size) if primary.exists() else ""
            self.saved_info_label.configure(text=f"{primary.name}  •  {size_text}")

        for p in saved_paths:
            label = p.suffix.lstrip(".").upper()
            self._history = [(hp, hl) for hp, hl in self._history if hp != p]
            self._history.insert(0, (p, label))
        self._history = self._history[:MAX_HISTORY]
        self._render_history()

        if len(saved_paths) == 1:
            self._set_status(f"Saved: {saved_paths[0].name}", SUCCESS)
        else:
            self._set_status(f"Saved {len(saved_paths)} files to {saved_paths[0].parent.name}/", SUCCESS)

        if item:
            caption = item.tweet_text.replace("\n", " ").strip()
            if len(caption) > 58:
                caption = caption[:55] + "..."
            kind_str = "Video" if item.media_type == "video" else "GIF"
            details = [kind_str]
            if item.width and item.height:
                details.append(f"{item.width}×{item.height}")
            dur_str = format_duration(item.duration_sec)
            if dur_str:
                details.append(dur_str)
            platform_label = "Instagram" if item.platform == "instagram" else "X"
            meta = f"{platform_label}  •  @{item.author}  •  " + " ".join(details)
            if caption:
                meta += f"  —  {caption}"
            self.preview_meta.configure(text=meta)

        self._show_preview(preview_frames_pil, preview_is_anim)

    def _on_download_error(self, message: str, color: str) -> None:
        self._set_busy(False)
        self.progress.set(0)
        self._set_status(message, color)

    def _stop_animation(self) -> None:
        if self._anim_after_id is not None:
            try:
                self.after_cancel(self._anim_after_id)
            except Exception:
                pass
            self._anim_after_id = None
        self._anim_frames = []
        self._anim_idx = 0

    def _show_preview(self, frames_pil: list[tuple[Image.Image, int]], animated: bool) -> None:
        self._stop_animation()
        if not frames_pil:
            self.preview_box.configure(image=None, text="Saved! Preview unavailable.")
            return

        self._anim_frames = [
            (ctk.CTkImage(light_image=img, dark_image=img, size=img.size), delay)
            for img, delay in frames_pil
        ]
        self._anim_idx = 0
        self.preview_box.configure(text="", image=self._anim_frames[0][0])

        if animated and len(self._anim_frames) > 1:
            self._tick_animation()

    def _tick_animation(self) -> None:
        if self._closing or not self._anim_frames:
            return
        img, delay = self._anim_frames[self._anim_idx]
        self.preview_box.configure(image=img)
        self._anim_idx = (self._anim_idx + 1) % len(self._anim_frames)
        self._anim_after_id = self.after(delay, self._tick_animation)

    def _render_history(self) -> None:
        for child in self.history_container.winfo_children():
            child.destroy()

        if not self._history:
            ctk.CTkLabel(
                self.history_container,
                text="No downloads yet this session.",
                font=ctk.CTkFont(family=UI_FONT, size=11),
                text_color=("gray50", "gray55"),
            ).grid(row=0, column=0, padx=4, pady=4, sticky="w")
            return

        for idx, (path, fmt_label) in enumerate(self._history):
            row = ctk.CTkFrame(self.history_container, fg_color="transparent")
            row.grid(row=idx, column=0, pady=2, sticky="ew")
            row.grid_columnconfigure(1, weight=1)

            badge = ctk.CTkLabel(
                row,
                text=fmt_label,
                width=42,
                height=20,
                corner_radius=6,
                fg_color=ACCENT if fmt_label == "GIF" else "#10B981",
                text_color="white",
                font=ctk.CTkFont(family=UI_FONT, size=10, weight="bold"),
            )
            badge.grid(row=0, column=0, padx=(2, 8))

            size_str = format_size(path.stat().st_size) if path.exists() else "missing"
            ctk.CTkLabel(
                row,
                text=f"{path.name}  ({size_str})",
                font=ctk.CTkFont(family=UI_FONT, size=11),
                anchor="w",
            ).grid(row=0, column=1, sticky="ew")

            ctk.CTkButton(
                row,
                text="Open",
                width=50,
                height=22,
                corner_radius=6,
                fg_color=("gray82", "gray25"),
                hover_color=("gray72", "gray32"),
                text_color=("gray10", "gray95"),
                font=ctk.CTkFont(family=UI_FONT, size=11),
                command=lambda p=path: open_file(p),
            ).grid(row=0, column=2, padx=(6, 4))

            ctk.CTkButton(
                row,
                text="Folder",
                width=56,
                height=22,
                corner_radius=6,
                fg_color=("gray82", "gray25"),
                hover_color=("gray72", "gray32"),
                text_color=("gray10", "gray95"),
                font=ctk.CTkFont(family=UI_FONT, size=11),
                command=lambda p=path: reveal_in_folder(p),
            ).grid(row=0, column=3, padx=(0, 2))

    def _open_last_file(self) -> None:
        if self._last_saved_path:
            open_file(self._last_saved_path)

    def _reveal_last_file(self) -> None:
        if self._last_saved_path:
            reveal_in_folder(self._last_saved_path)

    def _copy_last_path(self) -> None:
        if self._last_saved_path:
            self.clipboard_clear()
            self.clipboard_append(str(self._last_saved_path))
            self._set_status("Copied file path to clipboard.", SUCCESS)

    def _on_close(self) -> None:
        self._closing = True
        if self._cancel_event:
            self._cancel_event.set()
        self._stop_animation()
        self.destroy()


def main() -> None:
    app = TwitterGifDownloaderApp()
    app.mainloop()


if __name__ == "__main__":
    main()
