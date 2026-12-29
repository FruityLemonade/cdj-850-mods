# SPDX-License-Identifier: GPL-2.0-or-later
"""The UTILITY items after VERSION No. (c850_ui.c) on the CDJ-850 MAIN 1.13: WAVE PLAYHEAD (waveform),
QUANTIZE (the quantize value 1 / 1/2 / 1/4 beat, quant_loops). Quantize on/off, hot-cue mode and
roll mode are BEAT SELECT combos and have no UTILITY item. (QUANTIZE DRIFT is gone: block-precise
loops need no drift correction, docs/cdj850-block-loops-design.md.)

* static: quant_loops and waveform redirect the same two UTILITY pool words to the same routines
  (the second is 'applied', shared), either mod alone brings them, the image passes the validator;
* the item table holds the linked mods' items;
* the compiled payload on the SH-2A interpreter (tests/sh2a.py): quant_loops alone has QUANTIZE
  as item 7 (the last: scrolling clamps), with waveform the waveform items follow it; scrolling
  stays stock before VERSION No.; a press steps the value; stock items go to
  utility_set_menu_level.
"""
import struct
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
from emu import EMU  # noqa: E402
sys.path.insert(0, str(ROOT / "mods"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import patch_main  # noqa: E402
import payloadbuild  # noqa: E402
from sh2a import Memory, Sh2a  # noqa: E402
from test_cdj850_hot_cues import _logger, _stub  # noqa: E402

MAIN = EMU / "extract" / "cdj850" / "main_unpacked.bin"
BASE = 0x0C000000
SCROLL_POOL, SELECT_POOL = 0x0C0E797C, 0x0C0E7F10
SETTINGS = 0x0C9DA23C
ROWS, MODE = 0x0C9D0B18, 0x0C9D0AF8
LEVEL, CURSOR, TIMEOUT = 0x0C1E108C, 0x0C1E108D, 0x0C1E1078
LOG = 0x0DDFE000
QUANT = ["quant_loops", "quant_loops_auto_send", "quant_loops_auto_send2", "quant_loops_auto_keep",
         "quant_loops_loop_in", "quant_loops_loop_out", "quant_loops_loop_out2", "quant_loops_keys",
         "quant_loops_flash", "quant_loops_tick", "quant_loops_blocks", "quant_loops_resize", "quant_loops_resize_req", "quant_loops_utility_scroll", "quant_loops_utility_select",
         "quant_loops_usb_settings"]
WAVE = ["waveform", "waveform_rotary", "waveform_utility_scroll", "waveform_utility_select",
        "waveform_center_marker", "waveform_tx_waveform", "waveform_usb_settings"]

needs_toolchain = pytest.mark.skipif(not payloadbuild.have_toolchain(), reason="sh-elf toolchain not installed")
needs_main = pytest.mark.skipif(not MAIN.is_file(), reason="extract/cdj850/main_unpacked.bin is not present (needs CDJ_EMULATOR)")


# ---- static ----

@needs_main
@needs_toolchain
@pytest.mark.parametrize("names,folders", [(QUANT, ["quant_loops"]), (WAVE, ["waveform"]),
                                           (QUANT + WAVE, ["quant_loops", "waveform"])])
def test_utility_words_shared_and_valid(names, folders):
    import validate
    from players.cdj850 import GATED_BOOT_POOLS, MAIN_PROFILE
    stock = MAIN.read_bytes()
    report, spans = {}, {}
    out = patch_main.patch(stock, patch_main.with_loader(names, "cdj850"), "cdj850", report, spans)
    assert {report[n][0] for n in names} == {"applied"}, report
    p = payloadbuild.build(folders, "cdj850")
    for pool, routine in ((SCROLL_POOL, "c850_ui_utility_scroll"), (SELECT_POOL, "c850_ui_utility_select")):
        gate = payloadbuild.lookup(p.symbols, payloadbuild.gate_name(routine))
        assert struct.unpack_from(">I", out, pool - BASE)[0] == gate
    if len(folders) == 2:
        assert report["waveform_utility_scroll"][1] == "shared with quant_loops_utility_scroll", report
        assert report["waveform_utility_select"][1] == "shared with quant_loops_utility_select", report
    rep = validate.Report()
    validate.check_main_image(stock, out, MAIN_PROFILE, spans, rep, gated_boot_pools=GATED_BOOT_POOLS)
    assert rep.exit_code == 0, rep.text()


@needs_toolchain
def test_item_table_has_the_linked_mods():
    for folders, want in (
        (["quant_loops"], ["ql_on_utility_item", "ql_q_utility_item"]),
        (["waveform"], ["wf_grid_utility_item", "wf_mod_utility_item", "wf_utility_item"]),
        (["hot_cues"], ["hc_utility_item"]),
        (["loop_roll"], ["lr_utility_item"]),
        (["auto_standby"], ["as_utility_item"]),
        (["quant_loops", "waveform"], ["ql_on_utility_item", "ql_q_utility_item", "wf_grid_utility_item", "wf_mod_utility_item", "wf_utility_item"]),
    ):
        p = payloadbuild.build(folders, "cdj850")
        a, b = (payloadbuild.lookup(p.symbols, n) for n in ("c850_ui_items_start", "c850_ui_items_end"))
        words = [struct.unpack_from(">I", p.blob, x - payloadbuild.BASE)[0] for x in range(a, b + 4, 4)]
        names = {v: k.lstrip("_") for k, v in p.symbols.items()}
        assert words[0] == 0 and words[-1] == 0
        assert sorted(names[w] for w in words[1:-1]) == want, folders


# ---- interpreter ----

def _sym(p, name):
    a = payloadbuild.lookup(p.symbols, name)
    assert a is not None, name
    return a


def _mem(p, name=b"HISTORY"):
    rec = bytearray(0x58)
    rec[0:3] = b"\xC3\x02\x10"
    rec[3:3 + len(name)] = name
    mem = Memory()
    mem.add(0x0DE00020, p.blob)
    mem.add(0x0DDFD000, bytes(0x3000))                    # log, stack
    mem.add(SETTINGS, bytes(rec))
    mem.add(0x0C9D0AF0, bytes(0x10))                      # display mode word
    mem.add(ROWS, bytes(3 * 0x105))
    mem.add(0x0C1E1070, bytes(0x20))                      # UTILITY timer, level, item
    mem.add(0x0CE49F50, bytes(8))                         # 1 ms tick
    mem.put32(MODE, 12)
    mem.write(LEVEL, b"\x02")
    _stub(mem, 0x0C08E9B0, _logger(0, 1))                 # settings save
    _stub(mem, 0x0C0E4DF6, _logger(1))                    # utility_scroll_item
    _stub(mem, 0x0C0E4C14, _logger(2))                    # utility_set_menu_level
    _stub(mem, 0x0C06F71C, _logger(3))                    # display update request
    return mem


def _call(p, mem, name, *args):
    cpu = Sh2a(mem)
    cpu.r[15] = 0x0DDFFF00
    for i, a in enumerate(args):
        cpu.r[4 + i] = a & 0xFFFFFFFF
    cpu.run(_sym(p, name), Sh2a.RET)
    return cpu.r[0]


def _calls(mem, k):
    return mem.u32(LOG + 0x40 * k + 28)


def _rows(p, mem):
    mem.write(ROWS, bytes(3 * 0x105))
    _call(p, mem, "c850_ui_flash_hook", 0, 0)
    row = lambda r: bytes(mem.read(ROWS + r * 0x105 + 5, mem.read(ROWS + r * 0x105 + 4, 1)[0])).decode()
    return row(1), row(2)


@needs_toolchain
def test_quantize_alone_is_item_7():
    p = payloadbuild.build(["quant_loops"], "cdj850")
    mem = _mem(p)
    mem.write(CURSOR, b"\x03")
    _call(p, mem, "c850_ui_utility_scroll", 1, 1)         # stock items: stock scroll
    assert _calls(mem, 1) == 1 and mem.read(CURSOR, 1) == b"\x03"
    mem.write(CURSOR, b"\x06")                            # VERSION No.
    _call(p, mem, "c850_ui_utility_scroll", 1, 1)
    assert mem.read(CURSOR, 1) == b"\x07" and mem.u32(TIMEOUT) == 15000 and _calls(mem, 3) == 1
    assert _rows(p, mem) == ("QUANTIZE", "ON")
    _call(p, mem, "c850_ui_utility_scroll", 1, 1)
    assert mem.read(CURSOR, 1) == b"\x08" and _rows(p, mem) == ("QUANTIZE SIZE", "1 BEAT")
    _call(p, mem, "c850_ui_utility_scroll", 1, 3)         # the last item: clamps
    assert mem.read(CURSOR, 1) == b"\x08"

    # a press on QUANTIZE SIZE steps 1 -> 1/2 -> 1/4 -> 1 beat (RAM/stick flags, no flash save)
    for value, div in (("1/2 BEAT", 2), ("1/4 BEAT", 4), ("1 BEAT", 1)):
        _call(p, mem, "c850_ui_utility_select", 3, 8)
        assert _rows(p, mem) == ("QUANTIZE SIZE", value) and _call(p, mem, "c850_ui_quant_div") == div
    assert _calls(mem, 0) == 0

    # Turning QUANTIZE OFF in UTILITY saves to flash/drive and hides QUANTIZE SIZE.
    _call(p, mem, "c850_ui_utility_select", 3, 7)
    mem.write(CURSOR, b"\x07")
    assert _rows(p, mem) == ("QUANTIZE", "OFF")
    assert _calls(mem, 0) == 1 and _call(p, mem, "c850_ui_quantize") == 0
    _call(p, mem, "c850_ui_utility_scroll", 1, 1)
    assert mem.read(CURSOR, 1) == b"\x07"                 # QUANTIZE SIZE hidden
    _call(p, mem, "c850_ui_utility_select", 3, 7)         # back ON
    assert _rows(p, mem) == ("QUANTIZE", "ON") and _call(p, mem, "c850_ui_quantize") == 1

    _call(p, mem, "c850_ui_utility_select", 3, 2)         # a stock item
    assert _calls(mem, 2) == 1 and mem.u32(LOG + 0x80) == 3 and mem.u32(LOG + 0x84) == 2
    _call(p, mem, "c850_ui_utility_scroll", 0, 1)
    assert mem.read(CURSOR, 1) == b"\x06"
    assert _rows(p, mem) == ("", "")                      # stock draws VERSION No.

    mem.put32(_sym(p, "quant_loops_on"), 0)               # the mod off at run time: no item
    _call(p, mem, "c850_ui_utility_scroll", 1, 1)
    assert mem.read(CURSOR, 1) == b"\x06"


@needs_toolchain
def test_quantize_before_the_waveform_items():
    p = payloadbuild.build(["quant_loops", "waveform"], "cdj850")
    mem = _mem(p)
    mem.write(CURSOR, b"\x06")
    _call(p, mem, "c850_ui_utility_scroll", 1, 1)
    assert mem.read(CURSOR, 1) == b"\x07" and _rows(p, mem) == ("QUANTIZE", "ON")
    _call(p, mem, "c850_ui_utility_scroll", 1, 1)
    assert mem.read(CURSOR, 1) == b"\x08" and _rows(p, mem) == ("QUANTIZE SIZE", "1 BEAT")
    _call(p, mem, "c850_ui_utility_scroll", 1, 1)
    assert mem.read(CURSOR, 1) == b"\x09" and _rows(p, mem) == ("WAVEFORM", "ON")
    _call(p, mem, "c850_ui_utility_scroll", 1, 1)
    assert mem.read(CURSOR, 1) == b"\x0A" and _rows(p, mem) == ("WAVE PLAYHEAD", "LEFT 1/3")
    _call(p, mem, "c850_ui_utility_select", 3, 10)        # WAVE PLAYHEAD -> CENTER (+0x21 bit 0)
    assert mem.read(SETTINGS + 0x21, 2) == b"\x51\x00"
    assert _rows(p, mem) == ("WAVE PLAYHEAD", "CENTER")
    mem.write(ROWS, bytes(3 * 0x105))
    _call(p, mem, "waveform_hook", 0, 0)                  # waveform's display hook draws it too
    assert bytes(mem.read(ROWS + 0x105 + 5, 13)) == b"WAVE PLAYHEAD"


@needs_toolchain
def test_all_experimental_utility_items_and_gating():
    folders = ["auto_standby", "bpm_decimals", "browse", "flac",
               "hot_cues", "info_order", "loop_resize", "loop_roll",
               "quant_loops", "waveform"]
    p = payloadbuild.build(folders, "cdj850")
    mem = _mem(p)
    want = [
        ("STANDBY TIME", "20 MIN"),
        ("QUANTIZE", "ON"),
        ("QUANTIZE SIZE", "1 BEAT"),
        ("BPM DECIMALS", "ON"),
        ("INFO ORDER", "ON"),
        ("BROWSE MODS", "ON"),
        ("HOT CUES", "ON"),
        ("SLIP MODE", "ON"),
        ("WAVEFORM", "ON"),
        ("WAVE PLAYHEAD", "LEFT 1/3"),
        ("BEAT GRID", "OFF"),
    ]
    for i, item in enumerate(want):
        mem.write(CURSOR, bytes([7 + i]))
        assert _rows(p, mem) == item
    _call(p, mem, "c850_ui_utility_scroll", 1, 5)         # nothing after BEAT GRID
    assert mem.read(CURSOR, 1) == bytes([6 + len(want)])

    # BEAT GRID (item 17) belongs to the deck: settings record +0x21 bits 2 and 3, not in the stick's
    # flags, and WAVE PLAYHEAD in the same byte keeps it
    ram = mem.u32(_sym(p, "ui_ram_flags"))
    for value, byte in (("DECK A", b"\x54"), ("DECK B", b"\x58"), ("OFF", b"\x00"), ("DECK A", b"\x54")):
        _call(p, mem, "c850_ui_utility_select", 3, 17)
        mem.write(CURSOR, bytes([17]))
        assert _rows(p, mem) == ("BEAT GRID", value)
        assert mem.read(SETTINGS + 0x21, 1) == byte and mem.u32(_sym(p, "ui_ram_flags")) == ram
    _call(p, mem, "c850_ui_utility_select", 3, 16)
    assert mem.read(SETTINGS + 0x21, 1) == b"\x55"      # CENTER
    _call(p, mem, "c850_ui_utility_select", 3, 17)
    assert mem.read(SETTINGS + 0x21, 1) == b"\x59"
    _call(p, mem, "c850_ui_utility_select", 3, 17)
    assert mem.read(SETTINGS + 0x21, 1) == b"\x51"

    # Toggle BPM DECIMALS (item 10) -> OFF
    _call(p, mem, "c850_ui_utility_select", 3, 10)
    mem.write(CURSOR, bytes([10]))
    assert _rows(p, mem) == ("BPM DECIMALS", "OFF")
    assert _call(p, mem, "c850_ui_flag", 0x0040) == 1

    # Toggle HOT CUES (item 13) -> OFF disables hot_cues_mode even when armed in RAM
    _call(p, mem, "c850_ui_set_hot_cues_armed", 1)
    assert _call(p, mem, "hot_cues_mode") == 1
    _call(p, mem, "c850_ui_utility_select", 3, 13)
    mem.write(CURSOR, bytes([13]))
    assert _rows(p, mem) == ("HOT CUES", "OFF")
    assert _call(p, mem, "hot_cues_mode") == 0


# ---- live ----

FLASH = EMU / "extract" / "cdj850" / "flash_cdj850.bin"
BAKEN = EMU / "tools" / "baken" / "baken"


@needs_toolchain
@pytest.mark.skipif(not FLASH.is_file(), reason="extract/cdj850/flash_cdj850.bin is not present (needs CDJ_EMULATOR)")
def test_live_quantize_value_in_utility(tmp_path):
    """QEMU with quant_loops + waveform: hold MENU, turn past VERSION No. to QUANTIZE 1 BEAT; a press
    steps it to 1/2 BEAT."""
    import importlib.util
    import os
    if os.name == "nt":
        pytest.skip("QMP socket descriptor inheritance requires POSIX")
    if not BAKEN.is_file() or importlib.util.find_spec("pyfatfs") is None:
        pytest.skip("tools/baken/baken and pyfatfs are needed (needs CDJ_EMULATOR)")
    sys.path.insert(0, str(EMU / "scripts" / "debug"))
    import cdj850_trace as tr

    stick = tmp_path / "quant.img"
    tr.build_stick(stick, {"device_name": "QUANT", "playlist": "Quant",
                           "tracks": [{"title": "GRID128", "bpm": 128, "first_downbeat": 0, "bars": 32}]})
    flash = tmp_path / "flash.bin"
    flash.write_bytes(patch_main.patch_flash(FLASH.read_bytes(), QUANT + WAVE, "cdj850"))

    script = "3800:menu:1700,6500:rot+6,7500:rot+1,8500:rot+1,9500:enter:200"
    with tr.Deck(stick, flash=flash, script=script, writable=True) as d:
        d.wait_line("[VERSION No.]", timeout=60)
        d.wait_line("[QUANTIZE]", "[ON]", timeout=60)
        d.wait_line("[QUANTIZE SIZE]", "[1 BEAT]", timeout=60)
        d.wait_line("[QUANTIZE SIZE]", "[1/2 BEAT]", timeout=60)
        d.wait_line("input release enter", timeout=60)
