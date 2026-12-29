# SPDX-License-Identifier: GPL-2.0-or-later
"""CONTROL-port deck-to-deck sync (mods/control_sync) and shared c850_sync seam on CDJ-850 MAIN 1.13.

* static: tick_1ms pool 0x0C0B9300 is outside bootcrit.closure(); standalone control_sync and
  combined control_sync + usbb_link pass validate.check_main_image; shared pool words report
  'shared'; payload has no FPU code and every stack frame <= 512 bytes.
* interpreter (tests/sh2a.py): UTILITY CONTROL SYNC item (order 55, default OFF), MODSET.DAT bit
  0x40000u, stock 0x0C0D6844 neutralization & ON->OFF cleanup with RC rise tail, two-deck virtual
  wire across t_rise in (0, 15, 26) ms (IDLE_CLAIM_MS, c850_read_pos deadline TX, 1-beat & 1/2-beat
  loops, PULSE_CLAIM 165 ms overlap with 40 ms DOWNBEAT, stuck-LOW fault >220 ms, simultaneous Play
  tie-break, PULSE_STOP 80 ms handoff, reverse/scratch transient pause, >15% outlier rejection,
  usbb_link priority/yield, and usbb_phase_display double-call idempotency).
"""
import json
import os
import socket
import struct
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
from emu import EMU  # noqa: E402
sys.path.insert(0, str(ROOT / "mods"))
sys.path.insert(0, str(ROOT / "vendor" / "scripts" / "firmware"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import bootcrit  # noqa: E402
import c850loader as L  # noqa: E402
import patch_main  # noqa: E402
import payloadbuild  # noqa: E402
import sigpatch  # noqa: E402
import validate  # noqa: E402
from players.cdj850 import GATED_BOOT_POOLS, MAIN_PROFILE  # noqa: E402
from sh2a import Memory, Sh2a  # noqa: E402
from test_cdj850_hot_cues import _logger, _stub  # noqa: E402

MAIN = EMU / "extract" / "cdj850" / "main_unpacked.bin"
FLASH = EMU / "extract" / "cdj850" / "flash_cdj850.bin"
BASE = 0x0C000000
TICK_POOL = 0x0C0B9300
PLAYER_TICK_1MS = 0x0C0D6844
TICK_MS = 0x0CE49F54
STANDBY_SECONDS = 0x0C1E10AE

PFDRL = 0xFFFE3A82
PFPRL = 0xFFFE3A9E
PFDRL_SHADOW = 0x0CEE34B6
PFPRL_SHADOW = 0x0CEE34BA
CONT1_CNT = 0x0C1E1084
CONT2_CNT = 0x0C1E1085
CONT1_ARMED = 0x0CE6D0F8
CONT2_ARMED = 0x0CE6D0F9
CONT1_PLAY = 0x0CE6D122
CONT2_CUE = 0x0CE6D123
RELAY_TX_MS = 0x0CE6C9D0

SOURCE_INDEX = 0x0CE6D252
IS_USB_MODE = 0x0CE6D25A
PLAYER_STATE_USB = 0x0CE6D25F
AUDIO_STATE = 0x0C7F6627
AUDIO_REVERSE = 0x0C7F666C
AUDIO_LOOP_PLAYING = 0x0C7F6674
LOOP_IN_FRAME = 0x0C7F6498
LOOP_OUT_FRAME = 0x0C7F64B0
SPEED_SUBSTATE = 0x0CE6CA9D
DSP_TARGET_SPEED = 0x0CE6C940
PLAY_FRAME = 0x0C7F647C
RING_READ_INDEX = 0x0C7F645C
RING_WRITE_INDEX = 0x0C7F645E
PCM_READ_PTR = 0x0C7F6470
PCM_RING_BASE = 0x0C1E8E5C
PCM_SECTOR_BYTES = 0x930
PCM_BLOCK_BYTES = 0x150
TEMPO_RANGE = 0x0CE6D0E1
PITCH = 0x0CE6CA50
UI_LOCK = 0x0CE6D151
JOG_TOUCHED = 0x0CE6D0F3
GRID_CTX = 0x0C9D24FC
SETTINGS = 0x0C9DA23C
ROWS = 0x0C9D0B18
DISPLAY_MODE = 0x0C9D0AF8
INFO_CURSOR = 0x0CE6D1E4
INFO_COUNT = 0x0CE6D1E5
INFO_TRACK = 0x0C9D1D96
DB_RECORDS = 0x0C9D44D4
K0, K1, K2 = 0x0CE6CA08, 0x0CE6CA0A, 0x0CE6CA0C
LEVEL, CURSOR, TIMEOUT = 0x0C1E108C, 0x0C1E108D, 0x0C1E1078
LOG = 0x0DDFE000
CTX = 0x0DDFD800
FILE_BUF = 0x0DDFDC00

FLAG_CONTROL_SYNC = 0x40000
ROLE_LISTENING, ROLE_MASTER, ROLE_FOLLOWER = 0, 1, 2
TEMPO_REF_GRANTED = 0x8000
TEMPO_REF_MASTER = 0xC000
TEMPO_REF_SUPPORTED = 0x10000
TEMPO_REF_BEAT_CONTROL = 0x20000
TEMPO_REF_REVISION = 0x40000
DSP_ONE = 0x080000

K0_BEAT_SELECT = 0x0040
K1_MASTER_TEMPO = 0x0100

CSYNC_MODS = [
    "control_sync", "control_sync_tick", "control_sync_keys",
    "control_sync_utility_scroll", "control_sync_utility_select",
    "control_sync_usb_settings", "control_sync_tempo_pitch",
    "control_sync_phase_tx", "control_sync_tempo_display",
    "control_sync_tempo_flash", "control_sync_phase_display",
]
USBB_MODS = [
    "usbb_link", "usbb_link_irq", "usbb_link_source", "usbb_link_keys",
    "usbb_link_display", "usbb_phase_display", "usbb_phase_tx",
    "usbb_tempo_keys", "usbb_tempo_pitch", "usbb_tempo_display",
    "usbb_tempo_flash", "usbb_save_cue", "usbb_delete_cue",
    "usbb_store_memory_cue", "usbb_remove_memory_cue",
    "usbb_remove_legacy_cue", "usbb_record_history", "usbb_prepare_toggle",
]

needs_toolchain = pytest.mark.skipif(not payloadbuild.have_toolchain(), reason="sh-elf toolchain not installed")
needs_main = pytest.mark.skipif(not MAIN.is_file(), reason="extract/cdj850/main_unpacked.bin is not present (needs CDJ_EMULATOR)")


# ---- static checks ----

@needs_main
@needs_toolchain
@pytest.mark.parametrize("names,folders", [
    (CSYNC_MODS, ["control_sync"]),
    (CSYNC_MODS + USBB_MODS, ["control_sync", "usbb_link"]),
])
def test_control_sync_patches_and_validates(names, folders):
    stock = MAIN.read_bytes()
    closure = bootcrit.closure(stock, BASE, byteorder=">")
    assert not closure.hit(TICK_POOL - BASE, TICK_POOL - BASE + 4)
    assert TICK_POOL not in GATED_BOOT_POOLS

    report, spans = {}, {}
    out = patch_main.patch(stock, patch_main.with_loader(names, "cdj850"), "cdj850", report, spans)
    assert {report[n][0] for n in names} == {"applied"}, report
    p = payloadbuild.build(folders, "cdj850")
    gate = payloadbuild.lookup(p.symbols, payloadbuild.gate_name("csync_tick_1ms"))
    assert struct.unpack_from(">I", stock, TICK_POOL - BASE)[0] == PLAYER_TICK_1MS
    assert struct.unpack_from(">I", out, TICK_POOL - BASE)[0] == gate
    if len(folders) == 2:
        assert report["usbb_tempo_keys"][1] == "shared with control_sync_keys"
        assert report["usbb_tempo_pitch"][1] == "shared with control_sync_tempo_pitch"
        assert report["usbb_phase_tx"][1] == "shared with control_sync_phase_tx"
    rep = validate.Report()
    validate.check_main_image(stock, out, MAIN_PROFILE, spans, rep, gated_boot_pools=GATED_BOOT_POOLS)
    assert rep.exit_code == 0, rep.text()


@needs_toolchain
def test_control_sync_payload_no_fpu_and_small_stack(tmp_path):
    p = payloadbuild.build(["control_sync"], "cdj850")
    text = p.blob[:p.symbols["__bss_start"] - 0x0DE00020]
    bin_path = tmp_path / "text.bin"
    bin_path.write_bytes(text)
    dis = subprocess.run(
        [payloadbuild.tool_prefix() + "objdump", "-d", "-b", "binary", "-m", "sh2a", "-EB",
         "--adjust-vma=0x0DE00020", str(bin_path)],
        capture_output=True, check=True,
    ).stdout
    for bad in (b"fmov", b"fsts", b"flds", b"fpscr"):
        assert bad not in dis
    assert max(p.stack.values()) <= 512
    assert p.symbols.get("_csync_tick_1ms") is not None


# ---- interpreter helpers ----

def _sym(p, name):
    a = payloadbuild.lookup(p.symbols, name)
    assert a is not None, name
    return a


def _make_grid(bpm100=12800, start_ms=0, beats=64):
    """Build a resident PQTZ window with entries {u16 beat_in_bar, u16 bpm*100, u32 time_ms}."""
    entries = bytearray()
    for i in range(beats):
        t = start_ms + round(i * 6000000 / bpm100)
        entries += struct.pack(">HHI", (i % 4) + 1, bpm100, t)
    return entries


def _deck_mem(p, bpm100=12800, start_ms=0, beats=64, name=b"HISTORY"):
    mem = Memory()
    mem.add(0x0DE00020, p.blob)
    mem.add(0x0DDFD000, bytes(0x3000))          # ctx, file_buf, log, stack
    mem.add(0xFFFE3A80, bytes(0x40))            # PFDRL (0xFFFE3A82), PFPRL (0xFFFE3A9E)
    mem.add(0x0CEE34B0, bytes(0x20))            # PFDRL/PFPRL shadows
    mem.add(0x0C1E1070, bytes(0x30))            # UTILITY + CONT1/CONT2 debounce cnts
    mem.add(0x0CE649A0, bytes(0x40))            # BPM Lock state (0x0CE649AC..)
    mem.add(0x0CE6C920, bytes(0x200))           # DSP speed, pitch, RELAY_TX, K0..K2
    mem.add(0x0CE6D0D0, bytes(0x1A0))           # state, flags, debounce, info cursor
    mem.add(0x0C7F6450, bytes(0x240))           # ring indices, read ptr, play frame, audio state
    mem.add(0x0CE49F50, bytes(8))               # C850_TICK_MS
    mem.add(0x0C9D0AE0, bytes(0x38))            # display mode + staging (incl. 0x0C9D0B14)
    mem.add(0x0C9D0B18, bytes(3 * 0x105))       # matrix rows
    mem.add(0x0C9D1960, bytes(0x320))           # row sources
    mem.add(0x0C9D1D90, bytes(0x10))            # INFO_TRACK
    mem.add(0x0C9D44D4, bytes(3 * 0x864))       # DB records
    rec = bytearray(0x58)
    rec[0:3] = b"\xC3\x02\x10"
    rec[3:3 + len(name)] = name
    mem.add(SETTINGS, bytes(rec))

    grid = bytearray(0x7C + 8 * beats)
    struct.pack_into(">I", grid, 0x70, 1)       # PM_GRID_VALID = 1
    struct.pack_into(">I", grid, 0x74, beats)   # beat count
    struct.pack_into(">HH", grid, 0x78, 0, beats)
    if bpm100:
        grid[0x7C:0x7C + 8 * beats] = _make_grid(bpm100, start_ms, beats)
    else:
        struct.pack_into(">I", grid, 0x70, 0)
    mem.add(GRID_CTX, bytes(grid))

    mem.write(IS_USB_MODE, b"\x01")
    mem.write(SOURCE_INDEX, b"\x02")
    mem.write(PLAYER_STATE_USB, b"\x06")        # CUED
    mem.write(AUDIO_STATE, b"\x05")             # ready
    mem.write(TEMPO_RANGE, b"\x02")             # +-10%
    mem.put32(DSP_TARGET_SPEED, DSP_ONE)
    mem.put32(PCM_READ_PTR, PCM_RING_BASE)
    mem.write(PFPRL, struct.pack(">H", 0xC000)) # CONT1/CONT2 idle HIGH
    mem.write(PFDRL, struct.pack(">H", 0x0088)) # PF3/PF7 set (must be preserved)
    mem.write(PFDRL_SHADOW, struct.pack(">H", 0x0088))
    mem.write(CTX + 0xC, b"\x00C")

    # Stubs
    _stub(mem, 0x0C0C688A, "rts\nmov #0,r0\n")         # irq_save
    _stub(mem, 0x0C0C6894, "rts\nnop\n")              # irq_restore
    _stub(mem, 0x0C00851E, "rts\nmov r4,r0\n")        # ring_sector_to_frame(s) = s
    _stub(mem, 0x0C0D6844, _logger(0, 0))             # stock player_tick_1ms
    _stub(mem, 0x0C0E4DF6, _logger(1, 0))             # utility_scroll_item
    _stub(mem, 0x0C0E4C14, _logger(2, 0))             # utility_set_menu_level
    _stub(mem, 0x0C06F71C, _logger(3, 0))             # utility redraw
    _stub(mem, 0x0C0DD492, _logger(4, 0))             # stock key jog fn
    _stub(mem, 0x0C0EB388, _logger(5, 0))             # stock tick fn
    _stub(mem, 0x0C08E9B0, _logger(6, 1))             # settings save
    _stub(mem, 0x0C0C45B4, _logger(7, 0))             # stock ANLZ mount
    _stub(mem, 0x0C088F74, _logger(8, 0x55))          # fopen
    fread_src = (
        "mov.l 1f,r1\nmov #16,r3\n2: mov.b @r1+,r2\nmov.b r2,@r4\n"
        "dt r3\nbf/s 2b\nadd #1,r4\nrts\nmov #16,r0\n.align 2\n1: .long %#x\n" % FILE_BUF
    )
    _stub(mem, 0x0C0890E6, fread_src)                 # fread
    _stub(mem, 0x0C08910C, _logger(9, 16))            # fwrite
    _stub(mem, 0x0C088FCE, _logger(10, 0))            # fclose
    mem.add(0x0C0E4CF4, struct.pack(">I", _sym(p, "usbb_tempo_pitch")))
    _stub(mem, 0x0C0D1F14, "rts\nmov #0,r0\n")         # c850_bpm_lock_cmd
    return mem


def _call(p, mem, name, *args):
    cpu = Sh2a(mem)
    cpu.r[15] = 0x0DDFFF00
    for i, a in enumerate(args):
        cpu.r[4 + i] = a & 0xFFFFFFFF
    cpu.run(_sym(p, name), Sh2a.RET)
    return cpu.r[0]


def _set_pos_ms(mem, ms, speed=DSP_ONE):
    frame = int(ms * 3 // 40)
    pos_blk = int(round(ms * 21 / 40))
    sector = pos_blk // 7
    blk = pos_blk % 7
    mem.put32(PLAY_FRAME, frame)
    mem.write(RING_READ_INDEX, struct.pack(">H", sector))
    mem.put32(PCM_READ_PTR, PCM_RING_BASE + sector * PCM_SECTOR_BYTES + blk * PCM_BLOCK_BYTES)
    mem.put32(DSP_TARGET_SPEED, speed)


def _set_playing(mem, playing=True, looping=False):
    if playing:
        mem.write(PLAYER_STATE_USB, b"\x04" if looping else b"\x03")
        mem.write(AUDIO_STATE, b"\x03")
        mem.write(AUDIO_LOOP_PLAYING, b"\x01" if looping else b"\x00")
    else:
        mem.write(PLAYER_STATE_USB, b"\x06")
        mem.write(AUDIO_STATE, b"\x05")
        mem.write(AUDIO_LOOP_PLAYING, b"\x00")


def _flash_text(p, mem):
    mem.write(ROWS, bytes(3 * 0x105))
    mem.put32(DISPLAY_MODE, 10)
    _call(p, mem, "c850_ui_flash_hook", 0, 0)
    n = mem.read(ROWS + 4, 1)[0]
    return bytes(mem.read(ROWS + 5, n)).decode()


class VirtualDeck:
    def __init__(self, p, bpm100=12800, start_ms=0, beats=128):
        self.p = p
        self.mem = _deck_mem(p, bpm100=bpm100, start_ms=start_ms, beats=beats)
        self.track_ms = float(start_ms)
        self.playing = False
        self.looping = False
        self.speed = DSP_ONE
        self.loop_in_ms = 0.0
        self.loop_out_ms = 0.0

    def enable_sync(self, on=True):
        _call(self.p, self.mem, "c850_ui_set_flag", FLAG_CONTROL_SYNC, 1 if on else 0)

    def set_play(self, playing, pos_ms=None, speed=None, looping=False, loop_in_ms=0.0, loop_out_ms=0.0):
        self.playing = playing
        self.looping = looping
        if pos_ms is not None:
            self.track_ms = float(pos_ms)
        if speed is not None:
            self.speed = speed
        self.loop_in_ms = loop_in_ms
        self.loop_out_ms = loop_out_ms
        if looping:
            self.mem.put32(LOOP_IN_FRAME, int(round(loop_in_ms * 3 / 40)))
            self.mem.put32(LOOP_OUT_FRAME, int(round(loop_out_ms * 3 / 40)))
        _set_playing(self.mem, playing, looping)
        _set_pos_ms(self.mem, self.track_ms, self.speed)

    def press_claim(self):
        # Simulate BEAT SELECT held, then MASTER TEMPO pressed.
        self.mem.write(K0, struct.pack(">H", K0_BEAT_SELECT))
        self.mem.write(K1, struct.pack(">H", 0))
        _call(self.p, self.mem, "c850_ui_keys")
        self.mem.write(K1, struct.pack(">H", K1_MASTER_TEMPO))
        _call(self.p, self.mem, "c850_ui_keys")
        self.mem.write(K0, struct.pack(">H", 0))
        self.mem.write(K1, struct.pack(">H", 0))
        _call(self.p, self.mem, "c850_ui_keys")

    def pf13(self):
        return int(bool(self.mem.u16(PFDRL) & 0x2000))

    def role(self):
        return self.mem.u32(_sym(self.p, "csync_role"))

    def ref(self):
        out = 0x0DDFD400
        self.mem.put32(out, 0)
        r = _call(self.p, self.mem, "csync_tempo_reference", out)
        return r, self.mem.u32(out)

    def advance_track(self):
        if self.playing and self.mem.read(AUDIO_REVERSE, 1) == b"\x00" and self.mem.read(SPEED_SUBSTATE, 1) == b"\x00":
            self.track_ms += self.speed / DSP_ONE
            if self.looping and self.loop_out_ms > self.loop_in_ms and self.track_ms >= self.loop_out_ms:
                self.track_ms = self.loop_in_ms + (self.track_ms - self.loop_out_ms)
            _set_pos_ms(self.mem, self.track_ms, self.speed)


class VirtualWire:
    """Two-deck wired-AND open-collector bus with configurable RC rise delay (ms)."""
    def __init__(self, t_rise=0):
        self.t_rise = t_rise
        self.rc_rem = 0
        self.last_low = False
        self.ext_low = False

    def sample_pf15(self, d1, d2):
        driven = bool(d1.pf13() or d2.pf13() or self.ext_low)
        if driven:
            self.rc_rem = self.t_rise
            self.last_low = True
            return 0
        if self.last_low and self.rc_rem > 0:
            self.rc_rem -= 1
            return 0
        self.last_low = False
        return 1

    def step(self, t_ms, d1, d2, ui_every=10):
        pf15 = self.sample_pf15(d1, d2)
        for d in (d1, d2):
            d.mem.put32(TICK_MS, t_ms)
            val = 0x4000 | (0x8000 if pf15 else 0) | (0x2000 if d.pf13() else 0)
            d.mem.write(PFPRL, struct.pack(">H", val))
            d.advance_track()
            _call(d.p, d.mem, "csync_tick_1ms")
            if t_ms % ui_every == 0:
                _call(d.p, d.mem, "c850_ui_tick")


@pytest.fixture(scope="module")
def csync_payload():
    if not payloadbuild.have_toolchain():
        pytest.skip("sh-elf toolchain not installed")
    return payloadbuild.build(["control_sync"], "cdj850")


@pytest.fixture(scope="module")
def combined_payload():
    if not payloadbuild.have_toolchain():
        pytest.skip("sh-elf toolchain not installed")
    return payloadbuild.build(["control_sync", "usbb_link"], "cdj850")


def test_utility_item_and_modset_bit(csync_payload):
    p = csync_payload
    mem = _deck_mem(p)
    # Item order: PHASE METER (50) -> item 7, CONTROL SYNC (55) -> item 8.
    mem.put32(DISPLAY_MODE, 12)
    mem.write(LEVEL, b"\x02")
    mem.write(CURSOR, b"\x08")
    mem.write(ROWS, bytes(3 * 0x105))
    _call(p, mem, "c850_ui_flash_hook", 0, 0)
    r1 = bytes(mem.read(ROWS + 0x105 + 5, mem.read(ROWS + 0x105 + 4, 1)[0])).decode()
    r2 = bytes(mem.read(ROWS + 2 * 0x105 + 5, mem.read(ROWS + 2 * 0x105 + 4, 1)[0])).decode()
    assert (r1, r2) == ("CONTROL SYNC", "OFF")

    _call(p, mem, "c850_ui_utility_select", 3, 8)
    assert _call(p, mem, "c850_ui_flag", FLAG_CONTROL_SYNC) == 1
    assert _call(p, mem, "csync_sync_active") == 1

    # Old MODSET.DAT (without bit 0x40000) loads CONTROL SYNC as OFF.
    mem.write(FILE_BUF, b"C850MODS" + bytes([1, 4, 0, 0]) + struct.pack(">I", 0x0040))
    _call(p, mem, "c850_ui_usb_mount", CTX, 0)
    assert _call(p, mem, "c850_ui_flag", FLAG_CONTROL_SYNC) == 0

    # New MODSET.DAT round-trips bit 0x40000.
    mem.write(FILE_BUF, b"C850MODS" + bytes([1, 4, 0, 0]) + struct.pack(">I", FLAG_CONTROL_SYNC))
    _call(p, mem, "c850_ui_usb_mount", CTX, 0)
    assert _call(p, mem, "c850_ui_flag", FLAG_CONTROL_SYNC) == 1


def test_off_passthrough_neutralization_and_on_to_off_safety(csync_payload):
    p = csync_payload
    mem = _deck_mem(p)
    # OFF: stock player_tick_1ms runs and stock Relay Play state is untouched.
    mem.write(RELAY_TX_MS, b"\x32")
    _call(p, mem, "csync_tick_1ms")
    assert mem.u32(LOG + 28) == 1
    assert mem.read(RELAY_TX_MS, 1) == b"\x32"

    # ON: neutralizes all 7 stock CONTROL bytes while still calling 0x0C0D6844.
    _call(p, mem, "c850_ui_set_flag", FLAG_CONTROL_SYNC, 1)
    _call(p, mem, "c850_ui_tick")
    for a in (CONT1_CNT, CONT2_CNT, CONT1_ARMED, CONT2_ARMED, CONT1_PLAY, CONT2_CUE, RELAY_TX_MS):
        mem.write(a, b"\x05")
    _call(p, mem, "csync_tick_1ms")
    assert mem.u32(LOG + 28) == 2
    for a in (CONT1_CNT, CONT2_CNT, CONT1_ARMED, CONT2_ARMED, CONT1_PLAY, CONT2_CUE, RELAY_TX_MS):
        assert mem.read(a, 1) == b"\x00", hex(a)

    # ON -> OFF while PF13 was HIGH (with PF3/PF7 preserved) clears PF13 and stock bytes.
    mem.write(PFDRL, struct.pack(">H", 0x2088))
    mem.write(PFDRL_SHADOW, struct.pack(">H", 0x2088))
    mem.write(CONT1_ARMED, b"\x01")
    mem.write(CONT1_CNT, b"\x02")
    mem.write(PFPRL, struct.pack(">H", 0x4000)) # PF15 still LOW during 26 ms RC rise tail
    _call(p, mem, "c850_ui_set_flag", FLAG_CONTROL_SYNC, 0)
    _call(p, mem, "c850_ui_tick")
    _call(p, mem, "csync_tick_1ms")
    assert mem.u16(PFDRL) == 0x0088
    assert mem.u16(PFDRL_SHADOW) == 0x0088
    for a in (CONT1_CNT, CONT2_CNT, CONT1_ARMED, CONT2_ARMED, CONT1_PLAY, CONT2_CUE, RELAY_TX_MS):
        assert mem.read(a, 1) == b"\x00", hex(a)


@pytest.mark.parametrize("t_rise", [0, 15, 26])
def test_two_deck_lock_claim_handoff_and_idle_guard(csync_payload, t_rise):
    p = csync_payload
    a = VirtualDeck(p, bpm100=12800, start_ms=0, beats=128)
    b = VirtualDeck(p, bpm100=12800, start_ms=0, beats=128)
    wire = VirtualWire(t_rise=t_rise)
    a.enable_sync(True)
    b.enable_sync(True)

    # Idle for 1550 ms so Deck A may claim immediately on Play.
    for t in range(1, 1551):
        wire.step(t, a, b)
    assert a.mem.u32(_sym(p, "csync_idle_high_ms")) >= 1500

    # Deck A plays -> MASTER; Deck B stays LISTENING -> FOLLOWER -> locked.
    a.set_play(True, pos_ms=20.0)
    for t in range(1551, 3700):
        wire.step(t, a, b)
    assert a.role() == ROLE_MASTER, t_rise
    assert b.role() == ROLE_FOLLOWER, t_rise
    assert b.mem.u32(_sym(p, "csync_rx_downbeats")) >= 1
    assert b.mem.u32(_sym(p, "csync_rx_beats")) >= 2
    ref_b, peer_b = b.ref()
    assert (ref_b & (TEMPO_REF_SUPPORTED | TEMPO_REF_BEAT_CONTROL | TEMPO_REF_GRANTED)) == (
        TEMPO_REF_SUPPORTED | TEMPO_REF_BEAT_CONTROL | TEMPO_REF_GRANTED
    )
    assert peer_b != 0
    bpm_x25 = ref_b & 0x3FFF
    assert abs(bpm_x25 - 128 * 25) <= 25, bpm_x25

    # Manual claim: Deck B starts playing and sends PULSE_CLAIM (165 ms), overlapping A's downbeat.
    b.set_play(True, pos_ms=0.0)
    # Trigger claim right at a moment when Deck A is near a downbeat (align to A's next downbeat).
    t = 3700
    while not a.pf13() and t < 5600:
        wire.step(t, a, b)
        t += 1
    b.press_claim()
    for _ in range(450):
        wire.step(t, a, b)
        t += 1
    assert b.role() == ROLE_MASTER, (t_rise, b.role(), a.role(), a.mem.u32(_sym(p, "csync_rx_claims")))
    assert a.role() == ROLE_FOLLOWER, (t_rise, a.role())
    assert a.mem.u32(_sym(p, "csync_rx_claims")) >= 1

    # Handoff on PULSE_STOP: Deck B stops while Deck A is playing+gridded -> A promotes in same tick!
    b.set_play(False)
    for _ in range(250):
        wire.step(t, a, b)
        t += 1
    assert b.role() == ROLE_LISTENING
    assert a.role() == ROLE_MASTER
    assert a.mem.u32(_sym(p, "usbb_sync_master")) == 1

    # Stopped follower on PULSE_STOP returns to LISTENING and clears peer_phase.
    b.set_play(False)
    a.set_play(False)
    for _ in range(250):
        wire.step(t, a, b)
        t += 1
    assert a.role() == ROLE_LISTENING
    assert b.role() == ROLE_LISTENING
    assert b.ref()[1] == 0


def test_idle_claim_blocks_mid_beat_takeover(csync_payload):
    p = csync_payload
    d = VirtualDeck(p, bpm100=12800)
    wire = VirtualWire(t_rise=15)
    dummy = VirtualDeck(p, bpm100=12800)
    d.enable_sync(True)
    d.set_play(True, pos_ms=0.0)
    # Only 200 ms of idle high -> must NOT claim MASTER.
    for t in range(1, 201):
        wire.step(t, d, dummy)
    assert d.role() == ROLE_LISTENING


def test_one_beat_and_half_beat_loops_and_reverse_pause(csync_payload):
    p = csync_payload
    beat_ms = 60000.0 / 128.0  # 468.75 ms
    a = VirtualDeck(p, bpm100=12800, beats=64)
    b = VirtualDeck(p, bpm100=12800, beats=64)
    wire = VirtualWire(t_rise=15)
    a.enable_sync(True)
    b.enable_sync(True)
    for t in range(1, 1520):
        wire.step(t, a, b)

    # 1-beat loop (beat 0..beat 1) keeps emitting pulses.
    a.set_play(True, pos_ms=10.0, looping=True, loop_in_ms=0.0, loop_out_ms=beat_ms)
    t = 1520
    for _ in range(1800):
        wire.step(t, a, b)
        t += 1
    assert a.role() == ROLE_MASTER
    tx_1 = a.mem.u32(_sym(p, "csync_tx_beats"))
    assert tx_1 >= 3, tx_1

    # 1/2-beat loop free-runs synthetic PULSE_BEAT deadlines.
    a.set_play(True, pos_ms=10.0, looping=True, loop_in_ms=0.0, loop_out_ms=beat_ms / 2.0)
    for _ in range(1600):
        wire.step(t, a, b)
        t += 1
    tx_half = a.mem.u32(_sym(p, "csync_tx_beats"))
    assert tx_half >= tx_1 + 3, (tx_1, tx_half)

    # Transient reverse pauses TX without emitting PULSE_STOP.
    stops_before = b.mem.u32(_sym(p, "csync_rx_stops"))
    a.mem.write(AUDIO_REVERSE, b"\x01")
    for _ in range(700):
        wire.step(t, a, b)
        t += 1
    assert a.role() == ROLE_MASTER
    assert b.mem.u32(_sym(p, "csync_rx_stops")) == stops_before
    assert a.mem.u32(_sym(p, "csync_tx_beats")) == tx_half


def test_stuck_low_fault_and_claim_guards(csync_payload):
    p = csync_payload
    d = VirtualDeck(p, bpm100=12800)
    dummy = VirtualDeck(p, bpm100=12800)
    wire = VirtualWire(t_rise=0)
    d.enable_sync(True)

    # Claim while stopped -> flashes NOT PLAYING, stays LISTENING.
    d.press_claim()
    _call(p, d.mem, "c850_ui_tick")
    assert _flash_text(p, d.mem) == "NOT PLAYING"
    assert d.role() == ROLE_LISTENING

    # Claim while playing without beat grid -> flashes NO BEAT GRID.
    d.mem.put32(GRID_CTX + 0x70, 0)
    d.set_play(True, pos_ms=0.0)
    d.press_claim()
    _call(p, d.mem, "c850_ui_tick")
    assert _flash_text(p, d.mem) == "NO BEAT GRID"
    assert d.role() == ROLE_LISTENING

    # Stuck-LOW > 220 ms triggers fault counter, not BEAT/DOWNBEAT/CLAIM/STOP.
    wire.ext_low = True
    for t in range(1, 300):
        wire.step(t, d, dummy)
    wire.ext_low = False
    for t in range(300, 320):
        wire.step(t, d, dummy)
    assert d.mem.u32(_sym(p, "csync_rx_faults")) == 1
    assert d.role() == ROLE_LISTENING


def test_simultaneous_play_tie_break(csync_payload):
    p = csync_payload
    a = VirtualDeck(p, bpm100=12800, start_ms=0, beats=128)
    b = VirtualDeck(p, bpm100=12800, start_ms=30, beats=128)  # slight offset breaks exact symmetry
    wire = VirtualWire(t_rise=15)
    a.enable_sync(True)
    b.enable_sync(True)
    for t in range(1, 1520):
        wire.step(t, a, b)
    a.set_play(True, pos_ms=0.0)
    b.set_play(True, pos_ms=30.0)
    for t in range(1520, 5000):
        wire.step(t, a, b)
    roles = {a.role(), b.role()}
    assert roles == {ROLE_MASTER, ROLE_FOLLOWER}, (a.role(), b.role())


def test_outlier_rejection_holds_until_two_consistent_beats(csync_payload):
    p = csync_payload
    d = VirtualDeck(p, bpm100=12800)
    dummy = VirtualDeck(p, bpm100=12800)
    wire = VirtualWire(t_rise=0)
    d.enable_sync(True)

    def send_pulse(t, low_ms):
        wire.ext_low = True
        for _ in range(low_ms):
            wire.step(t, d, dummy)
            t += 1
        wire.ext_low = False
        return t

    t = 1
    # 3 beats at 500 ms (120 BPM) -> lock at 500 ms.
    for _ in range(3):
        t0 = t
        t = send_pulse(t, 4)
        while t < t0 + 500:
            wire.step(t, d, dummy)
            t += 1
    assert d.mem.u32(_sym(p, "csync_peer_period_ms")) == 500

    # Single jump to 350 ms (>15% change) -> ignored.
    t0 = t
    t = send_pulse(t, 4)
    while t < t0 + 350:
        wire.step(t, d, dummy)
        t += 1
    assert d.mem.u32(_sym(p, "csync_peer_period_ms")) == 500

    # Second consecutive 350 ms interval -> accepted!
    t0 = t
    t = send_pulse(t, 4)
    while t < t0 + 350:
        wire.step(t, d, dummy)
        t += 1
    t = send_pulse(t, 4)
    for _ in range(20):
        wire.step(t, d, dummy)
        t += 1
    assert d.mem.u32(_sym(p, "csync_peer_period_ms")) == 350


def test_usbb_link_priority_and_phase_display_idempotent(combined_payload):
    p = combined_payload
    a = VirtualDeck(p, bpm100=12800)
    b = VirtualDeck(p, bpm100=12800)
    wire = VirtualWire(t_rise=15)
    a.enable_sync(True)
    b.enable_sync(True)
    # Mark usbb_link OFF (1) on Deck A first.
    a.mem.put32(_sym(p, "usbb_link_status"), 1)
    b.mem.put32(_sym(p, "usbb_link_status"), 1)
    for t in range(1, 1520):
        wire.step(t, a, b)
    a.set_play(True, pos_ms=0.0)
    for t in range(1520, 2100):
        wire.step(t, a, b)
    assert a.role() == ROLE_MASTER

    # Mount usbb_link (status = 0 = MOUNTED) -> control_sync yields and emits PULSE_STOP.
    a.mem.put32(_sym(p, "usbb_link_status"), 0)
    assert _call(p, a.mem, "csync_sync_active") == 0
    for t in range(2100, 2300):
        wire.step(t, a, b)
    assert a.role() == ROLE_LISTENING
    assert b.mem.u32(_sym(p, "csync_rx_stops")) >= 1

    # Unmount usbb_link (status = 1 = OFF) -> clean re-entry waits IDLE_CLAIM_MS.
    a.mem.put32(_sym(p, "usbb_link_status"), 1)
    for t in range(2300, 2400):
        wire.step(t, a, b)
    assert a.role() == ROLE_LISTENING

    # Verify usbb_phase_display double-call guard keeps INFO Page 2 open.
    mem = a.mem
    mem.put32(DISPLAY_MODE, 11)                 # MODE_INFO
    mem.write(INFO_CURSOR, b"\x02")
    mem.write(INFO_COUNT, b"\x06")
    mem.write(INFO_TRACK, struct.pack(">h", 1))
    mem.put32(DB_RECORDS, 3)                    # PM_REC_VALID
    mem.write(DB_RECORDS + 0x14, struct.pack(">h", 1))
    mem.write(DB_RECORDS + 0x851, b"\x06")
    mem.write(DB_RECORDS + 0x852, bytes([4, 7, 1, 2, 3, 5]))
    _call(p, mem, "usbb_tempo_display", 0, 0)   # resets pm_pass_open
    _call(p, mem, "usbb_phase_display", 0, 0)
    assert _call(p, mem, "usbb_phase_active") == 1
    assert mem.u32(DISPLAY_MODE) == 10          # switched to MODE_TITLE
    _call(p, mem, "usbb_phase_display", 0, 0)   # second hook call must be a no-op
    assert _call(p, mem, "usbb_phase_active") == 1


def _util_rows(p, mem):
    mem.put32(DISPLAY_MODE, 12)
    mem.write(LEVEL, b"\x02")
    mem.write(ROWS, bytes(3 * 0x105))
    _call(p, mem, "c850_ui_flash_hook", 0, 0)
    r1 = bytes(mem.read(ROWS + 0x105 + 5, mem.read(ROWS + 0x105 + 4, 1)[0])).decode()
    r2 = bytes(mem.read(ROWS + 2 * 0x105 + 5, mem.read(ROWS + 2 * 0x105 + 4, 1)[0])).decode()
    return r1, r2


def test_pulse_width_telemetry_and_diag_utility_item(csync_payload):
    p = csync_payload
    a = VirtualDeck(p, bpm100=12800, start_ms=0, beats=128)
    b = VirtualDeck(p, bpm100=12800, start_ms=0, beats=128)

    # Hidden when CONTROL SYNC is OFF: scroll clamps at item 8.
    a.mem.write(CURSOR, b"\x08")
    _call(p, a.mem, "c850_ui_utility_scroll", 1, 1)
    assert a.mem.read(CURSOR, 1) == b"\x08"
    assert _util_rows(p, a.mem) == ("CONTROL SYNC", "OFF")

    # Enabling CONTROL SYNC exposes CONTROL DIAG as item 9.
    a.enable_sync(True)
    b.enable_sync(True)
    _call(p, a.mem, "c850_ui_utility_scroll", 1, 1)
    assert a.mem.read(CURSOR, 1) == b"\x09"
    assert _util_rows(p, a.mem) == ("CONTROL DIAG", "TR --/-- L P:H")
    a.mem.write(PFPRL, struct.pack(">H", 0x4000))
    assert _util_rows(p, a.mem) == ("CONTROL DIAG", "TR --/-- L P:L")
    a.mem.write(PFPRL, struct.pack(">H", 0xC000))

    # Two-deck run with t_rise=18 ms (VirtualWire.step samples PF15 before clearing PF13,
    # so measured TX release rise time is t_rise + 1 = 19 ms while RX widths are tx + 18).
    wire = VirtualWire(t_rise=18)
    for t in range(1, 1551):
        wire.step(t, a, b)
    a.set_play(True, pos_ms=0.0)
    for t in range(1551, 3800):
        wire.step(t, a, b)
    assert a.role() == ROLE_MASTER
    assert b.role() == ROLE_FOLLOWER

    # Page 5 shows live TX (master) and decoded RX (follower) BPM + beat period.
    a.mem.write(CURSOR, b"\x09")
    b.mem.write(CURSOR, b"\x09")
    for _ in range(5):
        _call(p, a.mem, "c850_ui_utility_select", 3, 9)
        _call(p, b.mem, "c850_ui_utility_select", 3, 9)
    a_title, a_bpm = _util_rows(p, a.mem)
    b_title, b_bpm = _util_rows(p, b.mem)
    assert a_title == "CONTROL DIAG" and a_bpm.startswith("M:128.00 ") and a_bpm.endswith("ms"), a_bpm
    a_ms = int(a_bpm.split()[1][:-2])
    assert 468 <= a_ms <= 470, a_bpm
    assert b_title == "CONTROL DIAG" and b_bpm.startswith("F:") and b_bpm.endswith("ms"), b_bpm
    b_bpm_val = float(b_bpm.split()[0][2:])
    b_ms = int(b_bpm.split()[1][:-2])
    assert 127.60 <= b_bpm_val <= 128.40 and 468 <= b_ms <= 470, b_bpm
    # Advance Page 5 -> 6 -> 0 (resets B before pause/claim test below, so just reset A and B pages cleanly).
    for d in (a, b):
        d.mem.write(_sym(p, "csync_diag_page"), b"\x00")

    # Pause Deck A so Deck B receives STOP (80 + 18 = 98 ms).
    a.set_play(False)
    for t in range(3800, 4100):
        wire.step(t, a, b)
    assert b.mem.u32(_sym(p, "csync_tel_stop_w")) == 98

    # Play Deck A again (after IDLE_CLAIM_MS), then Deck B claims master so Deck A records CLAIM.
    for t in range(4100, 5700):
        wire.step(t, a, b)
    a.set_play(True, pos_ms=0.0)
    for t in range(5700, 6400):
        wire.step(t, a, b)
    assert a.role() == ROLE_MASTER
    b.set_play(True, pos_ms=0.0)
    b.press_claim()
    for t in range(6400, 6800):
        wire.step(t, a, b)
    assert b.role() == ROLE_MASTER
    assert a.role() == ROLE_FOLLOWER
    claim_w = a.mem.u32(_sym(p, "csync_tel_claim_w"))
    assert 120 <= claim_w <= 220, claim_w
    assert a.mem.u32(_sym(p, "csync_tel_tx_rise_max")) == 19
    assert _util_rows(p, a.mem) == ("CONTROL DIAG", "TR 19/19 F P:H")

    # Stop both decks, drop wire RC to 0 ms, and inject one deadband (36 ms) and one fault (>220 ms) on B.
    a.set_play(False)
    b.set_play(False)
    wire.t_rise = 0
    for t in range(6800, 7000):
        wire.step(t, a, b)
    wire.ext_low = True
    for t in range(7000, 7036):
        wire.step(t, a, b)
    wire.ext_low = False
    for t in range(7036, 7060):
        wire.step(t, a, b)
    wire.ext_low = True
    for t in range(7060, 7310):
        wire.step(t, a, b)
    wire.ext_low = False
    for t in range(7310, 7330):
        wire.step(t, a, b)

    b.mem.write(CURSOR, b"\x09")
    _call(p, b.mem, "c850_ui_flash_clear")  # SYNC MASTER flash from press_claim is still active (< C850_UI_FLASH_MS)
    b_beats = b.mem.u32(_sym(p, "csync_rx_beats"))
    b_dbs = b.mem.u32(_sym(p, "csync_rx_downbeats"))
    assert b_beats >= 1 and b_dbs >= 1
    assert _util_rows(p, b.mem)[1].startswith("TR ")
    _call(p, b.mem, "c850_ui_utility_select", 3, 9)
    assert _util_rows(p, b.mem) == ("CONTROL DIAG", f"BT 22-22 #{b_beats}")
    _call(p, b.mem, "c850_ui_utility_select", 3, 9)
    assert _util_rows(p, b.mem) == ("CONTROL DIAG", f"DB 58-58 #{b_dbs}")
    _call(p, b.mem, "c850_ui_utility_select", 3, 9)
    assert _util_rows(p, b.mem) == ("CONTROL DIAG", "L:221 S:98 C:--")
    _call(p, b.mem, "c850_ui_utility_select", 3, 9)
    assert _util_rows(p, b.mem) == ("CONTROL DIAG", "B:1(36) F:1 X:0")
    _call(p, b.mem, "c850_ui_utility_select", 3, 9)
    assert _util_rows(p, b.mem) == ("CONTROL DIAG", "BPM --.-- --ms")
    _call(p, b.mem, "c850_ui_utility_select", 3, 9)
    assert _util_rows(p, b.mem) == ("CONTROL DIAG", "RESET STATS")

    # Reset clears all telemetry and RX counters and returns to Page 0.
    _call(p, b.mem, "c850_ui_utility_select", 3, 9)
    for sym in (
        "csync_tel_tx_rise_last", "csync_tel_tx_rise_max", "csync_tel_tx_rise_cnt",
        "csync_tel_rx_last_w", "csync_tel_beat_min", "csync_tel_beat_max",
        "csync_tel_db_min", "csync_tel_db_max", "csync_tel_stop_w", "csync_tel_claim_w",
        "csync_tel_rx_unclass", "csync_tel_rx_unclass_w",
        "csync_tel_tx_bpm100", "csync_tel_tx_period_ms",
        "csync_rx_beats", "csync_rx_downbeats", "csync_rx_stops",
        "csync_rx_claims", "csync_rx_collisions", "csync_rx_faults",
    ):
        assert b.mem.u32(_sym(p, sym)) == 0, sym
    assert _util_rows(p, b.mem) == ("CONTROL DIAG", "TR --/-- L P:H")

    # Single-deck run with t_rise=42 ms (> CSYNC_BLANK_EXT_MS=35 ms): records 43 ms and X:1 collision.
    c = VirtualDeck(p, bpm100=12800, start_ms=0, beats=128)
    dummy = VirtualDeck(p, bpm100=12800, start_ms=0, beats=128)
    c_wire = VirtualWire(t_rise=42)
    c.enable_sync(True)
    for t in range(1, 1551):
        c_wire.step(t, c, dummy)
    c.set_play(True, pos_ms=0.0)
    for t in range(1551, 2250):
        c_wire.step(t, c, dummy)
    c.mem.write(CURSOR, b"\x09")
    assert c.mem.u32(_sym(p, "csync_tel_tx_rise_max")) == 43
    assert c.mem.u32(_sym(p, "csync_rx_collisions")) == 1
    assert _util_rows(p, c.mem)[1].startswith("TR 43/43 ")
    for _ in range(4):
        _call(p, c.mem, "c850_ui_utility_select", 3, 9)
    assert _util_rows(p, c.mem) == ("CONTROL DIAG", "BAD:0 F:0 X:1")


def test_pm_grid_clock_uses_block_precise_read_pos(csync_payload):
    p = csync_payload
    mem = _deck_mem(p, bpm100=12800, start_ms=0, beats=64)
    bpm_out = 0x0DDFD400

    # Playing with PLAY_FRAME fixed at 0: phase must advance across PCM blocks 0..6.
    _set_playing(mem, True)
    mem.put32(PLAY_FRAME, 0)
    mem.write(RING_READ_INDEX, struct.pack(">H", 0))
    phases = []
    for blk in range(7):
        mem.put32(PCM_READ_PTR, PCM_RING_BASE + blk * PCM_BLOCK_BYTES)
        mem.put32(bpm_out, 0)
        clk_sample = _call(p, mem, "usbb_phase_sample", bpm_out)
        clk_beat = _call(p, mem, "usbb_beat_clock")
        assert clk_sample != 0 and clk_sample == clk_beat
        phases.append(clk_sample >> 16)
    assert phases == [0, 4, 8, 13, 17, 21, 24], phases

    # Cued fallback uses PLAY_FRAME (frame 3 = 40 ms -> phase 87 at 469 ms/beat).
    _set_playing(mem, False)
    mem.put32(PLAY_FRAME, 3)
    mem.put32(PCM_READ_PTR, PCM_RING_BASE)
    assert (_call(p, mem, "usbb_grid_clock") >> 16) == 87

    # Invalid PCM_READ_PTR while playing falls back cleanly to PLAY_FRAME.
    _set_playing(mem, True)
    mem.put32(PLAY_FRAME, 3)
    mem.put32(PCM_READ_PTR, 0)
    assert (_call(p, mem, "usbb_beat_clock") >> 16) == 87


def test_adaptive_multibeat_bpm_and_fractional_phase(csync_payload):
    p = csync_payload
    d = VirtualDeck(p, bpm100=12800)
    dummy = VirtualDeck(p, bpm100=12800)
    wire = VirtualWire(t_rise=0)
    d.enable_sync(True)
    # Prime playertask tick so csync_isr_enabled is set before the first pulse.
    wire.step(0, d, dummy)

    def send_at(t_cur, beat_t, low_ms):
        while t_cur < beat_t:
            wire.step(t_cur, d, dummy)
            t_cur += 1
        wire.ext_low = True
        for _ in range(low_ms):
            wire.step(t_cur, d, dummy)
            t_cur += 1
        wire.ext_low = False
        return t_cur

    def drain(t_cur, until_t):
        while t_cur < until_t:
            wire.step(t_cur, d, dummy)
            t_cur += 1
        return t_cur

    # 128.00 BPM (468.75 ms) quantized to 1 ms ticks, shifted by +10 ms.
    beats = [10, 479, 948, 1416, 1885, 2354, 2823, 3291, 3760]
    t = 1
    for i, bt in enumerate(beats):
        t = send_at(t, bt, 42 if i % 4 == 0 else 6)
        if i in (4, 8):
            t = drain(t, bt + 65)
            assert d.mem.u32(_sym(p, "csync_peer_bpm_x25")) == 3200, (i, d.mem.u32(_sym(p, "csync_peer_bpm_x25")))
            assert d.mem.u32(_sym(p, "csync_peer_period_x16")) == 7500, i
            assert d.mem.u32(_sym(p, "csync_peer_period_ms")) == 469, i

    # Page 5 displays exact 128.00 BPM.
    d.mem.write(CURSOR, b"\x09")
    for _ in range(5):
        _call(p, d.mem, "c850_ui_utility_select", 3, 9)
    assert _util_rows(p, d.mem) == ("CONTROL DIAG", "F:128.00 469ms")

    # Fractional period_x16 (7500 = 468.75 ms) extrapolates half-beat age 234 ms -> phase 511 (not 510).
    d.mem.put32(TICK_MS, beats[-1] + 234)
    ref, peer = d.ref()
    assert (ref & 0x3FFF) == 3200
    assert peer == ((511 << 16) | 469), hex(peer)

    # > 3.0 ms pitch fader move (450 ms, within 15%) collapses window to K=1 immediately.
    t = send_at(t, 4210, 6)
    t = drain(t, 4235)
    assert d.mem.u32(_sym(p, "csync_peer_period_ms")) == 450
    assert d.mem.u32(_sym(p, "csync_peer_period_x16")) == 7200

    # Two steady 450 ms beats, then one >15% hot-cue outlier (210 ms), then two steady 450 ms beats:
    # the outlier must neither change BPM/period nor contaminate the subsequent window.
    for bt in (4660, 5110):
        t = send_at(t, bt, 6)
    t = drain(t, 5135)
    assert d.mem.u32(_sym(p, "csync_peer_period_ms")) == 450
    assert d.mem.u32(_sym(p, "csync_peer_period_x16")) == 7200

    t = send_at(t, 5320, 6)
    t = drain(t, 5345)
    assert d.mem.u32(_sym(p, "csync_peer_period_ms")) == 450
    assert d.mem.u32(_sym(p, "csync_peer_period_x16")) == 7200

    for bt in (5770, 6220):
        t = send_at(t, bt, 6)
    t = drain(t, 6245)
    assert d.mem.u32(_sym(p, "csync_peer_period_ms")) == 450
    assert d.mem.u32(_sym(p, "csync_peer_period_x16")) == 7200


@needs_toolchain
@pytest.mark.skipif(not FLASH.is_file(), reason="extract/cdj850/flash_cdj850.bin is not present (needs CDJ_EMULATOR)")
def test_live_control_sync_boots_and_polls_control_port(tmp_path):
    """Boot flash_cdj850.bin patched with control_sync in QEMU: reach NO DISC, verify
    tick_1ms pool redirect, idle-HIGH CONT1/CONT2 shadow, zero faults/false triggers,
    advancing C850_TICK_MS / STANDBY_SECONDS, and intact loader guards and .text."""
    if os.name == "nt":
        pytest.skip("QMP socket descriptor inheritance requires POSIX")
    import emu as tu
    binary = tu._cdj850_binary()
    p_built = payloadbuild.build(["control_sync"], "cdj850")
    gate = payloadbuild.lookup(p_built.symbols, "__gate_csync_tick_1ms")
    csync_role = payloadbuild.lookup(p_built.symbols, "csync_role")
    csync_rx_faults = payloadbuild.lookup(p_built.symbols, "csync_rx_faults")
    assert gate is not None and csync_role is not None and csync_rx_faults is not None

    report = {}
    names = patch_main.with_loader(CSYNC_MODS, "cdj850")
    flash = tmp_path / "flash.bin"
    flash.write_bytes(patch_main.patch_flash(FLASH.read_bytes(), names, "cdj850", report))
    assert {n: s for n, (s, _) in report.items()} == {n: "applied" for n in names}

    env = os.environ.copy()
    for k in ("CDJ850_DSP_BOOT_HLE", "CDJ850_PF16_HIGH", "CDJ850_DSP_PLAY_PF", "CDJ850_PANEL_SCRIPT"):
        env.pop(k, None)
    qmp_s, qmp_c = socket.socketpair()
    errlog = tmp_path / "stderr.log"
    with open(errlog, "wb") as err:
        proc = subprocess.Popen(
            [binary, "-M", "cdj850", "-display", "none", "-monitor", "none", "-serial", "none",
             "-icount", "shift=2,sleep=off",
             "-drive", f"if=pflash,format=raw,file={flash},snapshot=on",
             "-chardev", f"socket,id=qmp,fd={qmp_c.fileno()}", "-mon", "chardev=qmp,mode=control"],
            stdout=subprocess.DEVNULL, stderr=err, env=env, pass_fds=(qmp_c.fileno(),))
    qmp_c.close()
    qmp_s.settimeout(60)
    qmp = qmp_s.makefile("rwb", buffering=0)
    seen = {}
    try:
        assert "QMP" in json.loads(qmp.readline())
        tu._qmp_execute(qmp, "qmp_capabilities")
        deadline = time.time() + 120
        while b"NO DISC" not in errlog.read_bytes() and time.time() < deadline:
            time.sleep(0.5)
        assert b"NO DISC" in errlog.read_bytes(), "the control_sync build did not reach the idle display"

        def snap():
            tu._qmp_execute(qmp, "stop")
            vals = {
                "pool": tu._qmp_read(qmp, TICK_POOL, "w"),
                "pfprl_shadow": tu._qmp_read(qmp, PFPRL_SHADOW, "h"),
                "pfdrl_shadow": tu._qmp_read(qmp, PFDRL_SHADOW, "h"),
                "cont1_play": tu._qmp_read(qmp, CONT1_PLAY, "b"),
                "cont2_cue": tu._qmp_read(qmp, CONT2_CUE, "b"),
                "role": tu._qmp_read(qmp, csync_role, "w"),
                "faults": tu._qmp_read(qmp, csync_rx_faults, "w"),
                "ms": tu._qmp_read(qmp, TICK_MS, "w"),
                "secs": tu._qmp_read(qmp, STANDBY_SECONDS, "h"),
            }
            tu._qmp_execute(qmp, "cont")
            return vals

        first = snap()
        time.sleep(10)
        second = snap()
        seen = {"first": first, "second": second}
        dump = tmp_path / "region.bin"
        tu._qmp_execute(qmp, "human-monitor-command",
                        **{"command-line": f'pmemsave {L.REGION:#x} {L.REGION_END - L.REGION:#x} "{dump}"'})
        region = dump.read_bytes()
    finally:
        qmp.close()
        qmp_s.close()
        proc.terminate()
        proc.wait(timeout=10)

    print("control_sync live:", seen)
    assert first["pool"] == second["pool"] == gate, seen
    assert (first["pfprl_shadow"] & 0xC000) == 0xC000, seen
    assert (second["pfprl_shadow"] & 0xC000) == 0xC000, seen
    assert (first["pfdrl_shadow"] & 0x2000) == 0, seen
    assert (second["pfdrl_shadow"] & 0x2000) == 0, seen
    assert first["cont1_play"] == second["cont1_play"] == 0, seen
    assert first["cont2_cue"] == second["cont2_cue"] == 0, seen
    assert first["role"] == second["role"] == 0, seen
    assert first["faults"] == second["faults"] == 0, seen
    assert 0 < first["ms"] < second["ms"], seen
    assert second["secs"] > first["secs"], seen

    text_end = p_built.symbols["__bss_start"] - L.PAYLOAD
    assert region[L.HEADER:L.HEADER + text_end] == p_built.blob[:text_end]
    assert struct.unpack_from(">I", region, L.GUARD_HI_ADDR - L.REGION)[0] == L.GUARD_HI
    assert struct.unpack_from(">I", region, 0)[0] == L.GUARD_LO
