/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * backspin: one key makes the same backspin every time on CDJ-850 MAIN 1.13
 * (see ../patch.py and ../../README.md).
 *
 *   BEAT SELECT + REV   (USB, playing) the record is thrown back at up to 5x,
 *                       runs down over two beats, one beat is silent, and the
 *                       track comes in again where it would have been.
 *
 * How. The stock REV key turns the feeder round: it plays the PCM ring
 * backwards, one block per DSP request, and the DSP asks as fast as SHI word 1
 * (the speed) makes it. So the spin is a REV press given by the mod, a speed of
 * its own in every DSP command while it lasts, and a second REV press at the
 * end. Meanwhile a shadow playhead runs on (c850_slip.c, as in loop_roll). While
 * the output is muted the read pointer jumps to the shadow, and the mute ends
 * three beats after the key.
 *
 *   ms after the key   0 ............... 2 beats .......... 3 beats
 *   heard              brake, spin back  silence            the track, in time
 *   low-pass           off   closing     off (muted)        off
 *   echo               off   2nd beat    rings on           off
 *   phase              BRAKE  SPIN       EXIT, SYNC         IDLE
 *
 * In time means to a block (1.9 ms). One reading of the read pointer is up to a
 * block off, and right after the spin the DSP still holds more audio than at 1x,
 * so the landing alone comes back up to 5 ms late. So the shadow also runs while
 * the track plays, with the mean distance to the read pointer (bs_track), and
 * during the silence, once the DSP has settled, the distance is measured again
 * and the difference jumped (bs_trim).
 *
 * The low-pass is the DSP's own WAH, turned on while the record stands still and off
 * under the mute. The echo needs the dsp_echo mod; without it the beat is silent. Integer only (no FPU).
 */
#include "c850.h"
#include "c850_ui.h"
#include "c850_slip.h"

#define BS_ONE               0x080000u              /* 1.0x in SHI word 1 */
#define BS_PEAK              (5u * BS_ONE)          /* steady reverse is clean to 5x with MAIN 0.2 ms late */
#define BS_PEAK_MIN          (2u * BS_ONE)          /* less than this is no backspin */
#define BS_CREEP             (BS_ONE / 16u)         /* never 0: the feeder must keep turning */
#define BS_BRAKE_MS          40u                    /* 1x down to the creep, forward */
#define BS_THROW_MS          40u                    /* the creep up to the peak, backwards */
#define BS_BEATS             2u
#define BS_GAP_BEATS         1u
#define BS_BPM0              1300u                  /* tenths, without a BPM (as ROLL and the echo) */
#define BS_REV_TIMEOUT_MS    500u                   /* the stock reverse did not start */
#define BS_LAND_TIMEOUT_MS   3000u
#define BS_MUTE_SENDS        2u                     /* the DSP leaves the effect on the first, mutes on the second */
#define BS_MARGIN            (75u * C850_BLOCKS_PER_FRAME)  /* 1 s of track kept in hand */
#define BS_BEHIND_MAX        990u                   /* sectors behind the pointer the ring keeps (~1000) */

/* The DSP's WAH turned backwards (sign bit) is a low-pass: -3 dB at 7.3 kHz at depth
 * 0x40, 3.7 at 0x60, 2.0 at 0x80, 1.2 at 0xA0 [bench]. Even steps of depth close it
 * by even musical intervals, about. */
#define BS_LP_BITS           0x1200u
#define BS_LP_FROM           0x28u
#define BS_LP_TO             0xB0u

/* The echo at the end is dsp_echo's (when that mod is built too): MAIN sends it the delay
 * during the brake, bit 14 beside the effect keeps it on under the low-pass, and bit 7
 * beside the mute lets it ring on alone (mods/dsp_echo/cdj850/dsp_dspecho.s). */
#define BS_W0_HOLD           0x4000u                /* with WAH: stock ignores it */
#define BS_W0_TAIL           0x0080u                /* with the mute: stock ignores it */
#define BS_ECHO_WAIT_MS      46u                    /* the routine stays silent for 2048 frames + the delay */

#define BS_TRACK_MIN         32u                    /* player cycles (~0.4 s) before the mean counts */
#define BS_TRACK_MAX         (4 * 256)              /* 4 blocks off: a jump, start again */
#define BS_SETTLE_MS         100u                   /* landing to the first reading */
#define BS_TRIM_READS        12u                    /* one per player cycle */

enum { BS_IDLE, BS_BRAKE, BS_SPIN, BS_EXIT, BS_SYNC, BS_ABORT };

