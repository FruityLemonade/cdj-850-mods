/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * quant_loops_feed_hook -- hook on 0x0C0766AA of the feeder ISR. The moved span
 * ends in "cmp/eq #2,r0" and the branch behind it reads T, so the compare runs
 * again after the C routine. r4 = the saved r0-r7 (sigpatch.py, trampoline()).
 * In the service modes the hook is skipped and T is 0: the ISR then goes on to
 * its next test, as for every value but 2.
 */
    .text
    .align 2
    .global _quant_loops_feed_hook
_quant_loops_feed_hook:
    sts.l   pr, @-r15
    mov.l   r4, @-r15
    mov.l   .L_feed, r1
    jsr     @r1
    nop
    mov.l   @r15+, r4
    mov.l   @r4, r0
    lds.l   @r15+, pr
    rts
    cmp/eq  #2, r0
    .align 2
.L_feed:
    .long   _quant_loops_feed
