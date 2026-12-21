/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * c850_slip.c -- the shadow playhead's clock and the feeder's block alignment,
 * shared by the mods that leave the track and come back in time (loop_roll's
 * slip mode, backspin). Name 'c850_slip' in PAYLOAD_COMMON.
 *
 * Context: playertask (c850_effective_pitch is the player's pitch provider).
 */
#include "c850_slip.h"

#define SLIP_CLOCK_DEN       400000u                /* exact 525/10000000 = 21/400000 blocks/ms */
#define SLIP_DT_MAX          1000u                  /* cap dt (ms) to keep dt * 21 * 20000 < 2^32 */

/* Advance a tick-integrated shadow playhead at the tempo-fader speed.
 * 44100 Hz / 84 samples = 525 blocks/s; 525 * factor / 1e7 = 21 * factor / 400000. */
void c850_slip_clock(u32 *pos, u32 *rem, u32 *last_tick)
{
    u32 now = C850_TICK_MS;
    u32 dt = now - *last_tick;
    s32 p = c850_effective_pitch();
    u32 factor, add;

    *last_tick = now;
    if (dt == 0u)
        return;
    if (dt > SLIP_DT_MAX)
        dt = SLIP_DT_MAX;
    if (p < -10000)
        p = -10000;
    else if (p > 10000)
        p = 10000;
    factor = (u32)(10000 + p);
    add = dt * 21u * factor;
    *rem += add;
    *pos += *rem / SLIP_CLOCK_DEN;
    *rem %= SLIP_CLOCK_DEN;
}

/* 1 when the read pointer is on a 336-byte block boundary of its sector: the
 * feeder's forward rule, and the only state c850_ring_jump may start from. */
int c850_ptr_aligned(void)
{
    u32 s = (u32)C850_RING_READ_INDEX;
    u32 base = C850_PCM_RING_BASE + s * C850_PCM_SECTOR_BYTES;
    u32 ptr = C850_PCM_READ_PTR;
    u32 off;

    if (ptr < base)
        return 0;
    off = ptr - base;
    if (off >= C850_PCM_SECTOR_BYTES)
        return 0;
    while (off >= C850_PCM_BLOCK_BYTES)
        off -= C850_PCM_BLOCK_BYTES;
    return off == 0u;
}
