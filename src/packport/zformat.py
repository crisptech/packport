"""Unix compress (``.Z``): one file compressed with LZW, or a tar archive compressed that way
(``.tar.Z``, ``.taz``). ``compress(1)`` and ncompress write it; packport's own ``write_z`` and
``write_tar_z`` do too, and until now nothing read it back.

The stream is decompressed once, into a temporary file (bounded by ``spool_limit``, like an RPM's
payload), so a tar's members can be read in any order. The format itself is in ``lzw.py``.
"""

from __future__ import annotations

import tarfile
import tempfile

from .archive import Archive, Item, Source, Window, reader
from .entries import CHUNK, spool_limit
from .lzw import ZDecompressor

MAGIC = b"\x1f\x9d"
TAR_MAGIC_AT = 257  # "ustar" in a tar header


def _sniff(head: bytes, _source) -> bool:
    return head.startswith(MAGIC)


def _is_tar(buffer) -> bool:
    buffer.seek(TAR_MAGIC_AT)
    try:
        return buffer.read(5) == b"ustar"
    finally:
        buffer.seek(0)


def _inner_name(source) -> str:
    """The name of the file inside a plain ``.Z``: its own name without the ``.Z``."""
    name = getattr(source.path, "name", "") if getattr(source, "path", None) is not None else ""
    if not name:
        return "data"
    return name[:-2] if name.lower().endswith(".z") and len(name) > 2 else name


@reader("z", _sniff)
class CompressArchive(Archive):
    def __init__(self, source):
        super().__init__(source)
        self.tar: tarfile.TarFile | None = None
        self.spool = tempfile.TemporaryFile()  # noqa: SIM115 - closed by close()
        limit, got, pos = spool_limit(source, source.size), 0, 0
        decoder = ZDecompressor(max_size=limit)
        try:
            while True:
                chunk = source.read_at(pos, CHUNK)
                if not chunk:
                    break
                out = decoder.decompress(chunk)
                got += len(out)
                self.spool.write(out)
                pos += len(chunk)
            self.spool.write(decoder.flush())
        except BaseException:
            self.spool.close()
            raise
        self.spool.flush()
        self.data = Source(self.spool)
        try:
            if _is_tar(self.spool):
                self.tar = tarfile.open(fileobj=self.spool, mode="r:")  # noqa: SIM115 - closed by close()
                for info in self.tar.getmembers():
                    name = info.name
                    while name.startswith("./"):
                        name = name[2:]
                    name = name.lstrip("/")
                    if not name:
                        continue
                    kind = 0o040000 if info.isdir() else 0o100000 if info.isfile() else 0
                    self.members.append(Item(name, info.size, info.isdir(),
                                             info.linkname if info.issym() else None, float(info.mtime),
                                             info.mode | kind, ref=info))
            else:
                self.members = [Item(_inner_name(source), self.data.size)]
        except BaseException:
            self.close()
            raise

    def open_member(self, item: Item):
        if self.tar is not None:
            return self.tar.extractfile(item.ref)
        return Window(self.data, 0, item.size)

    def close(self) -> None:
        if self.tar is not None:
            self.tar.close()
        self.spool.close()
        super().close()
