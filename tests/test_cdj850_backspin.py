# SPDX-License-Identifier: GPL-2.0-or-later
"""backspin on the CDJ-850 MAIN 1.13: BEAT SELECT + REV (VINYL jog mode) throws the track back and stops the deck.

* static: the shared pool words, composition with every mod that shares them, no FPU code;
* interpreter: the beat and the speed curve, a whole spin (speed, low-pass and mute of each DSP
  command, the pause), the echo's bits, refusals, CDJ jog mode, a pause in the middle, using the deck
  while the echo dies away, loop_roll standing aside;
* live (QEMU, recorded audio): the sound really runs backwards faster than 1x and loses its highs, the
  deck pauses where the record came to rest, in silence (or with only the falling echo, with
  dsp_echo), and PLAY goes on from there; with slip mode armed too.
"""
import os
import shutil
import struct
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
from emu import EMU, qemu_eb  # noqa: E402
sys.path.insert(0, str(ROOT / "mods"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import patch_main  # noqa: E402
import payloadbuild  # noqa: E402

MAIN = EMU / "extract" / "cdj850" / "main_unpacked.bin"
FLASH = EMU / "extract" / "cdj850" / "flash_cdj850.bin"
MODS = ["backspin_send", "backspin_now1", "backspin_now2", "backspin_keys", "backspin_tick", "backspin_flash"]
SLIP = ["loop_roll", "loop_roll_keys", "loop_roll_tick", "loop_roll_flash"]
ECHO = ["dspecho", "dsp_echo_send", "dsp_echo_now1", "dsp_echo_now2", "dsp_echo_keys", "dsp_echo_flash"]
ONE = 0x080000
RX_BTN = 0x0CE6C960 + 13                                     # the panel frame's jog bits
K0, TICK, REVERSE, WORD0, WORD1 = 0x0CE6CA08, 0x0CE49F54, 0x0C7F666C, 0x0CE6C938, 0x0CE6C940
READ_SECTOR, READ_PTR, RING = 0x0C7F645C, 0x0C7F6470, 0x0C1E8E5C
VINYL, TOUCHED = 0x0CE6D0DE, 0x0CE6D0F3
STATE_USB, BPM_TENTHS, PLAY_FRAME = 0x0CE6D25F, 0x0C9D23EC, 0x0C7F647C
SELECT, REV, PLAY = 0x0040, 0x8000, 0x2000

needs_toolchain = pytest.mark.skipif(not payloadbuild.have_toolchain(), reason="sh-elf toolchain not installed")
needs_main = pytest.mark.skipif(not MAIN.is_file(), reason="extract/cdj850/main_unpacked.bin is not present (needs CDJ_EMULATOR)")


@needs_main
@needs_toolchain
def test_composes_with_the_mods_that_share_its_words():
    from test_cdj850_jog_fx import MODS as JOG
    names = MODS + SLIP + JOG + ECHO
    report = {}
    patch_main.patch(MAIN.read_bytes(), names, "cdj850", report)
    assert all(report[n][0] in ("applied", "present") for n in names if n != "dspecho"), report


@needs_toolchain
def test_payload_has_no_fpu_code():
    from test_cdj850_loop_roll import fpu_mnemonics
    for src in ("backspin/cdj850/payload/backspin.c",):
        assert not fpu_mnemonics(ROOT / "mods" / src), src


def _u8(mem, addr):
    return mem.read(addr, 1)[0]


class Spin:
    """The payload on the SH-2A interpreter; ring sector s holds frame s, and `tick` plays the deck."""

    def __init__(self, folders=("backspin",), sector=1500, tenths=1280):
        from sh2a import Sh2a
        from test_cdj850_hot_cues import _stub
        from test_cdj850_bpm_decimals import _pitch_cmd
        import test_cdj850_quant_loops as tq
        self.cpu, self.p = Sh2a, payloadbuild.build(list(folders), "cdj850")
        m = self.mem = tq._mem(self.p, tq.GRIDS["128 @0.35"], base=tenths, flags=0x53)
        m.add(0x0CE6CA00, bytes(0x800))
        m.add(0x0CE649A0, bytes(0x30))
        _pitch_cmd(m, 0x0CE6CA50)
        m.add(0x0C7F6400, bytes(0x400))
        m.add(TICK, bytes(4))
        m.add(0x0CE6C930, bytes(0x80))
        m.add(0x0DDFE000, bytes(0x10))
        m.write(0x0C7F6627, b"\x03")
        m.put32(0x0C7F650C, 20000)
        m.write(0x0CE6D252, b"\x02")
        m.write(STATE_USB, b"\x03")
        m.write(VINYL, b"\x01")
        m.put32(WORD1, ONE)
        _stub(m, 0x0C00851E, "rts\nmov r4,r0")
        _stub(m, 0x0C077570, "rts\nnop")
        _stub(m, 0x0C0158D4, "rts\nmov #0,r0")
        _stub(m, 0x0C015B18, "rts\nnop")
        _stub(m, 0x0C0DD492, "rts\nmov #0,r0")
        _stub(m, 0x0C0EB388, "rts\nnop")
        _stub(m, 0x0C0C688A, "rts\nmov #0,r0")
        _stub(m, 0x0C0C6894, "rts\nnop")
        # the builder: keep the two words it would send
        _stub(m, 0x0C005D54, "mov.l 1f,r1\nmov.l 2f,r2\nmov.w @r2,r0\nmov.l r0,@r1\nmov.l @(8,r2),r0\n"
                             "rts\nmov.l r0,@(4,r1)\n.align 2\n1: .long 0x0DDFE000\n2: .long 0x0CE6C938")
        self.ms, self.pos, self.k0 = 1000.0, sector * 7.0, 0
        m.put32(TICK, 1000)
        self.ptr()
        for _ in range(60):
            self.step()

    def ptr(self):
        s, b = divmod(int(self.pos), 7)
        rev = _u8(self.mem, REVERSE)
        self.mem.write(READ_SECTOR, struct.pack(">HH", s, (s + 1000) % 2400))
        self.mem.put32(READ_PTR, RING + s * 0x930 + b * 0x150 + (332 if rev else 0))

    def call(self, name, *args):
        c = self.cpu(self.mem)
        c.r[15] = 0x0DDFFF00
        for i, a in enumerate(args):
            c.r[4 + i] = a & 0xFFFFFFFF
        c.run(payloadbuild.lookup(self.p.symbols, name), self.cpu.RET)
        return c.r[0]

    def sym(self, name):
        return self.mem.u32(payloadbuild.lookup(self.p.symbols, name))

    def keys(self, k0):
        self.k0 = k0
        self.mem.write(K0, struct.pack(">HH", k0, 0))
        self.call("c850_ui_keys")

    def press(self):
        self.keys(SELECT)
        self.keys(SELECT | REV)
        hidden = self.mem.u16(K0)
        self.keys(0)
        return hidden

    def send(self):
        self.call("c850_shi_send", 1, 2, 3, 4)
        return self.mem.u32(0x0DDFE000) & 0xFFFF, self.mem.u32(0x0DDFE004)

    def send_now(self):
        """DjControlTask's send out of turn."""
        self.mem.write(0x0DDFE000, bytes(8))
        self.call("c850_shi_send_now", 1, 2, 3, 4)
        return self.mem.u32(0x0DDFE000) & 0xFFFF, self.mem.u32(0x0DDFE004)

    def step(self, dt=12):
        """One player cycle: the audio moves at the speed last sent, then the tick and the stock REV and PLAY keys."""
        w0, w1 = self.send()
        rev, state = _u8(self.mem, REVERSE), _u8(self.mem, STATE_USB)
        if state == 3:
            self.pos += (-1 if rev else 1) * dt * 0.525 * (w1 & 0x3FFFFF) / ONE
        self.ms += dt
        self.mem.put32(TICK, int(self.ms))
        self.ptr()
        self.mem.put32(PLAY_FRAME, int(self.pos) // 7)
        self.call("c850_ui_tick")
        new = self.mem.u16(K0) & ~self.mem.u16(0x0CE6CA22)
        if new & REV and state == 3:                         # the stock handlers
            self.mem.write(REVERSE, bytes([rev ^ 1]))
        if new & PLAY:
            self.mem.write(STATE_USB, bytes([5 if state == 3 else 3]))
        self.mem.write(0x0CE6CA22, struct.pack(">H", self.mem.u16(K0)))
        return w0, w1


@needs_toolchain
def test_beat_and_speed_curve():
    d = Spin()
    for tenths, pitch, want in ((1280, 0, 468.75), (1280, 600, 442.2), (0, 0, 461.5), (400, 0, 750), (4000, 0, 300),
                                (1740, -1000, 383.1)):
        assert abs(d.call("backspin_beat_ms", tenths, pitch) - want) <= 1, (tenths, pitch)
    v = [d.call("backspin_speed", 5 * ONE, left, 938) / ONE for left in range(938, 0, -20)]
    assert v[0] == 5 and all(a >= b for a, b in zip(v, v[1:])) and v[-1] < 0.1
    assert abs(sum(v) / len(v) / 5 - 5 / 12) < 0.02          # the room bs_blocks asks for


@needs_toolchain
@pytest.mark.parametrize("pitch", [0, 600, -800])
def test_a_whole_spin(pitch):
    d = Spin()
    d.mem.write(0x0CE6CA50, struct.pack(">h", pitch))
    d.mem.put32(WORD1, int(ONE * (1 + pitch / 10000)))
    stock = d.mem.u32(WORD1)
    t0, p0 = d.ms, d.pos
    assert not d.press() & (REV | SELECT)                    # neither key reaches the stock handlers
    log = []
    while d.call("backspin_busy"):
        w0, w1 = d.step()
        log.append((d.ms - t0, w0, w1 / ONE, _u8(d.mem, STATE_USB)))
        assert d.mem.u32(WORD1) == stock and d.mem.u16(WORD0) == 0   # the player's own words are back
        assert len(log) < 1500
    beat = 60000 / (128 * (1 + pitch / 10000))
    spin = [x for x in log if not x[1] & 0x4800]
    assert abs(spin[-1][0] - 4 * beat) <= 26 and 3.49 < max(x[2] for x in spin) <= 3.5
    full = [x[0] for x in spin if x[2] > 3.49]               # up to speed, then down from 3/4 of a beat
    assert full[0] < 130 and abs(full[-1] - 0.75 * beat) <= 26, full
    fall = [x[2] for x in spin if x[0] > full[-1]]
    assert all(a > b for a, b in zip(fall, fall[1:]) if a > 0.07)
    assert all(not x[2] * ONE >= 1 << 22 for x in spin)      # never the Master Tempo bit
    lp = [x[1] & 0x1BFF for x in log if x[1] & 0x0300]
    assert all(v & 0x1B00 == 0x1200 for v in lp) and lp == sorted(lp, reverse=True)    # it only opens
    assert 0x80 < lp[0] & 0xFF <= 0x86 and 0x28 <= lp[-1] & 0xFF < 0x2E       # from 1.5 kHz up
    on = [i for i, x in enumerate(log) if x[1] & 0x0300]
    assert on[-1] - on[0] + 1 == len(on)
    after = log[len(spin):]
    assert all(x[1] == 0x4800 or x[1] == 0x4C00 for x in after)          # muted to the end, filter off
    assert all(x[2] < 0.1 for x in after if x[3] == 3)       # and standing still until it is paused
    stop = next(x[0] for x in log if x[3] == 5)
    assert stop - 4 * beat < 100 and abs(log[-1][0] - stop - 24 * beat) < 40
    assert (d.sym("backspin_stops"), d.sym("backspin_aborts")) == (1, 0)
    assert _u8(d.mem, STATE_USB) == 5 and _u8(d.mem, REVERSE) == 0
    assert p0 - d.pos > 3.0 * 525 * beat / 468.75 and abs(d.pos - d.sym("backspin_low_pos")) < 4 # paused where it came to rest
    assert d.step() == (0, stock)


@needs_toolchain
def test_every_spin_stands_still_under_the_mute():
    """Commands go out between player ticks too: none may move the track once the spin is over."""
    d = Spin()
    for n in range(3):
        d.press()
        end = d.sym("backspin_start_tick") + 4 * 469
        while d.ms + 12 < end:
            d.step()
        d.ms = end + 1
        d.mem.put32(TICK, int(d.ms))                         # the spin is over, the tick has not run yet
        w = [d.send() for _ in range(3)]
        assert all(x[0] & 0x4800 == 0x4800 and x[1] < ONE // 10 for x in w), n
        while d.call("backspin_busy"):
            d.step()
        d.mem.write(STATE_USB, b"\x03")
        for _ in range(100):
            d.step()
    assert d.sym("backspin_stops") == 3


@needs_toolchain
@pytest.mark.parametrize("use", ["play", "cue", "touch", "search", "cdj mode"])
def test_using_the_deck_ends_the_mute(use):
    d = Spin()
    d.press()
    while not d.sym("backspin_stops"):
        d.step()
    for _ in range(40):
        assert d.step()[0] & 0x4800 == 0x4800
    addr, data = {"play": (STATE_USB, b"\x03"), "cue": (STATE_USB, b"\x06"), "touch": (TOUCHED, b"\x01"),
                  "search": (None, None), "cdj mode": (VINYL, b"\x00")}[use]
    if addr:
        d.mem.write(addr, data)
    else:
        d.pos += 14
    if use in ("play", "cue"):
        assert d.send()[0] == 0                              # at once, before the next tick
    d.step()
    assert not d.call("backspin_busy") and d.send()[0] == 0


@needs_toolchain
@pytest.mark.parametrize("echo", [False, True])
def test_cdj_jog_mode_has_no_backspin(echo):
    d = Spin(folders=("backspin", "dsp_echo") if echo else ("backspin",))
    d.mem.write(VINYL, b"\x00")
    assert bool(d.press() & REV) != echo                     # the echo's switch, or the stock key
    if echo:
        on = payloadbuild.lookup(d.p.symbols, "dsp_echo_on")
        assert d.send()[0] == 0 and _u8(d.mem, on) == 0      # armed: it waits for a touch
        d.mem.write(RX_BTN, b"\x20")
        assert d.send()[0] & 0x80 and _u8(d.mem, on) == 1
        d.press()
        while d.send()[0] & 0xC0:                            # its three values, then the last repeats ring out
            pass
        assert d.send()[0] == 0x20 and _u8(d.mem, on) == 0
    assert (d.sym("backspin_starts"), d.sym("backspin_refused")) == (0, 0) and not d.call("backspin_busy")


@needs_toolchain
def test_the_echo_bits_with_and_without_dsp_echo():
    log = {}
    for folders in (("backspin",), ("backspin", "dsp_echo")):
        d = Spin(folders=folders)
        d.press()
        words = log[folders] = []
        while d.call("backspin_busy"):
            words.append((d.ms - d.sym("backspin_start_tick"), d.step()[0]))
        assert d.step()[0] & 0x5BFF == 0                     # all off once it has died away
    dry, wet = log.values()
    dry = [(t, w if v & 0x5AC0 != 0x40 or t < 1800 else v & ~0xFF) for (t, w), (_, v) in zip(dry, wet)]
    strip = [w & ~0x4000 if w & 0x0200 else w & ~0x0080 if w & 0x4000 else w & ~0x00FF for _, w in wet]
    assert strip == [w for _, w in dry]                      # the rest of the spin is the same
    assert not any(w & 0x4000 and w & 0x0200 or w & 0x4080 == 0x4080 for _, w in dry)
    halves = [w & 0xFF for _, w in wet if not w & 0x5A00]
    assert [h >> 6 for h in halves[:3]] == [2, 3, 1] and halves[2] & 63 == 40      # all three before the low-pass
    delay = ((halves[1] & 63) << 6 | halves[0] & 63) * 4 / 44.1
    assert abs(delay - 468.75 / 2) < 1
    hold = [t for t, w in wet if w & 0x4200 == 0x4200]
    assert abs(hold[0] + 46 + delay - 2 * 468.75) < 16       # first heard two beats in
    rest = [w for t, w in wet if t > hold[-1]]               # the mute and the echo, and once the longer tail's feedback
    assert [w & 0x5BFF for w in rest if w & 0x4080 != 0x4080] == [0x40 | 54] and halves[-1] == 0x40 | 54
    for beat in (300, 371, 372, 500, 743, 744, 1000):
        ms = d.call("backspin_echo_units", beat) * 4 / 44.1
        assert ms <= 371.5 and min(abs(ms * k - beat) for k in (2, 4, 8)) < 1.5


@needs_toolchain
def test_a_send_out_of_turn_carries_the_spin():
    """The task's extra sends (play command, event bit 2): a stock word there would cut the echo off."""
    d = Spin(folders=("backspin", "dsp_echo"))
    assert d.send_now() == (0, ONE)
    d.press()
    n = 0
    while d.call("backspin_busy"):
        w = d.step()
        x = d.send_now()
        if d.call("backspin_busy") and w[0] & 0x4080 == 0x4080:
            assert x[0] & 0x4080 == 0x4080 or x[0] & 0xFF == 0x40 | 54, hex(x[0])
            n += 1
    assert n > 500


@needs_toolchain
def test_refusals():
    d = Spin(sector=20)                                      # 1 s into the track: nowhere to spin to
    d.press()
    assert d.sym("backspin_refused") == 1 and not d.call("backspin_busy")
    d = Spin(sector=160)                                     # 2.9 s: a slower one of two beats fits
    d.press()
    assert d.mem.u32(payloadbuild.lookup(d.p.symbols, "backspin_start_tick")) == int(d.ms)
    assert d.sym("backspin_starts") == 1
    speeds = []
    while d.call("backspin_busy"):
        speeds.append(d.step()[1] / ONE)
    assert 2 < max(speeds) < 4 and d.pos > 0 and d.sym("backspin_stops") == 1
    for addr, val in ((STATE_USB, 4), (STATE_USB, 5), (REVERSE, 1), (0x0CE6CA9D, 4)):
        d = Spin()
        d.mem.write(addr, bytes([val]))
        assert not d.press() & REV and d.sym("backspin_refused") == 1, hex(addr)
    d.keys(REV)                                              # REV alone stays the stock key
    assert d.mem.u16(K0) & REV


@needs_toolchain
def test_pause_in_the_spin_leaves_the_deck_forward():
    d = Spin()
    d.press()
    for _ in range(30):
        d.step()
    assert _u8(d.mem, REVERSE) == 1
    d.mem.write(STATE_USB, b"\x05")
    d.step()
    assert d.sym("backspin_aborts") == 1 and d.send() == (0, ONE)    # sound and speed are stock again
    for _ in range(50):
        d.step()
    assert d.call("backspin_busy")
    d.mem.write(STATE_USB, b"\x03")
    for _ in range(5):
        d.step()
    assert _u8(d.mem, REVERSE) == 0 and not d.call("backspin_busy")
    d.press()                                                # and the next one is a normal spin
    while d.call("backspin_busy"):
        d.step()
    assert d.sym("backspin_stops") == 1 and _u8(d.mem, REVERSE) == 0


@needs_toolchain
def test_loop_roll_slip_mode_stands_aside():
    d = Spin(folders=("backspin", "loop_roll"))
    d.keys(SELECT)
    d.keys(SELECT | 0x0800)                                  # BEAT SELECT + LOOP OUT: slip mode on
    d.keys(0)
    for _ in range(50):
        d.step()
    d.press()
    while d.call("backspin_busy"):
        d.step()
    d.mem.write(STATE_USB, b"\x03")                          # PLAY: from where it stopped, no slip jump
    for _ in range(20):
        d.step()
    assert d.sym("backspin_stops") == 1
    assert (d.sym("loop_roll_slip_starts"), d.sym("loop_roll_slip_jumps")) == (0, 0)
    d.mem.write(K0, struct.pack(">HH", REV, 0))              # slip mode still works afterwards
    d.mem.write(REVERSE, b"\x01")
    d.step()
    assert d.sym("loop_roll_slip_starts") == 1


# ---- live ----

def _where(np, src, x):
    """The position in src of the 8192 samples x, and how sure that is."""
    n = 1 << 23
    c = np.fft.irfft(np.fft.rfft(src, n) * np.conj(np.fft.rfft(x, n)), n)[:len(src)]
    k = int(np.argmax(c))
    return k, c[k] / np.sqrt((x @ x) * (src[k:k + len(x)] @ src[k:k + len(x)]) + 1)


@needs_main
@needs_toolchain
@pytest.mark.parametrize("also", ["alone", "slip", "echo"])
def test_live_backspin_is_heard_and_stops_the_deck(tmp_path, monkeypatch, also):
    np = pytest.importorskip("numpy")
    if os.name == "nt":
        pytest.skip("QMP socket descriptor inheritance requires POSIX")
    binary = qemu_eb()
    if binary is None or not FLASH.is_file():
        pytest.skip("needs CDJ_EMULATOR with its qemu-build-eb and flash_cdj850.bin")
    if "esai_rx_master" not in (EMU / "hw" / "cdj" / "common" / "dsp56300.h").read_text():
        pytest.skip("this emulator feeds the DSP at 1.8x at most")
    import emu
    slip, echo = also == "slip", also == "echo"
    fs, wav = 44100, tmp_path / "out.wav"
    noise = np.random.default_rng(3).normal(0, 3500, 60 * fs).clip(-16000, 16000).astype("<i2")
    tone = (8000 * np.sin(2 * np.pi * 1000 * np.arange(60 * fs) / fs)).astype("<i2")
    data = np.stack([noise, tone], 1).tobytes()
    head = struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", 36 + len(data), b"WAVE", b"fmt ", 16, 1, 2, fs, fs * 4, 4, 16,
                       b"data", len(data))
    monkeypatch.setattr(emu, "_make_pcm_wav", lambda *a, **k: head + data)
    wrap = tmp_path / "qemu.sh"
    wrap.write_text(f'#!/bin/sh\nexec "{shutil.which(binary) or binary}" "$@" -audio driver=wav,path="{wav}"\n')
    wrap.chmod(0o755)
    monkeypatch.setenv("GUI_QEMU", str(wrap))
    monkeypatch.setenv("CDJ_DSP_AUDIO", "1:4000:0")
    monkeypatch.setenv("CDJ_DSP_AUDIO_ASRC", "0")
    sys.path.insert(0, str(EMU / "scripts" / "debug"))
    import cdj850_trace as tr
    stick, flash = tmp_path / "stick.img", tmp_path / "flash.bin"
    emu._build_fat16_usb_image(stick, ("NOISE.wav",), track_seconds=60)
    names = MODS + (SLIP if slip else []) + (ECHO if echo else [])
    flash.write_bytes(patch_main.patch_flash(FLASH.read_bytes(), names, "cdj850"))
    syms = payloadbuild.build(patch_main.payload_folders(names, "cdj850"), "cdj850").symbols

    def wait(fn, timeout=90):
        end = time.monotonic() + timeout
        while not fn() and time.monotonic() < end:
            time.sleep(0.05)
        return fn()

    with tr.Deck(stick, script="6000:usb:200,9000:enter:200,13000:enter:200", flash=flash) as d:
        def ev(name):
            return d.rw(payloadbuild.lookup(syms, name))

        def shifted(key):
            d.hold("beat_select")
            time.sleep(0.3)
            d.key(key, dur=150)
            time.sleep(0.4)
            d.release("beat_select")

        d.wait_line("mode=0x0a", timeout=300)
        assert wait(lambda: d.rb(STATE_USB) == 3 and d.rw(PLAY_FRAME) > 75 * 8)
        if slip:
            shifted("loop_out")
            assert wait(lambda: ev("loop_roll_toggles") == 1, 10)
            time.sleep(1)
        stops = []
        for n in (1, 2):                                     # the second starts from the first one's leftovers
            shifted("rev")
            assert wait(lambda: ev("backspin_stops") == n, 30)
            frame = ev("backspin_stop_pos") // 7
            t0 = ev("backspin_start_tick")
            stops.append((ev("backspin_exit_tick") - t0) // 10)          # 10 ms
            time.sleep(3)                                    # stopped, and it stays so
            assert (d.rb(STATE_USB), d.rb(REVERSE)) == (5, 0) and abs(d.rw(PLAY_FRAME) - frame) <= 1
            assert abs(ev("backspin_stop_pos") - ev("backspin_low_pos")) <= 7
            d.key("play", dur=120)                           # goes on forward from there
            assert wait(lambda: d.rb(STATE_USB) == 3, 5)
            time.sleep(0.3)
            assert frame <= d.rw(PLAY_FRAME) < frame + 75
            time.sleep(4 if n == 1 else 1.5)
        assert (ev("backspin_starts"), ev("backspin_aborts")) == (2, 0)
        d.key("vinyl", dur=120)                              # CDJ jog mode: no backspin
        time.sleep(0.6)
        shifted("rev")
        assert ev("backspin_starts") == 2
        assert d.rb(REVERSE) == (0 if echo else 1)           # the echo's switch, or stock's key
        assert not echo or d.rb(payloadbuild.lookup(syms, "dsp_echo_armed")) == 1
        if slip:
            assert ev("loop_roll_slip_jumps") == 0
    a = np.fromfile(wav, "<i2")[22:]
    a = a[:len(a) // 2 * 2].reshape(-1, 2).astype(float)
    w = 441                                                  # 10 ms
    level_l, level = (np.array([a[i:i + w, c].std() for i in range(0, len(a) - w, w)]) for c in (0, 1))

    def hz(i):
        s = a[i * w:i * w + 1323, 1]
        return np.abs(np.fft.rfft(s * np.hanning(len(s)), 1 << 16)).argmax() * fs / 65536 if s.std() > 50 else 0

    f = np.array([hz(i) for i in range(len(level) - 3)])

    def highs(i):
        p = np.abs(np.fft.rfft(a[i * w:(i + 12) * w, 0] * np.hanning(12 * w))) ** 2
        q = np.fft.rfftfreq(12 * w, 1 / fs)
        return 10 * np.log10(p[(q > 4000) & (q < 12000)].mean() / p[(q > 300) & (q < 2000)].mean())

    fast = np.flatnonzero(f > 1600)
    starts = [fast[0]] + [b for a_, b in zip(fast, fast[1:]) if b - a_ > 200]
    assert len(starts) == 2
    for start, spin in zip(starts, stops):
        assert 3400 < f[start:start + 100].max() < 3600          # thrown back at 3.5x
        assert (abs(f[start + 5:start + 23] - 3500) < 60).all() and f[start + 45] < 3300       # held to 3/4 of a beat (352 ms)
        # the noise loses its highs: energy above 4 kHz against 300 Hz..2 kHz, while still faster than 1x
        assert abs(highs(start - 40)) < 2 and highs(start) < -10, (highs(start - 40), highs(start))
        assert highs(start + 110) > highs(start) + 5, (highs(start), highs(start + 110))     # open again
        rest = level_l[start + spin:start + spin + 130]      # the first 1.3 s of the pause
        dry = level_l[start - 60:start - 20].mean()
        if echo:                                             # it rings on, and falls
            tail = level_l[start + spin:start + spin + 280]          # 2.8 s, then PLAY
            parts = [tail[i:i + 47].mean() for i in range(0, 280 - 47, 47)]      # a beat each: 0.84 * 0.84
            print("tail", dry, parts)
            assert (rest > dry / 40).all() and rest.max() < dry
            assert all(0.55 < b / a < 0.85 for a, b in zip(parts, parts[1:])) and parts[-1] > dry / 200, parts
        else:
            assert (rest[5:] < 2).all(), rest
            gap = start + int(np.flatnonzero(level_l[start:start + 300] < 5)[0])
            # nothing but the slow, dull end of the spin before the silence
            assert np.abs(np.diff(a[gap * w - 1323:gap * w, 0])).max() < 1000
        back = start + spin + 150 + int(np.flatnonzero(level_l[start + spin + 150:] > dry / 2)[0])
        src = noise.astype(float)
        p0, c0 = _where(np, src, a[(start - 60) * w:(start - 60) * w + 8192, 0])
        p1, c1 = _where(np, src, a[(back + 60) * w:(back + 60) * w + 8192, 0])
        assert c0 > 0.95 and c1 > 0.95     # clean again
        assert p1 < p0 + 0.6 * fs                            # and further back than where the key was pressed
