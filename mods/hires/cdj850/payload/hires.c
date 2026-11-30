/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * hires: 96 kHz WAV and AIFF on the CDJ-850 MAIN 1.13 (see ../patch.py).
 *
 * hires_track_check_rate  pool word 0x0C08D404 (track_playable_check):
 *     accepts WAV/AIFF at rate index 0 (96000), else the stock check.
 *     88200 (index 1) stays refused: pcm_rate_ratio gives it a 640-frame
 *     input block, twice any rate stock plays, and its buffers are unverified.
 * hires_pcm_rate_init     pool word 0x0C0BF814 (usb_decode_fill): stock
 *     init, then for 96000 the 48 kHz block pair 160/147 and a fresh filter.
 * hires_pcm_rate_copy     pool word 0x0C0BFA4C (usb_decode_fill): for 96000,
 *     decimates the block by 2 in place with a 63-tap halfband FIR, then
 *     hands 48 kHz frames to the stock copy, whose cubic resampler makes
 *     44.1 kHz as it does for a 48 kHz file.
 *
 * Filter: Kaiser beta 7.75, Q15. Passband ripple 0.002 dB to 20 kHz,
 * stopband 77 dB from 28 kHz. 24-28 kHz folds to 20-24 kHz at 48 kHz, above
 * the audio band. 16 multiplies per output sample and channel. Delay 31
 * input frames (0.32 ms), not compensated.
 */
#include "c850.h"

#define HB_TAPS   63
#define HB_HIST   (HB_TAPS - 1)            /* frames kept between blocks */
#define HB_CHUNK  512                      /* input frames per pass */

static const s16 hb_coef[16] = {
    10391, -3361, 1898, -1236, 849, -593, 413, -283,
    189, -122, 75, -44, 23, -11, 4, -1,
};

static u8 hb_on;                           /* current track is 96 kHz */
static u8 hb_phase;                        /* 1: the next input frame yields an output */
static s16 hb_buf[(HB_HIST + HB_CHUNK) * 2];

volatile struct {
    u32 inits, blocks, frames_in, frames_out;
} hires_diagnostics;

int hires_track_check_rate(const void *track)
{
    u32 codec = C850_TRACK_CODEC(track);

    if ((codec == C850_CODEC_WAV || codec == C850_CODEC_AIFF) &&
        C850_TRACK_RATE_INDEX(track) == C850_RATE_INDEX_96000)
        return 1;
    return c850_track_check_rate(track);    /* compiled as a tail jump */
}

void hires_pcm_rate_init(u32 rate)
{
    c850_pcm_rate_init(rate);
    hb_on = rate == 96000;
    if (!hb_on)
        return;
    for (u32 i = 0; i < HB_HIST * 2; ++i)
        hb_buf[i] = 0;
    hb_phase = 0;
    C850_PCM_RATIO_IN = 160;               /* pcm_rate_ratio(48000) */
    C850_PCM_RATIO_OUT = 147;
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
    u32 produced = 0;

    while (frames) {
        u32 n = frames < HB_CHUNK ? frames : HB_CHUNK;
        s16 *in = hb_buf + HB_HIST * 2;

        for (u32 i = 0; i < n * 2; ++i)
            in[i] = src[i];
        for (u32 i = 0; i < n; ++i) {
            if (hb_phase) {
                /* window hb_buf[i .. i + 62], centre i + 31 */
                const s16 *w = hb_buf + i * 2;
                for (u32 c = 0; c < 2; ++c) {
                    s32 acc = (s32)w[31 * 2 + c] << 14;
                    for (u32 k = 0; k < 16; ++k) {
                        u32 d = 2 * k + 1;
                        acc += hb_coef[k] * ((s32)w[(31 - d) * 2 + c] + w[(31 + d) * 2 + c]);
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
    if (hb_on && channels == 2) {
        u32 frames = samples / 2;
        u32 half = decimate(src, frames, src);
        hires_diagnostics.blocks++;
        hires_diagnostics.frames_in += frames;
        hires_diagnostics.frames_out += half;
        samples = half * 2;
    }
    return c850_pcm_rate_copy(src, dst, channels, samples, frames_out);
}