static volatile u8 bs_phase;
static u8 bs_rev_down, bs_rev_pulse;
static volatile u32 bs_t0;           /* 1 ms tick of the key */
static volatile u32 bs_t_rev;        /* tick the audio turned round */
static volatile u32 bs_spin_ms;
static u32 bs_end_ms;
static volatile u32 bs_peak;
static u32 bs_pos, bs_rem, bs_last;  /* shadow playhead */
static u32 bs_len;                   /* track length at the start: another track aborts */
static u32 bs_t_exit;
static s32 bs_mean;                  /* read pointer - shadow, 1/4096 block */
static u32 bs_mean_n;
static s32 bs_base;                  /* the same at the key, 1/256 block */
static s32 bs_sum;
static u32 bs_reads, bs_t_land;
static volatile u32 bs_echo_units;   /* the echo's delay, 4 frames each; 0: no echo */
static volatile u32 bs_echo_ms;      /* tick after the key it starts to record */
static u8 bs_echo_high;              /* the next brake command carries the high half */
static volatile u8 bs_muted;         /* mute commands sent, to BS_MUTE_SENDS */

/* evidence for tests */
volatile u32 backspin_starts;
volatile u32 backspin_lands;
volatile u32 backspin_misses;
volatile u32 backspin_aborts;
volatile u32 backspin_refused;
volatile u32 backspin_start_pos;     /* blocks */
volatile u32 backspin_low_pos;       /* where the spin turned back */
volatile u32 backspin_land_pos;      /* block the jump went to */
volatile u32 backspin_start_tick, backspin_rev_tick, backspin_exit_tick, backspin_land_tick, backspin_end_tick;
volatile s32 backspin_trim;          /* blocks the last landing was corrected by */
volatile u32 backspin_word1;         /* last speed sent */

int backspin_busy(void)
{
    return bs_phase != BS_IDLE;
}

/* jog_fx's ROLL and loop_roll own the loop: not from inside one. */
int loop_roll_busy(void) __attribute__((weak, noinline));
int loop_roll_busy(void)
{
    return 0;
}

/* 1 when the DSP has the echo routine (mods/dsp_echo). */
int dsp_echo_built(void) __attribute__((weak, noinline));
int dsp_echo_built(void)
{
    return 0;
}

/* Half a beat in units of 4 frames, halved until the DSP's 16380 frames hold it. */
u32 backspin_echo_units(u32 beat_ms)
{
    u32 u = beat_ms * 441u / 80u;

    while (u > 4095u)
        u = (u + 1u) / 2u;
    return u;
}

/* A beat at the tempo heard, 300..1000 ms (a half or double beat outside). */
u32 backspin_beat_ms(u32 tenths, s32 pitch)
{
    u32 mbpm;

    if (tenths == 0u)
        tenths = BS_BPM0;
    if (pitch < -10000)
        pitch = -10000;
    mbpm = tenths * (u32)(10000 + pitch) / 100u;
    if (mbpm < 20000u)
        mbpm = 20000u;
    while (mbpm < 60000u)
        mbpm *= 2u;
    while (mbpm > 200000u)
        mbpm /= 2u;
    return (60000000u + mbpm / 2u) / mbpm;
}

/* The speed backwards with `left` of `total` ms to go: peak * (x + x^2) / 2. */
u32 backspin_speed(u32 peak, u32 left, u32 total)
{
    u32 x, f, v;

    if (left >= total)
        return peak;
    x = left * 1024u / total;               /* 0..1023 */
    f = (x + x * x / 1024u) / 2u;
    v = (peak >> 10) * f;
    return v < BS_CREEP ? BS_CREEP : v;
}

/* Word 0's low-pass bits `el` of `total` ms into the spin. */
u32 backspin_lowpass(u32 el, u32 total)
{
    if (el > total)
        el = total;
    return BS_LP_BITS | (BS_LP_FROM + (BS_LP_TO - BS_LP_FROM) * el / total);
}

/* Blocks the spin runs back: 5/12 of peak * time (the area of the curve). */
static u32 bs_blocks(u32 peak, u32 ms)
{
    return (peak >> 12) * ms / (BS_ONE >> 12) * 5u / 12u * 525u / 1000u;
}

/* That much track behind the read pointer, in the ring? */
static int bs_have_behind(u32 pos, u32 blocks)
{
    u32 f = pos / C850_BLOCKS_PER_FRAME, n = (blocks + BS_MARGIN) / C850_BLOCKS_PER_FRAME + 1u;
    s32 s;

    if (n > BS_BEHIND_MAX || f < n)
        return 0;
    s = (s32)C850_RING_READ_INDEX - (s32)n;
    if (s < 0)
        s += (s32)C850_PCM_RING_SLOTS;
    return c850_ring_sector_to_frame(s) == f - n;
}

