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
