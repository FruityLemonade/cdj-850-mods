# SPDX-License-Identifier: GPL-2.0-or-later
"""loop_resize on the CDJ-350 MAIN 1.14: LOOP DIVIDE - / + halve / double the active loop.

On the CDJ-350, which has no CUE/LOOP CALL </> or MEMORY buttons, the
dedicated BEAT LOOP / LOOP DIVIDE - / + rocker (K0.9 / K0.8) performs grid-aware
halving and doubling (1/16 beat up to 32 beats, or frame halving/doubling off
grid), routed through the shared c350_ui_keys hook on pool 0x0C0C84A8.
loop_resize_flash (pool 0x0C0654F4, the display pass's panel packer) shows the
new length over the title.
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
    'loop_resize_flash': PoolRedirect(
        what='loop resize: messages over the title, drawn before the panel pages are packed (shared c350_ui)',
        target='main',
        fw_versions=('1.14',),
        # 0x0C0653BA: jsr/n @r3; bsr; nop; mov.l @(0x0C0654F4),r3; jsr/n @r3; mov #0,r2; mov #20,r4
        anchor=Anchor(sig=[0x434B, 0xBFA2, 0x0009, 0xD34C, 0x434B, 0xE200, 0xE414],
                      index=3, literal=True),
        old=0x0C069058,
        routine='payload:c350_ui_panel_pack',
    ),
}
