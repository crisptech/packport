"""Names left out or renamed during extraction show up on stderr (issue #25)."""

import io
import os
import subprocess
import sys
import zipfile

import pytest

from packport.__main__ import main


def _zip(path, names):
    with zipfile.ZipFile(path, "w") as archive:
        for name in names:
            archive.writestr(name, b"new")


def _extract(archive, dest):
    result = subprocess.run([sys.executable, "-m", "packport", "--extract", str(archive), str(dest)],
                            capture_output=True, check=True)
    return result.stdout.decode("utf-8"), result.stderr.decode("utf-8").splitlines()


def test_extract_reports_skipped_and_collision_rename(tmp_path):
    archive, dest = tmp_path / "odd.zip", tmp_path / "out"
    _zip(archive, ["../up.txt", "folder/same.txt", "ok.txt"])
    (dest / "folder").mkdir(parents=True)
    (dest / "folder/same.txt").write_bytes(b"original")

    stdout, stderr = _extract(archive, dest)
    assert "2 files and folders" in stdout and "1 left out" in stdout
    assert stderr == ["Left out: '../up.txt'", "Renamed: 'folder/same.txt' -> 'folder/same (1).txt'"]
    assert not (tmp_path / "up.txt").exists()
    assert (dest / "folder/same.txt").read_bytes() == b"original"
    assert (dest / "folder/same (1).txt").read_bytes() == b"new"
    assert (dest / "ok.txt").read_bytes() == b"new"


def test_extract_caps_both_kinds_of_diagnostics(tmp_path):
    archive, dest = tmp_path / "many.zip", tmp_path / "out"
    dest.mkdir()
    same = [f"same-{i}.txt" for i in range(23)]
    for name in same:
        (dest / name).write_bytes(b"original")
    _zip(archive, [f"../skip-{i}.txt" for i in range(23)] + same)

    stdout, stderr = _extract(archive, dest)
    assert "23 files and folders" in stdout and "23 left out" in stdout
    assert len([line for line in stderr if line.startswith("Left out:")]) == 20
    assert len([line for line in stderr if line.startswith("Renamed:")]) == 20
    assert "... and 3 more left out" in stderr and "... and 3 more renamed" in stderr
    assert not any("skip-22.txt" in line or "same-22.txt" in line for line in stderr)
    assert (dest / "same-22.txt").read_bytes() == b"original"
    assert (dest / "same-22 (1).txt").read_bytes() == b"new"


def test_extract_without_skips_or_renames_is_quiet_on_stderr(tmp_path):
    archive, dest = tmp_path / "ordinary.zip", tmp_path / "out"
    _zip(archive, ["ok.txt"])
    stdout, stderr = _extract(archive, dest)
    assert "1 files and folders" in stdout and "left out" not in stdout
    assert stderr == []


def test_extract_diagnostics_survive_legacy_console_and_control_names(tmp_path, monkeypatch):
    archive, dest = tmp_path / "odd.zip", tmp_path / "out"
    name = "../中文\r\n\x1b.txt"
    _zip(archive, [name, "中文.txt"])
    dest.mkdir()
    (dest / "中文.txt").write_bytes(b"original")
    raw = io.BytesIO()
    console = io.TextIOWrapper(raw, encoding="cp1252", errors="strict", newline="\n")
    monkeypatch.setattr(sys, "stderr", console)

    assert main(["--extract", str(archive), str(dest)]) == 0
    console.flush()
    diagnostics = raw.getvalue().decode("utf-8")
    assert diagnostics.splitlines() == [f"Left out: {name!r}", "Renamed: '中文.txt' -> '中文 (1).txt'"]
    assert "\x1b" not in diagnostics


@pytest.mark.skipif(os.name != "nt", reason="Windows-only name sanitization")
def test_extract_reports_windows_reserved_names(tmp_path):
    archive, dest = tmp_path / "odd.zip", tmp_path / "out"
    _zip(archive, ["../up.txt", "con.txt", "a:b.txt", "ok.txt"])
    stdout, stderr = _extract(archive, dest)
    assert "3 files and folders" in stdout and "1 left out" in stdout
    assert stderr == ["Left out: '../up.txt'", "Renamed: 'con.txt' -> '_con.txt'", "Renamed: 'a:b.txt' -> 'a_b.txt'"]
    assert sorted(path.name for path in dest.iterdir()) == ["_con.txt", "a_b.txt", "ok.txt"]
