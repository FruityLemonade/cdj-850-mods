# SPDX-License-Identifier: GPL-2.0-or-later
"""quant_loops on the CDJ-350 MAIN 1.14: loops snap to the rekordbox beat grid.

* static: the pool-word redirects (stock words, the instructions that read
  them, all outside the boot-critical closure; the feeder's loop-out word
  included), composition with flac, no FPU code and small stack frames;
* the compiled payload on the SH-2A interpreter (tests/sh2a.py) against a
  Python reference: frame rounding, beat search, auto loop points (4 beats,
  variable tempo, window edge, Q SIZE), LOOP IN/OUT points as block loops
  (in record = the frame of the in block, out record = the frame of the
  first pass's last block), and the entry points end to end including the
  state-6 cued auto loop. The block wraps themselves: test_cdj350_block_loops.py;
* live (QEMU cdj350 machine + baken stick): auto 4-beat loop (`beat_loop`)
  and manual LOOP IN/OUT (`loop_in` / `loop_out`) pressed off-beat on a
  128.00 BPM track, verified against the grid entries in RAM.
"""
import os
import struct
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
import emu  # noqa: E402
from emu import EMU  # noqa: E402
sys.path.insert(0, str(ROOT / "mods"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import patch_main  # noqa: E402
import payloadbuild  # noqa: E402
from sh2a import Memory, Sh2a  # noqa: E402

MAIN = EMU / "extract" / "cdj350" / "c350_main_unpacked.bin"
FLASH = EMU / "extract" / "cdj350" / "flash_cdj350.bin"
BAKEN = EMU / "tools" / "baken" / "baken"
BASE = 0x0C000000
MODS = [
    "quant_loops", "quant_loops_auto_send",
    "quant_loops_loop_in", "quant_loops_loop_in2", "quant_loops_loop_in3",
    "quant_loops_loop_out", "quant_loops_loop_out2", "quant_loops_loop_out3",
    "quant_loops_tick", "quant_loops_blocks",
]
NEXT_SECTOR = 0x0C006A92
AUDIO_SEND_CMD = 0x0C0C7850
STATE4_KEYS = 0x0C0D28AC

POOLS = [
    (0x0C0CE8B4, NEXT_SECTOR, [0x0C0CE696, 0x0C0CE848], "quant_loops_auto_in"),
    (0x0C0CEBCC, AUDIO_SEND_CMD, [
        0x0C0CE7E0, 0x0C0CE7FC, 0x0C0CE82E, 0x0C0CEA0E, 0x0C0CEA3C,
        0x0C0CEA5A, 0x0C0CEA7E, 0x0C0CEAC8, 0x0C0CEAE6, 0x0C0CEB0A, 0x0C0CEB70,
    ], "quant_loops_auto_send"),
    (0x0C0D1380, NEXT_SECTOR, [0x0C0D1270], "quant_loops_loop_in"),
    (0x0C0D2728, NEXT_SECTOR, [0x0C0D260A], "quant_loops_loop_in"),
    (0x0C0D31B8, NEXT_SECTOR, [0x0C0D30C2], "quant_loops_loop_in"),
    (0x0C0D1688, AUDIO_SEND_CMD, [
        0x0C0D1410, 0x0C0D15D4, 0x0C0D15E2, 0x0C0D1628, 0x0C0D1636, 0x0C0D1668,
    ], "quant_loops_loop_out"),
    (0x0C0D1984, AUDIO_SEND_CMD, [
        0x0C0D172A, 0x0C0D1782, 0x0C0D178E, 0x0C0D18D8, 0x0C0D18E4,
        0x0C0D1930, 0x0C0D193A, 0x0C0D1964, 0x0C0D196E,
    ], "quant_loops_loop_out"),
    (0x0C0D1BB8, AUDIO_SEND_CMD, [0x0C0D1A3C, 0x0C0D1A46], "quant_loops_loop_out"),
    (0x0C0C7F7C, STATE4_KEYS, [0x0C0C7D92], "quant_loops_tick_entry"),
    (0x0C06EDB0, 0x0C0161C8, [0x0C06EBF6], "quant_loops_out_isr"),
]

GRID_CTX = 0x0C9B8F34
BASE_TENTHS = 0x0C9B8E24
USB_MODE = 0x0CD48D0E
SOURCE = 0x0CD48D06
PLAYER_STATE = 0x0CD48D11     # + source
LOOP_ACTIVE = 0x0CD48BD1
LOOP_OUT_CMD = 0x0CD48CCC
LOOP_D1C0 = 0x0CD48574
CUE_FRAME = 0x0C7E4D4C
CUE_TRACK = 0x0CD48D5A
IN_SECTOR = 0x0C7E4D1C
PLAY_FRAME = 0x0C7E4D30
LOOP_IN = 0x0C7E4D4C
LOOP_OUT = 0x0C7E4D74
OUT_REQ = 0x0C7E4D8C
TRACK_LENGTH = 0x0C7E4DBC
SECTOR_TABLE = 0x0C73F4F0     # 16 bytes per ring sector, +0 = frame
TRACK_TABLE = 0x0C73F4F8      # +8 = track
RING_ALT = 0x0C7E4F78
TRACKLEN_TABLE = 0x0CD3D7E0   # + slot * 0x33C

needs_toolchain = pytest.mark.skipif(not payloadbuild.have_toolchain(), reason="sh-elf toolchain not installed")
needs_main = pytest.mark.skipif(not MAIN.is_file(), reason="extract/cdj350/c350_main_unpacked.bin is not present (needs CDJ_EMULATOR)")


def ms_to_frames(ms):
    return (ms * 75 + 500) // 1000


def blk(ms):
    """Grid ms -> the nearest feeder block (84 samples, 525 a second)."""
    return (ms * 21 + 20) // 40


class Grid:
    def __init__(self, entries, w=0, total=None, base=None):
        self.e, self.w = entries, w
        self.total = len(entries) + 500 * w if total is None else total
        self.base = (entries[0][1] + 5) // 10 if base is None else base

    def ok(self, i):
        if not self.e or self.base == 0:
            return False
        for j in range(max(0, i - 8), min(len(self.e), i + 9)):
            t = (self.e[j][1] + 5) // 10
            if t == self.base or (t > self.base and self.base == 1800):
                return True
        return False

    def f(self, i):
        return ms_to_frames(self.e[i][2])

    def at_or_before(self, frame):
        if not self.e:
            return -2
        if frame < self.f(0):
            return -1 if self.w == 0 else -2
        if frame >= self.f(len(self.e) - 1):
            return -2 if 500 * self.w + len(self.e) < self.total else len(self.e) - 1
        lo, hi = 0, len(self.e) - 1
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if self.f(mid) <= frame:
                lo = mid
            else:
                hi = mid
        return lo

    def nearest(self, frame):
        i = self.at_or_before(frame)
        if i == -2:
            return -2
        if i == -1:
            return 0
        if i + 1 >= len(self.e):
            return i
        return i if frame - self.f(i) <= self.f(i + 1) - frame else i + 1

    def ms_after(self, i, k):
        if i + k < len(self.e):
            return self.e[i + k][2]
        bpm100 = self.e[i][1] or 13000
        return self.e[i][2] + (k * 6000000 + bpm100 // 2) // bpm100

    def grid_ms(self, i, p):
        """Grid time of p sixteenths of a beat after beat i (quant_loops_grid_ms)."""
        t0 = self.ms_after(i, p >> 4)
        r = p & 15
        return t0 if r == 0 else t0 + (r * (self.ms_after(i, (p >> 4) + 1) - t0) + 8) // 16

    def pt(self, i, s):
        return ms_to_frames(self.grid_ms(i, s))

    def point_nearest(self, frame, step):
        """Nearest point every `step` sixteenths (ties to the earlier one): (beat, step)."""
        i = self.at_or_before(frame)
        if i == -2:
            return None
        if i == -1:
            return 0, 0
        if i + 1 >= len(self.e):
            return i, 0
        s = min(range(0, 17, step), key=lambda s: (abs(self.pt(i, s) - frame), s))
        return (i + 1, 0) if s == 16 else (i, s)

    # ---- block loops (quant_loops.c) ----

    def pt_in(self, i, s):
        """A grid point as a loop in frame: the frame that holds its block."""
        return blk(self.grid_ms(i, s)) // 7

    def step_of(self, i, loop_in):
        """The 1/16 step (0..16) whose in frame is loop_in, else whose rounded frame is; else 17."""
        for f in (self.pt_in, self.pt):
            s = next((s for s in range(17) if f(i, s) == loop_in), None)
            if s is not None:
                return s
        return 17

    def block_len(self, i, p0, q):
        """(num, den): q/16 beats from step p0 of beat i in 1/40 blocks."""
        n = len(self.e)
        bpm, last, j = self.e[i][1], i + (p0 + q + 15) // 16, i + 1
        while j <= last and j < n and self.e[j][1] == bpm:
            j += 1
        if bpm and q <= 512 and (j > last or j >= n):
            return q * 7875000, bpm
        ms = self.grid_ms(i, p0 + q) - self.grid_ms(i, p0)
        t = self.tempo_len(i, p0, q, ms) if q <= 512 else None
        if t is not None:
            return t, 64
        return ms * 21, 1

    def tempo_len(self, i, p0, q, ms):
        """quant_loops' ql_tempo_len: the length summed over the beats' own tempos in 1/(40 x 64)
        blocks, when it agrees with the ms times within 1 ms; else None."""
        p, end, total = p0, p0 + q, 0
        while p < end:
            j, k = i + p // 16, min(16 - (p & 15), end - p)
            if j >= len(self.e) or not self.e[j][1]:
                return None
            bpm, a = self.e[j][1], k * 7875000
            total += (a // bpm) * 64 + ((a % bpm) * 64 + bpm // 2) // bpm
            p += k
        return total if abs(total - ms * 21 * 64) <= 21 * 64 else None

    def point_loop(self, i, s, q):
        """(in_blk, a0, num, den) of the loop q/16 beats long from grid point (i, s)."""
        ms = self.grid_ms(i, s)
        return (blk(ms), (ms * 21 + 20) % 40) + self.block_len(i, s, q)

    @staticmethod
    def len0(b):
        in_blk, a0, num, den = b
        return (num + a0 * den) // (40 * den)

    def out_frame(self, b):
        """The CDJ-350's stock out record of block loop b: the frame of its first pass's last block."""
        return (b[0] + max(self.len0(b), 1) - 1) // 7

    def in_spec(self, loop_in):
        """(on, beat, p0, in_blk, a0) of the loop whose in record is loop_in; on 2 = grid point,
        1 = off the grid (the frame's first block); None when the grid cannot say."""
        i = self.at_or_before(loop_in)
        if i == -2:
            return None
        i = max(i, 0)
        if not self.ok(i):
            return None
        s = self.step_of(i, loop_in)
        if s <= 16:
            ms = self.grid_ms(i, s)
            return 2, i, s, blk(ms), (ms * 21 + 20) % 40
        return 1, i, 0, loop_in * 7, 20

    def auto_loop(self, pos, beats=4, div=1):
        """The block loop of the auto loop at pos: (in_blk, a0, num, den), or None."""
        pn = self.point_nearest(pos, 16 // div)
        if pn is None or not self.ok(pn[0]):
            return None
        return self.point_loop(pn[0], pn[1], beats * 16)

    def auto_points(self, pos, beats=4, div=1):
        """in = the frame of the in block, out = the stock out record; None when the playhead
        would be past the out."""
        b = self.auto_loop(pos, beats, div)
        if b is None:
            return None
        fin = b[0] // 7
        fout = max(self.out_frame(b), fin)
        return None if fout <= pos else (fin, fout)

    def in_point(self, pos, div=1):
        """LOOP IN: the nearest point as a loop in frame."""
        pn = self.point_nearest(pos, 16 // div)
        return pos if pn is None or not self.ok(pn[0]) else self.pt_in(*pn)

    def out_loop(self, loop_in, pos, div=1):
        """LOOP OUT's block loop: (in_blk, a0, num, den), or None when the grid cannot say."""
        step = 16 // div
        pn = self.point_nearest(pos, step)
        if pn is None or not self.ok(pn[0]):
            return None
        i, s = pn
        sp = self.in_spec(loop_in)
        if sp is None:
            return None
        on, k, p0, in_blk, a0 = sp
        s = 0 if i < k else s + (i - k) * 16
        while blk(self.grid_ms(k, s)) <= in_blk:
            s += step
            if s >= p0 + 64:
                return None
        if on == 2:
            num, den = self.block_len(k, p0, s - p0)
        else:
            num, den = (blk(self.grid_ms(k, s)) - in_blk) * 40, 1
        return in_blk, a0, num, den

    def out_point(self, loop_in, pos, div=1):
        b = self.out_loop(loop_in, pos, div)
        return pos if b is None else self.out_frame(b)


def _grid(n, bpm100, start_ms=0):
    if callable(bpm100):
        out, t = [], start_ms
        for k in range(n):
            b = bpm100(k)
            out.append((k % 4 + 1, b, round(t)))
            t += 6000000.0 / b
        return out
    return [(k % 4 + 1, bpm100, round(start_ms + k * 6000000.0 / bpm100)) for k in range(n)]


GRIDS = {
    "128 @0.35": _grid(40, 12800, 350),
    "127.96 @0.35": _grid(40, 12796, 350),
    "120->133.33": _grid(80, lambda k: 12000 if k < 32 else 13333, 0),
    "200 clamp": _grid(20, 20000, 100),
}


# ---- static ----

@needs_main
def test_static_pool_words_outside_the_boot_critical_closure():
    import bootcrit
    img = MAIN.read_bytes()
    bc = bootcrit.closure(img, BASE, byteorder=">")
    readers_of = {p: [] for p, _, _, _ in POOLS}
    for pc in range(BASE, BASE + len(img) - 1, 2):
        w = struct.unpack(">H", img[pc - BASE:pc - BASE + 2])[0]
        if (w & 0xF000) == 0xD000:
            pool = (pc & ~3) + 4 + (w & 0xFF) * 4
            if pool in readers_of:
                readers_of[pool].append(pc)
    for pool, stock, want_readers, _ in POOLS:
        assert struct.unpack(">I", img[pool - BASE:pool - BASE + 4])[0] == stock
        assert readers_of[pool] == want_readers
        assert not bc.hit(pool - BASE, pool - BASE + 4), hex(pool)
        for pc in want_readers:
            assert not bc.hit(pc - BASE, pc - BASE + 2), hex(pc)


@needs_toolchain
@needs_main
def test_composes_with_flac(tmp_path):
    img = MAIN.read_bytes()
    both = ["flac", "flac_header", "flac_pcm", "flac_size", "flac_file_close",
            "flac_audio_open", "flac_audio_open2"] + MODS
    out = patch_main.patch(img, both, model="cdj350")
    assert len(out) == len(img)
    p = payloadbuild.build(["flac", "quant_loops"], "cdj350")
    assert payloadbuild.lookup(p.symbols, "quant_loops_auto_in") != 0


@needs_toolchain
def test_payload_has_no_fpu_code_and_small_frames(tmp_path):
    p = payloadbuild.build(["quant_loops"], "cdj350")
    assert all(bytes_ <= 512 for bytes_ in p.stack.values())
    blob = tmp_path / "payload.bin"
    blob.write_bytes(p.blob)
    dis = subprocess.run(
        [payloadbuild.tool_prefix() + "objdump", "-d", "-b", "binary", "-m", "sh2a", "-EB", str(blob)],
        capture_output=True, check=True,
    ).stdout.decode()
    assert not any(op in dis for op in ("fmov", "fadd", "fmul", "fdiv", "flds", "fsts"))


# ---- SH-2A interpreter ----

def _payload():
    return payloadbuild.build(["quant_loops"], "cdj350")


def _mem(p):
    m = Memory()
    m.add(payloadbuild.BASE, p.blob)
    m.add(0x0F000000, bytes(0x4000))
    m.add(GRID_CTX, bytes(0x7C + 8 * 1000))
    m.add(BASE_TENTHS, bytes(2))
    m.add(USB_MODE, bytes(1))
    m.add(SOURCE, bytes(1))
    m.add(PLAYER_STATE, bytes(4))
    m.add(LOOP_ACTIVE, bytes(1))
    m.add(LOOP_OUT_CMD, bytes(4))
    m.add(LOOP_D1C0, bytes(4))
    m.add(IN_SECTOR, bytes(0xA4))     # covers 0x0C7E4D1C..0x0C7E4DC0
    m.add(CUE_TRACK, bytes(2))
    m.add(RING_ALT, bytes(1))
    m.add(TRACKLEN_TABLE, bytes(0x33C * 4))
    m.add(SECTOR_TABLE, bytes(2400 * 16))
    m.add(0x0DDFE000, bytes(0x400))
    m.add(0x0C9BE004, b"\xC3\x02\x10" + bytes(0x15))   # settings record: quantize and drift on
    return m


def _call(p, m, sym, *args, stack=()):
    cpu = Sh2a(m)
    cpu.r[15] = 0x0F003800
    for k, v in enumerate(args):
        cpu.r[4 + k] = v & 0xFFFFFFFF
    for k, v in enumerate(stack):
        m.put32(cpu.r[15] + k * 4, v & 0xFFFFFFFF)
    cpu.run(payloadbuild.lookup(p.symbols, sym), Sh2a.RET)
    return cpu.r[0]


def _put_grid(m, g, w=0, total=None, base=None, ok=1):
    m.put32(GRID_CTX + 0x70, ok)
    m.put32(GRID_CTX + 0x74, len(g) + 500 * w if total is None else total)
    m.write(GRID_CTX + 0x78, struct.pack(">HH", w, 2 if total and total > 1000 else 1))
    for k, (bib, bpm100, ms) in enumerate(g):
        m.write(GRID_CTX + 0x7C + k * 8, struct.pack(">HHI", bib, bpm100, ms))
    b = min((g[0][1] + 5) // 10, 1800) if g and base is None else (base or 0)
    m.write(BASE_TENTHS, struct.pack(">H", b))


def _s32(u):
    return u - 0x100000000 if u >= 0x80000000 else u


@needs_toolchain
def test_ms_to_frames_rounds():
    p = _payload()
    m = _mem(p)
    for ms in (0, 1, 6, 7, 13, 14, 350, 12345, 600000, 3600000):
        assert _call(p, m, "quant_loops_ms_to_frames", ms) == ms_to_frames(ms)


@needs_toolchain
def test_beat_search_on_the_interpreter():
    p = _payload()
    m = _mem(p)
    entries = GRIDS["128 @0.35"]
    _put_grid(m, entries)
    g = Grid(entries)
    for frame in (0, 26, 27, 44, 45, 61, 62, 600, 1400, 2000):
        assert _s32(_call(p, m, "quant_loops_beat_at_or_before", frame)) == g.at_or_before(frame)
        assert _s32(_call(p, m, "quant_loops_beat_nearest", frame)) == g.nearest(frame)
    entries1 = _grid(1000, 12800, 15000)
    _put_grid(m, entries1, w=1, total=2000)
    g1 = Grid(entries1, w=1, total=2000)
    for frame in (0, 1125, 1500, 50000):
        assert _s32(_call(p, m, "quant_loops_beat_at_or_before", frame)) == g1.at_or_before(frame)
        assert _s32(_call(p, m, "quant_loops_beat_nearest", frame)) == g1.nearest(frame)


@needs_toolchain
def test_auto_points_on_the_interpreter():
    p = _payload()
    m = _mem(p)
    m.write(USB_MODE, b"\x01")
    for name, entries in GRIDS.items():
        _put_grid(m, entries)
        g = Grid(entries)
        for pos in (0, 15, 26, 30, 44, 45, 1120, 1135, 1390, 2000):
            ok = _call(p, m, "quant_loops_auto_points", pos, 4, 0x0F002000, 0x0F002004)
            want = g.auto_points(pos, 4)
            assert (ok, m.u32(0x0F002000), m.u32(0x0F002004))[:1 if want is None else 3] == (
                (0,) if want is None else (1, want[0], want[1])
            ), (name, pos)
    # no grid / CD mode -> 0
    m.write(USB_MODE, b"\x00")
    assert _call(p, m, "quant_loops_auto_points", 100, 4, 0x0F002000, 0x0F002004) == 0


@needs_toolchain
def test_out_record_holds_the_last_block_of_the_pass():
    """The stock records of a block loop: in = the frame that holds the in block, out = the
    frame that holds the first pass's last block. The CDJ-350's stock test plays the out frame
    whole and wraps after it (seen live), so the stock wrap is never due before the block wrap,
    and the play reaches the out frame every pass (the "out frame reached" branch of the feeder
    starts LOOP DIVIDE's beat module there)."""
    p = _payload()
    m = _mem(p)
    m.write(USB_MODE, b"\x01")
    for name in ("128 @0.35", "127.96 @0.35", "120->133.33"):
        entries = GRIDS[name]
        _put_grid(m, entries)
        g = Grid(entries)
        for i in range(len(entries) - 4):
            b = g.point_loop(i, 0, 64)
            in_blk, out_blk = b[0], b[0] + g.len0(b)
            fin, fout = in_blk // 7, (out_blk - 1) // 7
            if not g.ok(i):          # past the tempo change the grid no longer gives the tempo
                assert _call(p, m, "quant_loops_auto_points", fin, 4, 0x0F002000, 0x0F002004) == 0
                continue
            assert _call(p, m, "quant_loops_auto_points", fin, 4, 0x0F002000, 0x0F002004) == 1
            assert (m.u32(0x0F002000), m.u32(0x0F002004)) == (fin, fout), (name, i)
            assert 7 * fout < out_blk <= 7 * (fout + 1)     # the stock wrap: at 7 * (out + 1)
            # LOOP OUT at the beat 4 after an in on beat i: the same loop (where that beat's
            # tempo is still the deck's; else stock)
            want = fout if g.ok(i + 4) else g.f(i + 4)
            assert g.out_point(fin, g.f(i + 4)) == want, (name, i)
            assert _call(p, m, "quant_loops_out_point", fin, g.f(i + 4)) == want, (name, i)


QSIZE_BYTE = {1: 0x00, 2: 0x60, 4: 0x70}   # settings +0x17: the quantize size (c350_ui.h)


@needs_toolchain
@pytest.mark.parametrize("div", [2, 4])
def test_quantize_size_on_the_interpreter(div):
    """UTILITY Q SIZE 1/2 or 1/4 beat: LOOP IN, LOOP OUT and the auto loop's in snap to the
    nearest point every 1/div beat; the auto loop stays 4 beats of grid time from there."""
    p = _payload()
    m = _mem(p)
    m.write(USB_MODE, b"\x01")
    m.write(0x0C9BE004 + 0x17, bytes([QSIZE_BYTE[div]]))
    off_beat = 0
    for name in ("128 @0.35", "127.96 @0.35", "120->133.33"):
        entries = GRIDS[name]
        _put_grid(m, entries)
        g = Grid(entries)
        for pos in range(20, 1300, 7):
            assert _call(p, m, "quant_loops_in_point", pos) == g.in_point(pos, div), (name, pos)
            off_beat += g.in_point(pos, div) != g.in_point(pos)
            ok = _call(p, m, "quant_loops_auto_points", pos, 4, 0x0F002000, 0x0F002004)
            want = g.auto_points(pos, 4, div)
            assert ok == (want is not None), (name, pos)
            if want:
                assert (m.u32(0x0F002000), m.u32(0x0F002004)) == want, (name, pos)
            loop_in = g.in_point(pos, div)
            for d in (3, 9, 20, 40):
                assert _call(p, m, "quant_loops_out_point", loop_in, loop_in + d) == \
                    g.out_point(loop_in, loop_in + d, div), (name, pos, d)
    assert off_beat                      # some points really are between the beats


def _stub(m, addr, insns):
    m.write(addr, b"".join(struct.pack(">H", w) for w in insns))


def _entry_mem(p, entries, state=3, tracklen=30000):
    m = _mem(p)
    _put_grid(m, entries)
    m.write(USB_MODE, b"\x01")
    m.write(SOURCE, b"\x02")
    m.write(PLAYER_STATE + 2, bytes([state]))
    m.write(RING_ALT, b"\x00")
    m.put32(TRACKLEN_TABLE + 0x33C, tracklen)
    m.put32(TRACK_LENGTH, tracklen)

    # Stand-in for c350_next_sector (0x0C006A92, 2 mod 4): copies 0x0DDFE100 -> IN_SECTOR
    # mov.l @(10,pc),r1; mov.w @r1,r0; mov.l @(10,pc),r2; rts; mov.w r0,@r2
    m.add(NEXT_SECTOR, bytes(32))
    _stub(m, NEXT_SECTOR, [0xD102, 0x6011, 0xD202, 0x000B, 0x2201, 0x0009, 0x0009])
    m.put32(NEXT_SECTOR + 10, 0x0DDFE100)
    m.put32(NEXT_SECTOR + 14, IN_SECTOR)
    # Stand-in for c350_ring_sector_to_frame (0x0C0090D6, 2 mod 4): SECTOR_TABLE[r4 * 16]
    m.add(0x0C0090D6, bytes(32))
    _stub(m, 0x0C0090D6, [0x644F, 0x4408, 0x4408, 0xD102, 0x341C, 0x000B, 0x6042, 0x0009, 0x0009])
    m.put32(0x0C0090D6 + 18, SECTOR_TABLE)
    # Stand-in for c350_ring_add (0x0C008E38, 0 mod 4): (r4 + r5) % 2400
    m.add(0x0C008E38, bytes(32))
    _stub(m, 0x0C008E38, [0x345C, 0x4411, 0x8901, 0xD002, 0x340C, 0x000B, 0x6043, 0x0009, 2400 >> 16, 2400 & 0xFFFF])
    # Stand-in for c350_sector_track (0x0C006950, 0 mod 4): TRACK_TABLE[r4 * 16]
    m.add(0x0C006950, bytes(32))
    _stub(m, 0x0C006950, [0x644F, 0x4408, 0x4408, 0xD102, 0x341C, 0x000B, 0x6042, 0x0009])
    m.put32(0x0C006950 + 16, TRACK_TABLE)
    # Stand-in for c350_audio_send_cmd (0x0C0C7850): records 8 args at 0x0DDFE200
    log = 0x0DDFE200
    m.add(AUDIO_SEND_CMD, bytes(64))
    _stub(m, AUDIO_SEND_CMD, [
        0xD007, 0x1040, 0x1051, 0x1062, 0x1073,
        0x61F2, 0x1014, 0x51F1, 0x1015, 0x51F2, 0x1016, 0x51F3, 0x1017,
        0x000B, 0x0009, 0x0009,
        log >> 16, log & 0xFFFF,
    ])
    m.write(log, bytes(32))
    return m, log


def _ring(m, first_frame, track=1):
    for s in range(2400):
        m.put32(SECTOR_TABLE + s * 16, first_frame + s)
        m.put32(TRACK_TABLE + s * 16, track)


def _log(m, log):
    return [m.u32(log + k * 4) for k in range(8)]


@needs_toolchain
def test_auto_loop_entry_points_end_to_end():
    p = _payload()
    entries = GRIDS["128 @0.35"]
    g = Grid(entries)
    for pos in (225, 231, 246):
        m, log = _entry_mem(p, entries)
        _ring(m, first_frame=pos - 1000)
        m.write(0x0DDFE100, struct.pack(">h", 1000))
        _call(p, m, "quant_loops_auto_in")
        want = g.auto_points(pos, 4)
        sector = struct.unpack(">h", m.read(IN_SECTOR, 2))[0]
        assert sector == 1000 + (want[0] - pos)
        # send
        _call(p, m, "quant_loops_auto_send", 0x1E, 0, pos + 138, 0, stack=(0, 0, 0, 2))
        assert _log(m, log)[2] == want[1]
        assert m.u32(LOOP_OUT_CMD) == want[1]
        # post-send keep: must NOT overwrite IN_SECTOR with NEXT_SECTOR (say 1005)
        m.write(0x0DDFE100, struct.pack(">h", 1005))
        _call(p, m, "quant_loops_auto_in")
        assert struct.unpack(">h", m.read(IN_SECTOR, 2))[0] == sector
    # state 6 (cued): skips auto_in, quant_loops_auto_send snaps from CUE_FRAME
    m, log = _entry_mem(p, entries, state=6)
    m.put32(CUE_FRAME, 231)
    m.write(CUE_TRACK, struct.pack(">H", 1))
    _call(p, m, "quant_loops_auto_send", 0x1E, 0, 231 + 138, 0, stack=(0, 0, 0, 2))
    b = g.auto_loop(231, 4)
    sp = g.in_spec(231)
    assert _log(m, log)[2] == g.out_frame(sp[3:5] + b[2:])   # the cue's in, the grid's length
    # no grid tempo -> stock
    m, log = _entry_mem(p, entries)
    m.write(BASE_TENTHS, struct.pack(">H", 1300))
    _ring(m, first_frame=231 - 1000)
    m.write(0x0DDFE100, struct.pack(">h", 1000))
    _call(p, m, "quant_loops_auto_in")
    _call(p, m, "quant_loops_auto_send", 0x1E, 0, 369, 0, stack=(0, 0, 0, 2))
    assert _log(m, log)[2] == 369


@needs_toolchain
def test_loop_in_out_on_the_interpreter():
    """LOOP IN takes the frame of the nearest point's block; LOOP OUT sends the out record of the
    block loop from the in and arms that block loop (in block, first out block)."""
    p = _payload()
    sym = lambda m, n: m.u32(payloadbuild.lookup(p.symbols, "quant_loops_" + n))
    for name in ("127.96 @0.35", "128 @0.35"):
        entries = GRIDS[name]
        g = Grid(entries)
        for pos in (215, 231, 600):
            m, log = _entry_mem(p, entries)
            _ring(m, first_frame=pos - 1000)
            m.write(0x0DDFE100, struct.pack(">h", 1000))
            _call(p, m, "quant_loops_loop_in")
            loop_in = g.in_point(pos)
            assert struct.unpack(">h", m.read(IN_SECTOR, 2))[0] == 1000 + loop_in - pos
            m.put32(LOOP_IN, loop_in)
            out_pos = loop_in + 40
            sector = 1000 + out_pos - pos
            arms = sym(m, "blk_arms")
            _call(p, m, "quant_loops_loop_out", 1, 1, 0, 3, stack=(sector, 1, 0, 2))
            want = g.out_point(loop_in, out_pos)
            assert _log(m, log) == [1, 1, 0, 3, sector + want - out_pos, 1, 0, 2], (name, pos)
            b = g.out_loop(loop_in, out_pos)
            assert sym(m, "blk_arms") == arms + 1
            assert (sym(m, "blk_in"), sym(m, "blk_out0")) == (b[0], b[0] + g.len0(b)), (name, pos)


def test_live_loops_on_the_grid(tmp_path):
    """Live QEMU cdj350 + baken stick: beat_loop and manual loop_in/loop_out snap to grid."""
    import json
    import os
    import socket
    import subprocess
    import time

    qemu = emu.qemu_eb() or ""
    flash_src = EMU / "extract" / "cdj350" / "flash_cdj350.bin"
    baken = EMU / "tools" / "baken" / "baken"
    if not (os.path.isfile(qemu) and flash_src.is_file() and baken.is_file()):
        pytest.skip("cdj350 qemu, flash_cdj350.bin, or baken not available (live tests need CDJ_EMULATOR)")

    patched_flash = tmp_path / "flash_cdj350_quant.bin"
    quant_mods = MODS
    subprocess.run(
        [sys.executable, str(ROOT / "mods" / "patch_main.py"),
         "--flash", "--model", "cdj350",
         str(flash_src), str(patched_flash), *quant_mods],
        cwd=str(ROOT), check=True,
    )

    spec_path = tmp_path / "spec.json"
    spec_path.write_text(json.dumps({
        "device_name": "QL350",
        "playlist": "QL",
        "tracks": [{"title": "GRID128", "bpm": 128, "first_downbeat": 0.35, "bars": 32}],
    }))
    usb_img = tmp_path / "usb.img"
    builder = (
        "import sys, wave, numpy as np\n"
        "sys.path.insert(0, sys.argv[1])\n"
        "import make_test_stick as stick\n"
        "def render(track, path):\n"
        "    rate = 44100\n"
        "    t = np.arange(round(stick.track_length(track) * rate)) / rate\n"
        "    phase = t % (60 / track['bpm'])\n"
        "    sig = 0.5 * np.sin(2 * np.pi * 55 * phase) * np.exp(-25 * phase)\n"
        "    s = np.rint(sig * 32767).astype('<i2')\n"
        "    with wave.open(path, 'wb') as w:\n"
        "        w.setparams((2, 2, rate, 0, 'NONE', 'not compressed'))\n"
        "        w.writeframes(np.repeat(s, 2).tobytes())\n"
        "    return True\n"
        "stick.have_ffmpeg = lambda: True\n"
        "stick.render_audio = render\n"
        "stick.file_name = lambda n, title: f'{title}.wav'\n"
        "raise SystemExit(stick.main(['--spec', sys.argv[2], '--out', sys.argv[3],\n"
        "    '--image', sys.argv[4], '--size-mb', '32', '--baken', sys.argv[5]]))\n"
    )
    subprocess.run(
        [sys.executable, "-c", builder, str(EMU / "scripts" / "media"),
         str(spec_path), str(tmp_path / "stick"), str(usb_img), str(baken)],
        check=True, timeout=180,
    )

    env = os.environ.copy()
    env["CDJ850_PANEL_SCRIPT"] = (
        "9000:usb:1500,13000:rot+2,15000:push:200,17000:push:200,"
        "21000:beat_loop:200,25000:reloop:200,"
        "27000:loop_in:200,29000:loop_out:200"
    )
    qs, qc = socket.socketpair()
    proc = subprocess.Popen(
        [qemu, "-M", "cdj350", "-display", "none", "-monitor", "none", "-serial", "none",
         "-icount", "shift=2,align=off,sleep=off",
         "-drive", f"if=pflash,format=raw,file={patched_flash},snapshot=on",
         "-drive", f"if=none,id=usbstk,format=raw,file={usb_img},snapshot=on",
         "-device", "usb-storage,drive=usbstk,port=1",
         "-chardev", f"socket,id=qmp,fd={qc.fileno()}",
         "-mon", "chardev=qmp,mode=control"],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        pass_fds=(qc.fileno(),), env=env,
    )
    qc.close()
    qs.settimeout(60)
    qmp = qs.makefile("rwb", buffering=0)

    def q(cmd, **args):
        qmp.write(json.dumps({"execute": cmd, "arguments": args}).encode() + b"\n")
        while True:
            r = json.loads(qmp.readline())
            if "error" in r:
                raise RuntimeError((cmd, r))
            if "return" in r:
                return r["return"]

    def x(addr, unit):
        return int(q("human-monitor-command", **{"command-line": f"xp /1{unit}x {addr:#x}"}).split(":")[-1].strip(), 16)

    rb = lambda a: x(a, "b")
    rh = lambda a: x(a, "h")
    rw = lambda a: x(a, "w")

    def dump(addr, size):
        p = tmp_path / f"d_{addr:x}.bin"
        q("pmemsave", val=addr, size=size, filename=str(p))
        return p.read_bytes()

    def wait_until(pred, timeout=60.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            val = pred()
            if val:
                return val
            assert proc.poll() is None, f"qemu exited early: {proc.stderr.read().decode(errors='replace')}"
            time.sleep(0.15)
        src = rb(SOURCE)
        raise TimeoutError(
            f"condition timed out: win_ok={rw(GRID_CTX + 0x70):#x} "
            f"beats={rw(GRID_CTX + 0x74)} src={src} usb_mode={rb(USB_MODE)} "
            f"state={rb(PLAYER_STATE + src)} active={rb(LOOP_ACTIVE)} "
            f"bpm={rw(BASE_TENTHS)} play_frame={rw(PLAY_FRAME)} "
            f"loop_in={rw(LOOP_IN)} loop_out={rw(LOOP_OUT)} out_req={rw(OUT_REQ)}"
        )

    try:
        assert b"QMP" in qmp.readline()
        q("qmp_capabilities")

        # Wait for track load + beat grid window_ok
        wait_until(lambda: rw(GRID_CTX + 0x70) != 0 and rw(GRID_CTX + 0x74) > 10, timeout=90.0)
        n = rw(GRID_CTX + 0x74)
        raw = dump(GRID_CTX + 0x7C, 8 * min(n, 200))
        entries = [struct.unpack_from(">HHI", raw, 8 * i) for i in range(min(n, 200))]
        g = Grid(entries, total=n)

        p = _payload()
        sym = lambda name: rw(payloadbuild.lookup(p.symbols, name))

        # Wait for scripted play + beat_loop
        trace = []
        end = time.monotonic() + 60.0
        while time.monotonic() < end:
            src = rb(SOURCE)
            st = rb(PLAYER_STATE + src)
            act = rb(LOOP_ACTIVE)
            trace.append((
                st, act, rw(PLAY_FRAME), rw(LOOP_IN), rw(LOOP_OUT), rw(OUT_REQ),
                sym("quant_loops_auto_count"), sym("quant_loops_in_count"), sym("quant_loops_out_count"),
            ))
            if st == 4 and act == 1:
                break
            assert proc.poll() is None, f"qemu exited early: {proc.stderr.read().decode(errors='replace')}"
            time.sleep(0.1)
        else:
            raise TimeoutError(f"never entered state 4; trace[-10:]={trace[-10:]}")

        lin = rw(LOOP_IN)
        lout = rw(OUT_REQ) or rw(LOOP_OUT)
        diag = (
            f"lin={lin} lout={lout} loop_out={rw(LOOP_OUT)} out_req={rw(OUT_REQ)} play={rw(PLAY_FRAME)} "
            f"auto={sym('quant_loops_auto_count')} in_cnt={sym('quant_loops_in_count')} "
            f"out_cnt={sym('quant_loops_out_count')} refused={sym('quant_loops_refused')} "
            f"last_pos={sym('quant_loops_last_pos')} last_in={sym('quant_loops_last_in')} "
            f"last_out={sym('quant_loops_last_out')} trace_tail={trace[-8:]}"
        )
        # in records are the frames of the beats' blocks, out records the frames of the first
        # pass's last block (block loops)
        grid_frames = [g.pt_in(i, 0) for i in range(len(g.e))]
        snapped_beat = min(range(len(grid_frames)), key=lambda i: abs(grid_frames[i] - lin))
        assert lin == grid_frames[snapped_beat], (diag, grid_frames[snapped_beat])
        if sym("quant_loops_auto_count") > 0:
            want = g.out_frame(g.point_loop(snapped_beat, 0, 64))
            assert lout == want, (diag, want)
            # Wait for scripted reloop exit
            wait_until(lambda: rb(PLAYER_STATE + rb(SOURCE)) == 3, timeout=60.0)
            # Wait for scripted manual loop_in + loop_out
            wait_until(lambda: rb(PLAYER_STATE + rb(SOURCE)) == 4, timeout=60.0)
            man_in = rw(LOOP_IN)
            man_out = rw(LOOP_OUT)
            assert man_in in grid_frames, (man_in, grid_frames[:24])
            k = grid_frames.index(man_in)
            outs = [g.out_frame(g.point_loop(k, 0, 16 * n)) for n in range(1, 5)]
            assert man_out in outs, (man_in, man_out, outs)
        else:
            assert sym("quant_loops_in_count") >= 1 and sym("quant_loops_out_count") >= 1, diag
            k = grid_frames.index(lin)
            outs = [g.out_frame(g.point_loop(k, 0, 16 * n)) for n in range(1, 5)]
            assert lout in outs, (diag, outs)
    finally:
        try:
            q("quit")
        except Exception:
            pass
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        qmp.close()
        qs.close()


# ---- live helper (also used by test_cdj350_block_loops.py) ----

STICK_BUILDER = (
    "import sys, wave, numpy as np\n"
    "sys.path.insert(0, sys.argv[1])\n"
    "import make_test_stick as stick\n"
    "def render(track, path):\n"
    "    rate = 44100\n"
    "    t = np.arange(round(stick.track_length(track) * rate)) / rate\n"
    "    phase = t % (60 / track['bpm'])\n"
    "    sig = 0.5 * np.sin(2 * np.pi * 55 * phase) * np.exp(-25 * phase)\n"
    "    s = np.rint(sig * 32767).astype('<i2')\n"
    "    with wave.open(path, 'wb') as w:\n"
    "        w.setparams((2, 2, rate, 0, 'NONE', 'not compressed'))\n"
    "        w.writeframes(np.repeat(s, 2).tobytes())\n"
    "    return True\n"
    "stick.have_ffmpeg = lambda: True\n"
    "stick.render_audio = render\n"
    "stick.file_name = lambda n, title: f'{title}.wav'\n"
    "raise SystemExit(stick.main(['--spec', sys.argv[2], '--out', sys.argv[3],\n"
    "    '--image', sys.argv[4], '--size-mb', '32', '--baken', sys.argv[5]]))\n"
)


class LiveDeck:
    """The cdj350 machine on a flash image with a one-track 128 BPM grid stick, over QMP."""

    def __init__(self, tmp_path, flash, qemu, script):
        import json
        import socket
        spec = tmp_path / "spec.json"
        spec.write_text(json.dumps({
            "device_name": "QL350", "playlist": "QL",
            "tracks": [{"title": "GRID128", "bpm": 128, "first_downbeat": 0.35, "bars": 32}],
        }))
        usb = tmp_path / "usb.img"
        subprocess.run([sys.executable, "-c", STICK_BUILDER, str(EMU / "scripts" / "media"),
                        str(spec), str(tmp_path / "stick"), str(usb), str(BAKEN)], check=True, timeout=300)
        self.tmp = tmp_path
        env = os.environ.copy()
        env["CDJ850_PANEL_SCRIPT"] = script
        qs, qc = socket.socketpair()
        self.proc = subprocess.Popen(
            [qemu, "-M", "cdj350", "-display", "none", "-monitor", "none", "-serial", "none",
             "-icount", "shift=2,align=off,sleep=off",
             "-drive", f"if=pflash,format=raw,file={flash},snapshot=on",
             "-drive", f"if=none,id=usbstk,format=raw,file={usb},snapshot=on",
             "-device", "usb-storage,drive=usbstk,port=1",
             "-chardev", f"socket,id=qmp,fd={qc.fileno()}", "-mon", "chardev=qmp,mode=control"],
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, pass_fds=(qc.fileno(),), env=env)
        qc.close()
        self.qs = qs
        qs.settimeout(60)
        self.qmp = qs.makefile("rwb", buffering=0)
        assert b"QMP" in self.qmp.readline()
        self.q("qmp_capabilities")

    def q(self, cmd, **args):
        import json
        self.qmp.write(json.dumps({"execute": cmd, "arguments": args}).encode() + b"\n")
        while True:
            r = json.loads(self.qmp.readline())
            if "error" in r:
                raise RuntimeError((cmd, r))
            if "return" in r:
                return r["return"]

    def _x(self, addr, unit):
        out = self.q("human-monitor-command", **{"command-line": f"xp /1{unit}x {addr:#x}"})
        return int(out.split(":")[-1].strip(), 16)

    def b(self, addr):
        return self._x(addr, "b")

    def w(self, addr):
        return self._x(addr, "w")

    def mem(self, addr, size):
        path = self.tmp / "dump.bin"
        self.q("pmemsave", val=addr, size=size, filename=str(path))
        return path.read_bytes()

    def wait(self, pred, timeout):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if pred():
                return
            assert self.proc.poll() is None, self.proc.stderr.read().decode(errors="replace")
            time.sleep(0.2)
        raise TimeoutError("condition not reached in %.0f s" % timeout)

    def close(self):
        self.proc.kill()
        self.proc.wait()
        self.qmp.close()
        self.qs.close()


def live_deck(tmp_path, flash, qemu, script):
    return LiveDeck(tmp_path, flash, qemu, script)
