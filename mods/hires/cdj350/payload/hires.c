/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * hires: 96 kHz and 88.2 kHz WAV and AIFF on the CDJ-350 MAIN 1.14.
 * Same halfband FIR decimator as CDJ-850 (see mods/hires/cdj850/payload/hires.c).
 */
#include "c350.h"

#define C350_PCM_RATE         C350_U32(0x0CD49120)
#define C350_PCM_RATIO_IN     C350_U16(0x0CD4911C)
#define C350_PCM_RATIO_OUT    C350_U16(0x0CD4911E)
#define c350_pcm_rate_init    C350_FN(0x0C0E4ED8, void, (u32))

#define C350_TRACK_CODEC(t)       C350_U32((u32)(t) + 60)
#define C350_TRACK_RATE_INDEX(t)  (((u32)C350_U16((u32)(t) + 826) >> 5) & 0xFu)
#define C350_CODEC_WAV            5u
#define C350_CODEC_AIFF           6u
#define C350_RATE_INDEX_96000     0u
#define C350_RATE_INDEX_88200     1u

extern int hires_track_check_rate_stock(const void *track);
extern u32 c350_rate_copy_tail(const s16 *src, void *dst, u32 channels, u32 samples, u32 *frames_out);

#define HB_NMAX   27
#define HB_HT     (2 * HB_NMAX - 1)
#define HB_HC     HB_NMAX
#define HB_CHUNK  512
#define HB_TCAP   (HB_HT + 2 * (HB_CHUNK / 2))
#define HB_CCAP   (HB_HC + 2 * (HB_CHUNK / 2))

static const s16 hb_coef_96[16] = {
    10391, -3361, 1898, -1236, 849, -593, 413, -283,
    189, -122, 75, -44, 23, -11, 4, -1,
};

static const s16 hb_coef_88[27] = {
    10417, -3439, 2022, -1402, 1048, -815, 649, -524, 426,
    -347, 282, -229, 185, -148, 118, -92, 72, -55,
    41, -30, 22, -15, 10, -7, 4, -2, 1,
};

static u32 hb_ncoef;
static u8 hb_phase;
static u32 hb_pt, hb_pc;
static s16 hb_tl[HB_TCAP], hb_tr[HB_TCAP];
static s16 hb_cl[HB_CCAP], hb_cr[HB_CCAP];
static s16 hb_cf[2 * HB_NMAX];

volatile struct {
    u32 inits, blocks, frames_in, frames_out;
} hires_diagnostics;

int hires_track_check_rate(const void *track)
{
    u32 codec = C350_TRACK_CODEC(track);
    u32 index = C350_TRACK_RATE_INDEX(track);

    if ((codec == C350_CODEC_WAV || codec == C350_CODEC_AIFF) &&
        (index == C350_RATE_INDEX_96000 || index == C350_RATE_INDEX_88200))
        return 1;
    return hires_track_check_rate_stock(track);
}

void hires_pcm_rate_init(u32 rate)
{
    const s16 *coef;
    u32 n;

    hb_ncoef = 0;
    if (rate == 88200) {
        c350_pcm_rate_init(44100);
        coef = hb_coef_88;
        n = 27;
    } else {
        c350_pcm_rate_init(rate);
        if (rate != 96000)
            return;
        C350_PCM_RATIO_IN = 160;
        C350_PCM_RATIO_OUT = 147;
        coef = hb_coef_96;
        n = 16;
    }
    for (u32 k = 0; k < n; ++k)
        hb_cf[n - 1 - k] = hb_cf[n + k] = coef[k];
    for (u32 i = 0; i < HB_HT; ++i)
        hb_tl[i] = hb_tr[i] = 0;
    for (u32 i = 0; i < HB_HC; ++i)
        hb_cl[i] = hb_cr[i] = 0;
    hb_pt = HB_HT;
    hb_pc = HB_HC;
    hb_phase = 0;
    hb_ncoef = n;
    hires_diagnostics.inits++;
}

static s16 clip16(s32 v)
{
    if ((u32)(v + 32768) > 65535u)
        return v < 0 ? -32768 : 32767;
    return (s16)v;
}

