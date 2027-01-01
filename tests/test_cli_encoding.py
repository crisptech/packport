"""--list and --extract must not stop with UnicodeEncodeError when a name
has characters the console's code page can't show (issue #7)."""

import io
import os
import subprocess
import sys
import zipfile

import pytest

from packport.__main__ import main


def _console_cp1252(monkeypatch):
    raw = io.BytesIO()
    console = io.TextIOWrapper(raw, encoding="cp1252", errors="strict", newline="\n")
    monkeypatch.setattr(sys, "stdout", console)
    return raw, console


def _run_under_cp1252(monkeypatch, argv):
    raw, console = _console_cp1252(monkeypatch)
    rc = main(argv)
    console.flush()
    return rc, raw.getvalue().decode("utf-8")


def _zip_with(tmp_path, name, member):
    archive = tmp_path / name
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr(member, b"x")
    return archive


def test_list_name_outside_console_code_page(monkeypatch, tmp_path):
    archive = _zip_with(tmp_path, "cjk.zip", "中文.txt")
    rc, out = _run_under_cp1252(monkeypatch, ["--list", str(archive)])
    assert rc == 0
    assert "中文.txt" in out
    assert "1 entries" in out


def test_list_name_inside_console_code_page_still_lists(monkeypatch, tmp_path):
    archive = _zip_with(tmp_path, "cafe.zip", "café.txt")
    rc, out = _run_under_cp1252(monkeypatch, ["--list", str(archive)])
    assert rc == 0
    assert "café.txt" in out


@pytest.mark.parametrize("member", ["中文.txt", "café.txt"])
def test_extract_name_outside_console_code_page(monkeypatch, tmp_path, member):
    archive = _zip_with(tmp_path, "in.zip", member)
    dest = tmp_path / f"{member.removesuffix('.txt')}-out"
    rc, out = _run_under_cp1252(monkeypatch, ["--extract", str(archive), str(dest)])
    assert rc == 0
    assert (dest / member).read_bytes() == b"x"
    assert dest.name in out
    assert "1 files and folders" in out


def test_buffer_line_keeps_order_after_print(monkeypatch, tmp_path):
    # A line print() buffered must reach the pipe before a buffer line,
    # not after it (maintainer note on issue #7).
    archive = _zip_with(tmp_path, "cjk.zip", "中文.txt")
    raw, console = _console_cp1252(monkeypatch)
    print("before", file=console)
    rc = main(["--list", str(archive)])
    console.flush()
    out = raw.getvalue().decode("utf-8")
    assert rc == 0
    assert out.index("before") < out.index("中文.txt") < out.index("1 entries")


def test_lines_end_as_print_ends_them(tmp_path):
    archive = _zip_with(tmp_path, "cjk.zip", "中文.txt")
    out = subprocess.run([sys.executable, "-m", "packport", "--list", str(archive)], stdout=subprocess.PIPE, check=True).stdout
    assert out.count(b"\n") == 2 and out.count(os.linesep.encode()) == 2
