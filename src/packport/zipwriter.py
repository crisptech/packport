"""Stream ZIP and comic book ZIP (CBZ) archives with the standard library."""

from __future__ import annotations

import stat
import struct
import time
import zipfile

from .entries import Entry, Output, PackportError, clamp_time, copy
from .rar import DOS_TIME_TOP

# Common image, audio, video and archive formats that seldom benefit from another Deflate pass.
STORED = (
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".avif", ".heic", ".jxl",
    ".mp3", ".aac", ".flac", ".ogg", ".opus", ".m4a", ".mp4", ".mov", ".mkv", ".webm",
    ".zip", ".cbz", ".rar", ".cbr", ".7z", ".gz", ".bz2", ".xz", ".zst",
)


def _info(entry: Entry) -> zipfile.ZipInfo:
    name = entry.name + ("/" if entry.is_dir else "")
    if len(name.encode("utf-8")) > 0xFFFF:
        raise PackportError("The member name is too long for ZIP (65535 bytes at most)")

    # The DOS timestamp is local, with two-second resolution. Add the extended UTC mtime
    # when it fits the signed 32-bit field, including dates before 1980 and odd seconds.
    mtime = clamp_time(entry.mtime, DOS_TIME_TOP)
    stamp = time.localtime(mtime)[:6]
    stamp = min(max(stamp, (1980, 1, 1, 0, 0, 0)), (2107, 12, 31, 23, 59, 58))
    info = zipfile.ZipInfo(name, stamp)
    if mtime < 1 << 31:
        info.extra = struct.pack("<HHBi", 0x5455, 5, 1, mtime)
    info.create_system = 3  # Unix permissions in the high word, DOS attributes in the low word
    kind = stat.S_IFDIR if entry.is_dir else stat.S_IFREG
    info.external_attr = (kind | (entry.mode & 0o7777)) << 16
    if entry.is_dir:
        info.external_attr |= 0x10
    elif not entry.mode & stat.S_IWUSR:
        info.external_attr |= 0x01
    info.file_size = entry.size()  # zipfile chooses ZIP64 before writing the local header
    if info.file_size and not name.lower().endswith(STORED):
        info.compress_type = zipfile.ZIP_DEFLATED
    return info


def write_entries(out, entries: list[Entry]) -> None:
    output = Output(out)
    try:
        with zipfile.ZipFile(output.f, "w") as archive:
            for entry in entries:
                info = _info(entry)
                with archive.open(info, "w") as dst:
                    if not entry.is_dir:
                        with entry.open() as src:
                            copy(src, dst, info.file_size, entry.name)
    except BaseException:
        output.close(failed=True)
        raise
    output.close()