static int bs_playing(void)
{
    return C850_IS_USB_MODE == 1u && C850_PLAYER_STATE == C850_STATE_PLAYING;
}

/* Read pointer - shadow playhead, 1/256 block. */
static s32 bs_err(void)
{
    return (s32)(c850_read_pos() - bs_pos) * 256 - (s32)(bs_rem * 2u / 3125u);
}

static s32 bs_round(s32 v256)
{
    return v256 >= 0 ? (v256 + 128) / 256 : -((128 - v256) / 256);
}

/* Not spinning: keep the shadow beside plain forward play. */
static void bs_track(void)
{
    s32 e;

    if (!bs_playing() || C850_AUDIO_STATE != 3u || C850_AUDIO_REVERSE != 0u ||
        C850_SPEED_SUBSTATE != 0u || C850_LOOP_ACTIVE == 1u) {
        bs_mean_n = 0u;
        return;
    }
    if (bs_mean_n != 0u) {
        c850_slip_clock(&bs_pos, &bs_rem, &bs_last);
        e = bs_err();
        if (e < BS_TRACK_MAX && e > -BS_TRACK_MAX) {
            if (bs_mean_n < BS_TRACK_MIN) {
                bs_mean += (e * 16 - bs_mean) / (s32)(bs_mean_n + 1u);
                bs_mean_n++;
            } else {
                bs_mean += (e * 16 - bs_mean) / 32;
            }
            if (bs_mean > 4096) {        /* the two clocks drift: move the shadow along */
                bs_pos++;
                bs_mean -= 4096;
            } else if (bs_mean < -4096) {
                bs_pos--;
                bs_mean += 4096;
            }
            return;
        }
    }
    bs_pos = c850_read_pos();
    bs_rem = 0u;
    bs_last = C850_TICK_MS;
    bs_mean = 0;
    bs_mean_n = 1u;
}

static int bs_start(void)
{
    u32 pos, beat, peak;

    if (!bs_playing() || C850_AUDIO_STATE != 3u || C850_AUDIO_REVERSE != 0u ||
        C850_SPEED_SUBSTATE != 0u || C850_LOOP_ACTIVE == 1u || loop_roll_busy() ||
        (C850_JOG_MODE_VINYL == 1u && C850_JOG_TOUCHED == 1u) || c850_effective_pitch() <= -10000)
        return 0;
    pos = c850_read_pos();
    beat = backspin_beat_ms(C850_BPM_BASE_TENTHS, c850_effective_pitch());
    bs_spin_ms = beat * BS_BEATS;
    bs_end_ms = beat * (BS_BEATS + BS_GAP_BEATS);
    for (peak = BS_PEAK; !bs_have_behind(pos, bs_blocks(peak, bs_spin_ms)); peak -= BS_ONE)
        if (peak <= BS_PEAK_MIN)
            return 0;
    bs_peak = peak;
    bs_echo_high = 0u;
    bs_echo_units = dsp_echo_built() ? backspin_echo_units(beat) : 0u;
    bs_echo_ms = beat - bs_echo_units * 40u / 441u - BS_ECHO_WAIT_MS;   /* heard from the second beat on */
    if (bs_mean_n >= BS_TRACK_MIN) {
        c850_slip_clock(&bs_pos, &bs_rem, &bs_last);
        bs_base = bs_mean / 16;
    } else {                         /* just started or jumped: one reading */
        bs_pos = pos;
        bs_rem = 0u;
        bs_last = C850_TICK_MS;
        bs_base = 0;
    }
    bs_mean_n = 0u;
    bs_muted = 0u;
    bs_t0 = C850_TICK_MS;
    bs_len = C850_TRACK_LENGTH;
    backspin_start_pos = pos;
    backspin_start_tick = bs_t0;
    backspin_starts++;
    bs_phase = BS_BRAKE;             /* after the numbers the send hook reads */
    return 1;
}

static void backspin_key_filter(const u16 *k, const u16 *p, u16 *own)
{
    if (c850_ui_shift(k, p, own, C850_K0_REV)) {
        if (bs_phase == BS_IDLE && !bs_start()) {
            backspin_refused++;
            c850_ui_flash("NO SPIN");
        }
        return;
    }
    if (bs_phase != BS_IDLE && (k[0] & C850_K0_REV))
        own[0] |= C850_K0_REV;       /* the direction is the spin's until it is over */
}
C850_UI_KEY_FILTER(backspin_key_filter);

