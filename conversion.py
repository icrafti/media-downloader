"""Local media conversion. A completed file is published without replacing existing files."""

import itertools
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading


FORMATS = {
    "Видео": ("MP4", "MKV", "MOV", "WebM"),
    "Аудио": ("MP3", "M4A", "WAV", "FLAC", "OGG", "Opus"),
    "Изображение": ("PNG", "JPEG", "WebP", "TIFF", "BMP"),
}
QUALITIES = ("Компактное", "Стандартное", "Высокое")
SIZES = {"Исходный": 0, "3840 px": 3840, "1920 px": 1920, "1280 px": 1280, "800 px": 800}
BITRATES = (128, 192, 256)
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class Cancelled(Exception):
    pass


def check_cancel(event):
    if event.is_set():
        raise Cancelled()


def tool(name):
    filename = name + (".exe" if os.name == "nt" else "")
    for folder in (getattr(sys, "_MEIPASS", None), Path(__file__).parent / "bin"):
        if folder and (Path(folder) / filename).is_file():
            return str(Path(folder) / filename)
    found = shutil.which(filename)
    if not found:
        raise RuntimeError(f"Для конвертации требуется {filename}.")
    return found


def media_info(path, cancel):
    cmd = [tool("ffprobe"), "-v", "error", "-protocol_whitelist", "file,pipe",
           "-show_entries", "stream=index,codec_type,duration:stream_disposition=attached_pic:format=duration",
           "-of", "json", str(path)]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=HIDDEN) as proc:
        try:
            while True:
                check_cancel(cancel)
                try:
                    output, error = proc.communicate(timeout=0.25)
                    break
                except subprocess.TimeoutExpired:
                    continue
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()
    if proc.returncode:
        reason = error.decode("utf-8", "replace").strip()
        raise ValueError(f"Не удалось прочитать медиафайл.\n{reason[-750:]}")
    return json.loads(output)


def encode_media(source, dest, kind, fmt, quality, size, cancel, progress):
    info = media_info(source, cancel)
    streams = info.get("streams", [])
    stream_type = "audio" if kind == "Аудио" else "video"
    stream = next((s for s in streams if s["codec_type"] == stream_type
                   and not s.get("disposition", {}).get("attached_pic")), None)
    if stream is None:
        raise ValueError("В файле нет звуковой дорожки." if stream_type == "audio"
                         else "В файле нет видеодорожки.")
    try:
        duration = float(info.get("format", {}).get("duration") or stream.get("duration") or 0)
    except ValueError:
        duration = 0
    cmd = [tool("ffmpeg"), "-hide_banner", "-nostdin", "-loglevel", "error", "-y",
           "-progress", "pipe:1", "-nostats", "-protocol_whitelist", "file,pipe",
           "-i", str(source), "-map", f"0:{stream['index']}"]
    bitrate = f"{BITRATES[quality]}k"
    if stream_type == "audio":
        codec = {"MP3": "libmp3lame", "M4A": "aac", "WAV": "pcm_s24le",
                 "FLAC": "flac", "OGG": "libvorbis", "Opus": "libopus"}[fmt]
        cmd += ["-vn", "-c:a", codec]
        if fmt not in ("FLAC", "WAV"):
            cmd += ["-ac", "2", "-ar", "48000", "-b:a", bitrate]
    else:
        # Convert the display aspect ratio to square pixels. Bound the long edge,
        # including portrait sources, and round to dimensions accepted by 4:2:0.
        width = "iw*sar" if not size else f"min(iw*sar,{size})"
        height = "ih" if not size else f"min(ih,{size})"
        scale = f"scale=w='max(2,{width})':h='max(2,{height})':force_original_aspect_ratio=decrease:force_divisible_by=2:reset_sar=1"
        cmd += ["-map", "0:a:0?", "-vf", scale, "-pix_fmt", "yuv420p"]
        if fmt == "WebM":
            cmd += ["-c:v", "libvpx-vp9", "-crf", str((39, 32, 24)[quality]),
                    "-b:v", "0", "-row-mt", "1", "-cpu-used", "4", "-c:a", "libopus"]
        else:
            cmd += ["-c:v", "libx264", "-crf", str((27, 22, 17)[quality]),
                    "-preset", "fast", "-c:a", "aac"]
        cmd += ["-ac", "2", "-b:a", bitrate]
    if fmt in ("MP4", "MOV", "M4A"):
        cmd += ["-movflags", "+faststart"]
    cmd.append(str(dest))
    with tempfile.TemporaryFile() as errors, subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=errors, creationflags=HIDDEN) as proc:
        def read_progress():
            for line in proc.stdout:
                key, _, value = line.partition(b"=")
                if key == b"out_time_us" and duration > 0 and math.isfinite(duration):
                    try:
                        progress(max(0, min(99, int(value) / (duration * 10_000))))
                    except ValueError:
                        continue

        reader = threading.Thread(target=read_progress, daemon=True)
        reader.start()
        try:
            while proc.poll() is None:
                if cancel.wait(0.12):
                    raise Cancelled()
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
            reader.join()
        check_cancel(cancel)
        if proc.returncode:
            errors.seek(max(0, errors.tell() - 1500))
            detail = errors.read().decode("utf-8", "replace").strip()
            raise RuntimeError(detail or f"FFmpeg завершился с кодом {proc.returncode}.")


