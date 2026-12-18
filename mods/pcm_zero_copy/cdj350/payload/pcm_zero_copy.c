/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * pcm_zero_copy on CDJ-350 MAIN 1.14: skip the staging buffer memcpy at 44.1 kHz.
 */
#include "c350.h"

#define C350_PCM_RATE        C350_U32(0x0CD49120)
#define C350_PCM_RATE_COPY_44K 44100u
#define C350_STOCK_RATE_COPY C350_FN(0x0C0E4EFE, u32, (const s16 *, void *, u32, u32, u32 *))

static u32 zc_src;
static u32 zc_dst;
static u32 zc_bytes;

volatile u32 pcm_zero_copy_blocks;
volatile u32 pcm_zero_copy_writes;

u32 pcm_zero_copy_rate(const s16 *src, void *dst, u32 channels, u32 samples, u32 *frames_out)
{
    if (C350_PCM_RATE == C350_PCM_RATE_COPY_44K) {
        zc_src = (u32)src;
        zc_dst = (u32)dst;
        zc_bytes = samples * 2u;
        *frames_out = samples >> 1;
        pcm_zero_copy_blocks++;
        return 0u;
    }
    zc_bytes = 0u;
    return C350_STOCK_RATE_COPY(src, dst, channels, samples, frames_out);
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
