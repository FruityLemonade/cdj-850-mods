# SPDX-License-Identifier: GPL-2.0-or-later
"""dsp_echo: the listing and its blob, the patch, MAIN's tempo-synced delay and the sound the DSP program makes."""
import array
import os
from pathlib import Path
import shutil
import socket
import struct
import subprocess
import sys
import time

import pytest

ROOT = Path(__file__).resolve().parent.parent
from emu import EMU, _build_fat16_usb_image, qemu_eb  # noqa: E402
sys.path.insert(0, str(ROOT / "mods"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT / "mods" / "dsp_echo" / "cdj850"))
sys.path.insert(0, str(ROOT / "vendor" / "scripts" / "firmware"))

import dsppatch
import make_bin
import patch_main
import payloadbuild
import validate
from sh2a import Memory, Sh2a

SITE, BASE = 0x0895, 0x0080


def _blob():
    s1 = [0x300013, 0x04D03F, 0, 0, 0, 0, 0, 0x0AF080, 0xFF0000]
    s2 = [0] * 10 + [0x0AF080, 0xFF0000]
    s3 = [0] * 10 + [0x0AF080, 0xFF0000]
    s4 = [0] * 0x0EF0
    s4[0], s4[1] = 0x0AF080, 0x000102
    s4[SITE] = 0x4E5813
    out = []
    for words in (s1, s2, s3, s4):
        out.append(len(words).to_bytes(3, "big") + (0).to_bytes(3, "big"))
        out.extend(w.to_bytes(3, "big") for w in words)
    blob = b"".join(out)
    return dsppatch.DspShiProfile(head=(9, 0, 0x300013, 0x04D03F), length=len(blob),
                                  seg_count=4, free=(0x0080, 0x00FE)), blob


def test_bin_matches_listing():
    assert make_bin.build() == open(make_bin.BIN, "rb").read()


def test_routine_fits_and_ends_with_the_replaced_instruction():
    org, words = make_bin.parse(open(make_bin.SRC).read())
    assert org == BASE and BASE + len(words) <= 0x00FE
    assert words[-2:] == [0x4E5813, 0x00000C]          # CLR a y0,y:(r0)+ ; RTS
    # echo off: the gates jump to the counter reset, which only restores the registers
    off = words.index(0xFFF800) - 1
    assert words[off:off + 4] == [0x56F400, 0xFFF800, 0x547000, 0x001005]
    assert words[off + 5:off + 11] == [0x0A22E8, org + off, 0x0A22E9, org + off, 0x0A22EB, org + off]
    assert words[off + 4] == 0x0C0000 | org + len(words) - 8


def test_patch_applies_once_and_validates():
    profile, blob = _blob()
    image = b"\xAA" * 0x40 + blob + b"\xBB" * 0x40
    mod = patch_main.DSP_SETS["cdj850"].mods["dspecho"]
    bp = lambda n: patch_main.dsp_blob_path(n, "cdj850")
    report, spans = {}, {}
    patched = dsppatch.patch(profile, image, {"dspecho": mod}, ["dspecho"],
                             report=report, spans=spans, blob_path=bp)
    assert report == {"dspecho": ("applied", "")}

    segs = dsppatch.shi_segments(blob, 4)
    data = 0x40 + segs[3][3]
    word = lambda img, i: int.from_bytes(img[data + 3 * i:data + 3 * i + 3], "big")
    assert word(patched, SITE) == 0x0D0080             # JSR $0080
    assert word(patched, BASE) == 0x647000             # first word of the routine

    rep = validate.Report()
    flat = validate.check_writes("main", image, patched, patch_main.PATCH_SETS["cdj850"].profile,
                                 spans, rep, dsp=(0x40, 0x40 + len(blob)))
    validate.check_dsp_writes(image, flat, profile, 0x40, rep, out_img=patched)
    assert not rep.failed, rep.text()

    report2 = {}
    again = dsppatch.patch(profile, patched, {"dspecho": mod}, ["dspecho"],
                           report=report2, blob_path=bp)
    assert report2 == {"dspecho": ("present", "")} and again == patched


