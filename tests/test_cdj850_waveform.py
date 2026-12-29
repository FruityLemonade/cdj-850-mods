# SPDX-License-Identifier: GPL-2.0-or-later
"""waveform on the CDJ-850 MAIN 1.13: zoomed scrolling half-waveform on INFO Page 1.

* static: hooks at display_stage_bpm tail (0x0C0642AA) and INFO rotary branch
  (0x0C0E782E), both outside the boot-critical closure, zero FPU instructions,
  small stack frames, composes cleanly with info_order;
* interpreter (tests/sh2a.py): logarithmic amplitude mapping, left-edge playhead
  and per-zoom contrast with PWAV fallback, rotary CCW zoom out (0 -> 1 -> 2,
  clamped) and CW zoom back in (2 -> 1 -> 0, consuming CW click until back
  at 0), cursor > 0 untouched, overview restore, dot-matrix text rows untouched;
* live (QEMU + baken stick): waveform + info_order together — INFO Page 1 keeps
  info_order's Title & BPM/Key/Stars rows while streaming a live scrolling
  waveform into 0x0C9D1199; CCW zooms close -> medium -> whole-track overview;
  CW zooms back in and then advances cleanly to info_order Page 2.
"""
import os
import socket
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
from emu import EMU  # noqa: E402
sys.path.insert(0, str(ROOT / "mods"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import patch_main  # noqa: E402
import payloadbuild  # noqa: E402
from sh2a import Memory, Sh2a  # noqa: E402

MAIN = EMU / "extract" / "cdj850" / "main_unpacked.bin"
FLASH = EMU / "extract" / "cdj850" / "flash_cdj850.bin"
BAKEN = EMU / "tools" / "baken" / "baken"
BASE = 0x0C000000
BPM_HOOK_SITE = 0x0C0642AA
ROTARY_HOOK_SITE = 0x0C0E782E
MODS = ["waveform", "waveform_rotary", "waveform_utility_scroll",
        "waveform_utility_select", "waveform_center_marker", "waveform_cue_column",
        "waveform_tx_waveform", "waveform_pcm_write", "waveform_tick"]

DISPLAY_MODE = 0x0C9D0AF8
ROWS = 0x0C9D0B18
WF_SEQ = 0x0C9D1184
WF_CHANGED = 0x0C9D1188
WF_SAMPLES = 0x0C9D1199
# Strip byte -> dots the real panel draws (mods/panel_probe/strip_levels.txt): only levels stock sends too.
WF_DOTS = {0: 0, 1: 1, 2: 2, 8: 3, 11: 4, 13: 5, 14: 6, 15: 7}
FULL = 15                     # the tallest bar: a beat or the playhead, or the peak with BEAT GRID on RED BAR
WAVE_GRID_RED = 0x40000
WF_PWAV = 0x0CE65862
WF_OVERVIEW = 0x0CE65B82
PLAY_FRAME = 0x0C7F647C
LOOP_IN_FRAME = 0x0C7F6498
LOOP_OUT_FRAME = 0x0C7F64B0
LOOP_OUT_REQUEST = 0x0C7F64DC
RING_READ = 0x0C7F645C
RING_WRITE = 0x0C7F645E
TRACK_LEN = 0x0C7F650C
PCM_RING = 0x0C1E8E5C
PCM_SECTOR_BYTES = 2352
INFO_TRACK = 0x0C9D1D96
INFO_CURSOR = 0x0CE6D1E4
SOURCE_INDEX = 0x0CE6D252
PLAYER_STATE_BASE = 0x0CE6D25D
LOOP_ACTIVE = 0x0CE6D0ED
TICK_MS = 0x0CE49F54
SETTINGS = 0x0C9DA23C
UTILITY_LEVEL = 0x0C1E108C
UTILITY_CURSOR = 0x0C1E108D
TX_BASE = 0x0C9D07D0
TX_LAST = 0x0C9D0AC0
GRID_CTX = 0x0C9D24FC

needs_toolchain = pytest.mark.skipif(not payloadbuild.have_toolchain(), reason="sh-elf toolchain not installed")
needs_main = pytest.mark.skipif(not MAIN.is_file(), reason="extract/cdj850/main_unpacked.bin is not present (needs CDJ_EMULATOR)")


# ---- static ----

@needs_main
@needs_toolchain
def test_static_hooks_outside_boot_critical_closure():
    import bootcrit
    import validate
    from players.cdj850 import GATED_BOOT_POOLS, MAIN_PROFILE
    stock = MAIN.read_bytes()
    report, spans = {}, {}
    combo = MODS + ["info_order", "info_order_rating"]
    out = patch_main.patch(stock, patch_main.with_loader(combo, "cdj850"), "cdj850", report, spans)
    assert all(report[name][0] == "applied" for name in MODS), report
    assert report["info_order"][0] == "applied", report

    closure = bootcrit.closure(stock, BASE, byteorder=">")
    assert not closure.hit(BPM_HOOK_SITE - BASE, BPM_HOOK_SITE - BASE + 14)
    assert not closure.hit(ROTARY_HOOK_SITE - BASE, ROTARY_HOOK_SITE - BASE + 12)

    for declared_spans in (spans, None):
        rep = validate.Report()
        validate.check_main_image(stock, out, MAIN_PROFILE, declared_spans, rep,
                                  gated_boot_pools=GATED_BOOT_POOLS)
        assert rep.exit_code == 0, rep.text()

    p = payloadbuild.build(combo, "cdj850")
    for pool, name in ((0x0C0E797C, "c850_ui_utility_scroll"),
                       (0x0C0E7F10, "c850_ui_utility_select"),
                       (0x0C064DD8, "waveform_tx_waveform"),
                       (0x0C064DDC, "c850_ui_tx_saved_cues"),
                       (0x0C063128, "waveform_cue_column")):
        assert struct.unpack_from(">I", out, pool - BASE)[0] == _sym(p, "__gate_" + name)
    wf_hook = payloadbuild.lookup(p.symbols, "waveform_hook")
    rot_hook = payloadbuild.lookup(p.symbols, "waveform_rotary_hook")
    lit_bpm = ((BPM_HOOK_SITE + 9) & ~3) - BASE
    tramp_bpm = struct.unpack(">I", out[lit_bpm:lit_bpm + 4])[0]
    assert wf_hook.to_bytes(4, "big") in out[tramp_bpm - BASE:tramp_bpm - BASE + 0x100]
    lit_rot = ((ROTARY_HOOK_SITE + 9) & ~3) - BASE
    tramp_rot = struct.unpack(">I", out[lit_rot:lit_rot + 4])[0]
    assert rot_hook.to_bytes(4, "big") in out[tramp_rot - BASE:tramp_rot - BASE + 0x80]


@needs_toolchain
def test_payload_has_no_fpu_code_and_small_frames():
    p = payloadbuild.build(MODS, "cdj850")
    text = p.blob[:p.symbols["__bss_start"] - 0x0DE00020]
    dis = subprocess.run([payloadbuild.tool_prefix() + "objdump", "-d", "-b", "binary", "-m", "sh2a", "-EB",
                          "--adjust-vma=0x0DE00020", "/dev/stdin"], input=text, capture_output=True).stdout
    assert b"fmov" not in dis and b"fsts" not in dis and b"flds" not in dis and b"fpscr" not in dis
    assert max(p.stack.values()) <= 128


# ---- interpreter ----

def _sym(p, name):
    a = payloadbuild.lookup(p.symbols, name)
    assert a is not None, name
    return a


def _mem(p, grid=False):
    """grid=False: BEAT GRID on RED BAR, so the music has all 7 dots."""
    mem = Memory()
    mem.add(0x0DE00020, p.blob)
    mem.add(0x0DDFF000, bytes(0x1000))
    mem.add(0x0C7F6450, bytes(0x100))
    mem.add(0x0C9D0AE0, bytes(0x800))
    mem.add(GRID_CTX, bytes(0x2000))
    mem.add(0x0CE65840, bytes(0x20))
    mem.add(0x0CE65860, bytes(0x400))
    mem.add(0x0CE6D0E0, bytes(0x20))
    mem.add(0x0CE6D1E0, bytes(0x90))
    mem.add(INFO_TRACK, bytes(2))
    mem.add(TICK_MS, bytes(4))
    mem.add(SETTINGS, bytes(0x58))
    # Invalid ring index forces clean ANLZ PWAV/overview fallback without calling MAIN
    mem.write(RING_READ, struct.pack(">H", 0xFFFF))
    mem.write(RING_WRITE, struct.pack(">H", 0xFFFF))
    mem.write(SOURCE_INDEX, b"\x02")
    mem.write(PLAYER_STATE_BASE + 2, b"\x03")  # playing
    if not grid:
        mem.put32(_sym(p, "ui_ram_flags"), WAVE_GRID_RED)
    return mem


def _call(p, mem, name, *args):
    cpu = Sh2a(mem)
    cpu.r[15] = 0x0DE00000
    for i, a in enumerate(args):
        cpu.r[4 + i] = a & 0xFFFFFFFF
    cpu.run(_sym(p, name), Sh2a.RET)
    return cpu.r[0]


@needs_toolchain
def test_interpreter_zoom_levels_and_rotary_scroll():
    p = payloadbuild.build(MODS, "cdj850")
    mem = _mem(p)
    sp = 0x0DDFF800
    mem.write(SETTINGS + 0x22, b"\x56")  # saved Left preference

    # 1. Amplitude-to-height table: 0 / floor -> 0 (0 dots), quiet -> 1 or 2 dots, loud -> 7 dots
    assert _call(p, mem, "waveform_amp_to_height", 0) == 0
    assert _call(p, mem, "waveform_amp_to_height", 0x0040) == 0
    assert _call(p, mem, "waveform_amp_to_height", 0x0200) == 1
    assert _call(p, mem, "waveform_amp_to_height", 0x0400) == 2
    assert _call(p, mem, "waveform_amp_to_height", 0x6000) == FULL

    # Each PWAV bin spans 12 frames. A loud bin just before the playhead must
    # stay offscreen. The six bins starting at the playhead span 1..7 dots.
    pwav = bytearray(800)
    pwav[2 * 199] = 31
    pwav[2 * 200:2 * 206:2] = bytes([8, 12, 16, 20, 25, 31])
    pwav[2 * 399] = 31
    mem.write(WF_PWAV, bytes(pwav))
    overview = bytes([((i % 15) + 1) for i in range(100)])
    mem.write(WF_OVERVIEW, overview)
    mem.put32(TRACK_LEN, 4800)
    mem.put32(PLAY_FRAME, 2400)
    mem.put32(DISPLAY_MODE, 10)
    mem.write(INFO_CURSOR, b"\x00")

    # Sentinel in row 0 text to verify waveform_hook never touches text rows
    sentinel = b"KEEP_INFO_ORDER"
    mem.write(ROWS, sentinel)

    # Zoom 1 (close, 3 frames/col): each bin takes 4 columns; out-of-range / silent columns are 0.
    _call(p, mem, "waveform_hook", 0, 0)
    samples_z0 = mem.read(WF_SAMPLES, 100)
    assert [WF_DOTS[b] for b in samples_z0] == [
        1, 1, 1, 1, 2, 2, 2, 2, 2, 2, 2, 2,
        2, 2, 2, 2, 3, 3, 3, 3, 7, 7, 7, 7,
    ] + [0] * 76
    assert mem.u32(WF_CHANGED) == 1
    assert mem.read(ROWS, len(sentinel)) == sentinel

    # First CCW at cursor 0 -> zoom 2 (mid, 6 frames/col): each bin takes 2 columns.
    mem.write(sp + 0x1C, b"\x00")
    _call(p, mem, "waveform_rotary_hook", 0, sp)
    assert mem.u32(_sym(p, "waveform_zoom")) == 2
    mem.put32(WF_CHANGED, 0)
    _call(p, mem, "waveform_hook", 0, 0)
    samples_z1 = mem.read(WF_SAMPLES, 100)
    assert [WF_DOTS[b] for b in samples_z1] == [
        1, 1, 2, 2, 2, 2, 2, 2, 3, 3, 7, 7,
    ] + [0] * 88
    assert mem.u32(WF_CHANGED) == 1

    # Second CCW at cursor 0 -> zoom 3 (medium, 12 frames/col): each bin takes 1 column.
    mem.write(sp + 0x1C, b"\x00")
    _call(p, mem, "waveform_rotary_hook", 0, sp)
    assert mem.u32(_sym(p, "waveform_zoom")) == 3
    mem.put32(WF_CHANGED, 0)
    _call(p, mem, "waveform_hook", 0, 0)
    samples_z2 = mem.read(WF_SAMPLES, 100)
    assert [WF_DOTS[b] for b in samples_z2] == [1, 2, 2, 2, 3, 7] + [0] * 94
    assert mem.u32(WF_CHANGED) == 1

    # Closer (2 frames/col): each bin takes 6 columns.
    mem.put32(_sym(p, "waveform_zoom"), 0)
    _call(p, mem, "waveform_hook", 0, 0)
    assert [WF_DOTS[b] for b in mem.read(WF_SAMPLES, 100)] == [1] * 6 + [2] * 18 + [3] * 6 + [7] * 6 + [0] * 64
    mem.put32(_sym(p, "waveform_zoom"), 3)

    # At the final frame, column 0 still shows audio and future columns are 0 (0 dots).
    mem.put32(PLAY_FRAME, 4799)
    _call(p, mem, "waveform_hook", 0, 0)
    assert mem.read(WF_SAMPLES, 100) == bytes([FULL] + [0] * 99)

    # Third CCW at cursor 0 -> zoom 4 (whole-track overview restored from 0x0CE65B82)
    mem.write(sp + 0x1C, b"\x00")
    _call(p, mem, "waveform_rotary_hook", 0, sp)
    assert mem.u32(_sym(p, "waveform_zoom")) == 4
    mem.put32(WF_CHANGED, 0)
    _call(p, mem, "waveform_hook", 0, 0)
    assert mem.read(WF_SAMPLES, 100) == overview
    assert mem.u32(WF_CHANGED) == 1

    # Fourth CCW clamps at zoom 4
    mem.write(sp + 0x1C, b"\x00")
    _call(p, mem, "waveform_rotary_hook", 0, sp)
    assert mem.u32(_sym(p, "waveform_zoom")) == 4

    # CW at cursor 0 zooms back in 4 -> 3 -> 2 -> 1 -> 0, consuming CW click (dir_p -> 0)
    for want_z in (3, 2, 1, 0):
        mem.write(sp + 0x1C, b"\x01")
        _call(p, mem, "waveform_rotary_hook", 0, sp)
        assert mem.u32(_sym(p, "waveform_zoom")) == want_z
        assert mem.read(sp + 0x1C, 1)[0] == 0

    # CW at cursor 0 while zoom == 0 -> leaves dir_p == 1 so stock advances cursor
    mem.write(sp + 0x1C, b"\x01")
    _call(p, mem, "waveform_rotary_hook", 0, sp)
    assert mem.u32(_sym(p, "waveform_zoom")) == 0
    assert mem.read(sp + 0x1C, 1)[0] == 1

    # At cursor >= 1, rotary hook does nothing
    mem.write(INFO_CURSOR, b"\x01")
    mem.write(sp + 0x1C, b"\x00")
    _call(p, mem, "waveform_rotary_hook", 0, sp)
    assert mem.u32(_sym(p, "waveform_zoom")) == 0


@needs_toolchain
def test_interpreter_medium_waveform_preserves_detail_during_pcm_refill():
    p = payloadbuild.build(MODS, "cdj850")
    mem = _mem(p)
    mem.write(SETTINGS + 0x22, b"\x56")

    # Ring slot N holds frame N, and every populated slot belongs to track 7.
    mem.add(0x0C00851E, bytes.fromhex("6043 000b 0009"))  # mov r4,r0; rts; nop
    mem.add(0x0C00586C, bytes.fromhex("e007 000b 0009"))  # mov #7,r0; rts; nop
    loud = struct.pack(">h", 0x6000) * (PCM_SECTOR_BYTES // 2)
    quiet = struct.pack(">h", 0x1000) * (PCM_SECTOR_BYTES // 2)
    mem.add(PCM_RING, loud + quiet * 12)
    mem.write(RING_READ, struct.pack(">H", 0))
    mem.write(RING_WRITE, struct.pack(">H", 13))
    mem.write(INFO_TRACK, struct.pack(">h", 7))
    mem.write(WF_PWAV, bytes([31, 0]) * 400)
    mem.put32(TRACK_LEN, 4800)
    mem.put32(DISPLAY_MODE, 10)
    mem.put32(_sym(p, "waveform_zoom"), 3)

    _call(p, mem, "waveform_hook", 0, 0)
    detailed = mem.read(WF_SAMPLES, 100)
    # A transient in column 0 and loud PWAV in the partially filled column 1
    # cannot max out those columns. Column 2 has only PWAV available.
    assert 1 <= WF_DOTS[detailed[0]] < 7, detailed[:3]
    assert 1 <= WF_DOTS[detailed[1]] < 6, detailed[:3]
    assert detailed[2] == FULL, detailed[:3]

    mem.write(RING_WRITE, struct.pack(">H", 0))
    mem.put32(TICK_MS, 100)
    mem.put32(PLAY_FRAME, 3)
    mem.write(WF_SAMPLES, bytes(100))  # stock stager overwrote the previous image
    _call(p, mem, "waveform_hook", 0, 0)
    assert mem.read(WF_SAMPLES, 100) == detailed

    # A sustained gap must still fall back to the available waveform.
    mem.put32(TICK_MS, 250)
    _call(p, mem, "waveform_hook", 0, 0)
    assert mem.read(WF_SAMPLES, 100) == bytes([FULL]) * 100

    # A seek to a different part of the same track should update immediately.
    mem.write(RING_WRITE, struct.pack(">H", 13))
    mem.put32(PLAY_FRAME, 0)
    _call(p, mem, "waveform_hook", 0, 0)
    assert mem.read(WF_SAMPLES, 100) == detailed
    mem.put32(PLAY_FRAME, 1200)
    _call(p, mem, "waveform_hook", 0, 0)
    assert mem.read(WF_SAMPLES, 100) == bytes([FULL]) * 100


# ---- rekordbox's detailed waveform (wave_ext.c) ----

EXT_RECORD, EXT_FILE, EXT_HANDLE = 0x0C9D44D4, 0x0B000000, 0x0CD00000
EXT_DATA, EXT_DATA_BYTES = 0x0DDF2000, 0xE000


def _tag(name, head, body):
    return struct.pack(">4sII", name, 12 + len(head), 12 + len(head) + len(body)) + head + body


def _ext_file(entries):
    """ANLZ0000.EXT as rekordbox lays it out: PMAI, the path, then PWV3 and more tags."""
    tags = (_tag(b"PPTH", b"\0\0\0\x04", b"\0/\0\0") +
            _tag(b"PWV3", struct.pack(">III", 1, len(entries), 0x00960000), bytes(entries)) +
            _tag(b"PCOB", bytes(12), b""))
    return struct.pack(">4sII", b"PMAI", 28, 28 + len(tags)) + bytes(16) + tags


def _routine(mem, addr, src):
    """A stand-in at addr; its literal pool must sit on a multiple of 4."""
    pad = addr & 2
    mem.add(addr - pad, _asm(addr - pad, (" nop\n" if pad else "") + src))


class ExtDeck:
    """The payload with a stick whose one open file is `data` (None: no such file)."""

    def __init__(self, data, track_len=100000):
        self.p = payloadbuild.build(MODS, "cdj850")
        self.steps = 0
        self.mem = m = _mem(self.p)
        m.add(0x0DDF1000, bytes(0xF000 - 0x1000))
        m.add(EXT_RECORD, bytes(0x864))
        m.add(0x0CE6D140, bytes(0x10))
        m.add(EXT_HANDLE, bytes(0x1400))
        m.add(0x0C7F6680, bytes(0x10))
        m.add(EXT_FILE, (data or b"") + bytes(4))
        m.add(0x0CD02000, bytes(0x40))
        self.calls = 0x0CD02000                       # position, opens, closes, path pointer
        m.write(EXT_RECORD, struct.pack(">I", 3) + bytes(12) + struct.pack(">IHH", 77, 7, 1))
        m.write(EXT_RECORD + 0x3C8, "C:/PIONEER/USBANLZ/P001/00000001/ANLZ0000.DAT\0".encode("utf-16-be"))
        m.write(0x0CE6D147, b"\x01")                  # stick mounted
        m.write(0x0CE6D25A, b"\x01")                  # USB mode
        m.write(0x0C7F6484, struct.pack(">h", 7))
        m.write(INFO_TRACK, struct.pack(">h", 7))
        m.put32(TRACK_LEN, track_len)
        m.put32(DISPLAY_MODE, 10)
        self.buffered(1000)
        _routine(m, 0x0C0EB388, (" rts\n nop\n"))
        _routine(m, 0x0C073F7C, (" mov.l 1f,r0\n rts\n nop\n .align 2\n1: .long 0x%x\n" % EXT_RECORD))
        _routine(m, 0x0C088F74, ("""
            mov.l 1f,r1
            mov.l r6,@(12,r1)
            mov.l @(4,r1),r0
            add #1,r0
            mov.l r0,@(4,r1)
            mov.l 2f,r0
            rts
            nop
            .align 2
        1:  .long 0x%x
        2:  .long 0x%x
        """ % (self.calls, EXT_HANDLE if data is not None else 0)))
        _routine(m, 0x0C089016, (" mov.l 1f,r1\n mov.l r5,@r1\n rts\n mov #0,r0\n .align 2\n1: .long 0x%x\n" % self.calls))
        _routine(m, 0x0C088FCE, ("""
            mov.l 1f,r1
            mov.l @r1,r0
            add #1,r0
            mov.l r0,@r1
            rts
            mov #0,r0
            .align 2
        1:  .long 0x%x
        """ % (self.calls + 8)))
        _routine(m, 0x0C0890E6, ("""
            mov.l 1f,r1          ! r4 buffer, r5 size: clipped to the end of the file
            mov.l @r1,r2
            mov.l 3f,r3
            sub r2,r3
            cmp/gt r3,r5
            bf 5f
            mov r3,r5
        5:  mov r5,r0
            mov r2,r3
            add r5,r3
            mov.l r3,@r1
            mov.l 2f,r3
            add r3,r2
            tst r5,r5
            bt 6f
        4:  mov.b @r2+,r3
            mov.b r3,@r4
            add #1,r4
            dt r5
            bf 4b
        6:  rts
            nop
            .align 2
        1:  .long 0x%x
        2:  .long 0x%x
        3:  .long %d
        """ % (self.calls, EXT_FILE, len(data or b""))))
        m.put32(EXT_HANDLE + 0x1244, 1)

    def buffered(self, sectors):
        self.mem.write(0x0C7F6686, struct.pack(">H", sectors))

    def tick(self, n=1):
        for _ in range(n):
            self.mem.put32(TICK_MS, self.mem.u32(TICK_MS) + 10)
            self.steps = max(self.steps, _call_long(self.p, self.mem, "c850_ui_tick"))

    def ready(self, track=7):
        return _call(self.p, self.mem, "waveform_ext_ready", track)

    def draw(self, frame):
        self.mem.put32(PLAY_FRAME, frame)
        _call(self.p, self.mem, "waveform_hook", 0, 0)
        return [WF_DOTS[b] for b in self.mem.read(WF_SAMPLES, 100)]

    def count(self, name):
        return self.mem.u32(_sym(self.p, name))


@needs_toolchain
def test_ext_waveform_is_read_in_small_steps_and_drawn():
    """Two entries a frame. The loud body (height 20) leaves room for the peaks (31); the quiet
    part rekordbox rounds to 0 keeps a dot, digital silence (0xE0) none."""
    entries = ([20] * 10 + [31] * 2) * 100 + [0x40] * 600 + [0xE0] * 600 + [2] * 60
    d = ExtDeck(_ext_file(entries))
    d.mem.write(SETTINGS + 0x22, b"\x56")              # LEFT playhead (column 0)
    d.buffered(74)
    d.tick(3)
    assert d.mem.u32(d.calls + 4) == 0                # not while the audio buffer is short
    d.buffered(1000)
    d.tick(1)
    assert d.mem.u32(d.calls + 4) == 1 and not d.ready()
    path = d.mem.read(d.mem.u32(d.calls + 12), 90).decode("utf-16-be").split("\0")[0]
    assert path == "/PIONEER/USBANLZ/P001/00000001/ANLZ0000.EXT"
    d.tick(4)
    assert d.ready() == 1 and d.ready(8) == 0
    assert (d.mem.u32(d.calls + 4), d.mem.u32(d.calls + 8)) == (1, 1)   # opened and closed once
    body = d.draw(0)
    assert max(body) == 7 and min(body) == 5, body
    assert d.draw(660)[:80] == [1] * 80               # quiet, not silent
    assert d.draw(960)[:80] == [0] * 80
    assert d.draw(1201)[:9] == [2] * 9 or min(d.draw(1201)[:9]) >= 2
    assert d.draw(1201)[12:] == [0] * 88              # past the end
    assert d.count("waveform_pcm_hits") == 0 and d.count("waveform_ext_renders") >= 4
    d.mem.put32(_sym(d.p, "ui_ram_flags"), 0)         # BEAT GRID in the waveform: up to 6 dots
    body = d.draw(0)
    assert body[0] == 7                               # the playhead
    body = body[1:]
    assert max(body) == 6 and min(body) == 4, body
    d.mem.put32(_sym(d.p, "ui_ram_flags"), WAVE_GRID_RED)
    d.tick(50)
    assert d.mem.u32(d.calls + 4) == 1                # not read again


@needs_toolchain
def test_ext_waveform_of_a_long_track_shares_bytes():
    entries = bytes([3] * 100000 + [31] * 2 + [3] * 129998)            # 25.6 minutes: four frames a byte
    d = ExtDeck(_ext_file(entries), track_len=115000)
    d.tick(70)
    assert d.ready()
    assert d.steps < 1000000                          # the longest pass, fitting the heights: about 5 ms
    frame = _call(d.p, d.mem, "waveform_ext_frame", 50000)
    assert frame & 31 == 31 and _call(d.p, d.mem, "waveform_ext_frame", 49990) & 31 == 3
    assert _call(d.p, d.mem, "waveform_ext_frame", 114999) & 31 == 3
    assert _call(d.p, d.mem, "waveform_ext_frame", 115000) == 0


@needs_toolchain
@pytest.mark.parametrize("data", [None, b"", b"junk" * 40, _ext_file([5] * 9000)[:3000],
                                  _ext_file([5] * 40).replace(b"PWV3", b"PWV9"),
                                  struct.pack(">4sII", b"PMAI", 28, 28) + bytes(100)])
def test_ext_waveform_missing_or_broken_keeps_the_audio(data):
    d = ExtDeck(data)
    d.tick(20)
    assert not d.ready() and d.count("waveform_ext_misses") == 1
    assert d.mem.u32(d.calls + 4) == 1                # tried once
    assert d.mem.u32(d.calls + 8) == (data is not None)
    d.draw(0)
    assert d.count("waveform_ext_renders") == 0


@needs_toolchain
def test_ext_waveform_follows_the_loaded_track_and_the_stick():
    d = ExtDeck(_ext_file([9] * 6000))
    d.tick(10)
    assert d.ready()
    d.mem.write(PLAYER_STATE_BASE + 2, b"\x02")        # another track loads
    d.tick(1)
    assert not d.ready()
    d.mem.write(PLAYER_STATE_BASE + 2, b"\x03")
    d.mem.put32(EXT_RECORD + 0x10, 78)
    d.tick(3)
    d.mem.write(0x0CE6D147, b"\x00")                  # stick pulled while the file is open
    d.mem.put32(EXT_HANDLE + 0x1244, 0)
    d.tick(1)
    assert not d.ready() and d.mem.u32(d.calls + 8) == 1   # a handle usbTask closed is left alone
    d.mem.write(0x0CE6D147, b"\x01")
    d.mem.put32(EXT_HANDLE + 0x1244, 1)
    d.tick(12)
    assert d.ready() and d.count("waveform_ext_loads") == 2


def _red_cols(packet):
    return [c for c in range(100) if packet[2 + c // 8] & (0x80 >> (c % 8))]


@needs_toolchain
def test_interpreter_playhead_setting_and_red_marker():
    p = payloadbuild.build(MODS, "cdj850")
    mem = _mem(p)
    mem.add(0x0C1E1078, bytes(0x20))
    mem.add(TX_BASE, bytes(TX_LAST - TX_BASE + 4))
    # Stock stubs for settings save, display refresh and construction of the cue packet.
    mem.add(0x0C08E9B0, bytes.fromhex("e000 000b 0009"))
    mem.add(0x0C06F71C, bytes.fromhex("000b 0009"))
    mem.add(0x0C0664A8, bytes.fromhex("d102 e001 2102 000b 0009 0009 0c9d0ac0"))

    # Default is LEFT 1/3 (column 33).
    mem.put32(TRACK_LEN, 1200)
    mem.put32(PLAY_FRAME, 312)
    mem.put32(DISPLAY_MODE, 10)
    mem.write(WF_PWAV + 104 * 2, b"\x1f")
    _call(p, mem, "waveform_hook", 0, 0)
    assert mem.read(WF_SAMPLES, 100) == bytes([0] * 33 + [FULL] + [0] * 66)

    base_packet = bytearray(16)
    base_packet[:3] = bytes([0x60, 1, 0x80])  # a genuine saved cue at column 0
    mem.write(TX_BASE + 16, base_packet)
    _call(p, mem, "c850_ui_tx_saved_cues")
    # Zoomed view clears stock memory cues and shows only the playhead marker.
    assert _red_cols(mem.read(TX_BASE + 16, 16)) == [33]

    # Active loop in close zoom (step = 3, base = 312 - 33*3 = 213):
    # frames [303..330) -> columns (303-213)//3 = 30 .. (329-213)//3 = 38,
    # with playhead column 33 dark/inverted inside the lit loop span.
    mem.write(LOOP_ACTIVE, b"\x01")
    mem.put32(LOOP_IN_FRAME, 303)
    mem.put32(LOOP_OUT_FRAME, 330)
    mem.put32(TX_LAST, 0)
    mem.write(TX_BASE + 16, base_packet)
    _call(p, mem, "waveform_center_marker")
    assert _red_cols(mem.read(TX_BASE + 16, 16)) == [c for c in range(30, 39) if c != 33]

    # Resized loop via LOOP_OUT_REQUEST updates the red loop span immediately:
    # frames [303..345) -> columns 30..43, playhead column 33 dark/inverted.
    mem.put32(LOOP_OUT_REQUEST, 345)
    mem.put32(TX_LAST, 0)
    mem.write(TX_BASE + 16, base_packet)
    _call(p, mem, "waveform_center_marker")
    assert _red_cols(mem.read(TX_BASE + 16, 16)) == [c for c in range(30, 44) if c != 33]

    # Mid and medium zoom also clear stock memory cues and invert playhead in loop.
    for z, want_cols in ((2, [c for c in range(31, 39) if c != 33]), (3, [32, 34, 35])):
        mem.put32(_sym(p, "waveform_zoom"), z)
        mem.put32(TX_LAST, 0)
        mem.write(TX_BASE + 16, base_packet)
        _call(p, mem, "waveform_center_marker")
        assert _red_cols(mem.read(TX_BASE + 16, 16)) == want_cols

    # Zoomed out to overview: 0x60 behaves like stock (saved memory cue preserved).
    mem.put32(_sym(p, "waveform_zoom"), 4)
    mem.put32(TX_LAST, 0)
    mem.write(TX_BASE + 16, base_packet)
    _call(p, mem, "waveform_center_marker")
    assert _red_cols(mem.read(TX_BASE + 16, 16)) == [0]

    mem.put32(_sym(p, "waveform_zoom"), 1)
    mem.write(LOOP_ACTIVE, b"\x00")

    # Cycle UTILITY: item 7 is WAVEFORM, item 8 is WAVE PLAYHEAD (LEFT 1/3 -> CENTER -> LEFT -> LEFT 1/3).
    mem.put32(DISPLAY_MODE, 12)
    mem.write(UTILITY_LEVEL, b"\x02")
    mem.write(UTILITY_CURSOR, b"\x06")  # VERSION No.
    _call(p, mem, "c850_ui_utility_scroll", 1, 2)
    assert mem.read(UTILITY_CURSOR, 1) == b"\x08"
    _call(p, mem, "waveform_hook", 0, 0)
    assert mem.read(ROWS + 0x105 + 5, 13) == b"WAVE PLAYHEAD"
    assert mem.read(ROWS + 0x20A + 4, 9) == b"\x08LEFT 1/3"

    # Press 1 -> CENTER (+0x21 = 0x51, +0x22 = 0)
    _call(p, mem, "c850_ui_utility_select", 3, 8)
    assert mem.read(SETTINGS + 0x21, 2) == b"\x51\x00"
    _call(p, mem, "waveform_hook", 0, 0)
    assert mem.read(ROWS + 0x20A + 4, 7) == b"\x06CENTER"

    mem.put32(DISPLAY_MODE, 10)
    _call(p, mem, "waveform_hook", 0, 0)
    assert mem.read(WF_SAMPLES, 100) == bytes([0] * 50 + [FULL] + [0] * 49)
    mem.put32(TX_LAST, 0)
    mem.write(TX_BASE + 16, base_packet)
    _call(p, mem, "waveform_center_marker")
    assert _red_cols(mem.read(TX_BASE + 16, 16)) == [50]

    # Press 2 -> LEFT (+0x21 = 0, +0x22 = 0x56)
    mem.put32(DISPLAY_MODE, 12)
    _call(p, mem, "c850_ui_utility_select", 3, 8)
    assert mem.read(SETTINGS + 0x21, 2) == b"\x00\x56"
    _call(p, mem, "waveform_hook", 0, 0)
    assert mem.read(ROWS + 0x20A + 4, 5) == b"\x04LEFT"
    _call(p, mem, "c850_ui_utility_scroll", 0, 2)
    assert mem.read(UTILITY_CURSOR, 1) == b"\x06"

    mem.put32(DISPLAY_MODE, 10)
    _call(p, mem, "waveform_hook", 0, 0)
    assert mem.read(WF_SAMPLES, 100) == bytes([FULL] + [0] * 99)
    mem.put32(TX_LAST, 0)
    mem.write(TX_BASE + 16, base_packet)
    _call(p, mem, "waveform_center_marker")
    assert _red_cols(mem.read(TX_BASE + 16, 16)) == [0]

    # Active loop in LEFT mode: playhead column 0 is dark/inverted inside the red loop bar.
    mem.write(LOOP_ACTIVE, b"\x01")
    mem.put32(LOOP_IN_FRAME, 303)
    mem.put32(LOOP_OUT_FRAME, 330)
    mem.put32(LOOP_OUT_REQUEST, 0)
    mem.put32(TX_LAST, 0)
    mem.write(TX_BASE + 16, base_packet)
    _call(p, mem, "waveform_center_marker")
    assert _red_cols(mem.read(TX_BASE + 16, 16)) == [1, 2, 3, 4, 5]
    mem.write(LOOP_ACTIVE, b"\x00")

    # Press 3 -> back to LEFT 1/3 (+0x21 = 0, +0x22 = 0)
    mem.put32(DISPLAY_MODE, 12)
    _call(p, mem, "c850_ui_utility_select", 3, 8)
    assert mem.read(SETTINGS + 0x21, 2) == b"\x00\x00"


@needs_toolchain
def test_interpreter_cue_markers_hotcues_loop_in_and_bottom_cue_bar():
    p = payloadbuild.build(MODS, "cdj850")
    mem = _mem(p)
    mem.add(0x0C1E1078, bytes(0x20))
    mem.add(TX_BASE, bytes(TX_LAST - TX_BASE + 4))
    mem.add(0x0CE649D0, bytes(0x400))                      # ANLZ_CTX + MEMCUE_LIST
    mem.add(0x0CE65C0C, bytes(0x30))                       # JUMP_TARGET
    mem.add(0x0CE6D140, bytes(0x20))                       # cue alt sel + CUE_FRAME
    mem.write(0x0CE6D25A, b"\x01")                         # USB mode
    mem.add(0x0C0664A8, bytes.fromhex("d102 e001 2102 000b 0009 0009 0c9d0ac0"))
    mem.add(0x0C0642CC, bytes.fromhex("d102 e02a 2100 000b 0009 0009 0c9d0aef"))  # sets 0x0C9D0AEF = 42

    mem.put32(TRACK_LEN, 1200)
    mem.put32(PLAY_FRAME, 312)                             # LEFT 1/3 (col 33), step 3 -> base 213
    mem.put32(DISPLAY_MODE, 10)
    _call(p, mem, "waveform_hook", 0, 0)

    # 1. Active cue off-screen -> bottom strip cleared to 0; on-screen -> zoomed column
    mem.write(0x0CE6D0EC, b"\x01")                         # CUE_OR_LOOP_EXISTS = 1
    mem.put32(LOOP_IN_FRAME, 50)                           # off-screen (< 213)
    _call(p, mem, "waveform_cue_column")
    assert mem.read(0x0C9D0AEF, 1)[0] == 0
    mem.put32(LOOP_IN_FRAME, 303)                          # col (303-213)//3 + 1 = 31
    _call(p, mem, "waveform_cue_column")
    assert mem.read(0x0C9D0AEF, 1)[0] == 31

    # 2. Overview zoom leaves stock 0x0C9D0AEF (42) untouched
    mem.put32(_sym(p, "waveform_zoom"), 4)
    _call(p, mem, "waveform_cue_column")
    assert mem.read(0x0C9D0AEF, 1)[0] == 42
    mem.put32(_sym(p, "waveform_zoom"), 1)

    # 3. Pending Loop-In marker (frame 360 -> 1-based col 50) displays on the
    #    bottom white bar; top red strip only shows playhead (ignoring memory
    #    cues, hot cues, and pending loop-in).
    mem.write(0x0CE65850, struct.pack(">H", 1))            # MEMCUE_COUNT = 1
    mem.put32(0x0CE649D4, 0x1000)                          # point cue
    mem.put32(0x0CE649D4 + 12, 243)                        # col 10
    ctx = 0x0D000000
    c = bytearray(0x1500)
    struct.pack_into(">I", c, 0, 0xBFA14C7E)
    struct.pack_into(">I", c, 0x1414, 0x9768A153)
    struct.pack_into(">H", c, 0xF90 + 0x0E, 1)
    c[0xF90 + 0x1C] = 2                                    # loop hot cue A
    struct.pack_into(">HII", c, 0xF90 + 0x1E, 150, 255 * 2, 270 * 2)
    mem.add(ctx, c)
    mem.put32(0x0CE649D0, ctx)
    mem.write(0x0CE6D0EE, b"\x00")
    mem.write(0x0CE6D0F0, b"\x01")
    mem.put32(LOOP_IN_FRAME, 360)                          # col 49 (1-based 50)

    _call(p, mem, "waveform_cue_column")
    assert mem.read(0x0C9D0AEF, 1)[0] == 50

    base_packet = bytearray(16)
    base_packet[:2] = bytes([0x60, 1])
    mem.put32(TX_LAST, 0)
    mem.write(TX_BASE + 16, base_packet)
    _call(p, mem, "waveform_center_marker")
    assert _red_cols(mem.read(TX_BASE + 16, 16)) == [33]


@needs_toolchain
def test_interpreter_beat_markers_on_red_strip():
    p = payloadbuild.build(MODS, "cdj850")
    mem = _mem(p)
    mem.add(0x0C1E1078, bytes(0x20))
    mem.add(TX_BASE, bytes(TX_LAST - TX_BASE + 4))
    mem.add(0x0CE649D0, bytes(0x400))
    mem.write(0x0CE6D25A, b"\x01")  # USB mode
    mem.add(0x0C0664A8, bytes.fromhex("d102 e001 2102 000b 0009 0009 0c9d0ac0"))

    # 125 BPM (480 ms = 36 frames per beat). 16 beats starting at 0 ms.
    mem.put32(GRID_CTX + 0x70, 1)
    mem.put32(GRID_CTX + 0x74, 16)
    for i in range(16):
        mem.write(GRID_CTX + 0x7C + i * 8, struct.pack(">HHI", (i % 4) + 1, 12500, i * 480))

    mem.put32(TRACK_LEN, 1200)
    mem.put32(PLAY_FRAME, 300)  # LEFT 1/3 (col 33)
    mem.put32(DISPLAY_MODE, 10)
    _call(p, mem, "waveform_hook", 0, 0)

    base_packet = bytearray(16)
    base_packet[:2] = bytes([0x60, 1])

    # Zoom 1 (close, step=3, base = 300 - 99 = 201, window 201..501):
    # beats at 216(col 5), 252(17), 288(29), 324(41), 360(53), 396(65), 432(77), 468(89)
    # plus always-lit playhead at col 33.
    mem.put32(TX_LAST, 0)
    mem.write(TX_BASE + 16, base_packet)
    _call(p, mem, "waveform_center_marker")
    assert _red_cols(mem.read(TX_BASE + 16, 16)) == [5, 17, 29, 33, 41, 53, 65, 77, 89]

    # When playhead lands directly on a beat (frame 288), playhead col 33 stays lit!
    mem.put32(PLAY_FRAME, 288)
    _call(p, mem, "waveform_hook", 0, 0)
    mem.put32(TX_LAST, 0)
    mem.write(TX_BASE + 16, base_packet)
    _call(p, mem, "waveform_center_marker")
    assert _red_cols(mem.read(TX_BASE + 16, 16)) == [9, 21, 33, 45, 57, 69, 81, 93]

    # Active loop [288..372) -> cols 33..60: playhead (col 33) and beats at 324 (col 45)
    # and 360 (col 57) are all dark/inverted inside the loop bar. Saved memory cues stay
    # off the red bar.
    mem.write(LOOP_ACTIVE, b"\x01")
    mem.put32(LOOP_IN_FRAME, 288)
    mem.put32(LOOP_OUT_FRAME, 372)
    mem.write(0x0CE65850, struct.pack(">H", 1))
    mem.put32(0x0CE649D4, 0x1000)
    mem.put32(0x0CE649D4 + 12, 342)
    mem.put32(TX_LAST, 0)
    mem.write(TX_BASE + 16, base_packet)
    _call(p, mem, "waveform_center_marker")
    want_loop = [c for c in range(33, 61) if c not in (33, 45, 57)]
    assert _red_cols(mem.read(TX_BASE + 16, 16)) == [9, 21] + want_loop + [69, 81, 93]
    mem.write(LOOP_ACTIVE, b"\x00")
    mem.write(0x0CE65850, struct.pack(">H", 0))

    # Zoom 2 (mid, step=6, base = 288 - 198 = 90, window 90..690):
    # beats at 108(3), 144(9), 180(15), 216(21), 252(27), 288(33), 324(39), 360(45),
    # 396(51), 432(57), 468(63), 504(69), 540(75)
    mem.put32(_sym(p, "waveform_zoom"), 2)
    _call(p, mem, "waveform_hook", 0, 0)
    mem.put32(TX_LAST, 0)
    mem.write(TX_BASE + 16, base_packet)
    _call(p, mem, "waveform_center_marker")
    assert _red_cols(mem.read(TX_BASE + 16, 16)) == list(range(3, 76, 6))

    # Zoom 3 (medium, step=12): no beat markers, only playhead 33.
    mem.put32(_sym(p, "waveform_zoom"), 3)
    _call(p, mem, "waveform_hook", 0, 0)
    mem.put32(TX_LAST, 0)
    mem.write(TX_BASE + 16, base_packet)
    _call(p, mem, "waveform_center_marker")
    assert _red_cols(mem.read(TX_BASE + 16, 16)) == [33]


def _beat_mem(p, period_ms=480, count=16, valid=1):
    mem = _mem(p, grid=True)
    mem.write(0x0CE6D25A, b"\x01")  # USB mode
    mem.put32(GRID_CTX + 0x70, valid)
    mem.put32(GRID_CTX + 0x74, count)
    for i in range(count):
        mem.write(GRID_CTX + 0x7C + i * 8, struct.pack(">HHI", (i % 4) + 1, 12500, i * period_ms))
    mem.put32(TRACK_LEN, 1200)
    mem.put32(PLAY_FRAME, 300)  # LEFT 1/3 (col 33)
    mem.put32(DISPLAY_MODE, 10)
    mem.write(WF_PWAV, bytes([31, 0]) * 400)
    return mem


@needs_toolchain
def test_interpreter_beat_grid_in_the_waveform():
    p = payloadbuild.build(MODS, "cdj850")
    mem = _beat_mem(p)
    mem.add(0x0C1E1078, bytes(0x20))
    mem.add(TX_BASE, bytes(TX_LAST - TX_BASE + 4))
    mem.add(0x0CE649D0, bytes(0x400))
    mem.add(0x0C0664A8, bytes.fromhex("d102 e001 2102 000b 0009 0009 0c9d0ac0"))

    def strip(zoom, frame=300):
        mem.put32(_sym(p, "waveform_zoom"), zoom)
        mem.put32(PLAY_FRAME, frame)
        _call(p, mem, "waveform_hook", 0, 0)
        return list(mem.read(WF_SAMPLES, 100))

    def red():
        mem.put32(TX_LAST, 0)
        mem.write(TX_BASE + 16, bytes([0x60, 1]) + bytes(14))
        _call(p, mem, "waveform_center_marker")
        return _red_cols(mem.read(TX_BASE + 16, 16))

    def marks(s):
        return [i for i, b in enumerate(s) if b == FULL]

    # Close, window 201..501: beats 6..13 (frames 216, 252, ..), downbeats alike.
    # Column 33 is the playhead. The loudest music has 6 dots; the red bar has the playhead only.
    s = strip(1)
    assert marks(s) == [5, 17, 29, 33, 41, 53, 65, 77, 89]
    assert {WF_DOTS[b] for b in s} == {6, 7}
    assert red() == [33]

    # Closer, 2 frames a column, window 234..434: beats 7..12.
    assert marks(strip(0)) == [9, 27, 33, 45, 63, 81, 99]
    assert red() == [33]

    # Mid, window 102..702: beats 3..14.
    s = strip(2)
    assert marks(s) == [1, 7, 13, 19, 25, 31, 33, 37, 43, 49, 55, 61, 67, 73]
    assert red() == [33]

    # Medium (beats 3 columns apart), window -96..1104: downbeats only.
    assert marks(strip(3)) == [8, 20, 32, 33, 44]

    # The playhead stays on a beat it stands on (frame 288).
    assert marks(strip(1, 288)) == [9, 21, 33, 45, 57, 69, 81, 93]

    # No grid: the playhead only.
    mem.put32(GRID_CTX + 0x70, 0)
    s = strip(1)
    assert marks(s) == [33] and {WF_DOTS[b] for b in s} == {6, 7}
    mem.put32(GRID_CTX + 0x70, 1)

    # The switch, on a paused frame: 7-dot music, beats on the red bar, and back.
    before = strip(1)
    mem.put32(_sym(p, "ui_ram_flags"), WAVE_GRID_RED)
    assert strip(1) == [FULL] * 100
    assert red() == [5, 17, 29, 33, 41, 53, 65, 77, 89]
    mem.put32(_sym(p, "ui_ram_flags"), 0)
    assert strip(1) == before and red() == [33]

    # The overview stays stock's.
    mem.write(WF_OVERVIEW, bytes([5]) * 100)
    assert strip(4) == [5] * 100


@needs_toolchain
def test_interpreter_downbeat_wins_its_column():
    """Medium zoom draws downbeats only, also where a beat shares the column."""
    p = payloadbuild.build(MODS, "cdj850")
    mem = _beat_mem(p, period_ms=40, count=100)      # 3 frames a beat: a bar per column at medium zoom
    mem.put32(_sym(p, "waveform_zoom"), 3)
    mem.put32(PLAY_FRAME, 396)                       # window from frame 0
    _call(p, mem, "waveform_hook", 0, 0)
    assert list(mem.read(WF_SAMPLES, 50)) == [FULL] * 25 + [14] * 8 + [FULL] + [14] * 16


@needs_toolchain
def test_interpreter_quiet_master_adaptation_and_zero_tx():
    p = payloadbuild.build(MODS, "cdj850")
    mem = _mem(p)
    mem.add(TX_BASE, bytes(TX_LAST - TX_BASE + 4))
    mem.write(SETTINGS + 0x22, b"\x56")  # LEFT playhead (col 0)
    mem.add(0x0C00851E, bytes.fromhex("6043 000b 0009"))  # mov r4,r0; rts; nop
    mem.add(0x0C00586C, bytes.fromhex("e007 000b 0009"))  # mov #7,r0; rts; nop
    mem.add(0x0C0662AE, bytes.fromhex("e02a 000b 0009"))  # stock panel_tx_waveform stub returning 42

    # Build PCM ring with:
    # - slots 0..2 (col 0): silence (0)
    # - slots 3..5 (col 1): quiet sustain (0x0280)
    # - slots 6..8 (col 2): quiet transient hit (0x0A00 peak on sustain)
    # - slots 9..11 (col 3): loud peak (0x6000)
    silent = bytes(PCM_SECTOR_BYTES)
    q_sustain = struct.pack(">h", 0x0280) * (PCM_SECTOR_BYTES // 2)
    q_hit = struct.pack(">h", 0x0A00) * (PCM_SECTOR_BYTES // 2)
    loud = struct.pack(">h", 0x6000) * (PCM_SECTOR_BYTES // 2)
    mem.add(PCM_RING, silent * 3 + q_sustain * 3 + q_hit * 3 + loud * 3 + bytes(12 * PCM_SECTOR_BYTES))
    mem.write(RING_READ, struct.pack(">H", 0))
    mem.write(RING_WRITE, struct.pack(">H", 12))
    mem.write(INFO_TRACK, struct.pack(">h", 7))
    mem.put32(TRACK_LEN, 4800)
    mem.put32(DISPLAY_MODE, 10)

    _call(p, mem, "waveform_hook", 0, 0)
    wf = mem.read(WF_SAMPLES, 100)
    # Silence = 0 dots; quiet sustain = 1 dot; quiet hit = 2 dots; loud = 7 dots
    assert wf[0] == 0, wf[:5]
    assert WF_DOTS[wf[1]] == 1, wf[:5]
    assert WF_DOTS[wf[2]] == 2, wf[:5]
    assert wf[3] == FULL, wf[:5]

    # waveform_tx_waveform sends 0 bytes mid-strip without truncating later columns!
    mem.put32(0x0C9D0AF8, 10)
    mem.put32(0x0C9D0B04, 0x200)
    mem.put32(TX_LAST, 0)
    mem.put32(WF_CHANGED, 1)
    _call(p, mem, "waveform_tx_waveform")
    assert mem.u32(TX_LAST) == 8
    f70 = mem.read(TX_BASE + 16, 16)
    assert f70[2] == 0                                # BEAT GRID on RED BAR: no dot under the strip
    assert f70[0] == 0x70 and f70[3] == 0 and f70[4] == wf[1] and f70[5] == wf[2] and f70[6] == wf[3]

    # Beat grid in the waveform: the panel's one dot under the strip is at the playhead (1-based column).
    mem.put32(_sym(p, "ui_ram_flags"), 0)
    for setting, col in ((b"\x56", 1), (b"\x00", 34)):
        mem.write(SETTINGS + 0x22, setting)
        mem.put32(TX_LAST, 0)
        _call(p, mem, "waveform_tx_waveform")
        assert mem.read(TX_BASE + 16, 3)[2] == col
    mem.write(SETTINGS + 0x22, b"\x56")
    mem.put32(_sym(p, "ui_ram_flags"), WAVE_GRID_RED)

    # Overview mode delegates to stock panel_tx_waveform (stub returns 42).
    mem.put32(_sym(p, "waveform_zoom"), 4)
    assert _call(p, mem, "waveform_tx_waveform") == 42

    # Quiet master adaptation: track 8 peaks at 0x1000 (-18 dBFS), with PWAV = 31 confirming peak.
    mem.put32(_sym(p, "waveform_zoom"), 1)
    mem.write(0x0C00586C, bytes.fromhex("e008 000b 0009"))  # mov #8,r0; rts; nop
    mem.write(INFO_TRACK, struct.pack(">h", 8))
    q_master_peak = struct.pack(">h", 0x1000) * (PCM_SECTOR_BYTES // 2)
    mem.write(PCM_RING, q_master_peak * 24)
    mem.write(RING_WRITE, struct.pack(">H", 24))
    mem.write(WF_PWAV, bytes([31, 0]) * 400)
    _call(p, mem, "waveform_hook", 0, 0)
    wf_qm = mem.read(WF_SAMPLES, 100)
    assert WF_DOTS[wf_qm[0]] >= 6, wf_qm[:8]  # adapted up instead of sitting flat!


PCM_WRITE_POOL = 0x0C0C056C
STOCK_PCM_WRITE = 0x0C0EFB9A
STOCK_WRITE_STUB = """
        mov.l   1f,r1
        mov.w   @r1,r2
        mov.l   3f,r3
        mulu.w  r3,r2
        sts     macl,r2
        mov.l   2f,r6
        add     r2,r6
4:      mov.l   @r4+,r0
        mov.l   r0,@r6
        add     #4,r6
        dt      r5
        bf      4b
        rts
        nop
        .align 2
1:      .long   0x0CE6DB94
2:      .long   0x0C1E8E5C
3:      .long   2352
"""


def _asm(addr, src):
    """Assemble SH-2A source at addr (a stand-in for a MAIN routine)."""
    pre = payloadbuild.tool_prefix()
    with tempfile.TemporaryDirectory() as tmp:
        s, o, e, b = (os.path.join(tmp, n) for n in ("s.s", "s.o", "s.elf", "s.bin"))
        Path(s).write_text(src)
        subprocess.run([pre + "as", "-isa=sh2a", "-big", "-o", o, s], check=True)
        subprocess.run([pre + "ld", "-EB", "-Ttext=%#x" % addr, "-o", e, o], check=True, capture_output=True)
        subprocess.run([pre + "objcopy", "-O", "binary", "-j", ".text", e, b], check=True)
        return Path(b).read_bytes()


@needs_main
@needs_toolchain
def test_interpreter_refilled_ring_slot_is_rescanned_not_stale():
    """A slot cached as silent, then refilled by the decoder's pcm_ring_write with loud audio of the
    same track/frame key, must show the loud level (the cache used to keep the old one)."""
    out = patch_main.patch(MAIN.read_bytes(), patch_main.with_loader(MODS, "cdj850"), "cdj850")
    p = payloadbuild.build(MODS, "cdj850")
    writer = struct.unpack_from(">I", out, PCM_WRITE_POOL - BASE)[0]   # what the decoder's call reaches
    mem = _mem(p)
    mem.add(0x0C1E1090, bytes(0x40))                                  # service-mode gate bytes (0 = mods on)
    mem.add(0x0CE6DB90, bytes(8))                                     # pcm_ring_write's slot / position
    mem.add(0x0DDF0000, bytes(0x1000))
    mem.add(STOCK_PCM_WRITE - 2, _asm(STOCK_PCM_WRITE - 2, "nop\n" + STOCK_WRITE_STUB))  # 2 mod 4
    mem.add(0x0C00586C, bytes.fromhex("e009 000b 0009"))              # sector_to_track: track 9
    mem.add(0x0C00851E, bytes.fromhex("6043 000b 0009"))              # mov r4,r0; rts; nop
    mem.add(0x0C0662AE, bytes.fromhex("e02a 000b 0009"))
    mem.write(SETTINGS + 0x22, b"\x56")                                # LEFT playhead (col 0)
    mem.add(PCM_RING, bytes(24 * PCM_SECTOR_BYTES))
    mem.write(RING_READ, struct.pack(">H", 0))
    mem.write(RING_WRITE, struct.pack(">H", 24))
    mem.write(INFO_TRACK, struct.pack(">h", 9))
    mem.put32(TRACK_LEN, 4800)
    mem.put32(DISPLAY_MODE, 10)
    mem.write(0x0DDF0000, struct.pack(">h", 0x6000) * (PCM_SECTOR_BYTES // 2))

    _call(p, mem, "waveform_hook", 0, 0)
    assert mem.read(WF_SAMPLES, 4)[0] == 0                            # slot 0 scanned: silent, cached

    # the decoder refills slot 0 through the pool word, as FUN_0C0C02D4 calls it
    cpu = Sh2a(mem)
    cpu.r[15] = 0x0DE00000
    cpu.r[4], cpu.r[5] = 0x0DDF0000, PCM_SECTOR_BYTES // 4
    cpu.run(writer, Sh2a.RET)
    assert mem.read(PCM_RING + 4, 2) == struct.pack(">h", 0x6000)
    _call(p, mem, "waveform_hook", 0, 0)
    assert WF_DOTS[mem.read(WF_SAMPLES, 1)[0]] >= 7, mem.read(WF_SAMPLES, 4)  # loud again, not the cached silence

    # back to silence behind the cache's back: a write that wraps (slots 2399, 2400, 0) reaches slot 0
    mem.write(PCM_RING, bytes(PCM_SECTOR_BYTES))
    _call(p, mem, "waveform_ring_changed", 2399, 3)
    _call(p, mem, "waveform_hook", 0, 0)
    assert mem.read(WF_SAMPLES, 4)[0] == 0

    # a track change drops the whole table (wf_adapt_reset)
    mem.write(PCM_RING, mem.read(0x0DDF0000, PCM_SECTOR_BYTES))
    mem.write(0x0C00586C, bytes.fromhex("e00a 000b 0009"))
    mem.write(INFO_TRACK, struct.pack(">h", 10))
    _call(p, mem, "waveform_hook", 0, 0)
    assert WF_DOTS[mem.read(WF_SAMPLES, 1)[0]] >= 7

# ---- interpreter: the render reuse and the slot fast path change no pixel ----

RING_SLOTS = 2400                                      # the waveform's table; stock has 2401
TRK_TABLE, FRM_TABLE, CALLS = 0x0D100000, 0x0D110000, 0x0D120000


def _ring_stubs(mem):
    """sector_to_track and ring_sector_to_frame as lookups in tables the test can change,
    each counting its calls (CALLS: track, CALLS + 4: frame)."""
    for addr, table, counter in ((0x0C00586C, TRK_TABLE, CALLS), (0x0C00851E, FRM_TABLE, CALLS + 4)):
        at = addr & ~3                                  # .text starts 4-aligned: pad with a nop
        mem.add(at, _asm(at, ("nop\n" if addr != at else "") + """
            mov.l   cnt,r1
            mov.l   @r1,r2
            add     #1,r2
            mov.l   r2,@r1
            mov.l   tab,r1
            shll2   r4
            add     r4,r1
            rts
            mov.l   @r1,r0
            .balign 4
        cnt: .long %#x
        tab: .long %#x
        """ % (counter, table)))
    mem.add(TRK_TABLE, bytes(4 * (RING_SLOTS + 1)))
    mem.add(FRM_TABLE, bytes(4 * (RING_SLOTS + 1)))
    mem.add(CALLS, bytes(8))


def _label(mem, slot, frame, track):
    mem.put32(FRM_TABLE + 4 * slot, frame & 0xFFFFFFFF)
    mem.put32(TRK_TABLE + 4 * slot, track)


def _fill(mem, slot, amp):
    """One ring sector of a square wave of amplitude amp (0 = silence)."""
    pcm = struct.pack(">hh", amp, -amp) * (PCM_SECTOR_BYTES // 4)
    mem.write(PCM_RING + slot * PCM_SECTOR_BYTES, pcm)


def _amp(frame):
    """Mostly silence, a few loud sectors and some quiet ones: few active hits per render, so
    the adaptation's thresholds are crossed while paused, not in the first render."""
    if frame % 37 == 0:
        return 0x3000
    if frame % 11 == 0:
        return 0x0300
    return 0


def _call_long(p, mem, name, *args):
    cpu = Sh2a(mem)
    cpu.r[15] = 0x0DE00000
    for i, a in enumerate(args):
        cpu.r[4 + i] = a & 0xFFFFFFFF
    cpu.run(_sym(p, name), Sh2a.RET, limit=20000000)
    return cpu.steps


def _waveform_scenario(no_memo, source=2):
    """Drive waveform_hook through playing, paused and changing states; return every tick's
    (samples, changed flag) and the payload's counters."""
    p = payloadbuild.build(MODS, "cdj850")
    mem = _mem(p)
    mem.add(0x0C1E1090, bytes(0x40))                   # service-mode gate bytes (0 = mods on)
    mem.add(PCM_RING, bytes((RING_SLOTS + 1) * PCM_SECTOR_BYTES))
    _ring_stubs(mem)
    mem.write(_sym(p, "waveform_no_memo"), bytes([no_memo]))
    mem.write(SOURCE_INDEX, bytes([source]))
    mem.write(PLAYER_STATE_BASE + source, b"\x03")       # playing
    mem.write(INFO_TRACK, struct.pack(">h", 7))
    mem.put32(TRACK_LEN, 20000)
    mem.put32(DISPLAY_MODE, 10)
    pwav = bytearray(800)
    for i in range(400):
        pwav[2 * i] = 27 if 40 <= i < 60 else (i * 7) % 24   # loud bins around the play frame
    mem.write(WF_PWAV, bytes(pwav))
    mem.write(WF_OVERVIEW, bytes((i * 5) % 16 for i in range(100)))

    # the ring: read slot 2390 holds frame 2400, the next 60 slots (wrapping past 2399) are
    # written; the slots behind hold the frames before
    r_idx, frame0 = 2390, 2400
    for k in range(-300, 60):
        s = (r_idx + k) % RING_SLOTS
        _label(mem, s, frame0 + k, 7)
        _fill(mem, s, _amp(frame0 + k))
    state = {"r": r_idx, "w": (r_idx + 60) % RING_SLOTS, "frame": frame0}
    ticks = []
    steps = [0]

    def tick(clobber=False):
        mem.write(RING_READ, struct.pack(">H", state["r"]))
        mem.write(RING_WRITE, struct.pack(">H", state["w"]))
        mem.put32(PLAY_FRAME, state["frame"])
        mem.put32(WF_CHANGED, 0)
        if clobber:
            mem.write(WF_SAMPLES, bytes(100))           # the stock stager's own image
        steps[0] += _call_long(p, mem, "waveform_hook", 0, 0)
        ticks.append((mem.read(WF_SAMPLES, 100), mem.u32(WF_CHANGED)))

    def write_slots(first, frames, amp_of, track=7):
        for i, f in enumerate(frames):
            s = (first + i) % RING_SLOTS
            _label(mem, s, f, track)
            _fill(mem, s, amp_of(f))
        _call(p, mem, "waveform_ring_changed", first, len(frames))

    for _ in range(4):                                  # playing: frame and read slot move on
        tick()
        state["frame"] += 1
        state["r"] = (state["r"] + 1) % RING_SLOTS
    for i in range(30):                                 # paused: the adaptation still moves
        tick(clobber=(i % 7 == 3))
    # refill while paused: 20 more slots ahead, loud
    write_slots(state["w"], [state["frame"] + 56 + i for i in range(20)], lambda f: 0x5000)
    state["w"] = (state["w"] + 20) % RING_SLOTS
    for _ in range(5):
        tick()
    # a slot in view rewritten in place with other audio of the same frame
    s = (state["r"] + 3) % RING_SLOTS
    write_slots(s, [state["frame"] + 3], lambda f: 0x6000)
    for _ in range(3):
        tick()
    # a slot relabelled without being rewritten (no ring_changed): never on USB, where labels are
    # written with the audio (FUN_0C0C0346 then pcm_ring_write), so only other sources see it
    if source != 2:
        _label(mem, (state["r"] + 5) % RING_SLOTS, 999999, 7)
        for _ in range(3):
            tick()
    # the analysis changes while paused (PWAV dropped: the no-PWAV adaptation takes over)
    mem.write(WF_PWAV, bytes(800))
    for _ in range(60):
        tick()
    mem.write(WF_OVERVIEW, bytes((i * 3) % 16 for i in range(100)))
    for _ in range(3):
        tick()
    # every other zoom, paused and playing
    for zoom in (2, 3, 0):
        mem.put32(_sym(p, "waveform_zoom"), zoom)
        for i in range(6):
            tick()
            if i >= 3:
                state["frame"] += 1
    # a distant seek: the ring restarts at slot 120 with the same alignment as before
    state["r"], state["frame"] = 120, 9000
    write_slots(120, [9000 + i for i in range(40)], lambda f: 0x2000 if f % 3 else 0)
    state["w"] = 160
    for _ in range(5):
        tick()
    # a track change
    mem.write(INFO_TRACK, struct.pack(">h", 8))
    write_slots(120, [9000 + i for i in range(40)], lambda f: 0x4000, track=8)
    for _ in range(5):
        tick()
    counters = {name: mem.u32(_sym(p, name)) for name in
                ("waveform_updates", "waveform_pcm_hits", "waveform_pwav_hits", "waveform_render_skips")}
    counters["sector_to_track"] = mem.u32(CALLS)
    counters["ring_sector_to_frame"] = mem.u32(CALLS + 4)
    counters["instructions"] = steps[0]
    return ticks, counters


@needs_toolchain
def test_interpreter_render_reuse_and_slot_fast_path_match_the_reference():
    """Every tick of the optimised display path (render reused while its inputs stand still,
    sector_to_track skipped for a slot whose cache key matches) shows exactly what the
    reference path (waveform_no_memo: every tick renders, every slot asks stock) shows."""
    ref, ref_n = _waveform_scenario(1)
    opt, opt_n = _waveform_scenario(0)
    assert len(ref) == len(opt)
    for i, (a, b) in enumerate(zip(ref, opt)):
        assert a == b, "tick %d: %s != %s" % (i, a, b)
    assert len({t[0] for t in ref}) > 8                 # the scenario does change the picture
    for name in ("waveform_updates", "waveform_pcm_hits", "waveform_pwav_hits"):
        assert opt_n[name] == ref_n[name], name
    assert ref_n["waveform_render_skips"] == 0
    assert opt_n["waveform_render_skips"] >= 90
    assert opt_n["sector_to_track"] * 10 < ref_n["sector_to_track"], (opt_n, ref_n)
    assert opt_n["ring_sector_to_frame"] * 10 < ref_n["ring_sector_to_frame"], (opt_n, ref_n)
    assert opt_n["instructions"] * 2 < ref_n["instructions"], (opt_n, ref_n)


@needs_toolchain
def test_interpreter_other_sources_keep_the_reference_path():
    """Off USB the ring is filled otherwise (CD), so neither shortcut is taken: a slot relabelled
    without a write drops out at once, as before."""
    ref, ref_n = _waveform_scenario(1, source=1)
    opt, opt_n = _waveform_scenario(0, source=1)
    assert ref == opt
    assert {k: v for k, v in opt_n.items() if k != "instructions"} == \
        {k: v for k, v in ref_n.items() if k != "instructions"}
    assert opt_n["waveform_render_skips"] == 0


# ---- live ----

def _udp(deck, msg):
    import cdj_panelsock
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.sendto(msg.encode(), (cdj_panelsock.HOST, cdj_panelsock.port_for(deck.keysock)))
    s.close()


@needs_toolchain
@pytest.mark.skipif(not FLASH.is_file(), reason="extract/cdj850/flash_cdj850.bin is not present (needs CDJ_EMULATOR)")
def test_live_waveform_zoom_and_info_order_coexistence(tmp_path):
    """Boot waveform + info_order on QEMU: INFO Page 1 keeps info_order rows
    intact while streaming a live scrolling waveform; CCW zooms out (close ->
    mid -> medium -> whole-track overview); CW zooms back in and then scrolls
    to info_order Page 2."""
    if os.name == "nt":
        pytest.skip("QMP socket descriptor inheritance requires POSIX")
    import importlib.util
    if not BAKEN.is_file() or importlib.util.find_spec("pyfatfs") is None or importlib.util.find_spec("numpy") is None:
        pytest.skip("tools/baken/baken, pyfatfs and numpy are needed (needs CDJ_EMULATOR)")
    sys.path.insert(0, str(EMU / "scripts" / "debug"))
    import cdj850_trace as tr

    stick = tmp_path / "waveform.img"
    tr.build_stick(stick, {
        "device_name": "WAVEFM",
        "playlist": "Wave",
        "tracks": [{"title": "GRID128", "bpm": 128, "first_downbeat": 0, "bars": 32}],
    })
    flash = tmp_path / "flash.bin"
    combo = MODS + ["info_order", "info_order_rating"]
    flash.write_bytes(patch_main.patch_flash(FLASH.read_bytes(), combo, "cdj850"))
    p = payloadbuild.build(combo, "cdj850")
    sym_zoom = _sym(p, "waveform_zoom")
    sym_updates = _sym(p, "waveform_updates")
    sym_pcm_hits = _sym(p, "waveform_pcm_hits")

    def snap(d):
        d.q("stop")
        wf = d.dump(WF_SAMPLES, 100)
        ov = d.dump(WF_OVERVIEW, 100)
        seq = d.rb(WF_SEQ)
        cur = d.rb(INFO_CURSOR)
        mode = d.rw(DISPLAY_MODE)
        zoom = d.rw(sym_zoom)
        updates = d.rw(sym_updates)
        pcm_hits = d.rw(sym_pcm_hits)
        rows = []
        for r in range(3):
            b = d.dump(ROWS + r * 0x105, 0x30)
            rows.append((b[1], b[5:5 + b[4]].decode("latin1")))
        d.q("cont")
        return mode, cur, zoom, seq, updates, pcm_hits, wf, ov, rows

    def wait_for_snap(d, ready):
        deadline = time.monotonic() + 30
        while True:
            state = snap(d)
            if ready(state):
                return state
            assert time.monotonic() < deadline, state
            time.sleep(0.2)

    with tr.Deck(stick, flash=flash) as d:
        d.wait_line("mode=0x0a", "[GRID128]", timeout=300)
        time.sleep(1.5)
        if d.rb(PLAYER_STATE_BASE + 2) != 3:
            d.key("play")
            time.sleep(1.5)

        mode, cur, zoom, seq1, upd1, pcm1, wf1, ov1, rows1 = snap(d)
        assert mode == 10 and cur == 0 and zoom == 1, (mode, cur, zoom)
        # info_order Page 1 row 1 (BPM/key/stars) is intact
        assert rows1[0][1] == "GRID128", rows1
        assert rows1[1][0] == 0x0D and "128.00" in rows1[1][1], rows1
        # Live scrolling waveform uses PCM ring and only bars the panel can draw
        assert all(b in WF_DOTS for b in wf1) and any(b > 0 for b in wf1), list(wf1)
        assert upd1 > 0 and pcm1 > 0, (upd1, pcm1)

        # Wait for playback to change the waveform and for SCIF1 to send it.
        wait_for_snap(d, lambda s: s[3] != seq1 and s[4] > upd1)
        d.q("stop")
        cue_packet = d.dump(TX_BASE + 16 * d.rw(TX_LAST), 16)
        d.q("cont")
        # Close zoom shows the beats and the playhead (col 33) as 7-dot bars, and only the playhead on the red strip.
        wf_c = snap(d)[6]
        assert wf_c.count(FULL) >= 6 and wf_c[33] == FULL, list(wf_c)
        assert cue_packet[0] == 0x60 and cue_packet[6] & 0x40, cue_packet.hex()
        assert _red_cols(cue_packet) == [33]
        d.q("stop")
        assert d.rb(0x0C9D0AEF) == 0                     # off-screen active cue cleared on bottom bar
        d.q("cont")

        # Start a 1-beat loop and verify the red strip lights a multi-column span
        # with playhead col 33 dark/inverted inside the loop span.
        d.key("beat_1")
        deadline = time.monotonic() + 15
        while True:
            d.q("stop")
            loop_active = d.rb(LOOP_ACTIVE)
            cue_packet = d.dump(TX_BASE + 16 * d.rw(TX_LAST), 16)
            d.q("cont")
            if loop_active == 1 and cue_packet[0] == 0x60:
                cols = _red_cols(cue_packet)
                if len(cols) >= 5 and 33 not in cols:
                    break
            assert time.monotonic() < deadline, (loop_active, cue_packet.hex())
            time.sleep(0.2)
        d.key("reloop")

        # 1 click CCW on Page 1 -> zoom 2 (mid, 8 s window, every beat still shown)
        _udp(d, "0x03:-1:0:rot")
        mode_mid, cur_mid, zoom_mid, _, _, _, wf_mid, _, _ = wait_for_snap(d, lambda s: s[2] == 2)
        assert mode_mid == 10 and cur_mid == 0 and zoom_mid == 2, (mode_mid, cur_mid, zoom_mid)
        assert all(b in WF_DOTS for b in wf_mid)
        time.sleep(0.2)
        d.q("stop")
        cue_mid = d.dump(TX_BASE + 16 * d.rw(TX_LAST), 16)
        d.q("cont")
        assert cue_mid[0] == 0x60 and _red_cols(cue_mid) == [33], _red_cols(cue_mid)
        assert snap(d)[6].count(FULL) >= 9

        # 2nd click CCW -> zoom 3 (medium, 16 s window, downbeats only)
        _udp(d, "0x03:-1:0:rot")
        mode_m, cur_m, zoom_m, _, _, _, wf_m, _, _ = wait_for_snap(d, lambda s: s[2] == 3)
        assert mode_m == 10 and cur_m == 0 and zoom_m == 3, (mode_m, cur_m, zoom_m)
        assert all(b in WF_DOTS for b in wf_m)
        time.sleep(0.2)
        d.q("stop")
        cue_m = d.dump(TX_BASE + 16 * d.rw(TX_LAST), 16)
        d.q("cont")
        assert cue_m[0] == 0x60 and _red_cols(cue_m) == [33], _red_cols(cue_m)
        wf_m = snap(d)[6]
        assert 2 <= wf_m.count(FULL) <= 11 and wf_m[33] == FULL, list(wf_m)

        # 3rd click CCW -> zoom 4 (whole-track overview matching 0x0CE65B82)
        _udp(d, "0x03:-1:0:rot")
        mode_o, cur_o, zoom_o, _, _, _, wf_o, ov_o, _ = wait_for_snap(
            d, lambda s: s[2] == 4 and s[6] == s[7]
        )
        assert mode_o == 10 and cur_o == 0 and zoom_o == 4, (mode_o, cur_o, zoom_o)
        assert wf_o == ov_o

        # 4 clicks CW -> zooms back in past close to closer without leaving cursor 0
        for want_z in (3, 2, 1, 0):
            _udp(d, "0x03:1:0:rot")
            _, cur_b, zoom_b, _, _, _, _, _, _ = wait_for_snap(d, lambda s: s[2] == want_z)
            assert cur_b == 0 and zoom_b == want_z, (cur_b, zoom_b, want_z)

        # 2 more clicks CW -> advances cleanly to info_order Page 2 (cursor 2, mode 11)
        for want_cursor in (1, 2):
            _udp(d, "0x03:1:0:rot")
            wait_for_snap(d, lambda s: s[1] == want_cursor)
        mode_p2, cur_p2, zoom_p2, _, _, _, _, _, rows_p2 = wait_for_snap(
            d, lambda s: s[0] == 11 and s[8][0][0] == 0x07
        )
        assert mode_p2 == 11 and cur_p2 == 2 and zoom_p2 == 0, (mode_p2, cur_p2, zoom_p2)
        assert rows_p2[0][0] == 0x07, rows_p2  # info_order Page 2 starts with Artist (0x07)

    utility_script = "3800:menu:1700,6500:rot+6,7500:rot+3,8500:enter:200,9500:enter:200"
    with tr.Deck(stick, flash=flash, script=utility_script, writable=True) as d:
        d.wait_line("[.UTILITY.]", "[A.CUE LEVEL]", timeout=60)
        d.wait_line("[VERSION No.]", timeout=60)
        d.wait_line("[WAVE PLAYHEAD]", "[LEFT 1/3]", timeout=60)
        d.wait_line("[WAVE PLAYHEAD]", "[CENTER]", timeout=60)
        d.wait_line("[WAVE PLAYHEAD]", "[LEFT]", timeout=60)
        d.wait_line("input release enter", timeout=60)
        assert d.rb(SETTINGS + 0x22) & 0x04

    with tr.Deck(stick, flash=flash, script="3800:menu:1700,6500:rot+9") as d:
        d.wait_line("[WAVE PLAYHEAD]", "[LEFT]", timeout=120)
