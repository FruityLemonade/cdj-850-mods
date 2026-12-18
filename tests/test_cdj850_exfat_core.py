# SPDX-License-Identifier: GPL-2.0-or-later
"""mods/exfat/payload/exfat_core.c on the host (mods/exfat/test/host.c) against
images from scripts/media/exfat_image.py: listing, lookup, reads in every
chunk shape, re-opening by location, in-place writes checked with the
independent reader of test_make_exfat_image.py; then allocation: files and
directories created, grown (NoFatChain runs turned into FAT chains),
truncated, removed and renamed, a directory grown past its cluster, a full
volume. After each change the reference reader checks every set checksum,
name hash and the bitmap, and on macOS fsck_exfat checks the volume."""
import os
import platform
import random
import re
import shutil
import subprocess
import sys

import pytest

from helpers import path as repo_path

# The independent reader and the image builder live in the emulator (CDJ_EMULATOR).
ref = pytest.importorskip("test_make_exfat_image", reason="needs CDJ_EMULATOR: the emulator's tests/test_make_exfat_image.py")
exfat_image = pytest.importorskip("exfat_image", reason="needs CDJ_EMULATOR: the emulator's scripts/media/exfat_image.py")

CORE = repo_path("mods", "exfat", "payload")
HOST_C = repo_path("mods", "exfat", "test", "host.c")
SECTOR = 512

pytestmark = pytest.mark.skipif(shutil.which("cc") is None, reason="needs a host C compiler")


@pytest.fixture(scope="module")
def host(tmp_path_factory):
    out = tmp_path_factory.mktemp("host") / "host"
    subprocess.run(["cc", "-std=c11", "-O1", "-g", "-Wall", "-Wextra", "-Werror",
                    "-fsanitize=address,undefined", "-I", os.path.join(CORE, "include"),
                    HOST_C, os.path.join(CORE, "exfat_core.c"), "-o", str(out)], check=True)
    return str(out)


def blob(n, seed):
    return random.Random(seed).randbytes(n)


FILES = {
    "README.TXT": b"hello",
    "empty.dat": b"",
    "one.bin": blob(1, 1),
    "s511.bin": blob(511, 2),
    "s512.bin": blob(512, 3),
    "s513.bin": blob(513, 4),
    "abc": b"lower",
    "PIONEER/rekordbox/export.pdb": blob(70000, 5),
    "Contents/Ümläut Artist/" + "Long " * 40 + "Title.flac": blob(300001, 6),
    "Contents/frag.wav": blob(200000, 7),
}
FILES.update({"Many/file%03d with a long name.mp3" % i: blob(i * 37, 100 + i) for i in range(60)})
FRAGMENT = ["Contents/frag.wav", "PIONEER/rekordbox/export.pdb"]


@pytest.fixture(scope="module")
def media(tmp_path_factory):
    root = tmp_path_factory.mktemp("media")
    for rel, data in FILES.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    return root


IMAGES = [("mbr", 4), ("super", 32), ("gpt", 128), ("mbr", 0.5)]


@pytest.fixture(scope="module", params=IMAGES, ids=["%s-%gk" % i for i in IMAGES])
def image(request, media, tmp_path_factory):
    layout, ckb = request.param
    out = tmp_path_factory.mktemp("img") / "x.img"
    exfat_image.make_image(str(media), str(out), 64, layout, ckb, fragment=FRAGMENT)
    return str(out), layout


def run(host, img, *args, binary=False):
    r = subprocess.run([host, img] + [str(a) for a in args], capture_output=True)
    assert r.returncode == 0, (r.stdout, r.stderr)
    return r.stdout if binary else r.stdout.decode()


def listing(host, img, path):
    rows = {}
    for line in run(host, img, "ls", path).splitlines():
        name, attr, size, nofat, index = line.split("\t")
        rows[name] = (int(attr), int(size), int(nofat))
    return rows


def test_root_and_subdirectories_list(host, image):
    img, _ = image
    root = listing(host, img, "")
    assert {"README.TXT", "empty.dat", "abc", "PIONEER", "Contents", "Many"} <= set(root)
    assert root["README.TXT"][:2] == (0x20, 5)
    assert root["PIONEER"][0] & 0x10
    many = listing(host, img, "/Many")
    assert len(many) == 60
    assert many["file042 with a long name.mp3"][1] == 42 * 37
    art = listing(host, img, "Contents/Ümläut Artist")
    assert list(art) == ["Long " * 40 + "Title.flac"]


