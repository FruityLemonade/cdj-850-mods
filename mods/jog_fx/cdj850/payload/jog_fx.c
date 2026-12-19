/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * jog_fx (prototype): the CDJ-400's jog effects JET, WAH and BUBBLE on the
 * CDJ-850, played by the stock DSP program (docs/cdj850-jog-fx-design.md).
 *
 * FX mode. BEAT SELECT + VINYL arms or disarms FX mode in RAM (JOG FX ON /
 * JOG FX OFF; c850_ui_shift_k1 takes VINYL, so the jog mode does not toggle).
 * Arming it disarms hot-cue mode and the other way round (c850_ui). In FX mode
 * the BEAT keys pressed with BEAT SELECT up are the effect keys and never
 * reach the stock loop handlers or loop_roll:
 *   BEAT 1  JET (CDJ jog mode) / BUBBLE (VINYL jog mode)
 *   BEAT 2  WAH
 *   BEAT 4  ROLL (CDJ) / TRANS (VINYL): not built yet, says so
 *   BEAT 8  HOLD on / off
 * Pressing the selected effect's key again turns it off; another effect key
 * switches and resets the depth. The name flashes on the dot matrix.
 *
 * Depth. While an effect is selected and the deck plays (state 3 or 4), the
 * jog sets the depth and nothing else: each panel frame adds the signed
 * jog_pos delta (x JF_GAIN_Q8 / 256) to an accumulator clamped to +-255. In
 * VINYL jog mode only turns while the top is touched count; in CDJ jog mode
 * every turn does. When the hand leaves (VINYL: touch released; CDJ: the jog
 * stopped) and HOLD is off, JET and BUBBLE decay back to 0 at
 * JF_DECAY_Q8 / 256 units a millisecond and WAH clears, as on the CDJ-400.
 * Word 0 then carries effect | sign (0x1000, turned backwards) | |depth|, and
 * nothing at depth 0 (an effect at depth 0 is not transparent, [bench]).
 *
 * The jog itself. jog_fx_unpack replaces FUN_0C0D60BC on pool 0x0C0ED24C
 * (read only at 0x0C0ED1D6 in the playertask loop). That function copies the
 * raw panel frame 0x0CE6C960 and runs every stock jog reader on the copy.
 * The SCIF1 ISR rewrites the raw frame at any time, so this routine copies it
 * with IRQs masked into jog_fx_frame_buf, edits the copy, points the stock
 * function's only read of the raw frame (pool 0x0C0D62EC, read at 0x0C0D610E)
 * at it for the call and puts the pool word back. No checksum is checked
 * after the ISR (0x0C0FA1DE checks it before the copy). The jog position the
 * stock code sees is live - offset, where offset grows by every delta taken
 * for the depth: the stock code sees a still platter while an effect plays
 * and no jump when it stops. While masked the jog period reads 0 (stopped)
 * and the touch, forward and moving bits are clear.
 *
 * Word 0 (0x0CE6C938): one read-modify-write after the stock call, IRQs
 * masked, keeping bits 15, 13 and 10 (HOLD, the masked bit, reverse; the
 * CDJ-400's andl #0xA400). Stock MAIN only rewrites bits 15 and 10.
 *
 * Off: FX mode disarmed (also by hot-cue mode), the source or the track
 * (length) changes, BEAT 1's effect after the jog mode changed. Not playing
 * or looping (state 3, or 4 on USB: on CD 4 is a pause) suspends the effect:
 * no bits, no masking, depth 0.
 *
 * Integer only (no FPU).
 */
#include "c850.h"
#include "c850_ui.h"

#define JF_STOCK_UNPACK     C850_FN(0x0C0D60BCu, u32, (void))

#define JF_NONE             0u
#define JF_JET              1u
#define JF_WAH              2u
#define JF_BUBBLE           3u

#define JF_GAIN_Q8          128         /* depth units per jog count x 256 [todo: calibrate] */
#define JF_DECAY_Q8         256         /* JET/BUBBLE units per ms x 256: full to 0 in ~255 ms */
#define JF_MAX_Q8           (255 << 8)
#define JF_W0_KEEP          (C850_W0_HOLD | 0x2000u | C850_W0_REVERSE)
#define JF_BEATS            (C850_K1_BEAT1 | C850_K1_BEAT2 | C850_K1_BEAT4 | C850_K1_BEAT8)

u8 jog_fx_frame_buf[C850_RX_FRAME_SIZE] __attribute__((aligned(4)));

/* State, all in the playertask (filter, unpack); globals for the tests. */
u8 jog_fx_effect;                       /* JF_* */
u8 jog_fx_hold;
u8 jog_fx_running;                      /* effect selected and the deck plays */
s32 jog_fx_acc;                         /* Q8, +-JF_MAX_Q8 */
u16 jog_fx_w0;                          /* the bits last written to word 0 */
u16 jog_fx_offset;                      /* stock sees jog_pos - offset */
u32 jog_fx_calls;
u32 jog_fx_selects;

static u8 jf_seeded;
static u8 jf_vinyl_at;                  /* jog mode when BEAT 1's effect was picked */
static u8 jf_source_at;
static u16 jf_prev;                     /* live jog_pos of the last frame */
static u32 jf_length_at;
static u32 jf_last_ms;

static u32 jf_u16(const u8 *f, u32 o)
{
    return ((u32)f[o] << 8) | f[o + 1];
}

/* Word-0 bits of the current effect and accumulator. */
u32 jog_fx_bits(void)
{
    static const u16 kind[4] = { 0, C850_W0_JET, C850_W0_WAH, C850_W0_JET | C850_W0_VARIANT };
    s32 a = jog_fx_acc;
    u32 depth;

    if (!jog_fx_running || jog_fx_effect == JF_NONE || jog_fx_effect > JF_BUBBLE)
        return 0;
    depth = (u32)(a < 0 ? -a : a) >> 8;
    if (depth == 0)
        return 0;
    return kind[jog_fx_effect] | (a < 0 ? C850_W0_SIGN : 0u) | (depth > 255u ? 255u : depth);
}

/* One panel frame: update the depth from the jog and edit the frame the stock
 * code will read. `vinyl`: 1 in VINYL jog mode. Returns the word-0 bits. */
u32 jog_fx_frame(u8 *f, u32 now_ms, u32 vinyl)
{
    u32 live = jf_u16(f, C850_RX1_JOG_POS), shown, el;
    u32 btn = f[C850_RX1_BTN_HI];
    s32 delta;
    int touched, held;

    if (!jf_seeded) {
        jf_prev = (u16)live;
        jf_last_ms = now_ms;
        jf_seeded = 1;
    }
    delta = (s16)(u16)(live - jf_prev);
    jf_prev = (u16)live;
    el = now_ms - jf_last_ms;
    jf_last_ms = now_ms;
    if (el > 100u)
        el = 100u;
    touched = (btn & C850_RX1_BTN_TOUCH) != 0;

    if (jog_fx_running) {
        if (!vinyl || touched) {
            s32 a = jog_fx_acc + delta * JF_GAIN_Q8;
            jog_fx_acc = a > JF_MAX_Q8 ? JF_MAX_Q8 : a < -JF_MAX_Q8 ? -JF_MAX_Q8 : a;
        }
        held = vinyl ? touched : (delta != 0 || (btn & C850_RX1_BTN_MOVE));
        if (!held && !jog_fx_hold) {
            if (jog_fx_effect == JF_WAH) {
                jog_fx_acc = 0;
            } else {
                s32 d = (s32)el * JF_DECAY_Q8, a = jog_fx_acc;
                jog_fx_acc = a > d ? a - d : a < -d ? a + d : 0;
            }
        }
        jog_fx_offset = (u16)(jog_fx_offset + delta);
        f[C850_RX1_JOG_PERIOD] = 0;
        f[C850_RX1_JOG_PERIOD + 1] = 0;
        f[C850_RX1_BTN_HI] = (u8)(btn & ~(C850_RX1_BTN_TOUCH | C850_RX1_BTN_FWD | C850_RX1_BTN_MOVE));
    } else {
        jog_fx_acc = 0;
    }
    shown = live - jog_fx_offset;
    f[C850_RX1_JOG_POS] = (u8)(shown >> 8);
    f[C850_RX1_JOG_POS + 1] = (u8)shown;
    return jog_fx_bits();
}

static void jf_select(u32 effect)
{
    jog_fx_effect = (u8)effect;
    jog_fx_acc = 0;
    jf_vinyl_at = C850_JOG_MODE_VINYL;
    jf_source_at = C850_SOURCE_INDEX;
    jf_length_at = C850_TRACK_LENGTH;
    jog_fx_selects++;
}

static void jf_off_conditions(void)
{
    if (jog_fx_effect == JF_NONE)
        return;
    if (!c850_ui_jog_fx_armed() || C850_SOURCE_INDEX != jf_source_at ||
        C850_TRACK_LENGTH != jf_length_at ||
        (jog_fx_effect != JF_WAH && C850_JOG_MODE_VINYL != jf_vinyl_at)) {
        jog_fx_effect = JF_NONE;
        jog_fx_acc = 0;
    }
}

/* Pool 0x0C0ED24C (FUN_0C0D60BC), playertask loop. */
u32 jog_fx_unpack(void)
{
    const volatile u32 *src = (const volatile u32 *)C850_RX_RAW;
    u32 *dst = (u32 *)jog_fx_frame_buf;
    u32 sr, bits, w, r, st;
    int i;

    jog_fx_calls++;
    sr = c850_irq_save();
    for (i = 0; i < (int)(C850_RX_FRAME_SIZE / 4); i++)
        dst[i] = src[i];
    c850_irq_restore(sr);

    jf_off_conditions();
    st = C850_PLAYER_STATE;
    jog_fx_running = (jog_fx_effect != JF_NONE &&
                      (st == C850_STATE_PLAYING ||
                       (st == C850_STATE_LOOPING && C850_IS_USB_MODE == 1u))) ? 1u : 0u;
    bits = jog_fx_frame(jog_fx_frame_buf, C850_TICK_MS, C850_JOG_MODE_VINYL == 1u);

    C850_U32(C850_POOL_RX_RAW) = (u32)jog_fx_frame_buf;
    r = JF_STOCK_UNPACK();
    C850_U32(C850_POOL_RX_RAW) = C850_RX_RAW;

    if (bits || jog_fx_w0) {
        sr = c850_irq_save();
        w = C850_DSP_WORD0_FLAGS;
        C850_DSP_WORD0_FLAGS = (u16)((w & JF_W0_KEEP) | bits);
        c850_irq_restore(sr);
        jog_fx_w0 = (u16)bits;
    }
    return r;
}

/* ---- keys: the shared filter chain c850_ui_keys (pool 0x0C0ED038) ---- */

static void jf_effect_key(u32 effect, const char *name)
{
    if (jog_fx_effect == effect) {
        jog_fx_effect = JF_NONE;
        jog_fx_acc = 0;
        c850_ui_flash("FX OFF");
        return;
    }
    jf_select(effect);
    c850_ui_flash(name);
}

static void jog_fx_key_filter(const u16 *k, const u16 *p, u16 *own)
{
    u16 p1 = p[1];
    int vinyl = C850_JOG_MODE_VINYL == 1u;

    if (c850_ui_shift_k1(k, p, own, C850_K1_VINYL)) {
        int on = !c850_ui_jog_fx_armed();

        c850_ui_set_jog_fx_armed(on);
        if (!on) {
            jog_fx_effect = JF_NONE;
            jog_fx_acc = 0;
        }
        c850_ui_flash(on ? "JOG FX ON" : "JOG FX OFF");
        return;
    }
    if (!c850_ui_jog_fx_armed() || (k[0] & C850_K0_BEAT_SELECT))
        return;          /* BEAT SELECT + BEAT n stays beat_jump's */
    own[1] |= k[1] & JF_BEATS;         /* held effect keys stay hidden */
    if (p1 & C850_K1_BEAT1)
        jf_effect_key(vinyl ? JF_BUBBLE : JF_JET, vinyl ? "BUBBLE" : "JET");
    else if (p1 & C850_K1_BEAT2)
        jf_effect_key(JF_WAH, "WAH");
    else if (p1 & C850_K1_BEAT4)
        c850_ui_flash(vinyl ? "TRANS NOT YET" : "ROLL NOT YET");
    else if (p1 & C850_K1_BEAT8) {
        jog_fx_hold = !jog_fx_hold;
        c850_ui_flash(jog_fx_hold ? "HOLD ON" : "HOLD OFF");
    }
}
C850_UI_KEY_FILTER(jog_fx_key_filter);