/* One REV press for the stock handlers, taken back at the next tick. */
static int bs_rev_press(void)
{
    if ((C850_K0_PREV & C850_K0_REV) || bs_rev_down)
        return 0;
    C850_K0 |= C850_K0_REV;
    if (!C850_KEY_EVENT) {
        C850_KEY_EVENT = 1u;
        bs_rev_pulse = 1u;
    }
    bs_rev_down = 1u;
    return 1;
}

static void bs_rev_unpress(void)
{
    if (!bs_rev_down)
        return;
    bs_rev_down = 0u;
    if (bs_rev_pulse) {
        bs_rev_pulse = 0u;
        C850_KEY_EVENT = 0u;
    }
    C850_K0 &= (u16)~C850_K0_REV;
}

static void bs_abort(void)
{
    backspin_aborts++;
    bs_phase = BS_ABORT;             /* sound and speed are stock again; turn forward when possible */
}

/* The jump, with IRQ7 masked as in loop_roll: 1 done, 0 not in the ring, -1 not yet. */
static int bs_land(void)
{
    u32 sr;
    int ok;

    if (C850_AUDIO_STATE != 3u || C850_AUDIO_REVERSE != 0u || C850_SPEED_SUBSTATE != 0u)
        return -1;
    sr = c850_irq_save();
    if (C850_AUDIO_REVERSE != 0u || !c850_ptr_aligned()) {
        c850_irq_restore(sr);
        return -1;
    }
    ok = c850_ring_jump(bs_pos + (u32)bs_round(bs_base));
    c850_irq_restore(sr);
    return ok;
}

/* In the silence, one reading per cycle; after the last one jump the difference. */
static void bs_trim(u32 now)
{
    u32 sr;
    s32 off;

    if (bs_reads >= BS_TRIM_READS || now - bs_t_land < BS_SETTLE_MS || C850_AUDIO_REVERSE != 0u ||
        C850_SPEED_SUBSTATE != 0u)
        return;
    bs_sum += bs_err();
    if (++bs_reads < BS_TRIM_READS)
        return;
    off = bs_round(bs_sum / (s32)BS_TRIM_READS - bs_base);
    if (off == 0)
        return;
    sr = c850_irq_save();
    if (c850_ptr_aligned() && c850_ring_jump(c850_read_pos() - (u32)off))
        backspin_trim = off;
    c850_irq_restore(sr);
}

/* Shared state tick (playertask, every player cycle, before the key handlers). */
static void backspin_tick(void)
{
    static u8 pressed;
    u32 now = C850_TICK_MS, el;
    int r;

    bs_rev_unpress();
    if (bs_phase == BS_IDLE) {
        pressed = 0u;
        bs_track();
        return;
    }
    if (C850_IS_USB_MODE != 1u || C850_TRACK_LENGTH != bs_len) {
        if (bs_phase != BS_ABORT)
            backspin_aborts++;
        bs_phase = BS_IDLE;
        return;
    }
    if (bs_phase == BS_ABORT) {      /* paused or cued in the spin: still set to reverse */
        if (C850_AUDIO_REVERSE == 0u && !bs_rev_down && !pressed)
            bs_phase = BS_IDLE;
        else if (bs_playing() && C850_AUDIO_REVERSE != 0u && (!pressed || now - bs_t_exit > BS_REV_TIMEOUT_MS)) {
            if (bs_rev_press()) {
                pressed = 1u;
                bs_t_exit = now;
            }
        } else if (C850_AUDIO_REVERSE == 0u) {
            bs_phase = BS_IDLE;
        }
        return;
    }
    if (!bs_playing()) {
        pressed = 0u;
        bs_abort();
        return;
    }
    c850_slip_clock(&bs_pos, &bs_rem, &bs_last);
    el = now - bs_t0;
    switch (bs_phase) {
    case BS_BRAKE:
        if (C850_AUDIO_REVERSE != 0u) {
            bs_t_rev = backspin_rev_tick = now;
            bs_phase = BS_SPIN;
            pressed = 0u;
        } else if (el < BS_BRAKE_MS) {
            break;                   /* slow down forwards first */
        } else if (!pressed) {
            pressed = (u8)bs_rev_press();
        } else if (el > BS_REV_TIMEOUT_MS) {
            pressed = 0u;
            bs_abort();
        }
        break;
    case BS_SPIN:
        if (el < bs_spin_ms)
            break;
        backspin_low_pos = c850_read_pos();
        backspin_exit_tick = bs_t_exit = now;
        bs_phase = BS_EXIT;          /* mute from the next command on, at the creep until it holds */
        pressed = (u8)bs_rev_press();
        break;
    case BS_EXIT:
        if (C850_AUDIO_REVERSE != 0u && !pressed)
            pressed = (u8)bs_rev_press();
        r = bs_muted >= BS_MUTE_SENDS ? bs_land() : -1;
        if (r > 0) {
            backspin_land_pos = bs_pos;
            backspin_land_tick = bs_t_land = now;
            backspin_trim = 0;
            bs_sum = 0;
            bs_reads = 0u;
            backspin_lands++;
            bs_phase = BS_SYNC;
        } else if (r == 0 || now - bs_t_exit > BS_LAND_TIMEOUT_MS) {
            backspin_misses++;
            c850_ui_flash("SPIN MISS");
            pressed = 0u;
            bs_phase = BS_ABORT;
        }
        break;
    default:                         /* BS_SYNC: in time again, silent until the beat */
        bs_trim(now);
        if (el >= bs_end_ms) {
            backspin_end_tick = now;
            bs_phase = BS_IDLE;
        }
        break;
    }
}
C850_UI_TICK_HOOK(backspin_tick);

