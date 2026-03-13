import yt_dlp
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
import threading
import os
import subprocess
import sys
import time
import shutil
import requests
from PIL import Image, ImageTk
from io import BytesIO
import json

DOWNLOAD_DIR = os.path.join(os.path.expanduser("~"), "Downloads")
format_map = {}
is_downloading = False
download_paused = False
current_download_info = {}
current_thumbnail_url = ""
thumbnail_image = None
playlist_videos = []  # List to store playlist videos info
selected_videos = []  # List of indices to download
download_queue = []   # Queue of videos to download
current_video_index = 0

# ---------------- UTILITIES ----------------
def ensure_dir():
    os.makedirs(DOWNLOAD_DIR, exist_ok=True)

def get_ffmpeg_path():
    """Return ffmpeg path if available, else None."""
    ffmpeg_name = "ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"
    return shutil.which(ffmpeg_name)

def open_download_folder():
    try:
        if os.path.exists(DOWNLOAD_DIR):
            if sys.platform == "darwin":
                subprocess.run(["open", DOWNLOAD_DIR], check=False)
            elif sys.platform == "win32":
                subprocess.run(["explorer", DOWNLOAD_DIR], check=False)
            else:
                subprocess.run(["xdg-open", DOWNLOAD_DIR], check=False)
        else:
            messagebox.showinfo("Info", "Download folder doesn't exist yet.")
    except Exception as e:
        print(f"Error opening folder: {e}")

def format_size(bytes_):
    if not bytes_:
        return "Unknown"
    try:
        bytes_ = float(bytes_)
        for unit in ("B", "KB", "MB", "GB"):
            if bytes_ < 1024:
                return f"{bytes_:.2f} {unit}"
            bytes_ /= 1024
        return f"{bytes_:.2f} TB"
    except:
        return "Unknown"

def format_time(seconds):
    if not seconds:
        return "Unknown"
    try:
        seconds = int(seconds)
        h = seconds // 3600
        m = (seconds % 3600) // 60
        s = seconds % 60
        if h > 0:
            return f"{h}:{m:02d}:{s:02d}"
        return f"{m}:{s:02d}"
    except:
        return "Unknown"

def update_status(text, color="black"):
    try:
        status_label.config(text=text, fg=color)
        root.update_idletasks()
    except:
        pass

def update_progress_with_label(percent, speed="", eta="", downloaded="", total=""):
    try:
        progress_bar["value"] = percent
        progress_percent.config(text=f"{percent:.1f}%")
        details = []
        if downloaded and total:
            details.append(f"{downloaded} / {total}")
        if speed:
            details.append(f"Speed: {speed}")
        if eta:
            details.append(f"ETA: {eta}")
        progress_details.config(text=" | ".join(details))
        root.update_idletasks()
    except:
        pass

def update_download_info(title="", size="", current_video="", total_videos=""):
    try:
        if title:
            download_title.config(text=f"Downloading: {title[:60]}{'...' if len(title) > 60 else ''}")
        if size:
            total_size_label.config(text=f"Total size: {size}")
        if current_video and total_videos:
            video_progress.config(text=f"Video {current_video} of {total_videos}")
    except:
        pass

def clear_download_info():
    try:
        download_title.config(text="")
        total_size_label.config(text="")
        progress_details.config(text="")
        progress_bar["value"] = 0
        progress_percent.config(text="0%")
        video_progress.config(text="")
    except:
        pass

