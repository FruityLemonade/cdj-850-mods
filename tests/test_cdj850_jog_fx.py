# SPDX-License-Identifier: GPL-2.0-or-later
"""jog_fx on the CDJ-850 MAIN 1.13: the CDJ-400's jog effects JET, WAH, BUBBLE, TRANS and ROLL.

* static: the pool-word redirects (the shared key filter, the panel frame unpack, DjControlTask's
  runtime SHI send and the loop-out ISR) and the pool word jog_fx_unpack swaps at run time
  (0x0C0D62EC, the unpacker's only read of the raw frame), each read by one instruction and
  outside the boot-critical closure; composition with hot_cues, loop_roll, beat_jump and the
  loop mods; the payload size and no FPU code;
* jog_fx_frame on the SH-2A interpreter (tests/sh2a.py), the CDJ-400's two modes: in CDJ mode
  (Digital Jog Break) a touch engages JET or WAH, the depth follows the jog (gain, clamp, sign),
  the frame the stock code reads shows a still platter, and on release both decay at 1.1134 a
  millisecond unless HOLD keeps them; in VINYL mode (Scratch Jog Effect) BUBBLE and WAH sound
  only while the platter is held or on HOLD, at the CDJ-400's fixed depths (0x09E0/0x09C0,
  0x0A95/0x0A80), and the platter stays stock's; TRANS sets no depth; ROLL's loop length and
  DSP rate;
* live (QEMU + a FAT16 stick): BEAT SELECT + VINYL arms FX mode; in VINYL jog mode BEAT 1 BUBBLE
  sounds 0x09E0 only while held, with the stock brake, BEAT 2 WAH 0x0A95 held and 0x0A80 on HOLD,
  BEAT 4 TRANS gates on the free 48/48 ms clock only while held or on HOLD; the jog-mode change turns TRANS
  into ROLL, whose touch loops a quarter beat at the DSP rate and lands on the shadow; BEAT 1 in
  CDJ mode is JET, which decays after the touch, and back in VINYL mode it is BUBBLE again.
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
MODS = ["jog_fx_keys", "jog_fx_unpack", "jog_fx_send", "jog_fx_tick", "jog_fx_roll", "jog_fx_flash", "jog_fx_leds"]
HOT_CUES = ["hot_cues", "hot_cues_tick", "hot_cues_select", "hot_cues_select2", "hot_cues_leds",
            "hot_cues_anlz", "hot_cues_prefill"]
# (pool word, stock value, the instruction that reads it, payload symbol, inside the boot-critical
# closure -> a gated boot pool: the service-mode gate sends the call to the stock function)
POOLS = [(0x0C0ED038, 0x0C0DD492, 0x0C0ECEFC, "c850_ui_keys", False),
         (0x0C0ED24C, 0x0C0D60BC, 0x0C0ED1D6, "jog_fx_unpack", False),
         (0x0C014EDC, 0x0C005D54, 0x0C014E08, "c850_shi_send", True),
         (0x0C0EC838, 0x0C0EB388, 0x0C0EC73E, "c850_ui_tick", False),
         (0x0C07730C, 0x0C0158D4, 0x0C07715E, "c850_loop_out_isr", False),
         (0x0C063130, 0x0C06664E, 0x0C062FF2, "jog_fx_leds", True)]
SEND_B = 0x0C0159BC                  # the USB-audio (mode 2) send: left stock
RX_POOL, RX_RAW, RX_POOL_READER = 0x0C0D62EC, 0x0CE6C960, 0x0C0D610E
WORD0 = 0x0CE6C938
JET, WAH, BUBBLE, TRANS, ROLL, ECHO = 1, 2, 3, 4, 5, 6
GAIN_Q8, DECAY_Q8 = 32, 285
JF_FREE_MS = 48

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
def test_static_pool_words_outside_the_closure_or_gated():
    import bootcrit
    import validate
    from players.cdj850 import GATED_BOOT_POOLS, MAIN_PROFILE
    stock = MAIN.read_bytes()
    report, spans = {}, {}
    out = patch_main.patch(stock, patch_main.with_loader(MODS, "cdj850"), "cdj850", report, spans)
    assert {n: report[n][0] for n in MODS} == {n: "applied" for n in MODS}
    p = payloadbuild.build(["jog_fx"], "cdj850")
    closure = bootcrit.closure(stock, BASE, byteorder=">")
    for pool, old, reader, symbol, gated in POOLS:
        o = pool - BASE
        assert struct.unpack_from(">I", stock, o)[0] == old, hex(pool)
        assert struct.unpack_from(">I", out, o)[0] == payloadbuild.lookup(p.symbols, payloadbuild.gate_name(symbol)), hex(pool)
        assert bool(closure.hit(o, o + 4)) == gated, hex(pool)
        assert (pool in GATED_BOOT_POOLS) == gated, hex(pool)
        if not gated:
            assert not closure.hit(reader - BASE, reader - BASE + 2), hex(reader)
        assert _readers(stock, pool) == [reader], hex(pool)
    rep = validate.Report()
    validate.check_main_image(stock, out, MAIN_PROFILE, spans, rep, gated_boot_pools=GATED_BOOT_POOLS)
    assert rep.exit_code == 0, rep.text()
    # FUN_0C0D60BC has no other pool word, so the unpack wrapper sees every call
    assert [o for o in range(0, len(stock) - 3, 4) if struct.unpack_from(">I", stock, o)[0] == 0x0C0D60BC] \
        == [0x0C0ED24C - BASE]
    assert struct.unpack_from(">I", out, SEND_B - BASE)[0] == 0x0C005D54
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
    for name in ("jog_fx_frame", "jog_fx_unpack", "jog_fx_bits", "jog_fx_shi_send", "jog_fx_leds",
                 "jog_fx_led_bits", "jog_fx_roll_blocks", "jog_fx_out_hook", "jog_fx_roll_rate", "jog_fx_roll_dsp_depth"):
        at = payloadbuild.lookup(p.symbols, name) - 0x0DE00020
        assert at < end and not [w for w in struct.unpack(">24H", p.blob[at:at + 48]) if w >> 12 == 0xF], name
    assert payloadbuild.lookup(p.symbols, "jog_fx_frame_buf") % 4 == 0
    assert max(p.stack.values()) <= 64
    for msg in (b"JOG FX ON\0", b"JOG FX OFF\0", b"JET\0", b"BUBBLE\0", b"WAH\0", b"HOLD ON\0",
                b"HOLD OFF\0", b"FX OFF\0", b"TRANS\0", b"ROLL\0",
                b"ROLL: USB ONLY\0"):
        assert msg in p.blob, msg
    alone = payloadbuild.build(["hot_cues"], "cdj850")
    both = payloadbuild.build(["hot_cues", "jog_fx"], "cdj850")
    grown = len(both.blob) - len(alone.blob)
    print("jog_fx grows the payload by", grown, "bytes")
    assert 0 < grown < 6144                 # ROLL took it past 3 KiB; the loader checks the region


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
def test_jet_depth_follows_the_jog_after_a_touch_and_the_platter_looks_still():
    f = Frames(JET)
    first = f.step()                                   # seeds: nothing moved
    assert first["bits"] == 0 and first["shown"] == f.pos
    r = f.step(40)                                     # no touch yet: not armed, stock bends
    assert r["bits"] == 0 and r["shown"] == f.pos and r["period"] == 556 and r["btn"] & 0x8000
    shown0 = r["shown"]
    f.step(0, touch=True)                              # the touch arms it (0x31ED6408)
    r = f.step(40)                                     # the jog still spins: it stays armed
    assert r["bits"] == 0x0100 | (40 * GAIN_Q8 >> 8)   # JET, forward, depth 5
    assert r["shown"] == shown0 and r["period"] == 0 and r["btn"] == 0x0100   # still, untouched, ENTER kept
    r = f.step(2400, touch=True)                       # clamped at 255 (about one turn from 0)
    assert r["bits"] == 0x01FF and r["acc"] == 255 << 8 and r["shown"] == shown0
    r = f.step(-4000, touch=True)                      # backwards past 0: 255 - 500, the sign bit
    assert r["bits"] == 0x1000 | 0x0100 | 245 and r["shown"] == shown0
    r = f.step(-4000, touch=True)                      # clamped at -255
    assert r["bits"] == 0x1000 | 0x0100 | 0xFF and r["acc"] == -(255 << 8)


@needs_toolchain
@pytest.mark.parametrize("effect, kind", [(JET, 0x0100), (WAH, 0x0200)])
def test_cdj_mode_jet_and_wah_decay_after_the_jog_stops_and_hold_keeps_it(effect, kind):
    """effect_jog_update_3f4f8: both decay at 1.1134 units a ms (0x3FF1D07C84B5DCC6 x the 1 ms
    tick) once the hand is off and the jog stopped; only ROLL clears."""
    f = Frames(effect)
    f.step()
    f.step(0, touch=True)
    f.step(800, touch=True)                            # depth 100
    r = f.step(0, touch=True, dt=200)                  # held still: no decay
    assert r["bits"] == kind | 100
    r = f.step(0, dt=40)                               # off and stopped: 40 ms at 1.1134 a ms
    assert r["acc"] == (100 << 8) - 40 * DECAY_Q8 and r["bits"] == kind | ((100 << 8) - 40 * DECAY_Q8) >> 8
    r = f.step(0, dt=100)                              # to 0: no bits at all
    assert r["bits"] == 0 and r["acc"] == 0
    s0 = r["shown"]
    r = f.step(60)                                     # disarmed: a turn without a new touch is stock's bend
    assert r["bits"] == 0 and (r["shown"] - s0) & 0xFFFF == 60 and r["period"] == 556
    f.set("jog_fx_hold", 1)
    f.step(0, touch=True)
    f.step(800)
    r = f.step(0, dt=100)
    assert r["bits"] == kind | 100                     # HOLD keeps the depth


@needs_toolchain
@pytest.mark.parametrize("effect, held, hold", [(BUBBLE, 0x09E0, 0x09C0), (WAH, 0x0A95, 0x0A80)])
def test_vinyl_mode_scratch_effects_sound_while_held_at_a_fixed_depth(effect, held, hold):
    """build_dsp_fx_word_vinyl_67a8c: BUBBLE 0x0900 and WAH 0x0A00 (the variant bit), 0xE0/0x95
    while the platter is held, 0xC0/0x80 on HOLD; turns set no depth, and the platter is left to
    stock (it brakes and scratches)."""
    f = Frames(effect, vinyl=1)
    f.step()
    r = f.step(60)                                     # untouched: nothing
    assert r["bits"] == 0 and r["shown"] == f.pos and r["period"] == 556
    r = f.step(-200, touch=True)                       # held and scratched: the fixed word
    assert r["bits"] == held and r["acc"] == 0
    assert r["shown"] == f.pos and r["period"] == 556 and r["btn"] & 0x2000    # stock sees the scratch
    r = f.step(0, touch=True, dt=500)
    assert r["bits"] == held
    r = f.step(0)                                      # released: off at once
    assert r["bits"] == 0
    f.set("jog_fx_hold", 1)
    r = f.step(0)                                      # HOLD: on while the track plays
    assert r["bits"] == hold
    r = f.step(30, touch=True)
    assert r["bits"] == held


@needs_toolchain
def test_echo_sounds_while_held_or_on_hold_and_hides_only_the_touched_jog():
    f = Frames(ECHO)

    def call(name, *args):
        cpu = Sh2a(f.mem)
        cpu.r[15] = 0x0DDFFF00
        for i, a in enumerate(args):
            cpu.r[4 + i] = a
        cpu.run(f.sym(name), Sh2a.RET)
        return cpu.r[0]
    s0 = f.step()["shown"]
    assert not call("jog_fx_echo_sounds") and call("jog_fx_led_bits", 250) == 7     # selected: lit
    r = f.step(40, touch=True)
    assert call("jog_fx_echo_sounds") and r["bits"] == 0                             # dsp_echo sends the bits
    assert call("jog_fx_echo_depth") == 40 * GAIN_Q8 >> 8
    f.step(-120, touch=True)
    assert call("jog_fx_echo_depth") == (-80 * GAIN_Q8 >> 8) & 0xFFFFFFFF            # backwards: negative
    r = f.step(120, touch=True)
    assert r["shown"] == s0 and r["period"] == 0 and r["btn"] == 0x0100              # no pitch bend
    assert (call("jog_fx_led_bits", 0), call("jog_fx_led_bits", 250)) == (7, 0)      # sounding: blinks
    r = f.step(30)
    assert not call("jog_fx_echo_sounds") and (r["shown"] - s0) & 0xFFFF == 30       # released: stock bends
    assert r["acc"] == 0
    f.set("jog_fx_hold", 1)
    f.step(80, touch=True)
    assert f.step()["acc"] == 80 * GAIN_Q8                                           # HOLD keeps the depth
    assert call("jog_fx_echo_sounds")
    f.set("jog_fx_running", 0)                                                       # paused
    assert not call("jog_fx_echo_sounds")


@needs_toolchain
def test_the_echo_key_brings_fx_mode_and_takes_it_away_again():
    f = Frames(0)
    f.mem.add(0x0C9D2000, bytes(0x10000))
    for a in (0x0C7F6000, 0x0CE6C000, 0x0CE6D000):
        f.mem.add(a, bytes(0x1000))
    f.mem.add(0x0CE49F00, bytes(0x100))

    def key():
        cpu = Sh2a(f.mem)
        cpu.r[15] = 0x0DDFFF00
        cpu.run(f.sym("jog_fx_echo_key"), Sh2a.RET)
        return tuple(f.mem.read(f.sym(n), 1)[0] for n in ("jog_fx_effect", "ui_jog_fx_armed", "jog_fx_hold"))
    assert key() == (ECHO, 1, 0)
    f.set("jog_fx_hold", 1)
    assert key() == (0, 0, 0)                          # HOLD goes with it
    f.set("ui_jog_fx_armed", 1)                        # FX mode armed by its own combo stays
    f.set("jog_fx_effect", JET)
    assert key() == (ECHO, 1, 0)
    assert key() == (0, 1, 0)


@needs_toolchain
def test_no_jump_when_the_effect_stops():
    f = Frames(JET)
    s0 = f.step()["shown"]
    f.step(0, touch=True)
    for _ in range(5):
        assert f.step(37)["shown"] == s0               # hidden while the effect is armed
    f.set("jog_fx_running", 0)                         # effect off (or the deck paused)
    r = f.step(0)
    assert r["shown"] == s0 and r["bits"] == 0 and r["acc"] == 0
    r = f.step(25)                                     # the stock code sees this turn, and only this
    assert (r["shown"] - s0) & 0xFFFF == 25 and r["period"] == 556 and r["btn"] & 0x8000


@needs_toolchain
@pytest.mark.parametrize("effect", [JET, WAH])
def test_cdj_mode_bends_as_stock_while_the_released_depth_falls(effect):
    """Released and stopped, the jog is stock's again: an untouched turn bends the pitch (the
    stock code sees it) and the depth goes on falling while it does."""
    f = Frames(effect)
    f.step()
    f.step(0, touch=True)
    f.step(800, touch=True)                            # depth 100
    r = f.step(0, dt=8)                                # off and stopped: disarmed, falling
    a0, s0 = r["acc"], r["shown"]
    r = f.step(30, dt=40)                              # the bend
    assert (r["shown"] - s0) & 0xFFFF == 30 and r["period"] == 556 and r["btn"] & 0x8000
    assert r["acc"] == a0 - 40 * DECAY_Q8 and r["bits"] == (0x0100 if effect == JET else 0x0200) | (r["acc"] >> 8)


@needs_toolchain
def test_roll_hides_only_the_touched_jog():
    f = Frames(ROLL)
    f.step()
    r = f.step(24)                                     # untouched: stock bends
    assert r["shown"] == f.pos and r["period"] == 556 and r["acc"] == 0
    s0 = r["shown"]
    r = f.step(24, touch=True)                         # held: the depth, hidden
    assert r["shown"] == s0 and r["period"] == 0 and r["acc"] == 24 * GAIN_Q8


@needs_toolchain
def test_idle_frames_pass_through_unchanged():
    f = Frames(0)
    s0 = f.step()["shown"]
    assert s0 == f.pos
    r = f.step(12, touch=True)
    assert r["shown"] == f.pos and r["period"] == 556 and r["btn"] == 0xE100 and r["bits"] == 0


@needs_toolchain
def test_trans_leaves_the_platter_to_stock_and_sets_no_depth():
    f = Frames(TRANS, vinyl=1)
    f.step()
    r = f.step(80, touch=True)
    assert r["bits"] == 0 and r["acc"] == 0                       # the gate bits come from the send
    assert r["shown"] == f.pos and r["period"] == 556 and r["btn"] & 0x2000
    assert f.mem.read(f.sym("jog_fx_vinyl_on"), 1)[0] == 1


# ---- the BEAT LEDs ----

@needs_toolchain
def test_beat_leds_show_the_selected_effect_blinking_while_it_sounds_and_hold():
    fn = Fn()
    sym = lambda n: payloadbuild.lookup(fn.p.symbols, n)  # noqa: E731

    def leds(effect, w0=0, hold=0, now=0):
        fn.mem.write(sym("jog_fx_effect"), bytes([effect]))
        fn.mem.write(sym("jog_fx_hold"), bytes([hold]))
        fn.mem.write(sym("jog_fx_w0"), struct.pack(">H", w0))
        return fn("jog_fx_led_bits", now)

    assert leds(0) == 0                                           # FX mode, nothing selected: dark
    assert leds(0, hold=1) == 8                                   # BEAT 8: HOLD
    for effect, bit in ((JET, 1), (BUBBLE, 1), (WAH, 2), (TRANS, 4), (ROLL, 4)):
        assert leds(effect) == bit == leds(effect, now=250)       # selected, silent: lit
        assert leds(effect, w0=0x0164, now=100) == bit            # sounding: 250 ms on ...
        assert leds(effect, w0=0x0164, now=300) == 0              # ... 250 ms off
        assert leds(effect, w0=0x0164, hold=1, now=300) == 8      # HOLD stays lit


# ---- ROLL on the interpreter ----

RL_IDLE, RL_START, RL_ROLL, RL_LAND, RL_LANDED = 0, 1, 2, 3, 4


def ref_rate(x):
    """The DSP's ROLL read rate (P:$15B..$178), Q12: 3|x|/256 = e.f, forward 2^e (1 + f),
    backwards 2^-e (1 - f/2)."""
    b = 3 * abs(x)
    e, f = min(b >> 8, 3), b & 255
    return ((256 + f) * 16) << e if x >= 0 else (4096 - 8 * f) >> e


FWD = 0x38                         # forward DSP depth cap (1.66x)


def ref_dsp(d, speed12=4096):
    if d < 0:
        return max(d, -0x80)
    x = min(d, FWD)
    while x > 0 and ref_rate(x) * speed12 > ref_rate(FWD) * 4096:
        x -= 1
    return x


def ref_blocks(tenths, d, x):
    q16 = 1260000 // max(tenths or 1300, 200)
    t = min(ref_rate(d) if d >= 0 else ref_rate(x), 16384)
    return max(4, (q16 * ref_rate(x) // t + 8) >> 4)


class Fn:
    def __init__(self):
        self.p = payloadbuild.build(["jog_fx"], "cdj850")
        self.mem = Memory()
        self.mem.add(0x0DE00020, self.p.blob)
        self.mem.add(0x0DDFF000, bytes(0x1000))

    def __call__(self, name, *args):
        cpu = Sh2a(self.mem)
        cpu.r[15] = 0x0DDFFF00
        for i, a in enumerate(args):
            cpu.r[4 + i] = a & 0xFFFFFFFF
        cpu.run(payloadbuild.lookup(self.p.symbols, name), Sh2a.RET)
        return cpu.r[0] - (1 << 32) if cpu.r[0] >> 31 else cpu.r[0]


@needs_toolchain
def test_roll_rate_matches_the_dsp_measurements():
    """The rates the harness measured on the CDJ-850 program (input fed per output, 120 ms loop):
    0x20 1.377, 0x40 1.751, -0x20 0.815, -0x40 0.627, -0x80 0.377, -0xA0 0.283."""
    fn = Fn()
    for x, measured in ((0, 1.0), (0x20, 1.377), (0x40, 1.751), (-0x20, 0.815), (-0x40, 0.627),
                        (-0x80, 0.377), (-0xA0, 0.283)):
        got = fn("jog_fx_roll_rate", x)
        assert got == ref_rate(x) and abs(got / 4096 - measured) < 0.01, (x, got / 4096, measured)
    for d in range(-255, 256, 5):
        assert fn("jog_fx_roll_rate", d) == ref_rate(d), d


@needs_toolchain
def test_roll_dsp_depth_keeps_the_input_fed():
    fn = Fn()
    for speed in (4096 * 94 // 100, 4096, 4096 * 106 // 100, 4096 * 116 // 100, 8192):
        for d in range(-255, 256, 7):
            x = fn("jog_fx_roll_dsp_depth", d, speed)
            assert x == ref_dsp(d, speed), (d, speed, x)
            if d >= 0:
                assert 0 <= x <= min(d, FWD) and (x == 0 or ref_rate(x) * speed <= ref_rate(FWD) * 4096), (d, speed, x)
            else:
                assert x == max(d, -0x80)
    assert fn("jog_fx_roll_dsp_depth", 255, 4096) == FWD
    assert fn("jog_fx_roll_dsp_depth", 255, 4096 * 116 // 100) < FWD       # +16 %: less rate
    assert fn("jog_fx_roll_dsp_depth", 255, 8192) == 0                     # +100 %: none


@needs_toolchain
@pytest.mark.parametrize("tenths", [0, 900, 1280, 1400, 1800, 9990])
def test_roll_length_follows_the_bpm_and_the_depth(tenths):
    """What is heard repeats quarter / T(d) (T the CDJ-400's rate, at most 4x: 1/16 beat); the
    loop holds that times the DSP's rate, so the DSP's share stays a quarter beat of input."""
    fn = Fn()
    q = 78750 / max(tenths or 1300, 200)                          # a quarter beat, blocks
    prev = None
    for d in range(-255, 256, 5):
        x = ref_dsp(d)
        got = fn("jog_fx_roll_blocks", tenths, d, x)
        assert got == ref_blocks(tenths, d, x), (tenths, d, got)
        heard = got / (ref_rate(x) / 4096)                        # block-times per repeat
        want = q / min(ref_rate(d) if d >= 0 else ref_rate(x), 16384) * 4096
        assert abs(heard - want) <= max(1.0, 0.03 * want) or got == 4, (tenths, d, heard, want)
        assert prev is None or heard <= prev + 1, (tenths, d)     # more depth, shorter
        prev = heard
        if d <= 0 or ref_rate(d) <= ref_rate(x):
            assert abs(got - q) <= 1, (tenths, d, got, q)          # the DSP's part: a quarter beat
    if tenths == 1280:
        assert fn("jog_fx_roll_blocks", 1280, 255, FWD) == round(78750 / 1280 / 4 * ref_rate(FWD) / 4096)


@needs_toolchain
def test_roll_wraps_its_length_and_lands_on_the_shadow():
    """The out hook on the block_loops feeder simulation: from the first block it loops roll_len
    blocks; the release jumps to the counted shadow, the place a plain playback would be."""
    import test_cdj850_block_loops as tb
    d = tb.Deck(tb.const_grid(128.0), mods=("jog_fx",))
    d.records(0, 2000)                                    # a stock loop far ahead: never reached
    sym = lambda n: payloadbuild.lookup(d.p.symbols, "jog_fx_" + n)  # noqa: E731
    u32 = lambda n: d.mem.u32(sym(n))                     # noqa: E731
    d.mem.add(0x0CE6C900, bytes(0x80))                    # word 0, the word-1 speed
    d.mem.put32(0x0CE6C940, 0x080000)
    d.put_pos(700)
    d.mem.put32(sym("roll_len"), 15)
    d.mem.write(sym("roll_phase"), bytes([RL_START]))
    d.block()                                             # the first block: start = here
    start = u32("roll_start")
    assert d.mem.read(sym("roll_phase"), 1)[0] == RL_ROLL and start == d.pos()
    seen = []
    for _ in range(100):
        d.block()
        seen.append(d.pos())
    assert d.stock_wraps == 0
    assert min(seen) == start and max(seen) < start + 15, (start, min(seen), max(seen))
    assert u32("roll_wraps") == 100 // 15
    d.mem.put32(sym("roll_len"), 4)                       # the jog turned: the next wrap is shorter
    for _ in range(40):
        d.block()
    assert start <= d.pos() < start + 15
    d.mem.write(sym("roll_phase"), bytes([RL_LAND]))
    d.block()
    assert d.mem.read(sym("roll_phase"), 1)[0] == RL_LANDED
    assert u32("roll_lands") == 1 and u32("roll_misses") == 0
    assert d.pos() == start + 100 + 40 + 1 == u32("roll_shadow"), (d.pos(), start, u32("roll_shadow"))
    p0 = d.pos()
    for _ in range(10):                                   # LANDED: still no stock wrap until RELOOP
        d.block()
    assert d.pos() == p0 + 10 and d.stock_wraps == 0
    d.mem.write(sym("roll_phase"), bytes([RL_IDLE]))      # not ROLL: the next hook / stock decides
    d.records(0, 0)
    d.block()
    assert d.stock_wraps == 1


@needs_toolchain
@pytest.mark.parametrize("speed", [0x080000, 0x088000, 0x480000])
def test_a_rated_roll_lands_on_the_clocks_shadow(speed):
    """With a DSP rate the blocks go by r times as fast, so the counted shadow would run ahead
    (or behind): the landing is the 1 ms tick's, 21/40 blocks a ms times the word-1 speed (bit 22,
    Master Tempo, ignored)."""
    import test_cdj850_block_loops as tb
    d = tb.Deck(tb.const_grid(128.0), mods=("jog_fx",))
    d.records(0, 2000)
    d.mem.add(0x0CE6C900, bytes(0x80))
    d.mem.put32(0x0CE6C940, speed)
    sym = lambda n: payloadbuild.lookup(d.p.symbols, "jog_fx_" + n)  # noqa: E731
    u32 = lambda n: d.mem.u32(sym(n))                     # noqa: E731
    d.put_pos(700)
    d.mem.put32(sym("roll_len"), 30)
    d.mem.write(sym("roll_phase"), bytes([RL_START]))
    d.block()
    start, t0 = u32("roll_start"), d.mem.u32(tb.TICK)
    d.mem.write(sym("roll_rated"), b"\x01")
    for _ in range(175):                                  # 1.75x: 175 blocks of input in 100 block-times
        d.block()
    d.mem.put32(tb.TICK, t0 + 190)                         # 100 block-times of the clock (1.9 ms each)
    d.mem.write(sym("roll_phase"), bytes([RL_LAND]))
    d.block()
    sp = (speed & 0x3FFFFF) >> 7
    want = start + ((192 * 21 // 40) * sp + 2048) // 4096   # the landing block adds its 2 ms
    assert u32("roll_tshadow") == want == u32("roll_last_to") == d.pos(), (u32("roll_tshadow"), want, d.pos())
    assert u32("roll_shadow") == start + 176                # the count went on, for the record


# ---- live ----

PLAY_FRAME, STATE_USB = 0x0C7F647C, 0x0CE6D25F     # play frame: 75 a second
GUEST_MS = 0x0CE49F54                                # the deck's 1 ms tick counter
LEDS_B7 = 0x0C9D0AEB                                 # staged TX page 2 byte 7: BEAT 1/2/4/8 LEDs
JOG_MODE_VINYL = 0x0CE6D0DE
MASTER_TEMPO, SPEED = 0x0CE6D0E0, 0x0CE6C940                # word 1: 0x080000 = 1x, bit 22 Master Tempo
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
        time.sleep(0.3)
        out["w0_bubble_idle"] = d.rh(WORD0)                             # not held: no effect
        out["leds_idle"] = (d.rb(sym("jog_fx_leds_shown")), d.rw(sym("jog_fx_led_passes")),
                            [d.rb(LEDS_B7) & 0xF for _ in range(8)])
        # held and scratched: BUBBLE at its fixed depth, the stock brake stops the track
        d.hold("jog_touch")
        time.sleep(0.3)
        out["w0_bubble_held"] = d.rh(WORD0)
        f0, ms0 = d.rw(PLAY_FRAME), d.rw(GUEST_MS)
        time.sleep(1.0)
        out["play_while_touched"] = (d.rw(PLAY_FRAME) - f0, d.rw(GUEST_MS) - ms0, d.rb(STATE_USB))
        lit = []
        for _ in range(40):                                             # 1.2 s: about five blinks
            lit.append(d.rb(sym("jog_fx_leds_shown")))
            time.sleep(0.03)
        out["leds_held"] = lit
        jog.turn(240)
        out["w0_turn"] = d.rh(WORD0)
        d.release("jog_touch")
        out["w0_released"] = _wait(lambda: (d.rh(WORD0) & 0x1BFF) == 0 and d.rh(WORD0) | 0x10000, 10) & 0xFFFF
        # WAH (VINYL): fixed 0x95 while held, 0x80 on HOLD
        d.key("beat_2", dur=120)
        out["effect2"] = _wait(lambda: d.rb(sym("jog_fx_effect")) == WAH and WAH, 10)
        d.hold("jog_touch")
        time.sleep(0.3)
        jog.turn(-160)
        out["w0_wah"] = d.rh(WORD0)
        d.key("beat_8", dur=120)
        time.sleep(0.6)
        d.release("jog_touch")
        time.sleep(1.0)
        out["w0_hold"] = d.rh(WORD0)
        out["hold"] = d.rb(sym("jog_fx_hold"))
        out["leds_hold"] = sorted({d.rb(sym("jog_fx_leds_shown")) for _ in range(20) if not time.sleep(0.03)})
        d.key("beat_8", dur=120)                                        # HOLD off: the effect stops
        out["w0_hold_off"] = _wait(lambda: d.rb(sym("jog_fx_hold")) == 0 and (d.rh(WORD0) & 0x1BFF) == 0
                                   and d.rh(WORD0) | 0x10000, 10) & 0xFFFF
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
        out["leds_none"] = [d.rb(LEDS_B7) & 0xF for _ in range(8)]       # FX mode, no effect: dark
        out["flashes"] = d.rw(sym("c850_ui_flashes"))
        d.release("jog_touch")
        time.sleep(0.5)
        out["w0_after_brake"] = d.rh(WORD0)       # stock's own bits after the stock brake, before TRANS
        # TRANS (BEAT 4, VINYL jog mode): no gate until the platter is held
        d.key("beat_4", dur=120)
        out["effect4"] = _wait(lambda: d.rb(sym("jog_fx_effect")) == TRANS and TRANS, 10)
        time.sleep(0.5)
        out["trans_idle"] = [d.rh(WORD0) for _ in range(5)]
        d.hold("jog_touch")
        time.sleep(0.3)
        e0, s0, ms0 = d.rw(sym("jog_fx_trans_edges")), d.rw(sym("jog_fx_sends")), d.rw(GUEST_MS)
        f0 = d.rw(PLAY_FRAME)
        words = []
        for _ in range(40):
            words.append(d.rh(WORD0))
            time.sleep(0.03)
        out["trans_words"] = words
        out["trans_touched"] = (d.rw(PLAY_FRAME) - f0, d.rw(GUEST_MS) - ms0, d.rb(STATE_USB))
        out["trans_rate"] = (d.rw(sym("jog_fx_trans_edges")) - e0, d.rw(sym("jog_fx_sends")) - s0,
                             d.rw(GUEST_MS) - ms0)
        # HOLD on, then release: the same free clock goes on
        d.key("beat_8", dur=120)
        time.sleep(0.4)
        d.release("jog_touch")
        time.sleep(0.4)
        e0, ms0 = d.rw(sym("jog_fx_trans_edges")), d.rw(GUEST_MS)
        hw = []
        for _ in range(40):
            hw.append(d.rh(WORD0))
            time.sleep(0.03)
        out["trans_hold_words"] = hw
        out["trans_hold_rate"] = (d.rw(sym("jog_fx_trans_edges")) - e0, d.rw(GUEST_MS) - ms0)
        d.key("beat_8", dur=120)                                        # HOLD off: the gate stops
        _wait(lambda: d.rb(sym("jog_fx_hold")) == 0 and 1, 10)
        time.sleep(0.5)
        out["w0_trans_released"] = d.rh(WORD0)
        # CDJ jog mode: TRANS becomes ROLL (the CDJ-400's shared key)
        d.key("vinyl", dur=120)
        out["vinyl_cdj"] = _wait(lambda: d.rb(JOG_MODE_VINYL) == 0 and 1, 10) and d.rb(JOG_MODE_VINYL)
        out["effect5"] = _wait(lambda: d.rb(sym("jog_fx_effect")) == ROLL and ROLL, 10)
        # ROLL: the touch loops a quarter beat, release lands on the shadow
        d.key("master_tempo", dur=120)                   # ROLL plays without it, and puts it back
        out["mt_on"] = _wait(lambda: d.rb(MASTER_TEMPO) == 1 and d.rw(SPEED) & 0x400000 and 1, 10)
        time.sleep(0.5)
        f_before, ms_before = d.rw(PLAY_FRAME), d.rw(GUEST_MS)
        rs = lambda n: d.rw(sym("jog_fx_roll_" + n))  # noqa: E731
        out["roll_len0"] = rs("len")
        d.hold("jog_touch")
        out["roll_started"] = _wait(lambda: d.rw(sym("jog_fx_rolls")) == 1 and 1, 10)
        time.sleep(1.5)
        out["roll_state"] = d.rb(STATE_USB)
        out["roll_held"] = (rs("wraps"), rs("isr"), rs("start"), rs("shadow"), d.rw(GUEST_MS))
        out["w0_roll0"] = d.rh(WORD0)
        i0, m0 = rs("isr"), d.rw(GUEST_MS)
        time.sleep(0.6)
        out["roll_rate0"] = (rs("isr") - i0, d.rw(GUEST_MS) - m0)
        jog.turn(128, steps=2)                           # depth 16: the DSP alone, 1.19x
        time.sleep(0.4)
        i1, m1 = rs("isr"), d.rw(GUEST_MS)
        time.sleep(0.8)
        out["roll_rate1"] = (rs("isr") - i1, d.rw(GUEST_MS) - m1)
        out["w0_roll1"], out["roll_len_small"] = d.rh(WORD0), rs("len")
        jog.turn(1072, steps=4)                         # depth 150: past the cap, the loop shortens
        time.sleep(0.6)
        out["roll_len1"] = rs("len")
        w1 = rs("wraps")
        time.sleep(0.6)
        out["roll_wraps_short"] = (rs("wraps") - w1, rs("len"))
        out["w0_roll"] = d.rh(WORD0)
        out["roll_dsp"] = d.rh(sym("jog_fx_roll_dsp"))
        out["mt_clears"] = rs("mt_clears")
        out["speed_rolling"] = d.rw(SPEED)
        d.release("jog_touch")
        out["roll_landed"] = _wait(lambda: rs("lands") + rs("misses") and d.rb(STATE_USB) == 3 and 1, 10)
        time.sleep(0.5)
        out["roll_end"] = {n: rs(n) for n in ("lands", "misses", "aborts", "shadow", "last_to", "len")}
        out["roll_end"]["phase"] = d.rb(sym("jog_fx_roll_phase"))
        out["roll_end"]["state"] = d.rb(STATE_USB)
        out["roll_end"]["loop"] = d.rb(0x0CE6D0ED)
        out["roll_end"]["rolls"] = d.rw(sym("jog_fx_rolls"))
        out["roll_end"]["tenths"] = d.rh(0x0C9D23EC)
        out["roll_end"]["rated"] = d.rb(sym("jog_fx_roll_rated"))
        out["roll_end"]["tshadow"] = rs("tshadow")
        out["roll_end"]["w0"] = d.rh(WORD0)
        out["roll_end"]["speed"] = d.rw(SPEED)
        out["roll_slip"] = (d.rw(PLAY_FRAME) - f_before, d.rw(GUEST_MS) - ms_before)
        out["roll_end"]["acc"] = d.rw(sym("jog_fx_acc"))
        # CDJ mode JET: the touch engages, the depth follows the jog and decays on release
        d.key("beat_1", dur=120)
        out["effect6"] = _wait(lambda: d.rb(sym("jog_fx_effect")) == JET and JET, 10)
        d.hold("jog_touch")
        time.sleep(0.3)
        jog.turn(200)
        out["w0_jet"] = d.rh(WORD0)
        d.release("jog_touch")
        out["w0_jet_decayed"] = _wait(lambda: (d.rh(WORD0) & 0x1BFF) == 0 and d.rh(WORD0) | 0x10000, 10) & 0xFFFF
        # VINYL jog mode: JET becomes BUBBLE
        d.key("vinyl", dur=120)
        out["vinyl_back"] = _wait(lambda: d.rb(JOG_MODE_VINYL) == 1 and 1, 10)
        out["effect7"] = _wait(lambda: d.rb(sym("jog_fx_effect")) == BUBBLE and BUBBLE, 10)
        # HOLD on, then FX mode off: HOLD goes with it
        d.key("beat_8", dur=120)
        out["hold_before_disarm"] = _wait(lambda: d.rb(sym("jog_fx_hold")) == 1 and 1, 10)
        d.hold("beat_select")
        time.sleep(0.4)
        d.key("vinyl", dur=120)
        time.sleep(0.6)
        d.release("beat_select")
        out["hold_after_disarm"] = (_wait(lambda: d.rb(sym("jog_fx_hold")) == 0 and 1, 10), d.rb(sym("jog_fx_hold")))
        out["effect_after_disarm"] = d.rb(sym("jog_fx_effect"))
    return out


def _experimental_names():
    """Every patch of the browser patcher's Experimental build (jog_fx is in it)."""
    sys.path.insert(0, str(ROOT))
    import patcher
    names = list(dict.fromkeys(n for key in patcher.BUILDS["experimental"]["mods"] for n in patcher.MODS[key]))
    assert set(MODS) <= set(names)
    return names


