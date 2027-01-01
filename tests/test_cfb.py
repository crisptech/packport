"""Compound File Binary reader: files built here from [MS-CFB], compared with olefile (as a black box),
a real MSI from Windows Installer where this machine can make one, and damaged copies of each kind of
structure (each must raise PackportError quickly, never hang or allocate by a declared size)."""

import hashlib
import os
import random
import struct
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from packport import PackportError, cfb

olefile = pytest.importorskip("olefile")

ENDC, FATS, DIFS, FREE = 0xFFFFFFFE, 0xFFFFFFFD, 0xFFFFFFFC, 0xFFFFFFFF
CLSID = bytes.fromhex("0b0d020000000000c000000000000046")  # {00020D0B-0000-0000-C000-000000000046}, Outlook's
TIME_LIMIT = 2.0


# ---------------------------------------------------------------------------------- the builder
def _bst(ids: list[int], nodes: list[dict]) -> int:
    """A balanced binary tree over the (already sorted) sibling ids; returns its root."""
    if not ids:
        return cfb.NOSTREAM
    mid = len(ids) // 2
    root = ids[mid]
    nodes[root]["left"] = _bst(ids[:mid], nodes)
    nodes[root]["right"] = _bst(ids[mid + 1:], nodes)
    return root


def build(tree: dict, version: int = 3, clsid: bytes = bytes(16), min_fat: int = 0, high_junk: bool = False,
          info: dict | None = None) -> bytes:
    """A compound file from {name: bytes (a stream) or dict (a storage)}, laid out as the spec says:
    stream sectors, the mini stream, the mini FAT, the directory, then the FAT and DIFAT sectors."""
    ss = 512 if version == 3 else 4096
    epf = ss // 4
    nodes: list[dict] = [{"name": "Root Entry", "kind": 5, "data": b"", "kids": [], "clsid": clsid}]

    def add(parent: int, name: str, value) -> None:
        idx = len(nodes)
        nodes.append({"name": name, "kind": 1 if isinstance(value, dict) else 2,
                      "data": b"" if isinstance(value, dict) else value, "kids": [], "clsid": bytes(16)})
        nodes[parent]["kids"].append(idx)
        if isinstance(value, dict):
            for k, v in value.items():
                add(idx, k, v)

    for k, v in tree.items():
        add(0, k, v)
    for n in nodes:
        kids = sorted(n["kids"], key=lambda i: (len(nodes[i]["name"]), nodes[i]["name"].upper()))
        for i in kids:
            nodes[i].setdefault("left", cfb.NOSTREAM)
            nodes[i].setdefault("right", cfb.NOSTREAM)
        n["child"] = _bst(kids, nodes)

    sectors: list[bytes] = []
    fat: list[int] = []

    def alloc(data: bytes, pad: bytes = b"\0") -> int:
        count = max(1, -(-len(data) // ss))
        start = len(sectors)
        for i in range(count):
            sectors.append(data[i * ss:(i + 1) * ss].ljust(ss, pad))
        fat.extend([start + i + 1 for i in range(count - 1)] + [ENDC])
        return start

    mini, minifat = b"", []
    for n in nodes:
        if n["kind"] != 2:
            continue
        size = len(n["data"])
        if size == 0:
            n["start"] = ENDC
        elif size < 4096:
            count = -(-size // 64)
            n["start"] = len(minifat)
            minifat += [len(minifat) + i + 1 for i in range(count - 1)] + [ENDC]
            mini += n["data"].ljust(count * 64, b"\0")
        else:
            n["start"] = alloc(n["data"])
    nodes[0]["start"] = alloc(mini) if mini else ENDC
    nodes[0]["size"] = len(mini)
    minifat_start = alloc(struct.pack(f"<{len(minifat)}I", *minifat), b"\xff") if minifat else ENDC
    n_minifat = (len(sectors) - minifat_start) if minifat else 0

    raw = b""
    for n in nodes:
        name = n["name"].encode("utf-16-le") + b"\0\0"
        size = n.get("size", len(n["data"]))
        if high_junk:
            size |= 0x5A5A << 32
        n["entry_offset"] = len(raw)
        raw += _entry(name, n["kind"], n.get("left", cfb.NOSTREAM), n.get("right", cfb.NOSTREAM),
                      n["child"], n["clsid"], n.get("start", 0) if n["kind"] != 1 else 0, size)
    while len(raw) % ss or len(raw) < ss:
        raw += _entry(b"", 0, FREE, FREE, FREE, bytes(16), 0, 0)
    dir_start = alloc(raw)
    n_dir = len(sectors) - dir_start

    used = len(sectors)
    n_fat = max(min_fat, 1)
    while True:
        n_difat = -(-max(0, n_fat - 109) // (epf - 1))
        need = max(min_fat, -(-(used + n_fat + n_difat) // epf))
        if need == n_fat:
            break
        n_fat = need
    fat_sectors = list(range(used, used + n_fat))
    difat_sectors = list(range(used + n_fat, used + n_fat + n_difat))
    fat.extend([FATS] * n_fat + [DIFS] * n_difat)
    fat.extend([FREE] * (n_fat * epf - len(fat)))
    for i in range(n_fat):
        sectors.append(struct.pack(f"<{epf}I", *fat[i * epf:(i + 1) * epf]))
    rest = fat_sectors[109:]
    for d in range(n_difat):
        part = rest[d * (epf - 1):(d + 1) * (epf - 1)]
        part += [FREE] * (epf - 1 - len(part))
        nxt = difat_sectors[d + 1] if d + 1 < n_difat else ENDC
        sectors.append(struct.pack(f"<{epf}I", *part, nxt))
    first = (fat_sectors + [FREE] * 109)[:109]
    header = struct.pack("<8s16sHHHHH6sIIIIIIIII", cfb.MAGIC, bytes(16), 0x3E, version, 0xFFFE,
                         9 if version == 3 else 12, 6, bytes(6), n_dir if version == 4 else 0, n_fat, dir_start, 0,
                         4096, minifat_start, n_minifat, difat_sectors[0] if difat_sectors else ENDC, n_difat)
    header += struct.pack("<109I", *first)
    if info is not None:
        info.update(ss=ss, nodes=nodes, fat_sectors=fat_sectors, difat_sectors=difat_sectors, dir_start=dir_start,
                    minifat_start=minifat_start, fat=fat)
    return header.ljust(ss, b"\0") + b"".join(sectors)


def _entry(name: bytes, kind: int, left: int, right: int, child: int, clsid: bytes, start: int, size: int) -> bytes:
    return struct.pack("<64sHBBIII16sIQQIQ", name, len(name), kind, 1, left, right, child, clsid, 0, 0, 0, start, size)


def stream_of(name: str, info: dict) -> dict:
    return next(n for n in info["nodes"] if n["name"] == name and n["kind"] == 2)


def patch(data: bytes, offset: int, fmt: str, *values) -> bytes:
    b = bytearray(data)
    struct.pack_into(fmt, b, offset, *values)
    return bytes(b)


def set_fat(data: bytes, info: dict, sector: int, value: int) -> bytes:
    epf = info["ss"] // 4
    off = (info["fat_sectors"][sector // epf] + 1) * info["ss"] + sector % epf * 4
    return patch(data, off, "<I", value)


def dir_offset(info: dict, name: str) -> int:
    node = next(n for n in info["nodes"] if n["name"] == name)
    return (info["dir_start"] + 1) * info["ss"] + node["entry_offset"]


# ---------------------------------------------------------------------------------- the samples
def payload(size: int, seed: int = 1) -> bytes:
    return random.Random(seed).randbytes(size)


def sample_tree() -> dict:
    tree = {f"s{n}": payload(n, n) for n in (0, 1, 63, 64, 65, 511, 512, 513, 4095, 4096, 4097, 9000)}
    tree["Ünï 日本語 ☃"] = payload(100, 3)
    tree["a"] = {"b": {"c": {"d": {"e": {"deep": payload(5000, 4), "tiny": b"x"}, "mid": payload(70, 5)}}},
                 "sibling": payload(300, 6)}
    tree["Empty"] = {}
    tree["\x05SummaryInformation"] = payload(800, 7)
    tree["zz"] = b""
    return tree


def many_tree(count: int) -> dict:
    rng = random.Random(9)
    return {f"stream{n:05d}": rng.randbytes(rng.randint(1, 200)) for n in range(count)}


def mixed_names_tree() -> dict:
    rng = random.Random(11)
    names = {"".join(rng.choice("abcXYZ_09 ") for _ in range(rng.randint(1, 31))) for _ in range(120)}
    return {n: n.encode() * 3 for n in names}


_CACHE: dict = {}


def cached(key, make):
    if key not in _CACHE:
        _CACHE[key] = make()
    return _CACHE[key]


SAMPLES = {
    "v3": lambda: build(sample_tree(), 3, CLSID),
    "v4": lambda: build(sample_tree(), 4, CLSID),
    "v3-high-bits-in-sizes": lambda: build(sample_tree(), 3, high_junk=True),
    "v3-two-thousand-streams": lambda: build(many_tree(2000), 3),
    "v4-two-thousand-streams": lambda: build(many_tree(2000), 4),
    "v3-mixed-names": lambda: build(mixed_names_tree(), 3),
    "v4-mixed-names": lambda: build(mixed_names_tree(), 4),
    "v3-difat-sectors": lambda: build({"a": payload(10_000, 2), "b": payload(50, 3)}, 3, min_fat=300),
    "v4-empty": lambda: build({}, 4),
    # 111 FAT sectors: the last one is only reached through a DIFAT sector, and holds the chain of "late"
    "v3-over-109-fat-sectors": lambda: build({"early": payload(9000, 1), "big": payload(7_200_000, 2),
                                              "late": payload(5000, 3), "small": payload(40, 4)}, 3),
    "v3-three-hundred-nested": lambda: build(_nested(300), 3),
}


def _nested(depth: int) -> dict:
    tree: dict = {"leaf": b"bottom"}
    for n in range(depth):
        tree = {f"d{n}": tree, "f": b"x" * n}
    return tree


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def assert_same_as_olefile(path: Path) -> int:
    """Streams, sizes and SHA-256 of every stream, and the order and the root's CLSID, as olefile has them."""
    with olefile.OleFileIO(str(path)) as ole, cfb.CompoundFile(path) as mine:
        expected = ole.listdir(streams=True, storages=False)
        assert mine.streams() == expected
        assert mine.storages() == ole.listdir(streams=False, storages=True)
        assert mine.root_clsid == (ole.root.clsid or "")
        for p in expected:
            assert mine.exists(p) and mine.exists("/".join(p)) and mine.is_stream(p)
            assert mine.size(p) == ole.get_size(p)
            assert sha(mine.read(p)) == sha(ole.openstream(p).read()), p
        for p in ole.listdir(streams=False, storages=True):
            assert mine.exists(p) and not mine.is_stream(p)
        assert not mine.exists("no/such/thing")
        return len(expected)


@pytest.mark.parametrize("name", SAMPLES)
def test_built_files_match_olefile(name, tmp_path):
    path = tmp_path / "f.bin"
    path.write_bytes(cached(name, SAMPLES[name]))
    count = assert_same_as_olefile(path)
    assert count > 0 or name == "v4-empty"


def test_every_stream_reads_back_what_was_put_in():
    tree = sample_tree()
    for version in (3, 4):
        with cfb.CompoundFile(build(tree, version, CLSID)) as f:
            assert f.version == version and f.sector_size == (512 if version == 3 else 4096)
            assert f.root_clsid == "00020D0B-0000-0000-C000-000000000046"
            assert f.read("s4095") == tree["s4095"] and f.read("s4096") == tree["s4096"]
            assert f.read("S4097") == tree["s4097"]  # names compare without case
            assert f.read("s0") == b"" and f.size("s0") == 0 and f.read("zz") == b""
            assert f.read(["a", "b", "c", "d", "e", "deep"]) == tree["a"]["b"]["c"]["d"]["e"]["deep"]
            assert f.read(["Ünï 日本語 ☃"]) == tree["Ünï 日本語 ☃"]
            assert f.exists("a/b") and f.exists("Empty") and not f.is_stream("a/b")
            assert ["a", "b", "c", "d", "mid"] in f.streams()
            with pytest.raises(PackportError):
                f.read("a/b")  # a storage
            with pytest.raises(PackportError):
                f.size("missing")


def test_a_v3_size_uses_only_its_low_32_bits():
    data = build({"x": payload(300, 1), "y": payload(5000, 2)}, 3, high_junk=True)
    with cfb.CompoundFile(data) as f:
        assert f.size("x") == 300 and f.size("y") == 5000 and f.read("y") == payload(5000, 2)


def test_reads_from_path_bytearray_and_file_object(tmp_path):
    data = build(sample_tree(), 3)
    path = tmp_path / "f.bin"
    path.write_bytes(data)
    assert cfb.is_cfb(data) and cfb.is_cfb(path) and cfb.is_cfb(str(path)) and cfb.is_cfb(bytearray(data))
    assert not cfb.is_cfb(b"PK\3\4" + bytes(600)) and not cfb.is_cfb(tmp_path / "missing")
    want = cfb.CompoundFile(data).read("s9000")
    with cfb.CompoundFile(str(path)) as f:
        assert f.read("s9000") == want
    with cfb.CompoundFile(bytearray(data)) as f:
        assert f.read("s9000") == want
    with open(path, "rb") as h, cfb.CompoundFile(h) as f:
        assert f.read("s9000") == want
        assert not h.closed
    f = cfb.CompoundFile(str(path))
    f.close()
    with pytest.raises(PackportError):
        f.read("s9000")


def test_streams_are_listed_depth_first_with_each_storage_sorted_by_name():
    tree = {"bb": b"1", "a": {"zz": b"2", "y": b"3"}, "c": b"4", "AAA": b"5"}
    with cfb.CompoundFile(build(tree)) as f:
        assert f.streams() == [["AAA"], ["a", "y"], ["a", "zz"], ["bb"], ["c"]]
        assert f.storages() == [["a"]]


# --------------------------------------------------------------------------------- a real MSI
def _make_msi(folder: Path) -> Path | None:
    if os.name != "nt":
        return None
    system = Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32"
    script = Path(__file__).parent / "data" / "make_msi.ps1"
    if not script.is_file() or not (system / "makecab.exe").is_file():
        return None
    folder.mkdir(exist_ok=True)
    (folder / "notes.txt").write_text("hello from the installer\r\n" * 500)
    ddf = folder / "cab.ddf"
    ddf.write_text("\n".join([".Set CabinetNameTemplate=sample.cab", f".Set DiskDirectoryTemplate={folder}",
                              ".Set Cabinet=on", ".Set Compress=on", f'"{folder / "notes.txt"}" notes.txt']) + "\n")
    subprocess.run([str(system / "makecab.exe"), "/F", str(ddf)], capture_output=True, cwd=folder, check=False)
    msi = folder / "sample.msi"
    powershell = system / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    if (folder / "sample.cab").exists() and powershell.is_file():
        subprocess.run([str(powershell), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script),
                        "-Out", str(msi), "-Cab", str(folder / "sample.cab")], capture_output=True, check=False)
    return msi if msi.exists() else None


def real_fixtures(tmp_path_factory) -> list[Path]:
    """Every file with the CFB signature under tests/data (and in the folder PACKPORT_CFB_FILES
    names), plus an MSI that Windows Installer writes here."""
    found: list[Path] = []
    here = Path(__file__).parent
    more = os.environ.get("PACKPORT_CFB_FILES")
    for root in (here / "data", *([Path(more)] if more else [])):
        for p in root.rglob("*") if root.is_dir() else ():
            try:
                if p.is_file() and "__pycache__" not in p.parts and p.read_bytes()[:8] == cfb.MAGIC:
                    found.append(p)
            except OSError:
                pass
    msi = _make_msi(tmp_path_factory.mktemp("msi"))
    if msi is not None:
        found.append(msi)
    return found


def test_real_files_match_olefile(tmp_path_factory):
    files = real_fixtures(tmp_path_factory)
    if not files:
        pytest.skip("no real compound file here (Windows Installer isn't available)")
    for p in files:
        assert assert_same_as_olefile(p) > 0, p


# ------------------------------------------------------------------------------ damaged files
def small_file(version: int = 3):
    info: dict = {}
    tree = {"big": payload(20_000, 1), "small": payload(300, 2), "d": {"inner": payload(5000, 3)}, "z": payload(50, 4)}
    return build(tree, version, info=info), info


def consume(data: bytes) -> None:
    with cfb.CompoundFile(data) as f:
        for p in f.streams():
            f.size(p)
            f.read(p)


def must_raise(data: bytes) -> None:
    start = time.perf_counter()
    with pytest.raises(PackportError):
        consume(data)
    assert time.perf_counter() - start < TIME_LIMIT


def damaged_cases() -> dict:
    data, info = small_file()
    ss = info["ss"]
    big, small = (stream_of(n, info) for n in ("big", "small"))
    first = big["start"]  # 20,000 bytes: 40 sectors in a row
    cases: dict[str, bytes] = {}
    for cut in (0, 100, 511, 512, 700, 1024, len(data) // 2, len(data) - ss, len(data) - 1):
        cases[f"cut-short-at-{cut}"] = data[:cut]
    cases["not-cfb"] = b"PK\3\4" + bytes(2000)
    cases["byte-order"] = patch(data, 28, "<H", 0xFEFF)
    cases["version-5"] = patch(data, 26, "<H", 5)
    cases["v3-with-4096-sectors"] = patch(data, 30, "<H", 12)
    cases["mini-sector-size"] = patch(data, 32, "<H", 7)
    cases["mini-cutoff"] = patch(data, 56, "<I", 8192)
    cases["fat-chain-loops-to-first"] = set_fat(data, info, first + 10, first)
    cases["fat-chain-loops-on-itself"] = set_fat(data, info, first + 3, first + 3)
    cases["fat-chain-leaves-the-file"] = set_fat(data, info, first + 5, 0x00FFFFF0)
    cases["fat-chain-runs-into-free"] = set_fat(data, info, first + 5, FREE)
    cases["fat-chain-runs-into-fat-sector"] = set_fat(data, info, first + 5, FATS)
    cases["fat-chain-ends-early"] = set_fat(data, info, first + 5, ENDC)
    cases["stream-start-outside-file"] = patch(data, dir_offset(info, "big") + 116, "<I", 9_999_999)
    cases["size-larger-than-chain"] = patch(data, dir_offset(info, "big") + 120, "<Q", 30_000)
    cases["size-larger-than-file"] = patch(data, dir_offset(info, "big") + 120, "<Q", 0xFFFFFFFF)
    cases["mini-size-larger-than-chain"] = patch(data, dir_offset(info, "small") + 120, "<Q", 4000)
    cases["mini-start-outside-mini-stream"] = patch(data, dir_offset(info, "small") + 116, "<I", 5000)
    cases["mini-chain-loops"] = patch(data, (info["minifat_start"] + 1) * ss + 4 * small["start"], "<I", small["start"])
    cases["mini-stream-outside-file"] = patch(data, dir_offset(info, "Root Entry") + 116, "<I", 7_000_000)
    cases["mini-stream-size-larger-than-file"] = patch(data, dir_offset(info, "Root Entry") + 120, "<Q", 0xFFFFFFFF)
    cases["fat-sector-count-huge"] = patch(data, 44, "<I", 0x7FFFFFFF)
    cases["difat-count-huge"] = patch(data, 72, "<I", 0x7FFFFFFF)
    cases["fat-sector-outside-file"] = patch(data, 76, "<I", 0x00FFFFFF)
    cases["fat-sector-free-in-header"] = patch(data, 76, "<I", FREE)
    cases["directory-start-outside-file"] = patch(data, 48, "<I", 0x00FFFFFF)
    cases["directory-chain-loops"] = set_fat(data, info, info["dir_start"], info["dir_start"])
    cases["minifat-start-outside-file"] = patch(data, 60, "<I", 0x00FFFFFF)
    cases["root-entry-not-root"] = patch(data, (info["dir_start"] + 1) * ss + 66, "<B", 1)
    root_off = (info["dir_start"] + 1) * ss
    cases["directory-child-out-of-range"] = patch(data, root_off + 76, "<I", 100_000)
    cases["directory-child-is-root"] = patch(data, root_off + 76, "<I", 0)
    cases["directory-child-unallocated"] = patch(data, root_off + 76, "<I", 7)
    nodes = info["nodes"]
    for i, n in enumerate(nodes):
        if i and n.get("right", cfb.NOSTREAM) != cfb.NOSTREAM:
            cases["directory-right-loops-to-itself"] = patch(data, root_off + 128 * i + 72, "<I", i)
            break
    for i, n in enumerate(nodes):
        if i and n.get("left", cfb.NOSTREAM) != cfb.NOSTREAM:
            cases["directory-left-points-up"] = patch(data, root_off + 128 * i + 68, "<I", nodes[0]["child"])
            break
    d = next(i for i, n in enumerate(nodes) if n["name"] == "d")
    cases["storage-child-points-to-its-parent"] = patch(data, root_off + 128 * d + 76, "<I", d)
    cases["directory-name-length-odd"] = patch(data, root_off + 128 * 1 + 64, "<H", 7)
    cases["directory-name-length-over-64"] = patch(data, root_off + 128 * 1 + 64, "<H", 66)
    cases["directory-name-length-zero"] = patch(data, root_off + 128 * 1 + 64, "<H", 0)
    cases["nested-over-512-deep"] = build(_nested(600), 3)
    v4, v4info = small_file(4)
    cases["v4-cut-short"] = v4[:len(v4) - 4096]
    cases["v4-fat-loop"] = set_fat(v4, v4info, stream_of("big", v4info)["start"] + 2,
                                   stream_of("big", v4info)["start"])
    cases["v4-size-2-to-the-50"] = patch(v4, dir_offset(v4info, "big") + 120, "<Q", 1 << 50)
    cases["v4-fat-count-huge"] = patch(v4, 44, "<I", 0x7FFFFFFF)
    dinfo: dict = {}
    dd = build({"a": payload(10_000, 2), "b": payload(50, 3)}, 3, min_fat=300, info=dinfo)
    cases["difat-chain-loops"] = patch(dd, (dinfo["difat_sectors"][0] + 1) * 512 + 127 * 4, "<I", dinfo["difat_sectors"][0])
    cases["difat-chain-ends-early"] = patch(dd, (dinfo["difat_sectors"][0] + 1) * 512 + 127 * 4, "<I", ENDC)
    cases["difat-start-outside-file"] = patch(dd, 68, "<I", 0x00FFFFFF)
    cases["difat-entry-outside-file"] = patch(dd, (dinfo["difat_sectors"][0] + 1) * 512, "<I", 0x00FFFFFF)
    return cases


DAMAGED = damaged_cases()


@pytest.mark.parametrize("name", DAMAGED)
def test_damaged_files_raise_packport_error_quickly(name):
    must_raise(DAMAGED[name])


def test_the_undamaged_base_files_open_fine():
    for v in (3, 4):
        consume(small_file(v)[0])
    consume(build({"a": payload(10_000, 2), "b": payload(50, 3)}, 3, min_fat=300))


def test_a_chain_longer_than_the_size_is_fine():
    data, info = small_file()
    data = patch(data, dir_offset(info, "big") + 120, "<Q", 15_000)  # 40 sectors chained, 30 needed
    with cfb.CompoundFile(data) as f:
        assert f.read("big") == payload(20_000, 1)[:15_000]


def test_random_bit_flips_never_hang_or_raise_anything_else():
    data, _ = small_file()
    rng = random.Random(3)
    start = time.perf_counter()
    for _ in range(400):
        b = bytearray(data)
        for _ in range(rng.randint(1, 6)):
            b[rng.randrange(len(b))] = rng.randrange(256)
        try:
            consume(bytes(b))
        except PackportError:
            pass
    assert time.perf_counter() - start < 20
