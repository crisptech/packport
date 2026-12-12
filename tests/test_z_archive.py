"""packport writes .Z and .tar.Z but couldn't open them: the LZW decoder was in the package with
nothing connecting it to open(). A .Z now lists as one member named after the file without .Z, and
a .tar.Z through the tar archive inside it.
"""

import subprocess
import sys
from pathlib import Path

import pytest

import packport

SRC = Path(__file__).resolve().parents[1] / "src"
TEXT = b"hello hello hello hello\n" * 20


def test_a_z_file_lists_as_one_member(tmp_path):
    src = tmp_path / "data.txt.Z"
    packport.write_z(src, TEXT)
    assert packport.detect(src) == "z"
    with packport.open(src) as archive:
        assert [(m.name, m.size, m.is_dir) for m in archive.members] == [("data.txt", len(TEXT), False)]
        assert archive.read("data.txt") == TEXT


def test_a_z_file_extracts_byte_for_byte(tmp_path):
    src = tmp_path / "data.txt.Z"
    packport.write_z(src, TEXT)
    dest = tmp_path / "out"
    assert [p.relative_to(dest).as_posix() for p in packport.extract(src, dest)] == ["data.txt"]
    assert (dest / "data.txt").read_bytes() == TEXT


def test_a_z_file_without_the_extension_keeps_its_name(tmp_path):
    src = tmp_path / "notes"
    src.write_bytes(packport.compress(TEXT))
    with packport.open(src) as archive:
        assert [m.name for m in archive.members] == ["notes"]
        assert archive.read("notes") == TEXT


def test_z_bytes_in_memory_have_a_plain_name():
    with packport.open(packport.compress(TEXT)) as archive:
        assert [m.name for m in archive.members] == ["data"]
        assert archive.read("data") == TEXT


def test_a_tar_z_lists_the_tar_inside_it(tmp_path):
    src = tmp_path / "t.tar.Z"
    packport.write_tar_z(src, {"a.txt": b"A" * 100, "d/b.txt": b"B" * 100})
    with packport.open(src) as archive:
        assert [m.name for m in archive.members] == ["a.txt", "d/b.txt"]
        assert archive.read("a.txt") == b"A" * 100
        assert archive.read("d/b.txt") == b"B" * 100


def test_a_tar_z_extracts_byte_for_byte(tmp_path):
    src = tmp_path / "t.tar.Z"
    packport.write_tar_z(src, {"a.txt": b"A" * 100, "d/b.txt": b"B" * 100})
    dest = tmp_path / "out"
    written = sorted(p.relative_to(dest).as_posix() for p in packport.extract(src, dest))
    assert written == ["a.txt", "d/b.txt"]
    assert (dest / "a.txt").read_bytes() == b"A" * 100
    assert (dest / "d" / "b.txt").read_bytes() == b"B" * 100


def test_data_that_is_not_a_z_file_is_a_packport_error(tmp_path):
    src = tmp_path / "bad.Z"
    src.write_bytes(b"\x1f\x9d\x00garbage")
    with pytest.raises(packport.PackportError, match="Unsupported .Z settings"):
        packport.open(src)
    src.write_bytes(b"not a .Z file at all")
    with pytest.raises(packport.PackportError, match="Not a .Z"):
        packport.open(src, fmt="z")


def test_an_empty_z_file_says_so(tmp_path):
    src = tmp_path / "empty.Z"
    src.write_bytes(b"")
    with pytest.raises(packport.PackportError, match=".Z"):
        packport.open(src, fmt="z")


def test_the_unpacked_size_is_capped_by_max_size(tmp_path):
    src = tmp_path / "data.txt.Z"
    packport.write_z(src, TEXT)
    with pytest.raises(packport.PackportError, match="more than 100 bytes"):
        packport.open(src, max_size=100)


def test_the_command_line_lists_and_extracts(tmp_path):
    src = tmp_path / "t.tar.Z"
    packport.write_tar_z(src, {"a.txt": b"A" * 100})
    env = {**__import__("os").environ, "PYTHONPATH": str(SRC)}
    listed = subprocess.run([sys.executable, "-m", "packport", "-l", str(src)],
                            capture_output=True, env=env, check=True).stdout.decode()
    assert "a.txt" in listed and "(z)" in listed
    dest = tmp_path / "out"
    subprocess.run([sys.executable, "-m", "packport", "-x", str(src), str(dest)],
                   capture_output=True, env=env, check=True)
    assert (dest / "a.txt").read_bytes() == b"A" * 100


# ---- a tar inside that is damaged, old, or not a tar at all

def tar_bytes(members=(("a.txt", b"A" * 1000), ("d/b.txt", b"B" * 3000)), links=()):
    import io
    import tarfile
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        for name, data in members:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        for name, target in links:
            info = tarfile.TarInfo(name)
            info.type, info.linkname = tarfile.LNKTYPE, target
            tar.addfile(info)
    return buffer.getvalue()


def with_checksum(header: bytes) -> bytes:
    blank = header[:148] + b" " * 8 + header[156:]
    return blank[:148] + f"{sum(blank):06o}\0 ".encode() + blank[156:]


