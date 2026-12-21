/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef C850_SLIP_H
#define C850_SLIP_H

#include "c850.h"

/* payload/common/c850_slip.c */
void c850_slip_clock(u32 *pos, u32 *rem, u32 *last_tick);
int c850_ptr_aligned(void);

#endif /* C850_SLIP_H */
