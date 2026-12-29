/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * c350_info.h -- the INFO rotary of the CDJ-350 track view, shared by the mods
 * that add pages to it (common/c350_info.c, 'c350_info' in PAYLOAD_COMMON).
 */
#ifndef C350_INFO_H
#define C350_INFO_H

#include "c350.h"

void c350_info_scroll(u32 dir, u32 steps);      /* pool 0x0C0C9048 */

/* Implemented by the mods; dir 1 = clockwise. */
int waveform_info_scroll(u32 dir);              /* 1 = the click is used up */
void info_order_scroll(u32 dir, u32 steps);     /* scrolls the page */

#endif /* C350_INFO_H */
