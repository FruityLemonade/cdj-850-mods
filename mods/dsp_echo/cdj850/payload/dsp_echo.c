/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * dsp_echo (prototype), MAIN side: the echo's delay follows the track's tempo.
 *
 * The DSP routine (../dsp_dspecho.s) takes its values from the depth byte of SHI
 * word 0 while no jog effect is selected. Before each runtime send
 * (c850_shi_send, DjControlTask) this puts one of three there, in turn, so new
 * values are complete after three sends (about 28 ms):
 *
 *   10llllll  the low 6 bits of the delay (12 bits x 4 frames at 44.1 kHz)
 *   11hhhhhh  the high 6 bits
 *   01ffffff  the feedback, 1/64 each
 *   00100000  tail: the repeats ring on, nothing new goes in
 *
 * All three come from one calculation. The delay is half a beat at the tempo
 * heard: the base BPM (0x0C9D23EC, tenths) times the pitch (0x0CE6CA50, 1/100 %).
 * The DSP holds 16380 frames (371 ms), so below 80.8 BPM it is a quarter beat (and
 * so on). Without a BPM it is 130.0, as for ROLL.
 *
 * The jog, turned while touched, shapes it (dsp_echo_shape; a full depth is about
 * one turn). Forward the repeats come faster, in steps that stay on the beat: a
 * half, a quarter, an eighth and a sixteenth of it, with more feedback so they last.
 * Backwards they stay at half a beat and ring longer, feedback 0.5 to 0.8.
 *
 * When the echo stops sounding the last repeats ring out: the tail, with the delay
 * and feedback of that moment, until they are 60 dB down. A new touch goes on from
 * there; another jog effect cuts it.
 *
 * BEAT SELECT + REV in CDJ jog mode arms the echo, or disarms it (off at boot); it
 * sounds only while the jog is touched. With jog_fx in the build it is one of that
 * mod's effects (jog_fx_echo_key, jog_fx_echo_sounds), with its HOLD; the weak
 * versions here do without HOLD. In VINYL jog mode the two keys are the backspin
 * mod's, or stock's, and the echo is off. The backspin uses the DSP routine without
 * all this (dsp_echo_built).
 *
 * Integer only (no FPU).
 */
#include "c850.h"
#include "c850_ui.h"

#define DE_LOW          0x80u
#define DE_HIGH         0xC0u
#define DE_FEED         0x40u
#define DE_TAIL         0x20u
#define DE_FB           32u             /* 1/64: 0.5 */
#define DE_FB_MAX       51u             /* 0.8 */
#define DE_UNITS_MAX    4095u           /* 12 bits; x 4 frames = 16380 */
#define DE_UNITS_MS     250u
#define DE_BPM0         1300u           /* tenths, without a BPM */
#define DE_MBPM_MIN     20000u          /* 20 BPM: WIDE goes down to -100 % */
/* half a beat in units of 4 frames = 60 s / 2 x 44100 / 4 / BPM, here per 1/1000 BPM */
#define DE_HALF_BEAT    330750000u
#define DE_OTHER_FX     (C850_W0_EFFECT_MASK | C850_W0_VARIANT)

volatile u8 dsp_echo_on;                /* 1: the echo sounds (as of the last send) */
u8 dsp_echo_armed;                      /* without jog_fx: a touch plays the echo */
u16 dsp_echo_units;                     /* the delay being sent, 4 frames each */
u32 dsp_echo_sends;                     /* sends that carried the echo */

u8 dsp_echo_feedback;                   /* the feedback being sent, 1/64 */
volatile u8 dsp_echo_tail;              /* 1: the echo sounded at the last send, 2: its last repeats ring out */
u32 dsp_echo_tail_len;                  /* ... for so many ms */

static u8 de_step;                      /* what the next send carries: 0 low, 1 high, 2 feedback */
static u8 de_shape;                     /* the jog's step in dsp_echo_units */
static u32 de_units_t0;                 /* when dsp_echo_units was last taken */
static u32 de_tail_t0;

void jog_fx_echo_key(void) __attribute__((weak, noinline));
void jog_fx_echo_key(void)
{
    dsp_echo_armed = !dsp_echo_armed;
    c850_ui_flash(dsp_echo_armed ? "ECHO ON" : "ECHO OFF");
}

/* C850_JOG_TOUCHED stays 0 in CDJ jog mode, so this reads the panel's own frame. */
int jog_fx_echo_sounds(void) __attribute__((weak, noinline));
int jog_fx_echo_sounds(void)
{
    u32 st = C850_PLAYER_STATE;

    if (C850_JOG_MODE_VINYL == 1u)
        dsp_echo_armed = 0;
    return dsp_echo_armed &&
           (st == C850_STATE_PLAYING || (st == C850_STATE_LOOPING && C850_IS_USB_MODE == 1u)) &&
           (C850_U8(C850_RX_RAW + C850_RX1_BTN_HI) & C850_RX1_BTN_TOUCH) != 0;
}

