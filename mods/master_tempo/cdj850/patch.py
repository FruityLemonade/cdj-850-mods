# SPDX-License-Identifier: GPL-2.0-or-later
"""master_tempo on the CDJ-850 MAIN 1.13: longer Master Tempo splice search."""
from dsppatch import DspMod

# Segment 3 (index 2) writes the drift table to Y:$3E0. The splicer (P:$5BE)
# jumps a fixed length once the drift reaches base + slope * |1 - speed|
# (stereo words, two per frame) without having found a matching marker. These
# are the literals of the three bases, by address in segment 3.
SEG3 = 2
MODS = {
    'mastertempo': DspMod(
        what='Master Tempo: search longer for a matching splice',
        target='dsp',
        fw_versions=('1.13',),
        edits=(((SEG3, 0x105), 0x000632, 0x000960),     # above 25 %
               ((SEG3, 0x111), 0x0005F3, 0x000960),     # 10 to 25 %
               ((SEG3, 0x11D), 0x000328, 0x0006A4)),    # 0.8 to 10 %
        code=(),
    ),
}
