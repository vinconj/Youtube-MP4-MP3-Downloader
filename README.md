# YouTube Video Downloader

A desktop app for downloading YouTube videos as MP4 or audio as MP3. It has a dark GUI built with Python, CustomTkinter and yt-dlp, and it handles single videos and playlists.

![YouTube Downloader Screenshot](screenshot.png)

## Features

- Download video as MP4 at the quality you pick, up to 2160p
- Extract audio as MP3 (192 kbps)
- Playlist support: choose which videos to download from a list showing each title and duration
- Pause, resume and cancel, all of which work while a file is downloading
- Thumbnail preview and video details before you download
- Progress bar with downloaded size, speed and time remaining
- Estimated file size for the quality you select
- Choose your own download folder, with a button to open it
- Downloads run in the background, so the window never freezes

## What's new in v3.1

**Playlists**
- The selection window opens after you fetch a playlist, with Select all and Deselect all buttons.
- Files from a playlist are numbered by their position in it, for example `03 - Song title.mp4`.
- If one video fails, the app skips it, keeps going, and lists the failures when the queue finishes. Before, a single error stopped everything.
- Large playlists load much faster, because the app no longer looks up every video's formats up front.
- The quality list comes from the first video you selected and is applied to the rest as a height limit, so a format that exists for one video can't break the others.

**Controls**
- Pause and Cancel now act on the current download within a second or so. Before, Pause only took effect between videos and Cancel didn't stop the file in progress.
- Closing the window during a download asks first, then stops it cleanly.

**Window and layout**
- The form scrolls, and the status bar and footer stay pinned to the bottom, so nothing is cut off on a small screen.
- The window opens smaller on short screens, and the minimum size is lower.

**Other fixes**
- "Open playlist if the link has one" now does what it says. With it off, a link like `watch?v=...&list=...` downloads only that video.
- A link pasted twice into the URL box is cleaned up when you press Fetch.
- The URL check looks at the actual host, so `example.com/?q=youtube.com` is rejected.
- MP3 downloads now check for FFmpeg too. Before, only MP4 did.
- Progress, speed and time remaining are calculated from real byte counts instead of parsed text.
- Emojis are gone from buttons and messages. Some Tk builds fail on them.

**Under the hood**
- All yt-dlp logic now lives in a `Downloader` class with no GUI code in it. The window is a separate `App` class, and the file runs through a `main()` function.

## Requirements

- A recent Python 3 (3.10 or newer is a safe choice, since current yt-dlp releases no longer support older versions)
- FFmpeg
- These Python packages, installed from `requirements.txt`: `customtkinter`, `yt-dlp`, `Pillow`, `requests`

### Installing FFmpeg

FFmpeg merges the video and audio streams for MP4 and converts audio to MP3. The app won't download without it.

**macOS**

```bash
brew install ffmpeg
```

**Windows**

1. Download FFmpeg from [ffmpeg.org/download.html](https://ffmpeg.org/download.html).
2. Extract the archive.
3. Add its `bin` folder to your system PATH.
4. Open a new terminal and check that `ffmpeg -version` works.

**Linux**

```bash
sudo apt install ffmpeg python3-tk
```

The `python3-tk` package provides tkinter, which some Linux distributions don't install with Python.

## Setup

Create and activate a virtual environment, then install the packages:

```bash
python3 -m venv venv
source venv/bin/activate        # On Windows: venv\Scripts\activate
pip install -r requirements.txt
```

You can name the environment anything. For example, `python3 -m venv ytenv` creates one called `ytenv`, and you would activate it with `source ytenv/bin/activate`.

## Running the app

```bash
python youtube_downloader.py
```

## How to use it

1. Paste a YouTube link into the URL box and press Fetch info (or Enter).
2. For a single video, pick MP4 or MP3. For MP4, pick a quality.
3. For a playlist, choose the videos in the window that opens and press Confirm.
4. Press DOWNLOAD and confirm. Use Pause or Cancel whenever you need to.
5. When it finishes, the app offers to open the download folder.

If you paste a link to a video that is part of a playlist and want the whole playlist, tick "Open playlist if the link has one" before you fetch.

## Troubleshooting

**Downloads suddenly fail with errors.** YouTube changes often and older yt-dlp versions stop working. Update it:

```bash
pip install -U yt-dlp
```

**"FFmpeg missing" message.** FFmpeg isn't on your PATH. Install it as described above, then restart the app so it picks up the change.

**`No module named tkinter` or `_tkinter`.** On Linux, install `python3-tk`. On macOS with Homebrew Python, run `brew install python-tk`.

**A paused download fails after a long wait.** The server can drop an idle connection. yt-dlp retries automatically, but for a long break it can be quicker to cancel and start again.

**Cancelled downloads leave `.part` files.** These are partial downloads in your download folder. You can delete them.

## Project files

- `youtube_downloader.py`: the whole app. `Downloader` handles yt-dlp, `App` is the window.
- `requirements.txt`: Python dependencies.
