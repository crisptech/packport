"""Compound File Binary files (CFB, "OLE2"): the container of .msi, .msg, .doc, .xls and .ppt.

Written from Microsoft's [MS-CFB] specification. A file is a 512-byte header (version 3) or a
4096-byte one (version 4) followed by sectors of that size. The header holds the first 109 entries
of the DIFAT, which lists the sectors of the FAT; more entries continue in a chain of DIFAT
sectors. The FAT says, for every sector, which sector follows it in its stream. The directory is a
chain of 128-byte entries (name in UTF-16, type, a CLSID, the first sector and the size), laid out
as one red-black tree of siblings per storage (left, right, and child for a storage's own tree),
with the root entry first. Streams smaller than 4096 bytes live in 64-byte sectors of the mini
stream, which is the root entry's own data, chained through the mini FAT; larger streams use the
FAT directly. A version 3 file uses only the low 32 bits of a size.

`CompoundFile(path_or_bytes)` lists `streams()` as lists of names, depth first, each storage's
children sorted by name (code point order, the order olefile lists in; the file's own tree order is
by name length first and is only used to find the children).
Every chain is followed at most as far as the file has sectors and visits a sector once, every
size is checked against the file before anything is allocated, and the directory tree may not
reuse an entry, so a damaged or hostile file raises `PackportError` and never loops or allocates
more than the file's own size. A sector must be there whole: a file cut inside its last sector is
refused when a stream needs that sector.
"""

from __future__ import annotations

import os
import struct
import sys
import uuid
from array import array
from collections.abc import Iterator, Sequence
from typing import BinaryIO

from .entries import PackportError

MAGIC = bytes.fromhex("d0cf11e0a1b11ae1")
HEADER_SIZE = 512
ENTRY_SIZE = 128
MINI_SECTOR = 64
MINI_CUTOFF = 4096
MAXREGSECT, DIFSECT, FATSECT, ENDOFCHAIN, FREESECT = 0xFFFFFFFA, 0xFFFFFFFC, 0xFFFFFFFD, 0xFFFFFFFE, 0xFFFFFFFF
NOSTREAM = 0xFFFFFFFF
STORAGE, STREAM, ROOT = 1, 2, 5
MAX_DEPTH = 512  # storages nested deeper than this are refused (paths are held as tuples)

_HEADER = struct.Struct("<8s16sHHHHH6sIIIIIIIII")
_ENTRY = struct.Struct("<64sHBBIII16sIQQIQ")

Path = Sequence[str] | str


def _fail(what: str) -> PackportError:
    return PackportError(f"This compound file is damaged ({what})")


def is_cfb(source) -> bool:
    """True when the bytes, path or file object start with the compound file signature."""
    if isinstance(source, (bytes, bytearray, memoryview)):
        return bytes(source[:8]) == MAGIC
    if hasattr(source, "read") and hasattr(source, "seek"):
        pos = source.tell()
        try:
            source.seek(0)
            return source.read(8) == MAGIC
        finally:
            source.seek(pos)
    try:
        with open(os.fspath(source), "rb") as f:
            return f.read(8) == MAGIC
    except OSError:
        return False


def _guid(raw: bytes) -> str:
    return "" if not any(raw) else str(uuid.UUID(bytes_le=raw)).upper()


def _key(path: Path) -> tuple[str, ...]:
    parts = path.split("/") if isinstance(path, str) else list(path)
    return tuple(p.upper() for p in parts)


class _Entry:
    __slots__ = ("clsid", "kind", "name", "size", "start")

    def __init__(self, name: str, kind: int, clsid: str, start: int, size: int) -> None:
        self.name, self.kind, self.clsid, self.start, self.size = name, kind, clsid, start, size


