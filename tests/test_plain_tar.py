"""Plain TAR output read independently with the standard-library tar reader."""

import os
import tarfile

import packport
from packport.__main__ import main

MTIME = 1_700_000_000


def _assert_tar(path, files, dirs=()):
    # "r:" permits only uncompressed tar. Member data is read in memory, never extracted.
    with tarfile.open(path, mode="r:") as archive:
        members = archive.getmembers()
        assert set(archive.getnames()) == set(files) | set(dirs)
        assert len(members) == len(files) + len(dirs)
        for member in members:
            assert member.mtime == MTIME
            if member.name in dirs:
                assert member.isdir()
            else:
                assert member.isfile()
                with archive.extractfile(member) as stream:
                    assert stream.read() == files[member.name]


def test_pack_plain_tar(tmp_path):
    out = tmp_path / "output.tar"
    entries = [
        packport.Entry("flowers", is_dir=True, mtime=MTIME),
        packport.Entry("flowers/tulip.txt", b"red\n", mtime=MTIME),
        packport.Entry("flowers/rose.bin", b"\x00\x01\xff", mtime=MTIME),
        packport.Entry("empty.txt", b"", mtime=MTIME),
    ]

    assert packport.format_of(out) == "tar"
    packport.pack(out, entries)
    _assert_tar(out, {"flowers/tulip.txt": b"red\n", "flowers/rose.bin": b"\x00\x01\xff", "empty.txt": b""},
                dirs=("flowers",))


def test_cli_plain_tar(tmp_path, capsys):
    folder = tmp_path / "flowers"
    folder.mkdir()
    empty_dir = folder / "empty folder"
    empty_dir.mkdir()
    note = folder / "雪 rose.txt"
    note.write_bytes(b"White rose\n")
    extra = tmp_path / "sample.bin"
    extra.write_bytes(bytes(range(16)))

    for path in (folder, empty_dir, note, extra):
        os.utime(path, (MTIME, MTIME))

    out = tmp_path / "output.tar"
    assert main([str(folder), str(extra), str(out)]) == 0
    captured = capsys.readouterr()
    assert "output.tar" in captured.out
    assert captured.err == ""
    _assert_tar(out, {"flowers/雪 rose.txt": note.read_bytes(), "sample.bin": extra.read_bytes()},
                dirs=("flowers", "flowers/empty folder"))
