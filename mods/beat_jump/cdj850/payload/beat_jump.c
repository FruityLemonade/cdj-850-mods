/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * beat_jump (prototype): BEAT SELECT + TRACK SEARCH >>| jumps forward and BEAT
 * SELECT + |<< TRACK SEARCH back by N beats of the rekordbox grid while a USB track plays,
 * keeping the position inside the beat (the same fractional offset).
 *
 * N is the jump size: once selected, the explicit size (BEAT SELECT + BEAT
 * 1/2/4/8, see below); until then the auto beat-loop size last used (BEAT
 * 1/2/4/8; 0x0C1E1088 while the beat loop is set, 0x0CE6D155 after it;
 * remembered across a CALL restart), 4 until one was used. Whole beats, also
 * in fraction mode.
 *
 * Jump size. BEAT SELECT held + BEAT 1/2/4 selects 1/2/4 beats; + BEAT 8
 * selects 8, and BEAT 8 again while the selection is 8 steps 16, 32, 8. The
 * keys are taken (c850_ui_shift_k1), so no loop starts; hot_cues and loop_roll
 * ignore BEAT 1/2/4/8 presses while BEAT SELECT is held. RAM only (reset by a
 * restart of the payload); the message JUMP SIZE n shows from the tick.
 *
 * Entry points:
 *   beat_jump_key_filter  key filter of the shared chain c850_ui_keys (pool
 *                         0x0C0ED038): takes TRACK SEARCH pressed with BEAT
 *                         SELECT held (c850_ui_shift), so the stock TRACK SEARCH
 *                         does not run on the combo; queues the direction. Also takes BEAT
 *                         SELECT + BEAT 1/2/4/8 (the jump size).
 *   beat_jump_tick        tick hook of c850_ui_tick (pool 0x0C0EC838): does the
 *                         jump of a queued press in the player context.
 *   (flash)               BEAT JUMP +N / -N, LOOP MOVE +N / -N, JUMP SIZE N, or
 *                         why not, through c850_ui_flash.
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
 * Loop Move. While a loop plays (USB, loop active, state LOOPING, forward, audio
 * state 3, 0x0C7F6674 == 1, loop_roll not rolling) the same combo moves the
 * WHOLE LOOP by N beats and the playhead by the same number of frames, so the
 * phase inside the loop and the loop length stay and the loop stays active.
 * The grid gives the new in (beat_jump_target of the in frame, rounded to a
 * frame so a move forth and back returns to the same frame); the frame delta d
 * moves the out too. In one IRQ-masked section (player context): the in record
 * is rebuilt by MAIN's own builder 0x0C0F01DC(ring sector of in'), the read
 * pointer moves by c850_ring_jump(pos + d * 7), and both out records (A
 * 0x0C7F64B0, B 0x0C7F64C4; the feeder uses A when 0x0C7F64E1 == 0, else B) and
 * the request word 0x0C7F64DC get out' with track, M/S/F (0x0C005CC8), byte and
 * ring sector; the loop wrap (ISR 0x0C077186) seeks to the start of the in
 * record's ring sector, and the ISR rebuilds the loop segments of a short loop
 * from the new records after c850_ring_jump cleared them. Afterwards the
 * beat-resize references 0x0CE6CA90 / 0x0CE6CA8C and the last auto out
 * 0x0CE6D1C0 move by d when set. Everything is checked first: in' and out' lie
 * in the PCM ring (in' not before the frame of the behind start, out' at least
 * BJ_WRITE_MARGIN sectors before the write index), the sector table confirms
 * the frames, the playhead is inside the loop. Anything that fails is refused
 * with nothing changed (a failed pointer move puts the in record back).
 *
 * Refused with a message: not playing, a loop is active and cannot be moved
 * (loop_roll rolling, reverse, the records disagree), the grid is not the
 * deck's tempo grid (the proof of quant_loops_grid_ok: the base BPM word
 * equals a beat's BPM in tenths, near the position), the window does not cover the
 * position or the target beat, the target is past the track end, a loop move
 * leaves the PCM ring.
 *
 * Integer only (no FPU). Products stay below 2^32: ms * 21 for ms < 200e6,
 * f (16 bit) * beat length (ms < 60000).
 */
