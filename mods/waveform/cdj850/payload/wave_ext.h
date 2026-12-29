/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef WAVE_EXT_H
#define WAVE_EXT_H

#include "c850.h"

/* rekordbox's detailed waveform (PWV3) of the loaded track, see wave_ext.c. */
#define WF_EXT_AUDIBLE  0x80u            /* a column rekordbox did not mark as digital silence */

int waveform_ext_ready(int track);       /* 1 = the waveform of this loaded USB track is in RAM */
u8 waveform_ext_frame(u32 frame);        /* WF_EXT_AUDIBLE | height 0..31 of a 1/75 s frame, 0 past the end */
extern u8 waveform_ext_bar[32];          /* height -> index into wf_bar, fitted to the track */
extern u8 waveform_ext_bar_grid[32];     /* the same for up to 6 dots, beside the beat bars */
extern volatile u32 waveform_ext_gen;    /* +1 whenever the data changes */

#endif
