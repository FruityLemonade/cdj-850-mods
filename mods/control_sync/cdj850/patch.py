# SPDX-License-Identifier: GPL-2.0-or-later
"""CDJ-850 MAIN 1.13: CONTROL-port deck-to-deck sync (3.5 mm mono TS cable).

Redirects tick_1ms pool 0x0C0B9300 (player_tick_1ms 0x0C0D6844) to
csync_tick_1ms, which neutralizes only the CONTROL jack section
(0x0C0D69AA..0x0C0D6AB3) while UTILITY CONTROL SYNC is ON and always
tail-calls stock 0x0C0D6844 so all unrelated 1 ms timers keep running.

Shares c850_ui, c850_ring, c850_phase_meter, and c850_tempo_sync with
usbb_link through exact shared PoolRedirect anchors and BPM_SITE hooks.
"""
from sigpatch import Anchor, Mod, PoolRedirect

PAYLOAD_COMMON = ('c850_ui', 'c850_ring', 'c850_phase_meter', 'c850_tempo_sync')

BPM_SITE = dict(
    sig=[0xD62E, 0x6260, 0x2228, 0x8902, 0xD62A, 0x6061, 0x8154],
    start=0, end=7, args=[], literal=False, hook=True,
)

MODS = {
    'control_sync': PoolRedirect(
        what='CONTROL-port sync: 1 ms tick handler on tick_1ms pool 0x0C0B9300 (index 7)',
        target='main',
        fw_versions=('1.13',),
        anchor=Anchor(sig=[0x4F22, 0xD70A, 0x6172, 0x7101, 0xD409, 0x440B, 0x2712, 0xD509, 0x454B,
                           0xD609, 0x464B, 0xD709, 0x474B, 0xD109, 0x414B, 0xD409, 0x444B, 0xD509,
                           0x454B, 0xD209, 0x422B, 0x4F26],
                      index=7, literal=True),
        old=0x0C0D6844,
        routine='payload:csync_tick_1ms',
    ),
    'control_sync_tick': PoolRedirect(
        what='CONTROL-port sync: shared playertask tick hook',
        target='main',
        fw_versions=('1.13',),
        anchor=Anchor(sig=[0x4F16, 0x4BF0, 0xD33E, 0x434B, 0xD63E, 0x6060],
                      index=2, literal=True),
        old=0x0C0EB388,
        routine='payload:c850_ui_tick',
    ),
    'control_sync_keys': PoolRedirect(
        what='CONTROL-port sync: shared key filter (BEAT SELECT + TEMPO / INFO / MASTER TEMPO)',
        target='main',
        fw_versions=('1.13',),
        anchor=Anchor(sig=[0xD44E, 0x2AD1, 0xDE4E, 0x4E0B, 0x2401, 0xD94E],
                      index=2, literal=True),
        old=0x0C0DD492,
        routine='payload:c850_ui_keys',
    ),
    'control_sync_utility_scroll': PoolRedirect(
        what='CONTROL-port sync: UTILITY list continues after VERSION No. (shared c850_ui items)',
        target='main',
        fw_versions=('1.13',),
        anchor=Anchor(sig=[0x35F1, 0x4020, 0xD26D, 0x424B, 0xD56D, 0xB6CC, 0x6450],
                      index=2, literal=True),
        old=0x0C0E4DF6,
        routine='payload:c850_ui_utility_scroll',
    ),
    'control_sync_utility_select': PoolRedirect(
        what='CONTROL-port sync: UTILITY CONTROL SYNC toggle (shared c850_ui items)',
        target='main',
        fw_versions=('1.13',),
        anchor=Anchor(sig=[0x3551, 0x8000, 0xD22A, 0x420B, 0xE403, 0xA1CF, 0x0009],
                      index=2, literal=True),
        old=0x0C0E4C14,
        routine='payload:c850_ui_utility_select',
    ),
    'control_sync_usb_settings': PoolRedirect(
        what='CONTROL-port sync: read MODSET.DAT on stick mount (shared c850_ui)',
        target='main',
        fw_versions=('1.13',),
        anchor=Anchor(sig=[0x1D01, 0xD575, 0xD775, 0x470B, 0x64D3, 0x2008, 0x8903],
                      index=2, literal=True),
        old=0x0C0C45B4,
        routine='payload:c850_ui_usb_mount',
    ),
    'control_sync_tempo_pitch': PoolRedirect(
        what='CONTROL-port sync: supply synced pitch to stock playback speed calculation',
        target='main',
        fw_versions=('1.13',),
        anchor=Anchor(sig=[0xE600, 0xE409, 0xD27F, 0x420B, 0x6563, 0xD47F, 0x2401],
                      index=2, literal=True),
        old=0x0C0D1F14,
        routine='payload:usbb_tempo_pitch',
    ),
    'control_sync_phase_tx': PoolRedirect(
        what='CONTROL-port sync: draw local and peer grids on INFO Page 2',
        target='main',
        fw_versions=('1.13',),
        anchor=Anchor(sig=[0xD23A, 0x6122, 0xD43A, 0xD63A, 0x2410,
                           0xD33A, 0x430B, 0x2610, 0xD33A, 0x434B],
                      index=8, literal=True),
        old=0x0C0664A8,
        routine='payload:c850_ui_tx_saved_cues',
    ),
    'control_sync_tempo_display': Mod(
        what='CONTROL-port sync: show applied sync BPM and pitch in the numeric display',
        target='main',
        fw_versions=('1.13',),
        after=('bpm999',),
        routine='payload:usbb_tempo_display',
        **BPM_SITE,
    ),
    'control_sync_tempo_flash': Mod(
        what='CONTROL-port sync: show sync status and UTILITY CONTROL SYNC messages',
        target='main',
        fw_versions=('1.13',),
        after=('control_sync_tempo_display', 'usbb_tempo_display', 'bpm_decimals'),
        routine='payload:c850_ui_flash_hook',
        **BPM_SITE,
    ),
    'control_sync_phase_display': Mod(
        what='CONTROL-port sync: use the bottom matrix row for the beat grid on INFO Page 2',
        target='main',
        fw_versions=('1.13',),
        after=('bpm999', 'bpm_decimals', 'info_order', 'waveform',
               'autostandby_flash', 'beat_jump_flash', 'browse_sort_display',
               'hot_cues_flash', 'jog_fx_flash', 'loop_roll_flash', 'quant_loops_flash',
               'usbb_tempo_flash', 'control_sync_tempo_flash'),
        routine='payload:usbb_phase_display',
        **BPM_SITE,
    ),
}
