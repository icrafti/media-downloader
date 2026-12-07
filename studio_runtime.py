"""Download preferences and metadata processing from the November release."""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from urllib.parse import urlsplit

import yt_dlp
from yt_dlp.extractor.tiktok import TikTokBaseIE
from yt_dlp.postprocessor.ffmpeg import FFmpegPostProcessor


APP_HOME = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
META_PATH = APP_HOME / "metadata-settings.json"
DEFAULTS = dict(mode="clean", title="{title}", author="MediaDownloader", comment="Личная медиатека")


def read_metadata():
    try:
        data = json.loads(META_PATH.read_text("utf-8-sig"))
        settings = {k: data[k] if isinstance(data.get(k), str) else v for k, v in DEFAULTS.items()}
        if settings["mode"] not in ("clean", "rewrite", "keep"):
            settings["mode"] = "clean"
        return settings
    except (OSError, ValueError, AttributeError):
        return dict(DEFAULTS)


def write_json(path, settings):
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=Path(path).parent,
                                     prefix=".settings-", delete=False) as handle:
        tmp = Path(handle.name)
    try:
        tmp.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


class MetadataProcessor(FFmpegPostProcessor):
    def __init__(self, downloader, settings):
        super().__init__(downloader)
        self.settings = settings

    def run(self, info):
        mode = self.settings["mode"]
        if mode == "keep":
            return [], info
        path = Path(info["filepath"])
        if not path.is_file():
            raise FileNotFoundError(f"Файл не найден: {path}")
        flags = ["-map", "0:V?", "-map", "0:a?", "-map", "0:s?", "-c", "copy",
                 "-map_metadata", "-1", "-map_metadata:s", "-1", "-map_chapters", "-1",
                 "-fflags", "+bitexact", "-flags:v", "+bitexact", "-flags:a", "+bitexact",
                 "-metadata", "encoder=", "-metadata:s", "encoder=", "-metadata:s", "handler_name=",
                 "-metadata:s", "language=und"]
        if mode == "rewrite":
            for key, tag in (("title", "title"), ("author", "artist"), ("comment", "comment")):
                val = self.settings[key].replace("{title}", info.get("title") or path.stem).strip()
                if val:
                    flags += ["-metadata", f"{tag}={val}"]
        if path.suffix.lower() in (".mp4", ".mov", ".m4a"):
            flags += ["-empty_hdlr_name", "1"]
        if path.suffix.lower() == ".mp3":
            flags += ["-write_xing", "1", "-write_id3v1", "0", "-id3v2_version", "3" if mode == "rewrite" else "0"]
        with tempfile.NamedTemporaryFile(prefix=".metadata-", suffix=path.suffix,
                                         dir=path.parent, delete=False) as handle:
            target = Path(handle.name)
        try:
            self.run_ffmpeg(str(path), str(target), flags)
            if not target.stat().st_size:
                raise RuntimeError("FFmpeg создал пустой файл.")
            target.replace(path)
        finally:
            target.unlink(missing_ok=True)
        return [], info


class DownloadClient(yt_dlp.YoutubeDL):
    def __init__(self, params=None, *args, **kwargs):
        options = dict(params or {})
        deno = Path(getattr(sys, "_MEIPASS", APP_HOME)) / "deno.exe"
        if deno.is_file() or shutil.which("deno"):
            options["js_runtimes"] = {"deno": {"path": str(deno) if deno.is_file() else shutil.which("deno")}}
        if (options.get("cookiesfrombrowser") or [None])[0] == "edge":
            options.pop("cookiesfrombrowser")
        if not options.get("cookiesfrombrowser") and not options.get("cookiefile"):
            extractors = dict(options.get("extractor_args") or {})
            youtube = dict(extractors.get("youtube") or {})
            youtube.setdefault("player_client", ["tv_samsung", "web_embedded", "visionos", "web_safari", "ios"])
            options["extractor_args"] = {**extractors, "youtube": youtube}
        template = options.get("outtmpl") or "%(title)s.%(ext)s"
        def title_template(value):
            return os.path.join(os.path.dirname(value or ""), "%(title)s.%(ext)s")
        if isinstance(template, dict):
            options["outtmpl"] = {**template, "default": title_template(template.get("default"))}
        else:
            options["outtmpl"] = title_template(template)
        options.update(windowsfilenames=True, trim_file_name=180)
        super().__init__(options, *args, **kwargs)
        settings = read_metadata()
        if settings["mode"] != "keep":
            self.add_post_processor(MetadataProcessor(self, settings), when="after_move")

    def extract_info(self, url, download=True, ie_key=None, extra_info=None, process=True,
                     force_generic_extractor=False):
        host = (urlsplit(url).hostname or "").lower()
        youtube = host in ("youtube.com", "youtu.be") or host.endswith(".youtube.com")
        from youtube_fallback import extract_with_pytubefix
        if youtube and FORCE_SABR:
            return extract_with_pytubefix(self, url, download, extra_info)
        previous = self._download_retcode
        try:
            return super().extract_info(url, download=download, ie_key=ie_key, extra_info=extra_info,
                                        process=process, force_generic_extractor=force_generic_extractor)
        except yt_dlp.utils.DownloadError as exc:
            reasons = ("not a bot", "sign in to confirm", "http error 403", "requested format is not available", "only images")
            if not youtube or not any(reason in str(exc).lower() for reason in reasons):
                raise
            result = extract_with_pytubefix(self, url, download, extra_info)
            self._download_retcode = previous
            return result


FORCE_SABR = False


def install():
    from mediadownloader_speed import install_media_speedups
    global FORCE_SABR
    if yt_dlp.YoutubeDL is DownloadClient:
        return
    FORCE_SABR = "--youtube-sabr" in sys.argv
    if FORCE_SABR:
        sys.argv.remove("--youtube-sabr")
    install_media_speedups()
    original = TikTokBaseIE._download_webpage_handle

    def compatible_page(extractor, *args, **kwargs):
        headers = dict(kwargs.get("headers") or {})
        headers["User-Agent"] = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                                 "(KHTML, like Gecko) Chrome/145.0.0.0 Safari/537.36 OPR/118.0.0.0")
        return original(extractor, *args, **{**kwargs, "headers": headers})

    TikTokBaseIE._download_webpage_handle = compatible_page
    yt_dlp.YoutubeDL = DownloadClient