def encode_image(source, dest, fmt, quality, size, cancel, progress):
    from PIL import Image, ImageOps, UnidentifiedImageError

    try:
        opened = Image.open(source)
    except UnidentifiedImageError as exc:
        raise ValueError("Не удалось распознать изображение.") from exc
    with opened:
        image = ImageOps.exif_transpose(opened)
        check_cancel(cancel)
        if size:
            image.thumbnail((size, size), Image.Resampling.LANCZOS)
        progress(40)
        alpha = "A" in image.getbands() or "transparency" in image.info
        if fmt in ("JPEG", "BMP") and alpha:
            rgba = image.convert("RGBA")
            image = Image.new("RGB", rgba.size, "white")
            image.paste(rgba, mask=rgba.getchannel("A"))
        elif fmt in ("JPEG", "BMP", "WebP") or image.mode not in ("1", "L", "LA", "RGB", "RGBA", "I;16"):
            image = image.convert("RGBA" if alpha else "RGB")
        options = {}
        if fmt in ("JPEG", "WebP"):
            options["quality"] = (72, 86, 95)[quality]
        if fmt == "TIFF":
            options["compression"] = "tiff_deflate"
        image.save(dest, format=fmt.upper(), **options)


def publish(staged, output_dir, stem, extension):
    for number in itertools.count(1):
        suffix = "" if number == 1 else f" ({number})"
        target = output_dir / f"{stem}{suffix}.{extension}"
        try:
            if os.name == "nt":
                staged.rename(target)  # On Windows rename fails when the target exists.
            else:
                os.link(staged, target)
            return target
        except FileExistsError:
            continue


def convert(source, output_dir, kind, fmt, quality, size, cancel, progress):
    source, output_dir = Path(source).resolve(), Path(output_dir).resolve()
    check_cancel(cancel)
    if not source.is_file():
        raise FileNotFoundError(f"Файл не найден: {source}")
    if fmt not in FORMATS[kind] or quality not in QUALITIES or size not in SIZES:
        raise ValueError("Проверьте выбранные параметры конвертации.")
    output_dir.mkdir(parents=True, exist_ok=True)
    extension = {"JPEG": "jpg", "TIFF": "tif"}.get(fmt, fmt.lower())
    with tempfile.NamedTemporaryFile(prefix=".mdstudio-", suffix="." + extension,
                                     dir=output_dir, delete=False) as handle:
        staged = Path(handle.name)
    try:
        args = QUALITIES.index(quality), SIZES[size], cancel, progress
        if kind == "Изображение":
            encode_image(source, staged, fmt, *args)
        else:
            encode_media(source, staged, kind, fmt, *args)
        check_cancel(cancel)
        if not staged.stat().st_size:
            raise ValueError("Получен пустой файл.")
        return publish(staged, output_dir, source.stem, extension)
    finally:
        staged.unlink(missing_ok=True)
