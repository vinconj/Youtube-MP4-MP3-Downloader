import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
from io import BytesIO
from tkinter import filedialog, messagebox
from urllib.parse import urlparse

import customtkinter as ctk
import requests
import yt_dlp
from PIL import Image

# ------------------------------ constants --------------------------------------
YOUTUBE_HOSTS = ("youtube.com", "youtu.be", "youtube-nocookie.com")
MAX_HEIGHT = 2160

BG = "#0f0f14"
CARD = "#1a1b23"
CARD_ALT = "#22232d"
ACCENT = "#ff3b5c"
ACCENT_H = "#ff5c77"
TEXT = "#f2f2f5"
MUTED = "#8a8b96"
SUCCESS = "#2ecc71"
WARN = "#f39c12"
DANGER = "#e74c3c"
BLUE = "#3498db"
BORDER = "#2e303c"

STATUS_COLORS = {
    "red": DANGER,
    "green": SUCCESS,
    "blue": BLUE,
    "orange": WARN,
    "black": MUTED,
}

ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


# -------------------------------------------- helpers ----------------------------------------------
def format_size(num_bytes):
    if not num_bytes:
        return "Unknown"
    try:
        value = float(num_bytes)
    except (TypeError, ValueError):
        return "Unknown"
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024:
            return f"{value:.2f} {unit}"
        value /= 1024
    return f"{value:.2f} TB"


def format_time(seconds):
    if not seconds:
        return "Unknown"
    try:
        seconds = int(seconds)
    except (TypeError, ValueError):
        return "Unknown"
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def looks_like_youtube(url):
    """True if the URL's host is YouTube or a subdomain of it."""
    try:
        candidate = url if "://" in url else "https://" + url
        host = (urlparse(candidate).hostname or "").lower()
    except ValueError:
        return False
    return any(host == h or host.endswith("." + h) for h in YOUTUBE_HOSTS)


def clean_error(message):
    """yt-dlp errors can contain terminal colour codes. Strip them."""
    return ANSI_RE.sub("", str(message)).strip()


def get_ffmpeg_path():
    return shutil.which("ffmpeg")


def open_folder(path):
    if not os.path.isdir(path):
        messagebox.showinfo("Folder missing", "The download folder doesn't exist yet.")
        return
    try:
        if sys.platform == "win32":
            os.startfile(path)  # noqa: S606
        elif sys.platform == "darwin":
            subprocess.run(["open", path], check=False)
        else:
            subprocess.run(["xdg-open", path], check=False)
    except OSError as exc:
        messagebox.showerror("Error", f"Could not open the folder:\n{exc}")


