"""Refuse writing an archive over one of its own input files (issue #18)."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

import packport

SRC = Path(__file__).resolve().parents[1] / "src"


def _cli(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "PYTHONPATH": str(SRC)}
    return subprocess.run(
        [sys.executable, "-m", "packport", *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_pack_refuses_same_z_file(tmp_path):
    target = tmp_path / "notes.z"
    original = packport.compress(b"important " * 100)
    target.write_bytes(original)

    with pytest.raises(packport.PackportError, match="same file"):
        packport.pack(target, target)

    assert target.read_bytes() == original


def test_cli_refuses_same_z_file(tmp_path):
    target = tmp_path / "notes.z"
    original = packport.compress(b"important " * 100)
    target.write_bytes(original)

    res = _cli(tmp_path, "notes.z", "notes.z")

    assert res.returncode == 1
    assert "same file" in res.stderr
    assert target.read_bytes() == original


def test_cli_refuses_same_cpio_file(tmp_path):
    report = tmp_path / "report.txt"
    report.write_text("x" * 500, encoding="utf-8")
    archive = tmp_path / "old.cpio"
    assert _cli(tmp_path, "report.txt", "old.cpio").returncode == 0
    original = archive.read_bytes()
    report.unlink()

    res = _cli(tmp_path, "old.cpio", "old.cpio")

    assert res.returncode == 1
    assert "same file" in res.stderr
    assert archive.read_bytes() == original


def test_pack_refuses_same_file_via_relative_or_hardlink(tmp_path):
    src = tmp_path / "data.cpio"
    packport.write_cpio(src, {"a.txt": b"hello"})
    original = src.read_bytes()

    other_name = tmp_path / "alias.cpio"
    os.link(src, other_name)

    with pytest.raises(packport.PackportError, match="same file"):
        packport.pack(other_name, src)

    assert src.read_bytes() == original


@pytest.mark.skipif(not hasattr(os, "symlink"), reason="symlinks unavailable")
def test_pack_refuses_same_file_via_symlink(tmp_path):
    src = tmp_path / "notes.z"
    original = packport.compress(b"keep me")
    src.write_bytes(original)

    link = tmp_path / "link.z"
    try:
        link.symlink_to(src)
    except OSError:
        pytest.skip("symlinks not permitted")

    with pytest.raises(packport.PackportError, match="same file"):
        packport.pack(link, src)

    assert src.read_bytes() == original


def test_pack_still_writes_different_output(tmp_path):
    src = tmp_path / "note.txt"
    src.write_bytes(b"hello world")
    out = tmp_path / "note.txt.Z"

    packport.pack(out, src)

    assert packport.decompress(out.read_bytes()) == b"hello world"
