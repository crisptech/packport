# Contributing

Thanks for helping. Bug reports, new formats and fixes are all welcome.

## Reporting a bug

Open an issue with the archive that fails, if you can share it, the tool that refuses packport's output (and its version), and the error it gives.

Security problems go through [SECURITY.md](SECURITY.md) instead, not a public issue.

## Making a change

```
python -m venv .venv
.venv\Scripts\pip install -e .[dev]
.venv\Scripts\python -m pytest
.venv\Scripts\ruff check .
```

Tests that need 7-Zip, `tar.exe` (bsdtar), gzip or Calibre (for RARLAB's unrar) skip when those aren't installed. The multi-gigabyte tests run only with `PACKPORT_SLOW=1`. GitHub Actions runs the tests (Python 3.10, 3.11 and 3.13, with 7-Zip as a check on what packport reads) and `ruff check` on every pull request.

- **Write from published format descriptions.** For RAR that means RARLAB's `technote.txt`, never unrar's source, whose license forbids using it to build a RAR writer.
- **No dependencies.** packport is pure Python with nothing to install, and stays that way.
- **Stream.** Writers and extractors must never hold a whole file or archive in memory.
- **Hostile archives:** readers must raise `PackportError` and nothing else, and extraction must never write outside the destination folder or create links.
- **Check against real tools.** New output should be tested against at least one independent reader (7-Zip, libarchive, unrar), as `tests/test_interop.py` does.
- **Changelog:** add a dated entry to [CHANGELOG.md](CHANGELOG.md) for anything a user would notice.

## Building packport-native

packport-native needs Rust (`rustup`) and maturin (`pip install maturin`):

```
.venv\Scripts\maturin develop --release -m native/Cargo.toml
cargo clippy --release --manifest-path native/Cargo.toml -- -D warnings
cargo test --release --manifest-path native/Cargo.toml --no-default-features
```

A Rust build keeps the paths of its sources, your home folder's among them. For a wheel you'll hand out, build it with `$env:RUSTFLAGS = "--remap-path-prefix=$env:USERPROFILE=~"` first (the release's wheels are built by GitHub Actions).

`benchmarks/bench.py WORK` builds a set of archives and times 7-Zip, packport's Python decoders and packport-native on them (the table in [docs/details.md](docs/details.md#speed)).

## Code layout

`src/packport/`:

- `archive.py`: `open`, `extract`, `detect`; volumes; the reader registry.
- One module per format: `rar.py` and `rar5.py` (with `rar3.py`, `ppmd.py`), `sevenzip.py`, `zipformat.py` (with `ppmd8.py`, `pkzip1.py`, `deflate64.py`), `cab.py` and `lzx.py`, `wim.py` and `xpress.py`, `nsis.py`, `iso.py`, `udf.py`, `squashfs.py`, `lzh.py`, `arj.py`, `arformat.py` (ar, deb), `rpm.py`, `xar.py`, `cpio.py`, `lzw.py` (`.Z`).
- `disk.py` (partitions), `vdisk.py` (VHD, VHDX, VMDK, QCOW2, VDI, DMG), `fs/` (FAT, NTFS, ext, HFS+, APFS).
- `entries.py`: entries, name checks, gathering files and folders for the writers.
- `_accel.py` (packport-native, when installed), `parallel.py` (decoding ahead in threads); `native/`: packport-native's Rust source, a module per decoder.

## Credits

Written from the formats' own documentation: RARLAB's technote, PKWARE's APPNOTE, 7-Zip's `7zFormat.txt`, Microsoft's specifications (MS-XCA, MS-VHDX, VHD, FAT, the cabinet format), ECMA-119 and ECMA-167, the OSTA UDF specification, IEEE P1281/P1282, the El Torito specification, the kernel.org ext4 and squashfs documentation, the Linux-NTFS documentation, QEMU's qcow2 specification, VMware's VMDK format, Apple's TN1150 and File System Reference, and the LHa and ARJ technical notes. Read as references, all under permissive licenses: libarchive's readers (BSD), Igor Pavlov's public-domain LZMA SDK (PPMd variants H and I), Haruhiko Okumura's public-domain ar002 (LZH), NSIS's zlib-licensed headers. Test data comes from libarchive (BSD), Apache Commons Compress and dfvfs (Apache License 2.0) and go-diskfs (MIT), each with its license next to it in `tests/data`.

## License

By contributing, you agree that your contribution is licensed under the [MIT License](LICENSE).
