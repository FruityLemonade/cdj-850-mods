/* SPDX-License-Identifier: GPL-2.0-or-later */
#define FLAC_STOCK_READ   0x0c10e330
#define FLAC_STOCK_SEEK   0x0c10e434
#define FLAC_STOCK_TELL   0x0c10e468
#define FLAC_STOCK_SIZE   0x0c10e7c8
#define FLAC_STOCK_CLOSE  0x0c10e246
#define FLAC_AUDIO_SOURCE 0x0c1c18e0
#define FLAC_AUDIO_HANDLE 0x0c1c18dc
#define FLAC_STOCK_HEADER 0x0c000cc4
#define FLAC_STOCK_PCM    0x0c0be3e4
#define FLAC_STOCK_OPEN   0x0c057ce4
/* 88.2 and 96 kHz need the hires mod (mods/hires): it lifts the rate gate and
 * halves the rate. The reference is weak, so without hires in the build this is
 * 0 and the open refuses such a file, as it does any unsupported FLAC. */
extern int hires_track_check_rate(const void *track) __attribute__((weak));
#define FLAC_HIGH_RATES (hires_track_check_rate != 0)
/* Read ahead for a 96/88.2 kHz WAV or AIFF: while the hires filter is on. */
extern unsigned hires_active(void) __attribute__((weak));
#define FLAC_WAV_READ_AHEAD (hires_active != 0 && hires_active())