def test_patch_refuses_other_firmware_word():
    profile, blob = _blob()
    segs = dsppatch.shi_segments(blob, 4)
    img = bytearray(blob)
    off = segs[3][3] + 3 * SITE
    img[off:off + 3] = (0x123456).to_bytes(3, "big")
    report = {}
    dsppatch.patch(profile, bytes(img), {"dspecho": patch_main.DSP_SETS["cdj850"].mods["dspecho"]},
                   ["dspecho"], report=report,
                   blob_path=lambda n: patch_main.dsp_blob_path(n, "cdj850"))
    assert report["dspecho"][0] != "applied"


# ---- the MAIN side: the delay for the tempo, on the runtime SHI send ----

WORD0, BPM_TENTHS, PITCH = 0x0CE6C938, 0x0C9D23EC, 0x0CE6CA50
VINYL = 0x0CE6D0DE
TICK = 0x0CE49F54
STATE_USB, RX_BTN = 0x0CE6D25F, 0x0CE6C960 + 13
JOG_FX = ["jog_fx_keys", "jog_fx_unpack", "jog_fx_send", "jog_fx_tick", "jog_fx_roll", "jog_fx_flash", "jog_fx_leds"]
REVERSE = 0x0C7F666C
MODS = ["dspecho", "dsp_echo_send", "dsp_echo_now1", "dsp_echo_now2", "dsp_echo_keys", "dsp_echo_flash"]
needs_toolchain = pytest.mark.skipif(not payloadbuild.have_toolchain(), reason="sh-elf toolchain not installed")
MAIN = EMU / "extract" / "cdj850" / "main_unpacked.bin"
needs_main = pytest.mark.skipif(not MAIN.is_file(), reason="extract/cdj850/main_unpacked.bin is not present (needs CDJ_EMULATOR)")


def _frames(bpm, pitch=0.0):
    """Half a beat at the pitched tempo in frames, halved until it fits the DSP's buffer."""
    f = 60 / (bpm * (1 + pitch / 100)) / 2 * 44100
    while f > 16380:
        f /= 2
    return f


class Send:
    """The payload in interpreter memory, with a stand-in for the stock builder that returns r4."""

    def __init__(self, mods=("dsp_echo",)):
        self.mods = mods
        self.p = payloadbuild.build(list(mods), "cdj850")
        self.mem = Memory()
        self.mem.add(0x0DE00020, self.p.blob)
        self.mem.add(0x0DDFF000, bytes(0x1000))
        self.mem.add(0x0C005D54, struct.pack(">HH", 0x000B, 0x6043))     # rts; mov r4,r0
        for f in (0x0C0C688A, 0x0C0C6894):                                 # IRQ mask get / set
            self.mem.add(f, struct.pack(">HH", 0x000B, 0x0009))
        self.mem.add(0x0C9D2000, bytes(0x1000))
        self.mem.add(0x0CE6C000, bytes(0x1000))
        self.mem.add(0x0CE6D000, bytes(0x1000))                            # CDJ jog mode, all else 0
        self.mem.write(0x0CE6D252, b"\2")                                  # source: USB
        self.mem.add(0x0C7F6000, bytes(0x1000))
        self.mem.add(0x0CE49F00, bytes(0x100))

    def sym(self, name):
        return payloadbuild.lookup(self.p.symbols, name)

    def call(self, name, *args):
        cpu = Sh2a(self.mem)
        cpu.r[15] = 0x0DDFFF00
        for i, a in enumerate(args):
            cpu.r[4 + i] = a & 0xFFFFFFFF
        cpu.run(self.sym(name), Sh2a.RET)
        return cpu.r[0]

    def u16(self, addr, value):
        self.mem.write(addr, struct.pack(">H", value & 0xFFFF))

    def send(self):
        assert self.call("c850_shi_send", 0x1234, 2, 3, 4) == 0x1234     # the builder ran, r4 unchanged
        return struct.unpack(">H", self.mem.read(WORD0, 2))[0]

    def combo(self):
        """BEAT SELECT + REV, past the key filter."""
        self.call("jog_fx_echo_key")

    def touch(self, v, state=3):
        """The deck in `state` and a panel frame with the jog touched or not (jog_fx: through its own unpack)."""
        self.mem.write(STATE_USB, bytes([state]))
        if "jog_fx" in self.mods:
            for n, b in (("jog_fx_running", state == 3), ("jog_fx_touched", v)):
                self.mem.write(self.sym(n), bytes([b]))
        else:
            self.mem.write(RX_BTN, bytes([0x20 * v]))

    def on(self, v):
        self.touch(v)
        if v:
            self.combo()


