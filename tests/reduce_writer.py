"""A Reduce (ZIP methods 2 to 5) encoder, for tests only: nothing modern writes the format, so the
decoder has nothing real to read. It follows APPNOTE.TXT 5.2 in the same order the decoder does, which is
what makes a round trip meaning there: the second stage is built first (LZ77 with DLE escapes), then the
follower sets are taken from that stream, then every byte of it is coded against its predecessor's set.
"""

import itertools

DLE = 144


class _Writer:
    """Bits, least significant first, as the format writes them."""

    def __init__(self) -> None:
        self.out = bytearray()
        self.acc = 0
        self.have = 0

    def put(self, value: int, bits: int) -> None:
        self.acc |= value << self.have
        self.have += bits
        while self.have >= 8:
            self.out.append(self.acc & 0xFF)
            self.acc >>= 8
            self.have -= 8

    def done(self) -> bytes:
        if self.have:
            self.out.append(self.acc & 0xFF)
        return bytes(self.out)


def _limits(factor: int) -> tuple[int, int]:
    """(longest match, farthest distance) a compression factor allows."""
    return (1 << (8 - factor)) - 1 + 255 + 3, ((1 << factor) - 1) * 256 + 256


def _stage(data: bytes, factor: int) -> bytes:
    """The LZ77 stage: literals, with a DLE byte written as DLE 0, and references as DLE, the length and
    distance packed into a byte (plus an extra one when the length runs out of bits), then the distance's
    low byte."""
    longest, farthest = _limits(factor)
    low = 8 - factor
    out = bytearray()
    at = 0
    while at < len(data):
        best_length = best_distance = 0
        limit = min(longest, len(data) - at)
        if limit >= 3:
            for start in range(max(0, at - farthest), at):
                length = 0
                while length < limit and data[start + length] == data[at + length]:
                    length += 1
                if length > best_length:
                    best_length, best_distance = length, at - start
                    if length == limit:
                        break
        if best_length >= 3 and ((best_distance - 1) >> 8) << low | (best_length - 3):
            # a first byte of zero after DLE means DLE itself, so a three-byte match with a distance
            # under 256 (which would code as a zero) is written out as literals instead
            value = (best_distance - 1) >> 8
            length = best_length - 3
            out.append(DLE)
            if length < (1 << low) - 1:
                out.append(value << low | length)
            else:
                out.append(value << low | ((1 << low) - 1))
                out.append(length - ((1 << low) - 1))
            out.append((best_distance - 1) & 0xFF)
            at += best_length
        else:
            out += bytes((DLE, 0)) if data[at] == DLE else bytes((data[at],))
            at += 1
    return bytes(out)


def _follower_sets(stage: bytes) -> list[list[int]]:
    """The bytes that followed each byte, in the order they were first seen, at most 32 of them."""
    sets: list[list[int]] = [[] for _ in range(256)]
    seen = [set() for _ in range(256)]
    for value, after in itertools.pairwise(stage):
        if after not in seen[value] and len(sets[value]) < 32:
            seen[value].add(after)
            sets[value].append(after)
    return sets


def reduce_encode(data: bytes, factor: int) -> bytes:
    """data packed with Reduce at compression factor 1 to 4, as its ZIP method's data."""
    stage = _stage(data, factor)
    sets = _follower_sets(stage)
    writer = _Writer()
    for value in range(255, -1, -1):  # S(255) first, S(0) last
        writer.put(len(sets[value]), 6)
        for member in sets[value]:
            writer.put(member, 8)
    previous = 0
    for value in stage:
        members = sets[previous]
        if not members:
            writer.put(value, 8)
        elif value in members:
            writer.put(0, 1)
            writer.put(members.index(value), max(1, (len(members) - 1).bit_length()))
        else:
            writer.put(1, 1)
            writer.put(value, 8)
        previous = value
    return writer.done()
