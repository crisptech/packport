"""The ZIP and CBZ writer, read back by both zipfile and packport."""

import io
import stat
import zipfile

import pytest
from conftest import MTIME, read_tree

import packport
from packport.__main__ import main


@pytest.mark.parametrize("suffix", ["zip", "CBZ"])
def test_zip_cli(unicode_tree, tmp_path, suffix):
    archive = tmp_path / f"comic.{suffix}"
    assert main([str(unicode_tree), str(archive)]) == 0
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None
        assert z.getinfo("src/empty folder/").is_dir()
        assert z.read("src/readme.txt") == b"hello\n"
    packport.extract(archive, tmp_path / "out")
    assert read_tree(tmp_path / "out/src") == read_tree(unicode_tree)


def test_methods_names_and_metadata():
    entries = [
        packport.Entry("pages", is_dir=True, mtime=MTIME, mode=0o750),
        packport.Entry("pages/表紙.JPG", b"image", mtime=MTIME + 1, mode=0o444),
        packport.Entry("notes.txt", b"abc" * 1000, mode=0o640),
    ]
    buf = io.BytesIO()
    assert packport.write_zip(buf, entries) == entries
    with zipfile.ZipFile(buf) as z:
        assert z.testzip() is None
        assert z.getinfo("pages/").compress_type == zipfile.ZIP_STORED
        cover = z.getinfo("pages/表紙.JPG")
        assert cover.flag_bits & 0x800
        assert cover.compress_type == zipfile.ZIP_STORED
        assert z.getinfo("notes.txt").compress_type == zipfile.ZIP_DEFLATED
    with packport.open(buf.getvalue()) as a:
        folder, cover, notes = a.members
        assert folder.is_dir and folder.mtime == MTIME and stat.S_IMODE(folder.mode) == 0o750
        assert cover.mtime == MTIME + 1 and stat.S_IMODE(cover.mode) == 0o444
        assert a.read(cover) == b"image"
        assert a.read(notes) == b"abc" * 1000


def test_zip64_to_pipe(monkeypatch):
    class Pipe(io.BytesIO):
        def seek(self, *args):
            raise io.UnsupportedOperation("seek")

    # Exercise ZIP64 headers and offsets without writing gigabytes in CI.
    monkeypatch.setattr(zipfile, "ZIP64_LIMIT", 1024)
    buf = Pipe()
    files = {"page.png": bytes(2048), "caption.txt": b"caption"}
    packport.pack(buf, files, fmt="cbz")
    with zipfile.ZipFile(io.BytesIO(buf.getvalue())) as z:
        assert z.testzip() is None
        assert z.getinfo("page.png").extract_version == 45
    with packport.open(buf.getvalue()) as a:
        assert {m.name: s.read() for m, s in a.files()} == files


def test_zip_keeps_existing_output_on_error(tmp_path):
    path = tmp_path / "comic.zip"
    path.write_bytes(b"original")
    with pytest.raises(packport.PackportError, match="same file"):
        packport.pack(path, path)
    with pytest.raises(packport.PackportError, match="too long"):
        packport.write_zip(path, {"ok": b"first", "字" * 22000: b"second"})
    assert path.read_bytes() == b"original"
    assert list(tmp_path.iterdir()) == [path]
