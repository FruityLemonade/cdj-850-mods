/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * c850_shi_send.c -- DjControlTask's runtime SHI send to the audio DSP, shared
 * by the mods that put bits in word 0 (docs/cdj850-modding.md section 6).
 *
 * The task calls dsp_build_runtime_shi_command (0x0C005D54) through pool
 * 0x0C014EDC about every 9.3 ms in deck playback. One pool word can point at
 * one routine, so every mod that wants the send redirects the word to
 * c850_shi_send (the second redirect finds it 'present') and names
 * 'c850_shi_send' in PAYLOAD_COMMON. In this order:
 *
 *   backspin_shi_send  (mods/backspin)  during a spin the whole command is its
 *                                       own (speed, mute): the others wait
 *   dsp_echo_pre_send  (mods/dsp_echo)  the echo's values in the depth byte, only
 *                                       while no jog effect has word 0
 *   jog_fx_shi_send    (mods/jog_fx)    TRANS gate, ROLL's Master Tempo, and the
 *                                       stock builder
 *
 * The task also sends one command out of turn, through dsp_send_runtime_shi_now
 * (0x0C005F24: the same builder, then the transfer): before it acts on a play
 * command (pool 0x0C0149F4) and on event bit 2 (pool 0x0C01543C). Those two go
 * to c850_shi_send_now, or a stock word would cut the mods' off for a moment:
 * enough to end the DSP echo and its buffer.
 *
 * The weak versions below stand in for a mod that is not built. The builder
 * gets the caller's r4..r7 unchanged.
 */
#include "c850.h"

void dsp_echo_pre_send(void) __attribute__((weak, noinline));
void dsp_echo_pre_send(void)
{
}

u32 jog_fx_shi_send(u32 a, u32 b, u32 c, u32 d) __attribute__((weak, noinline));
u32 jog_fx_shi_send(u32 a, u32 b, u32 c, u32 d)
{
    return C850_FN(C850_DSP_BUILD_RUNTIME_SHI, u32, (u32, u32, u32, u32))(a, b, c, d);
}

int backspin_shi_send(u32 a, u32 b, u32 c, u32 d, u32 *r) __attribute__((weak, noinline));
int backspin_shi_send(u32 a, u32 b, u32 c, u32 d, u32 *r)
{
    (void)a;
    (void)b;
    (void)c;
    (void)d;
    (void)r;
    return 0;
}

/* Pool 0x0C014EDC. */
u32 c850_shi_send(u32 a, u32 b, u32 c, u32 d)
{
    u32 r = 0;

    if (backspin_shi_send(a, b, c, d, &r))
        return r;
    dsp_echo_pre_send();
    return jog_fx_shi_send(a, b, c, d);
}

/* Pools 0x0C0149F4 and 0x0C01543C: dsp_send_runtime_shi_now with the mods' word. */
void c850_shi_send_now(u32 a, u32 b, u32 c, u32 d)
{
    c850_shi_send(a, b, c, d);
    C850_FN(C850_DSP_SHI_TRANSFER, void, (u32, u32, u32, s32))(C850_DSP_SHI_TX, C850_DSP_SHI_RX, 6u, (s16)a);
}
