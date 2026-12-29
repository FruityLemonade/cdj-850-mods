# SPDX-License-Identifier: GPL-2.0-or-later
"""waveform on the CDJ-350 MAIN 1.14: a scrolling waveform under the title.

* static: the two pool words have one reader each; the meter's word is boot-critical (the display
  pass also runs in service mode) and gated; the redirects apply alone and with info_order, and
  the image passes the validator;
* the payload on the SH-2A interpreter: the cells decoded back to a 65x7 bitmap for a PCM ring
  with known levels (heights, playhead, buffer edges, ring wrap, zoom), the title from the text
  slot, the INFO rotary with and without info_order, stock drawing in every other case, and how
  many sectors one display pass measures;
* live (QEMU + baken stick): the three views on the INFO rotary, read from the panel pages MAIN
  sends, against the kicks of the track; the title stays and no page is ever blank.
"""
import os
import struct
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
import emu  # noqa: E402
from emu import EMU  # noqa: E402
sys.path.insert(0, str(ROOT / "mods"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import patch_main  # noqa: E402
import payloadbuild  # noqa: E402
from sh2a import Memory, Sh2a  # noqa: E402
from test_cdj850_hot_cues import _stub  # noqa: E402

MAIN = EMU / "extract" / "cdj350" / "main_unpacked.bin"
BASE = 0x0C000000
NAMES = ["waveform", "waveform_scroll"]
INFO_ORDER = ["info_order_page0", "info_order_page1", "info_order_scroll", "info_order_meta"]
POOLS = [(0x0C05FCB4, 0x0C0675CC, 0x0C05FC74), (0x0C0C9048, 0x0C0D664A, 0x0C0C8F8A)]

ROW1, ROW2 = 0x0C9B89F4, 0x0C9B8A48
TEXT1, TEXT2 = 0x0C9B85CE, 0x0C9B85DE
METER_FLAG, MESSAGE = 0x0C9B8ABF, 0x0C9B8AEB
FONT = 0x0C13EB3A
RING, SECTOR, SLOTS = 0x0C1D7710, 0x930, 2400
LABELS = 0x0C73F4F0
READ, WRITE, OLDEST, FRAME, LENGTH = 0x0C7E4D10, 0x0C7E4D12, 0x0C7E4D14, 0x0C7E4D30, 0x0C7E4DBC
PAGE, SOURCE, STATES = 0x0CD48BE2, 0x0CD48D06, 0x0CD48D11
LOG = 0x0DDFE000
PLAYHEAD = 22

needs_toolchain = pytest.mark.skipif(not payloadbuild.have_toolchain(), reason="sh-elf toolchain not installed")
needs_main = pytest.mark.skipif(not MAIN.is_file(),
                                reason="extract/cdj350/main_unpacked.bin is not present (needs CDJ_EMULATOR)")


@needs_main
def test_pool_words_have_one_reader_and_the_boot_critical_one_is_gated():
    import bootcrit
    from players.cdj350 import GATED_BOOT_POOLS
    img = MAIN.read_bytes()
    bc = bootcrit.closure(img, BASE, byteorder=">")
    readers = {pool: [] for pool, _, _ in POOLS}
    for pc in range(BASE, BASE + len(img) - 1, 2):
        w = struct.unpack_from(">H", img, pc - BASE)[0]
        if (w & 0xF000) == 0xD000:
            pool = (pc & ~3) + 4 + (w & 0xFF) * 4
            if pool in readers:
                readers[pool].append(pc)
    for pool, stock, reader in POOLS:
        assert struct.unpack_from(">I", img, pool - BASE)[0] == stock
        assert readers[pool] == [reader], hex(pool)
        assert bool(bc.hit(pool - BASE, pool - BASE + 4)) == (pool in GATED_BOOT_POOLS), hex(pool)


@needs_main
@needs_toolchain
@pytest.mark.parametrize("names", [NAMES, INFO_ORDER, NAMES + INFO_ORDER])
def test_redirects_apply_and_validate(names):
    import c850loader
    import validate
    from players.cdj350 import GATED_BOOT_POOLS, LOADER_STARTUP, MAIN_PROFILE
    stock = MAIN.read_bytes()[:LOADER_STARTUP.image_len]
    report, spans = {}, {}
    out = patch_main.patch(stock, patch_main.with_loader(names, "cdj350"), "cdj350", report, spans)
    assert {report[n][0] for n in names} <= {"applied", "already applied"}, report
    assert c850loader.verify(stock, out, startup=LOADER_STARTUP) == []
    rep = validate.Report()
    validate.check_main_image(stock, out, MAIN_PROFILE, spans, rep, startup=LOADER_STARTUP,
                              gated_boot_pools=GATED_BOOT_POOLS)
    assert rep.exit_code == 0, rep.text()


@needs_main
def test_cell_layout_matches_the_stock_font():
    """The dot order this mod writes, checked against stock's own letters."""
    img = MAIN.read_bytes()
    glyph = img[FONT - BASE + ord("F") * 6:][:6]
    assert _dots(glyph) == ["#####", "#....", "#....", "####.", "#....", "#....", "#...."]


# ---- interpreter ----

@pytest.fixture(scope="module", params=[["waveform"], ["waveform", "info_order"]], ids=["alone", "info_order"])
def p(request):
    if not payloadbuild.have_toolchain():
        pytest.skip("sh-elf toolchain not installed")
    return payloadbuild.build(request.param, "cdj350")


def _sym(p, name):
    a = payloadbuild.lookup(p.symbols, name)
    assert a is not None, name
    return a


def _dots(cell):
    v = int.from_bytes(cell[:5], "little")
    return ["".join("#" if v >> (5 * r + 4 - c) & 1 else "." for c in range(5)) for r in reversed(range(7))]


def _bitmap(m, row):
    cells = [_dots(bytes(m.read(row + 6 * i, 6))) for i in range(13)]
    return ["".join(c[r] for c in cells) for r in range(7)]


def _heights(m):
    """Dots per column with the playhead's inversion undone; every column must be filled from the bottom."""
    out = []
    for col in range(65):
        dots = "".join(line[col] for line in _bitmap(m, ROW2))
        if col == PLAYHEAD:
            dots = dots.translate(str.maketrans("#.", ".#"))
        n = dots.count("#")
        assert dots == "." * (7 - n) + "#" * n, (col, dots)
        out.append(n)
    return out


def _counting_stub(k):
    return """
        mov.l   1f,r1
        mov.l   @r1,r0
        add     #1,r0
        rts
        mov.l   r0,@r1
        .align 2
1:      .long   %#x
""" % (LOG + 4 * k)


def _label_stub(offset):
    """Stock's USB label lookup: the 16-byte ring slot record."""
    return """
        exts.w  r4,r0
        shll2   r0
        shll2   r0
        mov.l   1f,r1
        rts
        mov.l   @(r0,r1),r0
        .align 2
1:      .long   %#x
""" % (LABELS + offset)


def _mem(p):
    m = Memory()
    m.add(0x0DE00020, p.blob)
    m.add(0x0DDFD000, bytes(0x3000))
    m.add(0x0C9B8500, bytes(0x600))
    m.add(FONT, b"".join(bytes([c, 1, 2, 3, 4, 5]) for c in range(256)))
    m.add(RING, bytes(SLOTS * SECTOR))
    m.add(LABELS, b"\xff" * (SLOTS * 16))
    m.add(0x0C7E4D00, bytes(0x100))
    m.add(0x0C1CAF00, bytes(0x40))
    m.add(0x0CD48400, bytes(0xA00))
    _stub(m, 0x0C0675CC, _counting_stub(0))               # the stock phase meter
    _stub(m, 0x0C0D664A, _counting_stub(1))               # info_page_scroll
    _stub(m, 0x0C0090D6, _label_stub(0))                  # sector -> frame
    _stub(m, 0x0C006950, _label_stub(8))                  # sector -> track
    m.write(TEXT1, b"TITLE        ")
    m.write(TEXT2, b"             ")
    m.write(METER_FLAG, b"\1")
    m.write(PAGE, b"\2")
    m.write(SOURCE, b"\2")
    m.write(STATES + 2, b"\3")
    m.put32(LENGTH, 75 * 300)
    m.put32(_sym(p, "waveform_view"), 1)
    return m


def _call(p, m, name, *args):
    cpu = Sh2a(m)
    cpu.r[15] = 0x0DDFFF00
    for i, a in enumerate(args):
        cpu.r[4 + i] = a & 0xFFFFFFFF
    cpu.run(_sym(p, name), Sh2a.RET, 1000000)
    m.steps = cpu.steps
    return cpu.r[0]


def _fill(m, first, last, level, slot0=0, track=1):
    """Frames first..last-1 in the ring; level(frame) is the sample amplitude."""
    for f in range(first, last):
        s = (slot0 + f) % SLOTS
        a = level(f)
        m.write(RING + s * SECTOR, struct.pack(">hh", a, -a) * (SECTOR // 4))
        m.put32(LABELS + s * 16, f)
        m.put32(LABELS + s * 16 + 8, track)


def _at(m, frame, oldest, end, slot0=0):
    m.put32(FRAME, frame)
    m.write(READ, struct.pack(">HHH", (slot0 + frame) % SLOTS, (slot0 + end) % SLOTS, (slot0 + oldest) % SLOTS))


def _draw(p, m, passes=10):
    for _ in range(passes):
        _call(p, m, "waveform_meter")


LOUD, SOFT = 0x7000, 0x0400


@pytest.mark.parametrize("slot0", [0, 2300], ids=["flat", "ring wraps"])
def test_kicks_show_where_they_are(p, slot0):
    """A loud sector every 30 frames (10 columns) over a soft bed, half the row past the write index empty."""
    m = _mem(p)
    _fill(m, 0, 390, lambda f: LOUD if f % 30 == 0 else SOFT, slot0)
    _at(m, 300, 0, 390, slot0)
    _draw(p, m)
    h = _heights(m)
    for col, dots in enumerate(h):
        f = 300 + (col - PLAYHEAD) * 3
        if f >= 390:
            assert dots == 0, col
        elif f % 30 == 0:
            assert dots == 7, col
        else:
            assert 1 <= dots <= 3, col
    assert bytes(m.read(ROW1, 78)) == b"".join(bytes([c, 1, 2, 3, 4, 5]) for c in b"TITLE        ")
    assert m.u32(LOG) == 0                                # the stock meter did not draw


@pytest.mark.parametrize("read,write,oldest", [(2300, 2400, 2000), (2400, 100, 2200), (300, 500, 2400)])
def test_an_index_one_past_the_ring_is_slot_0(p, read, write, oldest):
    """Stock leaves the write index at 2400 while the decoder pauses there (seen for 10 s at a time)."""
    m = _mem(p)
    _fill(m, 300, 1200, lambda f: LOUD, slot0=(read - 600) % SLOTS)
    m.put32(FRAME, 600)
    m.write(READ, struct.pack(">HHH", read, write, oldest))
    _draw(p, m)
    assert _heights(m)[:PLAYHEAD + 33] == [7] * (PLAYHEAD + 33)


def test_playhead_is_an_inverted_column(p):
    m = _mem(p)
    _fill(m, 0, 600, lambda f: LOUD)
    _at(m, 300, 0, 600)
    _draw(p, m)
    for line in _bitmap(m, ROW2):
        assert line == "#" * PLAYHEAD + "." + "#" * (64 - PLAYHEAD)


def test_silence_is_the_baseline_and_nothing_before_the_track(p):
    m = _mem(p)
    _fill(m, 0, 600, lambda f: 0)
    _at(m, 30, 0, 600)
    _draw(p, m)
    assert _heights(m) == [0] * (PLAYHEAD - 10) + [1] * (65 - PLAYHEAD + 10)


def test_shape_moves_one_column_without_changing(p):
    m = _mem(p)
    _fill(m, 0, 900, lambda f: 300 + (f * 7919) % 23000)
    _at(m, 300, 0, 900)
    _draw(p, m)
    before = _heights(m)
    _at(m, 301, 0, 900)
    _draw(p, m)
    assert _heights(m) == before                          # still the same column
    _at(m, 303, 0, 900)
    _draw(p, m)
    assert _heights(m)[:64] == before[1:]


@pytest.mark.parametrize("view,step", [(1, 3), (2, 6), (3, 12)])
def test_zoom(p, view, step):
    m = _mem(p)
    edge = 400
    _fill(m, 0, 1200, lambda f: LOUD if f >= edge else 0)
    m.put32(_sym(p, "waveform_view"), view)
    _at(m, 300, 0, 1200)
    _draw(p, m)
    h = _heights(m)
    first = next(c for c in range(65) if h[c] > 1)
    assert first == PLAYHEAD + edge // step - 300 // step
    assert set(h[first + 1:]) == {7}


def test_only_complete_sectors_of_this_track(p):
    """Slots at the write index (being decoded), older than the kept ones, or of another track stay empty."""
    m = _mem(p)
    _fill(m, 0, 600, lambda f: LOUD)
    for f in range(330, 600):
        m.put32(LABELS + f * 16 + 8, 2)
    _at(m, 300, 285, 360)
    _draw(p, m)
    assert _heights(m) == [0] * (PLAYHEAD - 5) + [7] * 15 + [0] * (65 - PLAYHEAD - 10)


def test_new_audio_in_a_slot_is_measured_again(p):
    m = _mem(p)
    _fill(m, 0, 600, lambda f: LOUD)
    _at(m, 300, 0, 600)
    _draw(p, m)
    _fill(m, 0, 600, lambda f: 0, track=2)                # next track, same frames
    _draw(p, m, 16)
    assert set(_heights(m)) == {1}


@pytest.mark.parametrize("amplitude,first,settled", [(0x1A00, 4, 7), (0x0C00, 3, 5)],
                         ids=["-14 dBFS", "-20 dBFS"])
def test_a_quiet_track_is_raised_within_limits(p, amplitude, first, settled):
    m = _mem(p)
    _fill(m, 0, 600, lambda f: amplitude)
    _at(m, 300, 0, 600)
    _draw(p, m, 1)
    assert max(_heights(m)) == first
    _draw(p, m)
    assert set(_heights(m)) == {settled}


def test_work_per_pass_is_bounded(p):
    m = _mem(p)
    _fill(m, 0, 1200, lambda f: SOFT)
    m.put32(_sym(p, "waveform_view"), 3)
    _at(m, 300, 0, 1200)
    scans = _sym(p, "waveform_scans")
    seen = [0]
    for _ in range(9):
        _draw(p, m, 1)
        seen.append(m.u32(scans))
        assert m.steps < 300000                           # of the 4 million cycles between two passes
    assert max(b - a for a, b in zip(seen, seen[1:])) <= 100
    assert seen[-1] == seen[-2] == 65 * 12
    renders = m.u32(_sym(p, "waveform_renders"))
    _draw(p, m, 8)                                        # paused: the columns are kept
    assert m.u32(_sym(p, "waveform_renders")) <= renders + 1


@pytest.mark.parametrize("addr,value", [
    (METER_FLAG, 0), (MESSAGE, 1), (0x0C1CAF1A, 2), (0x0C1CAF1A, 3), (0x0C1CAF1D, 1), (0x0CD4843D, 1),
    (STATES + 2, 0), (STATES + 2, 1), (STATES + 2, 10),
])
def test_stock_draws_when_the_view_is_not_shown(p, addr, value):
    m = _mem(p)
    _fill(m, 0, 600, lambda f: LOUD)
    _at(m, 300, 0, 600)
    m.write(addr, bytes([value]))
    _draw(p, m, 1)
    assert m.u32(LOG) == 1
    assert bytes(m.read(ROW1, 0x54 * 2)) == bytes(0x54 * 2)


def test_a_message_in_row_2_is_shown(p):
    m = _mem(p)
    m.write(TEXT2, b"JUMP 4       ")
    _draw(p, m, 1)
    assert bytes(m.read(ROW2, 78)) == b"".join(bytes([c, 1, 2, 3, 4, 5]) for c in b"JUMP 4       ")


def test_rotary(p):
    """Meter -> CLOSE -> MID -> MEDIUM and back; every other click goes to the page scroll."""
    m = _mem(p)
    view = _sym(p, "waveform_view")
    m.put32(view, 0)
    for want in (1, 2, 3, 3):
        _call(p, m, "c350_info_scroll", 1, 1)
        assert m.u32(view) == want
    for want in (2, 1, 0):
        _call(p, m, "c350_info_scroll", 0, 1)
        assert m.u32(view) == want
    assert m.u32(LOG + 4) == 0
    _call(p, m, "c350_info_scroll", 0, 1)                 # from the meter back to page 1
    assert m.u32(LOG + 4) == 1
    m.write(PAGE, b"\0")
    m.put32(view, 2)
    _call(p, m, "c350_info_scroll", 1, 1)                 # page 0: not ours, the view is dropped
    assert m.u32(LOG + 4) == 2 and m.u32(view) == 0
    if payloadbuild.lookup(p.symbols, "info_order_page0"):                                 # its rating sub-page still takes a click
        m.write(PAGE, b"\1")
        _call(p, m, "c350_info_scroll", 1, 1)
        assert m.u32(LOG + 4) == 2


def test_mod_off_is_stock(p):
    m = _mem(p)
    m.put32(_sym(p, "waveform_on"), 0)
    _draw(p, m, 1)
    assert m.u32(LOG) == 1
    m.put32(_sym(p, "waveform_view"), 0)
    _call(p, m, "c350_info_scroll", 1, 1)
    assert m.u32(_sym(p, "waveform_view")) == 0 and m.u32(LOG + 4) == 1


# ---- live ----

def _panel_rows(deck):
    """Both rows of cells from panel pages 1..6, as MAIN's packer (0x0C069058) lays them out."""
    slots, again = None, deck.mem(0x0C9B850C, 6 * 32)
    while slots != again:                                 # not while the packer is writing them
        slots, again = again, deck.mem(0x0C9B850C, 6 * 32)
    rows = [bytearray(78), bytearray(78)]
    for page in range(6):
        first = page * 5 if page < 2 else 10 + (page - 2) * 4
        for i, off in enumerate((1, 6, 11, 17, 22)[:5 if page < 2 else 4]):
            n = first + i
            rows[n % 2][n // 2 * 6:n // 2 * 6 + 5] = slots[page * 32 + off:page * 32 + off + 5]
    return rows


def test_live_views_on_the_panel(tmp_path):
    """GRID128 kicks every 35.2 frames: CLOSE shows them 11.7 columns apart, MID 5.9, MEDIUM 2.9."""
    import test_cdj350_quant_loops as tq
    qemu = emu.qemu_eb() or ""
    if not (os.path.isfile(qemu) and tq.FLASH.is_file() and tq.BAKEN.is_file() and payloadbuild.have_toolchain()):
        pytest.skip("cdj350 qemu, flash_cdj350.bin, baken or the toolchain not available (live tests need CDJ_EMULATOR)")
    flash = tmp_path / "flash.bin"
    subprocess.run([sys.executable, str(ROOT / "mods" / "patch_main.py"), "--flash", "--model", "cdj350",
                    str(tq.FLASH), str(flash), *NAMES], cwd=str(ROOT), check=True)
    view = payloadbuild.lookup(payloadbuild.build(["waveform"], "cdj350").symbols, "waveform_view")
    deck = tq.live_deck(tmp_path, flash, qemu,
                        "9000:usb:1500,13000:rot+2,15000:push:200,17000:push:200,"
                        "20000:rot+1,20500:rot+1,21000:rot+1,27000:rot+1,33000:rot+1")
    try:
        for want, spacing in ((1, 35.156 / 3), (2, 35.156 / 6), (3, 35.156 / 12)):
            deck.wait(lambda: deck.w(view) == want, 90)
            time.sleep(1.5)
            best = 0
            for _ in range(20):
                title, wave = _panel_rows(deck)
                assert any(title) and any(wave)
                m = Memory()
                m.add(ROW2, bytes(wave))
                h = _heights(m)
                assert max(h) >= 3, h
                peaks = [c for c in range(1, 65) if h[c] > 1 >= h[c - 1]]
                best = max(best, len(peaks))
                time.sleep(0.05)
            assert abs(best - 65 / spacing) <= 2, (want, best, h)
    finally:
        deck.close()
