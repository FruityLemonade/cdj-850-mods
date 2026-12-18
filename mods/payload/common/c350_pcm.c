/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * c350_pcm.c -- pcm_ring_write on CDJ-350 MAIN 1.14 (pool 0x0C0B4CD8,
 * stock 0x0C0DCA1A), shared by pcm_zero_copy.
 */
#include "c350.h"

#define C350_STOCK_PCM_WRITE C350_FN(0x0C0DCA1A, void, (u32 src, u32 n_longwords))

u32 pcm_zero_copy_source(u32 src, u32 n_longwords) __attribute__((weak, noinline));
u32 pcm_zero_copy_source(u32 src, u32 n_longwords)
{
    (void)n_longwords;
    return src;
}

void c350_pcm_write(u32 src, u32 n_longwords)
{
    src = pcm_zero_copy_source(src, n_longwords);
    C350_STOCK_PCM_WRITE(src, n_longwords);
}
