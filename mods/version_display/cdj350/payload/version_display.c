/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * version_display on CDJ-350 MAIN 1.14: UTILITY item 4 shows
 * "V<running> (1.14)" (12 chars, fits the 13-char FL row with no scroll).
 */
#include "c350.h"

#define C350_VER_ASCII ((const volatile u8 *)0x0CD48CF6)

static void put_str(volatile u8 *dst, const char *s)
{
    u32 i = 0;
    while (s[i] != '\0') {
        dst[i] = (u8)s[i];
        i++;
    }
    dst[i] = 0;
}

int c350_version_draw(volatile u8 *row1, volatile u8 *row2)
{
    char buf[14];
    u32 i;

    put_str(row1, "UTILITY");
    buf[0] = 'V';
    for (i = 0; i < 4; i++)
        buf[1 + i] = (char)C350_VER_ASCII[i];
    buf[5] = ' ';
    buf[6] = '(';
    buf[7] = '1';
    buf[8] = '.';
    buf[9] = '1';
    buf[10] = '4';
    buf[11] = ')';
    buf[12] = '\0';
    put_str(row2, buf);
    return 1;
}
