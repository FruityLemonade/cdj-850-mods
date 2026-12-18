/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * c850_ring_req.c -- the audio task's cue prefill request, shared by the mods
 * that change it.
 *
 * After a USB MEMORY CALL (and every restart that goes through the same CALL
 * path: hot_cues' CALLs, beat_jump's far jumps) the audio task asks the reader
 * for 400 sectors (5.33 s) from ring slot 120:
 * FUN_0C008C8A(4, .., 400, 120, ..) through the pool word 0x0C0F54D8 (read
 * only at 0x0C0F534C, 0x0C0F533A..0x0C0F534E). It takes PLAY only once about
 * 150 of them are in. The word is inside the boot-critical closure, so it is
 * redirected through the service-mode gate (players/cdj850.GATED_BOOT_POOLS).
 * One pool word can point at one routine, so every mod that wants it
 * redirects the word to c850_ring_request and names 'c850_ring_req' in
 * PAYLOAD_COMMON. The chain:
 *
 *   hot_cues_ring_request  (mods/hot_cues)     restores a cached cue, or
 *                                              shortens a hot-cue CALL's
 *                                              prefill, then the tail
 *   fast_prefill_count     (mods/fast_prefill) the count for the tail's
 *                                              request: 400 from slot 120
 *                                              becomes 180
 *
 * The weak definitions below stand in for a mod that is not built.
 *
 * Context: AudioTask; no RTOS calls, small frames.
 */
#include "c850.h"

#define C850_RING_REQUEST C850_FN(0x0C008C8A, void, (int kind, int p2, u32 max, u32 pos, u32 count, \
                                                    u32 start, int p7))

void c850_ring_request_tail(int kind, int p2, u32 max, u32 pos, u32 count, u32 start, int p7);

u32 fast_prefill_count(int kind, u32 count, u32 start) __attribute__((weak, noinline));
u32 fast_prefill_count(int kind, u32 count, u32 start)
{
    (void)kind;
    (void)start;
    return count;
}

void hot_cues_ring_request(int kind, int p2, u32 max, u32 pos, u32 count, u32 start, int p7)
    __attribute__((weak, noinline));
void hot_cues_ring_request(int kind, int p2, u32 max, u32 pos, u32 count, u32 start, int p7)
{
    c850_ring_request_tail(kind, p2, max, pos, count, start, p7);
}

/* What follows the cache restore: the stock request, with the prefill count. */
void c850_ring_request_tail(int kind, int p2, u32 max, u32 pos, u32 count, u32 start, int p7)
{
    C850_RING_REQUEST(kind, p2, max, pos, fast_prefill_count(kind, count, start), start, p7);
}

/* Pool 0x0C0F54D8 (the audio task's cue prefill). */
void c850_ring_request(int kind, int p2, u32 max, u32 pos, u32 count, u32 start, int p7)
{
    hot_cues_ring_request(kind, p2, max, pos, count, start, p7);
}
