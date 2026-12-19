# SPDX-License-Identifier: GPL-2.0-or-later
"""jog_fx on the CDJ-850 MAIN 1.13: the CDJ-400's jog effects JET, WAH and BUBBLE.

* static: the two pool-word redirects (the shared key filter and the panel frame unpack) and
  the pool word jog_fx_unpack swaps at run time (0x0C0D62EC, the unpacker's only read of the
  raw frame), each read by one instruction and outside the boot-critical closure; composition
  with hot_cues, loop_roll, beat_jump and the loop mods; the payload size and no FPU code;
* jog_fx_frame on the SH-2A interpreter (tests/sh2a.py): the depth follows the jog (gain,
  clamp, sign), the frame the stock code reads shows a still, untouched platter while an effect
  plays and moves on without a jump after it, VINYL counts only touched turns, JET and BUBBLE
  decay and WAH clears on release, HOLD keeps the depth, and depth 0 sends no bits;
* live (QEMU + a FAT16 stick): BEAT SELECT + VINYL arms FX mode, BEAT 1 selects BUBBLE (VINYL
  jog mode), a touched jog turn sets word 0 (0x0CE6C938) to 0x0900 | depth while the track keeps
  playing (the touch neither brakes nor scratches), releasing decays it to 0, BEAT 2 picks WAH
  with the sign of a backward turn, HOLD keeps the depth, BEAT 2 again turns it off, and then the
  same touch brakes the deck as stock does.
"""
import os
import struct
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
from emu import EMU, _build_fat16_usb_image, qemu_eb  # noqa: E402
sys.path.insert(0, str(ROOT / "mods"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import patch_main  # noqa: E402
import payloadbuild  # noqa: E402
from sh2a import Memory, Sh2a  # noqa: E402

MAIN = EMU / "extract" / "cdj850" / "main_unpacked.bin"
FLASH = EMU / "extract" / "cdj850" / "flash_cdj850.bin"
BASE = 0x0C000000
MODS = ["jog_fx_keys", "jog_fx_unpack", "jog_fx_flash"]
HOT_CUES = ["hot_cues", "hot_cues_tick", "hot_cues_select", "hot_cues_select2", "hot_cues_leds",
            "hot_cues_anlz", "hot_cues_prefill"]
# (pool word, stock value, the instruction that reads it, payload symbol)
POOLS = [(0x0C0ED038, 0x0C0DD492, 0x0C0ECEFC, "c850_ui_keys"),
         (0x0C0ED24C, 0x0C0D60BC, 0x0C0ED1D6, "jog_fx_unpack")]
RX_POOL, RX_RAW, RX_POOL_READER = 0x0C0D62EC, 0x0CE6C960, 0x0C0D610E
WORD0 = 0x0CE6C938
JET, WAH, BUBBLE = 1, 2, 3
GAIN_Q8, DECAY_Q8 = 128, 256

needs_toolchain = pytest.mark.skipif(not payloadbuild.have_toolchain(), reason="sh-elf toolchain not installed")
needs_main = pytest.mark.skipif(not MAIN.is_file(), reason="extract/cdj850/main_unpacked.bin is not present (needs CDJ_EMULATOR)")


def _readers(stock, pool):
    return [BASE + 2 * k for k in range(len(stock) // 2)
            if struct.unpack_from(">H", stock, 2 * k)[0] & 0xF000 == 0xD000
            and (((BASE + 2 * k) & ~3) + 4 + (struct.unpack_from(">H", stock, 2 * k)[0] & 0xFF) * 4) == pool]


def test_registry_declares_the_mod():
    mods = patch_main.mods_for("cdj850")
    for n in MODS:
        assert n in mods
    assert patch_main.payload_folders(MODS, "cdj850") == ["jog_fx"]


def test_mod_conf_knobs_name_every_patch():
    conf = (ROOT / "mods" / "jog_fx" / "mod.conf").read_text()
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
    p = payloadbuild.build(["jog_fx"], "cdj850")
    closure = bootcrit.closure(stock, BASE, byteorder=">")
    for pool, old, reader, symbol in POOLS:
        o = pool - BASE
        assert struct.unpack_from(">I", stock, o)[0] == old, hex(pool)
        assert struct.unpack_from(">I", out, o)[0] == payloadbuild.lookup(p.symbols, payloadbuild.gate_name(symbol)), hex(pool)
        assert not closure.hit(o, o + 4), hex(pool)
        assert not closure.hit(reader - BASE, reader - BASE + 2), hex(reader)
        assert _readers(stock, pool) == [reader], hex(pool)
    # FUN_0C0D60BC has no other pool word, so the unpack wrapper sees every call
    assert [o for o in range(0, len(stock) - 3, 4) if struct.unpack_from(">I", stock, o)[0] == 0x0C0D60BC] \
        == [0x0C0ED24C - BASE]
    # the word swapped at run time: the unpacker's one read of the raw frame, left stock in the image
    o = RX_POOL - BASE
    assert struct.unpack_from(">I", stock, o)[0] == RX_RAW
    assert struct.unpack_from(">I", out, o)[0] == RX_RAW
    assert _readers(stock, RX_POOL) == [RX_POOL_READER]
    assert 0x0C0D60BC <= RX_POOL_READER < 0x0C0D6842
    assert not closure.hit(o, o + 4)


@needs_main
@needs_toolchain
def test_composes_with_the_branch_mods():
    names = MODS + HOT_CUES + ["beat_jump_keys", "beat_jump_tick", "beat_jump_flash",
                               "loop_roll", "quant_loops", "quant_loops_tick", "bpm_decimals", "bpm999"]
    names = [n for n in names if n in patch_main.mods_for("cdj850")]
    report = {}
    patch_main.patch(MAIN.read_bytes(), names, "cdj850", report)
    assert all(report[n][0] == "applied" for n in names), {n: report[n] for n in names if report[n][0] != "applied"}


@needs_toolchain
def test_payload_has_no_fpu_code_small_frames_and_fits():
    p = payloadbuild.build(["jog_fx"], "cdj850")
    end = p.symbols["__bss_start"] - 0x0DE00020
    for name in ("jog_fx_frame", "jog_fx_unpack", "jog_fx_bits"):
        at = payloadbuild.lookup(p.symbols, name) - 0x0DE00020
        assert at < end and not [w for w in struct.unpack(">24H", p.blob[at:at + 48]) if w >> 12 == 0xF], name
    assert payloadbuild.lookup(p.symbols, "jog_fx_frame_buf") % 4 == 0
    assert max(p.stack.values()) <= 64
    for msg in (b"JOG FX ON\0", b"JOG FX OFF\0", b"JET\0", b"BUBBLE\0", b"WAH\0", b"HOLD ON\0",
                b"HOLD OFF\0", b"FX OFF\0"):
        assert msg in p.blob, msg
    alone = payloadbuild.build(["hot_cues"], "cdj850")
    both = payloadbuild.build(["hot_cues", "jog_fx"], "cdj850")
    grown = len(both.blob) - len(alone.blob)
    print("jog_fx grows the payload by", grown, "bytes")
    assert 0 < grown < 2048


# ---- jog_fx_frame on the interpreter ----

class Frames:
    """The payload in interpreter memory; one jog_fx_frame call per step()."""

    def __init__(self, effect, vinyl=0, hold=0):
        self.p = payloadbuild.build(["jog_fx"], "cdj850")
        self.mem = Memory()
        self.mem.add(0x0DE00020, self.p.blob)
        self.mem.add(0x0DDFF000, bytes(0x1000))       # stack
        self.mem.add(0x0DDFE000, bytes(0x40))         # the frame
        self.vinyl = vinyl
        self.pos, self.ms = 0x1234, 1000
        self.set("jog_fx_effect", effect)
        self.set("jog_fx_running", 1 if effect else 0)
        self.set("jog_fx_hold", hold)

    def sym(self, name):
        return payloadbuild.lookup(self.p.symbols, name)

    def set(self, name, value):
        self.mem.write(self.sym(name), bytes([value]))

    def acc(self):
        v = self.mem.u32(self.sym("jog_fx_acc"))
        return v - (1 << 32) if v >> 31 else v

    def step(self, delta=0, touch=False, move=None, dt=8, period=556):
        self.pos = (self.pos + delta) & 0xFFFF
        self.ms += dt
        move = (delta != 0) if move is None else move
        f = bytearray(32)
        f[0] = 1
        struct.pack_into(">HHH", f, 9, self.pos, period if move else 0,
                         (0x2000 if touch else 0) | (0x8000 if move else 0) | (0x4000 if delta > 0 else 0) | 0x0100)
        self.mem.write(0x0DDFE000, bytes(f))
        cpu = Sh2a(self.mem)
        cpu.r[15] = 0x0DDFFF00
        cpu.r[4], cpu.r[5], cpu.r[6] = 0x0DDFE000, self.ms, self.vinyl
        cpu.run(self.sym("jog_fx_frame"), Sh2a.RET)
        out = self.mem.read(0x0DDFE000, 16)
        shown, period_out, btn = struct.unpack_from(">HHH", out, 9)
        return {"bits": cpu.r[0], "shown": shown, "period": period_out, "btn": btn, "acc": self.acc()}


def _depth(bits):
    return bits & 0xFF


@needs_toolchain
def test_jet_depth_follows_the_jog_and_the_platter_looks_still():
    f = Frames(JET)
    first = f.step()                                   # seeds: nothing moved
    assert first["bits"] == 0 and first["shown"] == f.pos
    shown0 = first["shown"]
    r = f.step(40)
    assert r["bits"] == 0x0100 | (40 * GAIN_Q8 >> 8)   # JET, forward, depth 20
    assert r["shown"] == shown0 and r["period"] == 0 and r["btn"] == 0x0100   # still, untouched, ENTER kept
    r = f.step(600)                                    # clamped at 255
    assert r["bits"] == 0x01FF and r["acc"] == 255 << 8 and r["shown"] == shown0
    r = f.step(-1000)                                  # backwards past 0: 255 - 500, the sign bit
    assert r["bits"] == 0x1000 | 0x0100 | 245 and r["shown"] == shown0
    r = f.step(-1000)                                  # clamped at -255
    assert r["bits"] == 0x1000 | 0x0100 | 0xFF and r["acc"] == -(255 << 8)


@needs_toolchain
def test_jet_decays_after_the_jog_stops_and_hold_keeps_it():
    f = Frames(JET)
    f.step()
    f.step(200)                                        # depth 100
    r = f.step(0, dt=40)                               # stopped: 40 ms at 1 unit/ms
    assert _depth(r["bits"]) == 100 - 40 * DECAY_Q8 // 256
    r = f.step(0, dt=100)                              # to 0: no bits at all
    assert r["bits"] == 0 and r["acc"] == 0
    f.set("jog_fx_hold", 1)
    f.step(200)
    r = f.step(0, dt=100)
    assert _depth(r["bits"]) == 100                    # HOLD keeps the depth


@needs_toolchain
def test_wah_clears_and_bubble_decays_on_release_in_vinyl_mode():
    f = Frames(WAH, vinyl=1)
    f.step()
    r = f.step(60)                                     # untouched turns do not count in VINYL mode
    assert r["bits"] == 0 and r["period"] == 0
    r = f.step(-60, touch=True)
    assert r["bits"] == 0x1000 | 0x0200 | 30 and r["btn"] == 0x0100   # WAH, backwards; the touch is hidden
    r = f.step(0, touch=True, dt=200)                  # held still: depth stays
    assert _depth(r["bits"]) == 30
    r = f.step(0, touch=False)                         # released: WAH clears
    assert r["bits"] == 0
    f = Frames(BUBBLE, vinyl=1)
    f.step()
    r = f.step(100, touch=True)
    assert r["bits"] == 0x0900 | 50                    # BUBBLE = JET + variant
    r = f.step(0, touch=False, dt=20)
    assert r["bits"] == 0x0900 | 30                    # decays like JET


@needs_toolchain
def test_no_jump_when_the_effect_stops():
    f = Frames(JET)
    s0 = f.step()["shown"]
    for _ in range(5):
        assert f.step(37)["shown"] == s0               # hidden while the effect plays
    f.set("jog_fx_running", 0)                         # effect off (or the deck paused)
    r = f.step(0)
    assert r["shown"] == s0 and r["bits"] == 0 and r["acc"] == 0
    r = f.step(25)                                     # the stock code sees this turn, and only this
    assert (r["shown"] - s0) & 0xFFFF == 25 and r["period"] == 556 and r["btn"] & 0x8000


@needs_toolchain
def test_idle_frames_pass_through_unchanged():
    f = Frames(0)
    s0 = f.step()["shown"]
    assert s0 == f.pos
    r = f.step(12, touch=True)
    assert r["shown"] == f.pos and r["period"] == 556 and r["btn"] == 0xE100 and r["bits"] == 0


# ---- live ----

PLAY_FRAME, STATE_USB = 0x0C7F647C, 0x0CE6D25F     # play frame: 75 a second
GUEST_MS = 0x0CE49F54                                # the deck's 1 ms tick counter
JOG_MODE_VINYL = 0x0CE6D0DE
LOAD = "6000:usb:200,9000:enter:200,13000:enter:200"


def _lvl(d, off, val):
    import cdj_panelsock
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.sendto(f"0x{off:02x}:{val}:0:lvl".encode(), (cdj_panelsock.HOST, cdj_panelsock.port_for(d.keysock)))
    s.close()


class Jog:
    """Drives jog_pos (frame bytes 9..10) and the period through the panel's live key socket."""

    def __init__(self, d, pos=0x4000):
        self.d, self.pos = d, pos
        self.set(0)

    def set(self, period):
        _lvl(self.d, 9, self.pos >> 8)
        _lvl(self.d, 10, self.pos & 0xFF)
        _lvl(self.d, 11, period >> 8)
        _lvl(self.d, 12, period & 0xFF)

    def turn(self, counts, steps=8, pause=0.08):
        for i in range(steps):
            self.pos = (self.pos + counts // steps) & 0xFFFF
            self.set(556)
            time.sleep(pause)
        self.set(0)


def _wait(fn, timeout=30.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.1)
    return fn()


def drive(stick, flash, syms):
    import cdj850_trace as tr
    out = {}
    with tr.Deck(stick, script=LOAD, flash=flash) as d:
        d.wait_line("mode=0x0a", timeout=300)
        sym = lambda n: payloadbuild.lookup(syms, n)  # noqa: E731
        assert _wait(lambda: d.rb(STATE_USB) == 3, 120), d.rb(STATE_USB)
        time.sleep(1.0)
        out["vinyl"] = d.rb(JOG_MODE_VINYL)
        out["calls"] = d.rw(sym("jog_fx_calls"))
        jog = Jog(d)
        time.sleep(0.5)
        # arm FX mode, pick BEAT 1 (BUBBLE in VINYL jog mode)
        d.hold("beat_select")
        time.sleep(0.4)
        d.key("vinyl", dur=120)
        time.sleep(0.6)
        d.release("beat_select")
        time.sleep(0.4)
        out["vinyl_after_arm"] = d.rb(JOG_MODE_VINYL)
        d.key("beat_1", dur=120)
        out["effect1"] = _wait(lambda: d.rb(sym("jog_fx_effect")), 10)
        out["state_after_beat1"] = d.rb(STATE_USB)                      # no stock beat loop
        # touched turn forward: depth up, the deck keeps playing
        d.hold("jog_touch")
        time.sleep(0.3)
        f0, ms0 = d.rw(PLAY_FRAME), d.rw(GUEST_MS)
        jog.turn(240)
        out["w0_turn"] = d.rh(WORD0)
        time.sleep(0.5)
        out["play_while_touched"] = (d.rw(PLAY_FRAME) - f0, d.rw(GUEST_MS) - ms0, d.rb(STATE_USB))
        d.release("jog_touch")
        out["w0_released"] = _wait(lambda: (d.rh(WORD0) & 0x1BFF) == 0 and d.rh(WORD0) | 0x10000, 10) & 0xFFFF
        # WAH backwards
        d.key("beat_2", dur=120)
        out["effect2"] = _wait(lambda: d.rb(sym("jog_fx_effect")) == WAH and WAH, 10)
        d.hold("jog_touch")
        time.sleep(0.3)
        jog.turn(-160)
        out["w0_wah"] = d.rh(WORD0)
        # HOLD on, release the touch: the depth stays
        d.key("beat_8", dur=120)
        time.sleep(0.6)
        d.release("jog_touch")
        time.sleep(1.0)
        out["w0_hold"] = d.rh(WORD0)
        out["hold"] = d.rb(sym("jog_fx_hold"))
        # BEAT 2 again: off
        d.key("beat_2", dur=120)
        out["effect_off"] = _wait(lambda: d.rb(sym("jog_fx_effect")) == 0 and 1, 10) and d.rb(sym("jog_fx_effect"))
        time.sleep(0.5)
        out["w0_off"] = d.rh(WORD0)
        out["state_end"] = d.rb(STATE_USB)
        # control: with no effect the same touch is the stock VINYL brake
        d.hold("jog_touch")
        time.sleep(0.3)
        f0, ms0 = d.rw(PLAY_FRAME), d.rw(GUEST_MS)
        time.sleep(1.0)
        out["play_touched_stock"] = (d.rw(PLAY_FRAME) - f0, d.rw(GUEST_MS) - ms0)
        d.release("jog_touch")
        out["flashes"] = d.rw(sym("c850_ui_flashes"))
    return out


@needs_main
@needs_toolchain
@pytest.mark.skipif(not FLASH.is_file(), reason="extract/cdj850/flash_cdj850.bin is not present (needs CDJ_EMULATOR)")
def test_live_bubble_and_wah_from_the_jog(tmp_path):
    if os.name == "nt":
        pytest.skip("QMP socket descriptor inheritance requires POSIX")
    binary = qemu_eb()
    if binary is None:
        pytest.skip("qemu-system-sh4eb is not available (needs CDJ_EMULATOR and its qemu-build-eb)")
    os.environ.setdefault("GUI_QEMU", binary)
    sys.path.insert(0, str(EMU / "scripts" / "debug"))
    stick = tmp_path / "stick.img"
    _build_fat16_usb_image(stick, ("ALPHA.wav",), track_seconds=60)
    flash = tmp_path / "flash.bin"
    flash.write_bytes(patch_main.patch_flash(FLASH.read_bytes(), MODS, "cdj850"))
    syms = payloadbuild.build(["jog_fx"], "cdj850").symbols
    r = drive(stick, flash, syms)
    print("jog_fx live:", r)
    assert r["calls"] > 0
    assert r["vinyl"] == 1 and r["vinyl_after_arm"] == 1          # BEAT SELECT + VINYL did not toggle the jog mode
    assert r["effect1"] == BUBBLE and r["state_after_beat1"] == 3
    w = r["w0_turn"]
    assert w & 0x1B00 == 0x0900 and 0 < w & 0xFF, hex(w)           # BUBBLE, forward, some depth
    frames, ms, st = r["play_while_touched"]
    # the touch neither braked nor scratched: normal speed, 75 frames a second of the deck's clock
    assert st == 3 and ms > 500 and 0.8 < frames * 1000 / ms / 75 < 1.2, (frames, ms, st)
    assert r["w0_released"] & 0x1BFF == 0, hex(r["w0_released"])   # decayed to 0
    assert r["effect2"] == WAH
    w = r["w0_wah"]
    assert w & 0x1B00 == 0x1200 and 0 < w & 0xFF, hex(w)           # WAH, backwards
    assert r["hold"] == 1 and r["w0_hold"] & 0x1BFF == w & 0x1BFF, (hex(r["w0_hold"]), hex(w))
    assert r["effect_off"] == 0 and r["w0_off"] & 0x5BFF == 0, hex(r["w0_off"])
    assert r["state_end"] == 3
    frames, ms = r["play_touched_stock"]
    assert ms > 500 and frames * 1000 / ms < 0.25 * 75, (frames, ms)   # stock: touching the top stops the track
    assert r["flashes"] >= 5
