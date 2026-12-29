# SPDX-License-Identifier: GPL-2.0-or-later
"""beat_jump on the CDJ-350 MAIN 1.14: BPM LOCK + SEARCH << / >> jumps by beats.

Because the CDJ-350 has no BEAT SELECT or BEAT 1/2/4/8 pads, BPM LOCK (K2.2)
acts as the shift key:
  - BPM LOCK + SEARCH + / - jumps forward / back by N beats (or Loop Moves an
    active loop) on the rekordbox beat grid, keeping position inside the beat.
  - BPM LOCK + LOOP DIVIDE + / - steps the jump size (1/2/4/8/16/32 beats).
  - A plain BPM LOCK tap without a combo replays its press edge for stock use.
  - UTILITY > JUMP SIZE also views/cycles the jump size on the 2-row FL display.

Routed through the shared c350_ui_keys hook on pool 0x0C0C84A8 and the shared
UTILITY hooks on 0x0C0C902C / 0x0C0C9670 / 0x0C0666A4. beat_jump_flash (pool
0x0C0654F4, the display pass's panel packer) shows the messages over the title.
"""
from sigpatch import Anchor, PoolRedirect

PAYLOAD_COMMON = ('c350_ui', 'c350_ring')

MODS = {
    'beat_jump_keys': PoolRedirect(
        what='beat jump: BPM LOCK + SEARCH << / >> and LOOP DIVIDE -/+ (shared c350_ui_keys)',
        target='main',
        fw_versions=('1.14',),
        anchor=Anchor(sig=[0x3061, 0x9000, 0x3500, 0x8903, 0x0529, 0xE41B],
                      index=12, literal=True),
        old=0x0C0DC9B4,
        routine='payload:c350_ui_keys',
    ),
    'beat_jump_utility_scroll': PoolRedirect(
        what='beat jump: UTILITY list continues after Ver (shared c350_ui items)',
        target='main',
        fw_versions=('1.14',),
        anchor=Anchor(sig=[0x8802, 0x8B07, 0x34F1, 0x4018, 0x35F1, 0x401C, 0xD34B, 0x434B],
                      index=6, literal=True),
        old=0x0C0D641A,
        routine='payload:c350_ui_utility_scroll',
    ),
    'beat_jump_utility_select': PoolRedirect(
        what='beat jump: JUMP SIZE in UTILITY (shared c350_ui items)',
        target='main',
        fw_versions=('1.14',),
        anchor=Anchor(sig=[0x8802, 0x8B07, 0xD645, 0x3561, 0x8000, 0xD345, 0x430B, 0xE403],
                      index=5, literal=True),
        old=0x0C0D6374,
        routine='payload:c350_ui_utility_select',
    ),
    'beat_jump_utility_draw': PoolRedirect(
        what='beat jump: UTILITY rows of the mod items (shared c350_ui items)',
        target='main',
        fw_versions=('1.14',),
        anchor=Anchor(sig=[0xD230, 0x3021, 0x8000, 0x8802, 0x8B02, 0xD32E, 0x432B, 0x4F26],
                      index=5, literal=True),
        old=0x0C063C88,
        routine='payload:c350_ui_utility_draw',
    ),
    'beat_jump_flash': PoolRedirect(
        what='beat jump: messages over the title, drawn before the panel pages are packed (shared c350_ui)',
        target='main',
        fw_versions=('1.14',),
        # 0x0C0653BA: jsr/n @r3; bsr; nop; mov.l @(0x0C0654F4),r3; jsr/n @r3; mov #0,r2; mov #20,r4
        anchor=Anchor(sig=[0x434B, 0xBFA2, 0x0009, 0xD34C, 0x434B, 0xE200, 0xE414],
                      index=3, literal=True),
        old=0x0C069058,
        routine='payload:c350_ui_panel_pack',
    ),
}