#include "c850.h"
#include "c850_ui.h"

#define BJ_BPM_CLAMP_STOCK  1800
#define BJ_BPM_CLAMP_BPM999 9990
#define BJ_GRID_WINDOW_OK   C850_U32(C850_GRID_CTX + 0x70)
#define BJ_DEFAULT_BEATS    4u

/* Run-time switch (1 = on; 0 = TRACK SEARCH combos are stock). */
volatile u32 beat_jump_on = 1;

/* Evidence for tests. */
volatile u32 beat_jump_presses;       /* combos taken */
volatile u32 beat_jump_size_sets;     /* BEAT SELECT + BEAT n selections */
volatile u32 beat_jump_size;          /* effective jump size in beats */
volatile u32 beat_jump_jumps;         /* ring jumps made */
volatile u32 beat_jump_restarts;      /* far jumps handed to hot_cues_goto */
volatile u32 beat_jump_refused;       /* presses refused (message shown) */
volatile u32 beat_jump_loop_moves;    /* loops moved */
volatile u32 beat_jump_last_loop_in;  /* in frame after the last loop move */
volatile u32 beat_jump_last_loop_out; /* out frame after it */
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
static volatile u8 bj_sel;            /* explicit size (1/2/4/8/16/32); 0 = follow the auto loop size */
static volatile u8 bj_size_msg;       /* size to flash from the tick; 0 none */

/* BEAT SELECT + BEAT key `i` (0..3 = 1/2/4/8): select the size. */
static void bj_select(u32 i)
{
    u32 s = 1u << i;

    if (i == 3u && bj_sel >= 8u)
        s = bj_sel == 8u ? 16u : bj_sel == 16u ? 32u : 8u;
    bj_sel = (u8)s;
    beat_jump_size = s;
    beat_jump_size_sets++;
    bj_size_msg = (u8)s;
}

/* loop_roll (when built): a roll owns the loop. The no-op says 0. */
int loop_roll_busy(void) __attribute__((weak, noinline));
int loop_roll_busy(void)
{
    return 0;
}

/* hot_cues' CALL-path restart at `frame` (1 = started); 0 without hot_cues. */
int hot_cues_goto(u32 frame) __attribute__((weak, noinline));
int hot_cues_goto(u32 frame)
{
    (void)frame;
    return 0;
}