def as_v7(tar: bytes) -> bytes:
    """The same archive as a pre-POSIX tar wrote it: nothing after the link name in a header, so
    no "ustar" at offset 257."""
    out, pos = bytearray(), 0
    while pos < len(tar) and tar[pos:pos + 512].strip(b"\0"):
        header = tar[pos:pos + 512]
        size = int(header[124:135], 8)
        out += with_checksum(header[:257] + bytes(255))
        body = (size + 511) // 512 * 512
        out += tar[pos + 512:pos + 512 + body]
        pos += 512 + body
    return bytes(out) + bytes(1024)


@pytest.mark.parametrize("keep", [512 + 100, 512 + 1024 + 512 + 100])
def test_a_tar_cut_inside_a_member_is_a_packport_error(keep):
    """tarfile raises its own ReadError ("unexpected end of data"); readers raise PackportError only."""
    with pytest.raises(packport.PackportError, match="tar archive inside the .Z file is damaged"):
        packport.open(packport.compress(tar_bytes()[:keep]))


def test_a_bad_checksum_in_a_later_header_is_a_packport_error():
    """tarfile stops listing at such a header without a word: b.txt would just be missing."""
    tar = bytearray(tar_bytes())
    tar[512 + 1024 + 148:512 + 1024 + 156] = b"0000000\0"
    with pytest.raises(packport.PackportError, match=r"damaged \(bad header at byte 1,536\)"):
        packport.open(packport.compress(bytes(tar)))


def test_a_bad_checksum_in_the_first_header_makes_it_one_file():
    tar = bytearray(tar_bytes())
    tar[148:156] = b"0000000\0"
    with packport.open(packport.compress(bytes(tar))) as archive:
        assert [(m.name, m.size) for m in archive.members] == [("data", len(tar))]
        assert archive.read("data") == bytes(tar)


def test_a_plain_file_with_ustar_at_offset_257_is_one_file(tmp_path):
    """Five bytes are not a tar header: the checksum decides, so this opens as the file it is."""
    data = bytearray(b"x" * 1000)
    data[257:262] = b"ustar"
    src = tmp_path / "notes.Z"
    src.write_bytes(packport.compress(bytes(data)))
    with packport.open(src) as archive:
        assert [(m.name, m.size) for m in archive.members] == [("notes", 1000)]
        assert archive.read("notes") == bytes(data)


def test_a_v7_tar_is_recognised(tmp_path):
    v7 = as_v7(tar_bytes())
    assert b"ustar" not in v7
    src = tmp_path / "old.tar.Z"
    src.write_bytes(packport.compress(v7))
    with packport.open(src) as archive:
        assert [(m.name, m.size) for m in archive.members] == [("a.txt", 1000), ("d/b.txt", 3000)]
        assert archive.read("d/b.txt") == b"B" * 3000


def test_a_tar_without_its_closing_blocks_still_lists():
    tar = tar_bytes()
    with packport.open(packport.compress(tar[:512 + 1024 + 512 + 3072])) as archive:
        assert [m.name for m in archive.members] == ["a.txt", "d/b.txt"]


def test_a_hard_link_is_the_file_it_names(tmp_path):
    """It was listed as an empty 0o644 "other" and left out on extract without a note."""
    tar = tar_bytes(links=[("again.txt", "a.txt"), ("lost.txt", "nowhere.txt")])
    src = tmp_path / "t.tar.Z"
    src.write_bytes(packport.compress(tar))
    with packport.open(src) as archive:
        again = next(m for m in archive.members if m.name == "again.txt")
        assert (again.size, again.is_file) == (1000, True)
        assert archive.read("again.txt") == b"A" * 1000
        lost = next(m for m in archive.members if m.name == "lost.txt")
        assert not lost.is_file  # its target isn't in the archive: nothing to read
    dest = tmp_path / "out"
    packport.extract(src, dest)
    assert (dest / "again.txt").read_bytes() == b"A" * 1000
    assert not (dest / "lost.txt").exists()


# ---- memory: LZW expands about 32,000 times, so the output of one chunk has to be taken in pieces

def test_the_decoder_hands_out_a_long_run_in_pieces():
    from packport.lzw import ZDecompressor
    packed = packport.compress(bytes(8 << 20))
    decoder = ZDecompressor()
    pieces = [decoder.decompress(packed, 64 << 10)]
    while pieces[-1]:
        pieces.append(decoder.decompress(b"", 64 << 10))
    pieces.append(decoder.flush())
    assert max(map(len, pieces)) <= (64 << 10) + 8 * 65536  # the eight codes of the group it was in
    assert len(pieces) > 16
    assert b"".join(pieces) == bytes(8 << 20)


def test_without_a_length_the_decoder_returns_everything_as_before():
    from packport.lzw import ZDecompressor
    decoder = ZDecompressor()
    assert decoder.decompress(packport.compress(TEXT)) + decoder.flush() == TEXT


def test_opening_a_z_file_does_not_hold_its_output_in_memory():
    """15 KB of codes unpack to 32 MB. Decoding a whole megabyte of input in one call held all of
    it, twice over (about 87 MB here); in pieces the peak is about 22 MB, most of it the decoder's
    16 MB of strings."""
    import tracemalloc
    packed = packport.compress(bytes(32 << 20))
    tracemalloc.start()
    try:
        with packport.open(packed, max_size=None) as archive:
            assert archive.members[0].size == 32 << 20
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak < 40 << 20
