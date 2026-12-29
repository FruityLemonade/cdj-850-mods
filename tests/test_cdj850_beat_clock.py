# SPDX-License-Identifier: GPL-2.0-or-later
"""usbb_link's beat clock on the SH-2A interpreter: while a track plays it follows the PCM read
pointer (1.9 ms blocks), also across a loop wrap that play_frame has not caught up with; paused,
cued or with a read pointer outside its sector it uses play_frame (13.3 ms)."""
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

PLAY_FRAME, READ_INDEX, READ_PTR = 0x0C7F647C, 0x0C7F645C, 0x0C7F6470
RING, SECTOR, BLOCK = 0x0C1E8E5C, 0x930, 0x150
PLAYING, LOOPING, PAUSED, CUED = 3, 4, 5, 6
SECTORS = 40


@pytest.fixture(scope="module")
def payload():
    return payloadbuild.build(["usbb_link"], "cdj850")


def deck(p, state=PLAYING):
    mem = tq._mem(p, tq.const_grid(128.0, 0, 64), state=state)
    mem.add(0x0C7F6400, bytes(0x400))                    # feeder words
    mem.add(tq.SECTOR_TABLE, b"".join(struct.pack(">4I", f, 0, 0, 0) for f in range(SECTORS)))
    _stub(mem, 0x0C0C688A, "rts\nmov #0,r0")             # irq_save_mask
    _stub(mem, 0x0C0C6894, "rts\nnop")                   # irq_restore_sr
    _stub(mem, 0x0C00851E, "shll2 r4\nshll2 r4\nmov.l 1f,r0\nadd r4,r0\nmov.l @r0,r0\nrts\nnop\n"
                           ".align 2\n1: .long %#x\n" % tq.SECTOR_TABLE)
    mem.write(0x0C7F6627, b"\x03")                       # audio state: play
    return mem


def at(mem, frame, block, *, play_frame, offset=0):
    mem.write(READ_INDEX, struct.pack(">H", frame))
    mem.put32(READ_PTR, RING + frame * SECTOR + block * BLOCK + offset)
    mem.put32(PLAY_FRAME, play_frame)


def phase(p, mem):
    return tq._call(p, mem, "usbb_grid_clock") >> 16


def expected(blocks):
    """1/1024 beat at a block, from the time to the nearest ms on a 469 ms beat."""
    return ((blocks * 40 + 10) // 21) * 1024 // 469


@needs_toolchain
@pytest.mark.parametrize("state", [PLAYING, LOOPING])
def test_playing_clock_follows_each_pcm_block(payload, state):
    mem = deck(payload, state)
    seen = []
    for b in range(21):
        at(mem, b // 7, b % 7, play_frame=0)
        seen.append(phase(payload, mem))
    assert seen == [expected(b) for b in range(21)]


@needs_toolchain
def test_loop_wrap_is_seen_before_play_frame_moves(payload):
    mem = deck(payload, LOOPING)
    at(mem, 3, 2, play_frame=35)                         # back at the loop in, play_frame still at the out
    assert phase(payload, mem) == expected(23)


@needs_toolchain
def test_reverse_pointer_stays_in_its_block(payload):
    mem = deck(payload)
    at(mem, 5, 3, play_frame=6, offset=BLOCK - 4)        # reverse reads a block from its last sample
    assert phase(payload, mem) == expected(38)


@needs_toolchain
@pytest.mark.parametrize("state", [PAUSED, CUED])
def test_stopped_clock_uses_play_frame(payload, state):
    mem = deck(payload, state)
    at(mem, 9, 4, play_frame=3)                          # the pause stutter moves the pointer
    assert phase(payload, mem) == 40 * 1024 // 469


@needs_toolchain
@pytest.mark.parametrize("index,ptr", [(2, 0), (2, RING + 3 * SECTOR), (2400, RING + 2400 * SECTOR)])
def test_pointer_outside_its_sector_uses_play_frame(payload, index, ptr):
    mem = deck(payload)
    mem.write(READ_INDEX, struct.pack(">H", index))
    mem.put32(READ_PTR, ptr)
    mem.put32(PLAY_FRAME, 3)
    assert phase(payload, mem) == 40 * 1024 // 469