@pytest.mark.parametrize("chunks", [["65536"], ["1", "511", "4099u", "8192"], ["512u"], ["8192", "3"]])
def test_every_file_reads_back(host, image, chunks):
    img, _ = image
    for rel, data in FILES.items():
        got = run(host, img, "cat", rel, *chunks, binary=True)
        assert got == data, rel


def test_random_offsets(host, image):
    img, _ = image
    data = FILES["Contents/frag.wav"]
    rnd = random.Random(9)
    for _ in range(25):
        off = rnd.randrange(len(data) + 10)
        n = rnd.randrange(1, 20000)
        got = run(host, img, "pread", "Contents/frag.wav", off, n, binary=True)
        assert got == data[off:off + n]


def test_lookup_folds_case(host, image):
    img, _ = image
    assert run(host, img, "cat", "readme.txt", binary=True) == b"hello"
    assert run(host, img, "cat", "pioneer\\REKORDBOX\\Export.PDB", binary=True) == FILES["PIONEER/rekordbox/export.pdb"]
    assert run(host, img, "cat", "ABC", binary=True) == b"lower"
    assert run(host, img, "cat", "contents/ümläut artist/" + "long " * 40 + "title.flac",
               binary=True) == FILES["Contents/Ümläut Artist/" + "Long " * 40 + "Title.flac"]
    r = subprocess.run([host, img, "stat", "nope/README.TXT"], capture_output=True)
    assert r.returncode == 1 and b"lookup -4" in r.stdout
    r = subprocess.run([host, img, "stat", "README.TXT/x"], capture_output=True)
    assert r.returncode == 1 and b"lookup -5" in r.stdout


def test_reopen_by_location(host, image):
    img, _ = image
    assert run(host, img, "reopen", "Many/file059 with a long name.mp3") == "file059 with a long name.mp3\n"


def test_large_reads_go_straight_to_the_callers_buffer(host, image):
    img, _ = image
    r = subprocess.run([host, img, "cat", "Contents/frag.wav", "65536"], capture_output=True)
    n = int(r.stderr.split()[1])
    # the data's own sectors plus metadata (boot sector, FAT and directory sectors)
    assert n < 200000 // SECTOR + 60, r.stderr


def volume(img, layout):
    with open(img, "rb") as f:
        return ref.volume_of(f.read(), layout)


def test_in_place_write_changes_only_those_bytes(host, image, tmp_path):
    src, layout = image
    img = str(tmp_path / "w.img")
    shutil.copyfile(src, img)
    before = open(img, "rb").read()
    payload = bytes(range(256)) * 5 + b"tail"
    off = 4096 * 3 - 100                       # crosses sector and (for 4 KB) cluster boundaries
    assert run(host, img, "write", "Contents/frag.wav", off, payload.hex()) == "write %d\n" % len(payload)
    after = open(img, "rb").read()
    fs = ref.ExFat(volume(img, layout))
    _, data = fs.get("Contents/frag.wav")
    want = bytearray(FILES["Contents/frag.wav"])
    want[off:off + len(payload)] = payload
    assert data == bytes(want)
    changed = sum(a != b for a, b in zip(before, after))
    assert 0 < changed <= len(payload)
    assert fs.bitmap_matches()


@pytest.mark.parametrize("off,n", [(199990, 20), (200000, 1)])
def test_writes_past_the_end_grow_the_file(host, image, tmp_path, off, n):
    src, layout = image
    img = str(tmp_path / "w.img")
    shutil.copyfile(src, img)
    assert run(host, img, "write", "Contents/frag.wav", off, "ab" * n) == "write %d\n" % n
    fs = ref.ExFat(volume(img, layout))
    want = bytearray(FILES["Contents/frag.wav"])
    want[off:off + n] = b"\xab" * n
    assert fs.get("Contents/frag.wav")[1] == bytes(want)
    assert fs.bitmap_matches()
    fsck(img)


# ---- allocation ---------------------------------------------------------------

