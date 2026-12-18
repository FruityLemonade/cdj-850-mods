# SPDX-License-Identifier: GPL-2.0-or-later
"""pcm_zero_copy on the CDJ-350 MAIN 1.14: no staging copy at 44.1 kHz.

Same mechanism as the CDJ-850: redirects pcm_rate_copy (pool 0x0C0B4284,
stock 0x0C0E4EFE) and pcm_ring_write (pool 0x0C0B4CD8, stock 0x0C0DCA1A)
through c350_rate_copy and c350_pcm_write.
"""
from sigpatch import Anchor, PoolRedirect

PAYLOAD_COMMON = ('c350_rate', 'c350_pcm')

MODS = {
    # usb_decode_fill 0x0C0B41EA: mov.l; mov.l @(16,r15),r5; add r10,r4; mov.l @(4,r15),r7;
    # mov.l @(0x0C0B4284),r10; jsr @r10; mov #2,r6.
    'pcm_zero_copy': PoolRedirect(
        what='USB decode: 44.1 kHz blocks are not copied into the staging buffer (shared c350_rate)',
        target='main', fw_versions=('1.14',),
        anchor=Anchor(sig=[0xD423, 0x55F4, 0x34AC, 0x57F1, 0xDA24, 0x4A0B, 0xE602], index=4, literal=True),
        old=0x0C0E4EFE, routine='payload:c350_rate_copy'),
    # 0x0C0B4AE6: bf; mov r12,r4; mov.l @(0x0C0B4CD8),r2; jsr @r2; mov r13,r5; mov.l
    'pcm_zero_copy_write': PoolRedirect(
        what='USB decode: the ring is written from the decoded block (shared c350_pcm)',
        target='main', fw_versions=('1.14',),
        anchor=Anchor(sig=[0x8B1D, 0x64C3, 0xD27B, 0x420B, 0x65D3, 0xD67A], index=2, literal=True),
        old=0x0C0DCA1A, routine='payload:c350_pcm_write'),
}
