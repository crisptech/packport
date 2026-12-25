"""Packing a folder again must skip its previous archive (issue #19)."""

import os
import subprocess
import sys

import packport


def test_cli_repacks_a_folder_containing_the_output(tmp_path):
    pages = tmp_path / "pages"
    pages.mkdir()
    (pages / "001.txt").write_bytes(b"page one")
    archive_path = pages / "book.cbr"

    for _ in range(2):
        result = subprocess.run(
            [sys.executable, "-m", "packport", "pages", "pages/book.cbr"],
            cwd=tmp_path,
            capture_output=True,
            check=False,
        )

        assert result.returncode == 0, result.stderr
        with packport.open(archive_path) as archive:
            assert [item.name for item in archive.members] == ["pages", "pages/001.txt"]


def test_pack_skips_a_nested_hardlink_to_the_output(tmp_path):
    sources = tmp_path / "pages"
    sources.mkdir()
    (sources / "001.txt").write_bytes(b"page one")
    archive_path = tmp_path / "book.cbr"
    packport.pack(archive_path, sources)
    os.link(archive_path, sources / "copy.cbr")

    packport.pack(archive_path, sources)

    with packport.open(archive_path) as archive:
        assert [item.name for item in archive.members] == ["pages", "pages/001.txt"]
