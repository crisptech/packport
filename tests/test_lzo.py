"""LZO1X, the LZO of a squashfs image: the decoder against streams liblzo wrote (kept here as hex,
and compressed fresh where the lzo module is installed), against the test-only compressor in
squashfs_writer.py, against an image mksquashfs made, and against damaged streams."""

import os
import random
import shutil
import subprocess

import pytest
from squashfs_writer import lzo1x_compress

import packport
from packport import PackportError
from packport.lzo import lzo1x_block

MKSQUASHFS = shutil.which("mksquashfs")
SEED = bytes(range(40, 80))
PLAIN = {
    "empty": b"",
    "one": b"a",
    "text": b"the quick brown fox jumps over the lazy dog; the lazy dog sleeps; the quick fox jumps again",
    "run": b"ab" + b"z" * 600 + b"ab",
    "far": SEED + bytes(20000) + SEED + b"!",
    "near": b"abcdefgh" + b"XY" + b"abc" + b"Q" + b"defgh" + b"12" + b"bc" + b"7",
}
# what liblzo 2.10 (through python-lzo, lzo.compress(data, level, False)) wrote for each
LIBLZO = {
    # the end marker alone
    ("empty", 9): "110000",
    ("one", 9): "1261110000",
    # long literals, copies of 3 to 4 and 5 to 8 bytes from close by, and one from within 16 KB
    ("text", 1): "000d74686520717569636b2062726f776e20666f78206a756d7073206f766572207803066c617a7920646f673b2b34000420"
                 "736c65657073b0020003717569636b20666f78206a756d707320616761696e110000",
    ("text", 9): "3074686520717569636b2062726f776e20666f78206a756d7073206f766572207803066c617a7920646f673b2b34000420"
                 "736c65657073b002a40828ec0002616761696e110000",
    # a copy that overlaps what it writes, with a length that runs into extra bytes
    ("run", 1): "0361627a7a7a7a2000002500000f7a7a7a7a7a7a7a7a7a7a7a7a7a7a7a7a6162110000",
    ("run", 9): "1461627a2000003802006162110000",
    # a copy from more than 16 KB back
    ("far", 1): "001828292a2b2c2d2e2f303132333435363738393a3b3c3d3e3f404142434445464748494a4b4c4d4e4f0000200000" + "00" * 76
                + "4b0400101320390a4445464748494a4b4c4d4e4f21110000",
    # a 2-byte copy, which only follows an instruction that brought 1 to 3 literals
    ("near", 9): "1b616263646566676858594501518a013132050237110000",
}


@pytest.mark.parametrize("name, level", sorted(LIBLZO))
def test_streams_liblzo_wrote_decode(name, level):
    packed = bytes.fromhex(LIBLZO[name, level])
    assert lzo1x_block(packed, len(PLAIN[name])) == PLAIN[name]


def _long_literals(lits: bytes) -> bytes:
    zeros, last = divmod(len(lits) - 18 - 1, 255)
    return b"\0" + bytes(zeros) + bytes([last + 1]) + lits


@pytest.mark.parametrize("distance", [2049, 2050, 2500, 3072])
def test_a_three_byte_copy_after_a_long_literal_string(distance):
    """liblzo writes this form rarely: after 4 or more literals, ``0 0 0 0 D D S S`` and one byte
    are a 3-byte copy from 2049 to 3072 bytes back."""
    rng = random.Random(distance)
    lits = rng.randbytes(3100)
    d = distance - 2049
    packed = _long_literals(lits) + bytes([(d & 3) << 2 | 1, d >> 2]) + b"!" + b"\x11\0\0"
    start = len(lits) - distance
    assert lzo1x_block(packed, 4000) == lits + lits[start:start + 3] + b"!"


def _samples():
    rng = random.Random(2)
    words = [bytes(rng.choice(b"abcdef") for _ in range(rng.randint(1, 12))) for _ in range(500)]
    yield from (b"", b"a", b"ab", b"abc", b"abcd", b"a" * 5, bytes(300), b"ab" * 40_000, rng.randbytes(70_000),
                rng.randbytes(18), rng.randbytes(19), rng.randbytes(238), rng.randbytes(239),
                b" ".join(rng.choice(words) for _ in range(30_000)))
    for _ in range(60):
        yield b"".join(rng.choice([rng.randbytes(rng.randint(1, 30)), bytes([rng.randrange(256)]) * rng.randint(1, 400),
                                   rng.choice(words) * rng.randint(1, 50)]) for _ in range(rng.randint(1, 40)))


