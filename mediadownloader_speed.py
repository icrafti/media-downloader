"""Parallel media transfers and faster peer discovery for MediaDownloader."""

import os
import sys
import tempfile
import time
from functools import partial, wraps
from pathlib import Path
from threading import Event
from urllib.parse import urlsplit


PARALLEL_DOWNLOADS = 4
MIN_PARALLEL_SIZE = 32 << 20


def install_media_speedups():
    from yt_dlp import YoutubeDL
    from yt_dlp.downloader.dash import DashSegmentsFD
    from yt_dlp.downloader.http import HttpFD
    from yt_dlp.networking.exceptions import network_exceptions
    from yt_dlp.utils import DownloadError, update_url_query

    original_init = YoutubeDL.__init__
    original_download = HttpFD.real_download

    class ParallelSegments(DashSegmentsFD):
        def __init__(self, ydl, options):
            super().__init__(ydl, options)
            self.failed = Event()

        def _download_fragment(self, *args, **kwargs):
            if self.failed.is_set():
                return False
            try:
                complete = super()._download_fragment(*args, **kwargs)
            except (DownloadError, OSError, ValueError):
                self.failed.set()
                raise
            if not complete:
                self.failed.set()
            return complete

        def report_retry(self, error, count, retries, frag_index, fatal=True):
            if fatal and count > retries:
                self.failed.set()
            return super().report_retry(error, count, retries, frag_index, fatal)

    @wraps(original_init)
    def init(ydl, params=None, auto_init=True):
        options = dict(params or {})
        # The CLI sets its own worker count. The GUI calls this Python API directly.
        options.setdefault('concurrent_fragment_downloads', PARALLEL_DOWNLOADS)
        options.setdefault('fragment_retries', 3)
        original_init(ydl, options, auto_init)

    @wraps(original_download)
    def download(downloader, filename, info):
        url = info['url']
        size = info.get('filesize') or 0
        chunk_size = (info.get('downloader_options') or {}).get('http_chunk_size')
        workers = downloader.params.get('concurrent_fragment_downloads', 1)
        if (workers <= 1 or size < MIN_PARALLEL_SIZE or not chunk_size
                or info.get('vcodec') == 'none'
                or not (urlsplit(url).hostname or '').endswith('.googlevideo.com')
                or filename == '-' or hasattr(filename, 'write')
                or info.get('is_live') or info.get('request_data')
                or downloader.params.get('test') or downloader.params.get('ratelimit')
                or downloader.params.get('min_filesize') or downloader.params.get('max_filesize')
                or downloader.params.get('external_downloader')
                or downloader.params.get('http_chunk_size')
                or downloader.params.get('nopart') or os.path.exists(filename)
                or os.path.exists(downloader.temp_name(filename))):
            return original_download(downloader, filename, info)

        def report(status):
            if status['status'] == 'downloading':
                downloader._hook_progress({
                    **status, 'filename': filename,
                    'tmpfilename': downloader.temp_name(filename),
                    'total_bytes': size,
                    'downloaded_bytes': min(size, status.get('downloaded_bytes') or 0),
                }, info)

        # Google Video supports bounded range URLs, as used by yt-dlp's dashy format.
        # Keep the temporary fragments separate from existing single-stream downloads.
        previous_retcode = downloader.ydl._download_retcode
        try:
            with tempfile.TemporaryDirectory(
                prefix='.media-parts-', dir=os.path.dirname(os.path.abspath(filename)),
                ignore_cleanup_errors=True,
            ) as directory:
                staged = os.path.join(directory, 'media.' + info['ext'])
                segmented = {
                    **info, 'filepath': staged, 'protocol': 'http_dash_segments',
                    'fragments': [
                        {'url': update_url_query(url, {
                            'range': f'{start}-{min(start + chunk_size, size) - 1}',
                        })}
                        for start in range(0, size, chunk_size)
                    ],
                }
                fragment_downloader = ParallelSegments(downloader.ydl, {
                    **downloader.params, 'skip_unavailable_fragments': False,
                    'noprogress': True, 'keep_fragments': False, 'max_filesize': chunk_size,
                    'concurrent_fragment_downloads': workers,
                })
                fragment_downloader.add_progress_hook(report)
                downloader.to_screen(f'[download] Parallel transfer: {workers} connections')
                started = time.monotonic()
                if not fragment_downloader.real_download(staged, segmented):
                    raise ValueError('Parallel transfer did not complete')
                if os.path.getsize(staged) != size:
                    raise ValueError('Unexpected size after parallel transfer')
                os.replace(staged, filename)
        except (DownloadError, OSError, ValueError, *network_exceptions):
            downloader.ydl._download_retcode = previous_retcode
            downloader.report_warning('Parallel transfer failed. Retrying with one connection.')
            return original_download(downloader, filename, info)

        downloader._hook_progress({
            'status': 'finished', 'filename': filename,
            'downloaded_bytes': size, 'total_bytes': size,
            'elapsed': time.monotonic() - started,
        }, info)
        return True

    YoutubeDL.__init__ = init
    HttpFD.real_download = download