def fsck(img):
    """macOS fsck_exfat on the image (attached without mounting); skipped elsewhere."""
    if platform.system() != "Darwin" or not shutil.which("hdiutil"):
        return
    out = subprocess.run(["hdiutil", "attach", "-imagekey", "diskimage-class=CRawDiskImage", "-nomount", img],
                         capture_output=True, text=True, check=True).stdout
    devs = re.findall(r"^(/dev/disk\d+(?:s\d+)?)\s", out, re.M)
    whole = devs[0]
    try:
        part = devs[1] if len(devs) > 1 else whole
        r = subprocess.run(["fsck_exfat", "-n", part.replace("/dev/disk", "/dev/rdisk")],
                           capture_output=True, text=True)
        assert r.returncode == 0 and "appears to be OK" in r.stdout, r.stdout + r.stderr
    finally:
        subprocess.run(["hdiutil", "detach", whole], capture_output=True)


def script(host, img, lines):
    r = subprocess.run([host, img, "script", "-"], input="\n".join(lines) + "\n",
                       capture_output=True, text=True)
    assert r.returncode == 0, (r.stdout, r.stderr)
    assert "busy 0" in r.stderr, r.stderr
    return r.stdout.splitlines()


def check(img, layout, model):
    """Every file and directory of `model` (path -> bytes, or None for a directory) is on the volume."""
    fs = ref.ExFat(volume(img, layout))
    for path, data in model.items():
        (attr, *_), got = fs.get(path)
        if data is None:
            assert attr & 0x10, path
        else:
            assert not attr & 0x10 and got == data, path
    assert fs.bitmap_matches()
    vol = volume(img, layout)
    assert not vol[106] & 2, "VolumeDirty left set"
    return fs


def fresh(image, tmp_path, name="a.img"):
    src, layout = image
    img = str(tmp_path / name)
    shutil.copyfile(src, img)
    return img, layout


def test_the_decks_first_mount_layout(host, image, tmp_path):
    """What the deck creates on a stick it has not seen: folders, USBMNG.DAT, MODSET.DAT."""
    img, layout = fresh(image, tmp_path)
    out = script(host, img, ["mkdir PIONEER/CDJ", "mkdir PIONEER/MPJ", "mkdir PIONEER/USBANLZ",
                             "create PIONEER/USBANLZ/USBMNG.DAT", "zeros 409600", "close",
                             "create PIONEER/MODSET.DAT", "write " + "5a" * 700, "close",
                             "mkdir PIONEER/CDJ", "create pioneer/modset.dat"])
    assert out == ["0", "0", "0", "0", "409600", "0", "0", "700", "0", "-9", "-9"]
    check(img, layout, {"PIONEER/CDJ": None, "PIONEER/MPJ": None,
                        "PIONEER/USBANLZ/USBMNG.DAT": bytes(409600), "PIONEER/MODSET.DAT": b"\x5a" * 700,
                        "PIONEER/rekordbox/export.pdb": FILES["PIONEER/rekordbox/export.pdb"]})
    fsck(img)


def test_attributes_change_and_the_set_checksum_follows(host, image, tmp_path):
    img, layout = fresh(image, tmp_path)
    out = script(host, img, ["mkdir NEW", "attr NEW 0x02", "attr README.TXT 0x21", "attr PIONEER 0x16"])
    assert out == ["0", "0", "0", "0"]
    fs = check(img, layout, {"NEW": None, "README.TXT": b"hello"})
    root = fs.listdir()
    assert root["NEW"][0] == 0x12 and root["README.TXT"][0] == 0x21 and root["PIONEER"][0] == 0x16
    fsck(img)


def test_names_the_core_will_not_create(host, image, tmp_path):
    img, _ = fresh(image, tmp_path)
    before = open(img, "rb").read()
    out = script(host, img, ["create a?b", "create Ümläut", "mkdir ..", "create nope/x", "create README.TXT/x",
                             "create " + "n" * 256])
    assert out == ["-8", "-8", "-8", "-4", "-5", "-8"]
    assert open(img, "rb").read() == before


