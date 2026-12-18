# SPDX-License-Identifier: GPL-2.0-or-later
"""CDJ-350 MAIN 1.14: USBdjLink core (USB+PC selects an export over USB-B).

Ports the core SH7263 USB-B function-mode link, MSC mount/unmount flow,
USB+PC entry, and 2-row FL drive-list UI. Dot-matrix phase meter, BEAT SELECT
sync combos, and shared metadata are omitted on this initial CDJ-350 port.
"""
from sigpatch import Anchor, PoolRedirect

PAYLOAD_COMMON = ('c350_ui',)

MODS = {
    'usbb_link': PoolRedirect(
        what='USBdjLink: fetch the drive list and mount the selected export from the MSC poll task',
        target='main', fw_versions=('1.14',),
        anchor=Anchor(sig=[0xD21A, 0x424B, 0xA002, 0x0009, 0xA001, 0xE000],
                      index=12, literal=True),
        old=0x0C01C9BA,
        routine='payload:usbb_link_poll',
    ),
    'usbb_link_irq': PoolRedirect(
        what='USBdjLink: the link interface, its EP0 requests and its two bulk pipes',
        target='main', fw_versions=('1.14',),
        anchor=Anchor(sig=[0x6062, 0x8801, 0x8B02, 0xD263, 0x422B, 0x0009],
                      index=10, literal=True),
        old=0x0C0F7BF8,
        routine='payload:usbb_link_irq',
    ),
    'usbb_link_source': PoolRedirect(
        what='USBdjLink: keep USB-B connected when the USB source is entered',
        target='main', fw_versions=('1.14',),
        anchor=Anchor(sig=[0x6673, 0xD273, 0x420B, 0x6573, 0x7F10, 0xA002],
                      index=12, literal=True),
        old=0x0C0F6386,
        routine='payload:usbb_link_enter_source',
    ),
    'usbb_link_keys': PoolRedirect(
        what='USBdjLink: recognize USB+PC and handle the drive list controls (shared c350_ui_keys)',
        target='main', fw_versions=('1.14',),
        anchor=Anchor(sig=[0x3061, 0x9000, 0x3500, 0x8903, 0x0529, 0xE41B],
                      index=12, literal=True),
        old=0x0C0DC9B4,
        routine='payload:c350_ui_keys',
    ),
    'usbb_link_display': PoolRedirect(
        what='USBdjLink: show drive names and status on the 2-row FL display',
        target='main', fw_versions=('1.14',),
        anchor=Anchor(sig=[0x4F26, 0xD62E, 0x6260, 0x2228, 0x8909, 0xD32D],
                      index=12, literal=True),
        old=0x0C0679CC,
        routine='payload:usbb_link_display',
    ),
}