# ---------------- THUMBNAIL HANDLING ----------------
def load_thumbnail(url):
    """Load thumbnail from URL and display it"""
    global thumbnail_image, current_thumbnail_url
    
    if not url or url == current_thumbnail_url:
        return
    
    try:
        # Clear current thumbnail
        thumbnail_label.config(image="", text="Loading thumbnail...")
        
        # Download thumbnail
        response = requests.get(url, timeout=10)
        response.raise_for_status()
        
        # Open and resize image
        img = Image.open(BytesIO(response.content))
        
        # Resize to fit the thumbnail frame
        max_width = 320
        max_height = 180
        
        # Calculate new size maintaining aspect ratio
        width, height = img.size
        ratio = min(max_width/width, max_height/height)
        new_size = (int(width * ratio), int(height * ratio))
        
        img = img.resize(new_size, Image.Resampling.LANCZOS)
        
        # Convert to PhotoImage
        thumbnail_image = ImageTk.PhotoImage(img)
        
        # Update label
        thumbnail_label.config(image=thumbnail_image, text="")
        thumbnail_label.image = thumbnail_image
        
        current_thumbnail_url = url
        
    except Exception as e:
        print(f"Error loading thumbnail: {e}")
        thumbnail_label.config(image="", text="No thumbnail available")

def clear_thumbnail():
    """Clear the thumbnail display"""
    global thumbnail_image, current_thumbnail_url
    thumbnail_image = None
    current_thumbnail_url = ""
    thumbnail_label.config(image="", text="Thumbnail will appear here")

# ---------------- FETCH INFO ----------------
def fetch_info_thread():
    url = url_entry.get().strip()
    if not url:
        update_status("❌ Please enter a URL", "red")
        return
    
    if "youtube.com" not in url and "youtu.be" not in url:
        update_status("❌ Please enter a valid YouTube URL", "red")
        return
    
    fetch_button.config(state="disabled")
    update_status("🔍 Fetching video info...", "blue")
    clear_download_info()
    clear_thumbnail()
    
    # Clear playlist selection window if it exists
    if hasattr(root, 'playlist_window') and root.playlist_window:
        try:
            root.playlist_window.destroy()
        except:
            pass
    
    threading.Thread(target=fetch_info, daemon=True).start()

