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
 * TRANS is a mute gate, not a DSP effect: word 0 = 0x0800, plus 0x4000 while
 * muted ([bench]: 0x4800 silences the DSP program). jog_fx_shi_send, on pool
 * 0x0C014EDC (DjControlTask's runtime SHI send, read only at 0x0C014E08), sets
 * the gate before each send, so it follows the send rate (the task waits 3 or
 * 10 ticks). The gate is locked to the track: each slice of JF_TRANS_DIV per
 * beat plays its first half and mutes its second, so the downbeat sounds.
 * The beat comes, in order of preference, from the rekordbox grid in RAM at
 * the read position (USB, the deck's tempo grid), the base BPM anchored at
 * the track time TRANS started, or the CDJ-400's free 48/48 ms clock. Track
 * time is the read position (c850_read_pos, 525 blocks a second), so pitch,
 * Master Tempo, reverse and jumps need nothing more. The jog is masked as for
 * the other effects but sets no depth.
 *
 * Both tasks write word 0 through jf_w0_apply (IRQs masked): the jog bits of
 * the playertask and the gate bits of DjControlTask, never one without the
 * other.
 *
 * ROLL (CDJ jog mode, USB) is a short stock loop that the mod wraps itself;
 * word 0 stays 0. While the deck plays (state 3, forward), touching the jog
 * makes the shared tick press BEAT 1 once, so stock starts its auto beat loop
 * (state 4) and c850_loop_out_isr runs once per 84-sample block.
 * jog_fx_out_hook, that ISR's first hook, takes the loop over: from the first
 * block it sees it loops jog_fx_roll_len blocks with c850_ring_jump and
 * counts a shadow position, the place the track would have reached. The length
 * is a quarter beat (78750 / base tenths blocks, 130.0 BPM without one), and
 * the depth, set by turning the jog while touched, scales it from 1/16 beat
 * (+255) to 1/2 beat (-255) as the next wrap comes. Release: the ISR jumps to
 * the shadow position and the tick presses RELOOP/EXIT once, so the track goes
 * on where it would have been, as on the CDJ-400. A loop that ends some other
 * way (EXIT, CUE, a jump) ends the roll; no loop within JF_ROLL_START_WAIT
 * cycles gives up. The touch does not brake: the jog is masked as for the
 * other effects.
 *
 * Off: FX mode disarmed (also by hot-cue mode), the source or the track
 * (length) changes, BEAT 1's effect or TRANS after the jog mode changed. Not playing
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
#define JF_TRANS            4u
#define JF_ROLL             5u

/* ROLL (MAIN only: word 0 stays 0, the loop itself gets shorter) */
#define JF_ROLL_BPM0        1300u       /* tenths when the deck has no BPM (the CDJ-400's 130.0) */
#define JF_ROLL_MIN_BLK     4u          /* shortest loop, blocks (7.6 ms) */
#define JF_ROLL_START_WAIT  60u         /* playertask cycles for the stock loop to start */
enum { RL_IDLE, RL_START, RL_ROLL, RL_LAND, RL_LANDED, RL_EXIT };

#define JF_TRANS_DIV        4u          /* slices per beat: 1/4 beat (117 ms at 128 BPM) */
#define JF_TRANS_FREE_MS    48u         /* the CDJ-400's free clock: 48 ms open, 48 ms muted */
#define JF_BPM_CLAMP_STOCK  1800u       /* base BPM clamp (180.0), as quant_loops */
#define JF_BPM_CLAMP_BPM999 9990u       /* with mods/bpm999 */
#define JF_GRID_WINDOW_OK   C850_U32(C850_GRID_CTX + 0x70)
#define JF_BUILD_SHI        C850_FN(C850_DSP_BUILD_RUNTIME_SHI, u32, (u32, u32, u32, u32))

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
u16 jog_fx_jog_bits;                    /* depth bits from the jog (playertask) */
u16 jog_fx_trans_bits;                  /* TRANS gate bits (DjControlTask) */
u8 jog_fx_trans_src;                    /* 1 grid, 2 base BPM, 3 free clock */
u32 jog_fx_sends;                       /* runtime SHI sends seen (pool 0x0C014EDC) */
u32 jog_fx_trans_edges;                 /* gate changes */
u16 jog_fx_offset;                      /* stock sees jog_pos - offset */
u32 jog_fx_calls;
u32 jog_fx_selects;
u8 jog_fx_touched;                      /* the raw jog touch of the last frame */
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

static u8 jf_seeded;
static u8 jf_vinyl_at;                  /* jog mode when the effect was picked */
static u8 jf_source_at;
static u16 jf_prev;                     /* live jog_pos of the last frame */
static u32 jf_length_at;
static u32 jf_last_ms;
static u8 jf_trans_on;                  /* TRANS was running at the last send */
static u8 jf_trans_mute;
static u32 jf_trans_t0;                 /* track ms at TRANS start (base BPM clock) */
static u32 jf_trans_tick0;              /* tick at TRANS start (free clock) */
static u8 jf_roll_counting;
static u8 jf_roll_wait;
static u8 jf_inject;                    /* 1: BEAT 1 injected, 2: RELOOP injected */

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

    jog_fx_touched = (u8)touched;
    if (jog_fx_running && jog_fx_effect == JF_TRANS) {
        jog_fx_acc = 0;                 /* no depth: the jog is only kept from scratching */
    } else if (jog_fx_running && jog_fx_effect == JF_ROLL) {
        if (touched) {                  /* ROLL: only turns while touched count; release clears */
            s32 a = jog_fx_acc + delta * JF_GAIN_Q8;
            jog_fx_acc = a > JF_MAX_Q8 ? JF_MAX_Q8 : a < -JF_MAX_Q8 ? -JF_MAX_Q8 : a;
        } else {
            jog_fx_acc = 0;
        }
    } else if (jog_fx_running) {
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
    } else {
        jog_fx_acc = 0;
    }
    if (jog_fx_running) {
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
 * MAIN-only version (design doc, ROLL): word 0 stays 0 and the jog sets the
 * loop length instead of the DSP read rate. In CDJ jog mode with ROLL
 * selected, touching the platter while a USB track plays (state 3) starts
 * it: the state tick injects one BEAT 1 press, so the stock handler starts an
 * auto beat loop (state 4). That loop only makes irq7_dspdreq_isr call the
 * loop-out test once per block; jog_fx_out_hook (first in c850_loop_out_isr)
 * owns the wrap from its first call: it loops from the block it first sees
 * over jog_fx_roll_len blocks (a quarter beat at the base BPM, 1/16 to 1/2
 * beat with the jog) and returns 0 so no stock or quant_loops wrap happens,
 * while counting the un-looped shadow position. Releasing the touch lands on
 * the shadow (c850_ring_jump, in the ISR, at a block boundary), and the tick
 * leaves the stock loop with one RELOOP/EXIT press, as loop_roll does. */

/* 2^(-k/16) in Q16, k = 0..32 */
static const u16 jf_exp2_q16[33] = {
    65535, 62757, 60097, 57549, 55109, 52773, 50535, 48393, 46341, 44376, 42495, 40693,
    38968, 37316, 35734, 34219, 32768, 31379, 30049, 28774, 27554, 26386, 25268, 24196,
    23170, 22188, 21247, 20347, 19484, 18658, 17867, 17109, 16384,
};

/* Loop length in blocks for `depth` (-255..255): a quarter beat at 0, down to
 * 1/16 beat at +255 (2^(-2 d/255)), up to 1/2 beat at -255 (2^(|d|/255)). */
u32 jog_fx_roll_blocks(u32 tenths, s32 depth)
{
    u32 q4, l;                          /* quarter beat in blocks x 16: 78750 x 16 / tenths */

    if (tenths == 0)
        tenths = JF_ROLL_BPM0;
    q4 = 1260000u / tenths;
    if (depth >= 0) {
        u32 k = ((u32)depth * 32u + 127u) / 255u;
        l = (q4 * jf_exp2_q16[k > 32u ? 32u : k]) >> 16;
    } else {
        u32 k = ((u32)-depth * 16u + 127u) / 255u;
        l = q4 * 65536u / jf_exp2_q16[k > 16u ? 16u : k];
        if (l > 2u * q4)
            l = 2u * q4;
    }
    l = (l + 8u) >> 4;
    return l < JF_ROLL_MIN_BLK ? JF_ROLL_MIN_BLK : l;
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
            jog_fx_roll_k = 0;
            jf_roll_counting = 1;
            jog_fx_roll_phase = RL_ROLL;
            jog_fx_rolls++;
            return 0;
        }
        jog_fx_roll_shadow++;
        if (ph == RL_LAND) {
            u32 from = c850_read_pos(), to = jog_fx_roll_shadow;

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

    jog_fx_roll_len = jog_fx_roll_blocks(C850_BPM_BASE_TENTHS, jog_fx_acc >> 8);
    if (ph == RL_IDLE) {
        if (want && C850_IS_USB_MODE == 1u && C850_PLAYER_STATE == C850_STATE_PLAYING &&
            C850_AUDIO_REVERSE == 0u) {
            jf_roll_counting = 0;
            jf_roll_wait = 0;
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

    C850_U32(C850_POOL_RX_RAW) = (u32)jog_fx_frame_buf;
    r = JF_STOCK_UNPACK();
    C850_U32(C850_POOL_RX_RAW) = C850_RX_RAW;

    jog_fx_jog_bits = (u16)bits;
    jf_w0_apply(jog_fx_running && jog_fx_effect == JF_TRANS ? jog_fx_trans_bits : 0u);
    return r;
}

/* ---- TRANS: the mute gate, from DjControlTask's runtime SHI send ---- */

static u32 jf_window_n(void)
{
    u32 total = C850_GRID_BEAT_COUNT, first = (u32)C850_GRID_WINDOW_INDEX * 500u, n;

    if (total <= first)
        return 0;
    n = total - first;
    return n > 1000u ? 1000u : n;
}

/* Did this grid give the deck's tempo (quant_loops_grid_ok's proof): the base
 * BPM word holds (BPMx100 + 5) / 10 of a beat near `i`, or its clamp. */
static int jf_grid_ok(int i, u32 n)
{
    u32 base = C850_BPM_BASE_TENTHS;
    int j;

    if (JF_GRID_WINDOW_OK == 0 || base == 0)
        return 0;
    for (j = i - 8; j <= i + 8; j++) {
        u32 t;
        if (j < 0 || (u32)j >= n)
            continue;
        t = (C850_GRID_BPM100(j) + 5u) / 10u;
        if (t == base || (t > base && (base == JF_BPM_CLAMP_STOCK || base == JF_BPM_CLAMP_BPM999)))
            return 1;
    }
    return 0;
}

/* The gate at track time t_ms from the beat grid in RAM: 1 muted, 0 open, -1
 * the grid cannot say (no USB grid, not the deck's tempo grid, before the first
 * beat, past the window). `div` slices a beat, each open first, then muted.
 * Read-only: never pages the window. */
int jog_fx_trans_grid(u32 t_ms, u32 div)
{
    u32 n = jf_window_n(), lo, hi, len, t0;

    if (C850_IS_USB_MODE != 1u || n < 2u || t_ms < C850_GRID_TIME_MS(0))
        return -1;
    if (t_ms >= C850_GRID_TIME_MS(n - 1u)) {
        if ((u32)C850_GRID_WINDOW_INDEX * 500u + n < C850_GRID_BEAT_COUNT)
            return -1;                  /* another window holds the beat */
        lo = n - 1u;
    } else {
        lo = 0;
        hi = n - 1u;                    /* t[lo] <= t_ms < t[hi] */
        while (hi - lo > 1u) {
            u32 mid = (lo + hi) >> 1;
            if (C850_GRID_TIME_MS(mid) <= t_ms)
                lo = mid;
            else
                hi = mid;
        }
    }
    if (!jf_grid_ok((int)lo, n))
        return -1;
    t0 = C850_GRID_TIME_MS(lo);
    if (lo + 1u < n)
        len = C850_GRID_TIME_MS(lo + 1u) - t0;
    else
        len = C850_GRID_BPM100(lo) ? 6000000u / C850_GRID_BPM100(lo) : 0u;
    if (len == 0)
        return -1;
    return (int)(((t_ms - t0) * 2u * div / len) & 1u);
}

/* The TRANS bits for this send (0 when TRANS is not running). */
static u32 jf_trans_gate(void)
{
    u32 now = C850_TICK_MS, usb = C850_IS_USB_MODE == 1u, t = 0, base = C850_BPM_BASE_TENTHS;
    int m = -1;

    if (!jog_fx_running || jog_fx_effect != JF_TRANS) {
        jf_trans_on = 0;
        return 0;
    }
    if (usb)
        t = c850_read_pos() * 40u / 21u;            /* blocks (525 a second) to track ms */
    if (!jf_trans_on) {
        jf_trans_on = 1;
        jf_trans_t0 = t;
        jf_trans_tick0 = now;
    }
    if (usb)
        m = jog_fx_trans_grid(t, JF_TRANS_DIV);
    if (m >= 0) {
        jog_fx_trans_src = 1;
    } else if (usb && base) {
        u32 len = 600000u / base, d;                /* one beat of track ms at the base BPM */
        s32 sd = (s32)(t - jf_trans_t0);

        d = (u32)(sd < 0 ? -sd : sd) % len;
        if (sd < 0 && d)
            d = len - d;                            /* played backwards past the anchor */
        m = (int)((d * 2u * JF_TRANS_DIV / len) & 1u);
        jog_fx_trans_src = 2;
    } else {
        m = (int)(((now - jf_trans_tick0) / JF_TRANS_FREE_MS) & 1u);
        jog_fx_trans_src = 3;
    }
    if ((u8)m != jf_trans_mute) {
        jf_trans_mute = (u8)m;
        jog_fx_trans_edges++;
    }
    return C850_W0_VARIANT | (m ? C850_W0_MUTE : 0u);
}

/* Pool 0x0C014EDC: DjControlTask's runtime SHI send in deck playback (the
 * other send, pool 0x0C0159BC, is USB audio's mode 2, which ignores the
 * flags). Sets the gate, then the stock builder with r4..r7 unchanged. */
u32 jog_fx_shi_send(u32 a, u32 b, u32 c, u32 d)
{
    jog_fx_sends++;
    jog_fx_trans_bits = (u16)jf_trans_gate();
    jf_w0_apply(jog_fx_trans_bits);
    return JF_BUILD_SHI(a, b, c, d);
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