static void bj_key_filter(const u16 *k, const u16 *p, u16 *own)
{
    u32 i;

    if (!beat_jump_on || C850_IS_USB_MODE != 1)
        return;
    if (c850_ui_shift(k, p, own, C850_K0_TRACK_NEXT))
        bj_req = 2;
    else if (c850_ui_shift(k, p, own, C850_K0_TRACK_PREV))
        bj_req = 1;
    if (bj_req)
        beat_jump_presses++;
    for (i = 0; i < 4u; i++)
        if (c850_ui_shift_k1(k, p, own, (u16)(C850_K1_BEAT1 << i)))
            bj_select(i);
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

/* What the last jump was rounded by: the exact place less the block, in 1/40
 * blocks. Added to the next jump, so that jumps in a row stay on the beat. */
static s32 bj_left;

/* The block `beats` beats from block pos. left: see bj_left. In 1/40 blocks a
 * millisecond is 21 and a beat 126000000 / BPMx100. */
static u32 bj_target(u32 pos, int beats, u32 *target, s32 *left)
{
    u32 n = bj_window_n(), here = pos * 40u + (u32)*left, ms = (here + 10u) / 21u, t0, t1, f, tj, dj, want, bpm, exact, d;
    int i, j, k;

    if (n < 2u)
        return BJ_WHY_GRID;
    i = bj_beat_at(ms, n);
    if (i < 0 || (u32)i + 1u >= n || !bj_grid_ok(i, n))
        return BJ_WHY_GRID;
    t0 = C850_GRID_TIME_MS(i);
    t1 = C850_GRID_TIME_MS(i + 1);
    if (t1 <= t0)
        return BJ_WHY_GRID;
    d = (t1 - t0) * 21u;
    f = here > t0 * 21u ? here - t0 * 21u : 0u;
    if (f > d)
        f = d;
    if (d > 65535u)                  /* below 20 BPM: no grid that a jump can use */
        return BJ_WHY_GRID;
    f = ((f << 16) - f) / d;         /* below 65536 */
    j = i + beats;
    if (j < 0 || (u32)j + 1u >= n)
        return BJ_WHY_RANGE;
    tj = C850_GRID_TIME_MS(j);
    dj = C850_GRID_TIME_MS(j + 1) - tj;
    if (dj * 21u > 65535u)
        return BJ_WHY_GRID;
    want = tj * 21u + ((f * (dj * 21u) + 0x8000u) >> 16);
    /* The grid's times are whole milliseconds. At one tempo the beats are exact. */
    bpm = C850_GRID_BPM100(i);
    for (k = i < j ? i : j; k <= (i < j ? j : i) && C850_GRID_BPM100(k) == bpm; k++)
        ;
    if (bpm != 0 && k > i && k > j) {
        exact = ((u32)(beats < 0 ? -beats : beats) * 126000000u + bpm / 2u) / bpm;
        exact = beats < 0 ? here - exact : here + exact;
        d = exact > want ? exact - want : want - exact;
        if (d <= 42u)                /* within 2 ms: the same place */
            want = exact;
    }
    *target = (want + 20u) / 40u;
    *left = (s32)(want - *target * 40u);
    return 0;
}

/* Target block for `beats` (signed) beats from the block `pos`; 0 = ok, else a BJ_WHY. */
int beat_jump_target(u32 pos, int beats, u32 *target)
{
    s32 none = 0;

    return (int)bj_target(pos, beats, target, &none);
}

/* ---- messages (c850_ui_flash keeps the pointer: static text) ---- */

static const char *const bj_msg_fwd[] = {"BEAT JUMP +1", "BEAT JUMP +2", "BEAT JUMP +4", "BEAT JUMP +8",
                                         "BEAT JUMP +16", "BEAT JUMP +32"};
static const char *const bj_msg_back[] = {"BEAT JUMP -1", "BEAT JUMP -2", "BEAT JUMP -4", "BEAT JUMP -8",
                                          "BEAT JUMP -16", "BEAT JUMP -32"};
static const char *const bj_msg_lmove_fwd[] = {"LOOP MOVE +1", "LOOP MOVE +2", "LOOP MOVE +4", "LOOP MOVE +8",
                                               "LOOP MOVE +16", "LOOP MOVE +32"};
static const char *const bj_msg_lmove_back[] = {"LOOP MOVE -1", "LOOP MOVE -2", "LOOP MOVE -4", "LOOP MOVE -8",
                                                "LOOP MOVE -16", "LOOP MOVE -32"};
static const char *const bj_msg_size[] = {"JUMP SIZE 1", "JUMP SIZE 2", "JUMP SIZE 4", "JUMP SIZE 8",
                                          "JUMP SIZE 16", "JUMP SIZE 32"};

/* Index of a size 1/2/4/8/16/32 in the message tables. */
static u32 bj_index(u32 n)
{
    u32 i = 0;

    while (n > 1u && i < 5u) {
        n >>= 1;
        i++;
    }
    return i;
}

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

/* The jump size: an explicit selection wins; else the auto beat-loop size, which MAIN keeps in 0x0C1E1088 while
 * a beat loop is set and moves to 0x0CE6D155 when it ends (and clears on a
 * track load or a CALL restart), remembered here so a restart does not lose it. */
static u32 bj_beats(void)
{
    u32 n;

    if (bj_sel)
        return beat_jump_size = bj_sel;
    if (bj_valid_size(C850_AUTO_LOOP_BEATS))
        bj_size = C850_AUTO_LOOP_BEATS;
    else if (bj_valid_size(C850_RELOOP_BEATS))
        bj_size = C850_RELOOP_BEATS;
    n = bj_size ? bj_size : BJ_DEFAULT_BEATS;
    beat_jump_size = n;
    return n;
}

/* ---- Loop Move ---- */

#define BJ_BUILD_IN         C850_FN(0x0C0F01DC, void, (int ring_sector))   /* in record from a ring sector */
#define BJ_FRAME_MSF        C850_FN(0x0C005CC8, void, (u32 frame, u16 *track, u16 *msf, int z))
#define BJ_BEHIND_START     C850_U16(0x0C7F6460)
#define BJ_IN_SECTOR        C850_U16(0x0C7F64A8)
#define BJ_SEEK_SECTOR      C850_U16(0x0C7F6468)    /* in sector for cmd 6 / the wrap's seek */
#define BJ_IN_BYTE          C850_U8(0x0C7F64A6)
#define BJ_OUT_A            0x0C7F64B0u    /* out record: frame, +6 track, +8 M/S/F, +14 byte, +16 ring sector */
#define BJ_OUT_B            0x0C7F64C4u    /* the same, 0x14 on */
#define BJ_OUT_SELECT       C850_U8(0x0C7F64E1)
#define BJ_CA90             C850_U32(0x0CE6CA90)
#define BJ_CA8C             C850_U32(0x0CE6CA8C)
#define BJ_WRITE_MARGIN     8u             /* sectors out' keeps before the write index */

static u32 bj_ring_mod(s32 v)
{
    while (v < 0)
        v += (s32)C850_PCM_RING_SLOTS;
    while (v >= (s32)C850_PCM_RING_SLOTS)
        v -= (s32)C850_PCM_RING_SLOTS;
    return (u32)v;
}


static void bj_shift(u32 addr, s32 d)
{
    if (C850_U32(addr))
        C850_U32(addr) += (u32)d;
}

/* The out in effect: the feeder's selected record. */
static u32 bj_loop_out(void)
{
    return BJ_OUT_SELECT ? C850_U32(BJ_OUT_B) : C850_U32(BJ_OUT_A);
}

/* quant_loops.c */
int quant_loops_loop_at(u32 in, u32 out, int beats, u32 *new_in, u32 *new_out) __attribute__((weak, noinline));
int quant_loops_loop_at(u32 in, u32 out, int beats, u32 *new_in, u32 *new_out)
{
    (void)in; (void)out; (void)beats; (void)new_in; (void)new_out;
    return 0;
}
void quant_loops_shift(int by) __attribute__((weak, noinline));
void quant_loops_shift(int by) { (void)by; }

/* The loop being moved, for the three functions below (playertask only; static to keep the stack small). */
static struct {
    u32 in, out;                      /* stock records: frames */
    u32 in1, out1;                    /* where they go */
    u32 s1, so;                       /* the ring sectors of in1 and out1 */
    int beats;
    u16 track, msf[3];                /* of out1 */
} bj_mv;

static void bj_write_out(u32 rec)
{
    C850_U32(rec) = bj_mv.out1;
    C850_U16(rec + 6) = bj_mv.track;
    C850_U16(rec + 8) = bj_mv.msf[0];
    C850_U16(rec + 10) = bj_mv.msf[1];
    C850_U16(rec + 12) = bj_mv.msf[2];
    C850_U8(rec + 14) = BJ_IN_BYTE;
    C850_U16(rec + 16) = (u16)bj_mv.so;
}

/* Where the moved loop lies in the PCM ring: the ring sectors of in' (*s1) and out' (*so), 1 = both hold
 * their frames, in' is not before the frame of the behind start and out' keeps BJ_WRITE_MARGIN sectors
 * before the write index. */
static int __attribute__((noinline)) bj_ring_fits(u32 s0)
{
    u32 b = BJ_BEHIND_START, w = c850_ring_write_index(), s1, so;

    if (b >= C850_PCM_RING_SLOTS || w >= C850_PCM_RING_SLOTS)
        return 0;
    bj_mv.s1 = s1 = bj_ring_mod((s32)s0 + (s32)(bj_mv.in1 - bj_mv.in));
    bj_mv.so = so = bj_ring_mod((s32)s1 + (s32)(bj_mv.out1 - bj_mv.in1));
    return c850_ring_sector_to_frame((int)s1) == bj_mv.in1 && c850_ring_sector_to_frame((int)so) == bj_mv.out1 &&
           c850_ring_sector_to_frame((int)b) <= bj_mv.in1 &&
           bj_ring_mod((s32)s1 - (s32)b) < bj_ring_mod((s32)so - (s32)b) &&
           bj_ring_mod((s32)so - (s32)b) + BJ_WRITE_MARGIN <= bj_ring_mod((s32)w - (s32)b);
}

/* The masked section: moves the loop bj_mv and the playhead by bj_mv.beats
 * with it. The loop moves by whole frames (13 ms), the play by the exact
 * beats. 0 = moved, else a BJ_WHY (nothing changed). */
static int __attribute__((noinline)) bj_loop_apply(void)
{
    u32 s0, pos, sr, to;
    s32 left = bj_left;
    int why = 0;

    sr = c850_irq_save();
    s0 = BJ_IN_SECTOR;
    pos = c850_read_pos();
    if (s0 >= C850_PCM_RING_SLOTS || C850_LOOP_IN_FRAME != bj_mv.in || bj_loop_out() != bj_mv.out ||
        c850_ring_sector_to_frame((int)s0) != bj_mv.in || pos / C850_BLOCKS_PER_FRAME < bj_mv.in ||
        pos / C850_BLOCKS_PER_FRAME > bj_mv.out + 1u || C850_AUDIO_LOOP_PLAYING != 1u) {
        c850_irq_restore(sr);
        return BJ_WHY_LOOP;               /* the records do not describe a loop we can move */
    }
    if (!bj_ring_fits(s0)) {
        why = BJ_WHY_FAR;
    } else {
        if (bj_target(pos, bj_mv.beats, &to, &left))
            to = pos + (bj_mv.in1 - bj_mv.in) * C850_BLOCKS_PER_FRAME;
        BJ_BUILD_IN((int)bj_mv.s1);       /* writes nothing when the slot's track key is newer: checked next */
        if (C850_LOOP_IN_FRAME != bj_mv.in1) {
            why = BJ_WHY_FAR;
        } else if (!c850_ring_jump(to)) {
            BJ_BUILD_IN((int)s0);         /* the playhead cannot follow: the old in record back */
            why = BJ_WHY_FAR;
        } else {
            quant_loops_shift((int)(to - pos));
            bj_left = left;
            bj_write_out(BJ_OUT_A);
            bj_write_out(BJ_OUT_B);
            C850_LOOP_OUT_REQUEST = bj_mv.out1;
            BJ_SEEK_SECTOR = (u16)bj_mv.s1;   /* as stock's in move 0x0C00A702 (the wrap sets it too) */
        }
    }
    c850_irq_restore(sr);
    return why;
}

/* BEAT SELECT + TRACK SEARCH while a loop is active (n beats, k = its message index). */
static void __attribute__((noinline)) bj_loop_move(u32 dir, u32 n, u32 k)
{
    u32 in, out, t, in_at, out_at;
    s32 d, d_out, in1;
    int beats = dir == 2u ? (int)n : -(int)n, why;

    if (C850_IS_USB_MODE != 1 || C850_LOOP_ACTIVE != 1 || C850_PLAYER_STATE != C850_STATE_LOOPING ||
        C850_AUDIO_REVERSE != 0 || C850_AUDIO_STATE != 3 || C850_AUDIO_LOOP_PLAYING != 1u || loop_roll_busy()) {
        bj_refuse(BJ_WHY_LOOP);
        return;
    }
    in = C850_LOOP_IN_FRAME;
    out = bj_loop_out();
    why = out > in ? beat_jump_target(in * C850_BLOCKS_PER_FRAME, beats, &t) : BJ_WHY_LOOP;
    if (why) {
        bj_refuse((u32)why);
        return;
    }
    in1 = (s32)((t + C850_BLOCKS_PER_FRAME / 2u) / C850_BLOCKS_PER_FRAME);   /* nearest frame: forth and back is exact */
    d = d_out = in1 - (s32)in;
    if (quant_loops_loop_at(in, out, beats, &in_at, &out_at)) {
        in1 = (s32)in_at;
        d = in1 - (s32)in;
        d_out = (s32)out_at - (s32)out;
    }
    if (in1 <= 0 || d == 0 || out + (u32)d_out >= C850_TRACK_LENGTH) {
        bj_refuse(BJ_WHY_RANGE);
        return;
    }
    bj_mv.in = in;
    bj_mv.out = out;
    bj_mv.in1 = (u32)in1;
    bj_mv.out1 = out + (u32)d_out;
    bj_mv.beats = beats;
    BJ_FRAME_MSF(bj_mv.out1, &bj_mv.track, bj_mv.msf, 0);
    why = bj_loop_apply();
    if (why) {
        bj_refuse((u32)why);
        return;
    }
    bj_shift(0x0CE6CA90, d);
    bj_shift(0x0CE6CA8C, d);
    bj_shift(0x0CE6D1C0, d_out);
    beat_jump_last_loop_in = (u32)in1;
    beat_jump_last_loop_out = out + (u32)d_out;
    beat_jump_last_beats = beats;
    beat_jump_loop_moves++;
    beat_jump_last_why = 0;
    c850_ui_flash(dir == 2u ? bj_msg_lmove_fwd[k] : bj_msg_lmove_back[k]);
}

static void bj_do(u32 dir)
{
    u32 n = bj_beats(), pos, target, k = bj_index(n);
    int beats = dir == 2u ? (int)n : -(int)n, why;
    s32 left = bj_left;

    if (C850_LOOP_ACTIVE != 0 || C850_PLAYER_STATE == C850_STATE_LOOPING) {
        bj_loop_move(dir, n, k);
        return;
    }
    if (C850_PLAYER_STATE != C850_STATE_PLAYING || C850_AUDIO_REVERSE != 0 || C850_AUDIO_STATE != 3) {
        bj_refuse(BJ_WHY_STATE);
        return;
    }
    pos = c850_read_pos();
    why = (int)bj_target(pos, beats, &target, &left);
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
        left += (s32)(target % C850_BLOCKS_PER_FRAME) * 40;   /* it starts at the frame */
    } else {
        bj_refuse(BJ_WHY_FAR);
        return;
    }
    bj_left = left;
    beat_jump_last_why = 0;
    c850_ui_flash(dir == 2u ? bj_msg_fwd[k] : bj_msg_back[k]);
}

static void beat_jump_tick(void)
{
    u32 r = bj_req, m = bj_size_msg;

    if (C850_PLAYER_STATE != C850_STATE_PLAYING && C850_PLAYER_STATE != C850_STATE_LOOPING)
        bj_left = 0;                  /* paused or cued: a new start */
    (void)bj_beats();                 /* follow the size while it is set */
    if (m) {
        bj_size_msg = 0;
        c850_ui_flash(bj_msg_size[bj_index(m)]);
    }
    if (r) {
        bj_req = 0;
        if (beat_jump_on)
            bj_do(r);
    }
}
C850_UI_TICK_HOOK(beat_jump_tick);