#ifdef __sh__
#define HB_M1  "mac.w @%2+,@%1+\n\t"
#define HB_M2  HB_M1 HB_M1
#define HB_M4  HB_M2 HB_M2
#define HB_M8  HB_M4 HB_M4
#define HB_M16 HB_M8 HB_M8
#define HB_M32 HB_M16 HB_M16
#define HB_RUN_32 HB_M32
#define HB_RUN_54 HB_M32 HB_M16 HB_M4 HB_M2
#define HB_DOT(acc, x, cf, RUN) \
    __asm__("lds %0,macl\n\t" RUN "sts macl,%0" \
            : "+r"(acc), "+r"(x), "+r"(cf) : : "mach", "macl", "memory")
#else
#define HB_RUN_32 32
#define HB_RUN_54 54
#define HB_DOT(acc, x, cf, RUN) \
    do { u32 sum_ = (u32)(acc); \
         for (u32 i_ = 0; i_ < (RUN); ++i_) sum_ += (u32)((s32)*(x)++ * *(cf)++); \
         (acc) = (s32)sum_; } while (0)
#endif

#define HB_PASS(N, RUN) \
static s16 *hb_pass_##N(s16 *out, u32 count, const s16 *xl, const s16 *xr, const s16 *cl, const s16 *cr) \
{ \
    while (count--) { \
        s32 a = ((s32)*cl++ << 14) + (1 << 14); \
        s32 b = ((s32)*cr++ << 14) + (1 << 14); \
        const s16 *c = hb_cf; \
        HB_DOT(a, xl, c, RUN); \
        c = hb_cf; \
        HB_DOT(b, xr, c, RUN); \
        xl += 1 - 2 * N; \
        xr += 1 - 2 * N; \
        out[0] = clip16(a >> 15); \
        out[1] = clip16(b >> 15); \
        out += 2; \
    } \
    return out; \
}
HB_PASS(16, HB_RUN_32)
HB_PASS(27, HB_RUN_54)

static u32 decimate(const s16 *src, u32 frames, s16 *out)
{
    const u32 n_coef = hb_ncoef;
    const s16 *start = out;

    while (frames) {
        u32 n = frames < HB_CHUNK ? frames : HB_CHUNK;
        u32 first, centre, left = n, outs;
        s16 *tl, *tr, *cl, *cr;

        if (hb_pt + HB_CHUNK / 2 > HB_TCAP || hb_pc + HB_CHUNK / 2 > HB_CCAP) {
            for (u32 i = 0; i < HB_HT; ++i) {
                hb_tl[i] = hb_tl[hb_pt - HB_HT + i];
                hb_tr[i] = hb_tr[hb_pt - HB_HT + i];
            }
            for (u32 i = 0; i < HB_HC; ++i) {
                hb_cl[i] = hb_cl[hb_pc - HB_HC + i];
                hb_cr[i] = hb_cr[hb_pc - HB_HC + i];
            }
            hb_pt = HB_HT;
            hb_pc = HB_HC;
        }
        first = hb_pt + 1 - 2 * n_coef;
        centre = hb_pc - hb_phase + 1 - n_coef;
        tl = hb_tl + hb_pt;
        tr = hb_tr + hb_pt;
        cl = hb_cl + hb_pc;
        cr = hb_cr + hb_pc;
        if (hb_phase) {
            *tl++ = src[0];
            *tr++ = src[1];
            src += 2;
            left--;
        }
        for (; left >= 2; left -= 2, src += 4) {
            *cl++ = src[0];
            *cr++ = src[1];
            *tl++ = src[2];
            *tr++ = src[3];
        }
        if (left) {
            *cl++ = src[0];
            *cr++ = src[1];
            src += 2;
        }
        outs = (u32)(tl - hb_tl) - hb_pt;
        out = n_coef == 16 ? hb_pass_16(out, outs, hb_tl + first, hb_tr + first, hb_cl + centre, hb_cr + centre)
                           : hb_pass_27(out, outs, hb_tl + first, hb_tr + first, hb_cl + centre, hb_cr + centre);
        hb_pt = (u32)(tl - hb_tl);
        hb_pc = (u32)(cl - hb_cl);
        hb_phase ^= n & 1;
        frames -= n;
    }
    return (u32)(out - start) / 2;
}

u32 hires_pcm_rate_copy(s16 *src, void *dst, u32 channels, u32 samples, u32 *frames_out)
{
    if (hb_ncoef && channels == 2) {
        u32 frames = samples / 2;
        u32 half = decimate(src, frames, src);
        hires_diagnostics.blocks++;
        hires_diagnostics.frames_in += frames;
        hires_diagnostics.frames_out += half;
        samples = half * 2;
    }
    return c350_rate_copy_tail(src, dst, channels, samples, frames_out);
}
