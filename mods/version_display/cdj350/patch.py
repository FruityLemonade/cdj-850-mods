# SPDX-License-Identifier: GPL-2.0-or-later
"""version_display on the CDJ-350 MAIN 1.14: show custom + base version in UTILITY.

Hooks the shared c350_ui utility_draw_list pool (0x0C0666A4, already gated in
players/cdj350.GATED_BOOT_POOLS). On cursor 4 (Ver), displays "V<run> (1.14)".
"""
from sigpatch import Anchor, PoolRedirect

PAYLOAD_COMMON = ('c350_ui',)

MODS = {
    'version_display': PoolRedirect(
        what='Version display: UTILITY Ver shows "V<custom> (1.14)" (shared c350_ui)',
        target='main', fw_versions=('1.14',),
        anchor=Anchor(sig=[0xD230, 0x3021, 0x8000, 0x8802, 0x8B02, 0xD32E, 0x432B, 0x4F26],
                      index=5, literal=True),
        old=0x0C063C88, routine='payload:c350_ui_utility_draw'),
}
