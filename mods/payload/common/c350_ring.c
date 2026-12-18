/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * c350_ring.c -- read position and block-precise seek inside the CDJ-350 PCM
 * ring, shared by mods that move the read pointer (beat_jump). Name
 * 'c350_ring' in PAYLOAD_COMMON.
 *
 * Context: task or interrupt: no RTOS calls, small frames.
 */
#include "c350.h"

#define C350_RING_CLEAR_SOURCE C350_FN(0x0C01684E, void, (void))

static u32 c350_ring_mod(s32 v)
{
    while (v < 0)
        v += (s32)C350_PCM_RING_SLOTS;
    while (v >= (s32)C350_PCM_RING_SLOTS)
        v -= (s32)C350_PCM_RING_SLOTS;
    return (u32)v;
}

/* Position (blocks: frame * 7 + block in the sector) of the block the read
 * pointer names. */
u32 c350_read_pos(void)
{
    u32 s = (u32)C350_RING_READ_INDEX;
    u32 off = C350_PCM_READ_PTR - (C350_PCM_RING_BASE + s * C350_PCM_SECTOR_BYTES), b = 0;

    while (off >= C350_PCM_BLOCK_BYTES && b < C350_BLOCKS_PER_FRAME - 1u) {
        off -= C350_PCM_BLOCK_BYTES;
        b++;
    }
    return c350_ring_sector_to_frame((int)s) * C350_BLOCKS_PER_FRAME + b;
}

/* Move the read pointer to block `pos` when that audio is in the PCM ring:
 * ahead up to two sectors before the write index, behind no further than the
 * oldest sector the ring keeps, same track, and the sector table confirms the
 * frame. 1 = moved, 0 = not in the ring (nothing changed). */
int c350_ring_jump(u32 pos)
{
    u32 f = pos / C350_BLOCKS_PER_FRAME, sub = pos - f * C350_BLOCKS_PER_FRAME;
    u32 cur = (u32)C350_RING_READ_INDEX, fcur = c350_ring_sector_to_frame((int)cur);
    u32 s;

    if (f >= fcur) {
        u32 ahead = f - fcur, have = c350_ring_mod((s32)C350_RING_WRITE_INDEX - (s32)cur);
        if (ahead + 2u > have)
            return 0;
        s = c350_ring_mod((s32)(cur + ahead));
    } else {
        u32 back = fcur - f, kept = c350_ring_mod((s32)cur - (s32)C350_RING_OLDEST);
        if (back > kept)
            return 0;
        s = c350_ring_mod((s32)cur - (s32)back);
    }
    if (c350_ring_sector_to_frame((int)s) != f || c350_sector_track((int)s) != c350_sector_track((int)cur))
        return 0;
    C350_PCM_READ_PTR = C350_PCM_RING_BASE + s * C350_PCM_SECTOR_BYTES + sub * C350_PCM_BLOCK_BYTES;
    C350_RING_READ_INDEX = (u16)s;
    C350_RING_CLEAR_SOURCE();
    return 1;
}
