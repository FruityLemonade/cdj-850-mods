# SPDX-License-Identifier: GPL-2.0-or-later
"""pcm_zero_copy on the CDJ-850 MAIN 1.13: no staging copy at 44.1 kHz.

usb_decode_fill (0x0C0BF6BA) runs every decoded block through
pcm_rate_copy(src, dst = 0x0CE541BC, 2, samples, &frames_out) (0x0C0F95E6,
pool 0x0C0BFA4C). At 44.1 kHz (*0x0CE6DBAC == 44100, also 88.2 kHz after
hires) that is a plain memcpy of the block into the staging buffer
0x0CE541BC, frames_out = samples / 2. usb_decode_fill then hands the staging
buffer, from the trim offset on (0x0CE541B2 * 4) and possibly in two parts
(the end of a ring request, then the rest after the next request), to
FUN_0C0C02D4, whose pcm_ring_write (pool 0x0C0C056C) copies it again into the
ring. Both parts are written in the same pass of the decode loop, before the
next usb_decoder_read refills the decode buffer (0x0C0BF760..0x0C0BF9B8), and
nothing else reads the staging buffer.

* pcm_zero_copy: pool 0x0C0BFA4C -> c850_rate_copy (payload/common/
  c850_rate.c, shared with hires). At 44.1 kHz pcm_zero_copy_rate sets
  frames_out as stock does and copies nothing; it records the block (src, dst,
  bytes). Other rates go to the stock copy and clear the record.
* pcm_zero_copy_write: pool 0x0C0C056C -> c850_pcm_write (payload/common/
  c850_pcm.c, shared with hot_cues and waveform). A source inside the recorded
  staging range is moved to the same offset in the decoded block, so the ring
  receives the bytes stock's copy would have put there.

Outside the boot-critical closure; the decoder task only.
"""
from sigpatch import Anchor, PoolRedirect

PAYLOAD_COMMON = ('c850_rate', 'c850_pcm')

MODS = {
    # usb_decode_fill: mov.l; mov.l @(16,r15),r5; add r10,r4; mov.l @(4,r15),r7;
    # mov.l @(0x0C0BFA4C),r10; jsr @r10; mov #2,r6. Index 4 is the mov.l at 0x0C0BF894.
    'pcm_zero_copy': PoolRedirect(
        what='USB decode: 44.1 kHz blocks are not copied into the staging buffer (shared c850_rate)',
        target='main', fw_versions=('1.13',),
        anchor=Anchor(sig=[0xD46E, 0x55F4, 0x34AC, 0x57F1, 0xDA6D, 0x4A0B, 0xE602], index=4, literal=True),
        old=0x0C0F95E6, routine='payload:c850_rate_copy'),
    # FUN_0C0C02D4: bf; mov r12,r4; mov.l @(0x0C0C056C),r2; jsr @r2; mov r13,r5; mov.l
    'pcm_zero_copy_write': PoolRedirect(
        what='USB decode: the ring is written from the decoded block (shared c850_pcm)',
        target='main', fw_versions=('1.13',),
        anchor=Anchor(sig=[0x8B23, 0x64C3, 0xD29C, 0x420B, 0x65D3, 0xD69C], index=2, literal=True),
        old=0x0C0EFB9A, routine='payload:c850_pcm_write'),
}