# ------------------------------------- Downloader -----------------------------------------
class Downloader:
    """Everything that talks to yt-dlp. No GUI code in here.

    Pause and cancel work by checking two events inside yt-dlp's progress
    hook, so they take effect within a chunk or two instead of only between
    videos. A long pause can still let the server drop the connection, in
    which case yt-dlp's retry logic picks the download back up.
    """

    EMIT_INTERVAL = 0.1  # seconds between progress callbacks

    def __init__(self):
        self.cancel_event = threading.Event()
        self.pause_event = threading.Event()
        self._on_progress = None
        self._on_stage = None
        self._last_emit = 0.0

    def reset(self):
        self.cancel_event.clear()
        self.pause_event.clear()

    # -------------------------------- metadata ---------------------------------------------------------
    @staticmethod
    def fetch_info(url, expand_playlist):
        """Fetch metadata. Playlist entries are listed without per-video
        format lookups, which keeps big playlists fast."""
        opts = {
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
            "extract_flat": "in_playlist",
            "noplaylist": not expand_playlist,
        }
        with yt_dlp.YoutubeDL(opts) as ydl:
            return ydl.extract_info(url, download=False)

    @staticmethod
    def playlist_entries(info):
        videos = []
        for position, entry in enumerate(info.get("entries") or [], start=1):
            if not entry:
                continue
            video_id = entry.get("id")
            url = entry.get("webpage_url") or entry.get("url") or ""
            if not url.startswith("http") and video_id:
                url = f"https://www.youtube.com/watch?v={video_id}"
            if not url:
                continue
            thumbnail = entry.get("thumbnail")
            if not thumbnail and entry.get("thumbnails"):
                thumbnail = entry["thumbnails"][-1].get("url")
            videos.append(
                {
                    "index": position,
                    "title": entry.get("title") or f"Video {position}",
                    "duration": entry.get("duration") or 0,
                    "url": url,
                    "thumbnail": thumbnail or "",
                }
            )
        return videos

    @staticmethod
    def quality_options(info):
        """Map of height -> approximate video-stream size in bytes."""
        options = {}
        for fmt in info.get("formats") or []:
            height = fmt.get("height")
            if not height or fmt.get("vcodec") == "none" or height > MAX_HEIGHT:
                continue
            size = fmt.get("filesize") or fmt.get("filesize_approx") or 0
            options[height] = max(options.get(height, 0), size)
        return options

    # ------------------------------------- downloading --------------------------------------
    @staticmethod
    def format_selector(fmt_type, height):
        if fmt_type == "MP3":
            return "bestaudio/best"
        return (
            f"bestvideo[height<={height}][ext=mp4]+bestaudio[ext=m4a]"
            f"/bestvideo[height<={height}]+bestaudio"
            f"/best[height<={height}]"
        )

    def build_options(self, download_dir, fmt_type, height, ffmpeg_path, prefix=""):
        opts = {
            "format": self.format_selector(fmt_type, height),
            "outtmpl": os.path.join(download_dir, f"{prefix}%(title)s.%(ext)s"),
            "progress_hooks": [self._progress_hook],
            "postprocessor_hooks": [self._postprocessor_hook],
            "ffmpeg_location": ffmpeg_path,
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "continuedl": True,
            "retries": 10,
            "fragment_retries": 10,
            "skip_unavailable_fragments": True,
        }
        if fmt_type == "MP3":
            opts["postprocessors"] = [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": "192",
                }
            ]
        else:
            opts["merge_output_format"] = "mp4"
        return opts

    def _check_control(self):
        if self.cancel_event.is_set():
            raise yt_dlp.utils.DownloadCancelled()
        while self.pause_event.is_set():
            if self.cancel_event.is_set():
                raise yt_dlp.utils.DownloadCancelled()
            time.sleep(0.3)

    def _progress_hook(self, d):
        self._check_control()
        if d.get("status") != "downloading" or not self._on_progress:
            return
        now = time.monotonic()
        if now - self._last_emit < self.EMIT_INTERVAL:
            return
        self._last_emit = now
        done = d.get("downloaded_bytes") or 0
        total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
        percent = (done / total * 100) if total else 0
        self._on_progress(percent, d.get("speed"), d.get("eta"), done, total)

    def _postprocessor_hook(self, d):
        if d.get("status") != "started" or not self._on_stage:
            return
        name = d.get("postprocessor", "")
        if name == "Merger":
            self._on_stage("Merging audio and video streams...")
        elif name == "ExtractAudio":
            self._on_stage("Converting to MP3...")
        else:
            self._on_stage("Processing...")

    def _download_one(self, url, download_dir, fmt_type, height, ffmpeg_path, prefix):
        opts = self.build_options(download_dir, fmt_type, height, ffmpeg_path, prefix)
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.download([url])
            return "ok", ""
        except Exception as exc:  # yt-dlp wraps many error types
            if self.cancel_event.is_set():
                return "cancelled", ""
            return "error", clean_error(exc)

    def run_queue(
        self,
        videos,
        download_dir,
        fmt_type,
        height,
        ffmpeg_path,
        on_video_start,
        on_progress,
        on_stage,
    ):
        """Download videos one at a time. Failed videos are skipped and
        reported in the returned summary instead of stopping the queue."""
        self._on_progress = on_progress
        self._on_stage = on_stage
        os.makedirs(download_dir, exist_ok=True)

        total = len(videos)
        completed = 0
        failures = []
        for position, video in enumerate(videos, start=1):
            if self.cancel_event.is_set():
                break
            on_video_start(position, total, video["title"])
            prefix = ""
            if total > 1 and video.get("index"):
                prefix = f"{video['index']:02d} - "
            status, message = self._download_one(
                video["url"], download_dir, fmt_type, height, ffmpeg_path, prefix
            )
            if status == "cancelled":
                break
            if status == "ok":
                completed += 1
            else:
                failures.append((video["title"], message))

        return {
            "total": total,
            "done": completed,
            "failures": failures,
            "cancelled": self.cancel_event.is_set(),
        }


