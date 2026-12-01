# SPDX-License-Identifier: GPL-2.0-or-later
"""mods/exfat/payload/exfat_core.c on the host (mods/exfat/test/host.c) against
images from scripts/media/exfat_image.py: listing, lookup, reads in every
chunk shape, re-opening by location, in-place writes checked with the
independent reader of test_make_exfat_image.py, and refusals that leave the
image untouched."""
import os
import random
import shutil
import subprocess
import sys

import pytest

from helpers import path as repo_path
import test_make_exfat_image as ref

sys.path.insert(0, repo_path("scripts", "media"))
import exfat_image  # noqa: E402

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
def test_writes_that_need_space_are_refused_untouched(host, image, tmp_path, off, n):
    src, _ = image
    img = str(tmp_path / "w.img")
    shutil.copyfile(src, img)
    assert run(host, img, "write", "Contents/frag.wav", off, "ab" * n) == "write -7\n"
    assert open(img, "rb").read() == open(src, "rb").read()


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
    from helpers import run_script
    img = tmp_path / "f.img"
    r = run_script("scripts/media/make_usb_image.py", tmp_path / "small", img, 16) \
        if (tmp_path / "small").mkdir() is None else None
    assert r.returncode == 0, r.stderr
    r = subprocess.run([host, str(img), "ls", ""], capture_output=True)
    assert r.returncode == 1 and r.stdout == b"mount -2\n"
