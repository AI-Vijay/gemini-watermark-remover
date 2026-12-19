#!/usr/bin/python3
"""Register the local application in this user's GNOME Applications menu."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from app import APP_ID, ICON, NAME, ROOT


def quote(value):
    word = str(value).replace("%", "%%")
    for special in ('\\', '"', '$', '`'):
        word = word.replace(special, '\\' + special)
    return '"' + word.replace('\\', '\\\\') + '"'


def main():
    for program in ("ffmpeg", "ffprobe"):
        if not shutil.which(program):
            raise SystemExit(f"Missing {program}. Install FFmpeg first.")
    apps = Path(os.environ.get("XDG_DATA_HOME") or Path.home()/".local/share") / "applications"
    apps.mkdir(exist_ok=True, parents=True)
    menu = apps / (APP_ID + ".desktop")
    local = ROOT.parent / (NAME + ".desktop")
    command = f"{quote(sys.executable)} -B {quote(ROOT / 'app.py')} %f"
    entry = f"""[Desktop Entry]
Type=Application
Name={NAME}
Comment=Remove a visible Gemini sparkle from a photo or video
Exec={command}
Icon={ICON}
Terminal=false
Categories=Graphics;Photography;
Keywords=Gemini;watermark;remover;photo;image;video;sparkle;eraser;Veo;
StartupNotify=true
StartupWMClass={APP_ID}
X-Gemini-Remover=true
"""
    for target in (menu, local):
        if target.is_symlink() or (target.exists() and "X-Gemini-Remover=true" not in target.read_text()):
            raise SystemExit(f"An unrelated launcher exists at {target}.")
    with tempfile.TemporaryDirectory() as tmp:
        check = Path(tmp) / menu.name
        check.write_text(entry)
        if shutil.which("desktop-file-validate"):
            subprocess.run(["desktop-file-validate", str(check)], check=True)
    for target in (menu, local):
        target.write_text(entry)
        target.chmod(0o755)
        print(target)
    if shutil.which("gio"):
        subprocess.run(["gio", "set", str(local), "metadata::trusted", "true"])
    if shutil.which("update-desktop-database"):
        subprocess.run(["update-desktop-database", str(apps)])
    from gi.repository import Gio
    installed = Gio.DesktopAppInfo.new(menu.name)
    if not installed or not installed.should_show() or installed.get_name() != NAME:
        raise SystemExit("Could not find the registered app in the Applications menu.")
    print("Visible to GNOME:", installed.get_name(), installed.get_commandline())


if __name__ == "__main__":
    main()
