# SPDX-License-Identifier: GPL-2.0-or-later
"""fast_prefill on the CDJ-850 MAIN 1.13: a 180-sector ring prefill after a USB CALL.

* static: the one PoolRedirect of 0x0C0F54D8 (FUN_0C008C8A, read only at 0x0C0F534C), shared
  with hot_cues_prefill through c850_ring_request, a gated boot pool that validate.py accepts,
  and the same image with hot_cues in either order.
* interpreter: c850_ring_request turns FUN_0C008C8A(4, .., 400, 120, ..) into 180 and passes
  every other request through, alone and with hot_cues (whose cached cue restore still sees the
  stock 400, and whose own hot-cue CALL count passes through unchanged).
* live (QEMU): a MEMORY CALL on the GRID128 stick sends 180 instead of 400, and playback
  resumes sooner than with stock.
"""
import os
import socket
import struct
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
from emu import EMU  # noqa: E402
sys.path.insert(0, str(ROOT / "mods"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import modelfw  # noqa: E402
import patch_main  # noqa: E402
import payloadbuild  # noqa: E402
import sigpatch  # noqa: E402
from sh2a import Memory, Sh2a  # noqa: E402

MAIN = EMU / "extract" / "cdj850" / "main_unpacked.bin"
FLASH = EMU / "extract" / "cdj850" / "flash_cdj850.bin"
BASE = 0x0C000000
PATCH = modelfw.mod_patch("fast_prefill", "cdj850")
NAMES = ["fast_prefill"]
POOL, REQUEST, READER = 0x0C0F54D8, 0x0C008C8A, 0x0C0F534C

needs_main = pytest.mark.skipif(not MAIN.is_file(), reason="extract/cdj850/main_unpacked.bin is not present (needs CDJ_EMULATOR)")
needs_toolchain = pytest.mark.skipif(not payloadbuild.have_toolchain(), reason="sh-elf toolchain not installed")


def u32(data, addr):
    return struct.unpack_from(">I", data, addr - BASE)[0]


def loaders(data, addr):
    out = []
    for a in range(max(BASE, addr - 1024), addr, 2):
        op = struct.unpack_from(">H", data, a - BASE)[0]
        if op & 0xF000 == 0xD000 and (a & ~3) + 4 + (op & 0xFF) * 4 == addr:
            out.append(a)
    return out


def test_registry_and_mod_conf():
    assert list(PATCH.MODS) == NAMES
    assert PATCH.PAYLOAD_COMMON == ("c850_ring_req",)
    r = PATCH.MODS["fast_prefill"]
    assert isinstance(r, sigpatch.PoolRedirect) and r.old == REQUEST
    assert r.routine == "payload:c850_ring_request"
    hc = modelfw.mod_patch("hot_cues", "cdj850")
    assert hc.MODS["hot_cues_prefill"].routine == r.routine and "c850_ring_req" in hc.PAYLOAD_COMMON
    assert hc.MODS["hot_cues_prefill"].anchor.sig == r.anchor.sig
    conf = (ROOT / "mods" / "fast_prefill" / "mod.conf").read_text()
    assert "MOD_ENV=CDJ_MAIN_FAST_PREFILL\n" in conf and "MOD_DEFAULT=off" in conf


@needs_main
@needs_toolchain
def test_gated_boot_pool_and_together_with_hot_cues():
    import validate
    from players.cdj850 import GATED_BOOT_POOLS, MAIN_PROFILE
    stock = MAIN.read_bytes()
    assert u32(stock, POOL) == REQUEST and loaders(stock, POOL) == [READER]
    assert POOL in GATED_BOOT_POOLS
    report, spans = {}, {}
    out = patch_main.patch(stock, patch_main.with_loader(NAMES, "cdj850"), "cdj850", report, spans)
    assert report["fast_prefill"][0] == "applied", report
    p = payloadbuild.build(patch_main.payload_folders(NAMES, "cdj850"), "cdj850")
    assert u32(out, POOL) == payloadbuild.lookup(p.symbols, "__gate_c850_ring_request")
    rep = validate.Report()
    validate.check_main_image(stock, out, MAIN_PROFILE, spans, rep, gated_boot_pools=GATED_BOOT_POOLS)
    assert rep.exit_code == 0, rep.text()
    hc = list(modelfw.mod_patch("hot_cues", "cdj850").MODS)
    a = patch_main.patch(stock, patch_main.with_loader(NAMES + hc, "cdj850"), "cdj850")
    b = patch_main.patch(stock, patch_main.with_loader(hc + NAMES, "cdj850"), "cdj850")
    assert a == b


# ---- interpreter ----

LOG, SP = 0x0DDFE000, 0x0DDFFF00
# the stand-in records kind, p2, max, pos, count, start, p7 and counts its calls. FUN_0C008C8A is
# 2 mod 4: a nop in front, then 15 instructions, so the literal (disp 7) lands 4-aligned.
STAND_IN = (0xD007,          # mov.l 1f,r0
            0x2042,          # mov.l r4,@r0
            0x1051,          # mov.l r5,@(4,r0)
            0x1062,          # mov.l r6,@(8,r0)
            0x1073,          # mov.l r7,@(12,r0)
            0x61F2,          # mov.l @r15,r1
            0x1014,          # mov.l r1,@(16,r0)
            0x51F1,          # mov.l @(4,r15),r1
            0x1015,          # mov.l r1,@(20,r0)
            0x51F2,          # mov.l @(8,r15),r1
            0x1016,          # mov.l r1,@(24,r0)
            0x5107,          # mov.l @(28,r0),r1
            0x7101,          # add #1,r1
            0x000B,          # rts
            0x1017)          # mov.l r1,@(28,r0)


def _mem(p):
    mem = Memory()
    mem.add(0x0DE00020, p.blob)
    mem.add(0x0DDFE000, bytes(0x2000))
    mem.add(0x0CE49F00, bytes(0x100))                       # the 1 ms tick
    mem.add(0x0CE6D000, bytes(0x800))
    mem.add(0x0C7F6000, bytes(0x1000))
    assert REQUEST & 3 == 2 and len(STAND_IN) == 15
    mem.add(REQUEST & ~3, b"\x00\x09" + struct.pack(">15H", *STAND_IN) + struct.pack(">I", LOG))
    return mem


def _request(p, mem, kind, count, start, p2=7, mx=1, pos=0x0DDFE800, p7=3):
    for i, a in enumerate((count, start, p7)):
        mem.put32(SP + 4 * i, a)
    cpu = Sh2a(mem)
    cpu.r[15] = SP
    cpu.r[4], cpu.r[5], cpu.r[6], cpu.r[7] = kind, p2, mx, pos
    cpu.run(payloadbuild.lookup(p.symbols, "c850_ring_request"), Sh2a.RET)
    return struct.unpack(">8I", mem.read(LOG, 32))


def _sym(p, mem, name):
    return mem.u32(payloadbuild.lookup(p.symbols, name))


@needs_toolchain
@pytest.mark.parametrize("with_hot_cues", [False, True], ids=["alone", "hot_cues"])
def test_interpreter_prefill_is_180_and_others_pass(with_hot_cues):
    names = NAMES + (list(modelfw.mod_patch("hot_cues", "cdj850").MODS) if with_hot_cues else [])
    p = payloadbuild.build(patch_main.payload_folders(names, "cdj850"), "cdj850")
    mem = _mem(p)
    mem.put32(0x0CE49F54, 1234)
    log = _request(p, mem, 4, 400, 120)
    assert log == (4, 7, 1, 0x0DDFE800, 180, 120, 3, 1)
    assert _sym(p, mem, "fast_prefill_shortened") == 1 and _sym(p, mem, "fast_prefill_tick") == 1234
    assert _sym(p, mem, "fast_prefill_count_last") == 180
    # everything else as asked: other kinds, counts, start slots (the SEARCH release is 4/300/0)
    for kind, count, start in ((4, 300, 0), (4, 30, 510), (1, 400, 120), (4, 400, 0), (5, 120, 2280)):
        assert _request(p, mem, kind, count, start)[4:6] == (count, start)
    assert _sym(p, mem, "fast_prefill_shortened") == 1
    # a setting below the floor is raised to 180, 0 or >= 400 is stock
    a = payloadbuild.lookup(p.symbols, "fast_prefill_sectors")
    for setting, want in ((100, 180), (250, 250), (0, 400), (400, 400)):
        mem.put32(a, setting)
        assert _request(p, mem, 4, 400, 120)[4] == want, setting
    if with_hot_cues:
        # hot_cues' own shortening comes first and its count (not 400) passes through
        mem.put32(a, 180)
        mem.put32(payloadbuild.lookup(p.symbols, "hot_cues_on"), 1)
        mem.put32(payloadbuild.lookup(p.symbols, "hot_cues_prefill"), 220)
        mem.write(payloadbuild.lookup(p.symbols, "hc_prefill_armed"), b"\x01")
        assert _request(p, mem, 4, 400, 120)[4] == 220
        assert _sym(p, mem, "hot_cues_prefills") == 1 and _sym(p, mem, "hot_cues_prefill_last") == 220


# ---- live ----

CALL_AT = 22000                                     # guest ms (LOAD_SCRIPT, play at 16000)
SCRIPT_TAIL = ",16000:play:400,%d:call_next:300" % CALL_AT
PLAY_SECTOR = 0x0C7F645C                            # u16 ring read index


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _call_resume(image, flash):
    """Breaks on FUN_0C008C8A: the count of the CALL's kind-4 request from slot 120, and the guest
    ms from it until the ring's read index moves off slot 120 (playback resumed)."""
    sys.path.insert(0, str(EMU / "scripts" / "debug"))
    import cdj850_trace as tr
    port = _free_port()
    with tr.Deck(image, script=tr.LOAD_SCRIPT + SCRIPT_TAIL, flash=flash, gdb_port=port):
        g = tr.Gdb(port)
        assert g.cmd("Z0,%x,2" % REQUEST) == "OK"
        g._send("c")
        t0, count = time.monotonic(), None
        while time.monotonic() - t0 < 900:
            g._recv(600)
            r = g.regs()
            k, start = struct.unpack(">II", g.mem(r["r15"], 8))
            if r["r4"] == 4 and start == 120:
                count = k
                break
            g.cmd("z0,%x,2" % REQUEST)
            g.cmd("s")
            g.cmd("Z0,%x,2" % REQUEST)
            g._send("c")
        assert count is not None, "no CALL prefill request"
        tick = lambda: struct.unpack(">I", g.mem(0x0CE49F54, 4))[0]   # noqa: E731
        t_req = tick()
        g.cmd("z0,%x,2" % REQUEST)
        # step the guest in short slices until the read index leaves the prefill's first slot
        resumed = None
        while time.monotonic() - t0 < 1500:
            g._send("c")
            time.sleep(0.05)
            g.stop()
            play = struct.unpack(">H", g.mem(PLAY_SECTOR, 2))[0]
            if 120 < play < 120 + 400:
                resumed = tick() - t_req
                break
        g._send("c")
    assert resumed is not None, "playback did not resume"
    return count, resumed


@pytest.mark.skipif(not FLASH.is_file(), reason="extract/cdj850/flash_cdj850.bin is not present (needs CDJ_EMULATOR)")
@needs_toolchain
def test_live_memory_call_prefills_180_and_resumes_sooner(tmp_path):
    if os.name == "nt":
        pytest.skip("QMP socket descriptor inheritance requires POSIX")
    sys.path.insert(0, str(EMU / "scripts" / "debug"))
    import cdj850_trace as tr
    if not (EMU / "tools" / "baken" / "baken").exists():
        pytest.skip("tools/baken/baken is needed for the GRID128 stick")
    image = tmp_path / "grid.img"
    tr.build_stick(image)
    mod = tmp_path / "fast_prefill.bin"
    mod.write_bytes(patch_main.patch_flash(FLASH.read_bytes(), patch_main.with_loader(NAMES, "cdj850"), "cdj850"))
    stock_count, stock_ms = _call_resume(image, FLASH)
    mod_count, mod_ms = _call_resume(image, mod)
    assert (stock_count, mod_count) == (400, 180)
    assert mod_ms < stock_ms, (stock_ms, mod_ms)
