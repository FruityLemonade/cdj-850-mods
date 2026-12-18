/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * pcm_zero_copy: the 44.1 kHz USB decode path without the staging copy
 * (see ../patch.py).
 *
 * pcm_zero_copy_rate    via c850_rate_copy (pool 0x0C0BFA4C): at 44.1 kHz,
 *     what stock pcm_rate_copy leaves in frames_out, and no copy; the block
 *     is recorded. Else the stock copy.
 * pcm_zero_copy_source  via c850_pcm_write (pool 0x0C0C056C): a ring write
 *     from inside the recorded staging range reads the decoded block instead.
 *
 * Context: mp3ActTask (the decoder), both; no RTOS calls.
 */
#include "c850.h"

#define PCM_RATE        C850_U32(0x0CE6DBAC)   /* pcm_rate_init's rate, read by pcm_rate_copy */
#define PCM_RATE_COPY_44K 44100u

static u32 zc_src;     /* the decoded block pcm_rate_copy was given */
static u32 zc_dst;     /* the staging buffer it was told to fill */
static u32 zc_bytes;   /* 0: nothing recorded (the last block was really copied) */

volatile u32 pcm_zero_copy_blocks;     /* blocks passed through */
volatile u32 pcm_zero_copy_writes;     /* ring writes moved to the decoded block */

u32 pcm_zero_copy_rate(const s16 *src, void *dst, u32 channels, u32 samples, u32 *frames_out)
{
    if (PCM_RATE == PCM_RATE_COPY_44K) {
        /* stock: memcpy(dst, src, samples * 2); *frames_out = samples >> 1 */
        zc_src = (u32)src;
        zc_dst = (u32)dst;
        zc_bytes = samples * 2u;
        *frames_out = samples >> 1;
        pcm_zero_copy_blocks++;
        return 0u;
    }
    zc_bytes = 0u;
    return c850_pcm_rate_copy(src, dst, channels, samples, frames_out);
}

u32 pcm_zero_copy_source(u32 src, u32 n_longwords)
{
    u32 off = src - zc_dst;

    if (zc_bytes != 0u && off < zc_bytes && n_longwords * 4u <= zc_bytes - off) {
        pcm_zero_copy_writes++;
        return zc_src + off;
    }
    return src;
}
