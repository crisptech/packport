"""A pack that fails leaves the archive that was there as it was, and nothing else behind."""

import os

import pytest

import packport
from packport.entries import Output

KINDS = ["a.cpio", "a.rar", "a.wim", "a.tar.z"]


@pytest.fixture
def pages(tmp_path):
    folder = tmp_path / "pages"
    folder.mkdir()
    (folder / "001.txt").write_text("first")
    (folder / "002.bin").write_bytes(b"x" * 100)
    return folder


@pytest.mark.parametrize("name", KINDS)
def test_a_failed_pack_keeps_the_earlier_archive(tmp_path, pages, name):
    out = tmp_path / name
    packport.pack(out, pages)
    before = out.read_bytes()
    held = pages / "003.bin"
    held.write_bytes(b"y" * 100)
    real = open

    def refuse(file, *args, **kwargs):
        if str(file).endswith("003.bin"):
            raise PermissionError(13, "Permission denied")
        return real(file, *args, **kwargs)

    with pytest.MonkeyPatch.context() as m:
        m.setattr("builtins.open", refuse)
        with pytest.raises((OSError, packport.PackportError)):
            packport.pack(out, pages)
    assert out.exists() and out.read_bytes() == before
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted([name, "pages"])
    packport.pack(out, pages)  # control: once the file can be read, the new archive replaces the old one
    assert out.read_bytes() != before
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted([name, "pages"])


def test_an_output_shows_up_only_when_it_is_whole(tmp_path):
    path = tmp_path / "new.bin"
    out = Output(path)
    out.f.write(b"half")
    assert not path.exists()
    out.close(failed=True)
    assert list(tmp_path.iterdir()) == []
    out = Output(path)
    out.f.write(b"whole")
    out.close()
    assert path.read_bytes() == b"whole" and [p.name for p in tmp_path.iterdir()] == ["new.bin"]


@pytest.mark.skipif(os.name != "nt", reason="Windows keeps a file that is open from being replaced")
def test_an_archive_another_program_holds_stays_and_the_error_says_so(tmp_path, pages):
    out = tmp_path / "a.cpio"
    packport.pack(out, pages)
    before = out.read_bytes()
    with open(out, "rb"), pytest.raises(OSError):
        packport.pack(out, pages)
    assert out.read_bytes() == before and sorted(p.name for p in tmp_path.iterdir()) == ["a.cpio", "pages"]


def test_a_link_stays_a_link(tmp_path, pages):
    real, link = tmp_path / "real.cpio", tmp_path / "link.cpio"
    real.write_bytes(b"old")
    try:
        link.symlink_to(real)
    except OSError:
        pytest.skip("this account can't make links")
    packport.pack(link, pages)
    assert link.is_symlink() and real.read_bytes() != b"old"


@pytest.mark.parametrize("name", ["a.cpio", "a.rar", "a.tar.z"])
def test_a_disk_that_fills_up_at_the_very_end_keeps_the_earlier_archive(tmp_path, pages, name, monkeypatch):
    out = tmp_path / name
    packport.pack(out, pages)
    before = out.read_bytes()

    class Full:
        def __init__(self, f):
            self.f, self.last = f, False

        def write(self, data):
            if self.last:
                raise OSError(28, "No space left on device")
            return self.f.write(data)

        def __getattr__(self, attr):
            return getattr(self.f, attr)

    writer = {"a.cpio": packport.CpioWriter, "a.rar": packport.RarWriter, "a.tar.z": packport.ZWriter}[name]
    with pytest.raises(OSError, match="No space"), writer(out) as w:
        full = Full(w._out.f)
        w._out.f = full
        if hasattr(w, "_f"):
            w._f = full
        if name == "a.tar.z":
            w.write(b"some words " * 50)
        full.last = True
    assert out.read_bytes() == before
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted([name, "pages"])