def fetch_info():
    global playlist_videos, selected_videos
    
    url = url_entry.get().strip()
    ydl_opts = {
        "quiet": True,
        "skip_download": True,
        "no_warnings": True,
        "extract_flat": False,
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
        
        if not info:
            raise Exception("No information retrieved")
        
        is_playlist = 'entries' in info
        entries = info.get('entries', [])
        
        if is_playlist and entries:
            # Store playlist videos
            playlist_videos = []
            for i, entry in enumerate(entries):
                if entry:  # Some entries might be None
                    playlist_videos.append({
                        'index': i + 1,
                        'title': entry.get('title', f'Video {i+1}'),
                        'duration': entry.get('duration', 0),
                        'url': entry.get('webpage_url', ''),
                        'thumbnail': entry.get('thumbnail', '')
                    })
            
            # Show playlist selection dialog
            root.after(0, show_playlist_selection, info)
            
        else:
            # Single video handling
            if entries:
                info = entries[0]
            
            formats = {}
            best_quality = None
            best_height = 0
            
            for f in info.get("formats", []):
                if f.get("vcodec") != "none" and f.get("height"):
                    height = f.get("height", 0)
                    if height <= 2160:
                        res = f"{height}p"
                        size = f.get("filesize") or f.get("filesize_approx") or 0
                        format_note = f.get("format_note", "")
                        if format_note:
                            res = f"{height}p ({format_note})"
                        formats[res] = (f["format_id"], size)
                        if height > best_height:
                            best_height = height
                            best_quality = res
            
            if not formats:
                update_status("❌ No video formats found", "red")
                fetch_button.config(state="normal")
                return
            
            format_map.clear()
            for res, data in formats.items():
                format_map[res] = data
            
            def get_height(res):
                try:
                    return int(res.split('p')[0])
                except:
                    return 0
            
            sorted_res = sorted(format_map.keys(), key=get_height, reverse=True)
            
            def update_ui():
                # Update quality combobox
                res_menu["values"] = sorted_res
                if best_quality and best_quality in sorted_res:
                    res_menu.current(sorted_res.index(best_quality))
                    update_size_label()
                
                # Update video info
                title = info.get('title', 'Unknown Title')
                title_label.config(text=f"Title: {title[:80]}{'...' if len(title) > 80 else ''}")
                duration = info.get('duration', 0)
                duration_label.config(text=f"Duration: {format_time(duration)}")
                
                # Load thumbnail
                thumbnail_url = info.get('thumbnail', '')
                if thumbnail_url:
                    threading.Thread(target=load_thumbnail, args=(thumbnail_url,), daemon=True).start()
                
                # Enable format selection
                format_type_menu.config(state="readonly")
                if format_var.get() == "MP3":
                    format_var.set("MP4")
                    res_menu.config(state="readonly")
                else:
                    res_menu.config(state="readonly")
                
                update_status("✅ Ready to download", "green")
                fetch_button.config(state="normal")
            
            root.after(0, update_ui)
        
    except Exception as e:
        error_msg = str(e)
        root.after(0, lambda: messagebox.showerror("Error", f"Failed to fetch info:\n{error_msg}"))
        update_status("❌ Failed to fetch info", "red")
        fetch_button.config(state="normal")

def show_playlist_selection(info):
    """Show playlist selection window"""
    global playlist_videos, selected_videos
    
    playlist_window = tk.Toplevel(root)
    playlist_window.title("Select Videos to Download")
    playlist_window.geometry("700x500")
    playlist_window.transient(root)
    playlist_window.grab_set()
    
    # Store reference
    root.playlist_window = playlist_window
    
    # Playlist info
    info_frame = ttk.Frame(playlist_window, padding="10")
    info_frame.pack(fill=tk.X)
    
    playlist_title = info.get('title', 'Unknown Playlist')
    ttk.Label(info_frame, text=f"Playlist: {playlist_title}", font=("Arial", 12, "bold")).pack(anchor=tk.W)
    ttk.Label(info_frame, text=f"Total videos: {len(playlist_videos)}", font=("Arial", 10)).pack(anchor=tk.W)
    
    # Selection controls
    control_frame = ttk.Frame(playlist_window, padding="10")
    control_frame.pack(fill=tk.X)
    
    ttk.Button(control_frame, text="Select All", 
               command=lambda: select_all_videos(video_listbox)).pack(side=tk.LEFT, padx=5)
    ttk.Button(control_frame, text="Deselect All", 
               command=lambda: deselect_all_videos(video_listbox)).pack(side=tk.LEFT, padx=5)
    
    # Video list with checkboxes
    list_frame = ttk.Frame(playlist_window, padding="10")
    list_frame.pack(fill=tk.BOTH, expand=True)
    
    # Create scrollbar
    scrollbar = ttk.Scrollbar(list_frame)
    scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
    
    # Create listbox with checkboxes
    video_listbox = tk.Listbox(list_frame, selectmode=tk.MULTIPLE, 
                               yscrollcommand=scrollbar.set,
                               font=("Arial", 10),
                               height=20)
    video_listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
    
    scrollbar.config(command=video_listbox.yview)
    
    # Populate listbox
    for i, video in enumerate(playlist_videos):
        duration_str = format_time(video['duration'])
        display_text = f"{i+1}. {video['title'][:70]} [{duration_str}]"
        video_listbox.insert(tk.END, display_text)
    
    # Select all by default
    video_listbox.selection_set(0, tk.END)
    
    # Bottom buttons
    button_frame = ttk.Frame(playlist_window, padding="10")
    button_frame.pack(fill=tk.X)
    
    def confirm_selection():
        """Confirm selected videos and show info for first video"""
        selected_indices = video_listbox.curselection()
        if not selected_indices:
            messagebox.showwarning("No Selection", "Please select at least one video to download.")
            return
        
        global selected_videos
        selected_videos = list(selected_indices)
        
        # Show info for the first selected video
        first_video = playlist_videos[selected_indices[0]]
        
        # Update main window with playlist info
        title_label.config(text=f"Playlist: {playlist_title[:70]}... | {len(selected_indices)} videos selected")
        duration_label.config(text=f"Total videos: {len(playlist_videos)} | Selected: {len(selected_indices)}")
        
        # Load thumbnail of first selected video
        if first_video.get('thumbnail'):
            threading.Thread(target=load_thumbnail, args=(first_video['thumbnail'],), daemon=True).start()
        
        # Get formats from first video
        fetch_formats_for_selection(first_video['url'])
        
        playlist_window.destroy()
        update_status(f"✅ {len(selected_indices)} videos selected", "green")
    
    ttk.Button(button_frame, text="Cancel", 
               command=playlist_window.destroy).pack(side=tk.RIGHT, padx=5)
    ttk.Button(button_frame, text="Confirm Selection", 
               command=confirm_selection).pack(side=tk.RIGHT, padx=5)

def select_all_videos(listbox):
    listbox.selection_set(0, tk.END)

def deselect_all_videos(listbox):
    listbox.selection_clear(0, tk.END)

def fetch_formats_for_selection(video_url):
    """Fetch formats for the first selected video to show quality options"""
    ydl_opts = {
        "quiet": True,
        "skip_download": True,
        "no_warnings": True,
    }
    
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(video_url, download=False)
        
        formats = {}
        best_quality = None
        best_height = 0
        
        for f in info.get("formats", []):
            if f.get("vcodec") != "none" and f.get("height"):
                height = f.get("height", 0)
                if height <= 2160:
                    res = f"{height}p"
                    size = f.get("filesize") or f.get("filesize_approx") or 0
                    format_note = f.get("format_note", "")
                    if format_note:
                        res = f"{height}p ({format_note})"
                    formats[res] = (f["format_id"], size)
                    if height > best_height:
                        best_height = height
                        best_quality = res
        
        if formats:
            format_map.clear()
            for res, data in formats.items():
                format_map[res] = data
            
            def get_height(res):
                try:
                    return int(res.split('p')[0])
                except:
                    return 0
            
            sorted_res = sorted(format_map.keys(), key=get_height, reverse=True)
            
            def update_ui():
                res_menu["values"] = sorted_res
                if best_quality and best_quality in sorted_res:
                    res_menu.current(sorted_res.index(best_quality))
                    update_size_label()
                
                # Enable format selection
                format_type_menu.config(state="readonly")
                if format_var.get() == "MP3":
                    format_var.set("MP4")
                    res_menu.config(state="readonly")
                else:
                    res_menu.config(state="readonly")
                
                fetch_button.config(state="normal")
            
            root.after(0, update_ui)
            
    except Exception as e:
        print(f"Error fetching formats: {e}")
        root.after(0, lambda: messagebox.showerror("Error", "Failed to fetch video formats"))
        fetch_button.config(state="normal")

def update_size_label():
    """Update size label based on selected format and quality"""
    try:
        selected_format = format_var.get()
        
        if selected_format == "MP3":
            size_label.config(text="Estimated size: 3-10 MB per video (audio)")
        else:
            res = res_var.get()
            if res and res in format_map:
                size = format_size(format_map[res][1])
                size_label.config(text=f"Estimated size per video: {size}")
            else:
                size_label.config(text="Estimated size per video: —")
    except:
        pass

def on_format_change(*args):
    """Handle format selection change"""
    selected_format = format_var.get()
    
    if selected_format == "MP3":
        res_menu.config(state="disabled")
        res_var.set("")
        size_label.config(text="Estimated size: 3-10 MB per video (audio)")
    else:
        res_menu.config(state="readonly")
        if not res_var.get() and res_menu['values']:
            res_menu.current(0)
        update_size_label()

# ---------------- DOWNLOAD ----------------
def toggle_pause():
    """Toggle pause/resume download"""
    global download_paused
    download_paused = not download_paused
    if download_paused:
        pause_button.config(text="▶ Resume")
        update_status("⏸ Download paused", "orange")
    else:
        pause_button.config(text="⏸ Pause")
        update_status("▶ Download resumed", "green")

def start_download():
    global is_downloading, current_download_info, download_queue, current_video_index, download_paused
    
    if is_downloading:
        messagebox.showwarning("Already Downloading", "Please wait for the current download to complete.")
        return
    
    # Check if it's a playlist download with selection
    if selected_videos:
        # Prepare download queue
        download_queue = [playlist_videos[i] for i in selected_videos]
        current_video_index = 0
        
        # Ask for confirmation
        if not messagebox.askyesno("Confirm Playlist Download", 
                                  f"This will download {len(download_queue)} selected videos.\n"
                                  f"This may take a long time and use significant storage.\n\n"
                                  f"Continue?"):
            return
    else:
        # Single video download
        download_queue = [{'title': title_label.cget('text').replace('Title: ', '')}]
        current_video_index = 0
    
    # Get selected format
    selected_format = format_var.get()
    
    if selected_format == "MP4":
        # Check ffmpeg for MP4 downloads
        ffmpeg_path = get_ffmpeg_path()
        if not ffmpeg_path:
            messagebox.showerror(
                "FFmpeg Missing",
                "⚠ ffmpeg is required to merge audio and video streams.\n\n"
                "macOS: Install via Homebrew → brew install ffmpeg\n"
                "Windows: Download ffmpeg.exe and add to PATH\n\n"
                "The download cannot proceed until ffmpeg is available."
            )
            update_status("❌ FFmpeg not found", "red")
            return
        yt_dlp.utils.DEFAULT_FFMPEG_LOCATION = ffmpeg_path
        
        # Check resolution selection for MP4
        res = res_var.get()
        if not res or res not in format_map:
            messagebox.showwarning("Missing selection", "Please select a resolution first")
            return
        quality = res
        format_id = format_map[res][0]
        estimated_size = format_size(format_map[res][1])
    else:
        # MP3 download
        quality = "MP3"
        format_id = "bestaudio"
        estimated_size = "3-10 MB per video"
    
    url = url_entry.get().strip()
    if not url and not selected_videos:
        messagebox.showwarning("Missing URL", "Please enter a YouTube URL")
        return
    
    if not messagebox.askyesno("Confirm Download", 
                              f"Download as {selected_format}?\nEstimated size: {estimated_size}"):
        return
    
    is_downloading = True
    download_paused = False
    current_download_info = {
        'start_time': time.time(),
        'format': selected_format,
        'quality': quality,
        'format_id': format_id,
        'total_videos': len(download_queue)
    }
    
    download_button.config(state="disabled")
    fetch_button.config(state="disabled")
    pause_button.config(state="normal")
    
    clear_download_info()
    download_title.config(text=f"Preparing {selected_format.lower()} download...")
    update_status(f"⏳ Starting {selected_format} download...", "blue")
    
    # Start downloading first video
    threading.Thread(
        target=download_media_queue,
        daemon=True
    ).start()

def download_media_queue():
    """Download videos from queue one by one"""
    global is_downloading, download_paused, current_video_index
    
    for idx, video in enumerate(download_queue):
        current_video_index = idx + 1
        
        # Check if paused
        while download_paused:
            time.sleep(1)
            if not is_downloading:  # Check if download was cancelled
                return
        
        video_url = video.get('url', url_entry.get().strip())
        video_title = video.get('title', f'Video {idx+1}')
        
        root.after(0, lambda: update_download_info(
            title=video_title,
            size=f"{current_download_info.get('quality', 'MP4')}",
            current_video=str(current_video_index),
            total_videos=str(current_download_info['total_videos'])
        ))
        
        root.after(0, lambda: update_status(f"⏳ Downloading video {current_video_index} of {current_download_info['total_videos']}...", "blue"))
        
        # Download current video
        success = download_single_video(video_url, current_download_info['format_id'], 
                                       current_download_info['quality'], 
                                       current_download_info['format'])
        
        if not success:
            # Ask if user wants to continue with remaining videos
            def ask_continue():
                if messagebox.askyesno("Download Error", 
                                      f"Failed to download video {current_video_index}. Continue with remaining videos?"):
                    continue_download = True
                else:
                    continue_download = False
                    global is_downloading
                    is_downloading = False
            
            continue_download = False
            root.after(0, ask_continue)
            root.after(0, root.wait_variable, continue_download)
            
            if not continue_download:
                break
        
        # Short pause between videos
        time.sleep(2)
    
    # All downloads complete
    if is_downloading:
        elapsed_time = time.time() - current_download_info.get('start_time', time.time())
        root.after(0, lambda: update_status(f"✅ All downloads completed in {format_time(elapsed_time)}", "green"))
        root.after(0, lambda: progress_details.config(text=f"Saved to: {DOWNLOAD_DIR}"))
        root.after(500, open_after_complete)
    
    # Reset download state
    is_downloading = False
    download_paused = False
    root.after(0, lambda: download_button.config(state="normal"))
    root.after(0, lambda: fetch_button.config(state="normal"))
    root.after(0, lambda: pause_button.config(state="disabled"))
    root.after(5000, clear_download_info)

def download_single_video(url, fmt, quality, format_type):
    """Download a single video"""
    ensure_dir()
    
    if format_type == "MP4":
        ydl_opts = {
            "format": f"{fmt}+bestaudio/best",
            "merge_output_format": "mp4",
            "outtmpl": os.path.join(DOWNLOAD_DIR, "%(title)s.%(ext)s"),
            "progress_hooks": [progress_hook],
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,  # Always download single video
            "continuedl": True,
            "retries": 10,
            "fragment_retries": 10,
            "skip_unavailable_fragments": True,
        }
    else:
        ydl_opts = {
            "format": "bestaudio/best",
            "outtmpl": os.path.join(DOWNLOAD_DIR, "%(title)s.%(ext)s"),
            "progress_hooks": [progress_hook],
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "postprocessors": [{
                'key': 'FFmpegExtractAudio',
                'preferredcodec': 'mp3',
                'preferredquality': '192',
            }],
            "postprocessor_args": [
                '-ar', '44100',
                '-ac', '2',
                '-b:a', '192k'
            ],
            "continuedl": True,
            "retries": 10,
            "fragment_retries": 10,
            "skip_unavailable_fragments": True,
        }
    
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([url])
        return True
    except Exception as e:
        print(f"Error downloading video: {e}")
        return False

def progress_hook(d):
    if d["status"] == "downloading":
        percent = 0
        try:
            percent_str = d.get("_percent_str", "0%").strip().replace("%", "").replace(",", "")
            percent = float(percent_str) if percent_str.replace('.', '', 1).isdigit() else 0
        except:
            pass
        
        downloaded = d.get("_downloaded_bytes_str", "")
        total = d.get("_total_bytes_str", "")
        speed = d.get("_speed_str", "N/A")
        eta = d.get("_eta_str", "")
        if eta.isdigit():
            eta = format_time(int(eta))
        
        root.after(0, lambda: update_progress_with_label(percent, speed=speed, eta=eta, downloaded=downloaded, total=total))
        
        # Update status with video progress if in playlist
        if current_download_info.get('total_videos', 1) > 1:
            root.after(0, lambda: update_status(
                f"⬇ Video {current_video_index}/{current_download_info['total_videos']} - {percent:.1f}%", "blue"))
        else:
            root.after(0, lambda: update_status(f"⬇ Downloading... {percent:.1f}%", "blue"))
    
    elif d["status"] == "finished":
        root.after(0, lambda: update_status("🔄 Processing...", "orange"))
        format_type = current_download_info.get('format', 'MP4')
        if format_type == "MP4":
            root.after(0, lambda: progress_details.config(text="Merging audio and video streams..."))
        else:
            root.after(0, lambda: progress_details.config(text="Converting to MP3..."))

def open_after_complete():
    if messagebox.askyesno("Download Complete", f"Files saved to:\n{DOWNLOAD_DIR}\n\nOpen download folder?"):
        open_download_folder()

def change_download_folder():
    global DOWNLOAD_DIR
    folder = filedialog.askdirectory(title="Select Download Folder", initialdir=DOWNLOAD_DIR)
    if folder:
        DOWNLOAD_DIR = folder
        ensure_dir()
        folder_label.config(text=f"Save to: {os.path.basename(DOWNLOAD_DIR)}")
        update_status(f"✅ Folder changed to: {DOWNLOAD_DIR}", "green")

def cancel_download():
    """Cancel the current download"""
    global is_downloading, download_paused
    if is_downloading:
        if messagebox.askyesno("Cancel Download", "Are you sure you want to cancel the download?"):
            is_downloading = False
            download_paused = False
            update_status("❌ Download cancelled", "red")
            download_button.config(state="normal")
            fetch_button.config(state="normal")
            pause_button.config(state="disabled", text="⏸ Pause")
            clear_download_info()

# ---------------- GUI ----------------
root = tk.Tk()
root.title("YouTube Video Downloader")
root.geometry("1000x800")  # Increased height for new controls
root.resizable(True, True)

style = ttk.Style()
style.theme_use('clam')
style.configure("Title.TLabel", font=("Arial", 11, "bold"))

main_frame = ttk.Frame(root, padding="20")
main_frame.pack(fill=tk.BOTH, expand=True)

# Create a main container with two columns
main_container = ttk.Frame(main_frame)
main_container.pack(fill=tk.BOTH, expand=True, pady=(0,10))

# Left column for controls
left_column = ttk.Frame(main_container)
left_column.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0,20))