/* The jog depth, -255..255 (jog_fx keeps it; without that mod the jog does not shape the echo). */
s32 jog_fx_echo_depth(void) __attribute__((weak, noinline));
s32 jog_fx_echo_depth(void)
{
    return 0;
}

static void dsp_echo_key_filter(const u16 *k, const u16 *p, u16 *own)
{
    if (C850_JOG_MODE_VINYL != 1u && c850_ui_shift(k, p, own, C850_K0_REV))
        jog_fx_echo_key();
}
C850_UI_KEY_FILTER(dsp_echo_key_filter);

/* For the backspin, which drives the echo itself while it lasts (weak there). The
 * values start again with the low half after it, and no old tail comes back. */
int dsp_echo_built(void)
{
    de_step = 0;
    dsp_echo_tail = 0;
    return 1;
}

/* The delay in units of 4 frames for a base tempo (tenths of BPM) and pitch (1/100 %). */
u32 dsp_echo_delay_units(u32 tenths, s32 pitch)
{
    u32 mbpm, u;

    if (tenths == 0u)
        tenths = DE_BPM0;
    if (pitch < -10000)
        pitch = -10000;
    mbpm = tenths * (u32)(10000 + pitch) / 100u;
    if (mbpm < DE_MBPM_MIN)
        mbpm = DE_MBPM_MIN;
    u = (DE_HALF_BEAT + mbpm / 2u) / mbpm;
    while (u > DE_UNITS_MAX)
        u = (u + 1u) / 2u;
    return u;
}

/* The jog's part: how often the delay is halved (returned) and the feedback. */
u32 dsp_echo_shape(s32 depth, u32 *feedback)
{
    static const u8 fb[4] = { DE_FB, 38, 45, 48 };
    u32 n;

    if (depth < 0) {
        *feedback = DE_FB + (u32)-depth * (DE_FB_MAX - DE_FB) / 255u;
        return 0;
    }
    n = depth < 48 ? 0u : depth < 112 ? 1u : depth < 176 ? 2u : 3u;
    *feedback = fb[n];
    return n;
}

/* How long the repeats take to fall by 60 dB, ms. */
u32 dsp_echo_tail_ms(u32 units, u32 feedback)
{
    u32 level = 1u << 16, n = 0;

    while (level > 65u) {
        level = level * feedback / 64u;
        n++;
    }
    return n * units * 40u / 441u;
}

/* c850_shi_send's first hook, before every runtime send in deck playback. The
 * depth byte without effect bits is only ever the echo's, so off means zero: a
 * read-modify-write of the word that the playertask had begun cannot leave a
 * stale half behind for long. */
void dsp_echo_pre_send(void)
{
    u32 sr, w, on, n = 0, units = 0, fb = 0, b = 0;

    on = jog_fx_echo_sounds() != 0;
    dsp_echo_on = (u8)on;
    if (on) {
        n = dsp_echo_shape(jog_fx_echo_depth(), &fb);
        units = dsp_echo_delay_units(C850_BPM_BASE_TENTHS, C850_PITCH) >> n;
    }
    sr = c850_irq_save();
    w = C850_DSP_WORD0_FLAGS;

    if (w & DE_OTHER_FX) {              /* a jog effect has the word: its depth byte */
        de_step = 0;
        dsp_echo_tail = 0;
    } else {
        if (on || de_step) {            /* a released echo finishes its three values first */
            if (de_step == 0) {
                /* the DSP dips the echo for some 10 ms at every new delay: at once for
                 * the jog's steps, not more often than this for a moving tempo fader */
                if (on && (dsp_echo_tail != 1 || n != de_shape ||
                           C850_TICK_MS - de_units_t0 >= DE_UNITS_MS)) {
                    dsp_echo_units = (u16)units;
                    de_shape = (u8)n;
                    de_units_t0 = C850_TICK_MS;
                }
                dsp_echo_feedback = (u8)fb;
            }
            b = de_step == 0 ? DE_LOW | (dsp_echo_units & 63u) :
                de_step == 1 ? DE_HIGH | (dsp_echo_units >> 6) : DE_FEED | dsp_echo_feedback;
            de_step = de_step == 2 ? 0 : de_step + 1;
            dsp_echo_tail = 1;
            de_tail_t0 = C850_TICK_MS;
            dsp_echo_sends++;
        } else if (dsp_echo_tail) {
            if (dsp_echo_tail == 1) {
                dsp_echo_tail = 2;
                dsp_echo_tail_len = dsp_echo_tail_ms(dsp_echo_units, dsp_echo_feedback);
            }
            if (C850_TICK_MS - de_tail_t0 >= dsp_echo_tail_len)
                dsp_echo_tail = 0;
            else
                b = DE_TAIL;
        }
        if ((w & C850_W0_DEPTH_MASK) != b)
            C850_DSP_WORD0_FLAGS = (u16)((w & ~C850_W0_DEPTH_MASK) | b);
    }
    c850_irq_restore(sr);
}
