/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef CDJ850_FLAC_DECODER_H
#define CDJ850_FLAC_DECODER_H

#include <stddef.h>
#include <stdint.h>

enum { FLAC_SECTOR_FRAMES = 588, FLAC_SECTOR_BYTES = 2352, FLAC_READ_AHEAD = 52 * 1024 };

typedef struct {
    void *context;
    size_t (*read_at)(void *context, uint32_t offset, void *dst, size_t bytes);
    uint32_t size;
    int high_rates; /* nonzero: also accept 88.2 and 96 kHz */
} FlacSource;

/* One decoder. Calls belong to the audio producer task. Accepts stereo
 * 16- or 24-bit native FLAC at 44.1 or 48 kHz, in blocks of up to 4608 frames,
 * and with source.high_rates also at 88.2 or 96 kHz, in blocks of up to 16384
 * frames; returns the frame count, 0 if not. 24-bit samples are cut to their top 16 bits, as the stock 24-bit WAV
 * reader (0x0C058FF2) does. */
uint32_t flac_open(FlacSource source);
/* The open stream's sample rate (44100, 48000, 88200 or 96000), 0 when none is open. */
uint32_t flac_sample_rate(void);
int flac_seek(uint32_t frame);
/* The next sector: 588 stereo frames as they sit in a 16-bit PCM WAV
 * (little-endian), zero-padded at the end of the track. */
int flac_read_sector(uint32_t *pcm);
void flac_close(void);
/* The FLAC_READ_AHEAD bytes at the end of the decoder's memory, 16-aligned. The
 * decoder leaves them alone while no stream or one above 48 kHz is open. */
void *flac_read_ahead_buffer(void);

#endif
