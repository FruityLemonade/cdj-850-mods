/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * beat_jump (prototype): BEAT SELECT + SEARCH >> jumps forward and BEAT SELECT
 * + SEARCH << back by N beats of the rekordbox grid while a USB track plays,
 * keeping the position inside the beat (the same fractional offset).
 *
 * N is the auto beat-loop size last used (BEAT 1/2/4/8; 0x0C1E1088 while the
 * beat loop is set, 0x0CE6D155 after it; remembered across a CALL restart), 4
 * until one was used. Whole beats, also in fraction mode.
 *
 * Entry points:
 *   beat_jump_key_filter  key filter of the shared chain c850_ui_keys (pool
 *                         0x0C0ED038): takes SEARCH pressed with BEAT SELECT
 *                         held (c850_ui_shift), so the stock SEARCH does not run
 *                         on the combo; queues the direction.
 *   beat_jump_tick        tick hook of c850_ui_tick (pool 0x0C0EC838): does the
 *                         jump of a queued press in the player context.
 *   (flash)               BEAT JUMP +N / -N, or why not, through c850_ui_flash.
 *
 * Target. The grid window in RAM (C850_GRID_*, 1000 beats of {beat_in_bar,
 * BPMx100, time_ms}; never paged here) gives the beat i the read position is
 * in and the fraction f = (pos - t[i]) / (t[i+1] - t[i]) (16.16). The target
 * is beat j = i +- N at the same f of ITS beat: t[j] + f * (t[j+1] - t[j]),
 * from the per-beat times (variable-tempo grids are exact), in blocks
 * ((ms * 21 + 20) / 40; the feeder plays 525 blocks a second).
 *
 * Seek. c850_ring_jump(block): block-precise, IRQ-safe, only inside the PCM
 * ring (ahead while the audio is buffered, up to 1000 sectors behind). When it
 * says no, the target is out of the ring: hot_cues_goto(frame) (hot_cues, when
 * built) restarts the ring through the stock CALL path with the 180-sector
 * prefill and plays on from the frame (frame precise, the audio restarts
 * after a gap while the ring refills). Without hot_cues: refused (BEAT JUMP
 * FAR). No silent retries.
 *
 * Refused with a message: not playing, a loop is active, the grid is not the
 * deck's tempo grid (the proof of quant_loops_grid_ok: the base BPM word
 * equals a beat's BPM near the position, tenths), the window does not cover the
 * position or the target beat, the target is past the track end.
 *
 * Integer only (no FPU). Products stay below 2^32: ms * 21 for ms < 200e6,
 * f (16 bit) * beat length (ms < 60000).
 */
#include "c850.h"
#include "c850_ui.h"

#define BJ_BLK(ms)          (((ms) * 21u + 20u) / 40u)
#define BJ_BPM_CLAMP_STOCK  1800
#define BJ_BPM_CLAMP_BPM999 9990
#define BJ_GRID_WINDOW_OK   C850_U32(C850_GRID_CTX + 0x70)
#define BJ_DEFAULT_BEATS    4u

/* Run-time switch (1 = on; 0 = SEARCH combos are stock). */
volatile u32 beat_jump_on = 1;

/* Evidence for tests. */
volatile u32 beat_jump_presses;       /* combos taken */
volatile u32 beat_jump_jumps;         /* ring jumps made */
volatile u32 beat_jump_restarts;      /* far jumps handed to hot_cues_goto */
volatile u32 beat_jump_refused;       /* presses refused (message shown) */
volatile u32 beat_jump_last_from;     /* block the last jump left */
volatile u32 beat_jump_last_to;       /* block it asked for */
volatile s32 beat_jump_last_beats;    /* signed N of the last press */
volatile u32 beat_jump_last_why;      /* BJ_* of the last refusal, 0 = none */

#define BJ_WHY_STATE   1
#define BJ_WHY_LOOP    2
#define BJ_WHY_GRID    3
#define BJ_WHY_RANGE   4
#define BJ_WHY_FAR     5

