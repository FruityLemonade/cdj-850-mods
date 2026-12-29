# SPDX-License-Identifier: GPL-2.0-or-later
"""usbb_link's quantized Play on the SH-2A interpreter: a cued Beat Sync follower whose PLAY press
is up to a quarter beat late starts at once (the beat snap makes up the lateness) instead of on the
next beat; an earlier press still waits for the beat it was meant for."""
import struct
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "mods"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import payloadbuild  # noqa: E402
import test_cdj850_quant_loops as tq  # noqa: E402
from test_cdj850_hot_cues import _stub  # noqa: E402

needs_toolchain = pytest.mark.skipif(not payloadbuild.have_toolchain(), reason="sh-elf toolchain not installed")

PERIOD = 469                   # ms a beat, 128 BPM
BEAT_AT = 8 * PERIOD           # the master beat the press is meant for
PLAY = 0x2000
TICK, PLAY_FRAME, K0 = 0x0CE49F54, 0x0C7F647C, 0x0CE6CA08
KEYS = 0x0DDFF800              # held, pressed and owned words
CUED, FOLLOWING = 6, 2
GRANTED = 0x10000 | 0x20000 | 0x8000 | 128 * 25   # supported, beat control, this deck follows


@pytest.fixture(scope="module")
def payload():
    return payloadbuild.build(["usbb_link"], "cdj850")


def press(p, offset):
    """Press PLAY `offset` ms from the master's beat: (snap pending, play start - beat in ms)."""
    entries = tq.GRIDS["128 @0.35"]
    mem = tq._mem(p, entries, state=CUED)
    mem.add(0x0CE6C900, bytes(0x900 - 0x48))             # K0..K2, UI lock, speed (up to D1B8)
    mem.add(0x0CE649A0, bytes(0x30))                     # BPM Lock off
    mem.add(0x0C7F6400, bytes(0x400))                    # feeder words
    mem.add(TICK, bytes(4))
    _stub(mem, 0x0C0C688A, "rts\nmov #0,r0")             # irq_save_mask
    _stub(mem, 0x0C0C6894, "rts\nnop")                   # irq_restore_sr
    mem.write(0x0C7F6627, b"\x05")                       # the cue's prefill is done
    mem.put32(PLAY_FRAME, 237)                           # 3160 ms, 2 ms before beat 6

    def put(name, value, size=4):
        mem.write(payloadbuild.lookup(p.symbols, name), value.to_bytes(size, "big"))

    def get(name):
        return mem.read(payloadbuild.lookup(p.symbols, name), 1)[0]

    def at(now):                                         # the master's clock, matching the cue on a beat
        mem.put32(TICK, now)
        put("phase_peer", (now * 1024 // PERIOD & 0xFFF) << 16 | PERIOD)
        put("phase_peer_at", now)

    put("usbb_link_status", 0)
    put("host_ready", 1)
    put("tempo_reference", GRANTED)
    put("usbb_tempo_state", FOLLOWING)
    put("beat_enabled", 1, 1)
    put("link_mounted", 1, 1)
    now = BEAT_AT + offset
    at(now)
    mem.write(KEYS, struct.pack(">9H", PLAY, 0, 0, PLAY, 0, 0, 0, 0, 0))
    tq._call(p, mem, "sync_keys", KEYS, KEYS + 6, KEYS + 12)
    owned = mem.u16(KEYS + 12) & PLAY
    snap = get("beat_snap_pending")
    if not owned:                                        # the stock handler gets the press
        return snap, offset
    assert get("play_queued")
    while not mem.u16(K0) & PLAY:
        now += 10
        at(now)
        tq._call(p, mem, "usbb_quantized_play_tick", 1)
        assert now < BEAT_AT + 3 * PERIOD
    return get("beat_snap_pending"), now - BEAT_AT


@needs_toolchain
@pytest.mark.parametrize("offset", [0, 5, 20, 50, 100])
def test_late_press_plays_at_once_and_snaps(payload, offset):
    assert press(payload, offset) == (1, offset)


@needs_toolchain
@pytest.mark.parametrize("offset", [-300, -100, -50])
def test_early_press_waits_for_its_beat(payload, offset):
    snap, start = press(payload, offset)
    assert snap == 0 and -20 <= start <= 10


@needs_toolchain
def test_press_past_a_quarter_beat_waits_for_the_next(payload):
    snap, start = press(payload, 150)
    assert snap == 0 and PERIOD - 20 <= start <= PERIOD + 10
