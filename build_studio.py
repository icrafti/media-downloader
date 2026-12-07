"""Rebuild the portable Windows release, reusing its pinned offline dependency bundle."""
import argparse
import marshal
import os
from pathlib import Path
import struct
import sys
import tempfile
import zlib

from PyInstaller import config
from PyInstaller.archive.readers import CArchiveReader
from PyInstaller.archive.writers import CArchiveWriter
from PyInstaller.utils.win32.icon import CopyIcons


SOURCE = Path(__file__).resolve().parent
MODULES = ("conversion", "converter_ui", "studio_shell", "studio_runtime", "metadata_ui",
           "mediadownloader_speed", "youtube_fallback")


def build(base, destination):
    base, destination = base.resolve(), destination.resolve()
    if base == destination:
        raise ValueError("Для новой сборки укажите отдельный выходной файл.")
    archive = CArchiveReader(str(base))
    for member in ("yt_downloader", "PYZ.pyz", "ffmpeg.exe", "ffprobe.exe", "deno.exe", "python313.dll"):
        if member not in archive.toc:
            raise ValueError(f"В базовой сборке отсутствует {member}.")
    if sys.version_info[:2] != (3, 13):
        raise RuntimeError("Для сборки требуется 64-разрядный Python 3.13.")
    entry = compile((SOURCE / "yt_downloader.py").read_bytes(), "yt_downloader.py", "exec")
    changed = {"yt_downloader": (marshal.dumps(entry), "s"),
               "studio.ico": ((SOURCE / "studio.ico").read_bytes(), "b")}
    for name in MODULES:
        data = (SOURCE / (name + ".py")).read_bytes()
        compile(data, name + ".py", "exec")
        changed[name + ".py"] = (data, "b")
    # A Studio base already has Pillow. Upgrade from the older downloader once.
    if r"PIL\Image.py" not in archive.toc:
        import PIL
        pillow = Path(PIL.__file__).parent
        for path in sorted(pillow.iterdir()):
            if path.suffix in (".py", ".pyd", ".dll"):
                changed["PIL\\" + path.name] = (path.read_bytes(), "b")
        for license_file in sorted(pillow.parent.glob("pillow-*.dist-info/licenses/*")):
            if license_file.is_file():
                changed["PIL\\licenses\\" + license_file.name] = (license_file.read_bytes(), "b")
    destination.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=destination.parent, prefix=".studio-build-") as tmp:
        target = Path(tmp) / destination.name
        with base.open("rb") as src:
            target.write_bytes(src.read(archive._start_offset))
            config.CONF["workpath"] = tmp
            CopyIcons(str(target), str(SOURCE / "studio.ico"))
            start = target.stat().st_size
            src.seek(archive._end_offset - archive._COOKIE_LENGTH)
            magic, _, _, _, version, python_dll = struct.unpack(archive._COOKIE_FORMAT, src.read(archive._COOKIE_LENGTH))
            toc = [(0, 0, 0, 0, "o", opt) for opt in archive.options]
            with target.open("ab") as out:
                for name, (offset, packed_size, size, compressed, typecode) in archive.toc.items():
                    if name in changed:
                        continue
                    location = out.tell() - start
                    src.seek(archive._start_offset + offset)
                    payload = src.read(packed_size)
                    if len(payload) != packed_size:
                        raise IOError(f"Повреждён базовый архив: {name}")
                    out.write(payload)
                    toc.append((location, packed_size, size, compressed, typecode, name))
                for name, (raw, typecode) in changed.items():
                    packed = zlib.compress(raw, 6)
                    toc.append((out.tell() - start, len(packed), len(raw), 1, typecode, name))
                    out.write(packed)
                offset = out.tell() - start
                table = CArchiveWriter._serialize_toc(toc)
                out.write(table)
                out.write(struct.pack(archive._COOKIE_FORMAT, magic, offset + len(table) + archive._COOKIE_LENGTH,
                                      offset, len(table), version, python_dll))
        verification = CArchiveReader(str(target))
        for name, (raw, _) in changed.items():
            if verification.extract(name) != raw:
                raise IOError(f"Ошибка проверки сборки: {name}")
        os.replace(target, destination)
    return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, default=SOURCE.parent / "MediaDownloader.exe")
    parser.add_argument("--output", type=Path, default=SOURCE.parent / "MediaDownloader.next.exe")
    args = parser.parse_args()
    print(build(args.base, args.output))