def _decode(lo, hi, fb=0x40 | 32):
    assert lo & 0xC0 == 0x80 and hi & 0xC0 == 0xC0 and fb & 0xC0 == 0x40
    return ((hi & 63) << 6 | lo & 63) * 4


@needs_toolchain
def test_delay_is_half_a_pitched_beat():
    s = Send()
    for bpm in (60.0, 80.7, 80.8, 81.0, 100.0, 128.0, 174.5, 200.0, 999.0):
        for pitch in (-16.0, -6.0, 0.0, 0.02, 6.0, 16.0, 100.0):
            got = 4 * s.call("dsp_echo_delay_units", round(bpm * 10), round(pitch * 100))
            want = _frames(bpm, pitch)
            if abs(want - 16380) < 8 or abs(want - 8190) < 8:
                continue                                                  # either side of a halving
            assert abs(got - want) <= 3, (bpm, pitch, got, want)
    assert abs(4 * s.call("dsp_echo_delay_units", 0, 0) - _frames(130.0)) <= 2
    for t, p in ((1280, -10000), (1280, -9990), (0, -10000), (9990, 10000)):
        assert 0 < s.call("dsp_echo_delay_units", t, p) <= 4095


@needs_toolchain
@pytest.mark.parametrize("mods", [("dsp_echo",), ("dsp_echo", "jog_fx")])
def test_sends_carry_the_delay_and_the_feedback_and_follow_the_tempo(mods):
    s = Send(mods)
    s.u16(BPM_TENTHS, 1280)
    s.u16(WORD0, 0x8400)
    assert s.send() == 0x8400                                             # off at boot: stock's word
    s.on(1)
    a, b, f, c = s.send(), s.send(), s.send(), s.send()
    assert (a | b | f) & 0xFF00 == 0x8400                                 # HOLD and reverse kept
    assert abs(_decode(a, b, f) - _frames(128.0)) <= 2 and c == a and f & 63 == 32
    s.u16(PITCH, 600)                                                     # between them:
    s.mem.put32(TICK, 200)
    assert (s.send(), s.send()) == (b, f)                                 # the three stay whole
    assert (s.send(), s.send(), s.send()) == (a, b, f)                    # a moving fader: four times a second
    s.mem.put32(TICK, 250)
    assert abs(_decode(s.send(), s.send(), s.send()) - _frames(128.0, 6.0)) <= 2


@needs_toolchain
def test_turning_the_jog_shapes_the_echo():
    s = Send(("dsp_echo", "jog_fx"))
    s.u16(BPM_TENTHS, 1280)
    s.on(1)

    def at(depth):
        s.mem.put32(s.sym("jog_fx_acc"), depth * 256 & 0xFFFFFFFF)
        lo, hi, fb = s.send(), s.send(), s.send()
        return _frames(128.0) / _decode(lo, hi, fb), fb & 63
    got = [at(d) for d in (0, 40, 60, 130, 200, 255)]
    assert all(abs(r - want) < 0.02 for (r, _), want in zip(got, (1, 1, 2, 4, 8, 8))), got   # always on the beat
    fb = [f for _, f in got]
    assert fb == sorted(fb) and fb[0] == fb[1] == 32 and fb[-1] == 48
    back = [at(-d) for d in (0, 60, 130, 255)]
    assert all(abs(r - 1) < 0.02 for r, _ in back)                        # backwards: the same time, rings longer
    fb = [f for _, f in back]
    assert fb == sorted(set(fb)) and fb[0] == 32 and fb[-1] == 51


