"""The PKWARE Data Compression Library's Implode (ZIP method 10), which PKZIP used for its 2.5 archives.

Not PKZIP 1's Implode (method 6, pkzip1.py) but the older library's own format, as Ben Rudiak-Gould
described it in comp.compression and the zlib project's `blast` reads it: two header bytes (whether
literals are coded at all, then the dictionary size as its base-2 logarithm minus six, so 1 to 4 KB of
window), then a stream of a bit per token, 1 for a literal and 0 for a reference. The literal, length and
distance codes are three trees the format fixes rather than stores, each sent as the same run-length coded
bit lengths the ZIP Implode uses (a nibble of count minus one, a nibble of length), and a reference copies
from its distance back with the window's extra bits below it. A length of 519 ends the stream. Bits are read
least significant first; the codes themselves most significant bit first.
"""

from __future__ import annotations

from collections.abc import Iterator

from . import entries
from .entries import PackportError
from .pkzip1 import _Bits

# The three fixed trees: (count - 1) in the high nibble, the length in the low nibble, as ZIP's Implode
# sends its own trees.
LITERAL_LENGTHS = bytes((
    11, 124, 8, 7, 28, 7, 188, 13, 76, 4, 10, 8, 12, 10, 12, 10, 8, 23, 8,
    9, 7, 6, 7, 8, 7, 6, 55, 8, 23, 24, 12, 11, 7, 9, 11, 12, 6, 7, 22, 5,
    7, 24, 6, 11, 9, 6, 7, 22, 7, 11, 38, 7, 9, 8, 25, 11, 8, 11, 9, 12,
    8, 12, 5, 38, 5, 38, 5, 11, 7, 5, 6, 21, 6, 10, 53, 8, 7, 24, 10, 27,
    44, 253, 253, 253, 252, 252, 252, 13, 12, 45, 12, 45, 12, 61, 12, 45,
    44, 173))
LENGTH_LENGTHS = bytes((2, 35, 36, 53, 38, 23))
DISTANCE_LENGTHS = bytes((2, 20, 53, 230, 247, 151, 248))
LENGTH_BASE = (3, 2, 4, 5, 6, 7, 8, 9, 10, 12, 16, 24, 40, 72, 136, 264)
LENGTH_EXTRA = (0, 0, 0, 0, 0, 0, 0, 0, 1, 2, 3, 4, 5, 6, 7, 8)
END = 519  # the length that ends the stream
MAX_BITS = 13


def _tree(rep: bytes, count: int) -> dict[tuple[int, int], int]:
    """One of the fixed trees as {(length, code read most significant bit first): value}.

    The codes are counted up from the longest, as APPNOTE.TXT 5.3.8 has them for ZIP's Implode: the values
    the format's own table lists (length 3 is "11", length 2 is "101") come out of it exactly.
    """
    lengths = []
    for byte in rep:
        lengths += [byte & 0x0F] * ((byte >> 4) + 1)
    if len(lengths) != count:
        raise PackportError("The archive is damaged (an Implode tree)")  # packport's own table, so never
    order = sorted(range(count), key=lambda value: lengths[value])  # shortest first, then by value
    codes = [0] * count
    code = step = last = 0
    for value in reversed(order):  # the longest codes are counted up from zero
        code += step
        if lengths[value] != last:
            last = lengths[value]
            step = 1 << (16 - last)
        codes[value] = code
    return {(lengths[value], (codes[value] >> (16 - lengths[value])) & ((1 << lengths[value]) - 1)): value
            for value in range(count)}


def _read(bits: _Bits, table: dict[tuple[int, int], int]) -> int:
    code = 0
    for length in range(1, MAX_BITS + 1):
        code = code << 1 | bits.get(1)
        value = table.get((length, code))
        if value is not None:
            return value
    raise PackportError("The archive is damaged (an Implode code)")


def implode_iter(data, size: int) -> Iterator[bytes]:
    """The PKWARE Data Compression Library's Implode (bytes or a readable): size bytes, a piece at a time."""
    bits = _Bits(data)
    literals = bits.get(8)
    if literals > 1:
        raise PackportError("The archive is damaged (a DCL Implode header)")
    window_bits = bits.get(8)
    if not 4 <= window_bits <= 6:
        raise PackportError("The archive is damaged (a DCL Implode dictionary size)")
    literal_tree = _tree(LITERAL_LENGTHS, 256) if literals else None
    length_tree = _tree(LENGTH_LENGTHS, 16)
    distance_tree = _tree(DISTANCE_LENGTHS, 64)
    window = 1 << (window_bits + 6)  # 1, 2 or 4 KB
    out = bytearray(window)  # zeros before the start of the data
    given = window
    total = 0
    piece = entries.CHUNK
    while total + len(out) - given < size:
        if not bits.get(1):  # a zero bit starts a literal, a one a reference
            out.append(_read(bits, literal_tree) if literal_tree else bits.get(8))
        else:
            symbol = _read(bits, length_tree)
            length = LENGTH_BASE[symbol] + bits.get(LENGTH_EXTRA[symbol])
            if length == END:
                break
            extra = 2 if length == 2 else window_bits  # a two-byte match has two extra distance bits
            distance = (_read(bits, distance_tree) << extra | bits.get(extra)) + 1
            start = len(out) - distance
            for k in range(length):
                out.append(out[start + k])
        if len(out) - given >= piece:
            chunk = bytes(out[given:given + size - total])
            total += len(chunk)
            yield chunk
            del out[:len(out) - window]
            given = len(out)
    if len(out) > given and total < size:
        yield bytes(out[given:given + size - total])
