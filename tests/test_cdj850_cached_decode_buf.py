# SPDX-License-Identifier: GPL-2.0-or-later
"""cached_decode_buf on the CDJ-850 MAIN 1.13: usb_pcm_decode_buf through its cached alias.

* static: the two DataPatches (0x2DFE0000 -> 0x0DFE0000 in the pool words 0x0C0BF81C and
  0x0C0BFA48 of usb_decode_fill), the instructions that load them, that no other aligned word
  of MAIN points into 0x2DFE0000..0x2DFFFFFF, the four changed bytes, idempotence, outside
  the boot-critical closure, and the same result together with hires, wav_one_pass and
  wav_swap_half in either order.
"""
import struct
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
from emu import EMU  # noqa: E402
sys.path.insert(0, str(ROOT / "mods"))

import modelfw  # noqa: E402
import patch_main  # noqa: E402
import payloadbuild  # noqa: E402
import sigpatch  # noqa: E402

MAIN = EMU / "extract" / "cdj850" / "main_unpacked.bin"
BASE = 0x0C000000
PATCH = modelfw.mod_patch("cached_decode_buf", "cdj850")
NAMES = ["cached_decode_buf", "cached_decode_buf_rate"]
POOL_DECODER, POOL_RATE = 0x0C0BF81C, 0x0C0BFA48
UNCACHED, CACHED = 0x2DFE0000, 0x0DFE0000

needs_main = pytest.mark.skipif(not MAIN.is_file(), reason="extract/cdj850/main_unpacked.bin is not present (needs CDJ_EMULATOR)")
needs_toolchain = pytest.mark.skipif(not payloadbuild.have_toolchain(), reason="sh-elf toolchain not installed")


def u16(data, addr):
    return struct.unpack_from(">H", data, addr - BASE)[0]


def u32(data, addr):
    return struct.unpack_from(">I", data, addr - BASE)[0]


def pcrel_target(data, addr):
    """The literal address a mov.l @(disp,pc),Rn at addr loads from."""
    op = u16(data, addr)
    assert op & 0xF000 == 0xD000, hex(op)
    return (addr & ~3) + 4 + (op & 0xFF) * 4


def loaders(data, addr):
    """The mov.l @(disp,pc),Rn within reach (1020 bytes) that load the word at addr."""
    out = []
    for a in range(max(BASE, addr - 1024), addr, 2):
        op = u16(data, a)
        if op & 0xF000 == 0xD000 and (a & ~3) + 4 + (op & 0xFF) * 4 == addr:
            out.append(a)
    return out


def test_registry_and_mod_conf():
    assert list(PATCH.MODS) == NAMES
    for name in NAMES:
        m = PATCH.MODS[name]
        assert isinstance(m, sigpatch.DataPatch) and m.fw_versions == ("1.13",) and m.target == "main"
        assert m.edits == (sigpatch.Edit(struct.pack(">I", UNCACHED), struct.pack(">I", CACHED)),)
    conf = (ROOT / "mods" / "cached_decode_buf" / "mod.conf").read_text()
    assert "MOD_ENV=CDJ_MAIN_CACHED_DECODE_BUF+CDJ_MAIN_CACHED_DECODE_BUF_RATE\n" in conf
    assert "MOD_DEFAULT=off" in conf and "MOD_MODELS=cdj850,cdj350\n" in conf
    assert patch_main.with_loader(NAMES, "cdj850") == NAMES          # no payload, no loader
    assert patch_main.payload_folders(NAMES, "cdj850") == []


@needs_main
def test_stock_has_exactly_the_two_uncached_pointers():
    stock = MAIN.read_bytes()
    words = [BASE + o for o in range(0, len(stock) - 3, 4)
             if UNCACHED <= struct.unpack_from(">I", stock, o)[0] < UNCACHED + 0x20000]
    # The other two words in that range are halfword tables (0x2DFB, 0x2DFC, ... and
    # 0x2DF8, 0xBD25, 0x2DFF, ...): no mov.l @(disp,pc) loads them, so they are no pointers.
    literals = [w for w in words if loaders(stock, w)]
    assert literals == [POOL_DECODER, POOL_RATE]
    assert loaders(stock, POOL_DECODER) == [0x0C0BF756] and loaders(stock, POOL_RATE) == [0x0C0BF88C]
    # usb_decode_fill loads them: 0x0C0BF756 into the decoder's output slot, 0x0C0BF88C as
    # the source of pcm_rate_copy (pool 0x0C0BFA4C, called at 0x0C0BF896)
    assert pcrel_target(stock, 0x0C0BF756) == POOL_DECODER
    assert pcrel_target(stock, 0x0C0BF88C) == POOL_RATE
    assert pcrel_target(stock, 0x0C0BF894) == 0x0C0BFA4C and u32(stock, 0x0C0BFA4C) == 0x0C0F95E6
    for name in NAMES:
        assert stock.count(PATCH.MODS[name].table) == 1


@needs_main
def test_patch_changes_exactly_the_two_words_and_is_idempotent():
    stock = MAIN.read_bytes()
    report, spans = {}, {}
    out = patch_main.patch(stock, NAMES, "cdj850", report, spans)
    assert {n: report[n][0] for n in NAMES} == {n: "applied" for n in NAMES}
    diff = [BASE + a for a in range(len(stock)) if stock[a] != out[a]]
    assert diff == [POOL_DECODER, POOL_RATE]                          # 2D -> 0D, one byte each
    assert u32(out, POOL_DECODER) == CACHED and u32(out, POOL_RATE) == CACHED
    report2 = {}
    assert patch_main.patch(out, NAMES, "cdj850", report2) == out
    assert {n: report2[n][0] for n in NAMES} == {n: "present" for n in NAMES}


@needs_main
def test_boot_critical_closure_holds_no_written_byte():
    import bootcrit
    closure = bootcrit.closure(MAIN.read_bytes(), BASE, byteorder=">")
    for addr in (POOL_DECODER, POOL_RATE):
        assert not closure.hit(addr - BASE, addr - BASE + 4)


@needs_main
@needs_toolchain
def test_together_with_hires_and_the_wav_decoder_mods():
    stock = MAIN.read_bytes()
    hires = list(modelfw.mod_patch("hires", "cdj850").MODS)
    others = hires + ["wav_one_pass", "wav_swap_half"]
    a = patch_main.patch(stock, patch_main.with_loader(NAMES + others, "cdj850"), "cdj850")
    b = patch_main.patch(stock, patch_main.with_loader(others + NAMES, "cdj850"), "cdj850")
    assert a == b
    assert u32(a, POOL_DECODER) == CACHED and u32(a, POOL_RATE) == CACHED
    assert u32(a, 0x0C0BFA4C) != 0x0C0F95E6                          # hires still owns the copy
