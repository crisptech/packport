"""packport: read the archives and disc images 7-Zip reads, and write archives in pure Python.

    import packport
    with packport.open("comic.cbr") as a:              # RAR, 7z, ZIP, CAB, ISO, UDF, ...
        for item, stream in a.files():
            ...
    packport.extract("setup.exe", "out/")              # an NSIS installer, safely unpacked
    packport.write_rar("comic.cbr", "pages/")          # stored RAR 4
    packport.write_zip("comic.cbz", "pages/")          # ZIP, stored or Deflate
    packport.write_z("data.csv.Z", "data.csv")         # Unix compress
    packport.write_cpio("initrd.cpio", ["bin", "etc"])  # newc CPIO
    packport.write_wim("image.wim", "folder/")         # uncompressed WIM
    packport.pack("out.rar", ["a.txt", "folder"])      # format from the extension

or from a terminal: ``packport pages/ comic.cbr``.
"""

from __future__ import annotations

import os

__version__ = "0.5.0"

from ._accel import accelerated
from .archive import Archive, EncryptedError, Item, detect, extract
from .archive import open as open
from .cpio import CpioWriter, extract_cpio, read_cpio, write_cpio
from .entries import Entry, Member, PackportError, Sources, _identity, collect, tree
from .lzw import (
    ZCompressor,
    ZDecompressor,
    ZWriter,
    compress,
    decompress,
    write_tar,
    write_tar_z,
    write_z,
)
from .rar import RarWriter, read_rar, write_rar
from .wim import write_wim
from .zipwriter import write_entries as _write_zip

FORMATS = {
    "rar": "RAR 4, stored", "cbr": "comic book RAR (RAR 4, stored)",
    "zip": "ZIP, stored or Deflate", "cbz": "comic book ZIP",
    "z": "Unix compress (one file)", "tar.z": "tar compressed with Unix compress", "taz": "same as .tar.Z",
    "tar": "tar, uncompressed",
    "cpio": "CPIO, newc", "wim": "Windows Imaging (WIM), uncompressed",
}

__all__ = [
    "FORMATS",
    "Archive",
    "CpioWriter",
    "EncryptedError",
    "Entry",
    "Item",
    "Member",
    "PackportError",
    "RarWriter",
    "Sources",
    "ZCompressor",
    "ZDecompressor",
    "ZWriter",
    "__version__",
    "accelerated",
    "collect",
    "compress",
    "decompress",
    "detect",
    "extract",
    "extract_cpio",
    "format_of",
    "open",
    "pack",
    "read_cpio",
    "read_rar",
    "tree",
    "write_cpio",
    "write_rar",
    "write_tar",
    "write_tar_z",
    "write_wim",
    "write_z",
    "write_zip",
]


def format_of(path) -> str:
    """The FORMATS key for an output file name, e.g. ``"tar.z"`` for ``backup.tar.Z``."""
    name = str(path).lower()
    for fmt in sorted(FORMATS, key=len, reverse=True):
        if name.endswith("." + fmt):
            return fmt
    raise PackportError(f"packport doesn't write {name.rsplit('.', 1)[-1]!r} files "
                        f"(it writes .{', .'.join(FORMATS)})")


def _refuse_same_file(out, entries: list[Entry]) -> None:
    if not isinstance(out, (str, os.PathLike)) or not os.path.exists(out):
        return
    for entry in entries:
        src = entry.source
        if isinstance(src, (str, os.PathLike)) and os.path.exists(src) and os.path.samefile(out, src):
            raise PackportError(f"Output {out} is the same file as input {src}; refusing to overwrite it")


def pack(out, sources: Sources, fmt: str | None = None) -> None:
    """Write ``sources`` to ``out``, choosing the format from its extension unless ``fmt`` is given.
    Every format takes anything ``collect`` accepts; ``.Z`` also takes plain bytes, and needs
    exactly one file. A previous output found while walking a source folder is skipped.
    Passing the output file explicitly as an input is still an error."""
    fmt = (fmt or format_of(out)).lower().lstrip(".")
    if fmt not in FORMATS:
        raise PackportError(f"Unknown format {fmt!r}")
    is_bytes = isinstance(sources, (bytes, bytearray, memoryview))
    if fmt == "z" and is_bytes:
        write_z(out, sources)
        return
    if is_bytes:
        raise PackportError(f"Don't know how to archive {sources!r}")
    output_identity = None
    if isinstance(out, (str, os.PathLike)) and os.path.isfile(out):
        output_identity = _identity(out)
        if not output_identity[1]:  # a drive that numbers no files: every file would look like this one
            output_identity = None
    entries = collect(sources, _output_identity=output_identity)
    _refuse_same_file(out, entries)
    if fmt in ("rar", "cbr"):
        write_rar(out, entries)
    elif fmt in ("zip", "cbz"):
        _write_zip(out, entries)
    elif fmt == "cpio":
        write_cpio(out, entries)
    elif fmt == "tar":
        write_tar(out, entries)
    elif fmt in ("tar.z", "taz"):
        write_tar_z(out, entries)
    elif fmt == "wim":
        write_wim(out, entries)
    elif fmt == "z":
        if len(entries) != 1 or entries[0].is_dir:
            raise PackportError(".Z holds a single file; for several files write a .tar.Z")
        write_z(out, entries[0].source)


def write_zip(out, sources: Sources) -> list[Entry]:
    """Write a ZIP or CBZ archive from anything ``collect`` accepts. Return the entries written."""
    entries = collect(sources)
    _refuse_same_file(out, entries)
    _write_zip(out, entries)
    return entries
