# SPDX-License-Identifier: GPL-2.0-or-later
"""jog_fx on the CDJ-850 MAIN 1.13: the CDJ-400's jog effects JET, WAH, BUBBLE, TRANS and ROLL.

Five pool-word redirects and the shared display hook; the code is C in
payload/jog_fx.c plus the shared payload/common/c850_ui.c (key filter chain,
FX/hot-cue mode exclusion, display flash). docs/cdj850-jog-fx-design.md.

* jog_fx_keys: pool 0x0C0ED038 (FUN_0C0DD492), read only by the mov.l at
  0x0C0ECEFC in panel_keys_to_internal_words: the shared key filter chain
  c850_ui_keys (beat_jump, hot_cues, ...). jog_fx's filter takes BEAT SELECT +
  VINYL (FX mode) and, in FX mode, the BEAT keys pressed with BEAT SELECT up.
* jog_fx_unpack: pool 0x0C0ED24C (FUN_0C0D60BC, the panel frame unpack), read
  only by the mov.l at 0x0C0ED1D6 in the playertask loop: jog_fx_unpack,
  which feeds the stock function an edited copy of the raw frame (the jog
  sets the depth, not scratch or bend) and writes the effect bits of
  0x0CE6C938 (SHI word 0). At run time it points the stock function's only
  read of the raw frame, pool 0x0C0D62EC (read at 0x0C0D610E), at the copy
  for the call and puts it back; the image keeps the stock word.
* jog_fx_send: pool 0x0C014EDC (dsp_build_runtime_shi_command 0x0C005D54),
  read only by the mov.l at 0x0C014E08, DjControlTask's runtime SHI send in deck
  playback: the shared c850_shi_send (dsp_echo uses it too) calls
  jog_fx_shi_send, which sets the TRANS gate bits, then calls the builder
  with the caller's r4..r7. The USB-audio send (pool 0x0C0159BC, mode 2)
  ignores the flags and stays stock.
* jog_fx_tick: pool 0x0C0EC838 (FUN_0C0EB388), the shared state tick c850_ui_tick
  (hot_cues, loop_roll, beat_jump, ...): ROLL's one-cycle BEAT 1 press that
  starts the stock loop and the RELOOP press that leaves it.
* jog_fx_roll: pool 0x0C07730C (isr_loop_out_reached 0x0C0158D4), the IRQ7
  feeder's forward loop-out test, the shared c850_loop_out_isr (loop_roll,
  quant_loops_blocks): jog_fx_out_hook comes first and owns the wrap while a
  ROLL plays, then lands on the shadow position at release.
* jog_fx_flash: c850_ui_flash_hook on the tail of display_stage_bpm (shared
  trampoline with bpm999 / bpm_decimals / hot_cues / beat_jump): JOG FX ON,
  the effect names, HOLD ON/OFF.
"""
from sigpatch import Anchor, Mod, PoolRedirect

PAYLOAD_COMMON = ('c850_ui', 'c850_loop_out', 'c850_ring', 'c850_shi_send')

# Tail of display_stage_bpm, as in mods/bpm999/cdj850/patch.py.
BPM_SITE = dict(
    sig=[0xD62E, 0x6260, 0x2228, 0x8902, 0xD62A, 0x6061, 0x8154],
    start=0,
    end=7,
)


def _redirect(what, sig, index, old, routine):
    return PoolRedirect(what=what, target='main', fw_versions=('1.13',),
                        anchor=Anchor(sig=sig, index=index, literal=True),
                        old=old, routine='payload:' + routine)


MODS = {
    # 0x0C0ECEF8: shared key filter chain c850_ui_keys (pool 0x0C0ED038).
    'jog_fx_keys': _redirect(
        'jog fx: BEAT SELECT + VINYL and the BEAT effect keys (shared key filter)',
        [0xD44E, 0x2AD1, 0xDE4E, 0x4E0B, 0x2401, 0xD94E], 2,
        0x0C0DD492, 'c850_ui_keys'),
    # 0x0C0ED1D6: mov.l @(0x0C0ED24C),r1; jsr/n @r1 (FUN_0C0D60BC).
    'jog_fx_unpack': _redirect(
        'jog fx: the jog sets the effect depth (panel frame unpack wrapper)',
        [0xD11D, 0x414B, 0xD71D, 0xDD1D, 0x6B70], 0,
        0x0C0D60BC, 'jog_fx_unpack'),
    # 0x0C014E00..: tst of 0x0C7F666D, then 0x0C014E08: mov.l @(0x0C014EDC),r3; jsr/n @r3
    # (DjControlTask; the mode-2 send at 0x0C01589A has the same three words after it).
    'jog_fx_send': _redirect(
        'jog fx: the TRANS gate on the runtime SHI send',
        [0xD635, 0x6260, 0x2228, 0x8B07, 0xD334, 0x434B, 0xE606], 4,
        0x0C005D54, 'c850_shi_send'),
    # 0x0C0EC73A: the shared state tick (as hot_cues_tick / loop_roll_tick).
    'jog_fx_tick': _redirect(
        'jog fx: ROLL starts and leaves its stock loop (shared state tick)',
        [0x4F16, 0x4BF0, 0xD33E, 0x434B, 0xD63E, 0x6060], 2,
        0x0C0EB388, 'c850_ui_tick'),
    # 0x0C07715A: the IRQ7 loop-out test (as loop_roll / quant_loops_blocks).
    'jog_fx_roll': _redirect(
        'jog fx: ROLL owns the loop wrap and lands on the shadow (IRQ7 loop-out test)',
        [0x6471, 0xE600, 0xDD6B, 0x4D0B, 0x55F4, 0x6E0C], 2,
        0x0C0158D4, 'c850_loop_out_isr'),
    # 0x0C062FEE: bsr display_stage_navigation_leds; nop; mov.l @(0x0C063130),r3; jsr/n @r3
    # (display_pack_saved_cues); mov.l @(0x0C063134),r3; jmp @r3. In the boot-critical
    # closure: players/cdj850.GATED_BOOT_POOLS.
    'jog_fx_leds': _redirect(
        'jog fx: the BEAT LEDs show the effect and HOLD in FX mode (display_stage_status, gated)',
        [0xB005, 0x0009, 0xD34F, 0x434B, 0xD34F, 0x432B], 2,
        0x0C06664E, 'jog_fx_leds'),
    'jog_fx_flash': Mod(
        what='jog fx: JOG FX ON / OFF and the effect names on the dot matrix',
        target='main',
        fw_versions=('1.13',),
        args=[],
        literal=False,
        hook=True,
        after=('bpm_decimals',),
        routine='payload:c850_ui_flash_hook',
        **BPM_SITE,
    ),
}
