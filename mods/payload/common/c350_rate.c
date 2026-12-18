/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * c350_rate.c -- pcm_rate_copy on CDJ-350 MAIN 1.14, shared by hires and
 * pcm_zero_copy (pool 0x0C0B4284, stock 0x0C0E4EFE).
 */
#include "c350.h"

#define C350_STOCK_RATE_COPY C350_FN(0x0C0E4EFE, u32, (const s16 *, void *, u32, u32, u32 *))

u32 c350_rate_copy_tail(const s16 *src, void *dst, u32 channels, u32 samples, u32 *frames_out);

u32 pcm_zero_copy_rate(const s16 *src, void *dst, u32 channels, u32 samples, u32 *frames_out)
    __attribute__((weak, noinline));
u32 pcm_zero_copy_rate(const s16 *src, void *dst, u32 channels, u32 samples, u32 *frames_out)
{
    return C350_STOCK_RATE_COPY(src, dst, channels, samples, frames_out);
}

u32 hires_pcm_rate_copy(s16 *src, void *dst, u32 channels, u32 samples, u32 *frames_out)
    __attribute__((weak, noinline));
u32 hires_pcm_rate_copy(s16 *src, void *dst, u32 channels, u32 samples, u32 *frames_out)
{
    return c350_rate_copy_tail(src, dst, channels, samples, frames_out);
}

u32 c350_rate_copy_tail(const s16 *src, void *dst, u32 channels, u32 samples, u32 *frames_out)
{
    return pcm_zero_copy_rate(src, dst, channels, samples, frames_out);
}

u32 c350_rate_copy(s16 *src, void *dst, u32 channels, u32 samples, u32 *frames_out)
{
    return hires_pcm_rate_copy(src, dst, channels, samples, frames_out);
}