# Right column for thumbnail
right_column = ttk.Frame(main_container, width=340)
right_column.pack(side=tk.RIGHT, fill=tk.Y, expand=False)
right_column.pack_propagate(False)

# URL input
url_frame = ttk.Frame(left_column)
url_frame.pack(fill=tk.X, pady=(0,10))
ttk.Label(url_frame, text="YouTube URL:", style="Title.TLabel").pack(anchor=tk.W)
url_entry = ttk.Entry(url_frame, width=60, font=("Arial",10))
url_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0,10))
fetch_button = ttk.Button(url_frame, text="🔍 Fetch Info", command=fetch_info_thread)
fetch_button.pack(side=tk.RIGHT)

# Options
options_frame = ttk.Frame(left_column)
options_frame.pack(fill=tk.X, pady=10)
playlist_var = tk.BooleanVar()
ttk.Checkbutton(options_frame,text="Download playlist",variable=playlist_var).pack(side=tk.LEFT,padx=(0,20))
folder_button = ttk.Button(options_frame,text="📁 Change Folder",command=change_download_folder,width=15)
folder_button.pack(side=tk.LEFT)
folder_label = ttk.Label(options_frame,text=f"Save to: {os.path.basename(DOWNLOAD_DIR)}", font=("Arial",9))
folder_label.pack(side=tk.LEFT,padx=10)

