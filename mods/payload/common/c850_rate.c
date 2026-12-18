/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * c850_rate.c -- pcm_rate_copy, shared by the mods that act on the decoder's
 * block on its way to the ring.
 *
 * usb_decode_fill (0x0C0BF6BA) calls pcm_rate_copy(src, dst, channels,
 * samples, &frames_out) (0x0C0F95E6) through the pool word 0x0C0BFA4C (read
 * at 0x0C0BF894; nothing else reads it). One pool word can point at one
 * routine, so every mod that wants it redirects the word to c850_rate_copy
 * (the second redirect finds it 'present') and names 'c850_rate' in
 * PAYLOAD_COMMON. The chain:
 *
 *   hires_pcm_rate_copy  (mods/hires)          halves a 96/88.2 kHz block in
 *                                              place, then c850_rate_copy_tail
 *   pcm_zero_copy_rate   (mods/pcm_zero_copy)  at 44.1 kHz leaves the block
 *                                              where it is, else stock
 *
 * The weak definitions below stand in for a mod that is not built.
 *
 * Context: mp3ActTask (the decoder); no RTOS calls, small frames.
 */
#include "c850.h"

u32 c850_rate_copy_tail(const s16 *src, void *dst, u32 channels, u32 samples, u32 *frames_out);

u32 pcm_zero_copy_rate(const s16 *src, void *dst, u32 channels, u32 samples, u32 *frames_out)
    __attribute__((weak, noinline));
u32 pcm_zero_copy_rate(const s16 *src, void *dst, u32 channels, u32 samples, u32 *frames_out)
{
    return c850_pcm_rate_copy(src, dst, channels, samples, frames_out);
}

u32 hires_pcm_rate_copy(s16 *src, void *dst, u32 channels, u32 samples, u32 *frames_out)
    __attribute__((weak, noinline));
u32 hires_pcm_rate_copy(s16 *src, void *dst, u32 channels, u32 samples, u32 *frames_out)
{
    return c850_rate_copy_tail(src, dst, channels, samples, frames_out);
}

/* What follows the rate mods: the copy (or its absence) into dst. */
u32 c850_rate_copy_tail(const s16 *src, void *dst, u32 channels, u32 samples, u32 *frames_out)
{
    return pcm_zero_copy_rate(src, dst, channels, samples, frames_out);
}

/* Pool 0x0C0BFA4C (usb_decode_fill). */
u32 c850_rate_copy(s16 *src, void *dst, u32 channels, u32 samples, u32 *frames_out)
{
    return hires_pcm_rate_copy(src, dst, channels, samples, frames_out);
}
