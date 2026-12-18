/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * hires_track_check_rate_stock -- moved 10-byte entry of track_check_rate
 * (0x0C084886) on CDJ-350 MAIN 1.14.
 */
    .text
    .align 2
    .global _hires_track_check_rate_stock
_hires_track_check_rate_stock:
    movu.w  @(826, r4), r0
    mov     #-5, r2
    mov.l   .L_rate_table, r1
    shld    r2, r0
    mov.l   .L_resume, r2
    jmp     @r2
    nop
    .align 2
.L_rate_table:
    .long   0x0C176EB4
.L_resume:
    .long   0x0C084890
