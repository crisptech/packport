"""ZIP's oldest methods: Reduce (2 to 5) and the PKWARE Data Compression Library's Implode (10).

No modern tool writes either, so `reduce_writer` and `dcl_writer` (tests only, never shipped) pack the
data and packport has to read it back. The Implode decoder also reads the one sample the format has, the
byte stream Ben Rudiak-Gould's description of it gives.
"""

import struct
import zlib

import pytest
from dcl_writer import implode_encode
from reduce_writer import reduce_encode

import packport
from packport.dclimplode import (
    DISTANCE_LENGTHS,
    LENGTH_LENGTHS,
    LITERAL_LENGTHS,
    _tree,
    implode_iter,
)
from packport.entries import PackportError
from packport.zipreduce import unreduce_iter

SAMPLE = (b"hello hello hello world\n" * 20 + bytes(range(256)) + b"\x90\x90\x90abc"
          + b"A" * 200 + b"abababab" * 30 + bytes(range(255, -1, -1)))


def _archive(name: str, data: bytes, packed: bytes, method: int) -> bytes:
    """A ZIP holding one member, packed with the method given (the ones zipfile won't write)."""
    named = name.encode()
    crc = zlib.crc32(data) & 0xFFFFFFFF
    local = struct.pack("<4sHHHHHIIIHH", b"PK\x03\x04", 20, 0, method, 0, 0, crc, len(packed), len(data),
                        len(named), 0) + named + packed
    central = struct.pack("<4sHHHHHHIIIHHHHHII", b"PK\x01\x02", 20, 20, 0, method, 0, 0, crc, len(packed),
                          len(data), len(named), 0, 0, 0, 0, 0, 0) + named
    end = struct.pack("<4sHHHHIIH", b"PK\x05\x06", 0, 0, 1, 1, len(central), len(local), 0)
    return local + central + end


@pytest.mark.parametrize("factor, method", [(1, 2), (2, 3), (3, 4), (4, 5)])
def test_a_reduce_member_reads_back_byte_for_byte(factor, method):
    raw = _archive("notes.txt", SAMPLE, reduce_encode(SAMPLE, factor), method)
    with packport.open(raw) as archive:
        assert archive.read("notes.txt") == SAMPLE


def test_the_documented_implode_sample():
    # Ben Rudiak-Gould's description of the format (comp.compression, 2001) and zlib's blast: a literal
    # "A", a literal "I", then 11 bytes from one back, then the end
    assert b"".join(implode_iter(bytes.fromhex("00048224258f807f"), 13)) == b"AIAIAIAIAIAIA"


@pytest.mark.parametrize("literals", [False, True])
@pytest.mark.parametrize("window_bits", [4, 5, 6])
def test_an_implode_member_reads_back_byte_for_byte(literals, window_bits):
    packed = implode_encode(SAMPLE, literals, window_bits)
    raw = _archive("notes.txt", SAMPLE, packed, 10)
    with packport.open(raw) as archive:
        assert archive.read("notes.txt") == SAMPLE


def test_the_three_implode_trees_are_complete():
    # each tree the format fixes must leave no code unused: 32^-1 codes at its leaf lengths add up to one
    for rep, count in ((LITERAL_LENGTHS, 256), (LENGTH_LENGTHS, 16), (DISTANCE_LENGTHS, 64)):
        lengths = []
        for byte in rep:
            lengths += [byte & 0x0F] * ((byte >> 4) + 1)
        assert len(lengths) == count
        assert sum(2.0 ** -length for length in lengths) == pytest.approx(1.0)
        assert len(_tree(rep, count)) == count


@pytest.mark.parametrize("factor", [1, 4])
def test_a_damaged_reduce_member_raises_only_packport_error(factor):
    packed = reduce_encode(SAMPLE, factor)
    for cut in (2, len(packed) // 2, len(packed) - 1):
        with pytest.raises(PackportError):
            b"".join(unreduce_iter(packed[:cut], len(SAMPLE), factor))


def _lsb_first(fields: list[tuple[int, int]]) -> bytes:
    """(value, width) fields packed least significant bit first, the way Reduce stores them."""
    bits = [value >> i & 1 for value, width in fields for i in range(width)]
    return bytes(sum(bit << i for i, bit in enumerate(bits[at:at + 8])) for at in range(0, len(bits), 8))


def test_a_one_member_follower_set_takes_one_index_bit():
    # built by hand, not by reduce_writer: S(255) to S(1) empty, S(0) = ['A']; then "A" as flag 0 and a
    # 1-bit index 0 (deark's and hwzip's width for a set of one), and "B" as its 8 bits (S('A') is empty)
    packed = _lsb_first([(0, 6)] * 255 + [(1, 6), (ord("A"), 8), (0, 1), (0, 1), (ord("B"), 8)])
    assert b"".join(unreduce_iter(packed, 2, 1)) == b"AB"
    with packport.open(_archive("ab.txt", b"AB", packed, 2)) as a:
        assert a.read("ab.txt") == b"AB"


def test_a_reduce_follower_set_too_large_is_refused():
    # the first six bits are S(255)'s size, which is at most 32
    with pytest.raises(PackportError):
        b"".join(unreduce_iter(bytes([0b100001, 0, 0, 0]), 4, 1))


@pytest.mark.parametrize("header", [b"\x02\x06", b"\x00\x07", b"\x00\x03"])
def test_a_bad_implode_header_is_refused(header):
    with pytest.raises(PackportError):
        b"".join(implode_iter(header + bytes(8), 4))


def test_a_truncated_implode_member_is_refused():
    packed = implode_encode(SAMPLE, False, 6)
    with pytest.raises(PackportError):
        b"".join(implode_iter(packed[:len(packed) // 2], len(SAMPLE)))
