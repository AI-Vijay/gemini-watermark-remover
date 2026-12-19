# Gemini Watermark Remover

Gemini Watermark Remover is a Python desktop app for removing the visible Gemini sparkle from photos and videos. It runs locally, lets you preview the repair, and saves a separate copy so the original stays intact.

## Run on Ubuntu

Tested with Python 3.12. FFmpeg provides `ffprobe` and the `libx264` encoder for video processing.

```sh
sudo apt install git python3-venv ffmpeg
git clone https://github.com/AI-Vijay/gemini-watermark-remover.git
cd gemini-watermark-remover
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python app.py
```

## Use the app

1. Choose a photo or video, or drag one file into the window.
2. Check the outlined sparkle and the magnified **Before** and **After** views. To change it, drag a tight box around the mark on the original. Include a couple of pixels of background around its edges.
3. Choose **Preview** to inspect the full picture. For video, drag the timeline to check several frames. **Auto** searches the current frame again.
4. Choose **Remove watermark**. The app saves a separate `-clean.png` or `-clean.mp4` next to the source. Click the folder under **Save copy to** to choose another destination. If the name already exists, the app adds a number.

Everything runs locally. To change the magnification, scroll on the picture. Middle-drag to pan and double-click to fit. **Ctrl+O** opens a file, **Ctrl+0** resets zoom and **Ctrl+S** saves the repair.

## What to expect

Automatic detection looks for a visible light four-point sparkle near the lower-right corner. **Draw box** can cover other fixed marks. The repair estimates the missing colors from the surrounding pixels. Complex textures can look soft. One area is applied throughout a video, so check the preview if the mark moves or disappears. This tool does not detect or target invisible provenance signals.

Images can be single-frame PNG, JPEG, WebP, BMP or TIFF files. Output is 8-bit PNG with the source transparency retained. Videos can be MP4, MOV, M4V, WebM, MKV or AVI files supported by FFmpeg. Output is H.264 MP4 at the source's average frame rate. Variable frame timing can change. AAC, MP3 and ALAC audio tracks are copied when possible. Other audio is encoded to AAC.

## Optional GNOME launcher

The launcher installer needs PyGObject. To make Ubuntu's `python3-gi` package available to the virtual environment, run these commands from the project directory.

```sh
sudo apt install python3-gi
python3 -m venv --system-site-packages .venv
.venv/bin/python install.py
```

Press **Super**, type **Gemini Watermark Remover**, and open the app. To keep it one click away, right-click its icon and choose **Pin to Dash**.

The installer creates `~/.local/share/applications/local.gemini.WatermarkRemover.desktop` and a shortcut next to the project directory. Both reference the code in this directory. If you move the project, rerun the installer. To uninstall the launcher, remove both shortcuts.

## Tests

Run `.venv/bin/python test_app.py` for the offline processing and interface tests. Add `--inspect` to capture interface previews in a temporary directory and test with `Logo_v1.mp4` if available in the parent directory.
