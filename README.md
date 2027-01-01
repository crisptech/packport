# packport

A Python library that reads most of the archives, installers, disc and disk images 7-Zip reads, and writes RAR, ZIP, uncompressed tar (`.tar`), Unix compress (`.Z`), CPIO and WIM, with no 7-Zip, no WinRAR and no dependencies. It is written for [Latheport](https://github.com/crisptech/Latheport).

What's new: the [changelog](CHANGELOG.md).

## Install

```
pip install git+https://github.com/crisptech/packport
pip install https://github.com/crisptech/packport/releases/download/v0.5.0/packport_native-0.5.0-cp310-abi3-win_amd64.whl
```

Installing from `git+` needs Git. The second line is optional: **packport-native**, the compiled decoders, for 64-bit Windows (each [release](https://github.com/crisptech/packport/releases) has Linux and macOS wheels too). Without it packport works the same, with its Python decoders, some of them far slower.

Zstandard members need Python 3.14, or on older versions `pip install backports.zstd`.

## Use

```python
import packport

with packport.open("comic.cbr") as archive:               # the format comes from the content
    for item, stream in archive.files():                  # solid archives are unpacked once
        print(item.name, item.size, len(stream.read()))

packport.extract("disk.vhdx", "out/")                     # names made safe, links left out
packport.write_rar("comic.cbr", "pages/")                 # stored RAR 4, opens in every RAR reader
packport.write_zip("comic.cbz", "pages/")                 # ZIP, stored or Deflate
packport.write_z("data.csv.Z", "data.csv")                # Unix compress
packport.write_cpio("initrd.cpio", ["bin", "etc"])        # CPIO, newc
packport.write_wim("image.wim", "folder/")                # uncompressed WIM
packport.pack("out.rar", ["notes.txt", "photos"])         # format from the extension
packport.pack("bundle.tar", ["notes.txt", "photos"])      # uncompressed tar
```

From a terminal:

```
packport --list setup.exe
packport --extract disk.vhdx out
packport --extract backup.7z out --max-size 20G   # by default: the drive's free space less 1 GB
packport --list old.zip --encoding cp932          # a ZIP from a Japanese Windows; also with --extract
packport pages/ comic.cbr
packport pages/ comic.cbz
packport report.pdf notes.txt bundle.cpio
```

The full Python API and the rules `extract` follows are in [docs/details.md](docs/details.md#the-api). `extract` never writes outside the folder, leaves links out and never overwrites a file.

## What it reads

| Format | What's read |
|---|---|
| RAR (`.rar`, `.cbr`, `.partN.rar`, `.r00`) | RAR 5 (LZ, filters, BLAKE2sp) and RAR 2.9 to 4.x (LZ, PPMd, the standard filters); solid archives, volumes from any one of them, self-extracting `.exe` |
| 7z | LZMA, LZMA2, PPMd, BZip2, Deflate, Deflate64, Zstandard, BCJ, BCJ2, ARM, ARM64, ARMT, PowerPC, SPARC, IA64, RISC-V, Delta |
| ZIP | Deflate, Deflate64, bzip2, LZMA, xz, Zstandard, PPMd (variant I), Shrink, Implode, Reduce (2 to 5), the PKWARE Data Compression Library's Implode; ZIP64; data in front (self-extractors); a lost central directory (read from the local headers) |
| CAB | stored, MSZIP, LZX (15 to 21), cabinet sets |
| WIM | stored, XPRESS, LZX |
| NSIS installers (`.exe`) | 2.x and 3.x, zlib, bzip2 and LZMA, solid or not, ANSI and Unicode names |
| ISO 9660 (`.iso`) | Joliet, Rock Ridge (long names, folders moved to `rr_moved` put back), zisofs, multi-extent files, El Torito boot images (`[BOOT]/Boot-1.44M.img`), hybrid discs |
| UDF | 1.02 to 2.60: physical, sparable and metadata partitions; bridge discs read through the side that lists more |
| squashfs | 4.0: gzip, xz, lzma, LZO, LZ4, Zstandard; fragments, holes |
| LZH / LHA (`.lzh`, `.lha`) | header levels 0 to 3; -lh0-, -lz4-, -lh4- to -lh7-, folders; Shift_JIS and UTF-16 names |
| ARJ | methods 0 to 4 |
| deb, ar, RPM, xar and macOS `.pkg` | deb as `dpkg-deb -R` lays it out, RPM's CPIO payload, a `.pkg` with its Payload unpacked |
| CPIO | newc, crc, odc and old binary (both byte orders) |
| Split files | `.001`, `.002`... (or from `.000`), and `aa`, `ab`... |
| Disk images | raw, VHD (fixed, dynamic, differencing), VHDX, VMDK (sparse, stream-optimized, flat), QCOW2, VDI, DMG (raw, zlib, bzip2, ADC, LZMA chunks) |
| Partition tables | MBR (with extended partitions), GPT, Apple Partition Map: a folder per partition (`1 NTFS`, `2 FAT32`), a raw `.img` for one packport can't read |
| File systems | FAT12/16/32 with long names; NTFS (LZNT1 and WOF compression, sparse files); ext2, ext3, ext4; HFS+ and HFSX (zlib-compressed files, hard links); APFS |

`packport.cfb` also reads Compound File Binary files (`.msi`, `.msg`, `.doc`, `.xls`, `.ppt`). What each format was checked against is in [docs/details.md](docs/details.md#what-each-format-was-checked-against).

## What it writes

| Format | Write |
|---|---|
| RAR 4 (`.rar`, `.cbr`), stored | ✓ |
| ZIP (`.zip`, `.cbz`), stored or Deflate, including ZIP64 | ✓ |
| tar (`.tar`), uncompressed | ✓ |
| Unix compress (`.Z`), 9 to 16-bit LZW; tar + compress (`.tar.Z`, `.taZ`) | ✓ |
| CPIO newc (`.cpio`), and odc | ✓ |
| WIM 1.13, uncompressed, one image | ✓ |

Plain `.tar` archives can be written, but not read by packport. Reading and writing `.tar.Z` archives is unchanged.

7-Zip, libarchive and Python's standard library don't write RAR; the free unrar source may not be used to build a RAR compressor. More on each writer: [docs/details.md](docs/details.md#what-it-writes).

## What it does not do

Not read: exFAT and classic (pre-HFS+) HFS, which 7-Zip doesn't read either (a disk image's exFAT or HFS partition comes out as a raw `.img`); LZFSE and LZVN compression (DMGs made as `ULFO`, and files macOS compressed that way); WIM's LZMS (`.esd`) and split `.swm` sets; CAB's Quantum; RAR 1.5 and 2.0 compression; UDF virtual partitions (multisession CD-R); VMDK snapshots and differencing VDIs; sparse bundles. Each gives an error that says so. lzma-compressed squashfs (a squashfs-tools extension the Linux kernel never shipped) is read through liblzma but hasn't been tested on a real image.

Encrypted data raises `packport.EncryptedError`; BitLocker, LUKS, LVM and sparse images are refused by name.

## Results

With packport-native, against 7-Zip 24.09 on the same machine, best of 3. Of 18 archives packport is faster on 9, the same on 2 and slower on 7. A selection:

| Archive | Unpacked | 7-Zip | packport-native |
|---|---|---|---|
| squashfs, gzip | 33.6 MB | 0.25 s | 0.04 s |
| 7z, LZMA2 in 32 folders | 67.1 MB | 0.65 s | 0.17 s |
| CBR (RAR, stored) | 52.1 MB | 0.10 s | 0.07 s |
| UDF 2.50 disc | 67.1 MB | 0.06 s | 0.06 s |
| 7z, PPMd | 6.3 MB | **0.71 s** | 0.99 s |
| CAB, LZX 21 | 33.6 MB | **0.09 s** | 0.18 s |
| NSIS installer (Ghostscript 10.08) | 92.8 MB | **2.00 s** | 4.54 s |

Without packport-native, the PPMd rows take 85 to 110 s. libarchive writes `.Z` much faster: 20 MB of text in 0.27 s against packport's 4.5 s. All 18 rows: [docs/details.md](docs/details.md#speed).

## More

- [docs/details.md](docs/details.md): API, writers, packport-native, speed, how it is tested
- [CONTRIBUTING.md](CONTRIBUTING.md) (building, code layout), [SECURITY.md](SECURITY.md)

## Requirements

Python 3.10 or later, no dependencies. The tests run on Windows with Python 3.10, 3.11 and 3.13.

## License

MIT, see [LICENSE](LICENSE).
