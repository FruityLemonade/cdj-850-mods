# SPDX-License-Identifier: GPL-2.0-or-later
"""loop_load_reset on the CDJ-850 MAIN 1.13: loading a track clears the previous loop (#55).

* static: the one pool-word redirect (0x0C0D8320, read only at 0x0C0D829A, both outside the
  boot-critical closure), nothing else written outside the loader, composition with the loop mods;
* the compiled payload on the SH-2A interpreter: player_loop_exit runs first, then the cue/loop
  flags, the RELOOP beat count and the auto-loop beats are 0;
* live (QEMU + a baken stick, POSIX): a 4-beat loop on GRID128, pause, load GRID96. Stock keeps
  the old loop (RELOOP lit, RELOOP replays 4 beats on the new track); with the mod the new track
  starts as after the first load and RELOOP does nothing.
"""
import os
import struct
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
BASE = 0x0C000000
MODS = ["loop_load_reset"]
POOL, STOCK, READER = 0x0C0D8320, 0x0C0DB2E8, 0x0C0D829A
TRACK_LOAD = 0x0C0D7ED6
BEATS, D0EC, D0ED, D0EE, D155 = 0x0C1E1088, 0x0CE6D0EC, 0x0CE6D0ED, 0x0CE6D0EE, 0x0CE6D155
STATE_USB = 0x0CE6D25F
LED_B6 = 0x0C9D0AEA

needs_toolchain = pytest.mark.skipif(not payloadbuild.have_toolchain(), reason="sh-elf toolchain not installed")
needs_main = pytest.mark.skipif(not MAIN.is_file(), reason="extract/cdj850/main_unpacked.bin is not present (needs CDJ_EMULATOR)")


# ---- static ----

