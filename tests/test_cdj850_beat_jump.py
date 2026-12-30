# SPDX-License-Identifier: GPL-2.0-or-later
"""beat_jump on the CDJ-850 MAIN 1.13: BEAT SELECT + TRACK SEARCH |<< / >>| jumps by beats.

* static: the two pool-word redirects (the shared key filter and state tick, outside the
  boot-critical closure), composition with the other mods, the payload size on the full set;
* the compiled target arithmetic (beat_jump_target) on the SH-2A interpreter (tests/sh2a.py)
  against a Python reference: the same fractional offset inside the target beat on constant and
  variable grids, and every refusal (before the grid, outside the window, not the deck's tempo
  grid, no window);
* live (QEMU + a baken stick: 128.00 BPM, first downbeat 0.35 s, and 40.00 BPM): BEAT SELECT +
  TRACK SEARCH >>| / |<< move the play position by 4 / 2 beats keeping the phase in the beat
  without changing the track, the stock SEARCH alone still scans, a paused deck refuses, a jump
  past the PCM ring restarts through hot_cues' CALL path (hot_cues built) or is refused (not built), and Loop Move: with a 4-beat
  loop playing the combo moves the whole loop (in and out by the same frames, the loop stays active
  and wraps inside the new in/out) forward and back to the original.
"""
import json
import os
import struct
import subprocess
import sys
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
MODS = ["beat_jump_keys", "beat_jump_tick", "beat_jump_flash"]
HOT_CUES = ["hot_cues", "hot_cues_tick", "hot_cues_select", "hot_cues_select2", "hot_cues_leds",
            "hot_cues_anlz", "hot_cues_prefill"]
# (pool word, stock value, the instruction that reads it, payload symbol)
POOLS = [(0x0C0ED038, 0x0C0DD492, 0x0C0ECEFC, "c850_ui_keys"),
         (0x0C0EC838, 0x0C0EB388, 0x0C0EC73E, "c850_ui_tick")]
GRID_CTX = 0x0C9D24FC
BASE_TENTHS = 0x0C9D23EC
USB_MODE = 0x0CE6D25A
SOURCE = 0x0CE6D252
PLAYER_STATE = 0x0CE6D25D        # + source
HOT_CUES_CEILING = 0x0DE801F0    # the hot-cue cache base of the 144-sector slots

needs_toolchain = pytest.mark.skipif(not payloadbuild.have_toolchain(), reason="sh-elf toolchain not installed")
needs_main = pytest.mark.skipif(not MAIN.is_file(), reason="extract/cdj850/main_unpacked.bin is not present (needs CDJ_EMULATOR)")

WHY_STATE, WHY_LOOP, WHY_GRID, WHY_RANGE, WHY_FAR = 1, 2, 3, 4, 5


# ---- Python reference of beat_jump_target ----

def blk(ms):
    return (ms * 21 + 20) // 40


def pos_ms(pos):
    return (pos * 40 + 10) // 21