# Video info
info_frame = ttk.LabelFrame(left_column,text="Video Information", padding="10")
info_frame.pack(fill=tk.X, pady=10)
title_label = ttk.Label(info_frame,text="Title: —",wraplength=600,font=("Arial",9))
title_label.pack(anchor=tk.W)
duration_label = ttk.Label(info_frame,text="Duration: —",font=("Arial",9))
duration_label.pack(anchor=tk.W, pady=(5,0))

# Format and Quality selection
format_frame = ttk.LabelFrame(left_column,text="Download Settings",padding="10")
format_frame.pack(fill=tk.X, pady=10)

# Format selection row
format_row = ttk.Frame(format_frame)
format_row.pack(fill=tk.X, pady=(0,10))
ttk.Label(format_row,text="Format:",font=("Arial",10)).pack(side=tk.LEFT)
format_var = tk.StringVar(value="MP4")
format_type_menu = ttk.Combobox(format_row, textvariable=format_var, values=["MP4", "MP3"], state="readonly", width=10, font=("Arial",10))
format_type_menu.pack(side=tk.LEFT, padx=(10,20))
format_var.trace("w", on_format_change)

# Quality selection row
quality_row = ttk.Frame(format_frame)
quality_row.pack(fill=tk.X)
ttk.Label(quality_row,text="Quality:",font=("Arial",10)).pack(side=tk.LEFT)
res_var = tk.StringVar()
res_menu = ttk.Combobox(quality_row,textvariable=res_var,state="disabled",width=40,font=("Arial",10))
res_menu.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(10,10))
res_menu.bind("<<ComboboxSelected>>", lambda e: update_size_label())
size_label = ttk.Label(format_frame,text="Estimated size per video: —",font=("Arial",9))
size_label.pack(anchor=tk.W, pady=(5,0))