static volatile u8 bj_req;            /* 1 back, 2 forward; 0 none */

/* hot_cues' CALL-path restart at `frame` (1 = started); 0 without hot_cues. */
int hot_cues_goto(u32 frame) __attribute__((weak, noinline));
int hot_cues_goto(u32 frame)
{
    (void)frame;
    return 0;
}

static void bj_key_filter(const u16 *k, const u16 *p, u16 *own)
{
    if (!beat_jump_on || C850_IS_USB_MODE != 1)
        return;
    if (c850_ui_shift(k, p, own, C850_K0_SEARCH_FWD))
        bj_req = 2;
    else if (c850_ui_shift(k, p, own, C850_K0_SEARCH_REV))
        bj_req = 1;
    if (bj_req)
        beat_jump_presses++;
}
C850_UI_KEY_FILTER(bj_key_filter);

/* ---- grid window (the same reading as quant_loops.c) ---- */

static u32 bj_window_n(void)
{
    u32 total = C850_GRID_BEAT_COUNT;
    u32 first = (u32)C850_GRID_WINDOW_INDEX * 500u;
    u32 n;

    if (total <= first)
        return 0;
    n = total - first;
    return n > 1000u ? 1000u : n;
}

/* Did this grid give the deck's tempo? (quant_loops_grid_ok without the
 * quantize switch: the base BPM word holds min((BPMx100 + 5) / 10, clamp) of
 * a beat near i.) */
static int bj_grid_ok(int i, u32 n)
{
    u32 base = C850_BPM_BASE_TENTHS;
    int j;

    if (C850_IS_USB_MODE != 1 || n == 0 || BJ_GRID_WINDOW_OK == 0 || base == 0)
        return 0;
    for (j = i - 8; j <= i + 8; j++) {
        u32 t;
        if (j < 0 || (u32)j >= n)
            continue;
        t = (C850_GRID_BPM100(j) + 5u) / 10u;
        if (t == base || (t > base && (base == BJ_BPM_CLAMP_STOCK || base == BJ_BPM_CLAMP_BPM999)))
            return 1;
    }
    return 0;
}

/* Last beat of the window whose time is <= ms; -1 before beat 0. The caller
 * has checked n > 0. */
static int bj_beat_at(u32 ms, u32 n)
{
    u32 lo, hi;

    if (ms < C850_GRID_TIME_MS(0))
        return -1;
    lo = 0;
    hi = n - 1;
    if (ms >= C850_GRID_TIME_MS(hi))
        return (int)hi;
    while (hi - lo > 1) {
        u32 mid = (lo + hi) >> 1;
        if (C850_GRID_TIME_MS(mid) <= ms)
            lo = mid;
        else
            hi = mid;
    }
    return (int)lo;
}

/* Target block for `beats` (signed) beats from the block `pos`; 0 = ok, else a BJ_WHY. */
int beat_jump_target(u32 pos, int beats, u32 *target)
{
    u32 n = bj_window_n(), ms = (pos * 40u + 10u) / 21u, t0, t1, f, tj, dj;
    int i, j;

    if (n < 2u)
        return BJ_WHY_GRID;
    i = bj_beat_at(ms, n);
    if (i < 0 || (u32)i + 1u >= n)
        return BJ_WHY_GRID;           /* before the grid, or the window's last beat */
    if (!bj_grid_ok(i, n))
        return BJ_WHY_GRID;
    t0 = C850_GRID_TIME_MS(i);
    t1 = C850_GRID_TIME_MS(i + 1);
    if (t1 <= t0)
        return BJ_WHY_GRID;
    f = (((ms - t0) << 16) + ((t1 - t0) >> 1)) / (t1 - t0);   /* 16.16, < 1.0 (rounded up to 1.0 at most) */
    j = i + beats;
    if (j < 0 || (u32)j + 1u >= n)
        return BJ_WHY_RANGE;
    tj = C850_GRID_TIME_MS(j);
    dj = C850_GRID_TIME_MS(j + 1) - tj;
    *target = BJ_BLK(tj + ((f * dj + 0x8000u) >> 16));
    return 0;
}

