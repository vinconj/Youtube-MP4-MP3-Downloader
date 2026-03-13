# YouTube Video Downloader

A feature-rich YouTube downloader with a clean GUI interface built with Python and tkinter. Download videos in MP4 format or extract audio as MP3 with thumbnail preview support.

![YouTube Downloader Screenshot](screenshot.png)

## Features

- 🎥 Download YouTube videos in MP4 format (various qualities)
- 🎵 Extract audio as MP3 (192kbps quality)
- 📋 Playlist download support with confirmation
- 🖼️ Video thumbnail preview
- 📊 Real-time download progress with speed and ETA
- 📁 Custom download folder selection
- 🔍 Automatic video information fetching
- 💾 Estimated file size display
- 🚀 Multi-threaded downloading (no UI freeze)
- 📂 One-click access to download folder

## Key enhancements added:

1. Playlist Video Selection:

- When you fetch a playlist, a new window opens showing all videos with checkboxes

- You can select/deselect individual videos to download

- "Select All" and "Deselect All" buttons for convenience

- Shows video titles and durations for easy selection

- Pause/Resume Functionality:

- Added Pause/Resume button that appears during downloads

- Click to pause the current download, click again to resume

- Status indicator shows when download is paused

2. Queue Management:

- Downloads selected videos in sequence

- Shows current video number (e.g., "Video 3 of 10")

- Progress bar shows progress for current video

- If a video fails, asks if you want to continue with remaining videos

3. Cancel Option:

- Added Cancel button to stop the entire download process

- Confirmation dialog before cancellation

4. Enhanced Progress Display:

- Shows which video is currently downloading in playlist mode

- Better status messages for queue progress

- Estimated size per video for better planning

## Prerequisites

### Python 3.7 or higher
The application requires Python 3.7+ and the following dependencies:
- yt-dlp (YouTube downloading engine)
- Pillow (thumbnail image processing)
- requests (thumbnail downloading)

### FFmpeg (Required)
FFmpeg is essential for:
- Merging video and audio streams for MP4 downloads
- Converting audio to MP3 format

#### Installing FFmpeg:

**Windows:**
1. Download FFmpeg from [https://ffmpeg.org/download.html](https://ffmpeg.org/download.html)
2. Extract the archive
3. Add the `bin` folder to your system PATH
4. Or simply place `ffmpeg.exe` in the same directory as the script

**macOS:**
```bash
brew install ffmpeg

### Create virtual environment
python3 -m venv venv
#e.g python3 -m venv (name of your environment you want) - python3 -m venv ytenv

### Activate virtual environment
source venv/bin/activate  # On Windows: venv\Scripts\activate

## Install requirements
pip install -r requirements.txt

## Run the application
python youtube_downloader.py