# Download button and controls
download_control_frame = ttk.Frame(left_column)
download_control_frame.pack(fill=tk.X, pady=20)

download_button = ttk.Button(download_control_frame, text="⬇ DOWNLOAD", command=start_download, style="Accent.TButton")
download_button.pack(side=tk.LEFT, padx=(0,10))

pause_button = ttk.Button(download_control_frame, text="⏸ Pause", command=toggle_pause, state="disabled")
pause_button.pack(side=tk.LEFT, padx=5)

cancel_button = ttk.Button(download_control_frame, text="✖ Cancel", command=cancel_download)
cancel_button.pack(side=tk.LEFT, padx=5)

# Download info
download_info_frame = ttk.LabelFrame(left_column,text="Download Progress",padding="15")
download_info_frame.pack(fill=tk.X,pady=10)

# Video progress indicator
video_progress = ttk.Label(download_info_frame, text="", font=("Arial", 9, "italic"))
video_progress.pack(anchor=tk.W)

download_title = ttk.Label(download_info_frame,text="",font=("Arial",10,"bold"),wraplength=600)
download_title.pack(anchor=tk.W)
total_size_label = ttk.Label(download_info_frame,text="",font=("Arial",9))
total_size_label.pack(anchor=tk.W,pady=(5,0))
progress_frame = ttk.Frame(download_info_frame)
progress_frame.pack(fill=tk.X,pady=10)
progress_bar = ttk.Progressbar(progress_frame,length=600,maximum=100,mode='determinate')
progress_bar.pack(side=tk.LEFT,fill=tk.X,expand=True)
progress_percent = ttk.Label(progress_frame,text="0%",width=5,font=("Arial",10,"bold"))
progress_percent.pack(side=tk.RIGHT,padx=(10,0))
progress_details = ttk.Label(download_info_frame,text="",font=("Arial",9),wraplength=600)
progress_details.pack(anchor=tk.W,pady=(5,0))

