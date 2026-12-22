/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * jog_fx (prototype): the CDJ-400's jog effects JET, WAH, BUBBLE, TRANS and
 * ROLL on the CDJ-850: the first three played by the stock DSP program, TRANS
 * as a mute gate, ROLL in MAIN (docs/cdj850-jog-fx-design.md).
 *
 * FX mode. BEAT SELECT + VINYL arms or disarms FX mode in RAM (JOG FX ON /
 * JOG FX OFF; c850_ui_shift_k1 takes VINYL, so the jog mode does not toggle).
 * Arming it disarms hot-cue mode and the other way round (c850_ui). In FX mode
 * the BEAT keys pressed with BEAT SELECT up are the effect keys and never
 * reach the stock loop handlers or loop_roll:
 *   BEAT 1  JET (CDJ jog mode) / BUBBLE (VINYL jog mode)
 *   BEAT 2  WAH
 *   BEAT 4  TRANS (VINYL) / ROLL (CDJ; USB only, else ROLL: USB ONLY)
 *   BEAT 8  HOLD on / off
 * Pressing the selected effect's key again turns it off; another effect key
 * switches and resets the depth. HOLD stays across effect keys, and goes off
 * with FX mode and with the off conditions below. The name flashes on the dot matrix. In FX
 * mode the BEAT LEDs show the effect instead of the beat loop: the selected
 * effect's key lit, blinking while it sounds, BEAT 8 lit while HOLD is on, the
 * rest dark (jog_fx_leds, after display_stage_navigation_leds). Changing
 * the jog mode swaps the effect as the CDJ-400's shared keys do (JET <->
 * BUBBLE, ROLL <-> TRANS; WAH stays WAH and plays the new mode's way).
 *
 * The two jog modes play the effects as the CDJ-400 does (its manual:
 * "Digital Jog Break" in CDJ mode, "Scratch Jog Effect" in VINYL mode):
 *
 * CDJ mode, JET and WAH (effect_jog_update_3f4f8). While the deck plays
 * (state 3 or 4) a touch on the platter arms the depth; from then each panel
 * frame adds the signed jog_pos delta (x JF_GAIN_Q8 / 256) to an accumulator
 * clamped to +-255, and the jog does nothing else. Once the hand is off and
 * the jog stopped, HOLD off, the depth falls back to 0 at the CDJ-400's 1.1134
 * units a millisecond (JF_DECAY_Q8) and a new touch is needed to arm it. An
 * unarmed jog is stock's: turns bend the pitch, also while the depth falls. Word
 * 0 carries JET 0x0100 or WAH 0x0200 | sign (0x1000, turned backwards) |
 * |depth|, and nothing at depth 0 (not transparent, [bench]).
 *
 * VINYL mode, BUBBLE, WAH and TRANS (build_dsp_fx_word_vinyl_67a8c). The
 * platter is left to stock: touching it brakes and turning it scratches. The
 * effect sounds while the platter is held, or all the time with HOLD, at a
 * fixed depth (turns set none): BUBBLE 0x0900 | 0xE0 held, 0xC0 on HOLD; WAH
 * 0x0A00 (WAH plus the variant bit) | 0x95 held, 0x80 on HOLD; TRANS's gate.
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
 * for the depth: the stock code sees a still platter while a CDJ-mode effect
 * is armed (JET, WAH) or held (ROLL) and no jump when it stops. While masked
 * the jog period reads 0 (stopped) and the touch, forward and moving bits are
 * clear.
 *
 * Word 0 (0x0CE6C938): one read-modify-write after the stock call, IRQs
 * masked, keeping bits 15, 13 and 10 (HOLD, the masked bit, reverse; the
 * CDJ-400's andl #0xA400). Stock MAIN only rewrites bits 15 and 10.
 *
 * TRANS is a mute gate, not a DSP effect: word 0 = 0x0800, plus 0x4000 while
 * muted ([bench]: 0x4800 silences the DSP program). jog_fx_shi_send, on pool
 * 0x0C014EDC (DjControlTask's runtime SHI send, read only at 0x0C014E08), sets
 * the gate before each send, so it follows the send rate (the task waits 3 or
 * 10 ticks). As on the CDJ-400 (0x3101C88E) it runs only while the platter is
 * held or with HOLD, on a free clock: 48 ms open and 48 muted, 37 ms each
 * while the held jog turns at 200 % or more (HOLD forces 48), restarting after
 * each pair. It does not follow the BPM.
 *
 * Both tasks write word 0 through jf_w0_apply (IRQs masked): the jog bits of
 * the playertask and the gate bits of DjControlTask, never one without the
 * other.
 *
 * ROLL (CDJ jog mode, USB) is a short stock loop that the mod wraps itself,
 * played faster or slower by the DSP. While the deck plays (state 3, forward), touching the jog
 * makes the shared tick press BEAT 1 once, so stock starts its auto beat loop
 * (state 4) and c850_loop_out_isr runs once per 84-sample block.
 * jog_fx_out_hook, that ISR's first hook, takes the loop over: from the first
 * block it sees it loops jog_fx_roll_len blocks with c850_ring_jump and
 * counts a shadow position, the place the track would have reached. The
 * repeat is a quarter beat (78750 / base tenths blocks, 130.0 BPM without
 * one), shortened or lengthened by the depth (set by turning the jog while
 * touched) at the CDJ-400's own rate, 2^e (1 + f) forward and 2^-e (1 - f/2)
 * backwards for 3|d|/256 = e.f, down to 1/16 beat. The DSP plays that rate
 * as far as it can (word 0 0x0300 | depth, sign 0x1000, Master Tempo off for
 * the send): forward to 0x38 (1.66x, less at a raised pitch: its input is one
 * block per DSPDREQ), backwards to -0x80 (0.375x). Past the forward cap the
 * loop itself gets shorter. A new length or rate takes effect as it comes. Release: the ISR jumps to
 * the shadow position and the tick presses RELOOP/EXIT once, so the track goes
 * on where it would have been, as on the CDJ-400. A loop that ends some other
 * way (EXIT, CUE, a jump) ends the roll; no loop within JF_ROLL_START_WAIT
 * cycles gives up. The touch does not brake: the jog is masked as for the
 * other effects.
 *
 * ECHO (CDJ jog mode, with the dsp_echo mod in the build). BEAT SELECT + REV
 * selects it, or turns it off again, and arms FX mode if that was off, so BEAT 8
 * is HOLD; FX mode armed that way goes off with the echo. It sounds while the
 * platter is held or on HOLD. Turns while held set the depth and are hidden, as
 * ROLL's; the release clears it unless HOLD is on. dsp_echo reads
 * jog_fx_echo_sounds and jog_fx_echo_depth before each send and puts the echo's
 * values in word 0; this file writes no bits for it. VINYL jog mode turns it off.
 *
 * Off: FX mode disarmed (also by hot-cue mode), the source or the track
 * (length) changes; TRANS on CD when the jog mode goes to CDJ (ROLL is USB
 * only). Not playing or looping (state 3, or 4 on USB: on CD 4 is a pause)
 * suspends the effect: no bits, no masking, depth 0.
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
#define JF_TRANS            4u
#define JF_ROLL             5u
#define JF_ECHO             6u

/* ROLL: a stock loop the mod wraps, read faster or slower by the DSP (word 0 0x0300) */
#define JF_ROLL_BPM0        1300u       /* tenths when the deck has no BPM (the CDJ-400's 130.0) */
#define JF_ROLL_MIN_BLK     4u          /* shortest loop, blocks (7.6 ms) */
#define JF_ROLL_START_WAIT  60u         /* playertask cycles for the stock loop to start */
#define JF_ROLL_DSP_FWD     0x38        /* forward DSP depth cap: rate 1.66 */
#define JF_ROLL_DSP_BACK    0x80        /* backwards cap: rate 0.375 (slower fades out, [bench]) */
/* rate x speed the DSP input may need. Set when the emulator clocked the input
 * too slowly (0x48, 1.84x, underran there); the real input is faster, so a
 * higher cap may work, not measured yet */
#define JF_ROLL_FEED_Q12    ((256u + 3u * JF_ROLL_DSP_FWD) * 16u)
#define JF_ROLL_TOTAL_Q12   16384u      /* shortest repeat: 1/16 beat (the CDJ-400 deck's, 3.9x) */
#define JF_MT_BIT           0x00400000u /* word 1 (C850_DSP_TARGET_SPEED): Master Tempo */
enum { RL_IDLE, RL_START, RL_ROLL, RL_LAND, RL_LANDED, RL_EXIT };

#define JF_TRANS_FREE_MS    48u         /* the CDJ-400's free clock: 48 ms open, 48 ms muted */
#define JF_TRANS_FAST_MS    37u         /* ... while the jog turns at 200 % or more */
#define JF_BUILD_SHI        C850_FN(C850_DSP_BUILD_RUNTIME_SHI, u32, (u32, u32, u32, u32))
#define JF_PACK_SAVED_CUES  C850_FN(C850_DISPLAY_PACK_SAVED_CUES, u32, (u32, u32, u32, u32))
#define JF_LED_BLINK_MS     250u        /* on and off while the effect sounds */

#define JF_GAIN_Q8          32          /* depth units per jog count x 256: about one turn from 0 to full [todo: calibrate] */
#define JF_DECAY_Q8         285         /* JET/WAH units per ms x 256: the CDJ-400's 1.1134 (229 ms from full) */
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
u16 jog_fx_jog_bits;                    /* depth bits from the jog (playertask) */
u16 jog_fx_trans_bits;                  /* TRANS gate bits (DjControlTask) */
u32 jog_fx_sends;                       /* runtime SHI sends seen (pool 0x0C014EDC) */
u32 jog_fx_trans_edges;                 /* gate changes */
u16 jog_fx_offset;                      /* stock sees jog_pos - offset */
u32 jog_fx_calls;
u32 jog_fx_selects;
u8 jog_fx_touched;                      /* the raw jog touch of the last frame */
u8 jog_fx_vinyl_mode;                   /* the jog mode of the last frame (1 VINYL) */
u8 jog_fx_engaged;                      /* CDJ mode: a touch armed the depth (0x31ED6408/640A) */
u8 jog_fx_vinyl_on;                     /* VINYL mode: the scratch effect sounds (held or HOLD) */
u8 jog_fx_jog_fast;                     /* the jog turns at 200 % or more */
volatile u8 jog_fx_roll_phase;          /* RL_* */
volatile u32 jog_fx_roll_len;           /* loop length now, blocks */
volatile u32 jog_fx_roll_start;         /* first block of the roll loop */
volatile u32 jog_fx_roll_shadow;        /* un-looped next block */
volatile u32 jog_fx_roll_k;             /* blocks into the current pass */
volatile u32 jog_fx_rolls;              /* rolls started (first block counted) */
volatile u32 jog_fx_roll_wraps;
volatile u32 jog_fx_roll_lands;         /* landed on the shadow */
volatile u32 jog_fx_roll_misses;        /* shadow not in the ring: left the loop where it was */
volatile u32 jog_fx_roll_aborts;        /* the loop ended some other way, or never started */
volatile u32 jog_fx_roll_isr;           /* hook calls while rolling */
volatile u32 jog_fx_roll_last_from, jog_fx_roll_last_to;
volatile s16 jog_fx_roll_dsp;           /* DSP depth now (word 0 0x0300 | |x|, sign 0x1000) */
volatile u8 jog_fx_roll_rated;          /* this roll used a DSP rate: land on the clock's shadow */
volatile u32 jog_fx_roll_ms0;           /* tick at the first block */
volatile u32 jog_fx_roll_tshadow;       /* the clock's shadow at the landing */
volatile u32 jog_fx_roll_mt_clears;     /* sends with Master Tempo cleared */

static u8 jf_echo_armed;                /* FX mode was armed by the echo's combo: goes off with it */
static u8 jf_seeded;
static u8 jf_vinyl_at;                  /* jog mode when the effect was picked */
static u8 jf_source_at;
static u16 jf_prev;                     /* live jog_pos of the last frame */
static u32 jf_length_at;
static u32 jf_last_ms;
static u8 jf_trans_on;                  /* TRANS was running at the last send */
static u8 jf_trans_mute;
static u32 jf_trans_tick0;              /* tick at TRANS start (free clock) */
static u8 jf_roll_counting;
static u8 jf_roll_wait;
static u8 jf_inject;                    /* 1: BEAT 1 injected, 2: RELOOP injected */

static u32 jf_u16(const u8 *f, u32 o)
{
    return ((u32)f[o] << 8) | f[o + 1];
}

/* VINYL mode's scratch effects (build_dsp_fx_word_vinyl_67a8c): BUBBLE and
 * WAH at a fixed depth, higher while the platter is held than on HOLD. */
#define JF_BUBBLE_HELD      0xE0u
#define JF_BUBBLE_HOLD      0xC0u
#define JF_WAH_HELD         0x95u
#define JF_WAH_HOLD         0x80u
#define JF_JOG_FAST_PERIOD  278u        /* period at 200 % (556 = 100 %): TRANS's 37 ms phases */

/* The effect is one of VINYL mode's scratch effects (BUBBLE, VINYL WAH, TRANS). */
static int jf_scratch_fx(void)
{
    u32 e = jog_fx_effect;

    return e == JF_BUBBLE || e == JF_TRANS || (e == JF_WAH && jog_fx_vinyl_mode);
}

/* Word-0 bits of the current effect. CDJ mode (Digital Jog Break): JET or WAH
 * | sign | the jog depth. VINYL mode (Scratch Jog Effect): BUBBLE 0x0900 or
 * WAH 0x0A00 at a fixed depth while the platter is held or on HOLD; TRANS's
 * bits come from the send. */
u32 jog_fx_bits(void)
{
    s32 a = jog_fx_acc;
    u32 e = jog_fx_effect, depth;

    if (!jog_fx_running)
        return 0;
    if (e == JF_BUBBLE || (e == JF_WAH && jog_fx_vinyl_mode)) {
        if (!jog_fx_vinyl_on)
            return 0;
        if (e == JF_BUBBLE)
            return C850_W0_JET | C850_W0_VARIANT | (jog_fx_touched ? JF_BUBBLE_HELD : JF_BUBBLE_HOLD);
        return C850_W0_WAH | C850_W0_VARIANT | (jog_fx_touched ? JF_WAH_HELD : JF_WAH_HOLD);
    }
    if (e != JF_JET && e != JF_WAH)
        return 0;
    depth = (u32)(a < 0 ? -a : a) >> 8;
    if (depth == 0)
        return 0;
    return (e == JF_JET ? C850_W0_JET : C850_W0_WAH) | (a < 0 ? C850_W0_SIGN : 0u) |
           (depth > 255u ? 255u : depth);
}

static s32 jf_add(s32 delta)
{
    s32 a = jog_fx_acc + delta * JF_GAIN_Q8;

    return a > JF_MAX_Q8 ? JF_MAX_Q8 : a < -JF_MAX_Q8 ? -JF_MAX_Q8 : a;
}

/* One panel frame: update the effect from the jog and edit the frame the
 * stock code will read. `vinyl`: 1 in VINYL jog mode. Returns the word-0 bits. */
u32 jog_fx_frame(u8 *f, u32 now_ms, u32 vinyl)
{
    u32 live = jf_u16(f, C850_RX1_JOG_POS), shown, el, period = jf_u16(f, C850_RX1_JOG_PERIOD);
    u32 btn = f[C850_RX1_BTN_HI];
    s32 delta;
    int touched, moving, mask = 0;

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
    moving = delta != 0 || (btn & C850_RX1_BTN_MOVE) != 0;

    jog_fx_touched = (u8)touched;
    jog_fx_vinyl_mode = (u8)(vinyl != 0);
    jog_fx_jog_fast = (u8)(moving && period != 0u && period <= JF_JOG_FAST_PERIOD);
    if (!jog_fx_running) {
        jog_fx_acc = 0;
        jog_fx_engaged = 0;
        jog_fx_vinyl_on = 0;
    } else if (jf_scratch_fx()) {
        /* VINYL mode: the platter scratches as stock; the effect sounds while
         * it is held, or all the time with HOLD; turns set no depth */
        jog_fx_acc = 0;
        jog_fx_engaged = 0;
        jog_fx_vinyl_on = (u8)(touched || jog_fx_hold);
    } else if (jog_fx_effect == JF_ROLL || jog_fx_effect == JF_ECHO) {
        /* only turns while touched count (and are hidden); release clears,
         * and untouched turns bend as stock. HOLD keeps the echo's depth */
        mask = touched;
        jog_fx_engaged = 0;
        if (touched)
            jog_fx_acc = jf_add(delta);
        else if (jog_fx_effect == JF_ROLL || !jog_fx_hold)
            jog_fx_acc = 0;
    } else {
        /* CDJ mode JET, WAH (effect_jog_update_3f4f8): a touch arms the
         * depth, turns move it, and once the hand is off and the jog stopped
         * it falls back to 0 unless HOLD. Only an armed jog is hidden from
         * stock: before the touch and after the release turns bend as stock
         * (and the depth goes on falling while they do). */
        jog_fx_vinyl_on = 0;
        if (touched)
            jog_fx_engaged = 1;
        if (jog_fx_engaged) {
            mask = 1;
            jog_fx_acc = jf_add(delta);
        }
        if (!touched && !moving && !jog_fx_hold)
            jog_fx_engaged = 0;
        if (!jog_fx_engaged && !jog_fx_hold) {
            s32 d = (s32)el * JF_DECAY_Q8, a = jog_fx_acc;

            jog_fx_acc = a > d ? a - d : a < -d ? a + d : 0;
        }
    }
    if (mask) {
        jog_fx_offset = (u16)(jog_fx_offset + delta);
        f[C850_RX1_JOG_PERIOD] = 0;
        f[C850_RX1_JOG_PERIOD + 1] = 0;
        f[C850_RX1_BTN_HI] = (u8)(btn & ~(C850_RX1_BTN_TOUCH | C850_RX1_BTN_FWD | C850_RX1_BTN_MOVE));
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

/* FX mode goes off with the echo if the echo's combo had armed it. */
static void jf_echo_disarm(void)
{
    if (jf_echo_armed) {
        c850_ui_set_jog_fx_armed(0);
        jog_fx_hold = 0;
    }
    jf_echo_armed = 0;
}

/* dsp_echo asks before each send (weak there): the echo sounds while the platter is held or on HOLD. */
int jog_fx_echo_sounds(void)
{
    return jog_fx_running && jog_fx_effect == JF_ECHO && (jog_fx_touched || jog_fx_hold);
}

/* The echo's depth, -255..255: dsp_echo makes the delay and the feedback of it (weak there). */
s32 jog_fx_echo_depth(void)
{
    return jog_fx_acc / 256;
}

/* BEAT SELECT + REV in CDJ jog mode, from dsp_echo's key filter (weak there). */
void jog_fx_echo_key(void)
{
    if (jog_fx_effect == JF_ECHO) {
        jog_fx_effect = JF_NONE;
        jf_echo_disarm();
        c850_ui_flash("ECHO OFF");
        return;
    }
    if (!c850_ui_jog_fx_armed()) {
        c850_ui_set_jog_fx_armed(1);
        jog_fx_hold = 0;
        jf_echo_armed = 1;
    }
    jf_select(JF_ECHO);
    c850_ui_flash("ECHO ON");
}

static void jf_off_conditions(void)
{
    if (jog_fx_effect == JF_NONE)
        return;
    if (!c850_ui_jog_fx_armed() || C850_SOURCE_INDEX != jf_source_at ||
        C850_TRACK_LENGTH != jf_length_at) {
        jog_fx_effect = JF_NONE;
        jog_fx_acc = 0;
        jog_fx_hold = 0;                /* a new start: HOLD does not carry over */
        jf_echo_disarm();
        return;
    }
    if (C850_JOG_MODE_VINYL != jf_vinyl_at) {
        /* the CDJ-400's keys are shared: JET/BUBBLE and ROLL/TRANS follow the
         * jog mode, WAH stays WAH (and plays the other mode's way) */
        u32 v = C850_JOG_MODE_VINYL == 1u, e = jog_fx_effect;
        const char *name = 0;

        if (e == JF_JET && v)
            e = JF_BUBBLE, name = "BUBBLE";
        else if (e == JF_BUBBLE && !v)
            e = JF_JET, name = "JET";
        else if (e == JF_ROLL && v)
            e = JF_TRANS, name = "TRANS";
        else if (e == JF_TRANS && !v)
            e = C850_IS_USB_MODE == 1u ? JF_ROLL : JF_NONE, name = e ? "ROLL" : "ROLL: USB ONLY";
        else if (e == JF_ECHO && v) {
            e = JF_NONE, name = "ECHO OFF";
            jf_echo_disarm();
        }
        jog_fx_effect = (u8)e;
        jog_fx_acc = 0;
        jog_fx_engaged = 0;
        jf_vinyl_at = (u8)C850_JOG_MODE_VINYL;
        if (name)
            c850_ui_flash(name);
    }
}

/* The one writer of the mod's word-0 bits, from both tasks: IRQs masked, so
 * no task switch splits the read-modify-write; keeps bits 15, 13 and 10. */
static void jf_w0_apply(u32 trans)
{
    u32 sr = c850_irq_save(), want = (u32)jog_fx_jog_bits | trans;

    if (want || jog_fx_w0) {
        C850_DSP_WORD0_FLAGS = (u16)((C850_DSP_WORD0_FLAGS & JF_W0_KEEP) | want);
        jog_fx_w0 = (u16)want;
    }
    c850_irq_restore(sr);
}

/* ---- ROLL: a short loop from the touch, landing on the shadow at release ----
 *
 * Design doc, ROLL. In CDJ jog mode with ROLL
 * selected, touching the platter while a USB track plays (state 3) starts
 * it: the state tick injects one BEAT 1 press, so the stock handler starts an
 * auto beat loop (state 4). That loop only makes irq7_dspdreq_isr call the
 * loop-out test once per block; jog_fx_out_hook (first in c850_loop_out_isr)
 * owns the wrap from its first call: it loops from the block it first sees
 * over jog_fx_roll_len blocks and returns 0 so no stock or quant_loops wrap
 * happens, while counting the un-looped shadow position. Word 0 then carries
 * 0x0300 | the DSP depth, which reads the loop faster (pitch up) or slower
 * (pitch down) as on the CDJ-400; the DSP's rate is capped
 * (JF_ROLL_DSP_FWD), so the loop itself gets shorter for the rest of the
 * forward range. Releasing the touch lands on the shadow (c850_ring_jump, in
 * the ISR, at a block boundary): the counted one, or, once a DSP rate made
 * the blocks go by faster or slower than the track, the clock's (the 1 ms
 * tick times the word-1 speed). The tick leaves the stock loop with one
 * RELOOP/EXIT press, as loop_roll does. */

/* The DSP's ROLL read rate for word-0 depth x (-255..255), Q12 (4096 = 1x):
 * 3|x|/256 = e.f, forward 2^e (1 + f), backwards (sign bit) 2^-e (1 - f/2)
 * (P:$15B..$178; the fed/output ratio of the CDJ-850 program [bench]). */
u32 jog_fx_roll_rate(s32 x)
{
    u32 b = 3u * (u32)(x < 0 ? -x : x), e = b >> 8, f = b & 255u;

    if (e > 3u)
        e = 3u;
    return x >= 0 ? ((256u + f) * 16u) << e : (4096u - 8u * f) >> e;
}

/* The DSP depth for jog depth d at word-1 speed `speed12` (Q12): backwards
 * all of it down to -JF_ROLL_DSP_BACK; forward up to JF_ROLL_DSP_FWD while
 * rate x speed stays within what the input feeds (one block per DSPDREQ). */
s32 jog_fx_roll_dsp_depth(s32 d, u32 speed12)
{
    s32 x;

    if (d < 0)
        return d < -JF_ROLL_DSP_BACK ? -JF_ROLL_DSP_BACK : d;
    if (speed12 == 0u)
        speed12 = 4096u;
    x = d > JF_ROLL_DSP_FWD ? JF_ROLL_DSP_FWD : d;
    while (x > 0 && jog_fx_roll_rate(x) * speed12 > JF_ROLL_FEED_Q12 * 4096u)
        x--;
    return x;
}

/* Loop length in blocks: a quarter beat at the base BPM (130.0 without one)
 * heard 1/T(d) as long, T the CDJ-400's own rate for the jog depth d (at most
 * 4x, 1/16 beat; backwards what the DSP gives). The DSP plays x of it, rate
 * r(x), so the loop holds quarter x r(x) / T(d) blocks of input. */
u32 jog_fx_roll_blocks(u32 tenths, s32 d, s32 x)
{
    u32 q16, t, l;                      /* quarter beat in blocks x 16 */

    if (tenths == 0)
        tenths = JF_ROLL_BPM0;
    if (tenths < 200u)
        tenths = 200u;
    q16 = 1260000u / tenths;
    t = d >= 0 ? jog_fx_roll_rate(d) : jog_fx_roll_rate(x);
    if (t > JF_ROLL_TOTAL_Q12)
        t = JF_ROLL_TOTAL_Q12;
    l = q16 * jog_fx_roll_rate(x) / t;
    l = (l + 8u) >> 4;
    return l < JF_ROLL_MIN_BLK ? JF_ROLL_MIN_BLK : l;
}

static u32 jf_speed12(void)
{
    return (C850_DSP_TARGET_SPEED & 0x3FFFFFu) >> 7;
}

/* Where the track would be by the clock: blocks since the first block at
 * 525 a second (21 per 40 ms) times the playback speed. */
static u32 jf_roll_clock_shadow(void)
{
    u32 b = (C850_TICK_MS - jog_fx_roll_ms0) * 21u / 40u, sp = jf_speed12();

    if (sp == 0u)
        sp = 4096u;
    return jog_fx_roll_start + (b * sp + 2048u) / 4096u;
}

static int jf_looping(void)
{
    return C850_PLAYER_STATE == C850_STATE_LOOPING && C850_LOOP_ACTIVE == 1u;
}

/* c850_loop_out_isr's first hook: once per block while a stock loop plays
 * forward; the read pointer names the next block. -1 = not mine. */
int jog_fx_out_hook(int sector, u32 out, int z)
{
    u32 ph = jog_fx_roll_phase;

    (void)sector;
    (void)out;
    (void)z;
    if (ph == RL_START || ph == RL_ROLL || ph == RL_LAND) {
        jog_fx_roll_isr++;
        if (!jf_roll_counting) {
            if (ph == RL_LAND) {        /* released before the first block: just leave */
                jog_fx_roll_phase = RL_LANDED;
                return 0;
            }
            jog_fx_roll_start = jog_fx_roll_shadow = c850_read_pos();
            jog_fx_roll_ms0 = C850_TICK_MS;
            jog_fx_roll_k = 0;
            jf_roll_counting = 1;
            jog_fx_roll_phase = RL_ROLL;
            jog_fx_rolls++;
            return 0;
        }
        jog_fx_roll_shadow++;
        if (ph == RL_LAND) {
            u32 from = c850_read_pos(), to;

            /* with a DSP rate the blocks went by faster or slower than the
             * track would have: the clock says where it would be */
            jog_fx_roll_tshadow = jf_roll_clock_shadow();
            to = jog_fx_roll_rated ? jog_fx_roll_tshadow : jog_fx_roll_shadow;

            if (c850_ring_jump(to)) {
                jog_fx_roll_last_from = from;
                jog_fx_roll_last_to = to;
                jog_fx_roll_lands++;
            } else {
                jog_fx_roll_misses++;
            }
            jog_fx_roll_phase = RL_LANDED;
            return 0;
        }
        if (++jog_fx_roll_k >= jog_fx_roll_len) {
            if (c850_ring_jump(jog_fx_roll_start)) {
                jog_fx_roll_k = 0;
                jog_fx_roll_wraps++;
            }
        }
        return 0;
    }
    if (ph == RL_LANDED)
        return 0;                       /* no wrap until the tick has left the loop */
    return -1;
}

/* Playertask, after each frame: start and stop from the touch, the length from the depth. */
static void jf_roll_step(void)
{
    u32 ph = jog_fx_roll_phase;
    int want = jog_fx_running && jog_fx_effect == JF_ROLL && jog_fx_touched;

    s32 d = jog_fx_acc >> 8, x = jog_fx_roll_dsp_depth(d, jf_speed12());

    jog_fx_roll_len = jog_fx_roll_blocks(C850_BPM_BASE_TENTHS, d, x);
    jog_fx_roll_dsp = (s16)x;
    if (ph == RL_ROLL && x != 0)
        jog_fx_roll_rated = 1;
    if (ph == RL_IDLE) {
        if (want && C850_IS_USB_MODE == 1u && C850_PLAYER_STATE == C850_STATE_PLAYING &&
            C850_AUDIO_REVERSE == 0u) {
            jf_roll_counting = 0;
            jf_roll_wait = 0;
            jog_fx_roll_rated = 0;
            jog_fx_roll_phase = RL_START; /* the tick presses BEAT 1 */
        }
    } else if (ph == RL_START || ph == RL_ROLL) {
        if (ph == RL_START && !jf_roll_counting && ++jf_roll_wait > JF_ROLL_START_WAIT) {
            jog_fx_roll_aborts++;       /* no loop came: leave one that came late */
            jog_fx_roll_phase = jf_looping() ? RL_LANDED : RL_IDLE;
        } else if (ph == RL_ROLL && !jf_looping()) {
            jog_fx_roll_aborts++;       /* EXIT, CUE, a jump... ended it */
            jog_fx_roll_phase = RL_IDLE;
        } else if (!want) {
            jog_fx_roll_phase = RL_LAND;
        }
    }
}

/* Shared state tick (c850_ui_tick, pool 0x0C0EC838), before the key handlers. */
static void jog_fx_tick(void)
{
    if (jf_inject == 1) {               /* pressed last tick: release */
        jf_inject = 0;
        if (!(c850_ui_kt[1] & C850_K1_BEAT1))
            C850_K1 &= ~C850_K1_BEAT1;
    } else if (jf_inject == 2) {
        jf_inject = 0;
        if (!(c850_ui_kt[0] & C850_K0_RELOOP))
            C850_K0 &= ~C850_K0_RELOOP;
        jog_fx_roll_phase = RL_IDLE;
        return;
    }
    if (jog_fx_roll_phase == RL_START && !jf_roll_counting && jf_roll_wait == 0) {
        C850_K1 |= C850_K1_BEAT1;      /* one press: the stock auto beat loop */
        jf_inject = 1;
        jf_roll_wait = 1;
    } else if (jog_fx_roll_phase == RL_LANDED) {
        if (jf_looping()) {
            C850_K0 |= C850_K0_RELOOP; /* one RELOOP/EXIT press, released next tick */
            jf_inject = 2;
            jog_fx_roll_phase = RL_EXIT;
        } else {
            jog_fx_roll_phase = RL_IDLE;
        }
    }
}
C850_UI_TICK_HOOK(jog_fx_tick);

/* Pool 0x0C0ED24C (FUN_0C0D60BC), playertask loop. */
u32 jog_fx_unpack(void)
{
    const volatile u32 *src = (const volatile u32 *)C850_RX_RAW;
    u32 *dst = (u32 *)jog_fx_frame_buf;
    u32 sr, bits, r, st;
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
    jf_roll_step();
    if (jog_fx_running && jog_fx_effect == JF_ROLL && jog_fx_roll_phase == RL_ROLL) {
        s32 x = jog_fx_roll_dsp;        /* the DSP's share of the rate, from the first block */

        bits = C850_W0_ROLL | (x < 0 ? C850_W0_SIGN : 0u) | (u32)(x < 0 ? -x : x);
    }

    C850_U32(C850_POOL_RX_RAW) = (u32)jog_fx_frame_buf;
    r = JF_STOCK_UNPACK();
    C850_U32(C850_POOL_RX_RAW) = C850_RX_RAW;

    jog_fx_jog_bits = (u16)bits;
    jf_w0_apply(jog_fx_running && jog_fx_effect == JF_TRANS ? jog_fx_trans_bits : 0u);
    return r;
}

/* ---- TRANS: the mute gate, from DjControlTask's runtime SHI send ---- */

/* The TRANS bits for this send (0 when TRANS is not running). */
static u32 jf_trans_gate(void)
{
    u32 now = C850_TICK_MS, ph, el, m;

    if (!jog_fx_running || jog_fx_effect != JF_TRANS || !jog_fx_vinyl_on) {
        jf_trans_on = 0;
        return 0;
    }
    if (!jf_trans_on) {
        jf_trans_on = 1;
        jf_trans_tick0 = now;
    }
    /* the CDJ-400's free clock (0x3101C88E): phases of 48 ms, 37 ms while the
     * jog turns at 200 % or more (HOLD forces 48), restarting after each open
     * and muted pair */
    ph = jog_fx_jog_fast && !jog_fx_hold ? JF_TRANS_FAST_MS : JF_TRANS_FREE_MS;
    el = now - jf_trans_tick0;
    if (el >= 2u * ph) {
        jf_trans_tick0 = now;
        el = 0;
    }
    m = el >= ph;
    if ((u8)m != jf_trans_mute) {
        jf_trans_mute = (u8)m;
        jog_fx_trans_edges++;
    }
    return C850_W0_VARIANT | (m ? C850_W0_MUTE : 0u);
}

/* From c850_shi_send (pool 0x0C014EDC): DjControlTask's runtime SHI send in deck playback (the
 * other send, pool 0x0C0159BC, is USB audio's mode 2, which ignores the
 * flags). Sets the gate, then the stock builder with r4..r7 unchanged. */
u32 jog_fx_shi_send(u32 a, u32 b, u32 c, u32 d)
{
    u32 r, sr, w1 = 0, cleared = 0;
    int mt = 0;

    jog_fx_sends++;
    jog_fx_trans_bits = (u16)jf_trans_gate();
    jf_w0_apply(jog_fx_trans_bits);
    /* ROLL plays without Master Tempo, as the CDJ-400's packer sends it: the
     * builder copies word 1 when it starts, so clear bit 22 for this call and
     * put it back unless the playertask wrote the word meanwhile */
    if ((jog_fx_w0 & (C850_W0_EFFECT_MASK | C850_W0_VARIANT)) == C850_W0_ROLL) {
        sr = c850_irq_save();
        w1 = C850_DSP_TARGET_SPEED;
        if (w1 & JF_MT_BIT) {
            cleared = w1 & ~JF_MT_BIT;
            C850_DSP_TARGET_SPEED = cleared;
            mt = 1;
            jog_fx_roll_mt_clears++;
        }
        c850_irq_restore(sr);
    }
    r = JF_BUILD_SHI(a, b, c, d);
    if (mt) {
        sr = c850_irq_save();
        if (C850_DSP_TARGET_SPEED == cleared)
            C850_DSP_TARGET_SPEED = w1;
        c850_irq_restore(sr);
    }
    return r;
}

/* ---- LEDs: pool 0x0C063130, display_pack_saved_cues in display_stage_status ---- */

u8 jog_fx_leds_shown;                   /* the BEAT LED nibble of the last pass */
u32 jog_fx_led_passes;

/* The BEAT LED nibble for FX mode: BEAT 1 JET/BUBBLE, BEAT 2 WAH, BEAT 4
 * ROLL/TRANS, lit while selected and blinking while the effect sounds (word-0
 * bits on), BEAT 8 HOLD. ECHO: BEAT 1, 2 and 4 together. */
u32 jog_fx_led_bits(u32 now)
{
    u32 e = jog_fx_effect, m = 0;

    if (e == JF_JET || e == JF_BUBBLE)
        m = 1u;
    else if (e == JF_WAH)
        m = 2u;
    else if (e == JF_TRANS || e == JF_ROLL)
        m = 4u;
    else if (e == JF_ECHO)              /* no key of its own: the three effect keys */
        m = 7u;
    if (m && (jog_fx_w0 || jog_fx_echo_sounds()) && (now / JF_LED_BLINK_MS) & 1u)
        m = 0;
    if (jog_fx_hold)
        m |= 8u;
    return m;
}

/* DisplayTask calls display_pack_saved_cues right after
 * display_stage_navigation_leds staged the beat-loop LEDs (S[0x13] bits 0..3)
 * and before panel_tx_build_status_pages copies them, so in FX mode this
 * replaces the stagers' nibble for that pass. While ROLL's stock loop plays,
 * RELOOP (S[0x12] bit 0) stays dark: the loop is the effect's. The pool word is
 * in the boot-critical closure: a gated boot pool (players/cdj850.py). */
u32 jog_fx_leds(u32 a, u32 b, u32 c, u32 d)
{
    u32 r = JF_PACK_SAVED_CUES(a, b, c, d), m;

    if (c850_ui_jog_fx_armed()) {
        m = jog_fx_led_bits(C850_TICK_MS);
        C850_LEDS_PAGE2_B7 = (u8)((C850_LEDS_PAGE2_B7 & 0xF0u) | m);
        if (jog_fx_roll_phase != RL_IDLE)
            C850_LEDS_PAGE2_B6 &= (u8)~1u;
        jog_fx_leds_shown = (u8)m;
        jog_fx_led_passes++;
    }
    return r;
}

/* ---- keys: the shared filter chain c850_ui_keys (pool 0x0C0ED038) ---- */

static void jf_effect_key(u32 effect, const char *name)
{
    jf_echo_armed = 0;                  /* FX mode is in use for itself now */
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

        jf_echo_armed = 0;
        c850_ui_set_jog_fx_armed(on);
        if (!on) {
            jog_fx_effect = JF_NONE;
            jog_fx_acc = 0;
            jog_fx_hold = 0;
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
    else if (p1 & C850_K1_BEAT4) {
        if (vinyl)
            jf_effect_key(JF_TRANS, "TRANS");
        else if (C850_IS_USB_MODE == 1u || jog_fx_effect == JF_ROLL)
            jf_effect_key(JF_ROLL, "ROLL");
        else
            c850_ui_flash("ROLL: USB ONLY");
    }
    else if (p1 & C850_K1_BEAT8) {
        jog_fx_hold = !jog_fx_hold;
        c850_ui_flash(jog_fx_hold ? "HOLD ON" : "HOLD OFF");
    }
}
C850_UI_KEY_FILTER(jog_fx_key_filter);
