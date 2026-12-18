/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * loop_resize (CDJ-350 MAIN 1.14): while a USB loop plays (state 4), the
 * LOOP DIVIDE - (K0.9) and + (K0.8) rocker halves or doubles the active loop,
 * rekordbox-grid aware (1/16 beat to 32 beats) with frame fallback when off
 * grid or when QUANTIZE is off.
 *
 * Unlike CDJ-350's stock LOOP DIVIDE (which only divides down from the initial
 * loop length), this updates the loop-out records directly with IRQs masked so
 * the loop can also double past its original length (up to 32 beats / track
 * end) without resetting to Loop-In when the playhead is before the new out.
 */
#include "c350.h"
#include "c350_ui.h"

#define LR_BPM_CLAMP_STOCK  1800u
#define LR_BPM_CLAMP_BPM999 9990u
#define LR_MAX_Q            512u   /* 32 beats in 1/16 beats */

volatile u32 loop_resize_on = 1;
volatile u32 loop_resize_count;
volatile u32 loop_resize_ignored;
volatile u32 loop_resize_last_in;
volatile u32 loop_resize_last_old;
volatile u32 loop_resize_last_new;
volatile u32 loop_resize_last_q;
volatile u32 loop_resize_last_mode;

static u32 lr_pending_out;
static u32 lr_pending_q;
static u32 lr_pending_in;
static u8 lr_pending;

static u32 lr_ms_to_frames(u32 ms)
{
    return (ms * 75u + 500u) / 1000u;
}

static u32 lr_window_n(void)
{
    u32 total = C350_GRID_BEAT_COUNT;
    u32 first = (u32)C350_GRID_WINDOW_INDEX * 500u;
    u32 n;

    if (total <= first)
        return 0;
    n = total - first;
    return n > 1000u ? 1000u : n;
}

static u32 lr_beat_frame(int i)
{
    return lr_ms_to_frames(C350_GRID_TIME_MS(i));
}

static int lr_beat_at_or_before(u32 frame)
{
    u32 n = lr_window_n(), lo, hi;

    if (n == 0 || frame < lr_beat_frame(0))
        return -1;
    if (frame >= lr_beat_frame((int)(n - 1u)))
        return (u32)C350_GRID_WINDOW_INDEX * 500u + n < C350_GRID_BEAT_COUNT ? -1 : (int)(n - 1u);
    lo = 0;
    hi = n - 1u;
    while (hi - lo > 1u) {
        u32 mid = (lo + hi) >> 1;
        if (lr_beat_frame((int)mid) <= frame)
            lo = mid;
        else
            hi = mid;
    }
    return (int)lo;
}

static u32 lr_beat_ms(int i, u32 k)
{
    u32 n = lr_window_n(), bpm100;

    if ((u32)i + k < n)
        return C350_GRID_TIME_MS(i + (int)k);
    bpm100 = C350_GRID_BPM100(i);
    if (bpm100 == 0)
        bpm100 = 13000u;
    return C350_GRID_TIME_MS(i) + (k * 6000000u + bpm100 / 2u) / bpm100;
}

static u32 lr_grid_ms(int i, u32 p)
{
    u32 t0 = lr_beat_ms(i, p >> 4), r = p & 15u;

    if (r == 0)
        return t0;
    return t0 + (r * (lr_beat_ms(i, (p >> 4) + 1u) - t0) + 8u) / 16u;
}

static int lr_grid_ok(int i)
{
    u32 base = C350_BPM_BASE_TENTHS, n = lr_window_n();
    int j;

    if (!c350_ui_quantize() || C350_IS_USB_MODE != 1u || n == 0 ||
        C350_GRID_WINDOW_OK == 0 || base == 0)
        return 0;
    for (j = i - 8; j <= i + 8; j++) {
        u32 t;
        if (j < 0 || (u32)j >= n)
            continue;
        t = (C350_GRID_BPM100(j) + 5u) / 10u;
        if (t == base || (t > base && (base == LR_BPM_CLAMP_STOCK || base == LR_BPM_CLAMP_BPM999)))
            return 1;
    }
    return 0;
}

