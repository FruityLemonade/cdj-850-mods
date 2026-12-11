/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * c850_ring.c -- read position and block-precise seek inside the PCM ring,
 * shared by the mods that move the read pointer (quant_loops, loop_roll,
 * beat_jump, usbb_link's Tempo Sync). Name 'c850_ring' in PAYLOAD_COMMON.
 * Split out of c850_loop_out.c so a mod that only seeks does not pull in
 * the loop-out dispatcher.
 *
 * Context: task or interrupt: no RTOS calls, small frames.
 */
#include "c850.h"

#define LO_CLEAR_SEGMENTS    C850_FN(0x0C015B18, void, (void))
#define LO_SEG_SOURCE        C850_U32(0x0C7F677C)   /* block source while loop segments exist */
#define LO_BEHIND_MAX        1000u                  /* played sectors the ring keeps (<= 1001) */

static u32 lo_mod(s32 v)
{
    while (v < 0)
        v += (s32)C850_PCM_RING_SLOTS;
    while (v >= (s32)C850_PCM_RING_SLOTS)
        v -= (s32)C850_PCM_RING_SLOTS;
    return (u32)v;
}

/* Position (blocks: frame * 7 + block in the sector) of the block the read
 * pointer names. Read from the pointer each time: any jump, ours or not, is
 * seen at once. */
u32 c850_read_pos(void)
{
    u32 s = (u32)C850_RING_READ_INDEX;
    u32 off = C850_PCM_READ_PTR - (C850_PCM_RING_BASE + s * C850_PCM_SECTOR_BYTES), b = 0;

    while (off >= C850_PCM_BLOCK_BYTES && b < C850_BLOCKS_PER_FRAME - 1u) {
        off -= C850_PCM_BLOCK_BYTES;
        b++;
    }
    return c850_ring_sector_to_frame((int)s) * C850_BLOCKS_PER_FRAME + b;
}

/* Move the read pointer to block `pos` when that audio is in the PCM ring:
 * ahead up to two sectors before the write index, behind up to LO_BEHIND_MAX
 * sectors, and the sector table confirms the frame. Clears the loop segments
 * as a stock wrap does. 1 = moved, 0 = not in the ring (nothing changed).
 * Stays on 336-byte boundaries from the ring base (the feeder's rule). */
int c850_ring_jump(u32 pos)
{
    u32 f = pos / C850_BLOCKS_PER_FRAME, sub = pos - f * C850_BLOCKS_PER_FRAME;
    u32 cur = (u32)C850_RING_READ_INDEX, fcur = c850_ring_sector_to_frame((int)cur);
    u32 s;

    if (f >= fcur) {
        u32 ahead = f - fcur, have = lo_mod((s32)C850_RING_WRITE_INDEX - (s32)cur);
        if (ahead + 2u > have)
            return 0;
        s = lo_mod((s32)(cur + ahead));
    } else {
        if (fcur - f > LO_BEHIND_MAX)
            return 0;
        s = lo_mod((s32)cur - (s32)(fcur - f));
    }
    if (c850_ring_sector_to_frame((int)s) != f)
        return 0;
    C850_PCM_READ_PTR = C850_PCM_RING_BASE + s * C850_PCM_SECTOR_BYTES + sub * C850_PCM_BLOCK_BYTES;
    C850_RING_READ_INDEX = (u16)s;
    LO_CLEAR_SEGMENTS();             /* no segment remap past the loop (as a stock wrap does) */
    LO_SEG_SOURCE = 0xFFFFFFFFu;
    return 1;
}