def ref_target(e, pos, beats, base=None, w=0, total=None):
    """Target block for `beats` from block `pos`, or a WHY_* code (int < 10). In 1/40 blocks a
    millisecond is 21; at one tempo a beat is exact, across a tempo change the grid's times count."""
    n = max(0, min(1000, (len(e) + 500 * w if total is None else total) - 500 * w))
    base = (e[0][1] + 5) // 10 if base is None else base
    ms = pos_ms(pos)
    t = [x[2] for x in e[:n]]
    if n < 2 or ms < t[0]:
        return WHY_GRID
    i = n - 1 if ms >= t[-1] else max(k for k in range(n) if t[k] <= ms)
    if i + 1 >= n:
        return WHY_GRID
    if not any((e[j][1] + 5) // 10 == base for j in range(max(0, i - 8), min(n, i + 9))):
        return WHY_GRID
    if t[i + 1] <= t[i]:
        return WHY_GRID
    d = (t[i + 1] - t[i]) * 21
    f = (min(max(pos * 40 - t[i] * 21, 0), d) * 65535) // d
    j = i + beats
    if j < 0 or j + 1 >= n:
        return WHY_RANGE
    want = t[j] * 21 + ((f * (t[j + 1] - t[j]) * 21 + 0x8000) >> 16)
    if len({x[1] for x in e[min(i, j):max(i, j) + 1]}) == 1:
        exact = pos * 40 + (1 if beats > 0 else -1) * ((abs(beats) * 126000000 + e[i][1] // 2) // e[i][1])
        if abs(exact - want) <= 42:
            want = exact
    return (want + 20) // 40


def blk_round(t):
    """The loop move's new in frame from the target block: nearest frame."""
    return (t + 3) // 7


def phase(e, pos):
    """Fraction (0..1) of the beat the block `pos` is in, from the grid entries."""
    ms = pos_ms(pos)
    t = [x[2] for x in e]
    i = max(k for k in range(len(t) - 1) if t[k] <= ms)
    return (ms - t[i]) / (t[i + 1] - t[i])


def const_grid(bpm, first_ms, n):
    return [((i % 4) + 1, round(bpm * 100), round(first_ms + i * 60000 / bpm)) for i in range(n)]


def var_grid():
    """120.00 for 32 beats (500 ms), then 133.33 (450 ms)."""
    e = [((i % 4) + 1, 12000, 500 * i) for i in range(32)]
    e += [((i % 4) + 1, 13333, 16000 + 450 * (i - 32)) for i in range(32, 96)]
    return e


# ---- static ----

def test_registry_declares_the_mod():
    mods = patch_main.mods_for("cdj850")
    for n in MODS:
        assert n in mods
    assert patch_main.payload_folders(MODS, "cdj850") == ["beat_jump"]


def test_mod_conf_knobs_name_every_patch():
    # The launcher turns each CDJ_MAIN_<NAME> knob into the patch <name>
    # (launcher/deck.py _selected_mods) and the patcher applies MOD_ENV's
    # names, so the knobs must be exactly the patches: a missing
    # beat_jump_tick left the jump unrun unless another mod moved the tick.
    conf = (ROOT / "mods" / "beat_jump" / "mod.conf").read_text()
    env = next(l for l in conf.splitlines() if l.startswith("MOD_ENV="))[len("MOD_ENV="):]
    knobs = [k[len("CDJ_MAIN_"):].lower() for k in env.split("+")]
    assert sorted(knobs) == sorted(MODS)


@needs_main
@needs_toolchain
def test_static_pool_words_outside_the_boot_critical_closure():
    import bootcrit
    stock = MAIN.read_bytes()
    report = {}
    out = patch_main.patch(stock, MODS, "cdj850", report)
    assert {n: report[n][0] for n in MODS} == {n: "applied" for n in MODS}
    p = payloadbuild.build(["beat_jump"], "cdj850")
    closure = bootcrit.closure(stock, BASE, byteorder=">")
    for pool, old, reader, symbol in POOLS:
        o = pool - BASE
        assert struct.unpack_from(">I", stock, o)[0] == old, hex(pool)
        assert struct.unpack_from(">I", out, o)[0] == payloadbuild.lookup(p.symbols, payloadbuild.gate_name(symbol)), hex(pool)
        assert not closure.hit(o, o + 4), hex(pool)
        assert not closure.hit(reader - BASE, reader - BASE + 2), hex(reader)
        readers = [BASE + 2 * k for k in range(len(stock) // 2)
                   if struct.unpack_from(">H", stock, 2 * k)[0] & 0xF000 == 0xD000
                   and (((BASE + 2 * k) & ~3) + 4 + (struct.unpack_from(">H", stock, 2 * k)[0] & 0xFF) * 4) == pool]
        assert readers == [reader], hex(pool)
    # nothing but the two words, the hook slot and the cave changes in the code that reads them
    diff = [a for a in range(0x0C0EC000, 0x0C0ED400) if stock[a - BASE] != out[a - BASE]]
    assert all(any(pool <= a < pool + 4 for pool, *_ in POOLS) for a in diff), [hex(a) for a in diff]


@needs_main
@needs_toolchain
def test_composes_with_the_branch_mods():
    names = MODS + HOT_CUES + ["quant_loops", "quant_loops_auto_send", "quant_loops_auto_send2",
                               "quant_loops_auto_keep", "quant_loops_loop_in", "quant_loops_loop_out",
                               "quant_loops_loop_out2", "quant_loops_tick", "quant_loops_blocks",
                               "quant_loops_resize", "quant_loops_resize_req", "loop_resize",
                               "loop_resize_tick", "loop_resize_memory", "bpm_decimals", "bpm999"]
    report = {}
    patch_main.patch(MAIN.read_bytes(), names, "cdj850", report)
    assert all(report[n][0] == "applied" for n in names), {n: report[n] for n in names if report[n][0] != "applied"}


@needs_toolchain
def test_payload_has_no_fpu_code_small_frames_and_fits_the_full_set():
    p = payloadbuild.build(["beat_jump"], "cdj850")
    end = p.symbols["__bss_start"] - 0x0DE00020
    for name in ("beat_jump_target", "beat_jump_on", "beat_jump_size_sets", "beat_jump_size", "beat_jump_loop_moves",
                 "beat_jump_last_loop_in", "beat_jump_last_loop_out", "loop_roll_busy"):
        assert payloadbuild.lookup(p.symbols, name) is not None
    at = payloadbuild.lookup(p.symbols, "beat_jump_target") - 0x0DE00020
    assert at < end and not [w for w in struct.unpack(">24H", p.blob[at:at + 48]) if w >> 12 == 0xF]
    assert max(p.stack.values()) <= 64
    # the jump-size selector: its messages are static strings in the payload
    for msg in (b"JUMP SIZE 1\0", b"JUMP SIZE 2\0", b"JUMP SIZE 4\0", b"JUMP SIZE 8\0", b"JUMP SIZE 16\0",
                b"JUMP SIZE 32\0", b"BEAT JUMP +16\0", b"BEAT JUMP +32\0", b"BEAT JUMP -16\0",
                b"BEAT JUMP -32\0"):
        assert msg in p.blob, msg
    # Loop Move: the six sizes each way
    for sign in (b"+", b"-"):
        for n in (b"1", b"2", b"4", b"8", b"16", b"32"):
            assert b"LOOP MOVE " + sign + n + b"\0" in p.blob, (sign, n)
    assert b"BEAT JUMP: LOOP ON\0" in p.blob
    # the patcher's development build links and passes payloadbuild.check (build runs it) below the hot-cue cache
    sys.path.insert(0, str(ROOT))
    import patcher
    folders = sorted(set(patcher.BUILDS["development"]["mods"]) & set(payloadbuild.payload_mods("cdj850")))
    assert "beat_jump" in folders and "hot_cues" in folders
    full = payloadbuild.build(folders, "cdj850")
    assert full.symbols["__payload_end"] <= HOT_CUES_CEILING
    without = payloadbuild.build([f for f in folders if f != "beat_jump"], "cdj850")
    grown = len(full.blob) - len(without.blob)
    print("beat_jump grows the full payload by", grown, "bytes, ends at", hex(full.symbols["__payload_end"]))
    assert 0 < grown < 4608
    # hot_cues supplies the fallback restart when built; the weak stub stands in otherwise
    assert payloadbuild.lookup(full.symbols, "hot_cues_goto") != payloadbuild.lookup(p.symbols, "hot_cues_goto")
    # loop_roll supplies loop_roll_busy (the weak stub stands in without it)
    assert "loop_roll" in folders
    assert payloadbuild.lookup(full.symbols, "loop_roll_busy") != payloadbuild.lookup(p.symbols, "loop_roll_busy")


# ---- interpreter ----

SETTINGS = 0x0C9DA23C


def _mem(p, entries, w=0, total=None, base=None, usb=1, window_ok=1):
    mem = Memory()
    mem.add(0x0DE00020, p.blob)
    mem.add(0x0DDFF000, bytes(0x1000))                   # stack + the out word
    ctx = bytearray(0x7C + 8 * 1000)
    struct.pack_into(">I", ctx, 0x70, window_ok)
    struct.pack_into(">I", ctx, 0x74, len(entries) + 500 * w if total is None else total)
    struct.pack_into(">H", ctx, 0x78, w)
    for i, e in enumerate(entries[:1000]):
        struct.pack_into(">HHI", ctx, 0x7C + 8 * i, *e)
    mem.add(GRID_CTX, ctx)
    mem.add(BASE_TENTHS, struct.pack(">H", (entries[0][1] + 5) // 10 if base is None else base))
    mem.add(USB_MODE, bytes([usb]))
    mem.add(SOURCE, bytes([2]))
    mem.add(PLAYER_STATE, bytes([3] * 4))
    return mem


def _target(p, mem, pos, beats):
    cpu = Sh2a(mem)
    cpu.r[15] = 0x0DDFFF00
    cpu.r[4], cpu.r[5], cpu.r[6] = pos, beats & 0xFFFFFFFF, 0x0DDFF000
    cpu.run(payloadbuild.lookup(p.symbols, "beat_jump_target"), Sh2a.RET)
    r = cpu.r[0] - (1 << 32) if cpu.r[0] >> 31 else cpu.r[0]
    return r if r else mem.u32(0x0DDFF000)


GRIDS = {"128 @0.35": const_grid(128.0, 350, 120), "127.96 @0.35": const_grid(127.96, 350, 120),
         "120->133.33": var_grid()}


@needs_toolchain
@pytest.mark.parametrize("name", sorted(GRIDS))
def test_target_matches_the_reference_and_keeps_the_phase(name):
    p = payloadbuild.build(["beat_jump"], "cdj850")
    e = GRIDS[name]
    mem = _mem(p, e)
    checked = 0
    for pos in range(blk(e[0][2]) + 3, blk(e[-1][2]) - 50, 977):
        for beats in (1, 2, 4, 8, -1, -2, -4, -8):
            want = ref_target(e, pos, beats)
            got = _target(p, mem, pos, beats)
            assert got == want, (name, pos, beats, got, want)
            if want >= 10:
                # the same fractional offset inside the target beat (within two blocks)
                d = abs(phase(e, pos) - phase(e, want))
                d = min(d, 1 - d)
                beat_blocks = 450 * 21 / 40                 # the shortest beat of the grids
                assert d <= 2.5 / beat_blocks, (name, pos, beats, want, d)
                checked += 1
    assert checked > 50


@needs_toolchain
def test_target_on_a_constant_grid_is_n_beats_of_blocks():
    p = payloadbuild.build(["beat_jump"], "cdj850")
    e = const_grid(128.0, 350, 120)
    mem = _mem(p, e)
    pos = blk(e[10][2]) + 100
    for beats in (1, 2, 4, 8, -4):
        got = _target(p, mem, pos, beats)
        assert abs((got - pos) - beats * 60000 / 128 * 21 / 40) <= 2, (beats, got - pos)


@needs_toolchain
def test_refusals():
    p = payloadbuild.build(["beat_jump"], "cdj850")
    e = const_grid(128.0, 350, 120)
    mem = _mem(p, e)
    before_grid = blk(e[0][2]) - 10
    assert _target(p, mem, before_grid, 4) == WHY_GRID                  # before the first beat
    assert _target(p, mem, blk(e[3][2]) + 5, -4) == WHY_RANGE           # target before beat 0
    assert _target(p, mem, blk(e[3][2]) + 5, -3) > 10                   # beat 0 itself is fine
    assert _target(p, mem, blk(e[118][2]) + 5, 4) == WHY_RANGE          # past the window's last beat
    assert _target(p, mem, blk(e[119][2]) + 5, 1) == WHY_GRID           # in the last beat: no length
    # the deck's tempo is not the grid's (BPM word 130.0): not trusted
    assert _target(p, _mem(p, e, base=1300), blk(e[10][2]) + 5, 4) == WHY_GRID
    assert _target(p, _mem(p, e, usb=0), blk(e[10][2]) + 5, 4) == WHY_GRID
    assert _target(p, _mem(p, e, window_ok=0), blk(e[10][2]) + 5, 4) == WHY_GRID
    assert _target(p, _mem(p, e[:1]), 100, 4) == WHY_GRID               # one beat is no grid
    # a window of beats 500..: a position before its first beat lies in another window
    assert _target(p, _mem(p, e, w=1, total=700), blk(e[0][2]) - 3, 4) == WHY_GRID


# ---- live ----

_STICK_BUILDER = r'''
import json, sys, wave, pathlib
import numpy as np
root, out_dir, image, baken = sys.argv[1:5]
sys.path.insert(0, root)
import make_test_stick as stick
def render(track, path):
    rate = 44100
    t = np.arange(round(stick.track_length(track) * rate)) / rate
    phase = (t - track['first_downbeat']) % (60 / track['bpm'])
    sig = 0.65 * np.sin(2 * np.pi * 55 * phase) * np.exp(-25 * phase)
    s = np.rint(sig * 32767).astype('<i2')
    with wave.open(path, 'wb') as w:
        w.setparams((2, 2, rate, 0, 'NONE', 'not compressed'))
        w.writeframes(np.repeat(s, 2).tobytes())
    return True
stick.have_ffmpeg = lambda: True
stick.render_audio = render
stick.file_name = lambda n, title: f'{title}.wav'
pathlib.Path(out_dir).mkdir(parents=True, exist_ok=True)
# BJ128 runs 48 bars (90 s): the Loop Move step starts some 43 s in, so a 24-bar track (45 s) ended
# less than 4 beats after the loop's out and the forward move could run past the track end
tracks = [("BJ128", 128.00, 0.35, 48), ("BJ40", 40.0, 0.5, 14)]
spec = {"device_name": "BJUMP", "playlist": "Beat Jump", "tracks": [
    {"title": t, "bpm": b, "first_downbeat": fd, "bars": n} for t, b, fd, n in tracks]}
sp = pathlib.Path(out_dir) / 'spec.json'
sp.write_text(json.dumps(spec))
raise SystemExit(stick.main(['--spec', str(sp), '--out', out_dir + '/wav-stick',
                             '--image', image, '--size-mb', '40', '--baken', baken]))
'''

PLAY_FRAME, STATE_USB, RING_READ, RING_WRITE = 0x0C7F647C, 0x0CE6D25F, 0x0C7F645C, 0x0C7F645E
BEATS, RELOOP_BEATS = 0x0C1E1088, 0x0CE6D155
GUEST_MS = 0x0CE49F54                                # the deck's 1 ms tick counter
FLASH_COUNT_SYM = "c850_ui_flashes"
LOOP_IN, LOOP_OUT_A, LOOP_OUT_B, LOOP_OUT_SEL = 0x0C7F6498, 0x0C7F64B0, 0x0C7F64C4, 0x0C7F64E1
LOOP_ACTIVE, LOOP_REQUEST, AUDIO_LOOP = 0x0CE6D0ED, 0x0C7F64DC, 0x0C7F6674
COUNTERS = ("presses", "jumps", "restarts", "refused", "last_from", "last_to", "last_why",
            "size_sets", "size", "loop_moves", "last_loop_in", "last_loop_out")


def build_stick(path):
    import importlib.util
    if not BAKEN.is_file() or importlib.util.find_spec("pyfatfs") is None or importlib.util.find_spec("numpy") is None:
        pytest.skip("tools/baken/baken, pyfatfs and numpy are needed for the grid stick (needs CDJ_EMULATOR)")
    image = path / "bjump.img"
    subprocess.run([sys.executable, "-c", _STICK_BUILDER, str(EMU / "scripts" / "media"),
                    str(path / "stick"), str(image), str(BAKEN)],
                   check=True, capture_output=True, text=True, timeout=300)
    return image


def _flash(path, names):
    flash = path / "flash.bin"
    flash.write_bytes(patch_main.patch_flash(FLASH.read_bytes(), names, "cdj850"))
    return flash


class Live:
    """A booted deck with the payload's counters readable."""

    def __init__(self, d, syms):
        self.d, self.syms = d, syms

    def sym(self, name):
        return payloadbuild.lookup(self.syms, name)

    def c(self):
        return {n: self.d.rw(self.sym("beat_jump_" + n)) for n in COUNTERS}

    def frame(self):
        return self.d.rw(PLAY_FRAME)

    def state(self):
        return self.d.rb(STATE_USB)

    def start_playing(self):
        for _ in range(4):
            if self.state() == 3:
                return
            self.d.key("play")
            time.sleep(2.5)
        assert self.state() == 3

    def combo(self, key, settle=1.2):
        """BEAT SELECT held, TRACK SEARCH |<< / >>| pressed, both released; the play frames before and after."""
        d = self.d
        d.hold("beat_select")
        time.sleep(0.5)
        t0 = self.frame()
        d.key(key, dur=100)
        time.sleep(settle)
        f = self.frame()
        d.release("beat_select")
        time.sleep(0.3)
        return t0, f

    def size_combo(self, key, settle=2.0):
        """BEAT SELECT held, BEAT 1/2/4/8 pressed, both released (a size selection, no loop)."""
        d = self.d
        d.hold("beat_select")
        time.sleep(0.5)
        d.key(key, dur=100)
        time.sleep(settle)                       # the tick queues the JUMP SIZE flash
        d.release("beat_select")
        time.sleep(0.3)

    def loop(self):
        """(in, effective out) of the loop records: the feeder uses record A while 0x0C7F64E1 == 0, else B."""
        d = self.d
        return d.rw(LOOP_IN), d.rw(LOOP_OUT_B if d.rb(LOOP_OUT_SEL) else LOOP_OUT_A)

    def loop_move(self, key):
        """BEAT SELECT held, TRACK SEARCH >>| / |<< pressed until loop_moves rises (paced in guest time: a press the deck
        never saw, counter unchanged, is pressed again). The counters before and after."""
        d = self.d
        before = self.c()
        d.hold("beat_select")
        time.sleep(0.5)
        for _ in range(8):
            ms0 = d.rw(GUEST_MS)
            d.key(key, dur=100)
            end = time.monotonic() + 30
            while d.rw(GUEST_MS) - ms0 < 400 and time.monotonic() < end:
                time.sleep(0.1)
            now = self.c()
            if now["presses"] != before["presses"]:
                break
        d.release("beat_select")
        end = time.monotonic() + 30
        while self.c()["loop_moves"] == before["loop_moves"] and self.c()["refused"] == before["refused"] \
                and time.monotonic() < end:
            time.sleep(0.2)
        return before, self.c()

    def play_samples(self, guest_ms):
        """PLAY_FRAME sampled for `guest_ms` of guest time (the deck's 1 ms tick)."""
        d = self.d
        out, ms0 = [], d.rw(GUEST_MS)
        end = time.monotonic() + 60
        while d.rw(GUEST_MS) - ms0 < guest_ms and time.monotonic() < end:
            out.append(self.frame())
            time.sleep(0.05)
        return out

    def grid(self):
        d = self.d
        n = d.rw(GRID_CTX + 0x74)
        raw = d.dump(GRID_CTX + 0x7C, 8 * min(n, 200))
        return [struct.unpack_from(">HHI", raw, 8 * i) for i in range(min(n, 200))]

    def set_size(self, key, want):
        """BEAT 1/2/4/8 starts the auto beat loop, RELOOP leaves it: the size stays."""
        d = self.d
        d.key(key)
        time.sleep(2.0)
        assert self.state() == 4
        d.key("reloop")
        time.sleep(2.0)
        assert self.state() == 3
        assert want in (d.rb(BEATS), d.rb(RELOOP_BEATS))


def _load_track(d, nth):
    for _ in range(nth):
        fid = d.rw(GRID_CTX + 4)
        d.key("next")
        end = time.monotonic() + 180
        while d.rw(GRID_CTX + 4) == fid:
            assert time.monotonic() < end, "no next grid"
            time.sleep(0.5)
    time.sleep(1.5)


def drive_grid_track(stick, flash, syms):
    import cdj850_trace as tr
    out = {}
    with tr.Deck(stick, flash=flash) as d:
        d.wait_line("mode=0x0a", "[BJ128]", timeout=300)
        time.sleep(1.5)
        L = Live(d, syms)
        L.start_playing()
        time.sleep(2.0)
        out["grid"] = L.grid()
        out["file_id"] = [d.rw(GRID_CTX + 4)]
        # 1. default size (4 beats): forward, then back
        c0 = L.c()
        out["fwd4"] = (L.combo("next"), L.c(), c0)
        c1 = L.c()
        out["back4"] = (L.combo("prev"), L.c(), c1)
        out["fraction_mode"] = d.rb(0x0CE6D154)
        out["file_id"].append(d.rw(GRID_CTX + 4))      # the combo did not change the track
        # 2. the stock SEARCH alone scans (the combo counters do not move)
        c2 = L.c()
        f0 = L.frame()
        d.hold("search_next")
        time.sleep(1.5)
        f1 = L.frame()
        d.release("search_next")
        time.sleep(0.5)
        out["search"] = (f0, f1, c2, L.c())
        # normal play rate for the same wall time
        g0 = L.frame()
        time.sleep(1.5)
        out["plain"] = (g0, L.frame())
        # 3. a beat-loop size of 2: back 2 beats
        L.set_size("beat_2", 2)
        c3 = L.c()
        out["back2"] = (L.combo("prev"), L.c(), c3)
        # 3b. the jump size selector: BEAT SELECT + BEAT 2 (no loop starts), then a jump by 2;
        # BEAT SELECT + BEAT 8 three times steps 8, 16, 32
        c3b = L.c()
        L.size_combo("beat_2")
        out["sel2"] = (L.c(), c3b, L.state())
        c3c = L.c()
        out["fwd2"] = (L.combo("next"), L.c(), c3c)
        sizes = []
        for _ in range(3):
            L.size_combo("beat_8")
            sizes.append(L.c()["size"])
        out["sel8"] = (sizes, L.c(), L.state())
        # 4. Loop Move: size 4, a 4-beat loop plays; BEAT SELECT + TRACK SEARCH >>| moves the whole loop, |<< back
        L.size_combo("beat_4")
        assert L.c()["size"] == 4
        d.key("beat_4")
        time.sleep(2.0)
        out["loop_state"] = L.state()
        loop0 = L.loop()
        out["loop0"] = (loop0, d.rb(LOOP_ACTIVE), d.rb(AUDIO_LOOP))
        fwd = L.loop_move("next")
        out["lm_fwd"] = (fwd, L.loop(), L.state(), d.rb(LOOP_ACTIVE), d.rw(LOOP_REQUEST))
        samples = L.play_samples(2600)                 # longer than the 1.875 s loop: a wrap shows
        out["lm_samples"] = (samples, L.loop(), L.state(), d.rb(AUDIO_LOOP))
        back = L.loop_move("prev")
        out["lm_back"] = (back, L.loop(), L.state(), d.rb(LOOP_ACTIVE), d.rw(LOOP_REQUEST))
        out["lm_samples_back"] = (L.play_samples(2600), L.loop(), L.state())
        d.key("reloop")                                # exit the loop (RELOOP/EXIT)
        time.sleep(2.0)
        out["after_loop_state"] = L.state()
        # 5. paused refuses
        d.key("play")
        time.sleep(2.0)
        out["paused_state"] = L.state()
        c5 = L.c()
        out["paused"] = (L.combo("next"), L.c(), c5)
        out["file_id"].append(d.rw(GRID_CTX + 4))
        out["flashes"] = d.rw(L.sym("c850_ui_flashes"))
    return out


def drive_far(stick, flash, syms, hot_cues):
    import cdj850_trace as tr
    out = {"presses": []}
    with tr.Deck(stick, flash=flash) as d:
        d.wait_line("mode=0x0a", "[BJ128]", timeout=300)
        time.sleep(1.5)
        _load_track(d, 1)
        L = Live(d, syms)
        L.start_playing()
        time.sleep(2.0)
        out["grid"] = L.grid()
        L.set_size("beat_8", 8)                      # 8 beats at 40 BPM = 12 s = 900 frames
        d.hold("beat_select")
        time.sleep(0.5)
        # Two jumps forward (in the ring), then back until one leaves it. Forward jumps cannot be made to
        # leave the ring here: the emulated stick refills ~1050 sectors ahead within 300 guest ms, faster
        # than any press rate. Behind is fixed: the writer overwrote what lies more than ~1350 frames back,
        # so the second 900-frame jump back is out of the ring whatever the feeder's speed.
        # Presses are paced in GUEST time (the deck's 1 ms tick): the emulated deck runs several times
        # slower than the wall clock, so a wall sleep can start the next press before the deck saw the
        # release of the last one (the two merge, the edge is lost). A press the deck never saw (counter
        # unchanged) is simply pressed again.
        keys = ["next"] * 2 + ["prev"] * 4
        for _ in range(12):                          # bounded: a press the deck never sees is retried
            if not keys:
                break
            key = keys[0]
            before = L.c()
            ms0 = d.rw(GUEST_MS)
            d.key(key, dur=100)
            end = time.monotonic() + 30
            while d.rw(GUEST_MS) - ms0 < 250 and time.monotonic() < end:
                time.sleep(0.1)
            now = L.c()
            if now["presses"] == before["presses"]:
                continue
            keys.pop(0)
            out["presses"].append({"key": key, "state": L.state(), "frame": L.frame(), "before": before, "after": now,
                                   "guest_ms": d.rw(GUEST_MS) - ms0,
                                   "ring": (d.rh(RING_READ), d.rh(RING_WRITE))})
            if now["restarts"] or now["refused"]:
                break
        d.release("beat_select")
        for _ in range(40):                          # the restart finishes: playing again
            if L.state() == 3:
                break
            time.sleep(0.5)
        time.sleep(1.0)
        out["final"] = {"state": L.state(), "frame": L.frame(), "c": L.c()}
    return out


@needs_toolchain
@pytest.mark.skipif(not FLASH.is_file(), reason="extract/cdj850/flash_cdj850.bin is not present (needs CDJ_EMULATOR)")
def test_live_beat_jump_on_a_baken_grid(tmp_path):
    if os.name == "nt":
        pytest.skip("QMP socket descriptor inheritance requires POSIX")
    sys.path.insert(0, str(EMU / "scripts" / "debug"))
    stick = build_stick(tmp_path)
    syms = payloadbuild.build(["beat_jump", "hot_cues"], "cdj850").symbols
    res = drive_grid_track(stick, _flash(tmp_path, MODS + HOT_CUES), syms)
    print("beat_jump live (128 BPM):", json.dumps({k: v for k, v in res.items() if k != "grid"}))
    e = res["grid"]
    assert len(e) >= 90 and e[0][1] == 12800
    blocks_per_beat = 60000 / 128 * 21 / 40

    def check(name, jump, beats):
        (f_before, f_after), c, c0 = jump
        assert c["presses"] == c0["presses"] + 1 and c["jumps"] == c0["jumps"] + 1, (name, c, c0)
        assert c["refused"] == c0["refused"] and c["restarts"] == c0["restarts"], (name, c)
        src, dst = c["last_from"], c["last_to"]
        assert dst == ref_target(e, src, beats), (name, src, dst)
        assert abs((dst - src) - beats * blocks_per_beat) <= 2                        # N beats
        d = abs(phase(e, src) - phase(e, dst))
        assert min(d, 1 - d) <= 2.5 / blocks_per_beat, (name, d)                       # same phase in the beat
        # the play position landed on the target (and has moved on only by the time of the read)
        landed = f_after - dst // 7
        print("beat_jump %s: from block %d to %d (%+.1f frames), play frame before %d, after %d (target %d, +%d)"
              % (name, src, dst, (dst - src) / 7, f_before, f_after, dst // 7, landed))
        assert 0 <= landed <= 120, (name, landed)

    check("fwd4", res["fwd4"], 4)
    check("back4", res["back4"], -4)
    check("back2", res["back2"], -2)
    c, c0, st = res["sel2"]
    assert c["size"] == 2 and c["size_sets"] == c0["size_sets"] + 1 and st == 3, (c, c0, st)   # no loop started
    check("fwd2", res["fwd2"], 2)                          # the explicit size drives the jump
    sizes, c, st = res["sel8"]
    assert sizes == [8, 16, 32] and st == 3 and c["size_sets"] == c0["size_sets"] + 4, (sizes, c, st)
    assert res["fraction_mode"] == 0                       # the BEAT SELECT fraction toggle was undone
    fid = res["file_id"]
    assert fid[0] and all(f == fid[0] for f in fid), fid  # TRACK SEARCH on the combo never changed the track
    # the stock SEARCH alone still scans: the combo counters stay, and it moves faster than play
    f0, f1, c0, c1 = res["search"]
    assert c1["presses"] == c0["presses"] and c1["jumps"] == c0["jumps"]
    g0, g1 = res["plain"]
    assert f1 - f0 > 2 * (g1 - g0) > 0, res["search"]
    # Loop Move: the whole loop moves 4 beats forward and back, the loop stays active and keeps playing
    assert res["loop_state"] == 4
    (in0, out0), active, playing = res["loop0"]
    assert active == 1 and playing == 1 and out0 > in0
    t4 = ref_target(e, in0 * 7, 4)
    assert t4 >= 10, t4                                                    # a block, not a WHY_* code
    expect = blk_round(t4) - in0                                           # 4 beats in frames, same phase
    assert abs(expect * 7 - 4 * blocks_per_beat) <= 8, (expect, in0)

    def check_move(name, move, loops, want_delta):
        (c0, c1), (in1, out1), st, act, req = move
        assert c1["loop_moves"] == c0["loop_moves"] + 1 and c1["refused"] == c0["refused"], (name, c0, c1)
        assert c1["jumps"] == c0["jumps"] and c1["restarts"] == c0["restarts"], (name, c1)
        assert st == 4 and act == 1, (name, st, act)                      # the loop stays active
        assert (c1["last_loop_in"], c1["last_loop_out"]) == (in1, out1), (name, c1, in1, out1)
        assert req == out1, (name, req, out1)                              # the request word follows (RELOOP rebuilds)
        (pin, pout) = loops
        assert in1 - pin == out1 - pout == want_delta, (name, in1 - pin, out1 - pout, want_delta)
        print("beat_jump loop move %s: in %d -> %d, out %d -> %d (%+d frames)" % (name, pin, in1, pout, out1, want_delta))

    check_move("fwd4", res["lm_fwd"], (in0, out0), expect)
    for name, key in (("fwd4", "lm_samples"), ("back4", "lm_samples_back")):
        samples, loop_now = res[key][0], res[key][1]
        assert len(samples) > 20 and res[key][2] == 4, (name, res[key][2])
        # every sampled play frame lies in the moved loop (one frame of slack: the feeder names the next sector
        # at the wrap) and the loop wrapped (the play frame went back) while it played
        assert all(loop_now[0] <= f <= loop_now[1] + 1 for f in samples), (name, loop_now, samples)
        assert any(b < a for a, b in zip(samples, samples[1:])), (name, "no wrap seen", samples)
    assert res["lm_samples"][3] == 1                                       # the feeder still plays a loop
    # back: the original in and out (a move forth and back returns to the same frames)
    check_move("back4", res["lm_back"], res["lm_fwd"][1], -expect)
    assert res["lm_back"][1] == (in0, out0), (res["lm_back"][1], (in0, out0))
    assert res["after_loop_state"] == 3
    assert res["paused_state"] != 3
    _, c, c0 = res["paused"]
    assert c["refused"] == c0["refused"] + 1 and c["last_why"] == WHY_STATE and c["jumps"] == c0["jumps"], c
    assert res["flashes"] >= 5                             # every action showed its message


@needs_toolchain
@pytest.mark.skipif(not FLASH.is_file(), reason="extract/cdj850/flash_cdj850.bin is not present (needs CDJ_EMULATOR)")
@pytest.mark.parametrize("hot_cues", [True, False])
def test_live_far_jump_restarts_or_is_refused(tmp_path, hot_cues):
    if os.name == "nt":
        pytest.skip("QMP socket descriptor inheritance requires POSIX")
    sys.path.insert(0, str(EMU / "scripts" / "debug"))
    stick = build_stick(tmp_path)
    folders = ["beat_jump"] + (["hot_cues"] if hot_cues else [])
    syms = payloadbuild.build(folders, "cdj850").symbols
    res = drive_far(stick, _flash(tmp_path, MODS + (HOT_CUES if hot_cues else [])), syms, hot_cues)
    print("beat_jump far (hot_cues %s):" % hot_cues, json.dumps(res["presses"] + [res["final"]]))
    e = res["grid"]
    last = res["presses"][-1]["after"]
    assert res["presses"][0]["after"]["jumps"] == 1, res["presses"]      # the first (900 frames) is in the ring
    back = [p for p in res["presses"] if p["key"] == "prev"]
    assert len(back) == 2 and back[0]["after"]["jumps"] == back[0]["before"]["jumps"] + 1, res["presses"]
    # the jump that left the ring: one restart (hot_cues) or one refusal, never a silent retry
    if hot_cues:
        assert last["restarts"] == 1 and last["refused"] == 0, last
        dst = last["last_to"]
        assert dst == ref_target(e, last["last_from"], -8), last
        fin = res["final"]
        assert fin["state"] == 3 and 0 <= fin["frame"] - dst // 7 <= 400, (fin, dst // 7)
        assert fin["c"]["restarts"] == 1                                   # it did not repeat by itself
    else:
        assert last["restarts"] == 0 and last["refused"] == 1 and last["last_why"] == WHY_FAR, last
        assert res["final"]["state"] == 3                                  # playback was not disturbed
        assert res["final"]["c"]["refused"] == 1