def test_a_nofatchain_file_becomes_a_chain_when_its_neighbour_is_taken(host, image, tmp_path):
    img, layout = fresh(image, tmp_path)
    cb = ref.ExFat(volume(img, layout)).cb
    a, b = blob(cb + 10, 20), blob(cb * 2 + 1, 21)
    out = script(host, img, ["create uno.bin", "write " + a[:cb].hex(), "create dos.bin", "write " + b.hex(),
                       "open uno.bin", "seek %d" % cb, "write " + a[cb:].hex(), "close"])
    fs = check(img, layout, {"uno.bin": a, "dos.bin": b})
    attr, first, length, nofat = fs.listdir()["uno.bin"]
    assert not nofat and len(fs.clusters(first, length, nofat)) == 2
    assert out == ["0", str(cb), "0", str(len(b)), "0", "0", "10", "0"]
    fsck(img)


def test_truncate_frees_and_grows_with_zeros(host, image, tmp_path):
    img, layout = fresh(image, tmp_path)
    free0 = int(script(host, img, ["free"])[0].split()[1])
    data = FILES["Contents/frag.wav"]
    out = script(host, img, ["open Contents/frag.wav", "trunc 1000", "close", "free",
                             "open Many/file010 with a long name.mp3", "trunc 0", "trunc 5000", "close",
                             "open Contents/frag.wav", "trunc 0", "close", "free"])
    fs = check(img, layout, {"Contents/frag.wav": b"", "Many/file010 with a long name.mp3": bytes(5000)})
    assert fs.listdir(*fs.listdir()["Contents"][1:]) ["frag.wav"][1:3] == (0, 0)
    assert out[:3] == ["0", "0", "0"]
    freed = int(out[3].split()[1]) - free0
    assert freed == -(-len(data) // fs.cb) - -(-1000 // fs.cb)
    fsck(img)


def test_a_directory_grows_past_its_first_cluster(host, image, tmp_path):
    img, layout = fresh(image, tmp_path)
    cb = ref.ExFat(volume(img, layout)).cb
    n = cb // 32 // 3 + 20                   # three entries per name of up to 15 characters
    # mostly empty files, so even 128 KB clusters leave room; every 100th holds a byte
    lines = ["mkdir Big"] + ["create Big/T%04d.DAT" % i + ("\nwrite %02x" % (i & 0xFF) if i % 100 == 0 else "")
                             for i in range(n)]
    lines += ["create t%03d" % i for i in range(n)]
    out = script(host, img, lines)
    assert set(out) <= {"0", "1"}
    model = {"Big/T%04d.DAT" % i: bytes([i & 0xFF]) if i % 100 == 0 else b"" for i in range(n)}
    model.update({"t%03d" % i: b"" for i in range(n)})
    fs = check(img, layout, model)
    attr, first, length, nofat = fs.listdir()["Big"]
    assert length >= 2 * cb
    fsck(img)


def test_a_full_volume(host, media, tmp_path):
    img = str(tmp_path / "full.img")
    exfat_image.make_image(str(media), img, 4, "super", 4)
    free = int(script(host, img, ["free"])[0].split()[1])
    chunk = "00" * 65536
    out = script(host, img, ["create big.bin"] + ["write " + chunk] * (free * 4096 // 65536 + 2) + ["close", "free"])
    assert out[-1] == "0 0"
    assert "-7" in out
    fs = ref.ExFat(open(img, "rb").read())
    (_, first, length, nofat), data = fs.get("big.bin")
    assert length == free * 4096 and data == bytes(length)
    assert fs.bitmap_matches()
    out = script(host, img, ["mkdir more", "open big.bin", "trunc 4096", "close", "mkdir more", "free"])
    assert out[0] == "-7" and out[-2] == "0" and int(out[-1].split()[1]) == free - 2
    fsck(img)


def names_of(fs, path):
    """Every live name in directory `path` (a list, so a name written twice shows twice)."""
    if path:
        _, first, length, nofat = fs.get(path)[0]
        raw = fs.read(first, length, nofat)
    else:
        raw = fs.read_chain(fs.root)
    out = []
    for t, es in fs.entries(raw):
        if t == 0x85:
            out.append(b"".join(es[64 + 32 * i + 2:64 + 32 * i + 32]
                                for i in range(es[1] - 1)).decode("utf-16-le")[:es[35]])
    return out


@pytest.mark.parametrize("seed", range(6))
def test_random_operations_against_a_model(host, image, tmp_path, seed):
    img, layout = fresh(image, tmp_path)
    rnd = random.Random(seed)
    model = {"Contents/frag.wav": bytearray(FILES["Contents/frag.wav"]),
             "PIONEER/rekordbox/export.pdb": bytearray(FILES["PIONEER/rekordbox/export.pdb"])}
    dirs = ["", "Contents", "PIONEER"]
    gone = set()
    lines, expect, cur = [], [], None

    def emit(line, want=None):
        lines.append(line)
        expect.append(want)

    for step in range(80):
        op = rnd.random()
        if op < 0.1:
            d = rnd.choice(dirs) + "/D%d" % step
            emit("mkdir " + d)
            dirs.append(d.strip("/"))
            cur = None
        elif op < 0.25 or cur is None:
            cur = (rnd.choice(dirs) + "/f%d.bin" % step).strip("/")
            emit("create " + cur)
            model[cur] = bytearray()
        elif op < 0.5:
            data = model[cur]
            off = rnd.randrange(len(data) + 1)
            n = rnd.choice([1, 100, 511, 512, 4096, 9000, 33000])
            payload = blob(n, step * 7 + seed)
            emit("seek %d" % off)
            emit("write " + payload.hex())
            data[off:off + n] = payload
        elif op < 0.6:
            size = rnd.choice([0, 1, 4095, 4097, len(model[cur]) // 2, len(model[cur]) + 7000])
            emit("trunc %d" % size)
            model[cur] = model[cur][:size] + bytes(max(0, size - len(model[cur])))
        elif op < 0.7:
            cur = rnd.choice(sorted(model))
            emit("open " + cur)
        elif op < 0.8:
            cur = None
            if rnd.random() < 0.2:
                emit("rm " + rnd.choice(dirs) + "/missing%d" % step, "-4")
            elif model:
                victim = rnd.choice(sorted(model))
                emit("rm " + victim, "0")
                del model[victim]
                gone.add(victim)
        elif model:
            cur = None
            src = rnd.choice(sorted(model))
            if rnd.random() < 0.15 and len(model) > 1:
                emit("mv %s|%s" % (src, rnd.choice(sorted(set(model) - {src}))), "-9")
                continue
            # short names, and long ones that need more File Name entries than the old set had
            name = rnd.choice(["m%d.BAK" % step, "moved %d " % step + "with a much longer name " * rnd.randrange(1, 6)])
            dst = (rnd.choice(dirs) + "/" + name.strip()).strip("/")
            emit("mv %s|%s" % (src, dst), "0")
            model[dst] = model.pop(src)
            gone.discard(dst)
            gone.add(src)
    emit("close")
    out = script(host, img, lines)
    for line, want, got in zip(lines, expect, out):
        assert got == want if want else not got.startswith("-"), (line, got, want)
    fs = check(img, layout, {k: bytes(v) for k, v in model.items()} | {d: None for d in dirs if d})
    for d in dirs:
        names = names_of(fs, d)
        assert len(names) == len(set(names)), (d, names)
    for path in gone - set(model):
        parent, _, name = path.rpartition("/")
        assert name not in names_of(fs, parent), path
    fsck(img)


def test_remove_and_rename(host, image, tmp_path):
    img, layout = fresh(image, tmp_path)
    fs = ref.ExFat(volume(img, layout))
    free0 = int(script(host, img, ["free"])[0].split()[1])
    frag = fs.listdir(*fs.listdir()["Contents"][1:])["frag.wav"]
    assert not frag[3]                                # a FAT chain
    cb = fs.cb
    long = "a much longer name that needs three File Name entries.dat"
    out = script(host, img, [
        "create nf.bin", "write " + blob(3 * cb, 30).hex(), "close",       # NoFatChain, 3 clusters
        "rm nf.bin", "rm Contents/frag.wav", "rm nf.bin", "rm Contents", "rm nope/x",
        "mv README.TXT|" + long, "mv abc|empty.dat", "mv one.bin|Many/ONE.BIN", "mv " + long + "|r.txt",
        "mv s511.bin|S511.BIN", "mv missing|x", "mv PIONEER|Contents/PIONEER", "mv Contents|Stuff",
        "mv s512.bin|bad?name", "free"])
    assert out[:3] == ["0", str(3 * cb), "0"]
    assert out[3:8] == ["0", "0", "-4", "-8", "-4"]
    assert out[8:17] == ["0", "-9", "0", "0", "0", "-4", "-8", "0", "-8"]
    freed = int(out[17].split()[1]) - free0
    # frag.wav's clusters, less any the renames took to grow a directory (the bitmap check is exact)
    assert -(-len(FILES["Contents/frag.wav"]) // cb) - 2 <= freed <= -(-len(FILES["Contents/frag.wav"]) // cb)
    fs = check(img, layout, {"r.txt": b"hello", "abc": b"lower", "Many/ONE.BIN": FILES["one.bin"],
                             "S511.BIN": FILES["s511.bin"], "Stuff/Ümläut Artist": None, "PIONEER": None})
    root = names_of(fs, "")
    assert not {"README.TXT", long, "one.bin", "s511.bin", "nf.bin", "Contents"} & set(root)
    assert "frag.wav" not in names_of(fs, "Stuff")
    fsck(img)


def test_the_disc_memory_safe_save(host, image, tmp_path):
    """FUN_0c05ba7c / FUN_0c05c6e2: PDJ -> BAK, a new PDJ written with "w+", BAK removed;
    FUN_0c05b9b4 on load: a BAK left over replaces the PDJ."""
    img, layout = fresh(image, tmp_path)
    old, new = blob(1500, 40), blob(5000, 41)
    pdj, bak = "PIONEER/CDJ/CDJ00001.PDJ", "PIONEER/CDJ/CDJ00001.BAK"
    out = script(host, img, ["mkdir PIONEER/CDJ", "create " + pdj, "write " + old.hex(), "close",
                             "mv %s|%s" % (pdj, bak), "create " + pdj, "write " + new.hex(), "close",
                             "rm " + bak])
    assert out == ["0", "0", "1500", "0", "0", "0", "5000", "0", "0"]
    fs = check(img, layout, {pdj: new})
    assert names_of(fs, "PIONEER/CDJ") == ["CDJ00001.PDJ"]
    # a save cut off after the rename and the new PDJ: the load puts the BAK back
    out = script(host, img, ["mv %s|%s" % (pdj, bak), "create " + pdj, "write " + old[:100].hex(), "close",
                             "rm " + pdj, "mv %s|%s" % (bak, pdj), "rm " + bak])
    assert out == ["0", "0", "100", "0", "0", "0", "-4"]
    fs = check(img, layout, {pdj: new})
    assert names_of(fs, "PIONEER/CDJ") == ["CDJ00001.PDJ"]
    fsck(img)


def test_a_broken_entry_set_is_skipped(host, media, tmp_path):
    img = str(tmp_path / "c.img")
    _, vol = exfat_image.make_image(str(media), img, 64, "super", 4)
    fs = ref.ExFat(open(img, "rb").read())
    root = fs.listdir()
    # flip a name byte of README.TXT's set inside the root directory cluster
    h = fs.heap * SECTOR + (fs.root - 2) * fs.cb
    raw = open(img, "rb").read()
    at = raw.index("README.TXT".encode("utf-16-le"), h, h + fs.cb)
    with open(img, "r+b") as f:
        f.seek(at)
        f.write(b"X")
    names = listing(host, img, "")
    assert "README.TXT" not in names and "empty.dat" in names
    assert "README.TXT" in root


def test_a_fat_stick_is_not_taken(host, tmp_path, media):
    pytest.importorskip("pyfatfs")
    from emu import EMU
    maker = EMU / "scripts" / "media" / "make_usb_image.py"    # the emulator's stick maker
    if not maker.is_file():
        pytest.skip("scripts/media/make_usb_image.py is not present (needs CDJ_EMULATOR)")
    img = tmp_path / "f.img"
    (tmp_path / "small").mkdir()
    r = subprocess.run([sys.executable, str(maker), str(tmp_path / "small"), str(img), "16"],
                       capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr
    r = subprocess.run([host, str(img), "ls", ""], capture_output=True)
    assert r.returncode == 1 and r.stdout == b"mount -2\n"