struct lr_grid { int i; u32 s; u32 in; };

static int lr_grid_of(u32 in, struct lr_grid *g)
{
    int i = lr_beat_at_or_before(in);
    u32 s;

    if (i < 0 || !lr_grid_ok(i))
        return 0;
    g->i = i;
    g->in = in;
    for (s = 0; s < 16u; s++)
        if (((lr_grid_ms(i, s) * 21u + 20u) / 40u) / 7u == in)
            break;
    if (s == 16u)
        for (s = 0; s < 16u; s++)
            if (lr_ms_to_frames(lr_grid_ms(i, s)) == in)
                break;
    g->s = s;
    return 1;
}

static u32 lr_grid_out(const struct lr_grid *g, u32 q)
{
    u32 b = g->s < 16u ? g->s : 0u;

    return g->in + lr_ms_to_frames(lr_grid_ms(g->i, b + q) - lr_grid_ms(g->i, b));
}

static u32 lr_tz(u32 q)
{
    u32 n = 0;

    while (q && !(q & 1u)) {
        q >>= 1;
        n++;
    }
    return n;
}

static u32 lr_grid_q(const struct lr_grid *g, u32 out)
{
    u32 lo = 1u, hi = LR_MAX_Q, best = 0, d_best = 2u;

    while (lo < hi) {
        u32 mid = (lo + hi) >> 1;
        if (lr_grid_out(g, mid) < out)
            lo = mid + 1u;
        else
            hi = mid;
    }
    for (hi = lo > 1u ? lo - 1u : lo; hi <= lo; hi++) {
        u32 f = lr_grid_out(g, hi), d = f > out ? f - out : out - f;
        if (d < d_best || (d == d_best && best && lr_tz(hi) > lr_tz(best))) {
            d_best = d;
            best = hi;
        }
    }
    return best;
}

static u32 lr_new_out(u32 in, u32 out, u32 tracklen, u32 dir, u32 *q, u32 *mode)
{
    struct lr_grid g;
    u32 k = 0, nout, len;

    *q = 0;
    *mode = 2u;
    if (out <= in || tracklen == 0 || in >= tracklen - 1u)
        return 0;
    if (lr_grid_of(in, &g))
        k = lr_grid_q(&g, out);
    if (k) {
        *mode = 1u;
        if (dir) {
            if (2u * k > LR_MAX_Q)
                return 0;
            k *= 2u;
        } else {
            if (k < 2u)
                return 0;
            k >>= 1;
        }
        nout = lr_grid_out(&g, k);
        *q = k;
    } else {
        len = out - in;
        if (dir) {
            nout = in + 2u * len;
            if (nout < in)
                return 0;
        } else {
            if (len < 2u)
                return 0;
            nout = in + len / 2u;
        }
    }
    if (nout >= tracklen) {
        if (out >= tracklen - 1u)
            return 0;
        nout = tracklen - 1u;
        *q = 0;
    }
    if (nout <= in || nout == out)
        return 0;
    return nout;
}

static void lr_write_out_rec(u32 rec, u32 out, u16 track, const u16 *msf, u16 sector)
{
    C350_U32(rec) = out;
    C350_U16(rec + 6) = track;
    C350_U16(rec + 8) = msf[0];
    C350_U16(rec + 10) = msf[1];
    C350_U16(rec + 12) = msf[2];
    C350_U16(rec + 16) = sector;
}

