"""Compatibility with the alternate YouTube reader used by MediaDownloader."""
import re
import time
import tempfile
from pathlib import Path


def extract_with_pytubefix(ydl, url, download, extra_info=None):
    from pytubefix import YouTube
    from yt_dlp.postprocessor.ffmpeg import FFmpegPostProcessor
    from yt_dlp.utils import DownloadError

    started = time.monotonic()
    info = {}

    def notify(status):
        for hook in ydl._progress_hooks:
            hook({**status, "info_dict": info})

    def progress(stream, chunk, remaining):
        total = stream.filesize
        received = max(0, total - remaining)
        elapsed = max(0.001, time.monotonic() - started)
        notify(dict(status="downloading", downloaded_bytes=received, total_bytes=total,
                    speed=received / elapsed, elapsed=elapsed,
                    eta=remaining * elapsed / received if received else None, filename=info.get("_filename", "")))

    video = YouTube(url, client="WEB", use_oauth=False, allow_oauth_cache=False, on_progress_callback=progress)
    streams = video.streams
    audio = streams.filter(only_audio=True).order_by("abr").desc().first()
    selector = str(ydl.params.get("format") or "")
    audio_only = (any(pp.get("key") == "FFmpegExtractAudio" for pp in ydl.params.get("postprocessors", []))
                  or selector.startswith(("bestaudio", "ba/")))
    if not audio:
        raise DownloadError("YouTube SABR: не найдена аудиодорожка")
    if not audio_only:
        choices = list(streams.filter(type="video"))
        match = re.search(r"height<=([0-9]+)", selector)
        height = int(match.group(1)) if match else 100000
        def rank(stream):
            return int((stream.resolution or "0p").rstrip("p")), stream.fps or 0
        allowed = [stream for stream in choices if rank(stream)[0] <= height]
        visual = max(allowed or choices, key=rank, default=None)
        if visual is None:
            raise DownloadError("YouTube SABR: не найдена видеодорожка")
    info.update(id=video.video_id, title=video.title, duration=video.length, webpage_url=url,
                extractor="youtube", extractor_key="Youtube", ext=audio.subtype if audio_only else "mp4",
                format_id="sabr-" + str(audio.itag if audio_only else visual.itag), format="YouTube SABR",
                vcodec="none" if audio_only else visual.video_codec, acodec=audio.audio_codec)
    info.update(extra_info or {})
    filename = Path(ydl.prepare_filename(info)).absolute()
    info["_filename"] = str(filename)
    if not download or ydl.params.get("simulate") or ydl.params.get("skip_download"):
        return info
    filename.parent.mkdir(parents=True, exist_ok=True)
    if audio_only:
        filename = Path(audio.download(output_path=str(filename.parent), filename=filename.name))
    else:
        with tempfile.TemporaryDirectory(prefix=".sabr-", dir=filename.parent) as tmp:
            vp = visual.download(output_path=tmp, filename="video." + visual.subtype)
            merged = Path(tmp) / "merged.mp4"
            mux = FFmpegPostProcessor(ydl)
            if visual.is_progressive:
                mux.run_ffmpeg(vp, str(merged), ["-map", "0:v:0", "-map", "0:a:0", "-c", "copy"])
            else:
                ap = audio.download(output_path=tmp, filename="audio." + audio.subtype)
                mux.run_ffmpeg_multiple_files([vp, ap], str(merged), ["-map", "0:v:0", "-map", "1:a:0", "-c", "copy"])
            merged.replace(filename)
    size = filename.stat().st_size
    notify(dict(status="finished", filename=str(filename), downloaded_bytes=size, total_bytes=size,
                elapsed=time.monotonic() - started))
    info = ydl.post_process(str(filename), info)
    info["requested_downloads"] = [{"filepath": info["filepath"]}]
    return info
