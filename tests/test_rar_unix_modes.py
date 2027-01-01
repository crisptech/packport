"""A RAR written by packport kept no Unix permission: write_rar marked every entry as coming from
Windows, whose attribute byte holds only the read-only bit, so a script with mode 0o755 read back
as 0o644. An entry whose mode Windows can't name is now written with the Unix host, whose
attributes are st_mode, and read back as it was.
"""

import os
import stat

import pytest

import packport


def mode_of(path, name="run.sh"):
    with packport.open(path) as archive:
        return next(m for m in archive.members if m.name == name).mode


def test_an_executable_keeps_its_mode(tmp_path):
    entries = [packport.Entry("run.sh", b"#!/bin/sh\n", mode=0o755, mtime=1_600_000_000)]
    packport.write_rar(tmp_path / "t.rar", entries)
    assert mode_of(tmp_path / "t.rar") & 0o7777 == 0o755
    assert stat.S_ISREG(mode_of(tmp_path / "t.rar"))


def test_a_read_only_file_keeps_its_mode(tmp_path):
    entries = [packport.Entry("run.sh", b"#!/bin/sh\n", mode=0o444, mtime=1_600_000_000)]
    packport.write_rar(tmp_path / "t.rar", entries)
    assert mode_of(tmp_path / "t.rar") & 0o7777 == 0o444


def test_a_plain_file_reads_as_before(tmp_path):
    """0o644 is what a Windows-hosted entry always read back as: its header stays as it was."""
    entries = [packport.Entry("a.txt", b"x", mode=0o644, mtime=1_600_000_000)]
    packport.write_rar(tmp_path / "t.rar", entries)
    assert mode_of(tmp_path / "t.rar", "a.txt") & 0o7777 == 0o644


def test_a_group_and_other_permission_survives(tmp_path):
    entries = [packport.Entry("private.txt", b"x", mode=0o600, mtime=1_600_000_000)]
    packport.write_rar(tmp_path / "t.rar", entries)
    assert mode_of(tmp_path / "t.rar", "private.txt") & 0o7777 == 0o600


def test_a_folder_keeps_its_mode(tmp_path):
    entries = [packport.Entry("bin", is_dir=True, mode=0o750, mtime=1_600_000_000)]
    packport.write_rar(tmp_path / "t.rar", entries)
    assert mode_of(tmp_path / "t.rar", "bin") & 0o7777 == 0o750


def test_read_rar_lists_the_mode_too(tmp_path):
    entries = [packport.Entry("run.sh", b"#!/bin/sh\n", mode=0o755, mtime=1_600_000_000)]
    packport.write_rar(tmp_path / "t.rar", entries)
    members = packport.read_rar(tmp_path / "t.rar")
    assert [m.mode & 0o7777 for m in members] == [0o755]


def test_the_file_data_is_unchanged(tmp_path):
    entries = [packport.Entry("run.sh", b"#!/bin/sh\necho hi\n", mode=0o755, mtime=1_600_000_000)]
    packport.write_rar(tmp_path / "t.rar", entries)
    with packport.open(tmp_path / "t.rar") as archive:
        assert archive.read("run.sh") == b"#!/bin/sh\necho hi\n"


@pytest.mark.skipif(os.name == "nt", reason="Windows has no Unix permission to compare")
def test_a_file_collected_from_disk_keeps_its_mode(tmp_path):
    """collect() reads the mode off the disk on Linux and macOS, and write_rar now keeps it."""
    src = tmp_path / "script.sh"
    src.write_bytes(b"#!/bin/sh\n")
    src.chmod(0o750)
    packport.write_rar(tmp_path / "t.rar", [src])
    assert mode_of(tmp_path / "t.rar", "script.sh") & 0o7777 == 0o750


@pytest.mark.parametrize("mode", [0o644, 0o444, 0o700, 0o1777])
def test_a_folder_mode_other_than_0o755_is_kept(tmp_path, mode):
    """A folder's Windows attributes can only say "a folder", which reads back as 0o755."""
    entries = [packport.Entry("d", None, True, mode=mode, mtime=1_600_000_000)]
    packport.write_rar(tmp_path / "t.rar", entries)
    assert mode_of(tmp_path / "t.rar", "d") & 0o7777 == mode
    assert stat.S_ISDIR(mode_of(tmp_path / "t.rar", "d"))
    assert [m.mode & 0o7777 for m in packport.read_rar(tmp_path / "t.rar")] == [mode]


def test_a_default_folder_stays_on_the_windows_host(tmp_path):
    """0o755 is what a Windows-hosted folder always read back as: its header stays as it was."""
    packport.write_rar(tmp_path / "t.rar", [packport.Entry("d", is_dir=True, mtime=1_600_000_000)])
    plain = (tmp_path / "t.rar").read_bytes()
    packport.write_rar(tmp_path / "u.rar", [packport.Entry("d", is_dir=True, mode=0o755, mtime=1_600_000_000)])
    assert (tmp_path / "u.rar").read_bytes() == plain
    assert mode_of(tmp_path / "t.rar", "d") & 0o7777 == 0o755


def test_read_rar_names_a_nested_unix_entry_with_slashes(tmp_path):
    """The writer stores backslash separators for every host, and read_rar turned them back only for
    DOS, OS/2 and Windows: bin/tool with mode 0o755 came out with a backslash in its name."""
    names = ["bin/tool", "bin/deep/dir", "doc/a.txt"]
    entries = [
        packport.Entry("bin/tool", b"T", mode=0o755, mtime=1_600_000_000),
        packport.Entry("bin/deep/dir", is_dir=True, mode=0o750, mtime=1_600_000_000),
        packport.Entry("doc/a.txt", b"x", mode=0o644, mtime=1_600_000_000),
    ]
    packport.write_rar(tmp_path / "t.rar", entries)
    assert [m.name for m in packport.read_rar(tmp_path / "t.rar")] == names
    with packport.open(tmp_path / "t.rar") as archive:
        assert [m.name for m in archive.members] == names


def test_the_header_builder_still_defaults_to_the_windows_host():
    """RarWriter._header is called by position in tests/test_rar.py: the host is a trailing keyword."""
    from packport.rar import HOST_UNIX, HOST_WIN32, RarWriter
    args = (b"a.txt", False, 0x20, 0, 1, 0, False)
    assert RarWriter._header(*args) == RarWriter._header(*args, host=HOST_WIN32)
    assert RarWriter._header(*args) != RarWriter._header(*args, host=HOST_UNIX)