@needs_main
@needs_toolchain
def test_experimental_build_applies_with_jog_fx():
    names = patch_main.with_loader(_experimental_names(), "cdj850")
    report = {}
    patch_main.patch(MAIN.read_bytes(), names, "cdj850", report)
    assert all(report.get(n, (None,))[0] in ("applied", "present") for n in names), {
        n: report.get(n) for n in names if report.get(n, (None,))[0] not in ("applied", "present")}


@needs_main
@needs_toolchain
@pytest.mark.skipif(not FLASH.is_file(), reason="extract/cdj850/flash_cdj850.bin is not present (needs CDJ_EMULATOR)")
@pytest.mark.parametrize("build", ["jog_fx", "experimental"])
def test_live_bubble_wah_trans_and_roll_from_the_jog(tmp_path, build):
    """The same drive on jog_fx alone and on the patcher's Experimental build (hot cues, slip
    mode, quantize, beat_jump and the rest beside it)."""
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
    names = MODS if build == "jog_fx" else _experimental_names()
    flash.write_bytes(patch_main.patch_flash(FLASH.read_bytes(), names, "cdj850"))
    syms = payloadbuild.build(patch_main.payload_folders(names, "cdj850"), "cdj850").symbols
    r = drive(stick, flash, syms)
    print("jog_fx live (%s):" % build, r)
    assert r["calls"] > 0
    assert r["vinyl"] == 1 and r["vinyl_after_arm"] == 1          # BEAT SELECT + VINYL did not toggle the jog mode
    assert r["effect1"] == BUBBLE and r["state_after_beat1"] == 3
    assert r["w0_bubble_idle"] & 0x1BFF == 0, hex(r["w0_bubble_idle"])  # VINYL: only while held
    shown, passes, staged = r["leds_idle"]
    assert passes > 0 and shown == 1 and staged.count(1) >= 6, r["leds_idle"]   # BEAT 1 lit, rest dark
    lit = r["leds_held"]
    assert set(lit) == {0, 1} and 10 <= lit.count(1) <= 30, lit     # BUBBLE sounds: BEAT 1 blinks
    # BUBBLE at the CDJ-400's fixed held depth, unmoved by the scratch
    assert r["w0_bubble_held"] & 0x1BFF == 0x09E0 and r["w0_turn"] & 0x1BFF == 0x09E0, (
        hex(r["w0_bubble_held"]), hex(r["w0_turn"]))
    frames, ms, st = r["play_while_touched"]
    assert st == 3 and ms > 500 and frames * 1000 / ms < 0.25 * 75, (frames, ms, st)  # the stock brake
    assert r["w0_released"] & 0x1BFF == 0, hex(r["w0_released"])   # off as soon as the platter is free
    assert r["effect2"] == WAH
    assert r["w0_wah"] & 0x1BFF == 0x0A95, hex(r["w0_wah"])          # VINYL WAH, held
    assert r["hold"] == 1 and r["w0_hold"] & 0x1BFF == 0x0A80, hex(r["w0_hold"])  # on HOLD
    assert r["leds_hold"] == [8, 10], r["leds_hold"]                # HOLD lit, WAH blinking
    assert r["w0_hold_off"] & 0x1BFF == 0, hex(r["w0_hold_off"])
    assert r["effect_off"] == 0 and r["w0_off"] & 0x5BFF == 0, hex(r["w0_off"])
    assert r["state_end"] == 3
    frames, ms = r["play_touched_stock"]
    assert ms > 500 and frames * 1000 / ms < 0.25 * 75, (frames, ms)   # stock: touching the top stops the track
    assert r["flashes"] >= 5
    assert r["leds_none"].count(0) >= 6, r["leds_none"]
    # TRANS
    assert r["effect4"] == TRANS
    assert all(w & 0x4BFF == 0 for w in r["trans_idle"]), [hex(w) for w in r["trans_idle"]]
    words = r["trans_words"]
    assert all(w & 0x0B00 == 0x0800 and w & 0x10FF == 0 for w in words), [hex(w) for w in words]
    muted = sum(1 for w in words if w & 0x4000)
    assert 8 <= muted <= 32, [hex(w) for w in words]               # both phases seen, about half each
    frames, ms, st = r["trans_touched"]
    assert st == 3 and ms > 500 and frames * 1000 / ms < 0.25 * 75, (frames, ms, st)  # the stock brake
    edges, sends, ms = r["trans_rate"]
    print("jog_fx live: %d runtime SHI sends in %d ms (%.2f ms apart), %d gate edges" % (sends, ms, ms / max(sends, 1), edges))
    assert sends * 10 >= ms                                         # at least every 10 ms
    assert 0.7 < edges * JF_FREE_MS / ms < 1.2, (edges, ms)         # 48 ms phases
    hw = r["trans_hold_words"]                                      # on HOLD, the platter free
    assert all(w & 0x0B00 == 0x0800 and w & 0x10FF == 0 for w in hw), [hex(w) for w in hw]
    assert 8 <= sum(1 for w in hw if w & 0x4000) <= 32, [hex(w) for w in hw]
    edges, ms = r["trans_hold_rate"]
    assert 0.7 < edges * JF_FREE_MS / ms < 1.2, (edges, ms)         # still 48 ms phases, no BPM
    assert r["w0_trans_released"] & 0x4BFF == 0, hex(r["w0_trans_released"])
    # the mod's writes keep stock's bits 15 and 10 as they were (after the brake stock leaves bit 15 clear)
    keep = r["w0_after_brake"] & 0x8400
    assert all(w & 0x8400 == keep for w in words + hw) and r["w0_trans_released"] & 0x8400 == keep
    # ROLL
    assert r["vinyl_cdj"] == 0 and r["effect5"] == ROLL
    assert r["roll_len0"] == 61                                     # 130.0 BPM, no grid: 78750/1300/4
    assert r["roll_started"] == 1 and r["roll_state"] == 4          # BEAT 1 started the stock loop
    wraps, isr, start, shadow, _ = r["roll_held"]
    # about 9 wraps a second; the shadow counts every block after the first (separate reads: the
    # ISR can run between them)
    assert wraps >= 8 and abs((shadow - start) - (isr - 1)) <= 4, r["roll_held"]
    assert r["roll_len1"] == ref_blocks(0, 150, FWD), r["roll_len1"]  # turned forward: shorter
    n, ln = r["roll_wraps_short"]
    assert n >= 3 and ln == r["roll_len1"], r["roll_wraps_short"]   # the shorter length is what wraps
    assert r["mt_on"] == 1
    assert r["w0_roll0"] & 0x1BFF == 0x0300, hex(r["w0_roll0"])     # ROLL at depth 0: plays as is
    n, ms = r["roll_rate0"]
    assert 0.85 < n / ms / 0.525 < 1.15, r["roll_rate0"]           # one block of input per block-time
    assert r["w0_roll1"] & 0x1BFF == 0x0310 and r["roll_len_small"] == 61, (hex(r["w0_roll1"]), r["roll_len_small"])
    n, ms = r["roll_rate1"]
    assert 1.1 < n / ms / 0.525 < 1.28, r["roll_rate1"]            # the DSP takes in 1.19x of input
    # at depth 150 the DSP plays its cap (the emulator's feed keeps up to about 1.25x only, so it
    # starves there; the deck's SSI feeds about 1.8x) and the loop shortens for the rest
    assert r["roll_dsp"] == FWD and r["w0_roll"] & 0x1BFF == 0x0300 | FWD, (r["roll_dsp"], hex(r["w0_roll"]))
    assert r["mt_clears"] > 0 and r["speed_rolling"] & 0x400000      # cleared only for the sends
    e = r["roll_end"]
    assert r["roll_landed"] == 1 and e["lands"] == 1 and e["misses"] == 0 and e["aborts"] == 0, e
    assert e["phase"] == RL_IDLE and e["state"] == 3 and e["loop"] == 0, e
    assert e["rolls"] == 1
    assert e["rated"] == 1 and e["last_to"] == e["tshadow"], e      # landed on the clock's shadow
    assert e["w0"] & 0x1BFF == 0 and e["speed"] & 0x400000, e       # ROLL bits gone, Master Tempo kept
    frames, ms = r["roll_slip"]
    assert abs(frames - ms * 75 / 1000) < 8, r["roll_slip"]         # as if the roll never happened
    # CDJ mode JET, then back to VINYL: JET becomes BUBBLE
    assert r["effect6"] == JET
    w = r["w0_jet"]
    assert w & 0x1B00 == 0x0100 and 0 < w & 0xFF, hex(w)           # JET, forward, some depth
    assert r["w0_jet_decayed"] & 0x1BFF == 0, hex(r["w0_jet_decayed"])
    assert r["vinyl_back"] == 1 and r["effect7"] == BUBBLE
    assert r["hold_before_disarm"] == 1 and r["hold_after_disarm"] == (1, 0) and r["effect_after_disarm"] == 0
