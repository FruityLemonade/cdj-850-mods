# SPDX-License-Identifier: GPL-2.0-or-later
"""The exfat mod's compiled code behind the SH7263's write-back operand cache.

QEMU's memory is coherent, a deck's is not: 8 KB of operand cache, 4 ways of 128 lines of 16
bytes, written back when a line is evicted, and a mirror at +0x20000000 that goes round it. A
variable accessed through the mirror that shares its line with one accessed through the cache
gets an old value back when that line is evicted. The first exfat build kept its lock byte that
way: the byte came back "taken" after the first folder entry was read and the next exFAT call
waited for ever, so a CDJ-850 froze when an exFAT stick was inserted, and the emulator never
showed it.

This runs the payload itself (tests/sh2a.py) on such a cache: the mount, then what the browser
does first, with other code using the cache in between. Needs the sh-elf toolchain and the
emulator's image writer (CDJ_EMULATOR), no firmware and no QEMU."""
import struct
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "mods"), str(ROOT)]

import payloadbuild  # noqa: E402
from emu import EMU  # noqa: E402
from sh2a import Memory, Sh2a, signed  # noqa: E402

sys.path.insert(0, str(EMU / "scripts" / "media"))

pytestmark = pytest.mark.skipif(not payloadbuild.have_toolchain(), reason="sh-elf toolchain not installed")

MIRROR = 0x20000000
LINE, SETS, WAYS = 16, 128, 4


