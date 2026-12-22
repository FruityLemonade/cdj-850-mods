# SPDX-License-Identifier: GPL-2.0-or-later
"""dsp_echo on the CDJ-850 MAIN 1.13: a tempo-synced stereo echo in the audio DSP program (README.md).

* dspecho: the DSP routine. Segment 4, P:0895 is `CLR a y0,y:(r0)+`, the last stage of the output
  path: y0 and y1 hold the left and right sample on their way to the ESAI TX ring. It becomes
  `JSR $0080`; the routine at P:0080 (zeroed vector space, P:0080..P:00FD) mixes in the echo when
  SHI word 0 asks for it and runs the replaced instruction itself before it returns.
* dsp_echo_send: pool 0x0C014EDC (dsp_build_runtime_shi_command 0x0C005D54), DjControlTask's runtime
  SHI send in deck playback, read only by the mov.l at 0x0C014E08: the shared c850_shi_send (jog_fx),
  whose hook dsp_echo_pre_send (payload/dsp_echo.c) puts the delay for the tempo in word 0.
* dsp_echo_now1 / dsp_echo_now2: the task's sends out of turn (dsp_send_runtime_shi_now 0x0C005F24, pools
  0x0C0149F4 and 0x0C01543C): a stock word there would end the echo.
* dsp_echo_keys: BEAT SELECT + REV in CDJ jog mode arms the echo, on the shared key filter of c850_ui (pool 0x0C0ED038).
* dsp_echo_flash: ECHO ON / ECHO OFF on the dot matrix (c850_ui_flash_hook, the shared span).
"""
from dsppatch import DspMod
from sigpatch import Anchor, Mod, PoolRedirect

PAYLOAD_COMMON = ('c850_ui', 'c850_shi_send')

MODS = {
    'dspecho': DspMod(
        what='DSP56371 echo: a feedback delay of up to 16380 frames, set by SHI word 0',
        target='dsp',
        fw_versions=('1.13',),
        edits=((0x0895, 0x4E5813, 0x0D0080),),
        code=((0x0080, 'dspecho'),),
    ),
    # the jog_fx_send word (mods/jog_fx/cdj850/patch.py)
    'dsp_echo_send': PoolRedirect(
        what='dsp echo: the delay for the track tempo on the runtime SHI send (shared)',
        target='main', fw_versions=('1.13',),
        anchor=Anchor(sig=[0xD635, 0x6260, 0x2228, 0x8B07, 0xD334, 0x434B, 0xE606], index=4, literal=True),
        old=0x0C005D54, routine='payload:c850_shi_send'),
    # the backspin_now1 / backspin_now2 words (mods/backspin/cdj850/patch.py)
    'dsp_echo_now1': PoolRedirect(
        what='dsp echo: the same on the send before a play command (shared)',
        target='main', fw_versions=('1.13',),
        anchor=Anchor(sig=[0xD36F, 0x430B, 0x64D3, 0xE200, 0x64E3, 0xD66D, 0x2620, 0x65D3, 0x4DF4], index=0, literal=True),
        old=0x0C005F24, routine='payload:c850_shi_send_now'),
    'dsp_echo_now2': PoolRedirect(
        what='dsp echo: the same on the send for event bit 2 (shared)',
        target='main', fw_versions=('1.13',),
        anchor=Anchor(sig=[0x2668, 0x8F17, 0x2750, 0xD388, 0x430B, 0x64E3, 0xA012], index=3, literal=True),
        old=0x0C005F24, routine='payload:c850_shi_send_now'),
    # 0x0C0ECEF8: the hot_cues key-filter word (mods/hot_cues/cdj850/patch.py)
    'dsp_echo_keys': PoolRedirect(
        what='dsp echo: BEAT SELECT + REV in CDJ jog mode (shared key filter)',
        target='main', fw_versions=('1.13',),
        anchor=Anchor(sig=[0xD44E, 0x2AD1, 0xDE4E, 0x4E0B, 0x2401, 0xD94E], index=2, literal=True),
        old=0x0C0DD492, routine='payload:c850_ui_keys'),
    'dsp_echo_flash': Mod(
        what='dsp echo: ECHO ON / ECHO OFF on the display',
        target='main', fw_versions=('1.13',), args=[], literal=False, hook=True,
        after=('bpm_decimals',), routine='payload:c850_ui_flash_hook',
        sig=[0xD62E, 0x6260, 0x2228, 0x8902, 0xD62A, 0x6061, 0x8154], start=0, end=7),
}
