# SPDX-License-Identifier: GPL-2.0-or-later
"""panel_probe on the CDJ-850 MAIN 1.13: a glass test, not a feature.

Can the panel CPU draw anything taller than the 100x5 strip? Once armed
(BEAT SELECT + TAG TRACK) the probe replaces the text burst MAIN sends to the
panel with test patterns. The code is C in payload/panel_probe.c.

* panel_probe: hook on the tail of display_stage_bpm (the span bpm999 uses):
  the step number in the BPM box, auto-run and the idle time-out.
* panel_probe_keys: pool 0x0C0ED038, the shared key filter chain c850_ui_keys.
* panel_probe_tx: pool 0x0C064DDC (panel_tx_saved_cues), the last builder of
  the text burst, through the shared c850_ui_tx_saved_cues. The stock builders
  run first and the rows, header fields and cue data they read stay as they are.
"""
from sigpatch import Anchor, Mod, PoolRedirect

PAYLOAD_COMMON = ('c850_ui',)

# Tail of display_stage_bpm, as in mods/bpm999/cdj850/patch.py.
BPM_SITE = dict(
    sig=[0xD62E, 0x6260, 0x2228, 0x8902, 0xD62A, 0x6061, 0x8154],
    start=0,
    end=7,
)

MODS = {
    'panel_probe': Mod(
        what='Panel probe: step number in the BPM box, auto-run and idle time-out',
        target='main', fw_versions=('1.13',), args=[], literal=False, hook=True,
        after=('bpm999', 'bpm_probe', 'bpm_decimals'),
        routine='payload:panel_probe_stage',
        **BPM_SITE,
    ),
    'panel_probe_keys': PoolRedirect(
        what='Panel probe: BEAT SELECT + TAG TRACK and the stepping keys (shared key filter)',
        target='main', fw_versions=('1.13',),
        anchor=Anchor(sig=[0xD44E, 0x2AD1, 0xDE4E, 0x4E0B, 0x2401, 0xD94E], index=2, literal=True),
        old=0x0C0DD492, routine='payload:c850_ui_keys',
    ),
    'panel_probe_tx': PoolRedirect(
        what='Panel probe: test burst in place of the text burst while armed',
        target='main', fw_versions=('1.13',),
        anchor=Anchor(sig=[0xD23A, 0x6122, 0xD43A, 0xD63A, 0x2410,
                           0xD33A, 0x430B, 0x2610, 0xD33A, 0x434B], index=8, literal=True),
        old=0x0C0664A8, routine='payload:c850_ui_tx_saved_cues',
    ),
}