class CachedMemory(Memory):
    """SDRAM behind the operand cache: cached below 0x20000000, uncached in the mirror."""

    def __init__(self):
        super().__init__()
        self.sets = [[] for _ in range(SETS)]           # [tag, bytes, dirty], least recent first

    def _line(self, addr):
        tag = addr & ~(LINE - 1)
        ways = self.sets[addr // LINE % SETS]
        for i, line in enumerate(ways):
            if line[0] == tag:
                ways.append(ways.pop(i))
                return line
        if len(ways) == WAYS:
            self._write_back(ways.pop(0))
        line = [tag, bytearray(super().read(tag, LINE)), False]
        ways.append(line)
        return line

    def _write_back(self, line):
        if line[2]:
            super().write(line[0], line[1])

    def read(self, addr, size):
        if addr & MIRROR:
            return super().read(addr & ~MIRROR, size)
        off = addr & (LINE - 1)
        return bytes(self._line(addr)[1][off:off + size])

    def write(self, addr, data):
        if addr & MIRROR:
            super().write(addr & ~MIRROR, data)
            return
        line, off = self._line(addr), addr & (LINE - 1)
        line[1][off:off + len(data)] = data
        line[2] = True

    def fetch(self, addr):
        return struct.unpack(">H", super().read(addr, 2))[0]

    def purge(self, addr, size):
        """usb_dma_start's ocache_purge_range: write back and drop every line of the range."""
        for tag in range(addr & ~(LINE - 1), addr + size, LINE):
            ways = self.sets[tag // LINE % SETS]
            for line in [w for w in ways if w[0] == tag]:
                self._write_back(line)
                ways.remove(line)

    def dma_in(self, addr, data):
        self.purge(addr, len(data))
        super().write(addr, data)

    def dma_out(self, addr, size):
        self.purge(addr, size)
        return super().read(addr, size)


class Hang(AssertionError):
    pass


# The firmware the payload calls, per player: name -> address (exfat_fw.c, c850.h, c350.h), and
# the file and directory slot tables (pointer; the s16 count is behind it).
PLAYERS = {
    "cdj850": dict(vol_read=0x0C01D0D6, vol_write=0x0C01D0F0, set_errno=0x0C0951BE, set_errno_ret=0x0C09519A,
                   delay_ms=0x0C0CE5E8, part_scan=0x0C098830, irq_save=0x0C0C688A, irq_restore=0x0C0C6894,
                   files=0x0C9E841C, dirs=0x0C9E8424),
    "cdj350": dict(vol_read=0x0C01D3EA, vol_write=0x0C01D402, set_errno=0x0C08AD50, set_errno_ret=0x0C08AD2E,
                   delay_ms=0x0C0C2AF0, part_scan=0x0C08E254, irq_save=0x0C0BAF62, irq_restore=0x0C0BAF6C,
                   files=0x0C9CC1AC, dirs=0x0C9CC1B4),
}
VOL, SECTOR0, PATHS, SLOTS, STACK, OTHER = 0x0C816000, 0x0C817000, 0x0C818000, 0x0CA00000, 0x0CB10000, 0x0CC00000


class Deck(Sh2a):
    """One task calling the payload's entry points; the firmware below them is Python."""

    def __init__(self, player, mods, img):
        super().__init__(CachedMemory())
        at = PLAYERS[player]
        self.img = bytearray(img)
        payload = payloadbuild.build(mods, player)
        self.sym = lambda name: payloadbuild.lookup(payload.symbols, name)
        raw = super(CachedMemory, self.mem)
        for base, size in ((VOL, 0x3000), (SLOTS, 0x20000), (STACK - 0x4000, 0x4000), (OTHER, 0x8000),
                           (at["files"] & ~0xFFF, 0x1000)):
            raw.add(base, bytes(size))
        # the loader copies the payload through the mirror: nothing of it is in the cache
        raw.add(payloadbuild.BASE, payload.blob + bytes(-len(payload.blob) % LINE))
        self.mem.put32(at["files"], SLOTS)
        self.mem.write(at["files"] + 4, struct.pack(">h", 8))
        self.mem.put32(at["dirs"], SLOTS + 0x10000)
        self.mem.write(at["dirs"] + 4, struct.pack(">h", 8))
        self.mem.write(VOL + 0x11, b"C")
        self.firmware = {at[name]: getattr(self, name) for name in at if name not in ("files", "dirs")}
        self.errno = self.waited = 0

    def word(self, pc):
        return self.mem.fetch(pc)

    def step(self, pc):
        if pc in self.firmware:
            self.r[0] = (self.firmware[pc](*self.r[4:8]) or 0) & 0xFFFFFFFF
            return self.pr
        return super().step(pc)

    # ---- firmware
    def vol_read(self, vol, lba, buf, n):
        self.mem.dma_in(buf, self.img[lba * 512:(lba + n) * 512])

    def vol_write(self, vol, lba, buf, n):
        self.img[lba * 512:(lba + n) * 512] = self.mem.dma_out(buf, n * 512)

    def set_errno(self, err, ret, *_):
        self.errno = signed(err)
        return ret

    def set_errno_ret(self, err, handle, *_):
        self.errno = signed(err)
        return -1 if signed(err) < 0 else 0

    def delay_ms(self, ms, *_):
        """Only the lock sleeps, and nobody else holds it here."""
        self.waited += 1
        if self.waited > 50:
            raise Hang("the exFAT lock is never free: the deck is frozen")

    def part_scan(self, *_):
        return -1                                       # no FAT partition

    def irq_save(self, *_):
        old, self.sr = self.sr, self.sr | 0xF0
        return old

    def irq_restore(self, sr, *_):
        self.sr = sr

    # ---- calls
    def call(self, name, *args):
        """payload function `name`, then other code that uses the whole operand cache."""
        self.r[4:4 + len(args)] = args
        self.r[15] = STACK
        self.pr = self.RET
        self.run(self.sym(name), self.RET, limit=3000000)
        assert self.sr & 0xF0 == 0, name + " left the interrupts masked"
        result = self.r[0]
        for off in range(0, 0x8000, LINE):
            self.mem.read(OTHER + off, 4)
        return result

    def mount(self):
        self.mem.write(SECTOR0, bytes(self.img[:512]))
        r = self.call("exfat_part_scan", VOL, SECTOR0)
        self.mem.write(VOL + 0x6E, b"\x80")             # the driver's "mounted" flag
        return r

    def path(self, text, at=PATHS):
        self.mem_write(at, (text + "\0").encode("utf-16-be"))
        return at

    def mem_write(self, addr, data):
        for i, b in enumerate(data):
            self.mem.write(addr + i, bytes([b]))

    def mem_read(self, addr, size):
        return b"".join(self.mem.read(addr + i, 1) for i in range(size))


TRACK = bytes((i * 7 + (i >> 8)) & 0xFF for i in range(5000))


@pytest.fixture(scope="module")
def stick(tmp_path_factory):
    return _stick(tmp_path_factory, 4)


def _stick(tmp_path_factory, cluster_kb):
    exfat_image = pytest.importorskip("exfat_image", reason="needs the emulator's scripts/media/exfat_image.py (CDJ_EMULATOR)")
    root = tmp_path_factory.mktemp("media")
    (root / "Music").mkdir()
    (root / "Music" / "A long track name.wav").write_bytes(TRACK)
    out = tmp_path_factory.mktemp("img") / "x.img"
    exfat_image.make_image(str(root), str(out), 8, "mbr", cluster_kb)
    return out.read_bytes()


def _site_build(build_id):
    import patcher
    return sorted(set(patcher.BUILDS[build_id]["mods"]) & set(payloadbuild.payload_mods("cdj850")))


BUILDS = {"cdj850": lambda: ("cdj850", ["exfat"]),
          "cdj850-normal": lambda: ("cdj850", _site_build("normal")),
          "cdj850-development": lambda: ("cdj850", _site_build("development")),
          "cdj350": lambda: ("cdj350", ["exfat"])}


@pytest.mark.parametrize("build", BUILDS)
def test_stick_mounts_browses_and_reads_behind_the_cache(build, stick):
    d = Deck(*BUILDS[build](), stick)
    assert d.mount() == 0

    folder = d.call("exfat_dir_open", d.path("C:/Music"))
    assert folder, d.errno
    entry = d.call("exfat_dir_read", folder)
    name = "A long track name.wav"
    assert d.mem_read(entry + 0x12, 2 * len(name)).decode("utf-16-be") == name
    assert d.call("exfat_dir_read", folder) == 0
    assert d.call("exfat_dir_close", folder) == 0

    mode = PATHS + 0x400
    d.mem_write(mode, b"r\0")
    h = d.call("exfat_open", d.path("C:/Music/" + name), mode)
    assert h, d.errno
    buf = OTHER + 0x100
    assert d.call("exfat_read", buf, 1, len(TRACK), h) == len(TRACK)
    assert d.mem_read(buf, len(TRACK)) == TRACK
    assert d.call("exfat_close", h) == 0

    d.mem_write(mode, b"w\0")
    h = d.call("exfat_open", d.path("C:/NEW.DAT"), mode)
    assert h, d.errno
    assert d.call("exfat_write", buf, 1, 700, h) == 700
    assert d.call("exfat_close", h) == 0
    assert d.waited == 0


@pytest.mark.parametrize("cluster_kb", [4, 64, 128, 256])
@pytest.mark.parametrize("player", PLAYERS)
def test_volume_figures_pass_the_stock_mount(player, cluster_kb, tmp_path_factory):
    """After usb_volume_mount the FAT library refuses a volume (errno -16, "NO USB") whose
    sector size (vol+0x70) times sectors per cluster (vol+4) is over 0x10000 (0x0C09983E)."""
    d = Deck(player, ["exfat"], _stick(tmp_path_factory, cluster_kb))
    assert d.mount() == 0
    lba = struct.unpack(">I", d.mem_read(VOL + 0x2C, 4))[0]
    d.mem_write(SECTOR0, d.img[lba * 512:lba * 512 + 512])
    assert d.call("exfat_bpb", VOL, SECTOR0) == 0
    spc = struct.unpack(">H", d.mem_read(VOL + 4, 2))[0]
    assert spc == min(cluster_kb, 64) * 2
    assert d.call("exfat_dir_open", d.path("C:/Music")), d.errno


@pytest.mark.parametrize("player", PLAYERS)
def test_the_lock_makes_a_second_task_wait(player, stick):
    """A call that finds the lock taken sleeps until the holder is done, and leaves it free."""
    d = Deck(player, ["exfat"], stick)
    assert d.mount() == 0
    lock = d.sym("exfat_lock")
    d.mem.write(lock, b"\x01")

    def holder_finishes(ms, *_):
        d.waited += 1
        if d.waited == 3:
            d.mem.write(lock, b"\x00")
    d.firmware[PLAYERS[player]["delay_ms"]] = holder_finishes
    assert d.call("exfat_getattr", d.path("C:/Music")) == 0x10
    assert d.waited == 3 and d.mem.read(lock, 1) == b"\x00"