# Status label
status_label = ttk.Label(left_column,text="Ready",relief=tk.SUNKEN,anchor=tk.W,padding=(10,5),font=("Arial",10))
status_label.pack(fill=tk.X,pady=(10,5))

# Thumbnail display in right column
thumbnail_frame = ttk.LabelFrame(right_column, text="Video Thumbnail", padding="10")
thumbnail_frame.pack(fill=tk.BOTH, expand=True)

thumbnail_label = ttk.Label(thumbnail_frame, text="Thumbnail will appear here", 
                           relief=tk.SUNKEN, background="white", anchor=tk.CENTER)
thumbnail_label.pack(fill=tk.BOTH, expand=True)

# Thumbnail info label
thumbnail_info = ttk.Label(thumbnail_frame, text="Thumbnail loads after fetching video info", 
                          font=("Arial", 8), foreground="gray")
thumbnail_info.pack(pady=(5,0))

# Footer
footer_frame = ttk.Frame(main_frame)
footer_frame.pack(side=tk.BOTTOM,fill=tk.X)
ttk.Label(footer_frame,text="YouTube Downloader v3.0 - Playlist Selection & Pause/Resume",font=("Arial",8)).pack(side=tk.LEFT)
ttk.Button(footer_frame,text="📂 Open Downloads",command=open_download_folder,width=15).pack(side=tk.RIGHT)

style.configure("Accent.TButton", font=("Arial",12,"bold"), padding=10)

root.bind('<Return>', lambda e: fetch_info_thread())
ensure_dir()
url_entry.focus_set()
url_entry.select_range(0, tk.END)
root.mainloop()