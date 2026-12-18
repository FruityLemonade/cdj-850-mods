# SPDX-License-Identifier: GPL-2.0-or-later
"""loop_resize on the CDJ-350 MAIN 1.14: LOOP DIVIDE - / + halve / double the active loop.

On the CDJ-350, which has no CUE/LOOP CALL </> or MEMORY buttons, the
dedicated BEAT LOOP / LOOP DIVIDE - / + rocker (K0.9 / K0.8) performs grid-aware
halving and doubling (1/16 beat up to 32 beats, or frame halving/doubling off
grid), routed through the shared c350_ui_keys hook on pool 0x0C0C84A8.
"""
from sigpatch import Anchor, PoolRedirect

PAYLOAD_COMMON = ('c350_ui',)

MODS = {
    'loop_resize': PoolRedirect(
        what='loop resize: LOOP DIVIDE - / + halve / double the active loop (shared c350_ui_keys)',
        target='main',
        fw_versions=('1.14',),
        anchor=Anchor(sig=[0x3061, 0x9000, 0x3500, 0x8903, 0x0529, 0xE41B],
                      index=12, literal=True),
        old=0x0C0DC9B4,
        routine='payload:c350_ui_keys',
    ),
}