/* c850_shi_send's first hook, before every runtime send (~9.3 ms). While the
 * spin has the sound, speed and flags are its own: the stock values are put
 * back after the builder copied them, unless the player wrote them meanwhile. */
int backspin_shi_send(u32 a, u32 b, u32 c, u32 d, u32 *r)
{
    u32 ph = bs_phase, now = C850_TICK_MS, el = now - bs_t0, w1, sr, old1;
    u16 w0, old0;

    if (ph == BS_IDLE || ph == BS_ABORT)
        return 0;
    old1 = C850_DSP_TARGET_SPEED;
    w1 = old1;
    w0 = C850_DSP_WORD0_FLAGS & C850_W0_REVERSE;
    if (ph == BS_BRAKE) {
        w1 = el >= BS_BRAKE_MS ? BS_CREEP : BS_ONE - (BS_ONE - BS_CREEP) / BS_BRAKE_MS * el;
        if (bs_echo_units != 0u) {   /* the delay, in dsp_echo's two halves */
            w0 |= (u16)(bs_echo_high ? 0xC0u | bs_echo_units >> 6 : 0x80u | (bs_echo_units & 63u));
            bs_echo_high = !bs_echo_high;
        }
    } else if (ph == BS_SPIN && el < bs_spin_ms) {
        u32 up = now - bs_t_rev;

        w1 = backspin_speed(bs_peak, bs_spin_ms - el, bs_spin_ms);
        if (up < BS_THROW_MS)
            w1 = BS_CREEP + (w1 - BS_CREEP) / BS_THROW_MS * up;
        w0 |= (u16)backspin_lowpass(el, bs_spin_ms);
        if (bs_echo_units != 0u && el >= bs_echo_ms)
            w0 |= BS_W0_HOLD;
    } else if (ph == BS_SYNC && el >= bs_end_ms) {
        return 0;                    /* the beat: stock again, not a player cycle later */
    } else {
        w0 |= C850_W0_VARIANT | C850_W0_MUTE;
        if (bs_echo_units != 0u)
            w0 |= BS_W0_TAIL;
        if (ph != BS_SYNC)
            w1 = bs_muted >= BS_MUTE_SENDS ? BS_ONE : BS_CREEP;
        if (bs_muted < BS_MUTE_SENDS) /* from SPIN on: a command can go out before the tick sees the end */
            bs_muted++;
    }
    backspin_word1 = w1;
    sr = c850_irq_save();
    old0 = C850_DSP_WORD0_FLAGS;
    old1 = C850_DSP_TARGET_SPEED;
    C850_DSP_WORD0_FLAGS = w0;
    C850_DSP_TARGET_SPEED = w1;
    c850_irq_restore(sr);
    *r = C850_FN(C850_DSP_BUILD_RUNTIME_SHI, u32, (u32, u32, u32, u32))(a, b, c, d);
    sr = c850_irq_save();
    if (C850_DSP_WORD0_FLAGS == w0)
        C850_DSP_WORD0_FLAGS = old0;
    if (C850_DSP_TARGET_SPEED == w1)
        C850_DSP_TARGET_SPEED = old1;
    c850_irq_restore(sr);
    return 1;
}
