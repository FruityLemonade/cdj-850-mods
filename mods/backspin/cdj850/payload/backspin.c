/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * backspin: one key makes the same backspin every time on CDJ-850 MAIN 1.13
 * (see ../patch.py and ../../README.md).
 *
 *   BEAT SELECT + REV   (USB, VINYL jog mode, playing) the record is thrown back at 3.5x,
 *                       holds that until 3/4 of a beat, runs down until the fourth and the deck stops: it is
 *                       paused where the record came to rest.
 *
 * How. The stock REV key turns the feeder round: it plays the PCM ring
 * backwards, one block per DSP request, and the DSP asks as fast as SHI word 1
 * (the speed) makes it. So the spin is a REV press given by the mod and a speed
 * of its own in every DSP command while it lasts. At the end the output is
 * muted, a second REV press turns the deck forward again (almost standing
 * still, so the place is kept) and a PLAY press pauses it.
 *
 *   ms after the key   0 ............... 4 beats ...........
 *   heard              brake, spin back  nothing, or the echo dying away
 *   speed              3.5x to 3/4 beat, then down
 *   low-pass           off   as the speed off (muted)
 *   echo               off   3rd beat    rings on
 *   phase              BRAKE  SPIN       EXIT, STOP, TAIL     IDLE
 *   deck               playing           paused
 *
 * The mute stays on in the pause until the echo has died away, or the deck is
 * used (PLAY, CUE, a touch, a search, a change to CDJ jog mode).
 *
 * The low-pass is the DSP's own WAH, turned on while the record stands still and off
 * under the mute. The echo needs the dsp_echo mod; without it the stop is silent.
 * Integer only (no FPU).
 */
#include "c850.h"
#include "c850_ui.h"

#define BS_ONE               0x080000u              /* 1.0x in SHI word 1 */
#define BS_PEAK              (7u * BS_ONE / 2u)     /* held: clean at 3.5x, breaks now and then at 4x, often at 5x [emu] */
#define BS_PEAK_STEP         (BS_ONE / 2u)
#define BS_PEAK_MIN          (2u * BS_ONE)          /* less than this is no backspin */
#define BS_CREEP             (BS_ONE / 16u)         /* never 0: the feeder must keep turning */
#define BS_BRAKE_MS          40u                    /* 1x down to the creep, forward */
#define BS_THROW_MS          40u                    /* the creep up to the peak, backwards */
#define BS_BEATS             4u                     /* halved when there is too little track behind */
#define BS_HOLD_BEATS(beat)  ((beat) * 3u / 4u)     /* from the key at full speed, then it runs down */
#define BS_ECHO_FEEDBACK     40u                    /* 1/64, in the spin: low, so the peaks do not clip */
#define BS_TAIL_FEEDBACK     54u                    /* in the pause: each repeat 0.84 of the last */
#define BS_TAIL_SENDS        4u                     /* the command of the pause that carries it */
#define BS_TAIL_BEATS        24u                    /* 48 repeats of the echo: 70 dB down */
#define BS_BPM0              1300u                  /* tenths, without a BPM (as ROLL and the echo) */
#define BS_REV_TIMEOUT_MS    500u                   /* the stock reverse did not start */
#define BS_STOP_TIMEOUT_MS   1000u                  /* the deck did not pause */
#define BS_PARK_MS           300u                   /* paused this long: the position is steady */
#define BS_MUTE_SENDS        2u                     /* the DSP leaves the effect on the first, mutes on the second */
#define BS_MARGIN            (75u * C850_BLOCKS_PER_FRAME)  /* 1 s of track kept in hand */
#define BS_BEHIND_MAX        990u                   /* sectors behind the pointer the ring keeps (~1000) */

/* The DSP's WAH turned backwards (sign bit) is a low-pass: -3 dB at 8.4 kHz at depth
 * 0x28, 5.3 at 0x40, 3.2 at 0x60, 1.6 at 0x80, 1.45 at 0x88 [bench]. It takes away the
 * shrill highs of the fast throw, so it starts low and opens as the record slows down. */