def torrent_session(lt, state_path):
    flags = lt.save_state_flags_t.save_dht_state
    try:
        params = lt.read_session_params(state_path.read_bytes(), flags)
    except (OSError, RuntimeError, ValueError):
        params = lt.session_params()
    params.settings = {
        **params.settings,
        'connections_limit': 300,
        'connection_speed': 80,
        'torrent_connect_boost': 60,
    }
    return lt.session(params)


def save_dht_state(lt, session, state_path):
    flags = lt.save_state_flags_t.save_dht_state
    temporary = None
    try:
        state = lt.write_session_params_buf(session.session_state(flags), flags)
        with tempfile.NamedTemporaryFile(dir=state_path.parent, delete=False) as file:
            temporary = Path(file.name)
            file.write(state)
        temporary.replace(state_path)
    except (OSError, RuntimeError, ValueError):
        if temporary:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass


def run_torrent(source, is_magnet, outdir, cancel, report, *,
                state_path, cancelled, fmt_size, fmt_time):
    import libtorrent as lt

    session = torrent_session(lt, state_path)
    try:
        if is_magnet:
            params = lt.parse_magnet_uri(source)
        else:
            params = lt.add_torrent_params()
            params.ti = lt.torrent_info(source)
        params.save_path = outdir
        params.flags &= ~lt.torrent_flags.paused
        handle = session.add_torrent(params)
        handle.set_flags(lt.torrent_flags.auto_managed)
        started = time.monotonic()

        while True:
            if cancel.is_set():
                session.remove_torrent(handle)
                raise cancelled()
            status = handle.status()
            if status.is_seeding:
                return os.path.join(outdir, status.name)

            name = status.name or 'торрент'
            if status.state == lt.torrent_status.downloading_metadata:
                if time.monotonic() - started > 240:
                    raise RuntimeError('За 4 минуты не удалось получить метаданные торрента.')
                percent = 0.0
                message = f'{name} — получение метаданных (пиры: {status.num_peers})'
            else:
                total = status.total_wanted or 0
                done = status.total_wanted_done or 0
                rate = status.download_payload_rate
                percent = done / total * 100 if total else 0.0
                message = (f'{name} — {fmt_size(done)} из {fmt_size(total)}'
                           f' • {fmt_size(rate)}/с • пиры: {status.num_peers}')
                if rate and total:
                    message += f' • ~{fmt_time((total - done) / rate)}'
            report(percent, message)
            cancel.wait(1)
    finally:
        save_dht_state(lt, session, state_path)


def install_torrent_speedups(namespace):
    namespace['run_torrent'] = partial(
        run_torrent, state_path=Path(sys.executable).with_name('torrent-dht.state'),
        cancelled=namespace['TorrentCancelled'], fmt_size=namespace['fmt_size'],
        fmt_time=namespace['fmt_time'],
    )