# ------------------------------ App ----------------------
class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("YouTube Video Downloader")
        self._fit_to_screen()
        self.configure(fg_color=BG)

        self.downloader = Downloader()
        self.download_dir = os.path.join(os.path.expanduser("~"), "Downloads")

        self.ui_queue = queue.Queue()
        self.playlist_videos = []
        self.selected_videos = []
        self.single_video = None
        self.quality_sizes = {}  # "1080p" -> bytes
        self.is_fetching = False
        self.is_downloading = False
        self.started_at = 0.0
        self.queue_position = (0, 0)
        self._thumb_token = 0
        self._thumb_image = None

        self.format_var = tk.StringVar(value="MP4")
        self.res_var = tk.StringVar()
        self.playlist_var = tk.BooleanVar(value=False)

        self._make_fonts()
        self._build_ui()
        self._update_buttons()

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(50, self._poll_ui_queue)
        self.url_entry.focus_set()

    def _fit_to_screen(self):
        """Open at 1100x820 when it fits, smaller on short screens. The form
        area scrolls, so a small window never hides the buttons."""
        try:
            scale = self._get_window_scaling()  # CTk multiplies geometry by this
        except Exception:
            scale = 1.0
        usable_w = int(self.winfo_screenwidth() / scale) - 80
        usable_h = int(self.winfo_screenheight() / scale) - 140  # menu bar, dock, title bar
        width = max(860, min(1100, usable_w))
        height = max(520, min(820, usable_h))
        self.geometry(f"{width}x{height}")
        self.minsize(860, 520)

    # ---- thread-safe UI plumbing -----------------------------------------
    def ui(self, fn, *args):
        """Schedule fn(*args) on the main thread. Safe to call from workers."""
        self.ui_queue.put((fn, args))

    def _poll_ui_queue(self):
        try:
            while True:
                fn, args = self.ui_queue.get_nowait()
                try:
                    fn(*args)
                except Exception as exc:
                    print(f"UI callback failed: {exc!r}")
        except queue.Empty:
            pass
        self.after(50, self._poll_ui_queue)

    # ---- building the window ---------------------------------------------
    def _make_fonts(self):
        family = "Segoe UI"
        self.f_title = ctk.CTkFont(family=family, size=20, weight="bold")
        self.f_head = ctk.CTkFont(family=family, size=13, weight="bold")
        self.f_body = ctk.CTkFont(family=family, size=12)
        self.f_small = ctk.CTkFont(family=family, size=11)
        self.f_tiny = ctk.CTkFont(family=family, size=10)
        self.f_big = ctk.CTkFont(family=family, size=14, weight="bold")
        self.f_italic = ctk.CTkFont(family=family, size=11, slant="italic")

    def _card(self, parent, pady=(0, 12)):
        frame = ctk.CTkFrame(parent, fg_color=CARD, corner_radius=12)
        frame.pack(fill="x", pady=pady)
        return frame

    def _build_ui(self):
        # Pack order matters. The footer and status bar are packed to the bottom
        # first, so they keep their space however short the window gets. The
        # body is packed last and takes whatever is left.
        header = ctk.CTkFrame(self, fg_color="transparent", height=52)
        header.pack(fill="x", padx=24, pady=(14, 4))
        header.pack_propagate(False)
        ctk.CTkLabel(
            header, text="YouTube Downloader", font=self.f_title, text_color=TEXT
        ).pack(side="left")
        ctk.CTkLabel(
            header, text="v3.1", font=self.f_tiny, text_color=MUTED
        ).pack(side="right", pady=(10, 0))

        self._build_footer()
        self._build_status_bar()

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=24, pady=(4, 8))

        # The left column scrolls, so nothing is cut off in a small window.
        left = ctk.CTkScrollableFrame(body, fg_color="transparent")
        left.pack(side="left", fill="both", expand=True, padx=(0, 16))
        right = ctk.CTkFrame(body, fg_color="transparent", width=340)
        right.pack(side="right", fill="y")
        right.pack_propagate(False)

        self._build_url_card(left)
        self._build_options_card(left)
        self._build_info_card(left)
        self._build_settings_card(left)
        self._build_actions(left)
        self._build_progress_card(left)
        self._build_thumbnail_card(right)

    def _build_url_card(self, parent):
        card = self._card(parent)
        ctk.CTkLabel(
            card, text="YouTube URL", font=self.f_head, text_color=TEXT
        ).pack(anchor="w", padx=16, pady=(12, 4))
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=(0, 14))

        self.url_entry = ctk.CTkEntry(
            row,
            placeholder_text="Paste a video or playlist link...",
            font=self.f_body,
            height=42,
            corner_radius=8,
            fg_color=CARD_ALT,
            border_color=BORDER,
            border_width=1,
            text_color=TEXT,
            placeholder_text_color=MUTED,
        )
        self.url_entry.pack(side="left", fill="x", expand=True, padx=(0, 10))
        # Bound to the entry only, so Enter elsewhere in the window does nothing.
        self.url_entry.bind("<Return>", self.on_fetch)

        self.fetch_button = ctk.CTkButton(
            row,
            text="Fetch info",
            command=self.on_fetch,
            font=self.f_head,
            height=42,
            width=140,
            corner_radius=8,
            fg_color=BLUE,
            hover_color="#2980b9",
            text_color="white",
        )
        self.fetch_button.pack(side="right")

    def _build_options_card(self, parent):
        card = self._card(parent)
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=12)

        ctk.CTkCheckBox(
            row,
            text="Download playlist",
            variable=self.playlist_var,
            font=self.f_body,
            text_color=TEXT,
            checkbox_width=18,
            checkbox_height=18,
            fg_color=ACCENT,
            hover_color=ACCENT_H,
            border_color="#3a3c4a",
        ).pack(side="left", padx=(0, 18))

        self.folder_button = ctk.CTkButton(
            row,
            text="Change folder",
            command=self.change_folder,
            font=self.f_small,
            height=34,
            width=130,
            corner_radius=8,
            fg_color=CARD_ALT,
            hover_color=BORDER,
            text_color=TEXT,
        )
        self.folder_button.pack(side="left", padx=(0, 12))

        self.folder_label = ctk.CTkLabel(
            row,
            text=f"Save to: {os.path.basename(self.download_dir)}",
            font=self.f_small,
            text_color=MUTED,
        )
        self.folder_label.pack(side="left")

    def _build_info_card(self, parent):
        card = self._card(parent)
        ctk.CTkLabel(
            card, text="VIDEO INFORMATION", font=self.f_tiny, text_color=MUTED
        ).pack(anchor="w", padx=16, pady=(12, 4))
        self.title_label = ctk.CTkLabel(
            card,
            text="Title: -",
            font=self.f_body,
            text_color=TEXT,
            anchor="w",
            justify="left",
            wraplength=620,
        )
        self.title_label.pack(anchor="w", padx=16, pady=(0, 2))
        self.duration_label = ctk.CTkLabel(
            card, text="Duration: -", font=self.f_small, text_color=MUTED, anchor="w"
        )
        self.duration_label.pack(anchor="w", padx=16, pady=(0, 14))

    def _build_settings_card(self, parent):
        card = self._card(parent)
        ctk.CTkLabel(
            card, text="DOWNLOAD SETTINGS", font=self.f_tiny, text_color=MUTED
        ).pack(anchor="w", padx=16, pady=(12, 6))

        combo_style = dict(
            corner_radius=8,
            height=36,
            font=self.f_body,
            fg_color=CARD_ALT,
            border_color=BORDER,
            button_color=ACCENT,
            button_hover_color=ACCENT_H,
            dropdown_fg_color=CARD_ALT,
            dropdown_text_color=TEXT,
            text_color=TEXT,
        )

        format_row = ctk.CTkFrame(card, fg_color="transparent")
        format_row.pack(fill="x", padx=16, pady=(0, 10))
        ctk.CTkLabel(
            format_row, text="Format", font=self.f_body, text_color=TEXT, width=70, anchor="w"
        ).pack(side="left")
        self.format_menu = ctk.CTkComboBox(
            format_row,
            variable=self.format_var,
            values=["MP4", "MP3"],
            state="readonly",
            width=120,
            command=self._on_format_change,
            **combo_style,
        )
        self.format_menu.pack(side="left", padx=(10, 20))

        quality_row = ctk.CTkFrame(card, fg_color="transparent")
        quality_row.pack(fill="x", padx=16, pady=(0, 8))
        ctk.CTkLabel(
            quality_row, text="Quality", font=self.f_body, text_color=TEXT, width=70, anchor="w"
        ).pack(side="left")
        self.res_menu = ctk.CTkComboBox(
            quality_row,
            variable=self.res_var,
            values=[""],
            state="disabled",
            command=lambda _choice: self._update_size_label(),
            **combo_style,
        )
        self.res_menu.pack(side="left", fill="x", expand=True, padx=(10, 0))

        self.size_label = ctk.CTkLabel(
            card,
            text="Estimated size per video: -",
            font=self.f_small,
            text_color=MUTED,
            anchor="w",
        )
        self.size_label.pack(anchor="w", padx=16, pady=(0, 14))

    def _build_actions(self, parent):
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", pady=(0, 12))

        self.download_button = ctk.CTkButton(
            row,
            text="DOWNLOAD",
            command=self.on_download,
            font=self.f_big,
            height=48,
            corner_radius=10,
            fg_color=ACCENT,
            hover_color=ACCENT_H,
            text_color="white",
        )
        self.download_button.pack(side="left", fill="x", expand=True, padx=(0, 10))

        self.pause_button = ctk.CTkButton(
            row,
            text="Pause",
            command=self.toggle_pause,
            font=self.f_body,
            height=48,
            width=120,
            corner_radius=10,
            fg_color=CARD_ALT,
            hover_color=BORDER,
            text_color=TEXT,
        )
        self.pause_button.pack(side="left", padx=(0, 10))

        self.cancel_button = ctk.CTkButton(
            row,
            text="Cancel",
            command=self.on_cancel,
            font=self.f_body,
            height=48,
            width=120,
            corner_radius=10,
            fg_color=CARD_ALT,
            hover_color="#4a2a30",
            text_color=TEXT,
        )
        self.cancel_button.pack(side="left")

    def _build_progress_card(self, parent):
        card = self._card(parent, pady=(0, 10))
        ctk.CTkLabel(
            card, text="DOWNLOAD PROGRESS", font=self.f_tiny, text_color=MUTED
        ).pack(anchor="w", padx=16, pady=(12, 4))

        self.video_progress = ctk.CTkLabel(
            card, text="", font=self.f_italic, text_color=ACCENT, anchor="w", height=18
        )
        self.video_progress.pack(anchor="w", padx=16, pady=(0, 2))

        self.download_title = ctk.CTkLabel(
            card,
            text="",
            font=self.f_head,
            text_color=TEXT,
            anchor="w",
            wraplength=620,
            justify="left",
            height=22,
        )
        self.download_title.pack(anchor="w", padx=16, pady=(0, 2))

        self.format_label = ctk.CTkLabel(
            card, text="", font=self.f_small, text_color=MUTED, anchor="w", height=18
        )
        self.format_label.pack(anchor="w", padx=16, pady=(0, 8))

        bar_row = ctk.CTkFrame(card, fg_color="transparent")
        bar_row.pack(fill="x", padx=16, pady=(0, 6))
        self.progress_bar = ctk.CTkProgressBar(
            bar_row, height=14, corner_radius=7, fg_color=CARD_ALT, progress_color=ACCENT
        )
        self.progress_bar.pack(side="left", fill="x", expand=True, padx=(0, 12))
        self.progress_bar.set(0)
        self.progress_percent = ctk.CTkLabel(
            bar_row, text="0%", font=self.f_head, text_color=TEXT, width=52
        )
        self.progress_percent.pack(side="right")

        self.progress_details = ctk.CTkLabel(
            card,
            text="",
            font=self.f_small,
            text_color=MUTED,
            anchor="w",
            wraplength=620,
            justify="left",
            height=20,
        )
        self.progress_details.pack(anchor="w", padx=16, pady=(0, 14))

    def _build_status_bar(self):
        self.status_label = ctk.CTkLabel(
            self,
            text="  Ready",
            font=self.f_small,
            text_color=MUTED,
            anchor="w",
            height=28,
            fg_color=CARD,
            corner_radius=8,
        )
        self.status_label.pack(side="bottom", fill="x", padx=24, pady=(0, 6))

    def _build_thumbnail_card(self, parent):
        card = ctk.CTkFrame(parent, fg_color=CARD, corner_radius=12)
        card.pack(fill="both", expand=True)
        ctk.CTkLabel(
            card, text="THUMBNAIL", font=self.f_tiny, text_color=MUTED
        ).pack(anchor="w", padx=16, pady=(12, 8))
        self.thumbnail_label = ctk.CTkLabel(
            card,
            text="Thumbnail will appear here",
            font=self.f_small,
            text_color=MUTED,
            fg_color=CARD_ALT,
            corner_radius=8,
            height=200,
            anchor="center",
        )
        self.thumbnail_label.pack(fill="x", padx=16, pady=(0, 10))

    def _build_footer(self):
        footer = ctk.CTkFrame(self, fg_color="transparent", height=40)
        footer.pack(side="bottom", fill="x", padx=24, pady=(0, 10))
        footer.pack_propagate(False)
        ctk.CTkLabel(
            footer,
            text="YouTube Downloader v3.1, for personal use only",
            font=self.f_tiny,
            text_color=MUTED,
        ).pack(side="left", pady=10)
        ctk.CTkButton(
            footer,
            text="Open downloads",
            command=lambda: open_folder(self.download_dir),
            font=self.f_small,
            height=34,
            width=160,
            corner_radius=8,
            fg_color=CARD,
            hover_color=BORDER,
            text_color=TEXT,
        ).pack(side="right", pady=6)

    # ---- small UI helpers ---------------------------------------------------
    def set_status(self, text, color="black"):
        self.status_label.configure(
            text=f"  {text}", text_color=STATUS_COLORS.get(color, MUTED)
        )

    def _update_buttons(self):
        busy = self.is_fetching or self.is_downloading
        self.fetch_button.configure(state="disabled" if busy else "normal")
        self.download_button.configure(state="disabled" if busy else "normal")
        self.folder_button.configure(state="disabled" if self.is_downloading else "normal")
        active = "normal" if self.is_downloading else "disabled"
        self.pause_button.configure(state=active)
        self.cancel_button.configure(state=active)

    def _clear_progress(self):
        self.download_title.configure(text="")
        self.format_label.configure(text="")
        self.video_progress.configure(text="")
        self.progress_details.configure(text="")
        self.progress_bar.set(0)
        self.progress_percent.configure(text="0%")

    def _clear_progress_if_idle(self):
        if not self.is_downloading:
            self._clear_progress()

    # ---- fetching ---------------------------------------------------------
    def on_fetch(self, _event=None):
        if self.is_fetching or self.is_downloading:
            return
        url = self.url_entry.get().strip()
        # A link pasted twice ends up as "https://...https://...". Keep the first one.
        pieces = [p for p in re.split(r"(?=https?://)", url) if p.strip()]
        if len(pieces) > 1:
            url = pieces[0].strip()
            self.url_entry.delete(0, "end")
            self.url_entry.insert(0, url)
        if not url:
            self.set_status("Please enter a URL", "red")
            return
        if not looks_like_youtube(url):
            self.set_status("That doesn't look like a YouTube link", "red")
            return

        self.is_fetching = True
        self._reset_media_state()
        self._update_buttons()
        self.set_status("Fetching video info...", "blue")
        threading.Thread(
            target=self._fetch_worker,
            args=(url, self.playlist_var.get()),
            daemon=True,
        ).start()

    def _reset_media_state(self):
        """Forget everything from the previous fetch so nothing stale gets downloaded."""
        self.playlist_videos = []
        self.selected_videos = []
        self.single_video = None
        self.quality_sizes = {}
        self.res_var.set("")
        self.res_menu.configure(values=[""])
        self.title_label.configure(text="Title: -")
        self.duration_label.configure(text="Duration: -")
        self._clear_progress()
        self._clear_thumbnail()
        self._refresh_quality_widgets()

    def _fetch_worker(self, url, expand_playlist):
        try:
            info = Downloader.fetch_info(url, expand_playlist)
            if not info:
                raise RuntimeError("No information was returned for that link.")
            if "entries" in info:
                videos = Downloader.playlist_entries(info)
                if not videos:
                    raise RuntimeError("The playlist is empty or unavailable.")
                self.ui(self._show_playlist_dialog, info.get("title") or "Playlist", videos)
            else:
                self.ui(self._apply_single, info, url)
        except Exception as exc:
            self.ui(self._fetch_failed, clean_error(exc))

    def _fetch_failed(self, message):
        self.selected_videos = []
        self.single_video = None
        self.is_fetching = False
        self._update_buttons()
        self.set_status("Failed to fetch info", "red")
        messagebox.showerror("Error", f"Failed to fetch info:\n{message}")

    def _finish_fetch(self, status, color):
        self.is_fetching = False
        self._update_buttons()
        self.set_status(status, color)

    def _apply_single(self, info, entered_url):
        options = Downloader.quality_options(info)
        if not options:
            self._fetch_failed("No video formats were found for this link.")
            return
        title = info.get("title") or "Unknown title"
        self.single_video = {
            "title": title,
            "url": info.get("webpage_url") or entered_url,
        }
        self.title_label.configure(text=f"Title: {title[:80]}{'...' if len(title) > 80 else ''}")
        self.duration_label.configure(text=f"Duration: {format_time(info.get('duration'))}")
        self._load_thumbnail(info.get("thumbnail"))
        self._apply_quality_options(options)
        self._finish_fetch("Ready to download", "green")

    # ---- playlist selection ---------------------------------------------------
    def _show_playlist_dialog(self, playlist_title, videos):
        self.playlist_videos = videos

        dialog = ctk.CTkToplevel(self)
        dialog.title("Select videos to download")
        dialog.geometry("720x540")
        dialog.configure(fg_color=BG)
        dialog.transient(self)
        self.after(150, lambda: self._safe_grab(dialog))

        def cancel():
            dialog.destroy()
            self._finish_fetch("Playlist selection cancelled", "orange")

        dialog.protocol("WM_DELETE_WINDOW", cancel)

        head = ctk.CTkFrame(dialog, fg_color="transparent")
        head.pack(fill="x", padx=16, pady=(14, 6))
        ctk.CTkLabel(
            head,
            text=f"Playlist: {playlist_title}",
            font=self.f_head,
            text_color=TEXT,
            anchor="w",
            wraplength=660,
            justify="left",
        ).pack(anchor="w")
        ctk.CTkLabel(
            head, text=f"{len(videos)} videos", font=self.f_small, text_color=MUTED
        ).pack(anchor="w")

        listbox_frame = ctk.CTkFrame(dialog, fg_color=CARD, corner_radius=10)
        listbox_frame.pack(fill="both", expand=True, padx=16, pady=6)
        scrollbar = ctk.CTkScrollbar(listbox_frame)
        scrollbar.pack(side="right", fill="y", padx=(0, 4), pady=6)
        listbox = tk.Listbox(
            listbox_frame,
            selectmode=tk.MULTIPLE,
            yscrollcommand=scrollbar.set,
            font=("Segoe UI", 10),
            bg=CARD_ALT,
            fg=TEXT,
            selectbackground=ACCENT,
            selectforeground="white",
            activestyle="none",
            borderwidth=0,
            highlightthickness=0,
            exportselection=False,
        )
        listbox.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
        scrollbar.configure(command=listbox.yview)
        for video in videos:
            listbox.insert(
                tk.END,
                f"{video['index']}. {video['title'][:70]}  [{format_time(video['duration'])}]",
            )
        listbox.selection_set(0, tk.END)

        def confirm():
            picked = listbox.curselection()
            if not picked:
                messagebox.showwarning(
                    "No selection", "Select at least one video to download.", parent=dialog
                )
                return
            self.selected_videos = [videos[i] for i in picked]
            dialog.destroy()
            first = self.selected_videos[0]
            shown = playlist_title if len(playlist_title) <= 70 else playlist_title[:70] + "..."
            self.title_label.configure(text=f"Playlist: {shown}")
            self.duration_label.configure(
                text=f"{len(videos)} videos in the playlist, {len(picked)} selected"
            )
            self._load_thumbnail(first.get("thumbnail"))
            self.set_status("Loading quality options...", "blue")
            threading.Thread(
                target=self._formats_worker,
                args=(first["url"], len(picked)),
                daemon=True,
            ).start()

        buttons = ctk.CTkFrame(dialog, fg_color="transparent")
        buttons.pack(fill="x", padx=16, pady=(6, 14))
        ctk.CTkButton(
            buttons,
            text="Select all",
            width=100,
            fg_color=CARD_ALT,
            hover_color=BORDER,
            text_color=TEXT,
            command=lambda: listbox.selection_set(0, tk.END),
        ).pack(side="left", padx=(0, 8))
        ctk.CTkButton(
            buttons,
            text="Deselect all",
            width=100,
            fg_color=CARD_ALT,
            hover_color=BORDER,
            text_color=TEXT,
            command=lambda: listbox.selection_clear(0, tk.END),
        ).pack(side="left")
        ctk.CTkButton(
            buttons,
            text="Confirm",
            width=110,
            fg_color=ACCENT,
            hover_color=ACCENT_H,
            text_color="white",
            command=confirm,
        ).pack(side="right")
        ctk.CTkButton(
            buttons,
            text="Cancel",
            width=90,
            fg_color=CARD_ALT,
            hover_color=BORDER,
            text_color=TEXT,
            command=cancel,
        ).pack(side="right", padx=(0, 8))

    @staticmethod
    def _safe_grab(dialog):
        try:
            dialog.grab_set()
        except tk.TclError:
            pass  # window wasn't viewable yet; the dialog still works without the grab

    def _formats_worker(self, first_url, count):
        """Quality options come from the first selected video and are applied
        as a height limit to every video, so a missing format ID can't break
        the rest of the playlist."""
        try:
            info = Downloader.fetch_info(first_url, False)
            options = Downloader.quality_options(info)
            if not options:
                raise RuntimeError("No video formats were found for the first selected video.")
            self.ui(self._apply_quality_options, options)
            self.ui(self._finish_fetch, f"{count} videos selected", "green")
        except Exception as exc:
            self.ui(self._fetch_failed, clean_error(exc))

    # -------------------------------- quality / format widgets ---------------------------------------------
    def _apply_quality_options(self, options):
        heights = sorted(options, reverse=True)
        self.quality_sizes = {f"{h}p": options[h] for h in heights}
        self.res_menu.configure(values=list(self.quality_sizes))
        self.res_var.set("")
        self._refresh_quality_widgets()

    def _refresh_quality_widgets(self):
        labels = list(self.quality_sizes)
        if self.format_var.get() == "MP3" or not labels:
            self.res_menu.configure(state="disabled")
        else:
            self.res_menu.configure(state="readonly")
            if self.res_var.get() not in self.quality_sizes:
                self.res_var.set(labels[0])
        self._update_size_label()

    def _on_format_change(self, _choice=None):
        self._refresh_quality_widgets()

    def _update_size_label(self):
        if self.format_var.get() == "MP3":
            text = "Estimated size: 3-10 MB per video (audio)"
        else:
            size = self.quality_sizes.get(self.res_var.get())
            if size:
                text = f"Estimated size per video: about {format_size(size)} plus audio"
            else:
                text = "Estimated size per video: unknown"
        self.size_label.configure(text=text)

    # ------------------------------------------- thumbnail --------------------------------------------
    def _load_thumbnail(self, url):
        if not url:
            self._clear_thumbnail()
            return
        self._thumb_token += 1
        token = self._thumb_token
        self.thumbnail_label.configure(image=None, text="Loading thumbnail...")
        threading.Thread(target=self._thumb_worker, args=(url, token), daemon=True).start()

    def _thumb_worker(self, url, token):
        try:
            response = requests.get(url, timeout=10)
            response.raise_for_status()
            img = Image.open(BytesIO(response.content)).convert("RGB")
            width, height = img.size
            ratio = min(320 / width, 180 / height)
            size = (max(1, int(width * ratio)), max(1, int(height * ratio)))
            img = img.resize(size, Image.Resampling.LANCZOS)
            self.ui(self._show_thumbnail, img, token)
        except Exception as exc:
            print(f"Thumbnail failed: {exc!r}")
            self.ui(self._thumbnail_failed, token)

    def _show_thumbnail(self, img, token):
        if token != self._thumb_token:  # a newer fetch replaced this one
            return
        self._thumb_image = ctk.CTkImage(light_image=img, dark_image=img, size=img.size)
        self.thumbnail_label.configure(image=self._thumb_image, text="")

    def _thumbnail_failed(self, token):
        if token == self._thumb_token:
            self.thumbnail_label.configure(image=None, text="No thumbnail available")

    def _clear_thumbnail(self):
        self._thumb_token += 1
        self._thumb_image = None
        self.thumbnail_label.configure(image=None, text="Thumbnail will appear here")

    # ------------------------------------- downloading --------------------------------------
    def on_download(self):
        if self.is_downloading or self.is_fetching:
            return

        if self.selected_videos:
            videos = list(self.selected_videos)
        elif self.single_video:
            videos = [self.single_video]
        else:
            messagebox.showwarning("Nothing to download", "Fetch a video or playlist first.")
            return

        ffmpeg_path = get_ffmpeg_path()
        if not ffmpeg_path:
            messagebox.showerror(
                "FFmpeg missing",
                "ffmpeg is needed to merge video and audio (MP4) and to convert audio (MP3).\n\n"
                "macOS: brew install ffmpeg\n"
                "Windows: download ffmpeg and add it to PATH\n"
                "Linux: install it with your package manager",
            )
            self.set_status("FFmpeg not found", "red")
            return

        fmt_type = self.format_var.get()
        height = None
        if fmt_type == "MP4":
            label = self.res_var.get()
            if label not in self.quality_sizes:
                messagebox.showwarning("Missing selection", "Select a quality first.")
                return
            height = int(label.rstrip("p"))
            summary = f"MP4 at {label}"
        else:
            summary = "MP3 (192 kbps)"

        if len(videos) > 1:
            question = (
                f"Download {len(videos)} videos as {summary}?\n"
                "This can take a while and use a lot of disk space."
            )
        else:
            question = f"Download as {summary}?"
        if not messagebox.askyesno("Confirm download", question):
            return

        self.downloader.reset()
        self.is_downloading = True
        self.started_at = time.time()
        self.queue_position = (0, len(videos))
        self._clear_progress()
        self.format_label.configure(text=f"Format: {summary}")
        self.download_title.configure(text="Preparing download...")
        self.pause_button.configure(text="Pause")
        self._update_buttons()
        self.set_status("Starting download...", "blue")

        threading.Thread(
            target=self._download_worker,
            args=(videos, self.download_dir, fmt_type, height, ffmpeg_path),
            daemon=True,
        ).start()

    def _download_worker(self, videos, download_dir, fmt_type, height, ffmpeg_path):
        try:
            summary = self.downloader.run_queue(
                videos,
                download_dir,
                fmt_type,
                height,
                ffmpeg_path,
                on_video_start=lambda i, n, title: self.ui(self._on_video_start, i, n, title),
                on_progress=lambda *a: self.ui(self._on_progress, *a),
                on_stage=lambda text: self.ui(self._on_stage, text),
            )
        except Exception as exc:  # e.g. the folder can't be created
            summary = {
                "total": len(videos),
                "done": 0,
                "failures": [("Download", clean_error(exc))],
                "cancelled": False,
            }
        self.ui(self._on_queue_done, summary)

    def _on_video_start(self, position, total, title):
        self.queue_position = (position, total)
        shown = title if len(title) <= 60 else title[:60] + "..."
        self.download_title.configure(text=f"Downloading: {shown}")
        self.video_progress.configure(text=f"Video {position} of {total}" if total > 1 else "")
        self.progress_bar.set(0)
        self.progress_percent.configure(text="0%")
        self.progress_details.configure(text="")
        self.set_status(f"Downloading video {position} of {total}...", "blue")

    def _on_progress(self, percent, speed, eta, done, total):
        self.progress_bar.set(max(0.0, min(1.0, percent / 100)))
        self.progress_percent.configure(text=f"{percent:.1f}%")
        parts = []
        if total:
            parts.append(f"{format_size(done)} / {format_size(total)}")
        if speed:
            parts.append(f"Speed: {format_size(speed)}/s")
        if eta:
            parts.append(f"ETA: {format_time(eta)}")
        self.progress_details.configure(text=" | ".join(parts))
        position, count = self.queue_position
        if not self.downloader.pause_event.is_set():
            if count > 1:
                self.set_status(f"Video {position}/{count}: {percent:.1f}%", "blue")
            else:
                self.set_status(f"Downloading: {percent:.1f}%", "blue")

    def _on_stage(self, text):
        self.progress_details.configure(text=text)
        self.set_status(text, "orange")

    def _on_queue_done(self, summary):
        self.is_downloading = False
        self.pause_button.configure(text="Pause")
        self._update_buttons()

        failures = summary["failures"]
        done = summary["done"]
        elapsed = format_time(time.time() - self.started_at)

        if summary["cancelled"]:
            self.set_status("Download cancelled", "red")
        elif failures and done == 0:
            self.set_status("All downloads failed", "red")
        elif failures:
            self.set_status(f"Finished with {len(failures)} failed", "orange")
        else:
            self.set_status(f"All downloads completed in {elapsed}", "green")
            self.progress_details.configure(text=f"Saved to: {self.download_dir}")

        if failures:
            lines = [f"- {title[:60]}: {message[:120]}" for title, message in failures[:5]]
            if len(failures) > 5:
                lines.append(f"...and {len(failures) - 5} more")
            messagebox.showwarning(
                "Some downloads failed",
                f"{len(failures)} of {summary['total']} failed:\n\n" + "\n".join(lines),
            )

        if done and not summary["cancelled"]:
            if messagebox.askyesno(
                "Download complete",
                f"{done} file(s) saved to:\n{self.download_dir}\n\nOpen the folder?",
            ):
                open_folder(self.download_dir)

        self.after(5000, self._clear_progress_if_idle)

    def toggle_pause(self):
        if not self.is_downloading:
            return
        pause_event = self.downloader.pause_event
        if pause_event.is_set():
            pause_event.clear()
            self.pause_button.configure(text="Pause")
            self.set_status("Download resumed", "green")
        else:
            pause_event.set()
            self.pause_button.configure(text="Resume")
            self.set_status("Download paused", "orange")

    def on_cancel(self):
        if not self.is_downloading:
            return
        if messagebox.askyesno("Cancel download", "Stop the download?"):
            self.downloader.cancel_event.set()
            self.downloader.pause_event.clear()
            self.set_status("Cancelling...", "orange")

    # -------------------------------- misc ----------------------------------
    def change_folder(self):
        folder = filedialog.askdirectory(title="Select download folder", initialdir=self.download_dir)
        if folder:
            self.download_dir = folder
            self.folder_label.configure(text=f"Save to: {os.path.basename(folder) or folder}")
            self.set_status(f"Folder changed to {folder}", "green")

    def _on_close(self):
        if self.is_downloading:
            if not messagebox.askyesno("Quit", "A download is running. Stop it and quit?"):
                return
            self.downloader.cancel_event.set()
            self.downloader.pause_event.clear()
        self.destroy()


# ------------------- Main -------------------------------------------------------------
def main():
    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("blue")
    App().mainloop()


if __name__ == "__main__":
    main()
