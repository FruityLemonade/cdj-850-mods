/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * hires: 96 kHz and 88.2 kHz WAV and AIFF on the CDJ-850 MAIN 1.13
 * (see ../patch.py).
 *
 * hires_track_check_rate  pool word 0x0C08D404 (track_playable_check):
 *     accepts WAV/AIFF at rate index 0 (96000) or 1 (88200), else the
 *     stock check.
 * hires_pcm_rate_init     pool word 0x0C0BF814 (usb_decode_fill):
 *     96000: stock init, then the 48 kHz block pair 160/147 and a fresh filter.
 *     88200: stock init as 44100 (pcm_rate_copy then copies samples as they
 *     are) and a fresh filter. Stock's own 88200 block pair (640 frames in) is
 *     never used.
 * hires_pcm_rate_copy     pool word 0x0C0BFA4C (usb_decode_fill): decimates
 *     the block by 2 in place with a halfband FIR, then hands the frames to
 *     the stock copy: at 48 kHz its cubic resampler makes 44.1 kHz as for a
 *     48 kHz file; at 44.1 kHz it copies them.
 *
 * Filters, Kaiser windowed, Q15, 2 * ncoef - 1 frames of delay, not compensated:
 *   96 kHz:   63 taps, beta 7.75. Ripple 0.002 dB to 20 kHz, 77 dB from
 *             28 kHz (24-28 kHz folds to 20-24 kHz at 48 kHz). 31 frames.
 *   88.2 kHz: 107 taps, beta 8. Ripple 0.0013 dB to 20 kHz, 76 dB from
 *             24.1 kHz (22.05-24.1 kHz folds to 20-22.05 kHz). 53 frames.
 * One multiply per coefficient per output sample and channel.
 */
#include "c850.h"

#define HB_HIST   106                      /* frames kept between blocks: longest filter - 1 */
#define HB_CHUNK  512                      /* input frames per pass */

static const s16 hb_coef_96[16] = {
    10391, -3361, 1898, -1236, 849, -593, 413, -283,
    189, -122, 75, -44, 23, -11, 4, -1,
};

static const s16 hb_coef_88[27] = {
    10417, -3439, 2022, -1402, 1048, -815, 649, -524, 426,
    -347, 282, -229, 185, -148, 118, -92, 72, -55,
    41, -30, 22, -15, 10, -7, 4, -2, 1,
};

static const s16 *hb_coef;                 /* 0: filter off (not a 96/88.2 kHz track) */
static u32 hb_ncoef;
static u8 hb_phase;                        /* 1: the next input frame yields an output */
static s16 hb_buf[(HB_HIST + HB_CHUNK) * 2];

volatile struct {
    u32 inits, blocks, frames_in, frames_out;
} hires_diagnostics;

int hires_track_check_rate(const void *track)
{
    u32 codec = C850_TRACK_CODEC(track);
    u32 index = C850_TRACK_RATE_INDEX(track);

    if ((codec == C850_CODEC_WAV || codec == C850_CODEC_AIFF) &&
        (index == C850_RATE_INDEX_96000 || index == C850_RATE_INDEX_88200))
        return 1;
    return c850_track_check_rate(track);    /* compiled as a tail jump */
}

void hires_pcm_rate_init(u32 rate)
{
    hb_coef = 0;
    if (rate == 88200) {
        c850_pcm_rate_init(44100);
        hb_coef = hb_coef_88;
        hb_ncoef = 27;
    } else {
        c850_pcm_rate_init(rate);
        if (rate != 96000)
            return;
        C850_PCM_RATIO_IN = 160;           /* pcm_rate_ratio(48000) */
        C850_PCM_RATIO_OUT = 147;
        hb_coef = hb_coef_96;
        hb_ncoef = 16;
    }
    for (u32 i = 0; i < HB_HIST * 2; ++i)
        hb_buf[i] = 0;
    hb_phase = 0;
    hires_diagnostics.inits++;
}

static s16 clip16(s32 v)
{
    return v > 32767 ? 32767 : v < -32768 ? -32768 : (s16)v;
}

/* Decimates `frames` stereo frames of `src` by 2 into `out` (may be src).
 * Returns the output frame count. */
static u32 decimate(const s16 *src, u32 frames, s16 *out)
{
    const s16 *coef = hb_coef;
    u32 ncoef = hb_ncoef;
    u32 centre = HB_HIST - (2 * ncoef - 1);   /* window ends at the newest frame */
    u32 produced = 0;

    while (frames) {
        u32 n = frames < HB_CHUNK ? frames : HB_CHUNK;
        s16 *in = hb_buf + HB_HIST * 2;

        for (u32 i = 0; i < n * 2; ++i)
            in[i] = src[i];
        for (u32 i = 0; i < n; ++i) {
            if (hb_phase) {
                const s16 *w = hb_buf + (i + centre) * 2;
                for (s32 c = 0; c < 2; ++c) {
                    s32 acc = (s32)w[c] << 14;
                    for (u32 k = 0; k < ncoef; ++k) {
                        s32 d = (s32)(2 * k + 1) * 2;
                        acc += coef[k] * ((s32)w[c - d] + w[c + d]);
                    }
                    out[produced * 2 + c] = clip16((acc + (1 << 14)) >> 15);
                }
                produced++;
            }
            hb_phase ^= 1;
        }
        for (u32 i = 0; i < HB_HIST * 2; ++i)
            hb_buf[i] = hb_buf[n * 2 + i];
        src += n * 2;
        frames -= n;
    }
    return produced;
}

u32 hires_pcm_rate_copy(s16 *src, void *dst, u32 channels, u32 samples, u32 *frames_out)
{
    if (hb_coef && channels == 2) {
        u32 frames = samples / 2;
        u32 half = decimate(src, frames, src);
        hires_diagnostics.blocks++;
        hires_diagnostics.frames_in += frames;
        hires_diagnostics.frames_out += half;
        samples = half * 2;
    }
    return c850_pcm_rate_copy(src, dst, channels, samples, frames_out);
}
