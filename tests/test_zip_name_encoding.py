"""ZIP member names that carry no UTF-8 flag are in the code page of the Windows that wrote them.

A ZIP from a Japanese, Chinese or Russian Windows names its members in cp932, GBK or cp866, and
until now packport, like zipfile, could only read those bytes as cp437. open(), extract() and the
command line take an ``encoding`` that names the code page.
"""

import struct
import subprocess
import sys
import zlib
from pathlib import Path

import pytest

import packport

SRC = Path(__file__).resolve().parents[1] / "src"


def legacy_zip(path: Path, name: str, codec: str, data: bytes = b"x") -> Path:
    """A stored ZIP whose member name is ``name`` in ``codec``, with no UTF-8 flag and no 0x7075
    Unicode path extra: what a Windows that is not set to UTF-8 writes."""
    raw = name.encode(codec)
    crc = zlib.crc32(data) & 0xFFFFFFFF
    local = struct.pack("<IHHHHHIIIHH", 0x04034B50, 20, 0, 0, 0, 0x21, crc, len(data), len(data),
                        len(raw), 0) + raw + data
    central = struct.pack("<IHHHHHHIIIHHHHHII", 0x02014B50, 20, 20, 0, 0, 0, 0x21, crc, len(data),
                          len(data), len(raw), 0, 0, 0, 0, 0o100644 << 16, 0) + raw
    end = struct.pack("<IHHHHIIH", 0x06054B50, 0, 0, 1, 1, len(central), len(local), 0)
    path.write_bytes(local + central + end)
    return path


JAPANESE = "日本語ファイル.txt"
RUSSIAN = "отчёт.txt"
CHINESE = "报告.txt"


@pytest.mark.parametrize("name, codec", [(JAPANESE, "cp932"), (RUSSIAN, "cp866"), (CHINESE, "gbk")])
def test_a_named_code_page_reads_the_name_and_its_data(tmp_path, name, codec):
    src = legacy_zip(tmp_path / "old.zip", name, codec, b"hello")
    with packport.open(src, encoding=codec) as archive:
        assert [m.name for m in archive.members] == [name]
        assert archive.read(name) == b"hello"


def test_the_default_stays_cp437(tmp_path):
    """Without an encoding, the name reads as cp437 mojibake: same behavior as before."""
    src = legacy_zip(tmp_path / "old.zip", JAPANESE, "cp932")
    with packport.open(src) as archive:
        assert archive.members[0].name == JAPANESE.encode("cp932").decode("cp437")
        assert archive.members[0].name != JAPANESE


def test_a_utf8_flag_still_wins(tmp_path):
    """A ZIP that says its names are UTF-8 keeps them, whatever encoding is named."""
    src = tmp_path / "new.zip"
    import zipfile
    with zipfile.ZipFile(src, "w") as z:
        z.writestr(JAPANESE, b"x")
    with packport.open(src, encoding="cp866") as archive:
        assert [m.name for m in archive.members] == [JAPANESE]


def test_extract_writes_the_named_file(tmp_path):
    src = legacy_zip(tmp_path / "old.zip", JAPANESE, "cp932", b"hello")
    dest = tmp_path / "out"
    written = packport.extract(src, dest, encoding="cp932")
    assert [p.relative_to(dest).as_posix() for p in written] == [JAPANESE]
    assert (dest / JAPANESE).read_bytes() == b"hello"


def test_a_name_in_a_folder_is_read_too(tmp_path):
    src = legacy_zip(tmp_path / "old.zip", "写真/日本語.txt", "cp932")
    with packport.open(src, encoding="cp932") as archive:
        assert [m.name for m in archive.members] == ["写真/日本語.txt"]


def test_an_unknown_code_page_is_refused_by_name(tmp_path):
    src = legacy_zip(tmp_path / "old.zip", JAPANESE, "cp932")
    with pytest.raises(packport.PackportError, match="doesn't know the text encoding 'nonesuch'"):
        packport.open(src, encoding="nonesuch")


@pytest.mark.parametrize("codec", ["rot13", "rot_13", "hex", "base64", "zlib", "bz2", "uu", "quopri", "idna"])
def test_a_codec_that_is_not_a_text_encoding_is_refused_by_name(tmp_path, codec):
    """codecs.lookup finds these, but their decode raises a LookupError of its own ("'rot13' is not
    a text encoding"), and idna refuses the replace handler: readers raise PackportError only."""
    src = legacy_zip(tmp_path / "old.zip", JAPANESE, "cp932")
    with pytest.raises(packport.PackportError, match=f"doesn't know the text encoding '{codec}'"):
        packport.open(src, encoding=codec)
    with pytest.raises(packport.PackportError, match=f"doesn't know the text encoding '{codec}'"):
        packport.extract(src, tmp_path / "out", encoding=codec)


@pytest.mark.parametrize("codec", ["cp437", "cp866", "cp932", "shift_jis", "cp949", "gbk", "big5", "utf-8", "latin-1"])
def test_text_encodings_are_still_accepted(tmp_path, codec):
    src = legacy_zip(tmp_path / "old.zip", "a.txt", "ascii")
    with packport.open(src, encoding=codec) as archive:
        assert [m.name for m in archive.members] == ["a.txt"]


def test_an_encoding_on_another_format_is_refused(tmp_path):
    src = tmp_path / "t.cpio"
    packport.write_cpio(src, {"a.txt": b"A"})
    with pytest.raises(packport.PackportError, match="--encoding is for ZIP archives, and this is a cpio archive"):
        packport.open(src, encoding="cp932")


def test_the_command_line_lists_and_extracts_with_an_encoding(tmp_path):
    # -X utf8: listing a name the console's code page can't show to a pipe stops with a
    # UnicodeEncodeError on Windows, on main too; that is #11, and not what this test is about
    src = legacy_zip(tmp_path / "old.zip", JAPANESE, "cp932", b"hello")
    env = {**__import__("os").environ, "PYTHONPATH": str(SRC)}
    listed = subprocess.run([sys.executable, "-X", "utf8", "-m", "packport", "-l", str(src), "--encoding", "cp932"],
                            capture_output=True, env=env, check=True)
    assert JAPANESE in listed.stdout.decode("utf-8")
    dest = tmp_path / "out"
    subprocess.run([sys.executable, "-X", "utf8", "-m", "packport", "-x", str(src), str(dest), "--encoding", "cp932"],
                   capture_output=True, env=env, check=True)
    assert (dest / JAPANESE).read_bytes() == b"hello"
    refused = subprocess.run([sys.executable, "-X", "utf8", "-m", "packport", "-l", str(src), "--encoding", "nonesuch"],
                             capture_output=True, env=env, check=False)
    assert refused.returncode == 1
    assert "doesn't know the text encoding" in refused.stderr.decode("utf-8")
    not_text = subprocess.run([sys.executable, "-X", "utf8", "-m", "packport", "-l", str(src), "--encoding", "rot13"],
                              capture_output=True, env=env, check=False)
    assert not_text.returncode == 1
    assert "doesn't know the text encoding 'rot13'" in not_text.stderr.decode("utf-8")
    assert "Traceback" not in not_text.stderr.decode("utf-8")
