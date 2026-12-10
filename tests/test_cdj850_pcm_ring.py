# SPDX-License-Identifier: GPL-2.0-or-later
"""PCM ring wrap arithmetic on the CDJ-850 MAIN 1.13 (slot 2400 audit).

Stock facts these tests pin (docs/cdj850-modding.md, "PCM ring slots"):

* The IRQ7 feeder reads slots 0..2399 and wraps from 2399 to 0 (ring end = base + 2400 * 0x930), the
  read/write/behind indices 0x0C7F645C/645E/6460 and the sector table 0x0C750C3C are all mod 2400
  (FUN_0C008294, FUN_0C008634, FUN_0C00866E outside state 4, the ISR forward wrap, the writer's job
  counter 0x0CE5AC44).
* Only ``pcm_ring_write`` (0x0C0EFB9A) keeps a private slot (u16 0x0CE6DB94) that it wraps after slot
  2400 (``cmp/gt 2400``), so it has 2401 physical slots; a write that ran past slot 2399 inside one call
  would land in physical slot 2400 (base + 0x562380 = 0x0C74B05C, past the ring end and below the sector table) which nothing
  reads and no index names. Stock never does: the job layer clamps a decode job at the ring end, so the
  slot variable only *reads* 2400 between the last slot of the ring and the next set_sector(0) (seen live:
  CALL restart at slot 120, jobs of 300 sectors, the job at 2320 stops at 2399, slot var 2400, then
  set_sector(0)).

The interpreter tests below check the mods' mod-2400 arithmetic at and around that boundary: every
distance, jump and index stays in 0..2399, with the write index on either side of the wrap.
"""
import struct
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
from emu import EMU  # noqa: E402
sys.path.insert(0, str(ROOT / "mods"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import payloadbuild  # noqa: E402
import test_cdj850_block_loops as tb  # noqa: E402
import test_cdj850_quant_loops as tq  # noqa: E402

needs_toolchain = pytest.mark.skipif(not payloadbuild.have_toolchain(), reason="sh-elf toolchain not installed")

RING, READ_PTR, PLAY_SEC, WRITE_SEC = tb.RING, tb.READ_PTR, tb.PLAY_SEC, tb.WRITE_SEC
SLOTS = 2400
F0 = 50000                           # frame of slot 2300 in the layouts below


def _deck():
    d = tb.Deck(tq.GRIDS["128 @0.35"])
    d.mem.write(tb.LOOP_ACTIVE, b"\x00")
    return d


def _layout(d, first_slot=2300, first_frame=F0):
    """Consecutive frames from `first_slot`, wrapping 2399 -> 0 (the stock ring's logical order)."""
    for s in range(SLOTS):
        d.set_table(s, first_frame + (s - first_slot) % SLOTS)


def _frame(slot, first_slot=2300, first_frame=F0):
    return first_frame + (slot - first_slot) % SLOTS


def _park(d, slot, write, block=0):
    d.mem.put32(READ_PTR, RING + slot * 0x930 + block * 0x150)
    d.mem.write(PLAY_SEC, struct.pack(">H", slot))
    d.mem.write(WRITE_SEC, struct.pack(">H", write))


def _jump(d, frame, block=0):
    return d.call("c850_ring_jump", frame * 7 + block) & 0xFF


def _where(d):
    return struct.unpack(">H", d.mem.read(PLAY_SEC, 2))[0], d.mem.u32(READ_PTR)


@needs_toolchain
@pytest.mark.parametrize("cur,write", [
    (2390, 10),      # write index already wrapped past 2399, play sector still before it
    (2399, 5),       # play on the last slot
    (0, 50),         # play just after the wrap
    (2398, 0),       # write index exactly on the wrap (4 sectors only to 2399, none past)
    (2300, 2399),    # write index on the last slot
])
def test_ring_jump_forward_across_the_wrap(cur, write):
    d = _deck()
    _layout(d)
    have = (write - cur) % SLOTS
    for ahead in range(0, have + 6):
        _park(d, cur, write, block=3)
        want = (cur + ahead) % SLOTS
        ok = _jump(d, _frame(cur) + ahead, block=5)
        if ahead + 2 <= have:
            assert ok == 1, (cur, write, ahead)
            assert _where(d) == (want, RING + want * 0x930 + 5 * 0x150), (cur, write, ahead)
        else:
            assert ok == 0, (cur, write, ahead)
            assert _where(d) == (cur, RING + cur * 0x930 + 3 * 0x150), (cur, write, ahead)   # untouched


@needs_toolchain
@pytest.mark.parametrize("cur", [3, 0, 1, 2399, 1200])
def test_ring_jump_backward_across_the_wrap(cur):
    d = _deck()
    _layout(d)
    for behind in range(1, 12):
        _park(d, cur, (cur + 500) % SLOTS)
        want = (cur - behind) % SLOTS
        assert _jump(d, _frame(cur) - behind, block=2) == 1, (cur, behind)
        assert _where(d) == (want, RING + want * 0x930 + 2 * 0x150), (cur, behind)


@needs_toolchain
def test_ring_jump_rejects_a_frame_the_table_does_not_hold():
    """The table check is what makes a skipped or stale slot a miss, not a wrong jump."""
    d = _deck()
    _layout(d)
    _park(d, 2395, 40)
    d.set_table(1, 777)                    # slot 1 does not hold the frame its position implies
    assert _jump(d, _frame(2395) + 6) == 0
    assert _where(d) == (2395, RING + 2395 * 0x930)
    assert _jump(d, _frame(2395) + 5) == 1  # slot 0 still does


@needs_toolchain
def test_ring_jump_write_index_on_last_slot_is_not_out_of_bounds():
    """A write index that read 2400 would make (write - read) mod 2400 equal the true distance
    unless the read index is 0, so the jump must not read or write past slot 2399."""
    d = _deck()
    _layout(d)
    _park(d, 10, SLOTS)                     # 645E = 2400 (transient value of a 2401-slot counter)
    for ahead in (0, 1, 100, 2288):          # 2288: the last slot (2298) whose frame follows slot 10's
        _park(d, 10, SLOTS)
        assert _jump(d, _frame(10) + ahead) == 1, ahead
        s, ptr = _where(d)
        assert (s, ptr) == (10 + ahead, RING + (10 + ahead) * 0x930), ahead
        assert 0 <= s < SLOTS and RING <= ptr < RING + SLOTS * 0x930


# ---- stock pcm_ring_write: the slot variable, driven in the interpreter ------------------------------

MAIN = EMU / "extract" / "cdj850" / "main_unpacked.bin"
needs_main = pytest.mark.skipif(not MAIN.is_file(), reason="extract/cdj850/main_unpacked.bin is not present (needs CDJ_EMULATOR)")
BASE = 0x0C000000
PRW, PRW_SET = 0x0C0EFB9C, 0x0C0EFB8E       # pcm_ring_write entered after its movmu.l push (not in sh2a.py)
PRW_END = 0x0C0EFC0A                 # its movmu.l pop
MEMCPY = 0x0C1100B8                 # the memcpy pcm_ring_write calls (hooked: copies in Python)
WSLOT, WPOS = 0x0CE6DB94, 0x0CE6DB90
SLOT_BYTES = 0x930
FRAMES = 588                        # frames per slot


def _prw_machine():
    from sh2a import Memory, Sh2a
    img = MAIN.read_bytes()
    lo, hi = PRW_SET, 0x0C0EFC20
    mem = Memory()
    mem.add(lo, img[lo - BASE:hi - BASE])                      # pcm_ring_set_sector, pcm_ring_write and its pool
    mem.add(WPOS, bytes(8))
    mem.add(RING, bytes((SLOTS + 2) * SLOT_BYTES))             # the ring plus the spare physical slot 2400
    mem.add(0x0CF00000, bytes(FRAMES * 4 * 4))                 # source samples
    return mem, Sh2a(mem)


def _prw_call(mem, cpu, pc, **regs):
    for k, v in regs.items():
        cpu.r[int(k[1:])] = v
    cpu.pr = cpu.RET
    stop = PRW_END if pc == PRW else cpu.RET
    while pc != stop:
        if pc == MEMCPY:                                       # jsr memcpy(r4 dst, r5 src, r6 bytes)
            mem.write(cpu.r[4], mem.read(cpu.r[5], cpu.r[6]))
            pc = cpu.pr
            continue
        pc = cpu.step(pc)
        assert cpu.steps < 100000


@needs_main
def test_stock_pcm_ring_write_slot_variable_runs_to_2400():
    """The writer wraps its private slot after 2400, not 2399: 2401 physical slots."""
    mem, cpu = _prw_machine()
    src = 0x0CF00000
    _prw_call(mem, cpu, PRW_SET, r4=2399)
    assert (mem.u16(WSLOT), mem.u32(WPOS)) == (2399, 0)
    mem.write(src, b"\xaa" * (FRAMES * 4))
    _prw_call(mem, cpu, PRW, r4=src, r5=FRAMES)               # fills slot 2399 completely
    assert (mem.u16(WSLOT), mem.u32(WPOS)) == (2400, 0)       # the variable now names a slot no index does
    assert mem.read(RING + 2399 * SLOT_BYTES, SLOT_BYTES) == b"\xaa" * SLOT_BYTES
    assert mem.read(RING + 2400 * SLOT_BYTES, SLOT_BYTES) == bytes(SLOT_BYTES)   # nothing written past the ring
    mem.write(src, b"\xbb" * (FRAMES * 4))
    _prw_call(mem, cpu, PRW, r4=src, r5=FRAMES)               # a write that does not set_sector(0) first
    assert (mem.u16(WSLOT), mem.u32(WPOS)) == (0, 0)          # wraps after slot 2400
    assert mem.read(RING + 2400 * SLOT_BYTES, SLOT_BYTES) == b"\xbb" * SLOT_BYTES   # landed in the spare slot
    assert mem.read(RING, SLOT_BYTES) == bytes(SLOT_BYTES)    # slot 0, the logical successor, got nothing


@needs_main
def test_stock_pcm_ring_write_set_sector_resets_slot_and_position():
    """A job's set_sector(n) is what brings the variable back into 0..2399 after it reached 2400."""
    mem, cpu = _prw_machine()
    _prw_call(mem, cpu, PRW_SET, r4=2399)
    _prw_call(mem, cpu, PRW, r4=0x0CF00000, r5=FRAMES)
    assert mem.u16(WSLOT) == 2400
    _prw_call(mem, cpu, PRW_SET, r4=0)
    assert (mem.u16(WSLOT), mem.u32(WPOS)) == (0, 0)
