# SPDX-License-Identifier: GPL-2.0-or-later
"""tempo_wide on the CDJ-350 MAIN 1.14: TEMPO cycles ±6 -> ±10 -> ±16 -> WIDE on USB."""
from sigpatch import DataPatch, Edit

# TEMPO button range step (0x0C0CA522..0x0C0CA558): after loading the USB flag
# *0x0CD48D0E -> r0 and the current range *0x0CD48BC5 -> r6 (1=±6, 2=±10, 3=±16,
# 4=WIDE), bf.s 0x0C0CA53C skips the USB step table (1->2->3->1, 4->3). Turning
# it into unconditional bra 0x0C0CA53C keeps the mov r6,r0 delay slot and takes
# the CD step table (1->2->3->4->1) on USB without altering *0x0CD48D0E.
USB_STEP_SPAN = bytes.fromhex('88018915880289118803890d8804890da00e0009')

# Pitch-scaling path (0x0C0C65F0..0x0C0C6620): guards the overflow-safe WIDE
# multiplier (0x51EB851F) on *0x0CD48D0E != 1. NOPing bt 0x0C0C6664 keeps WIDE
# scaling accurate on USB without altering *0x0CD48D0E for display/panel code.
WIDE_MATH_SPAN = bytes.fromhex('d213eefcea13edfa326d050a45ec60534004c901350c45ad')

MODS = {
    'tempowide': DataPatch(
        what='tempo wide: USB TEMPO steps ±16% -> WIDE (CD step table)',
        target='main',
        fw_versions=('1.14',),
        table=USB_STEP_SPAN,
        before=6,
        reach=6,
        edits=(Edit(bytes.fromhex('88018f0a'), bytes.fromhex('8801a00a')),),
    ),
    'tempowidemath1': DataPatch(
        what='tempo wide: enable overflow-safe WIDE pitch multiplier on USB',
        target='main',
        fw_versions=('1.14',),
        table=WIDE_MATH_SPAN,
        before=6,
        reach=6,
        edits=(Edit(bytes.fromhex('88018935'), bytes.fromhex('88010009')),),
    ),
}
