/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * fast_prefill.c -- the audio task's cue prefill after a USB CALL is
 * fast_prefill_sectors (180, 2.4 s) instead of 400 (5.33 s). Called by
 * c850_ring_request_tail (payload/common/c850_ring_req.c) for every request
 * through pool 0x0C0F54D8, after hot_cues' own cache restore or shortening.
 *
 * Context: AudioTask.
 */
#include "c850.h"

#define FP_STOCK  400u
#define FP_SLOT   120u
/* hot_cues measured it: 160 sectors became ready, 140 left the deck in
 * state 6 for good. Smaller settings are raised to this. */
#define FP_MIN    180u

volatile u32 fast_prefill_sectors = FP_MIN;  /* 0 or >= 400: stock */
volatile u32 fast_prefill_count_last;        /* count of the last 400-from-120 request */
volatile u32 fast_prefill_shortened;         /* requests shortened */
volatile u32 fast_prefill_tick;              /* 1 ms tick of the last shortened request */

u32 fast_prefill_count(int kind, u32 count, u32 start)
{
    u32 n = fast_prefill_sectors;

    if (kind != 4 || count != FP_STOCK || start != FP_SLOT)
        return count;
    if (n != 0u && n < FP_STOCK) {
        count = n < FP_MIN ? FP_MIN : n;
        fast_prefill_shortened++;
        fast_prefill_tick = C850_TICK_MS;
    }
    fast_prefill_count_last = count;
    return count;
}
