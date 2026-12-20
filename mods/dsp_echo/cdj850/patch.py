# SPDX-License-Identifier: GPL-2.0-or-later
"""dsp_echo on the CDJ-850 MAIN 1.13: a stereo echo in the audio DSP program (see README.md)."""
from dsppatch import DspMod

# Segment 4, P:0895 is `CLR a y0,y:(r0)+`, the last stage of the output path: y0 and y1 hold the
# left and right sample on their way to the ESAI TX ring. It becomes `JSR $0090`; the routine at
# P:0090 (zeroed vector space, P:0080..P:00FD) mixes in the echo when SHI word 0 asks for it and
# runs the replaced instruction itself before it returns.
MODS = {
    'dspecho': DspMod(
        what='DSP56371 echo: 8192-frame feedback delay, on with SHI word 0 = 0x0080',
        target='dsp',
        fw_versions=('1.13',),
        edits=((0x0895, 0x4E5813, 0x0D0090),),
        code=((0x0090, 'dspecho'),),
    ),
}
