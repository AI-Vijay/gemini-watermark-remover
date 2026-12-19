"""Local image and video I/O. Outputs are published only after processing succeeds."""
import io
import json
import os
import subprocess
import tempfile
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

from repair import Repair, detect


PHOTOS = {"png", "jpg", "jpeg", "webp", "bmp", "tif", "tiff"}
VIDEOS = {"mp4", "m4v", "mov", "webm", "mkv", "avi"}
FFMPEG = ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error"]


@dataclass(frozen=True)
class Video:
    duration: float
    fps: Fraction
    frames: int
    copy_audio: bool
    aspect: str


@dataclass
class Media:
    path: Path
    frame: np.ndarray
    video: Video | None = None
    time: float = 0
    profile: bytes | None = None


class Cancelled(Exception):
    pass


def _run(command):
    proc = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True)
    if proc.returncode:
        raise ValueError(proc.stderr.decode(errors="replace").strip()[-600:]
                         or "Could not read this video.")
    return proc.stdout


def _probe(path):
    raw = _run(["ffprobe", "-v", "error", "-of", "json", "-show_streams",
                "-show_format", str(path)])
    data = json.loads(raw)
    streams = data.get("streams", [])
    v = next((s for s in streams if s["codec_type"] == "video"
              and not s.get("disposition", {}).get("attached_pic")), None)
    if v is None:
        raise ValueError("This file contains no video track.")
    fps = None
    for key in ("avg_frame_rate", "r_frame_rate"):
        try:
            fps = Fraction(v[key])
            if fps > 0:
                break
        except (ValueError, KeyError, ZeroDivisionError):
            continue
    if not fps or fps <= 0:
        raise ValueError("Could not determine this video's frame rate.")
    duration = float(v.get("duration") or data.get("format", {}).get("duration") or 0)
    count = int(v.get("nb_frames") or round(duration * fps))
    copy = all(s["codec_name"] in {"aac", "mp3", "alac"}
               for s in streams if s["codec_type"] == "audio")
    aspect = v.get("sample_aspect_ratio", "1:1").replace(":", "/")
    if aspect.startswith("0/") or aspect == "N/A":
        aspect = "1/1"
    if any(int(s.get("rotation", 0)) % 180 for s in v.get("side_data_list", [])):
        aspect = "/".join(reversed(aspect.split("/")))
    return Video(duration, fps, count, copy, aspect)


def read_frame(path, time):
    raw = _run([*FFMPEG, "-ss", f"{time:.6f}", "-i", str(path), "-map", "0:V:0",
                "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-"])
    if not raw:
        raise ValueError("No video frame here. Choose an earlier time.")
    with Image.open(io.BytesIO(raw)) as image:
        return np.array(image.convert("RGB"))


def load(path):
    path = Path(path).resolve()
    if not path.is_file():
        raise ValueError("Choose a local photo or video file.")
    ext = path.suffix.lower().lstrip(".")
    if ext in VIDEOS:
        video = _probe(path)
        first = read_frame(path, 0)
        media = Media(path, first, video)
        area = detect(first)
        # Some videos start with a white title or a fade.
        if area is None and video.duration > .4:
            for fraction in (.35, .7):
                time = video.duration * fraction
                try:
                    frame = read_frame(path, time)
                except ValueError:
                    continue
                area = detect(frame)
                if area is not None:
                    media.frame, media.time = frame, time
                    break
        return media, area
    if ext not in PHOTOS:
        raise ValueError("Choose a supported image or video. Try PNG, JPG or MP4.")
    try:
        with Image.open(path) as image:
            if getattr(image, "n_frames", 1) > 1:
                raise ValueError("Choose a single photo or convert the animation to MP4 first.")
            alpha = "A" in image.getbands() or "transparency" in image.info
            profile = image.info.get("icc_profile") if image.mode in ("RGB", "RGBA") else None
            oriented = ImageOps.exif_transpose(image)
            frame = np.array(oriented.convert("RGBA" if alpha else "RGB"))
    except UnidentifiedImageError as exc:
        raise ValueError("Could not decode this picture. Choose a different file.") from exc
    return Media(path, frame, profile=profile), detect(frame)


