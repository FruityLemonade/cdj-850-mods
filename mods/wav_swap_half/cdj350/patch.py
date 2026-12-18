# SPDX-License-Identifier: GPL-2.0-or-later
"""wav_swap_half on the CDJ-350 MAIN 1.14: the USB WAV decoder swaps only what it decoded.

Same code and bug as the CDJ-850 (wav_decode_block, 0x0C0564D4..0x0C0564EA):
the swap limit computes ((r1 * 16) / r11) * 2 / r13 (output bytes) for a
halfword loop. Turning `shll r7` (0x4700) at 0x0C0564E6 into `nop` (0x0009)
halves the limit to the exact number of decoded halfwords.
No payload and no loader needed.
"""
from sigpatch import DataPatch, Edit

MODS = {
    # 0x0C0564D4: mov.l @(4,r15),r1; mov r11,r0; mov r10,r5; mov #0,r4; mov r1,r7;
    # shll2 r7; shll2 r7; divu r0,r7; mov r13,r0; [shll r7]; divu r0,r7; bra
    'wav_swap_half': DataPatch(
        what='WAV decode: byte swap runs over the decoded halfwords only (limit halved)',
        target='main',
        fw_versions=('1.14',),
        table=bytes.fromhex('51f160b365a3e400671347084708478460d3'),
        before=0,
        reach=22,
        edits=(Edit(bytes.fromhex('47004784'), bytes.fromhex('00094784')),),
    ),
}
