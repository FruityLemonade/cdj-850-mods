/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * c350_info.c -- the INFO rotary on CDJ-350 MAIN 1.14: pool 0x0C0C9048 (stock
 * info_page_scroll 0x0C0D664A, read at 0x0C0C8F8A). waveform's views come
 * after the last page, info_order's sub-page between the stock ones; a mod
 * that is not built leaves its part stock.
 */
#include "c350_info.h"

int waveform_info_scroll(u32 dir) __attribute__((weak, noinline));
int waveform_info_scroll(u32 dir)
{
    (void)dir;
    return 0;
}

void info_order_scroll(u32 dir, u32 steps) __attribute__((weak, noinline));
void info_order_scroll(u32 dir, u32 steps)
{
    c350_info_page_scroll(dir, steps);
}

void c350_info_scroll(u32 dir, u32 steps)
{
    if (!waveform_info_scroll(dir & 0xFFu))
        info_order_scroll(dir, steps);
}