static const char *lr_q_msg(u32 q, u32 dir)
{
    switch (q) {
    case 1:   return "LOOP 1/16";
    case 2:   return "LOOP 1/8";
    case 4:   return "LOOP 1/4";
    case 8:   return "LOOP 1/2";
    case 16:  return "LOOP 1";
    case 32:  return "LOOP 2";
    case 64:  return "LOOP 4";
    case 128: return "LOOP 8";
    case 256: return "LOOP 16";
    case 512: return "LOOP 32";
    default:  return dir ? "LOOP x2" : "LOOP /2";
    }
}

static void lr_apply(u32 in, u32 old_out, u32 nout, u32 q, u32 dir)
{
    u16 track, msf[3];
    int sec;
    u32 sr;

    c350_frame_msf(nout, &track, msf, 0);
    sr = c350_irq_save();
    sec = c350_ring_add((int)C350_LOOP_IN_SECTOR, (int)(nout - in));
    lr_write_out_rec(C350_LOOP_OUT_A, nout, track, msf, (u16)sec);
    lr_write_out_rec(C350_LOOP_OUT_B, nout, track, msf, (u16)sec);
    C350_LOOP_OUT_REQUEST = nout;
    C350_LOOP_OUT_CMD = nout;
    C350_LOOP_D1C0 = nout;
    c350_irq_restore(sr);

    c350_clear_divide_state();
    loop_resize_count++;
    loop_resize_last_in = in;
    loop_resize_last_old = old_out;
    loop_resize_last_new = nout;
    loop_resize_last_q = q;
    c350_ui_flash(lr_q_msg(q, dir));
}

static void lr_do(u32 dir)
{
    u32 in = C350_LOOP_IN_FRAME;
    u32 old_out = C350_LOOP_OUT_REQUEST > in ? C350_LOOP_OUT_REQUEST : C350_LOOP_OUT_RECORD;
    u32 q, mode, nout;

    nout = lr_new_out(in, old_out, C350_TRACK_LENGTH, dir, &q, &mode);
    loop_resize_last_mode = mode;
    if (nout == 0) {
        loop_resize_ignored++;
        return;
    }
    if (!dir && C350_PLAY_FRAME >= nout) {
        /* Defer halving until the next loop pass so playhead is < new out */
        lr_pending_in = in;
        lr_pending_out = nout;
        lr_pending_q = q;
        lr_pending = 1u;
        return;
    }
    lr_pending = 0;
    lr_apply(in, old_out, nout, q, dir);
}

#define LR_RAW_W7           C350_U16(0x0CD484A2)  /* 0x4000=DIV-, 0x8000=DIV+, 0x0001=BPM LOCK */

static u16 lr_prev_w7;

void c350_loop_resize_keys(void)
{
    u16 w7 = LR_RAW_W7, p7 = lr_prev_w7;

    lr_prev_w7 = w7;
    if (!loop_resize_on || C350_IS_USB_MODE != 1u || C350_LOOP_ACTIVE != 1u ||
        C350_PLAYER_STATE != C350_STATE_LOOPING) {
        lr_pending = 0;
        return;
    }

    if (lr_pending) {
        if (C350_LOOP_IN_FRAME != lr_pending_in) {
            lr_pending = 0;
        } else if (C350_PLAY_FRAME < lr_pending_out) {
            u32 nout = lr_pending_out, q = lr_pending_q, in = lr_pending_in;
            u32 old_out = C350_LOOP_OUT_REQUEST > in ? C350_LOOP_OUT_REQUEST : C350_LOOP_OUT_RECORD;
            lr_pending = 0;
            lr_apply(in, old_out, nout, q, 0u);
        }
    }

    if (w7 & 0x0001u)
        return;

    if (w7 & 0xC000u)
        C350_KEY_K0 = (u16)(C350_KEY_K0 & ~(C350_K0_LOOP_DIV_MINUS | C350_K0_LOOP_DIV_PLUS));
    if ((w7 & 0x4000u) && !(p7 & 0x4000u)) {
        lr_do(0u);
    } else if ((w7 & 0x8000u) && !(p7 & 0x8000u)) {
        lr_do(1u);
    }
}
