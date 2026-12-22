/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * dsp_echo (prototype), MAIN side: the echo's delay follows the track's tempo.
 *
 * The DSP routine (../dsp_dspecho.s) takes the delay from the depth byte of SHI
 * word 0 while no jog effect is selected. Before each runtime send
 * (c850_shi_send, DjControlTask) this puts one half of the delay there, low
 * half first, so a new delay is complete after two sends (about 19 ms):
 *
 *   bit 7     echo on
 *   bit 6     0: bits 5..0 are the low 6 bits, 1: the high 6 bits
 *   delay   = the 12 bits x 4 frames (at 44.1 kHz)
 *
 * Both halves of a pair come from one calculation. The delay is half a beat at
 * the tempo heard: the base BPM (0x0C9D23EC, tenths) times the pitch
 * (0x0CE6CA50, 1/100 %). The DSP holds 16380 frames (371 ms), so below 80.8 BPM
 * it is a quarter beat (and so on). Without a BPM it is 130.0, as for ROLL.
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

#define DE_ON           0x80u
#define DE_HIGH         0x40u
#define DE_UNITS_MAX    4095u           /* 12 bits; x 4 frames = 16380 */
#define DE_BPM0         1300u           /* tenths, without a BPM */
#define DE_MBPM_MIN     20000u          /* 20 BPM: WIDE goes down to -100 % */
/* half a beat in units of 4 frames = 60 s / 2 x 44100 / 4 / BPM, here per 1/1000 BPM */
#define DE_HALF_BEAT    330750000u
#define DE_OTHER_FX     (C850_W0_EFFECT_MASK | C850_W0_VARIANT)

volatile u8 dsp_echo_on;                /* 1: the echo sounds (as of the last send) */
u8 dsp_echo_armed;                      /* without jog_fx: a touch plays the echo */
u16 dsp_echo_units;                     /* the delay being sent, 4 frames each */
u32 dsp_echo_sends;                     /* sends that carried the echo */

static u8 de_high;                      /* the next send carries the high half */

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

static void dsp_echo_key_filter(const u16 *k, const u16 *p, u16 *own)
{
    if (C850_JOG_MODE_VINYL != 1u && c850_ui_shift(k, p, own, C850_K0_REV))
        jog_fx_echo_key();
}
C850_UI_KEY_FILTER(dsp_echo_key_filter);

/* For the backspin, which drives the echo itself while it lasts (weak there). The
 * pair starts again with the low half after it. */
int dsp_echo_built(void)
{
    de_high = 0;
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

/* c850_shi_send's first hook, before every runtime send in deck playback. The
 * depth byte without effect bits is only ever the echo's, so off means zero: a
 * read-modify-write of the word that the playertask had begun cannot leave a
 * stale half behind for long. */
void dsp_echo_pre_send(void)
{
    u32 sr, w, on, b = 0;

    on = jog_fx_echo_sounds() != 0;
    dsp_echo_on = (u8)on;
    sr = c850_irq_save();
    w = C850_DSP_WORD0_FLAGS;

    if (w & DE_OTHER_FX) {              /* a jog effect has the word: its depth byte */
        de_high = 0;
    } else {
        if (!on) {
            de_high = 0;
        } else {
            if (!de_high)
                dsp_echo_units = (u16)dsp_echo_delay_units(C850_BPM_BASE_TENTHS, C850_PITCH);
            b = de_high ? DE_ON | DE_HIGH | (dsp_echo_units >> 6) : DE_ON | (dsp_echo_units & 63u);
            de_high = !de_high;
            dsp_echo_sends++;
        }
        if ((w & C850_W0_DEPTH_MASK) != b)
            C850_DSP_WORD0_FLAGS = (u16)((w & ~C850_W0_DEPTH_MASK) | b);
    }
    c850_irq_restore(sr);
}
