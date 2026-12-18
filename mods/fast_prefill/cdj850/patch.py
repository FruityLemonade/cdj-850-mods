# SPDX-License-Identifier: GPL-2.0-or-later
"""fast_prefill on the CDJ-850 MAIN 1.13: a shorter ring prefill after a CALL.

After a USB MEMORY CALL the audio task restarts the PCM ring and asks the
reader for 400 sectors (5.33 s) from slot 120, FUN_0C008C8A(4, .., 400, 120,
..) at 0x0C0F534E through pool 0x0C0F54D8 (read only at 0x0C0F534C), and
takes PLAY once about 150 of them are in. hot_cues' CALLs and beat_jump's far
jumps restart through the same request. SEARCH release (300 sectors from slot
0, 0x0C0F1EA2) and loading a track use other requests and are not changed.

* fast_prefill: pool 0x0C0F54D8 -> c850_ring_request (payload/common/
  c850_ring_req.c, shared with hot_cues). fast_prefill_count turns the
  400-from-120 request into fast_prefill_sectors (180, the floor hot_cues
  proved: below about 150 the deck stays in state 6). Stock streaming refills
  ahead once the cue is ready, as after 400.

The pool word is inside the boot-critical closure; it is a gated boot pool
(players/cdj850.GATED_BOOT_POOLS), so in an update mode the stock request runs.
"""
from sigpatch import Anchor, PoolRedirect

PAYLOAD_COMMON = ('c850_ring_req',)

MODS = {
    # 0x0C0F5348: mov.b @r6,r5; mov.l @(..),r7; mov.l @(0x0C0F54D8),r2; jsr @r2; mov r13,r6; add #12,r15
    # (the same anchor as hot_cues_prefill).
    'fast_prefill': PoolRedirect(
        what='USB CALL: the ring prefill is 180 sectors instead of 400 (gated, audio task, shared c850_ring_req)',
        target='main', fw_versions=('1.13',),
        anchor=Anchor(sig=[0x6560, 0xD760, 0xD262, 0x420B, 0x66D3, 0x7F0C], index=2, literal=True),
        old=0x0C008C8A, routine='payload:c850_ring_request'),
}
