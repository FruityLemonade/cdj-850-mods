# SPDX-License-Identifier: GPL-2.0-or-later
"""usbb_link: the INFO Page 2 phase meter is there in link mode only."""
import struct

import pytest

from test_cdj850_dsp_echo import Send, needs_toolchain

RECORD, INFO_TRACK, INFO_CURSOR = 0x0C9D44D4, 0x0C9D1D96, 0x0CE6D1E4
MOUNTED, OFF, LIST, EXITING, VIA_HOST = 0, 1, 3, 6, 7
PAGE = [0x13, 0x14, 0x15]
ITEMS = [0x04, 0x0D, 0x07, 0x0A, 0x0F, 0x02, 0x23]


class Meter(Send):
    def __init__(self):
        super().__init__(mods=("usbb_link",))
        for base in (0x0C9D0000, 0x0C9D1000, 0x0C9D4000, 0x0C9D5000):
            self.mem.add(base, bytes(0x1000))
        self.mem.write(RECORD, struct.pack(">I", 3))
        self.mem.write(RECORD + 0x14, struct.pack(">H", 7))
        self.mem.write(INFO_TRACK, struct.pack(">H", 7))
        self.usb_mode()
        self.put(ITEMS)

    def usb_mode(self):
        try:
            self.mem.read(0x0CE6D25A, 1)
        except Exception:
            self.mem.add(0xce6d000, bytes(0x1000))
        self.mem.write(0x0CE6D25A, struct.pack(">B", 1))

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
def test_page_only_in_link_mode(linked):
    m = Meter()
    assert m.show(OFF) == ITEMS
    assert m.show(linked) == ITEMS[:2] + PAGE + ITEMS[2:]
    for status in (EXITING, VIA_HOST, OFF):
        assert m.show(status) == ITEMS and m.call("usbb_phase_active") == 0
        assert m.show(linked) == ITEMS[:2] + PAGE + ITEMS[2:]


@needs_toolchain
@pytest.mark.parametrize("cursor, after", [(1, 1), (2, 2), (5, 2), (7, 4)])
def test_the_cursor_stays_on_its_item(cursor, after):
    m = Meter()
    m.show(LIST)
    m.mem.write(INFO_CURSOR, bytes([cursor]))
    m.show(OFF)
    assert m.mem.read(INFO_CURSOR, 1)[0] == after
