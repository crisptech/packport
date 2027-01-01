"""LZO1X decompression, the LZO a squashfs image uses (compressor 3; old routers and embedded
firmware are full of them).

Written from the stream format as the Linux kernel documents it (Documentation/staging/lzo.rst).
The data is a run of instructions, each either a string of literals or a copy of bytes already
written. What an instruction byte means depends on the high bits that are set:

- ``1 L L D D D S S`` and ``0 1 L D D D S S``: copy 5 to 8, or 3 to 4, bytes from at most 2 KB
  back; one more byte holds the rest of the distance.
- ``0 0 1 L L L L L``: copy from at most 16 KB back. The length is in the byte, or 0 for "longer:
  count the zero bytes that follow"; two bytes hold the distance.
- ``0 0 0 1 H L L L``: copy from 16 to 48 KB back, the same way. A distance of exactly 16 KB ends
  the stream.
- ``0 0 0 0 . . . .``: after a copy that brought no literals with it, a long string of literals;
  otherwise a 2-byte or 3-byte copy, depending on how many literals the last instruction copied.

The low two bits ``S S`` of a copy's last byte say how many literals (0 to 3) follow it directly.
The first byte of the stream is read differently: 18 and up is a literal count plus 17.
"""

from __future__ import annotations

from .entries import PackportError

END_DISTANCE = 16384


def lzo1x_block(data: bytes, limit: int) -> bytes:
    """Decompress one LZO1X stream into at most ``limit`` bytes. Damaged data (a copy from before
    the start, input that ends early, output past the limit, no end marker) raises PackportError."""
    out = bytearray()
    i, n = 0, len(data)

    def cut() -> PackportError:
        return PackportError("The LZO data is cut short")

    def literals(count: int) -> None:
        nonlocal i
        if i + count > n:
            raise cut()
        if len(out) + count > limit:
            raise PackportError("The LZO data is damaged (it unpacks to more than its block)")
        out.extend(data[i:i + count])
        i += count

    def longer(base: int) -> int:
        """A length that didn't fit in its instruction: 255 for each zero byte, then one more byte."""
        nonlocal i
        start = i
        while i < n and data[i] == 0:
            i += 1
        if i >= n:
            raise cut()
        i += 1
        return base + 255 * (i - 1 - start) + data[i - 1]

    def copy(distance: int, length: int) -> None:
        start = len(out) - distance
        if start < 0:
            raise PackportError("The LZO data is damaged (a copy from before the start)")
        if len(out) + length > limit:
            raise PackportError("The LZO data is damaged (it unpacks to more than its block)")
        if distance >= length:
            out.extend(out[start:start + length])
        else:  # the copy overlaps what it writes: a repeating pattern
            pattern = bytes(out[start:])
            out.extend((pattern * (length // distance + 1))[:length])

    if not n:
        raise cut()
    state = 0  # literals the last instruction copied: 0 to 3, or 4 for "a long string"
    if data[0] > 17:
        i = 1
        count = data[0] - 17
        literals(count)
        state = min(count, 4)
    while True:
        if i >= n:
            raise cut()
        op = data[i]
        i += 1
        if op < 16:
            if state == 0:
                literals(3 + op if op else longer(18))
                state = 4
                continue
            if i >= n:
                raise cut()
            if state == 4:
                distance, length = (data[i] << 2) + (op >> 2) + 2049, 3
            else:
                distance, length = (data[i] << 2) + (op >> 2) + 1, 2
            i += 1
            state = op & 3
        elif op < 64:
            if op < 32:
                length = 2 + (op & 7 if op & 7 else longer(7))
                far = END_DISTANCE + ((op & 8) << 11)
            else:
                length = 2 + (op & 31 if op & 31 else longer(31))
                far = 1
            if i + 2 > n:
                raise cut()
            word = data[i] | data[i + 1] << 8
            i += 2
            distance = far + (word >> 2)
            state = word & 3
            if distance == END_DISTANCE and op < 32:
                if length != 3 or i != n:
                    raise PackportError("The LZO data is damaged (its end marker)")
                return bytes(out)
        else:
            if i >= n:
                raise cut()
            length = 5 + ((op >> 5) & 3) if op & 128 else 3 + ((op >> 5) & 1)
            distance = (data[i] << 3) + ((op >> 2) & 7) + 1
            i += 1
            state = op & 3
        copy(distance, length)
        literals(state)
