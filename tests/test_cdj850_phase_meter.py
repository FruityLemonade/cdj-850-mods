# SPDX-License-Identifier: GPL-2.0-or-later
"""usbb_link: the INFO Page 2 phase meter is there in link mode only."""
from pathlib import Path
import struct
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "mods"))

import payloadbuild  # noqa: E402
from sh2a import Memory, Sh2a  # noqa: E402

needs_toolchain = pytest.mark.skipif(not payloadbuild.have_toolchain(), reason="sh-elf toolchain not installed")

RECORD, INFO_TRACK, INFO_CURSOR = 0x0C9D44D4, 0x0C9D1D96, 0x0CE6D1E4
MOUNTED, OFF, LIST, EXITING, VIA_HOST = 0, 1, 3, 6, 7
PAGE = [0x13, 0x14, 0x15]
ITEMS = [0x04, 0x0D, 0x07, 0x0A, 0x0F, 0x02, 0x23]


class Meter:
    """The payload in interpreter memory, with one loaded USB track on the INFO screen."""

    def __init__(self):
        self.p = payloadbuild.build(["usbb_link"], "cdj850")
        self.mem = Memory()
        self.mem.add(0x0DE00020, self.p.blob)
        self.mem.add(0x0DDFF000, bytes(0x1000))
        for base in (0x0C7F6000, 0x0C9D0000, 0x0C9D1000, 0x0C9D2000, 0x0C9D3000,
                     0x0C9D4000, 0x0C9D5000, 0x0CE49000, 0x0CE6D000):
            self.mem.add(base, bytes(0x1000))
        self.mem.add(0x0C0C688A, struct.pack(">HH", 0x000B, 0xE000))
        self.mem.add(0x0C0C6894, struct.pack(">HH", 0x000B, 0x0009))
        self.mem.write(RECORD, struct.pack(">I", 3))
        self.mem.write(RECORD + 0x14, struct.pack(">H", 7))
        self.mem.write(INFO_TRACK, struct.pack(">H", 7))
        self.mem.write(0x0CE6D25A, b"\x01")                  # playing from USB
        self.put(ITEMS)

    def sym(self, name):
        return payloadbuild.lookup(self.p.symbols, name)

    def call(self, name, *args):
        cpu = Sh2a(self.mem)
        cpu.r[15] = 0x0DDFFF00
        cpu.r[4:4 + len(args)] = args
        cpu.run(self.sym(name), Sh2a.RET)
        return cpu.r[0]

    def put(self, items):
        self.mem.write(RECORD + 0x851, bytes([len(items)] + items))

    def items(self):
        n = self.mem.read(RECORD + 0x851, 1)[0]
        return list(self.mem.read(RECORD + 0x852, n))

    def show(self, status):
        self.mem.write(self.sym("usbb_link_status"), struct.pack(">I", status))
        self.call("usbb_phase_display", 0, 0)
        return self.items()


@needs_toolchain
@pytest.mark.parametrize("linked", [MOUNTED, LIST])
def test_toggle_only_in_link_mode_and_info_list_untouched(linked):
    m = Meter()
    m.mem.write(0x0C9D0AF8, struct.pack(">I", 10))            # MODE_TITLE
    m.mem.write(INFO_CURSOR, b"\x00")
    # Off link: toggle does nothing, INFO items stay stock
    m.mem.write(m.sym("usbb_link_status"), struct.pack(">I", OFF))
    m.call("usbb_phase_toggle")
    assert m.show(OFF) == ITEMS and m.call("usbb_phase_active") == 0
    # On link: toggle opens Phase Meter without mutating INFO items
    m.mem.write(m.sym("usbb_link_status"), struct.pack(">I", linked))
    m.call("usbb_phase_toggle")
    assert m.show(linked) == ITEMS and m.call("usbb_phase_active") == 1
    # Second toggle returns to waveform
    m.call("usbb_phase_toggle")
    assert m.show(linked) == ITEMS and m.call("usbb_phase_active") == 0
    # Leaving link mode closes an open Phase Meter
    m.call("usbb_phase_toggle")
    assert m.show(linked) == ITEMS and m.call("usbb_phase_active") == 1
    for status in (EXITING, VIA_HOST, OFF):
        assert m.show(status) == ITEMS and m.call("usbb_phase_active") == 0


def _row_text(mem, r):
    base = 0x0C9D0B18 + r * 0x105
    n = mem.read(base + 4, 1)[0]
    return mem.read(base + 5, n)