@needs_toolchain
@pytest.mark.parametrize("mods", [("dsp_echo",), ("dsp_echo", "jog_fx")])
def test_it_sounds_while_touched_and_rings_out_after(mods):
    s = Send(mods)
    now = [1000]

    def later(ms):
        now[0] += ms
        s.mem.put32(TICK, now[0])
    later(0)
    s.touch(1)
    assert s.send() == 0                                                  # not armed
    s.combo()
    for release in (lambda: s.touch(0), lambda: s.touch(1, state=5), s.combo):     # let go, pause, disarm
        s.touch(1)
        assert s.send() & 0xC0 == 0x80
        release()
        assert (s.send() & 0xC0, s.send() & 0xC0) == (0xC0, 0x40)         # the values are finished first
        assert s.send() == 0x20                                           # then the repeats ring out
        ms = s.mem.u32(s.sym("dsp_echo_tail_len"))
        assert abs(ms - 10 * _frames(130.0) / 44.1) < 10                  # 0.5 a repeat: 10 repeats for 60 dB
        later(ms - 20)
        assert s.send() == 0x20
        later(40)
        assert s.send() == 0
        later(500)
        assert s.send() == 0
    s.touch(1)
    assert s.send() == 0                                                  # it was disarmed
    s.combo()
    s.send(), s.send(), s.send()
    s.touch(0)
    assert s.send() == 0x20
    s.touch(1)
    assert s.send() & 0xC0 == 0x80                                        # touched again in the tail
    s.send(), s.send()
    if "jog_fx" in mods:
        s.mem.write(s.sym("jog_fx_hold"), b"\1")
        s.touch(0)
        assert s.send() & 0xC0 == 0x80                                    # HOLD keeps it
        s.send(), s.send()
        s.mem.write(s.sym("jog_fx_hold"), b"\0")
        assert s.send() == 0x20
    s.touch(0)
    assert s.send() == 0x20
    s.u16(WORD0, 0x0164)                                                  # another effect cuts the tail
    assert s.send() == 0x0164
    s.u16(WORD0, 0)
    assert s.send() == 0


@needs_toolchain
@pytest.mark.parametrize("feedback", [32, 38, 45, 48, 51])
def test_tail_length_is_60_db(feedback):
    import math
    want = math.log(1000) / math.log(64 / feedback) * 4000 * 4 / 44.1
    assert abs(Send().call("dsp_echo_tail_ms", 4000, feedback) - want) < 400


@needs_toolchain
def test_vinyl_jog_mode_switches_it_off():
    s = Send()
    s.on(1)
    s.send(), s.send(), s.send()
    s.mem.write(VINYL, b"\1")
    assert s.send() == 0x20                                               # rings out
    s.mem.write(VINYL, b"\0")
    assert s.send() == 0x20                                               # and it stays off


@needs_toolchain
def test_a_jog_effect_keeps_the_word_and_the_pair_restarts_low():
    s = Send()
    s.u16(BPM_TENTHS, 1280)
    s.on(1)
    s.send()
    for fx in (0x0164, 0x1280, 0x09E0, 0x0800, 0x4800, 0x0310):
        s.u16(WORD0, fx)
        assert s.send() == fx
    s.u16(WORD0, 0)
    assert s.send() & 0xC0 == 0x80


@needs_main
@needs_toolchain
@pytest.mark.parametrize("extra", [[], JOG_FX])
def test_applies_to_stock_main_alone_and_with_jog_fx(extra):
    names = MODS + extra
    stock, report, spans = MAIN.read_bytes(), {}, {}
    out = patch_main.patch(stock, patch_main.with_loader(names, "cdj850"), "cdj850", report, spans)
    assert all(report[n][0] in ("applied", "present") for n in names), report
    p = payloadbuild.build(["dsp_echo"] + (["jog_fx"] if extra else []), "cdj850")
    pool = 0x0C014EDC - 0x0C000000
    assert struct.unpack_from(">I", stock, pool)[0] == 0x0C005D54
    assert struct.unpack_from(">I", out, pool)[0] == payloadbuild.lookup(p.symbols, payloadbuild.gate_name("c850_shi_send"))
    # the sends out of turn: every pool word of dsp_send_runtime_shi_now, each with one reader, through the gate
    from test_cdj850_jog_fx import _readers
    from players.cdj850 import GATED_BOOT_POOLS
    pools = [o for o in range(0, len(stock) - 3, 4) if struct.unpack_from(">I", stock, o)[0] == 0x0C005F24]
    assert pools == [0x149F4, 0x1543C] and {0x0C000000 + o for o in pools} <= GATED_BOOT_POOLS
    assert [_readers(stock, 0x0C000000 + o) for o in pools] == [[0x0C014836], [0x0C01521A]]
    now = payloadbuild.lookup(p.symbols, payloadbuild.gate_name("c850_shi_send_now"))
    assert all(struct.unpack_from(">I", out, o)[0] == now for o in pools)