def _pool_readers(stock, pool):
    out = []
    for k in range(len(stock) // 2):
        op = struct.unpack_from(">H", stock, 2 * k)[0]
        if op & 0xF000 == 0xD000:
            pc = BASE + 2 * k
            if (pc & ~3) + 4 + (op & 0xFF) * 4 == pool:
                out.append(pc)
    return out


@needs_main
@needs_toolchain
def test_static_pool_word_outside_the_boot_critical_closure():
    import bootcrit
    stock = MAIN.read_bytes()
    report = {}
    out = patch_main.patch(stock, MODS, "cdj850", report)
    assert report["loop_load_reset"][0] == "applied"
    p = payloadbuild.build(["loop_load_reset"], "cdj850")
    o = POOL - BASE
    assert struct.unpack_from(">I", stock, o)[0] == STOCK
    assert struct.unpack_from(">I", out, o)[0] == payloadbuild.lookup(
        p.symbols, payloadbuild.gate_name("loop_load_reset_exit"))
    assert _pool_readers(stock, POOL) == [READER]
    # the reader is the last call of player_track_load: jsr @r3 with mov.b r13,@r6 in the delay slot
    assert struct.unpack_from(">3H", stock, READER - BASE) == (0xD321, 0x430B, 0x26D0)
    # player_track_load sets player_state 2 (loading) just before
    assert struct.unpack_from(">H", stock, TRACK_LOAD - BASE)[0] == 0x4DF0       # movmu.l r13,@-r15
    closure = bootcrit.closure(stock, BASE, byteorder=">")
    assert not closure.hit(o, o + 4)
    assert not closure.hit(READER - BASE, READER - BASE + 2)
    assert not closure.hit(STOCK - BASE, STOCK - BASE + 2)
    diff = [a for a in range(0x0C0C0000, 0x0C100000) if stock[a - BASE] != out[a - BASE]]
    assert all(POOL <= a < POOL + 4 for a in diff), [hex(a) for a in diff]


LOOP_MODS = ["quant_loops", "quant_loops_auto_send", "quant_loops_auto_send2", "quant_loops_auto_keep",
             "quant_loops_loop_in", "quant_loops_loop_out", "quant_loops_loop_out2", "quant_loops_tick",
             "quant_loops_blocks", "quant_loops_resize", "quant_loops_resize_req",
             "loop_resize", "loop_resize_tick", "loop_resize_memory", "loop_resize_req"]


@needs_main
@needs_toolchain
def test_composes_with_the_loop_mods():
    names = LOOP_MODS + MODS
    report = {}
    out = patch_main.patch(MAIN.read_bytes(), names, "cdj850", report)
    assert all(report[n][0] in ("applied", "present") for n in names), report
    p = payloadbuild.build(patch_main.payload_folders(names, "cdj850"), "cdj850")
    assert struct.unpack_from(">I", out, POOL - BASE)[0] == payloadbuild.lookup(
        p.symbols, payloadbuild.gate_name("loop_load_reset_exit"))


# ---- interpreter ----

LOG = 0x0DDFE000


def _mem(p):
    mem = Memory()
    mem.add(0x0DE00020, p.blob)
    mem.add(0x0DDFE000, bytes(0x2000))                    # stack, stub log
    mem.add(BEATS - 8, bytes(16))
    mem.add(D0EC - 4, bytes(0x80))                        # 0x0CE6D0E8..: D0EC, D0ED, D0EE, D155
    # player_loop_exit stand-in at 0x0C0DB2E8: log (1, r4) and return. The test calls
    # loop_load_reset_exit directly, not through its service-mode gate.
    ops = [0xD004,          # mov.l @(lit0),r0      LOG
           0xE101,          # mov #1,r1
           0x2012,          # mov.l r1,@r0
           0x1041,          # mov.l r4,@(4,r0)
           0x000B,          # rts
           0x0009]          # nop
    code = struct.pack(">%dH" % len(ops), *ops)
    code += bytes(0x0C0DB2E8 + 0x14 - (0x0C0DB2E8 + len(code)))
    code += struct.pack(">I", LOG)
    mem.add(STOCK, code)
    return mem


def _call(p, mem, name, *args):
    cpu = Sh2a(mem)
    cpu.r[15] = 0x0DDFFF00
    for i, a in enumerate(args):
        cpu.r[4 + i] = a & 0xFFFFFFFF
    cpu.run(payloadbuild.lookup(p.symbols, name), Sh2a.RET)
    return cpu


@needs_toolchain
def test_exit_runs_stock_then_clears_the_old_loop():
    p = payloadbuild.build(["loop_load_reset"], "cdj850")
    mem = _mem(p)
    for a, v in ((BEATS, 4), (D0EC, 1), (D0ED, 0), (D0EE, 1), (D155, 4)):
        mem.write(a, bytes([v]))
    _call(p, mem, "loop_load_reset_exit", 0x1234)
    assert (mem.u32(LOG), mem.u32(LOG + 4)) == (1, 0x1234)       # stock ran, r4 passed through
    assert [mem.read(a, 1)[0] for a in (BEATS, D0EC, D0ED, D0EE, D155)] == [0, 0, 0, 0, 0]


@needs_toolchain
def test_payload_has_no_fpu_code():
    p = payloadbuild.build(["loop_load_reset"], "cdj850")
    at = payloadbuild.lookup(p.symbols, "loop_load_reset_exit") - 0x0DE00020
    words = struct.unpack(">12H", p.blob[at:at + 24])
    assert not [w for w in words if w >> 12 == 0xF], [hex(w) for w in words]
    assert max(p.stack.values()) <= 96


# ---- live ----

def _scenario(flash):
    sys.path.insert(0, str(EMU / "scripts" / "debug"))
    import cdj850_trace as tr

    def until(d, want, key):
        for _ in range(4):
            if d.rb(STATE_USB) == want:
                return
            d.key(key)
            time.sleep(1.5)
        raise AssertionError((d.rb(STATE_USB), want))

    def snap(d):
        d.q("stop")
        v = {"beats": d.rb(BEATS), "d0ec": d.rb(D0EC), "d0ed": d.rb(D0ED), "d0ee": d.rb(D0EE),
             "d155": d.rb(D155), "state": d.rb(STATE_USB), "reloop_led": d.rb(LED_B6) & 1}
        d.q("cont")
        return v

    stick = Path(os.environ["CDJ850_TRACE_STICK"]) if os.environ.get("CDJ850_TRACE_STICK") else None
    if stick is None:
        import tempfile
        stick = Path(tempfile.mkdtemp()) / "trace.img"
        tr.build_stick(stick)
    res = {}
    with tr.Deck(stick, flash=flash) as d:
        d.wait_line("[GRID128]", timeout=300)
        time.sleep(3)
        until(d, 3, "play")
        time.sleep(3)
        d.key("beat_4")
        time.sleep(3)
        res["loop"] = snap(d)
        until(d, 5, "play")
        d.key("browse")
        time.sleep(2)
        n = len(d.lines)
        import cdj_panelsock
        import socket
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.sendto(b"0x03:1:0:rot", (cdj_panelsock.HOST, cdj_panelsock.port_for(d.keysock)))
        s.close()
        time.sleep(1)
        d.key("enter")
        d.wait_line("[GRID96]", timeout=120, start=n)
        time.sleep(3)
        res["loaded"] = snap(d)
        d.key("reloop")
        time.sleep(2)
        res["reloop"] = snap(d)
    return res


@needs_toolchain
@pytest.mark.skipif(not FLASH.is_file(), reason="extract/cdj850/flash_cdj850.bin is not present (needs CDJ_EMULATOR)")
def test_live_load_after_a_paused_loop(tmp_path):
    if os.name == "nt":
        pytest.skip("QMP socket descriptor inheritance requires POSIX")
    stock = _scenario(FLASH)
    assert stock["loop"]["beats"] == 4 and stock["loop"]["d0ed"] == 1
    assert stock["loaded"]["d0ec"] == 1 and stock["loaded"]["reloop_led"] == 1     # the bug
    assert stock["reloop"]["d0ed"] == 1 and stock["reloop"]["beats"] == 4          # old loop replayed
    flash = tmp_path / "flash.bin"
    flash.write_bytes(patch_main.patch_flash(FLASH.read_bytes(), MODS, "cdj850"))
    fixed = _scenario(flash)
    assert fixed["loop"]["beats"] == 4 and fixed["loop"]["d0ed"] == 1
    assert {k: fixed["loaded"][k] for k in ("beats", "d0ec", "d0ed", "d0ee", "d155", "reloop_led")} == \
        {"beats": 0, "d0ec": 0, "d0ed": 0, "d0ee": 0, "d155": 0, "reloop_led": 0}
    assert fixed["reloop"]["d0ed"] == 0 and fixed["reloop"]["beats"] == 0
