/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * track_list -- turns on the list titles of mods/browse/cdj850/payload/browse.c:
 * the BPM or key the list is sorted by, the match marks and the star. The code
 * is browse's, because one routine writes the whole title.
 */
int track_list_on(void);

int track_list_on(void)
{
    return 1;
}
