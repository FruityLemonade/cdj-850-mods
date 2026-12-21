# SPDX-License-Identifier: GPL-2.0-or-later
"""backspin on the CDJ-850 MAIN 1.13: BEAT SELECT + REV plays a two-beat backspin and returns in time.

Shared pool words only; the code is C in payload/backspin.c and payload/common (PAYLOAD_COMMON).

* backspin_send: pool 0x0C014EDC (dsp_build_runtime_shi_command 0x0C005D54), DjControlTask's runtime
  SHI send in deck playback: the shared c850_shi_send (jog_fx, dsp_echo), whose first hook
  backspin_shi_send sets the speed and the mute for each command of a spin.
* backspin_keys / backspin_tick: the shared key filter (pool 0x0C0ED038) and state tick (pool
  0x0C0EC838) of c850_ui, as hot_cues, quant_loops and loop_roll redirect them.
* backspin_flash: NO SPIN / SPIN MISS on the dot matrix (c850_ui_flash_hook, the shared span).
"""
from sigpatch import Anchor, Mod, PoolRedirect

PAYLOAD_COMMON = ('c850_ui', 'c850_ring', 'c850_slip', 'c850_shi_send')


def _redirect(what, sig, index, old, routine):
    return PoolRedirect(what=what, target='main', fw_versions=('1.13',),
                        anchor=Anchor(sig=sig, index=index, literal=True),
                        old=old, routine='payload:' + routine)


MODS = {
    # the jog_fx_send word (mods/jog_fx/cdj850/patch.py)
    'backspin_send': _redirect(
        'backspin: speed and mute on the runtime SHI send (shared)',
        [0xD635, 0x6260, 0x2228, 0x8B07, 0xD334, 0x434B, 0xE606], 4,
        0x0C005D54, 'c850_shi_send'),
    # 0x0C0ECEF8: the hot_cues key-filter word (mods/hot_cues/cdj850/patch.py)
    'backspin_keys': _redirect(
        'backspin: BEAT SELECT + REV (shared key filter)',
        [0xD44E, 0x2AD1, 0xDE4E, 0x4E0B, 0x2401, 0xD94E], 2,
        0x0C0DD492, 'c850_ui_keys'),
    # 0x0C0EC73A: the hot_cues tick word
    'backspin_tick': _redirect(
        'backspin: reverse, shadow playhead and landing (shared state tick)',
        [0x4F16, 0x4BF0, 0xD33E, 0x434B, 0xD63E, 0x6060], 2,
        0x0C0EB388, 'c850_ui_tick'),
    'backspin_flash': Mod(
        what='backspin: NO SPIN / SPIN MISS on the display',
        target='main',
        fw_versions=('1.13',),
        args=[],
        literal=False,
        hook=True,
        after=('bpm_decimals',),
        routine='payload:c850_ui_flash_hook',
        sig=[0xD62E, 0x6260, 0x2228, 0x8902, 0xD62A, 0x6061, 0x8154],
        start=0,
        end=7,
    ),
}