def preview(frame, region):
    result = frame.copy()
    h, w = result.shape[:2]
    Repair(w, h, region).apply(result)
    return result


def _stop(process):
    if process and process.poll() is None:
        process.kill()
        process.wait()


def _video(media, repair, target, progress, cancelled):
    h, w = media.frame.shape[:2]
    video = media.video
    pixel_format = "yuv420p" if w % 2 == h % 2 == 0 else "yuv444p"
    decode = [*FFMPEG, "-i", str(media.path), "-map", "0:V:0", "-fps_mode", "passthrough",
              "-vf", f"scale={w}:{h}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    audio = ["-c:a", "copy"] if video.copy_audio else ["-c:a", "aac", "-b:a", "192k"]
    encode = [*FFMPEG, "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
              "-s:v", f"{w}x{h}", "-framerate", str(video.fps), "-i", "pipe:0",
              "-i", str(media.path), "-map", "0:v:0", "-map", "1:a?",
              "-vf", f"setsar={video.aspect}", "-c:v", "libx264", "-crf", "16",
              "-preset", "veryfast", "-pix_fmt", pixel_format, *audio,
              "-movflags", "+faststart", "-f", "mp4", str(target)]
    # Keep stderr out of pipes to avoid blocking when processing long videos.
    with tempfile.TemporaryFile() as errors:
        decoder = encoder = None
        try:
            decoder = subprocess.Popen(decode, stdin=subprocess.DEVNULL,
                                       stdout=subprocess.PIPE, stderr=errors)
            encoder = subprocess.Popen(encode, stdin=subprocess.PIPE,
                                       stdout=subprocess.DEVNULL, stderr=errors)
            buffer = bytearray(w * h * 3)
            rgb = np.frombuffer(buffer, np.uint8).reshape(h, w, 3)
            count, previous = 0, 0
            while True:
                if cancelled():
                    raise Cancelled
                size = decoder.stdout.readinto(buffer)
                if not size:
                    break
                if size != len(buffer):
                    raise ValueError("FFmpeg returned an incomplete frame.")
                repair.apply(rgb)
                encoder.stdin.write(buffer)
                count += 1
                percent = min(99, int(100 * count / max(1, video.frames)))
                if percent != previous and video.frames:
                    progress(percent)
                    previous = percent
            encoder.stdin.close()
            if decoder.wait() or encoder.wait() or not count:
                raise BrokenPipeError
        except BrokenPipeError as exc:
            _stop(decoder)
            _stop(encoder)
            errors.seek(0)
            message = errors.read().decode(errors="replace").strip()
            raise ValueError(message[-600:] or "FFmpeg could not export this video.") from exc
        finally:
            _stop(decoder)
            _stop(encoder)
            if decoder:
                decoder.stdout.close()
            if encoder and not encoder.stdin.closed:
                try:
                    encoder.stdin.close()
                except BrokenPipeError:
                    pass


def _publish(temp, folder, stem, suffix):
    """Reserve a new name exclusively, even if two jobs finish together."""
    number = 1
    while True:
        ending = "" if number == 1 else f"-{number}"
        output = folder / f"{stem}-clean{ending}{suffix}"
        try:
            output.touch(exist_ok=False)
        except FileExistsError:
            number += 1
            continue
        try:
            os.replace(temp, output)
        except OSError:
            output.unlink(missing_ok=True)
            raise
        return output


def export(media, region, folder, progress=lambda value: None, cancelled=lambda: False):
    folder = Path(folder)
    suffix = ".mp4" if media.video else ".png"
    if cancelled():
        raise Cancelled
    h, w = media.frame.shape[:2]
    repair = Repair(w, h, region)
    with tempfile.NamedTemporaryFile(dir=folder, prefix=".gemini-", suffix=suffix,
                                     delete=False) as handle:
        temp = Path(handle.name)
    try:
        if media.video:
            _video(media, repair, temp, progress, cancelled)
        else:
            frame = media.frame.copy()
            repair.apply(frame)
            progress(60)
            Image.fromarray(frame).save(temp, icc_profile=media.profile, compress_level=4)
        if cancelled():
            raise Cancelled
        output = _publish(temp, folder, media.path.stem, suffix)
        progress(100)
        return output
    finally:
        temp.unlink(missing_ok=True)