#define BS_LP_BITS           0x1200u
#define BS_LP_FROM           0x86u                  /* 1.5 kHz */
#define BS_LP_TO             0x28u

/* The echo at the end is dsp_echo's (when that mod is built too): MAIN sends it the delay
 * during the brake, bit 14 beside the effect keeps it on under the low-pass, and bit 7
 * beside the mute lets it ring on alone (mods/dsp_echo/cdj850/dsp_dspecho.s). */
#define BS_W0_HOLD           0x4000u                /* with WAH: stock ignores it */
#define BS_W0_TAIL           0x0080u                /* with the mute: stock ignores it */
#define BS_ECHO_WAIT_MS      46u                    /* the routine stays silent for 2048 frames + the delay */

enum { BS_IDLE, BS_BRAKE, BS_SPIN, BS_EXIT, BS_STOP, BS_TAIL, BS_ABORT };

static volatile u8 bs_phase;
static u16 bs_key_down;              /* the K0 bit pressed for the stock handlers */
static u8 bs_key_pulse;
static volatile u32 bs_t0;           /* 1 ms tick of the key */
static volatile u32 bs_t_rev;        /* tick the audio turned round */
static volatile u32 bs_spin_ms;
static volatile u32 bs_hold_ms;      /* of these, at full speed */
static u32 bs_tail_ms;
static volatile u32 bs_peak;
static u32 bs_len;                   /* track length at the start: another track aborts */
static u32 bs_t_exit, bs_t_stop;
static u32 bs_park;                  /* play frame in the pause */
static u8 bs_parked;
static volatile u32 bs_echo_units;   /* the echo's delay, 4 frames each; 0: no echo */
static volatile u32 bs_echo_ms;      /* tick after the key it starts to record */
static u8 bs_tail_sends;             /* commands sent in the pause, to BS_TAIL_SENDS */
static u8 bs_echo_step;              /* what the next brake command carries of dsp_echo's three values */
static volatile u8 bs_muted;         /* mute commands sent, to BS_MUTE_SENDS */

/* evidence for tests */
volatile u32 backspin_starts;
volatile u32 backspin_stops;
volatile u32 backspin_aborts;
volatile u32 backspin_refused;
volatile u32 backspin_start_pos;     /* blocks */
volatile u32 backspin_low_pos;       /* where the spin turned back */
volatile u32 backspin_stop_pos;      /* where the deck was paused */
volatile u32 backspin_start_tick, backspin_rev_tick, backspin_exit_tick, backspin_stop_tick, backspin_end_tick;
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

/* Word 0's low-pass bits `el` of `total` ms into the run-down. */
u32 backspin_lowpass(u32 el, u32 total)
{
    if (el > total)
        el = total;
    return BS_LP_BITS | (BS_LP_FROM - (BS_LP_FROM - BS_LP_TO) * el / total);
}

