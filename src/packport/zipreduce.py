"""ZIP's Reduce (methods 2 to 5): the follower-set coder PKWARE's APPNOTE.TXT describes in section 5.2.

Two stages, as the application note has them. The bytes of the first stage are coded against 256 follower
sets, the bytes that came after each byte (up to 32 of them, in the order they were first seen); the sets go
out from S(255) down to S(0), each as a 6-bit size and that many 8-bit bytes. A byte whose predecessor has
no followers costs its 8 bits; otherwise one bit says "not one of them" (then the 8 bits) or "one of them"
(and log2(N) bits of index, at least one). The second stage is read again as LZ77: 144 (DLE) starts a reference, a zero
after it stands for 144 itself, and otherwise the low 8-factor bits of the next byte (plus a byte when they
are all ones) are the length and the rest of that byte with the one after it the distance. There is no end
marker: the member's size says when to stop. Bits are read least significant first.
"""

from __future__ import annotations

from collections.abc import Iterator

from . import entries
from .entries import PackportError
from .pkzip1 import _Bits

DLE = 144
WINDOW = 4096  # the widest reference a compression factor allows (factor 4: 16 * 256)


def unreduce_iter(data, size: int, factor: int) -> Iterator[bytes]:
    """Reduce (bytes or a readable) at compression factor 1 to 4: size bytes, a piece at a time."""
    bits = _Bits(data)
    followers = [b""] * 256
    for value in range(255, -1, -1):  # the sets come in reverse order, S(255) first
        count = bits.get(6)
        if count > 32:
            raise PackportError("The archive is damaged (a Reduce follower set is too large)")
        followers[value] = bytes(bits.get(8) for _ in range(count))
    # a set of one still takes an index bit, as deark and hwzip read it (ozur_func_B: 1 bit for 1 or 2 members)
    widths = [max(1, (len(members) - 1).bit_length()) if members else 0 for members in followers]
    last = 0  # the byte before the first one is a zero

    def next_byte() -> int:
        nonlocal last
        members = followers[last]
        if not members or bits.get(1):  # no set, or one bit says the byte isn't in it
            value = bits.get(8)
        else:
            index = bits.get(widths[last])
            if index >= len(members):
                raise PackportError("The archive is damaged (a Reduce index past its follower set)")
            value = members[index]
        last = value
        return value

    low = 8 - factor  # bits of the first byte after DLE that hold the length
    longest = (1 << low) - 1  # all ones: the length needs another byte
    out = bytearray(WINDOW)  # zeros before the start of the data
    given = WINDOW
    total = 0
    piece = entries.CHUNK
    while total + len(out) - given < size:
        value = next_byte()
        if value != DLE:
            out.append(value)
        else:
            first = next_byte()
            if first == 0:  # a zero after DLE is DLE itself
                out.append(DLE)
            else:
                length = first & longest
                if length == longest:
                    length += next_byte()
                length += 3
                distance = (first >> low) * 256 + next_byte() + 1
                start = len(out) - distance
                for k in range(length):
                    out.append(out[start + k])
        if len(out) - given >= piece:
            chunk = bytes(out[given:given + size - total])
            total += len(chunk)
            yield chunk
            del out[:len(out) - WINDOW]
            given = len(out)
    if len(out) > given and total < size:
        yield bytes(out[given:given + size - total])