# ---- the DSP side, in the emulator's DSP core ----

@needs_main
def test_dsp_program_plays_the_delay_the_halves_ask_for(tmp_path):
    """White noise through the patched and the stock program: the difference is half the output `delay` frames ago."""
    if not (EMU / "scripts" / "dsp" / "build_fx.sh").is_file() or not shutil.which("cc"):
        pytest.skip("needs the emulator's DSP harness and a C compiler")
    if "FX_W0_SEQ" not in (EMU / "scripts" / "dsp" / "fx_harness.c").read_text():
        pytest.skip("this emulator's fx_harness has no FX_W0_SEQ")
    subprocess.run([str(EMU / "scripts" / "dsp" / "build_fx.sh"), str(tmp_path)], check=True, capture_output=True)
    prof, stock = patch_main.DSP_SETS["cdj850"].profile, MAIN.read_bytes()
    report = {}
    out = dsppatch.patch(prof, stock, patch_main.DSP_SETS["cdj850"].mods, ["dspecho"], report=report,
                         blob_path=lambda n: patch_main.dsp_blob_path(n, "cdj850"))
    assert report["dspecho"][0] == "applied"
    at = 0x0C155B28 - 0x0C000000

    def play(image, tag, seq, slots=820):
        paths = []
        for i, seg in enumerate(dsppatch.shi_segments(image[at:at + 0x3879], 4)):
            paths.append(tmp_path / ("%s%d" % (tag, i)))
            data = at + seg[3]
            paths[-1].write_bytes(image[data - 6:data + 3 * seg[1]])
        raw = tmp_path / (tag + ".raw")
        subprocess.run([str(tmp_path / "fx"), *map(str, paths), "0000", "e2", "2.5", str(raw), "850"], check=True,
                       capture_output=True, env=dict(os.environ, FX_SRC="2", FX_CMD_SLOTS=str(slots), FX_W0_SEQ=seq))
        pcm = array.array("h", raw.read_bytes())
        return pcm[0::2], pcm[1::2]

    dry, _ = play(stock, "stock", "0")
    assert play(out, "off", "0")[0] == dry                                # off: bit-identical
    assert play(stock, "ign", "81,e5,70,20,0,20")[0] == dry               # stock ignores the depth byte
    three = lambda delay, fb: ["%x" % (0x80 | delay // 4 & 63), "%x" % (0xC0 | delay // 4 >> 6), "%x" % (0x40 | fb)]
    for delay, fb in ((4096, 32), (10336, 32), (16380, 32), (4096, 51)):
        left, right = play(out, "d%d" % delay, ",".join(three(delay, fb)))
        assert left == right
        n = [n for n in range(60000, 100000) if abs(left[n]) < 32000]     # the sum is limited
        assert len(n) > 35000
        err = max(abs(left[n] - dry[n] - left[n - delay] * fb / 64) for n in n)
        assert err <= 1.2, (delay, fb, err)                               # the level stops up to 2^-18 short

    # a new delay is taken in one step: the echo is a repeat at the one or the other delay, scaled by its
    # level, and never one in between (that would shift its pitch)
    one, two = 4096, 2048
    left, _ = play(out, "step", ",".join(three(one, 32) * 2 + three(two, 32) * 2), 8820)     # 0.6 s each
    steps = 0
    for n in range(60000, 100000, 64):
        part = range(n, n + 64)
        e = [left[i] - dry[i] for i in part]
        fits = []
        for delay in (one, two):
            y = [left[i - delay] for i in part]
            k = sum(a * b for a, b in zip(e, y)) / sum(b * b for b in y)
            fits.append(max(abs(a - k * b) for a, b in zip(e, y)) / 6000 if 0 <= k < 0.51 else 9)
        steps += min(fits) > 0.01
    assert steps < 40, steps                                              # only the fades themselves

    # the tail: the repeats go on by themselves, and what plays meanwhile is not repeated
    delay = 2048
    left, right = play(out, "ring", ",".join(three(delay, 32) + ["%x" % (0x40 | 32)] * 5 + ["20"] * 6 + ["0"] * 2), 4410)
    e = [a - b for a, b in zip(left, dry)]
    span = range(44100, 100000)
    ring = [n for n in span if abs(e[n] - e[n - delay] / 2) <= 1 and abs(e[n] - left[n - delay] / 2) > 1]
    both = [n for n in span if abs(e[n] - left[n - delay] / 2) <= 1]
    assert left == right and len(ring) > 15000 and len(both) > 10000
    assert len([n for n in span if e[n]]) - len(ring) - len(both) < 2000    # nothing else is ever heard

    # the backspin's use: the delay, WAH + bit 14 (hold), the mute + bit 7: the repeats ring on alone.
    # 16 commands of 50 ms, over and over; the stock program ignores both bits.
    slots = 4410
    seq = three(delay, 32) + ["5250"] * 6 + ["4880"] * 5 + ["0"] * 2
    plain = ["0"] * 3 + ["1250"] * 6 + ["4800"] * 5 + ["0"] * 2
    want, want_r = play(stock, "plain", ",".join(plain), slots)
    assert play(stock, "bits", ",".join(["0"] * 3 + seq[3:]), slots)[0] == want
    assert play(out, "wah", ",".join(plain), slots)[0] == want            # without the bits: no echo
    left, right = play(out, "tail", ",".join(seq), slots)
    quiet = [n for n in range(44100, len(want) - 2000) if not any(want[n - 40:n + 40:8] + want_r[n - 40:n + 40:8])]
    rings = [n for n in quiet if left[n] or left[n - 1] or left[n + 1]]
    assert len(rings) > 6000                                              # 0.2 s of each 0.8 s cycle, two cycles
    silent = set(quiet)
    held = [n for n in rings if n - delay in silent]
    for ch in left, right:                                                # stock's WAH makes them differ a little
        assert len(held) > 2000 and max(abs(ch[n] - ch[n - delay] / 2) for n in held) <= 1.0


# ---- the whole deck in the emulator ----

def _free_tcp_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@needs_main
@needs_toolchain
@pytest.mark.parametrize("jog_fx", [False, True], ids=["alone", "jog_fx"])
def test_live_a_touch_plays_the_echo_at_the_tempo(tmp_path, jog_fx):
    """Stock MAIN plays a track; BEAT SELECT + REV in CDJ jog mode arms the echo, a touch plays it (or, with
    jog_fx, HOLD); the debugger sets the BPM."""
    if os.name == "nt":
        pytest.skip("QMP socket descriptor inheritance requires POSIX")
    binary, stock_flash = qemu_eb(), EMU / "extract" / "cdj850" / "flash_cdj850.bin"
    if binary is None or not stock_flash.is_file():
        pytest.skip("needs CDJ_EMULATOR with its qemu-build-eb and flash_cdj850.bin")
    os.environ.setdefault("GUI_QEMU", binary)
    sys.path.insert(0, str(EMU / "scripts" / "debug"))
    import cdj850_trace as tr
    import cdj_panelsock

    stick, flash = tmp_path / "stick.img", tmp_path / "flash.bin"
    _build_fat16_usb_image(stick, ("ALPHA.wav",), track_seconds=60)
    names = MODS + (JOG_FX if jog_fx else [])
    flash.write_bytes(patch_main.patch_flash(stock_flash.read_bytes(), names, "cdj850"))
    syms = payloadbuild.build(patch_main.payload_folders(names, "cdj850"), "cdj850").symbols
    on = payloadbuild.lookup(syms, "dsp_echo_on")
    port = _free_tcp_port()

    def wait(fn, timeout=60):
        end = time.monotonic() + timeout
        while not fn() and time.monotonic() < end:
            time.sleep(0.1)
        return fn()

    with tr.Deck(stick, script="6000:usb:200,9000:enter:200,13000:enter:200", flash=flash, gdb_port=port) as d:
        g = tr.Gdb(port)
        g._send("c")

        def poke(addr, data):
            g.stop()
            assert g.cmd("M%x,%x:%s" % (addr, len(data), data.hex())) == "OK"
            g._send("c")

        def panel(off, val):
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.sendto(f"0x{off:02x}:{val}:0:lvl".encode(), (cdj_panelsock.HOST, cdj_panelsock.port_for(d.keysock)))

        def switch():
            d.hold("beat_select")
            time.sleep(0.3)
            d.key("rev", dur=150)
            time.sleep(0.4)
            d.release("beat_select")
            time.sleep(0.2)

        def halves():
            """The delay from both halves as they pass through word 0."""
            seen = {}
            wait(lambda: seen.update({(w := d.rh(WORD0) & 0xFF) >> 6: w}) or {1, 2, 3} <= set(seen), 20)
            return _decode(seen[2], seen[3], seen[1])

        off = lambda: d.rb(on) == 0 and d.rh(WORD0) & 0xFF == 0           # noqa: E731

        d.wait_line("mode=0x0a", timeout=300)
        assert wait(lambda: d.rb(0x0CE6D25F) == 3, 120)
        assert d.rh(WORD0) & 0xFF == 0                                    # off at boot
        switch()                                                          # VINYL jog mode: stock REV
        assert d.rb(on) == 0 and d.rb(REVERSE) == 1
        d.key("rev", dur=150)
        assert wait(lambda: d.rb(REVERSE) == 0, 10)
        d.key("vinyl", dur=150)
        assert wait(lambda: d.rb(VINYL) == 0, 10)
        switch()
        time.sleep(1)
        assert d.rb(on) == 0 and d.rh(WORD0) & 0xFF == 0 and d.rb(REVERSE) == 0      # armed, silent
        d.hold("jog_touch")
        assert wait(lambda: d.rb(on) == 1, 10)
        d.release("jog_touch")
        assert wait(lambda: d.rh(WORD0) & 0xFF == 0x20, 5) and d.rb(on) == 0         # the last repeats ring out
        assert wait(off, 15)
        d.hold("jog_touch")
        assert wait(lambda: d.rb(on) == 1, 10)
        time.sleep(0.5)
        assert abs(halves() - _frames((d.rh(BPM_TENTHS) or 1300) / 10)) <= 2
        poke(BPM_TENTHS, struct.pack(">H", 1280))
        time.sleep(1)
        assert d.rh(BPM_TENTHS) == 1280 and abs(halves() - _frames(128.0)) <= 2
        panel(5, 0x60)
        panel(6, 0)
        assert wait(lambda: d.rh(PITCH) == 255, 30)                       # +2.55 %
        time.sleep(1)
        assert abs(halves() - _frames(d.rh(BPM_TENTHS) / 10, 2.55)) <= 2
        d.release("jog_touch")
        assert wait(off, 15)
        if jog_fx:
            hold = payloadbuild.lookup(syms, "jog_fx_hold")
            d.key("beat_8", dur=150)                                      # HOLD: on without a hand on the jog
            assert wait(lambda: d.rb(on) == 1, 10) and d.rb(hold) == 1
            assert d.rb(STATE_USB) == 3                                   # no stock beat loop
            time.sleep(0.6)
            d.key("beat_8", dur=150)
            assert wait(off, 15)
        switch()                                                          # disarmed: a touch is stock's
        d.hold("jog_touch")
        time.sleep(1)
        assert off()
        switch()
        assert wait(lambda: d.rb(on) == 1, 10)
        d.key("vinyl", dur=150)
        assert wait(lambda: d.rb(VINYL) == 1 and off(), 15)
        d.release("jog_touch")
        time.sleep(0.6)
        d.key("vinyl", dur=150)
        assert wait(lambda: d.rb(VINYL) == 0, 10)
        d.hold("jog_touch")
        time.sleep(1)
        assert d.rb(on) == 0                                              # VINYL disarmed it