def _advance_positions(text):
    """Return list of (x, byte) for non-space glyphs using CDJ-850 font advances.
    x is the strips' column: without the icon column the panel starts text at 1,
    and centers a row that does not fill it while no track is ready."""
    widths = {ord(" "): 3, 0xAD: 1, ord("|"): 2, ord("T"): 6}
    x = 1
    marks = []
    for b in text:
        if b not in (ord(" "), 0xAD):
            marks.append((x, b))
        x += widths[b]
    return marks, x


@needs_toolchain
def test_type2_phase_meter_layout():
    m = Meter()
    m.mem.write(0x0C9D0AF8, struct.pack(">I", 10))            # C850_DISPLAY_MODE = MODE_TITLE
    m.mem.write(INFO_CURSOR, b"\x00")                         # Waveform view (cursor 0)
    m.mem.write(0x0C9D0AFD, b"\x01")                          # icon column initially set
    # Set a 120 BPM beat grid (500 ms/beat) with playhead at beat 1 (ms = 0)
    m.mem.write(0x0C9D24FC + 0x70, struct.pack(">I", 1))      # PM_GRID_VALID = 1
    m.mem.write(0x0C9D24FC + 0x74, struct.pack(">I", 8))      # BEAT_COUNT = 8
    for i in range(8):
        entry = 0x0C9D2578 + i * 8
        m.mem.write(entry, struct.pack(">HHI", (i % 4) + 1, 12000, i * 500))
    m.mem.write(0x0C7F647C, struct.pack(">I", 0))             # PLAY_FRAME = 0 -> ms = 0

    m.mem.write(m.sym("usbb_link_status"), struct.pack(">I", LIST))
    m.call("usbb_phase_toggle")
    m.show(LIST)
    assert m.call("usbb_phase_active") == 1
    assert struct.unpack(">I", m.mem.read(0x0C9D0AF8, 4))[0] == 10  # MODE_TITLE
    assert m.mem.read(0x0C9D0AFD, 1)[0] == 0                        # flush-left

    # Row 0 has status text (no "PHASE METER" heading)
    row0 = _row_text(m.mem, 0).decode("ascii")
    assert "PHASE METER" not in row0
    assert row0 == "NO PLAYING PEER"

    # Row 1 has only the center '|' marker at col 50 when no peer is playing
    marks, total_x = _advance_positions(_row_text(m.mem, 1))
    assert marks == [(50, ord("|"))]
    assert total_x == 100

    # Now drive a playing peer at phase 0 (downbeat at col 50) through usbb_phase_display
    m.mem.write(m.sym("host_ready"), struct.pack(">I", 1))
    m.mem.write(m.sym("phase_peer"), struct.pack(">I", 500))  # phase=0, period=500
    m.mem.write(m.sym("phase_peer_at"), struct.pack(">I", 0))
    m.show(MOUNTED)
    assert _row_text(m.mem, 0).decode("ascii") == "YOU / PEER"
    marks, total_x = _advance_positions(_row_text(m.mem, 1))
    assert total_x == 100
    # Downbeat at col 50 is 'T' (left=48, stem at 50); regular beats are '|'
    assert (48, ord("T")) in marks
    assert any(b == ord("|") for _, b in marks)

    # Row 2 strip + red strip via usbb_phase_tx
    m.mem.write(0x0C9D07D0 + 2, b"\x0A")                      # TX_FRAME(0)[2] = MODE_TITLE
    m.mem.write(0x0C9D0B15, b"\x04")                          # TX_TEXT_LAST = 4
    m.call("usbb_phase_tx")

    # Reconstruct the 100-column local waveform strip from frames 5..12 (0x70..0x77)
    cols = []
    for k in range(8):
        frame = m.mem.read(0x0C9D07D0 + (5 + k) * 16, 16)
        assert frame[0] == 0x70 + k
        cols.extend(frame[3:15] if k == 0 else frame[1:15])
    cols = cols[:100]

    # No horizontal white line: empty columns are 0
    assert cols[5] == 0
    # Downbeat at col 50: inverted 'T' (1, 1, 15, 1, 1)
    assert cols[48:53] == [1, 1, 15, 1, 1]
    # Beat at col 62 (50 + 1*100/8 = 62): vertical bar 14
    assert cols[62] == 14

    # Red strip (frame 13, cmd 0x60) has only the center marker at col 50
    red = m.mem.read(0x0C9D07D0 + 13 * 16, 16)
    assert red[0] == 0x60
    expected = bytearray(13)
    expected[50 // 8] = 0x80 >> (50 % 8)
    assert bytes(red[2:15]) == bytes(expected)

    # Scrolling down to INFO details (MODE_INFO) automatically exits Phase Meter
    m.mem.write(0x0C9D0AF8, struct.pack(">I", 11))            # MODE_INFO
    m.show(MOUNTED)
    assert m.call("usbb_phase_active") == 0