def test_what_the_test_compressor_writes_reads_back():
    for data in _samples():
        assert lzo1x_block(lzo1x_compress(data), len(data)) == data


def test_the_test_compressor_does_compress():
    """Else the made image would hold every block stored, and no LZO would be decoded."""
    assert len(lzo1x_compress(b"ab" * 40_000)) < 400
    assert len(lzo1x_compress(b"file 7 " * 100)) < 40


def test_liblzo_agrees_both_ways():
    lzo = pytest.importorskip("lzo")
    for data in _samples():
        for level in (1, 9):
            assert lzo1x_block(lzo.compress(data, level, False), len(data)) == data
        assert lzo.decompress(lzo1x_compress(data), False, max(len(data), 1)) == data


def test_output_past_the_limit_is_refused():
    packed = bytes.fromhex(LIBLZO["run", 9])
    for limit in (0, 1, 2, 3, 603):
        with pytest.raises(PackportError, match="more than its block"):
            lzo1x_block(packed, limit)
    assert len(lzo1x_block(packed, 604)) == 604


def test_a_copy_from_before_the_start_is_refused():
    with pytest.raises(PackportError, match="before the start"):
        lzo1x_block(bytes.fromhex("1261" "2100" "0400" "110000"), 100)  # 1 literal, then a copy from 2 back


@pytest.mark.parametrize("packed", [b"", b"\x11", b"\x11\0", b"\x12", b"\x30abc", b"\x12a", b"\x12a\x21", b"\0", b"\0\0\0"])
def test_a_stream_that_ends_early_is_refused(packed):
    with pytest.raises(PackportError, match="cut short"):
        lzo1x_block(packed, 1000)


def test_bytes_after_the_end_marker_are_refused():
    with pytest.raises(PackportError, match="end marker"):
        lzo1x_block(bytes.fromhex("1261110000") + b"x", 100)


def test_damaged_streams_raise_packport_error_only():
    rng = random.Random(4)
    for name, level in sorted(LIBLZO):
        good = bytes.fromhex(LIBLZO[name, level])
        limit = len(PLAIN[name])
        for cut in range(len(good)):
            with pytest.raises(PackportError):
                lzo1x_block(good[:cut], limit)
        for _ in range(300):
            bad = bytearray(good)
            for _ in range(rng.randint(1, 3)):
                bad[rng.randrange(len(bad))] = rng.randrange(256)
            try:
                assert len(lzo1x_block(bytes(bad), limit)) <= limit
            except PackportError:
                pass
    for _ in range(2000):
        junk = rng.randbytes(rng.randint(1, 60))
        try:
            assert len(lzo1x_block(junk, 500)) <= 500
        except PackportError:
            pass


@pytest.mark.skipif(MKSQUASHFS is None, reason="mksquashfs isn't installed")
@pytest.mark.parametrize("options", [[], ["-b", "4096"], ["-Xalgorithm", "lzo1x_1"], ["-no-fragments"]])
def test_an_image_mksquashfs_made_with_lzo_reads_byte_for_byte(tmp_path, options):
    rng = random.Random(6)
    words = [bytes(rng.choice(b"abcdefghij") for _ in range(rng.randint(1, 12))) for _ in range(400)]
    files = {"text.txt": b" ".join(rng.choice(words) for _ in range(60_000)), "d/random.bin": rng.randbytes(200_000),
             "d/zeros.bin": bytes(300_000), "tiny": b"x", "empty": b"",
             **{f"many/f{k:03d}": (b"file %d " % k) * k for k in range(100)}}
    tree = tmp_path / "tree"
    for name, body in files.items():
        (tree / name).parent.mkdir(parents=True, exist_ok=True)
        (tree / name).write_bytes(body)
    image = tmp_path / "t.sqfs"
    done = subprocess.run([MKSQUASHFS, os.fspath(tree), os.fspath(image), "-comp", "lzo", "-noappend", "-quiet",
                           "-no-progress", *options], capture_output=True, check=False)
    if done.returncode:
        pytest.skip(f"this mksquashfs can't write LZO: {done.stderr.decode(errors='replace').strip()[:200]}")
    assert image.read_bytes()[20] == 3  # the compressor in the superblock: LZO
    with packport.open(image) as archive:
        assert {m.name: stream.read() for m, stream in archive.files()} == files