/* ---- messages (c850_ui_flash keeps the pointer: static text) ---- */

static const char *const bj_msg_fwd[] = {"BEAT JUMP +1", "BEAT JUMP +2", "BEAT JUMP +4", "BEAT JUMP +8"};
static const char *const bj_msg_back[] = {"BEAT JUMP -1", "BEAT JUMP -2", "BEAT JUMP -4", "BEAT JUMP -8"};

static void bj_refuse(u32 why)
{
    static const char *const msg[] = {
        "BEAT JUMP: PLAY ONLY", "BEAT JUMP: LOOP ON", "BEAT JUMP: NO GRID",
        "BEAT JUMP: OUT OF GRID", "BEAT JUMP: FAR",
    };

    beat_jump_refused++;
    beat_jump_last_why = why;
    c850_ui_flash(msg[why - 1u]);
}

static u8 bj_size;                    /* last beat-loop size seen (1/2/4/8); 0 = none yet */

static int bj_valid_size(u32 b)
{
    return b == 1u || b == 2u || b == 4u || b == 8u;
}

/* The jump size: the auto beat-loop size, which MAIN keeps in 0x0C1E1088 while
 * a beat loop is set and moves to 0x0CE6D155 when it ends (and clears on a
 * track load or a CALL restart), remembered here so a restart does not lose it. */
static u32 bj_beats(void)
{
    if (bj_valid_size(C850_AUTO_LOOP_BEATS))
        bj_size = C850_AUTO_LOOP_BEATS;
    else if (bj_valid_size(C850_RELOOP_BEATS))
        bj_size = C850_RELOOP_BEATS;
    return bj_size ? bj_size : BJ_DEFAULT_BEATS;
}

static void bj_do(u32 dir)
{
    u32 n = bj_beats(), pos, target, k = n == 1u ? 0u : n == 2u ? 1u : n == 4u ? 2u : 3u;
    int beats = dir == 2u ? (int)n : -(int)n, why;

    if (C850_LOOP_ACTIVE != 0 || C850_PLAYER_STATE == C850_STATE_LOOPING) {
        bj_refuse(BJ_WHY_LOOP);
        return;
    }
    if (C850_PLAYER_STATE != C850_STATE_PLAYING || C850_AUDIO_REVERSE != 0 || C850_AUDIO_STATE != 3) {
        bj_refuse(BJ_WHY_STATE);
        return;
    }
    pos = c850_read_pos();
    why = beat_jump_target(pos, beats, &target);
    if (why) {
        bj_refuse((u32)why);
        return;
    }
    if (target / C850_BLOCKS_PER_FRAME >= C850_TRACK_LENGTH) {
        bj_refuse(BJ_WHY_RANGE);
        return;
    }
    beat_jump_last_from = pos;
    beat_jump_last_to = target;
    beat_jump_last_beats = beats;
    if (c850_ring_jump(target)) {
        beat_jump_jumps++;
    } else if (hot_cues_goto(target / C850_BLOCKS_PER_FRAME)) {
        beat_jump_restarts++;
    } else {
        bj_refuse(BJ_WHY_FAR);
        return;
    }
    beat_jump_last_why = 0;
    c850_ui_flash(dir == 2u ? bj_msg_fwd[k] : bj_msg_back[k]);
}

static void beat_jump_tick(void)
{
    u32 r = bj_req;

    (void)bj_beats();                 /* follow the size while it is set */
    if (r) {
        bj_req = 0;
        if (beat_jump_on)
            bj_do(r);
    }
}
C850_UI_TICK_HOOK(beat_jump_tick);
