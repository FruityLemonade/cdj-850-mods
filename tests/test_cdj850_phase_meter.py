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
        for base in (0x0C9D0000, 0x0C9D1000, 0x0C9D4000, 0x0C9D5000, 0x0CE6D000):
            self.mem.add(base, bytes(0x1000))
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