class CompoundFile:
    """A compound file opened for reading, from a path, bytes or a binary file object.

    `streams()` lists every stream's path (a list of names), `size(path)` and `read(path)` give a
    stream's size and bytes, `exists(path)` is true for a stream or a storage, `root_clsid` is the
    root entry's CLSID ("" when it is all zeros), and a `with` block closes the file.
    A path is a list of names or one string with the names joined by "/"; names compare without
    regard to case.
    """

    def __init__(self, source) -> None:
        self._file: BinaryIO | None = None
        self._own = False
        self._mem: memoryview | None = None
        if isinstance(source, (bytes, bytearray, memoryview)):
            self._mem = memoryview(source).cast("B")
            self._length = len(self._mem)
        elif hasattr(source, "read") and hasattr(source, "seek"):
            self._file = source
            source.seek(0, 2)
            self._length = source.tell()
        else:
            try:
                self._file = open(os.fspath(source), "rb")  # noqa: SIM115 - closed by close()
            except OSError as exc:
                raise PackportError(f"Can't open the compound file ({exc})") from None
            self._own = True
            self._file.seek(0, 2)
            self._length = self._file.tell()
        try:
            self._mini: bytes | None = None
            self._open()
        except BaseException:
            self.close()
            raise

    # ----------------------------------------------------------------------------- the file
    def close(self) -> None:
        if self._own and self._file is not None:
            self._file.close()
        self._file = None
        self._mem = None

    def __enter__(self) -> CompoundFile:  # noqa: PYI034 - Self needs Python 3.11
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _read_at(self, offset: int, n: int) -> bytes:
        if offset < 0 or offset + n > self._length:
            raise _fail("the file is cut short")
        if self._mem is not None:
            return bytes(self._mem[offset:offset + n])
        if self._file is None:
            raise PackportError("The compound file is closed")
        self._file.seek(offset)
        data = self._file.read(n)
        if len(data) != n:
            raise _fail("the file is cut short")
        return data

    def _sectors(self, runs: list[tuple[int, int]]) -> bytes:
        ss = self.sector_size
        return b"".join(self._read_at((first + 1) * ss, count * ss) for first, count in runs)

    @staticmethod
    def _runs(sectors: list[int]) -> list[tuple[int, int]]:
        """Consecutive sector numbers folded into (first, count) runs, so each is one read."""
        runs: list[tuple[int, int]] = []
        for s in sectors:
            if runs and runs[-1][0] + runs[-1][1] == s:
                runs[-1] = (runs[-1][0], runs[-1][1] + 1)
            else:
                runs.append((s, 1))
        return runs

    # -------------------------------------------------------------------------- the header
    def _open(self) -> None:
        if self._length < HEADER_SIZE:
            raise _fail("the file is shorter than its header")
        head = self._read_at(0, HEADER_SIZE)
        if head[:8] != MAGIC:
            raise PackportError("This isn't a compound file (the signature is missing)")
        (_, clsid, _minor, major, order, shift, mini_shift, _, _dirs, n_fat, dir_start, _txn, cutoff,
         mini_start, _n_mini, difat_start, n_difat) = _HEADER.unpack_from(head)
        difat = struct.unpack_from("<109I", head, 76)
        if order != 0xFFFE:
            raise PackportError("This compound file's byte order isn't little-endian")
        if (major, shift) not in ((3, 9), (4, 12)):
            raise PackportError(f"This compound file's version isn't supported (version {major}, "
                                f"sector size 2^{shift})")
        if mini_shift != 6 or cutoff != MINI_CUTOFF:
            raise _fail("the mini stream sizes are wrong")
        self.version = major
        self.sector_size = 1 << shift
        self._clsid_raw = clsid
        ss = self.sector_size
        self._count = (self._length - ss) // ss  # whole sectors after the header
        if n_fat > self._count or n_difat > self._count or n_fat == 0:
            raise _fail("it declares more sectors than the file holds")

        # the FAT's sectors: 109 in the header, the rest in a chain of DIFAT sectors
        fat_sectors = [s for s in difat[:min(n_fat, 109)]]
        per = ss // 4 - 1
        s, seen = difat_start, set()
        for _ in range(n_difat):
            if len(fat_sectors) >= n_fat:
                break
            if s >= self._count or s in seen:
                raise _fail("the DIFAT chain is broken")
            seen.add(s)
            vals = struct.unpack(f"<{per + 1}I", self._read_at((s + 1) * ss, ss))
            fat_sectors.extend(vals[:per])
            s = vals[per]
        fat_sectors = fat_sectors[:n_fat]
        if len(fat_sectors) < n_fat:
            raise _fail("the DIFAT lists fewer FAT sectors than the header says")
        for s in fat_sectors:
            if s >= self._count:
                raise _fail("a FAT sector lies outside the file")
        self._fat = self._table(self._sectors(self._runs(fat_sectors)))

        # the mini FAT and the directory are chains through the FAT
        if mini_start == ENDOFCHAIN:
            self._minifat = array("I")
        else:
            self._minifat = self._table(self._sectors(self._runs(self._chain(mini_start, None))))
        raw = self._sectors(self._runs(self._chain(dir_start, None)))
        self._build_tree(raw)

    @staticmethod
    def _table(raw: bytes) -> array:
        table = array("I")
        table.frombytes(raw)
        if sys.byteorder == "big":
            table.byteswap()
        return table

    # ---------------------------------------------------------------------------- chains
    def _chain(self, start: int, count: int | None, table=None, limit: int | None = None) -> list[int]:
        """The sectors of a chain: `count` of them (an error if it ends sooner), or all up to
        ENDOFCHAIN. Never more than `limit` (the sectors there are), and none twice."""
        table = self._fat if table is None else table
        limit = self._count if limit is None else limit
        out: list[int] = []
        seen: set[int] = set()
        s = start
        while count is None or len(out) < count:
            if s == ENDOFCHAIN:
                if count is None:
                    break
                raise _fail("a stream's chain is shorter than its size")
            if s >= limit or s >= len(table):
                raise _fail("a chain points outside the file")
            if s in seen:
                raise _fail("a chain loops")
            seen.add(s)
            out.append(s)
            s = table[s]
        return out

    # --------------------------------------------------------------------- the directory
    def _build_tree(self, raw: bytes) -> None:
        entries = list(_ENTRY.iter_unpack(raw[:len(raw) // ENTRY_SIZE * ENTRY_SIZE]))
        if not entries or entries[0][2] != ROOT:
            raise _fail("the root entry is missing")
        total = len(entries)
        visited = {0}

        def entry(sid: int) -> tuple:
            if sid >= total:
                raise _fail("a directory entry points outside the directory")
            if sid in visited:
                raise _fail("the directory tree loops")
            visited.add(sid)
            e = entries[sid]
            if e[2] not in (STORAGE, STREAM):
                raise _fail("a directory entry has no type")
            if e[1] < 2 or e[1] > 64 or e[1] % 2:
                raise _fail("a directory entry's name length is wrong")
            return e

        def children(sid: int) -> Iterator[int]:
            """A storage's children by walking its tree (left, node, right), without recursion."""
            stack: list[int] = []
            node = sid
            while stack or node != NOSTREAM:
                while node != NOSTREAM:
                    e = entry(node)
                    stack.append(node)
                    node = e[4]
                node = stack.pop()
                yield node
                node = entries[node][5]

        root = entries[0]
        self._root = _Entry("Root Entry", ROOT, _guid(root[7]), root[11], self._size(root[12]))
        self.root_clsid = self._root.clsid
        self._order: list[tuple[tuple[str, ...], _Entry]] = []
        self._index: dict[tuple[str, ...], _Entry] = {}
        def ordered(sid: int) -> Iterator[int]:
            if sid == NOSTREAM:
                return iter(())
            return iter(sorted(children(sid), key=lambda i: entries[i][0][:entries[i][1] - 2].decode("utf-16-le", "replace")))

        frames = [((), ordered(root[6]))]
        while frames:
            prefix, it = frames[-1]
            sid = next(it, None)
            if sid is None:
                frames.pop()
                continue
            e = entries[sid]
            name = e[0][:e[1] - 2].decode("utf-16-le", "replace")
            node = _Entry(name, e[2], _guid(e[7]), e[11], self._size(e[12]))
            path = (*prefix, name)
            self._order.append((path, node))
            self._index.setdefault(tuple(p.upper() for p in path), node)
            if node.kind == STORAGE and e[6] != NOSTREAM:
                if len(frames) >= MAX_DEPTH:
                    raise _fail("storages are nested too deep")
                frames.append((path, ordered(e[6])))

    def _size(self, size: int) -> int:
        return size & 0xFFFFFFFF if self.version == 3 else size

    # ------------------------------------------------------------------------ the public API
    def streams(self) -> list[list[str]]:
        """Every stream's path as a list of names: depth first, each storage's children sorted by name."""
        return [list(p) for p, e in self._order if e.kind == STREAM]

    def storages(self) -> list[list[str]]:
        """Every storage's path, in the same order as `streams()`."""
        return [list(p) for p, e in self._order if e.kind == STORAGE]

    def _find(self, path: Path) -> _Entry | None:
        return self._index.get(_key(path))

    def exists(self, path: Path) -> bool:
        """True when the path names a stream or a storage."""
        return self._find(path) is not None

    def is_stream(self, path: Path) -> bool:
        e = self._find(path)
        return e is not None and e.kind == STREAM

    def _stream(self, path: Path) -> _Entry:
        e = self._find(path)
        if e is None or e.kind != STREAM:
            raise PackportError(f"There is no stream {path if isinstance(path, str) else '/'.join(path)!r}")
        return e

    def size(self, path: Path) -> int:
        """The stream's size in bytes, as the directory states it."""
        return self._stream(path).size

    def clsid(self, path: Path) -> str:
        """A stream's or storage's CLSID ("" when all zeros)."""
        e = self._find(path)
        if e is None:
            raise PackportError(f"There is no entry {path if isinstance(path, str) else '/'.join(path)!r}")
        return e.clsid

    def read(self, path: Path) -> bytes:
        """The stream's bytes."""
        e = self._stream(path)
        size = e.size
        if size == 0:
            return b""
        if size < MINI_CUTOFF:
            return self._read_mini(e)
        ss = self.sector_size
        need = -(-size // ss)
        if need > self._count:
            raise _fail("a stream is larger than the file")
        return self._sectors(self._runs(self._chain(e.start, need)))[:size]

    def _read_mini(self, e: _Entry) -> bytes:
        if self._mini is None:
            root = self._root
            ss = self.sector_size
            need = -(-root.size // ss)
            if need > self._count:
                raise _fail("the mini stream is larger than the file")
            self._mini = self._sectors(self._runs(self._chain(root.start, need)))[:root.size]
        mini = self._mini
        need = -(-e.size // MINI_SECTOR)
        sectors = self._chain(e.start, need, self._minifat, len(mini) // MINI_SECTOR)
        return b"".join(mini[first * MINI_SECTOR:(first + n) * MINI_SECTOR]
                        for first, n in self._runs(sectors))[:e.size]