/* Blocks the spin runs back: peak * the hold, then 5/12 of peak * time (the area of the curve). */
static u32 bs_blocks(u32 peak, u32 hold, u32 ms)
{
    return (peak >> 12) * (hold + (ms - hold) * 5u / 12u) / (BS_ONE >> 12) * 525u / 1000u;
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

static int bs_start(void)
{
    u32 pos, beat, hold, beats = BS_BEATS, peak = BS_PEAK;

    if (!bs_playing() || C850_AUDIO_STATE != 3u || C850_AUDIO_REVERSE != 0u ||
        C850_SPEED_SUBSTATE != 0u || C850_LOOP_ACTIVE == 1u || loop_roll_busy() ||
        C850_JOG_TOUCHED == 1u || c850_effective_pitch() <= -10000)
        return 0;
    pos = c850_read_pos();
    beat = backspin_beat_ms(C850_BPM_BASE_TENTHS, c850_effective_pitch());
    hold = BS_HOLD_BEATS(beat);
    bs_tail_ms = beat * BS_TAIL_BEATS;
    while (!bs_have_behind(pos, bs_blocks(peak, hold, beat * beats))) {   /* slower, then shorter */
        if (peak > BS_PEAK_MIN)
            peak -= BS_PEAK_STEP;
        else if (beats == BS_BEATS) {
            beats /= 2u;
            peak = BS_PEAK;
        } else
            return 0;
    }
    bs_spin_ms = beat * beats;
    bs_hold_ms = hold;
    bs_peak = peak;
    bs_echo_step = 0u;
    bs_tail_sends = 0u;
    bs_echo_units = dsp_echo_built() ? backspin_echo_units(beat) : 0u;
    bs_echo_ms = bs_spin_ms / 2u - bs_echo_units * 40u / 441u - BS_ECHO_WAIT_MS;   /* heard from half way on */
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
    /* CDJ jog mode: the two keys are dsp_echo's, or stock's */
    if (C850_JOG_MODE_VINYL == 1u && c850_ui_shift(k, p, own, C850_K0_REV)) {
        if (bs_phase == BS_IDLE && !bs_start()) {
            backspin_refused++;
            c850_ui_flash("NO SPIN");
        }
        return;
    }
    if (bs_phase != BS_IDLE && bs_phase != BS_TAIL && (k[0] & C850_K0_REV))
        own[0] |= C850_K0_REV;       /* the direction is the spin's until it is over */
}
C850_UI_KEY_FILTER(backspin_key_filter);

/* One key press for the stock handlers, taken back at the next tick. */
static int bs_press(u16 key)
{
    if ((C850_K0_PREV & key) || bs_key_down)
        return 0;
    C850_K0 |= key;
    if (!C850_KEY_EVENT) {
        C850_KEY_EVENT = 1u;
        bs_key_pulse = 1u;
    }
    bs_key_down = key;
    return 1;
}

static void bs_unpress(void)
{
    if (!bs_key_down)
        return;
    if (bs_key_pulse) {
        bs_key_pulse = 0u;
        C850_KEY_EVENT = 0u;
    }
    C850_K0 &= (u16)~bs_key_down;
    bs_key_down = 0u;
}

static void bs_abort(void)
{
    backspin_aborts++;
    bs_phase = BS_ABORT;             /* sound and speed are stock again; turn forward when possible */
}

/* Paused at the end of the spin: is the deck in use again, or all quiet? */
static int bs_tail_over(u32 now)
{
    if (C850_PLAYER_STATE != C850_STATE_PAUSED_CDJ || C850_JOG_MODE_VINYL != 1u || C850_JOG_TOUCHED == 1u)
        return 1;
    if (now - bs_t_stop >= BS_PARK_MS) {
        if (!bs_parked) {
            bs_parked = 1u;
            bs_park = C850_PLAY_FRAME;
        } else if (C850_PLAY_FRAME != bs_park) {
            return 1;                /* a search or the jog moved it */
        }
    }
    return now - bs_t_stop >= bs_tail_ms;
}

/* Shared state tick (playertask, every player cycle, before the key handlers). */
static void backspin_tick(void)
{
    static u8 pressed;
    u32 now = C850_TICK_MS, el;

    bs_unpress();
    if (bs_phase == BS_IDLE) {
        pressed = 0u;
        return;
    }
    if (C850_IS_USB_MODE != 1u || C850_TRACK_LENGTH != bs_len) {
        if (bs_phase != BS_ABORT)
            backspin_aborts++;
        bs_phase = BS_IDLE;
        return;
    }
    if (bs_phase == BS_ABORT) {      /* paused or cued in the spin: still set to reverse */
        if (C850_AUDIO_REVERSE == 0u && !bs_key_down && !pressed)
            bs_phase = BS_IDLE;
        else if (bs_playing() && C850_AUDIO_REVERSE != 0u && (!pressed || now - bs_t_exit > BS_REV_TIMEOUT_MS)) {
            if (bs_press(C850_K0_REV)) {
                pressed = 1u;
                bs_t_exit = now;
            }
        } else if (C850_AUDIO_REVERSE == 0u) {
            bs_phase = BS_IDLE;
        }
        return;
    }
    if (bs_phase == BS_TAIL) {
        if (bs_tail_over(now)) {
            backspin_end_tick = now;
            bs_phase = BS_IDLE;
        }
        return;
    }
    if (bs_phase == BS_STOP && C850_PLAYER_STATE == C850_STATE_PAUSED_CDJ) {
        pressed = 0u;
        bs_parked = 0u;
        backspin_stop_pos = c850_read_pos();
        backspin_stop_tick = bs_t_stop = now;
        backspin_stops++;
        bs_phase = BS_TAIL;
        return;
    }
    if (!bs_playing()) {
        pressed = 0u;
        bs_abort();
        return;
    }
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
            pressed = (u8)bs_press(C850_K0_REV);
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
        pressed = (u8)bs_press(C850_K0_REV);
        break;
    case BS_EXIT:
        if (C850_AUDIO_REVERSE != 0u && !pressed)
            pressed = (u8)bs_press(C850_K0_REV);
        if (C850_AUDIO_REVERSE == 0u && C850_SPEED_SUBSTATE == 0u && bs_muted >= BS_MUTE_SENDS &&
            !bs_key_down && bs_press(C850_K0_PLAY)) {
            bs_phase = BS_STOP;      /* forward and silent: pause */
        } else if (now - bs_t_exit > BS_STOP_TIMEOUT_MS) {
            pressed = 0u;
            bs_abort();
        }
        break;
    default:                         /* BS_STOP: the PLAY press is on its way */
        if (now - bs_t_exit > BS_STOP_TIMEOUT_MS) {
            pressed = 0u;
            bs_abort();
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

    if (ph == BS_IDLE || ph == BS_ABORT ||
        (ph == BS_TAIL && C850_PLAYER_STATE != C850_STATE_PAUSED_CDJ))    /* PLAY, CUE: stock at once */
        return 0;
    old1 = C850_DSP_TARGET_SPEED;
    w1 = old1;
    w0 = C850_DSP_WORD0_FLAGS & C850_W0_REVERSE;
    if (ph == BS_BRAKE) {
        w1 = el >= BS_BRAKE_MS ? BS_CREEP : BS_ONE - (BS_ONE - BS_CREEP) / BS_BRAKE_MS * el;
        if (bs_echo_units != 0u) {   /* the delay in two halves, and the feedback */
            w0 |= (u16)(bs_echo_step == 0u ? 0x80u | (bs_echo_units & 63u) :
                        bs_echo_step == 1u ? 0xC0u | bs_echo_units >> 6 : 0x40u | BS_ECHO_FEEDBACK);
            bs_echo_step = bs_echo_step == 2u ? 0u : bs_echo_step + 1u;
        }
    } else if (ph == BS_SPIN && el < bs_spin_ms) {
        u32 up = now - bs_t_rev;

        w1 = backspin_speed(bs_peak, bs_spin_ms - el, bs_spin_ms - bs_hold_ms);
        if (up < BS_THROW_MS)
            w1 = BS_CREEP + (w1 - BS_CREEP) / BS_THROW_MS * up;
        w0 |= (u16)backspin_lowpass(el > bs_hold_ms ? el - bs_hold_ms : 0u, bs_spin_ms - bs_hold_ms);
        if (bs_echo_units != 0u && el >= bs_echo_ms)
            w0 |= BS_W0_HOLD;
    } else if (ph == BS_TAIL && bs_echo_units != 0u && bs_tail_sends < BS_TAIL_SENDS &&
               ++bs_tail_sends == BS_TAIL_SENDS) {
        w0 |= 0x40u | BS_TAIL_FEEDBACK;     /* no room for it beside the mute; the paused deck is silent */
    } else {
        w0 |= C850_W0_VARIANT | C850_W0_MUTE;
        if (bs_echo_units != 0u)
            w0 |= BS_W0_TAIL;
        if (ph != BS_TAIL)
            w1 = BS_CREEP;           /* the place is kept */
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
