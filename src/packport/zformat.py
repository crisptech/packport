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
from .entries import CHUNK, PackportError, spool_limit
from .lzw import ZDecompressor

MAGIC = b"\x1f\x9d"
BLOCK = 512


def _sniff(head: bytes, _source) -> bool:
    return head.startswith(MAGIC)


def _is_tar(buffer) -> bool:
    """Whether the unpacked data starts with a tar header: one whose checksum is right. That takes
    a pre-POSIX (v7) tar, which has no "ustar" at offset 257, and leaves out a plain file that
    happens to have those five bytes there."""
    buffer.seek(0)
    try:
        tarfile.TarInfo.frombuf(buffer.read(BLOCK), tarfile.ENCODING, "surrogateescape")
    except tarfile.HeaderError:
        return False
    finally:
        buffer.seek(0)
    return True


def _inner_name(source) -> str:
    """The name of the file inside a plain ``.Z``: its own name without the ``.Z``."""
    name = getattr(source.path, "name", "") if getattr(source, "path", None) is not None else ""
    if not name:
        return "data"
    return name[:-2] if name.lower().endswith(".z") and len(name) > 2 else name


def _clean(name: str) -> str:
    while name.startswith("./"):
        name = name[2:]
    return name.lstrip("/")


@reader("z", _sniff)
class CompressArchive(Archive):
    def __init__(self, source):
        super().__init__(source)
        self.tar: tarfile.TarFile | None = None
        self.spool = tempfile.TemporaryFile()  # noqa: SIM115 - closed by close()
        pos = 0
        decoder = ZDecompressor(max_size=spool_limit(source, source.size))
        try:
            while True:
                chunk = source.read_at(pos, CHUNK)
                if not chunk:
                    break
                pos += len(chunk)
                # a megabyte of codes can be gigabytes of output: take it a megabyte at a time
                out = decoder.decompress(chunk, CHUNK)
                while out:
                    self.spool.write(out)
                    out = decoder.decompress(b"", CHUNK)
            self.spool.write(decoder.flush())
        except BaseException:
            self.spool.close()
            raise
        self.spool.flush()
        self.data = Source(self.spool)
        try:
            if _is_tar(self.spool):
                self._read_tar()
            else:
                self.members = [Item(_inner_name(source), self.data.size)]
        except BaseException:
            self.close()
            raise

    def _read_tar(self) -> None:
        try:
            self.tar = tarfile.open(fileobj=self.spool, mode="r:")  # noqa: SIM115 - closed by close()
            infos = self.tar.getmembers()
        except tarfile.TarError as e:
            raise PackportError(f"The tar archive inside the .Z file is damaged ({e})") from None
        # tarfile stops without a word at a header it can't read, unless it is the first one:
        # what should be there is the end of the data, or the block of zeros that ends a tar
        self.spool.seek(self.tar.offset)
        if self.spool.read(BLOCK).strip(b"\0"):
            raise PackportError(f"The tar archive inside the .Z file is damaged (bad header at byte "
                                f"{self.tar.offset:,})")
        files: dict[str, tarfile.TarInfo] = {}
        for info in infos:
            name = _clean(info.name)
            if not name:
                continue
            if info.isfile():
                files[name] = info
            target = files.get(_clean(info.linkname)) if info.islnk() else None
            if target is not None:
                # a hard link is another name for a file already listed: the same data again
                self.members.append(Item(name, target.size, False, None, float(info.mtime),
                                         target.mode | 0o100000, ref=target))
                continue
            kind = 0o040000 if info.isdir() else 0o100000 if info.isfile() else 0
            self.members.append(Item(name, info.size, info.isdir(),
                                     info.linkname if info.issym() else None, float(info.mtime),
                                     info.mode | kind, ref=info))

    def open_member(self, item: Item):
        if self.tar is not None:
            try:
                return self.tar.extractfile(item.ref)
            except tarfile.TarError as e:
                raise PackportError(f"{item.name}: the tar archive inside the .Z file is damaged ({e})") from None
        return Window(self.data, 0, item.size)

    def close(self) -> None:
        if self.tar is not None:
            self.tar.close()
        self.spool.close()
        super().close()
