/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * control_sync: direct CDJ-850 deck-to-deck sync over the CONTROL mini-jack
 * (JA2002, 3.5 mm mono TS cable + shared RCA/mixer ground return).
 *
 * Hooks tick_1ms pool 0x0C0B9300 (player_tick_1ms 0x0C0D6844). While UTILITY
 * CONTROL SYNC is ON, csync_tick_1ms runs the 1 ms TX/RX pulse state machine
 * on PF13 (CONTO) / PF15 (CONTI1), zeroes the seven stock CONTROL-jack RAM
 * bytes (0x0C1E1084, 0x0C1E1085, 0x0CE6D0F8, 0x0CE6D0F9, 0x0CE6D122,
 * 0x0CE6D123, 0x0CE6C9D0), and always tail-calls stock 0x0C0D6844 so all
 * unrelated 1 ms timers keep running.
 */
#include "c850_ui.h"
#include "c850_sync.h"
#include "control_sync.h"

#define CSYNC_EV_CAP        8u
#define CSYNC_EV_MASK       (CSYNC_EV_CAP - 1u)
#define CSYNC_WIN_MAX       8u
#define CSYNC_STEADY_TOL_X16 48u   /* 3.0 ms in 1/16 ms units (pitch-fader reset threshold) */
#define DSP_SPEED_ONE       0x080000u
#define DSP_SPEED_MASK      0x3FFFFFu
#define DSP_SPEED_SCALE     4096u      /* DSP_SPEED_ONE >> 7 */

enum {
    RX_IDLE            = 0,
    RX_ACTIVE          = 1,
    RX_BLANK_WAIT_HIGH = 2,
    RX_FAULT_LOW       = 3,
};

struct csync_event {
    u32 t_ms;
    u8 kind;
    u8 pad[3];
};

/* Public / test-inspectable state (all csync_* prefixed). */
volatile u32 csync_role;
volatile u32 csync_tx_beats;
volatile u32 csync_rx_beats;
volatile u32 csync_rx_downbeats;
volatile u32 csync_rx_stops;
volatile u32 csync_rx_claims;
volatile u32 csync_rx_collisions;
volatile u32 csync_rx_faults;
volatile u32 csync_tx_deadlines;
volatile u32 csync_peer_period_ms;
volatile u32 csync_peer_period_x16;
volatile u32 csync_peer_bpm_x25;
volatile u32 csync_idle_high_ms;
volatile u32 csync_revision;

/* Public pulse-width & RC-rise telemetry (bench testing via UTILITY CONTROL DIAG). */
volatile u32 csync_tel_tx_rise_last;
volatile u32 csync_tel_tx_rise_max;
volatile u32 csync_tel_tx_rise_cnt;
volatile u32 csync_tel_rx_last_w;
volatile u32 csync_tel_beat_min;
volatile u32 csync_tel_beat_max;
volatile u32 csync_tel_db_min;
volatile u32 csync_tel_db_max;
volatile u32 csync_tel_stop_w;
volatile u32 csync_tel_claim_w;
volatile u32 csync_tel_rx_unclass;
volatile u32 csync_tel_rx_unclass_w;
volatile u32 csync_tel_tx_bpm100;
volatile u32 csync_tel_tx_period_ms;

/* ISR <-> playertask shared state. */
static volatile u8 csync_isr_enabled;
static volatile u8 csync_tx_due_valid;
static volatile u8 csync_tx_due_ms_len;
static volatile u32 csync_tx_due_ms;
static volatile u32 csync_tx_last_fire_ms;
static volatile u32 csync_tx_cmd_ms;
static volatile u8 csync_tx_driving;
static volatile u32 csync_rx_head;
static volatile u32 csync_rx_tail;
static volatile struct csync_event csync_rx_ring[CSYNC_EV_CAP];

/* ISR-private state. */
static u8 isr_was_enabled;
static u8 rx_state;
static u8 rx_low_cnt;
static u8 rx_high_cnt;
static u8 rx_from_tx;
static u32 rx_fall_ms;
static u32 tx_rel_ms;
static u32 tx_rem_ms;

/* playertask-private state. */
static u8 pt_was_util_on;
static u8 pt_stop_flush;
static u8 pt_claim_pending;
static u8 pt_beat_count;
static u8 pt_last_beat_in_bar;
static u8 pt_win_len;
static u32 pt_beat_t[CSYNC_WIN_MAX + 1u];
static u32 pt_last_beat_ms;
static u32 pt_pending_dt;
static u32 pt_holdoff_until;
static u32 pt_last_synth_ms;

static void csync_pf13_set(int on)
{
    u32 sr = c850_irq_save();
    u16 v = C850_PFDRL_SHADOW;

    if (on)
        v = (u16)(v | C850_PF_CONTO_BIT);
    else
        v = (u16)(v & (u16)~C850_PF_CONTO_BIT);
    C850_PFDRL_SHADOW = v;
    C850_PFDRL = v;
    c850_irq_restore(sr);
}

static void csync_clear_stock_control(void)
{
    C850_CONT1_DEBOUNCE_CNT = 0u;
    C850_CONT2_DEBOUNCE_CNT = 0u;
    C850_CONT1_DEBOUNCE_ARMED = 0u;
    C850_CONT2_DEBOUNCE_ARMED = 0u;
    C850_CONT1_PLAY_REQ = 0u;
    C850_CONT2_CUE_REQ = 0u;
    C850_RELAY_PLAY_TX_MS = 0u;
}

static void csync_isr_reset(void)
{
    csync_tx_driving = 0u;
    tx_rem_ms = 0u;
    rx_state = RX_IDLE;
    rx_low_cnt = 0u;
    rx_high_cnt = 0u;
    rx_from_tx = 0u;
    rx_fall_ms = 0u;
    tx_rel_ms = 0u;
    csync_idle_high_ms = 0u;
}

static void csync_tel_record_tx_rise(u32 rise)
{
    csync_tel_tx_rise_last = rise;
    if (csync_tel_tx_rise_cnt == 0u || rise > csync_tel_tx_rise_max)
        csync_tel_tx_rise_max = rise;
    csync_tel_tx_rise_cnt++;
}

static void csync_tel_reset(void)
{
    u32 sr = c850_irq_save();

    csync_tel_tx_rise_last = 0u;
    csync_tel_tx_rise_max = 0u;
    csync_tel_tx_rise_cnt = 0u;
    csync_tel_rx_last_w = 0u;
    csync_tel_beat_min = 0u;
    csync_tel_beat_max = 0u;
    csync_tel_db_min = 0u;
    csync_tel_db_max = 0u;
    csync_tel_stop_w = 0u;
    csync_tel_claim_w = 0u;
    csync_tel_rx_unclass = 0u;
    csync_tel_rx_unclass_w = 0u;
    csync_tel_tx_bpm100 = 0u;
    csync_tel_tx_period_ms = 0u;
    csync_rx_beats = 0u;
    csync_rx_downbeats = 0u;
    csync_rx_stops = 0u;
    csync_rx_claims = 0u;
    csync_rx_collisions = 0u;
    csync_rx_faults = 0u;
    c850_irq_restore(sr);
}

static void csync_push_event(u8 kind, u32 t_ms)
{
    u32 head = csync_rx_head;
    u32 next = (head + 1u) & CSYNC_EV_MASK;

    if (next == csync_rx_tail)
        return;
    csync_rx_ring[head].t_ms = t_ms;
    csync_rx_ring[head].kind = kind;
    csync_rx_head = next;
}

static void csync_classify_pulse(u32 width, u32 t_fall, int from_tx)
{
    if (!from_tx)
        csync_tel_rx_last_w = width;
    if (width > CSYNC_RX_CLAIM_MAX) {
        csync_rx_faults++;
        csync_push_event(CSYNC_EV_FAULT, t_fall);
        return;
    }
    if (width >= CSYNC_RX_CLAIM_MIN) {
        csync_tx_due_valid = 0u;
        csync_rx_claims++;
        csync_tel_claim_w = width;
        csync_tel_rx_last_w = width;
        csync_push_event(CSYNC_EV_CLAIM, t_fall);
        return;
    }
    if (from_tx) {
        csync_tel_record_tx_rise(width);
        if (width > CSYNC_RX_BEAT_MAX) {
            csync_tx_due_valid = 0u;
            csync_rx_collisions++;
            csync_push_event(CSYNC_EV_COLLISION, t_fall);
        }
        return;
    }
    if (width >= CSYNC_RX_STOP_MIN && width <= CSYNC_RX_STOP_MAX) {
        csync_rx_stops++;
        csync_tel_stop_w = width;
        csync_push_event(CSYNC_EV_STOP, t_fall);
    } else if (width >= CSYNC_RX_DOWNBEAT_MIN && width <= CSYNC_RX_DOWNBEAT_MAX) {
        csync_rx_downbeats++;
        if (csync_tel_db_min == 0u || width < csync_tel_db_min)
            csync_tel_db_min = width;
        if (width > csync_tel_db_max)
            csync_tel_db_max = width;
        csync_push_event(CSYNC_EV_DOWNBEAT, t_fall);
    } else if (width >= CSYNC_RX_BEAT_MIN && width <= CSYNC_RX_BEAT_MAX) {
        csync_rx_beats++;
        if (csync_tel_beat_min == 0u || width < csync_tel_beat_min)
            csync_tel_beat_min = width;
        if (width > csync_tel_beat_max)
            csync_tel_beat_max = width;
        csync_push_event(CSYNC_EV_BEAT, t_fall);
    } else {
        csync_tel_rx_unclass++;
        csync_tel_rx_unclass_w = width;
    }
}

static void csync_isr_step(u32 now)
{
    u32 raw_low = (C850_PFPRL & C850_PF_CONTI1_BIT) == 0u;
    u32 cmd = csync_tx_cmd_ms;

    if (cmd != 0u) {
        csync_tx_cmd_ms = 0u;
        if (csync_tx_driving) {
            if (tx_rem_ms + 1u < cmd)
                tx_rem_ms = cmd - 1u;
        } else {
            csync_tx_driving = 1u;
            tx_rem_ms = cmd - 1u;
        }
        rx_state = RX_IDLE;
        rx_low_cnt = 0u;
        rx_high_cnt = 0u;
        rx_from_tx = 0u;
        csync_idle_high_ms = 0u;
        csync_pf13_set(1);
        return;
    }

    if (csync_tx_driving) {
        csync_idle_high_ms = 0u;
        if (tx_rem_ms > 0u) {
            tx_rem_ms--;
            return;
        }
        csync_tx_driving = 0u;
        csync_pf13_set(0);
        rx_state = RX_BLANK_WAIT_HIGH;
        tx_rel_ms = now;
        rx_high_cnt = 0u;
        rx_low_cnt = 0u;
        rx_from_tx = 0u;
        return;
    }

    if (rx_state == RX_BLANK_WAIT_HIGH) {
        csync_idle_high_ms = 0u;
        if (!raw_low) {
            if (++rx_high_cnt >= 2u) {
                csync_tel_record_tx_rise((now - 1u) - tx_rel_ms);
                rx_state = RX_IDLE;
                rx_high_cnt = 0u;
                rx_low_cnt = 0u;
            }
            return;
        }
        rx_high_cnt = 0u;
        if (now - tx_rel_ms >= CSYNC_BLANK_EXT_MS) {
            rx_state = RX_ACTIVE;
            rx_fall_ms = tx_rel_ms;
            rx_from_tx = 1u;
        }
        return;
    }

    if (rx_state == RX_FAULT_LOW) {
        csync_idle_high_ms = 0u;
        if (!raw_low) {
            if (++rx_high_cnt >= 2u) {
                rx_state = RX_IDLE;
                rx_high_cnt = 0u;
                rx_low_cnt = 0u;
            }
        } else {
            rx_high_cnt = 0u;
        }
        return;
    }

    if (rx_state == RX_ACTIVE) {
        csync_idle_high_ms = 0u;
        if (!raw_low) {
            if (++rx_high_cnt >= 2u) {
                u32 t_rise = now - 1u;
                u32 width = t_rise - rx_fall_ms;
                u32 t_fall = rx_fall_ms;
                int from_tx = rx_from_tx;

                rx_state = RX_IDLE;
                rx_high_cnt = 0u;
                rx_low_cnt = 0u;
                rx_from_tx = 0u;
                csync_classify_pulse(width, t_fall, from_tx);
            }
        } else {
            rx_high_cnt = 0u;
            if (now - rx_fall_ms > CSYNC_RX_CLAIM_MAX) {
                csync_tel_rx_last_w = now - rx_fall_ms;
                rx_state = RX_FAULT_LOW;
                rx_high_cnt = 0u;
                rx_low_cnt = 0u;
                rx_from_tx = 0u;
                csync_rx_faults++;
                csync_push_event(CSYNC_EV_FAULT, rx_fall_ms);
            }
        }
        return;
    }

    /* RX_IDLE */
    if (raw_low) {
        csync_idle_high_ms = 0u;
        rx_high_cnt = 0u;
        if (++rx_low_cnt >= 2u) {
            rx_state = RX_ACTIVE;
            rx_fall_ms = now - 1u;
            rx_low_cnt = 0u;
            rx_high_cnt = 0u;
            rx_from_tx = 0u;
        }
        return;
    }

    rx_low_cnt = 0u;
    if (csync_idle_high_ms < 60000u)
        csync_idle_high_ms++;

    if (csync_tx_due_valid) {
        s32 late = (s32)(now - csync_tx_due_ms);
        if (late >= 0) {
            if (late > 80) {
                csync_tx_due_valid = 0u;
            } else {
                u32 len = csync_tx_due_ms_len;
                csync_tx_due_valid = 0u;
                csync_tx_last_fire_ms = now;
                csync_tx_driving = 1u;
                tx_rem_ms = len > 0u ? len - 1u : 0u;
                csync_tx_beats++;
                csync_idle_high_ms = 0u;
                csync_pf13_set(1);
            }
        }
    }
}

/* Pool 0x0C0B9300 (tick_1ms -> player_tick_1ms 0x0C0D6844). */
void csync_tick_1ms(void)
{
    if (csync_isr_enabled) {
        isr_was_enabled = 1u;
        csync_isr_step(C850_TICK_MS);
        csync_clear_stock_control();
    } else if (isr_was_enabled) {
        isr_was_enabled = 0u;
        csync_pf13_set(0);
        csync_clear_stock_control();
        csync_isr_reset();
    }
    c850_player_tick_1ms();
}

static void csync_tx_cmd(u32 ms, int clear_due)
{
    u32 sr = c850_irq_save();

    if (clear_due)
        csync_tx_due_valid = 0u;
    csync_tx_cmd_ms = ms;
    c850_irq_restore(sr);
}

static void csync_clear_tx_due(void)
{
    u32 sr = c850_irq_save();

    csync_tx_due_valid = 0u;
    c850_irq_restore(sr);
}

static void csync_clear_follower(void)
{
    u32 sr = c850_irq_save();

    csync_peer_period_ms = 0u;
    csync_peer_period_x16 = 0u;
    csync_peer_bpm_x25 = 0u;
    c850_irq_restore(sr);
    pt_beat_count = 0u;
    pt_last_beat_in_bar = 0u;
    pt_win_len = 0u;
    pt_pending_dt = 0u;
}

static void csync_reset_all(void)
{
    u32 sr;

    csync_clear_tx_due();
    csync_clear_follower();
    sr = c850_irq_save();
    csync_role = CSYNC_ROLE_LISTENING;
    csync_tx_beats = 0u;
    csync_tel_tx_bpm100 = 0u;
    csync_tel_tx_period_ms = 0u;
    c850_irq_restore(sr);
    pt_last_synth_ms = 0u;
}

static u32 csync_mix32(u32 x)
{
    x ^= x >> 16;
    x *= 0x7FEB352Du;
    x ^= x >> 15;
    x *= 0x846CA68Bu;
    x ^= x >> 16;
    return x;
}

static u32 csync_jitter_ms(u32 now)
{
    return 250u + (csync_mix32(now ^ C850_PLAY_FRAME ^ C850_PCM_READ_PTR) & 0xFFu);
}

static u32 csync_abs_diff(u32 a, u32 b)
{
    return a > b ? a - b : b - a;
}

static u32 csync_stale_timeout(u32 period_ms)
{
    u32 twice = period_ms * 2u;

    return twice > CSYNC_STALE_MIN_MS ? twice : CSYNC_STALE_MIN_MS;
}

static int csync_transport_playing(u8 state)
{
    return (state == C850_STATE_PLAYING || state == C850_STATE_LOOPING) &&
           C850_AUDIO_STATE == 3u;
}

static int csync_playing_gridded(void)
{
    return C850_SOURCE_INDEX == 2u && C850_IS_USB_MODE == 1u &&
           csync_transport_playing(C850_PLAYER_STATE) &&
           usbb_grid_bpm100() != 0u;
}

static void csync_enter_master(u32 now)
{
    u32 sr;

    csync_clear_follower();
    sr = c850_irq_save();
    csync_role = CSYNC_ROLE_MASTER;
    csync_tx_beats = 0u;
    csync_revision ^= 1u;
    csync_tx_last_fire_ms = now - 1000u;
    c850_irq_restore(sr);
    pt_last_synth_ms = now;
}

static void csync_enter_listening(u32 now, int emit_stop)
{
    u32 sr;

    if (emit_stop)
        csync_tx_cmd(CSYNC_TX_STOP_MS, 1);
    else
        csync_clear_tx_due();
    csync_clear_follower();
    sr = c850_irq_save();
    csync_role = CSYNC_ROLE_LISTENING;
    csync_tx_beats = 0u;
    csync_revision ^= 1u;
    csync_tel_tx_bpm100 = 0u;
    csync_tel_tx_period_ms = 0u;
    pt_last_beat_ms = now;
    c850_irq_restore(sr);
}

static void csync_set_deadline(u32 now, u32 due_ms, u8 len_ms)
{
    u32 sr = c850_irq_save();

    if (csync_tx_due_valid && csync_tx_due_ms_len == len_ms &&
        csync_abs_diff(due_ms, csync_tx_due_ms) <= 2u) {
        c850_irq_restore(sr);
        return;
    }
    if ((s32)(due_ms - now) < 20 && (u32)(now - csync_tx_last_fire_ms) < 80u) {
        c850_irq_restore(sr);
        return;
    }
    csync_tx_due_ms = due_ms;
    csync_tx_due_ms_len = len_ms;
    csync_tx_due_valid = 1u;
    csync_tx_deadlines++;
    c850_irq_restore(sr);
}

static void csync_update_tx_deadline(u32 now)
{
    u32 sr, s, ptr, base, pos, speed, speed_s, cur_ms;
    u32 next_ms = 0u, dur_ms = 0u, delta_ms, real_ms;
    int is_downbeat = 0, have_next, loop_on;

    if (C850_AUDIO_REVERSE != 0u || C850_SPEED_SUBSTATE != 0u) {
        csync_clear_tx_due();
        return;
    }
    sr = c850_irq_save();
    s = (u32)C850_RING_READ_INDEX;
    ptr = C850_PCM_READ_PTR;
    base = C850_PCM_RING_BASE + s * C850_PCM_SECTOR_BYTES;
    if (s >= C850_PCM_RING_SLOTS || ptr < base || ptr >= base + C850_PCM_SECTOR_BYTES) {
        c850_irq_restore(sr);
        csync_clear_tx_due();
        return;
    }
    pos = c850_read_pos();
    speed = C850_DSP_TARGET_SPEED & DSP_SPEED_MASK;
    c850_irq_restore(sr);
    if (pos >= 0x10000000u) {
        csync_clear_tx_due();
        return;
    }

    speed_s = speed >> 7;
    if (speed_s < 256u) {
        csync_clear_tx_due();
        return;
    }
    cur_ms = (pos / 21u) * 40u + ((pos % 21u) * 40u + 10u) / 21u;
    have_next = c850_grid_next_beat(cur_ms, &next_ms, &is_downbeat, &dur_ms);
    loop_on = C850_AUDIO_LOOP_PLAYING != 0u && C850_LOOP_OUT_FRAME > C850_LOOP_IN_FRAME;

    if (loop_on) {
        u32 loop_in_ms = C850_LOOP_IN_FRAME * 40u / 3u;
        u32 loop_out_ms = C850_LOOP_OUT_FRAME * 40u / 3u;
        u32 loop_len = loop_out_ms - loop_in_ms;

        if (!dur_ms) {
            u32 base = usbb_grid_bpm100();
            dur_ms = base ? 6000000u / base : 0u;
        }
        if (dur_ms && loop_len < dur_ms * 3u / 4u) {
            u32 period_ms = (dur_ms * DSP_SPEED_SCALE + speed_s / 2u) / speed_s;
            if (period_ms >= 100u && period_ms <= 3000u) {
                sr = c850_irq_save();
                if (!csync_tx_due_valid) {
                    u32 base_t = (pt_last_synth_ms && (u32)(now - pt_last_synth_ms) < period_ms) ?
                                 pt_last_synth_ms :
                                 (csync_tx_last_fire_ms && (u32)(now - csync_tx_last_fire_ms) < period_ms) ?
                                 csync_tx_last_fire_ms : now;
                    csync_tx_due_ms = base_t + period_ms;
                    csync_tx_due_ms_len = CSYNC_TX_BEAT_MS;
                    csync_tx_due_valid = 1u;
                    pt_last_synth_ms = csync_tx_due_ms;
                    csync_tx_deadlines++;
                }
                c850_irq_restore(sr);
            }
            return;
        }
        if (!have_next || next_ms >= loop_out_ms) {
            u32 wrap_ms = 0u;
            int wrap_db = 0;

            if (!c850_grid_beat_at_or_after(loop_in_ms, &wrap_ms, &wrap_db) ||
                wrap_ms >= loop_out_ms) {
                csync_clear_tx_due();
                return;
            }
            delta_ms = (loop_out_ms > cur_ms ? loop_out_ms - cur_ms : 0u) +
                       (wrap_ms > loop_in_ms ? wrap_ms - loop_in_ms : 0u);
            is_downbeat = wrap_db;
        } else {
            delta_ms = next_ms - cur_ms;
        }
    } else {
        if (!have_next) {
            csync_clear_tx_due();
            return;
        }
        delta_ms = next_ms - cur_ms;
    }

    if (delta_ms > 60000u) {
        csync_clear_tx_due();
        return;
    }
    real_ms = (delta_ms * DSP_SPEED_SCALE + speed_s / 2u) / speed_s;
    csync_set_deadline(now, now + real_ms,
                       (u8)(is_downbeat ? CSYNC_TX_DOWNBEAT_MS : CSYNC_TX_BEAT_MS));
}

static void csync_accept_span(u32 total_ms, u32 beats)
{
    u32 period_ms = (total_ms + beats / 2u) / beats;
    u32 period_x16 = (total_ms * 16u + beats / 2u) / beats;
    u32 bpm = (beats * 1500000u + total_ms / 2u) / total_ms;
    u32 sr;

    if (bpm > TEMPO_REF_BPM_MASK)
        bpm = TEMPO_REF_BPM_MASK;
    sr = c850_irq_save();
    csync_peer_period_ms = period_ms;
    csync_peer_period_x16 = period_x16;
    csync_peer_bpm_x25 = bpm;
    c850_irq_restore(sr);
    pt_pending_dt = 0u;
}

static void csync_on_rx_beat(u8 kind, u32 t_ms, u32 now)
{
    u8 beat_idx = kind == CSYNC_EV_DOWNBEAT ? 0u : (u8)((pt_last_beat_in_bar + 1u) & 3u);

    if (csync_role == CSYNC_ROLE_LISTENING) {
        u32 sr;

        csync_clear_tx_due();
        csync_clear_follower();
        pt_beat_t[0] = t_ms;
        pt_win_len = 0u;
        sr = c850_irq_save();
        csync_role = CSYNC_ROLE_FOLLOWER;
        csync_revision ^= 1u;
        pt_beat_count = 1u;
        pt_last_beat_ms = t_ms;
        pt_last_beat_in_bar = beat_idx;
        c850_irq_restore(sr);
        return;
    }
    if (csync_role == CSYNC_ROLE_MASTER) {
        csync_enter_listening(now, 0);
        pt_holdoff_until = now + csync_jitter_ms(now);
        return;
    }

    /* CSYNC_ROLE_FOLLOWER */
    if (pt_beat_count == 0u) {
        pt_beat_count = 1u;
        pt_beat_t[0] = t_ms;
        pt_win_len = 0u;
    } else {
        u32 dt = t_ms - pt_last_beat_ms;
        if (dt < 100u || dt > 3000u) {
            pt_beat_t[0] = t_ms;
            pt_win_len = 0u;
            pt_pending_dt = 0u;
        } else {
            u32 cur_x16 = csync_peer_period_x16;
            if (cur_x16 == 0u) {
                pt_beat_t[0] = pt_last_beat_ms;
                pt_beat_t[1] = t_ms;
                pt_win_len = 1u;
                csync_accept_span(dt, 1u);
                pt_beat_count = 2u;
            } else if (csync_abs_diff(dt * 16u, cur_x16) * 100u > cur_x16 * 15u) {
                if (pt_pending_dt != 0u &&
                    csync_abs_diff(dt, pt_pending_dt) * 100u <= pt_pending_dt * 15u) {
                    pt_beat_t[0] = pt_last_beat_ms;
                    pt_beat_t[1] = t_ms;
                    pt_win_len = 1u;
                    csync_accept_span(dt, 1u);
                } else {
                    pt_pending_dt = dt;
                    pt_beat_t[0] = t_ms;
                    pt_win_len = 0u;
                }
            } else {
                pt_pending_dt = 0u;
                if (pt_win_len == 0u ||
                    csync_abs_diff(dt * 16u, cur_x16) > CSYNC_STEADY_TOL_X16) {
                    pt_beat_t[0] = pt_last_beat_ms;
                    pt_beat_t[1] = t_ms;
                    pt_win_len = 1u;
                } else if (pt_win_len < CSYNC_WIN_MAX) {
                    pt_win_len++;
                    pt_beat_t[pt_win_len] = t_ms;
                } else {
                    u32 i;
                    for (i = 0u; i < CSYNC_WIN_MAX; i++)
                        pt_beat_t[i] = pt_beat_t[i + 1u];
                    pt_beat_t[CSYNC_WIN_MAX] = t_ms;
                }
                csync_accept_span(pt_beat_t[pt_win_len] - pt_beat_t[0], pt_win_len);
            }
        }
    }
    {
        u32 sr = c850_irq_save();

        pt_last_beat_ms = t_ms;
        pt_last_beat_in_bar = beat_idx;
        c850_irq_restore(sr);
    }
}

static void csync_drain_rx(u32 now, int playing_gridded)
{
    while (csync_rx_tail != csync_rx_head) {
        u32 tail = csync_rx_tail;
        u8 kind = csync_rx_ring[tail].kind;
        u32 t_ms = csync_rx_ring[tail].t_ms;
        csync_rx_tail = (tail + 1u) & CSYNC_EV_MASK;

        if (kind == CSYNC_EV_BEAT || kind == CSYNC_EV_DOWNBEAT) {
            csync_on_rx_beat(kind, t_ms, now);
        } else if (kind == CSYNC_EV_COLLISION) {
            if (csync_role == CSYNC_ROLE_MASTER) {
                csync_enter_listening(now, 0);
                pt_holdoff_until = now + csync_jitter_ms(now);
            }
        } else if (kind == CSYNC_EV_CLAIM) {
            if (csync_role == CSYNC_ROLE_MASTER) {
                u32 sr;

                csync_clear_tx_due();
                csync_clear_follower();
                sr = c850_irq_save();
                csync_role = CSYNC_ROLE_FOLLOWER;
                csync_revision ^= 1u;
                pt_last_beat_ms = t_ms;
                pt_last_beat_in_bar = 0u;
                c850_irq_restore(sr);
            }
        } else if (kind == CSYNC_EV_STOP) {
            if (csync_role == CSYNC_ROLE_FOLLOWER) {
                if (playing_gridded)
                    csync_enter_master(now);
                else
                    csync_enter_listening(now, 0);
            }
        }
    }
}

static void csync_keys(const u16 *keys, const u16 *pressed, u16 *owned)
{
    if (!csync_sync_active())
        return;
    if (c850_ui_shift_k1(keys, pressed, owned, C850_K1_MASTER_TEMPO))
        pt_claim_pending = 1u;
}
C850_UI_KEY_FILTER(csync_keys);

int csync_sync_active(void)
{
    return c850_ui_flag(C850_UI_FLAG_CONTROL_SYNC) && !usbb_sync_active();
}

u32 csync_tempo_reference(u32 *peer_phase)
{
    u32 role, period, period_x16, bpm, last_ms, beat_idx, rev, age, timeout, bar_phase;
    u32 sr;

    *peer_phase = 0u;
    if (!csync_sync_active())
        return 0u;
    sr = c850_irq_save();
    role = csync_role;
    period = csync_peer_period_ms;
    period_x16 = csync_peer_period_x16;
    bpm = csync_peer_bpm_x25;
    last_ms = pt_last_beat_ms;
    beat_idx = pt_last_beat_in_bar;
    rev = csync_revision;
    c850_irq_restore(sr);
    rev = rev ? TEMPO_REF_REVISION : 0u;

    if (role == CSYNC_ROLE_LISTENING)
        return TEMPO_REF_SUPPORTED | rev;
    if (role == CSYNC_ROLE_MASTER)
        return TEMPO_REF_SUPPORTED | TEMPO_REF_BEAT_CONTROL | TEMPO_REF_MASTER | rev;

    /* CSYNC_ROLE_FOLLOWER */
    if (!period || !period_x16 || !bpm)
        return TEMPO_REF_SUPPORTED | TEMPO_REF_BEAT_CONTROL | rev;
    age = C850_TICK_MS - last_ms;
    timeout = csync_stale_timeout(period);
    if (age > timeout)
        return TEMPO_REF_SUPPORTED | TEMPO_REF_BEAT_CONTROL | rev;
    bar_phase = (beat_idx * PHASE_BEAT +
                 (age * (PHASE_BEAT * 16u) + period_x16 / 2u) / period_x16) & PHASE_MASK;
    *peer_phase = (bar_phase << 16) | period;
    return TEMPO_REF_SUPPORTED | TEMPO_REF_BEAT_CONTROL | TEMPO_REF_GRANTED | rev |
           (bpm & TEMPO_REF_BPM_MASK);
}

void csync_sync_tick(int usbb_owns)
{
    u32 now = C850_TICK_MS;
    int util_on = c850_ui_flag(C850_UI_FLAG_CONTROL_SYNC);
    int claim = pt_claim_pending;
    int playing_gridded;

    pt_claim_pending = 0u;
    if (!util_on) {
        pt_was_util_on = 0u;
        pt_stop_flush = 0u;
        csync_isr_enabled = 0u;
        csync_reset_all();
        return;
    }

    if (usbb_owns) {
        if (csync_role == CSYNC_ROLE_MASTER) {
            csync_enter_listening(now, 1);
            pt_stop_flush = 1u;
        } else if (csync_role != CSYNC_ROLE_LISTENING) {
            csync_enter_listening(now, 0);
        }
        csync_clear_follower();
        csync_clear_tx_due();
        if (pt_stop_flush && !csync_tx_cmd_ms && !csync_tx_driving)
            pt_stop_flush = 0u;
        csync_isr_enabled = pt_stop_flush;
        if (!pt_stop_flush)
            pt_was_util_on = 0u;
        return;
    }

    if (!pt_was_util_on) {
        pt_was_util_on = 1u;
        pt_stop_flush = 0u;
        pt_holdoff_until = 0u;
        csync_reset_all();
        csync_rx_tail = csync_rx_head;
        csync_isr_enabled = 1u;
    } else if (!csync_isr_enabled) {
        csync_isr_enabled = 1u;
    }

    playing_gridded = csync_playing_gridded();
    csync_drain_rx(now, playing_gridded);

    if (claim) {
        if (!csync_transport_playing(C850_PLAYER_STATE)) {
            c850_ui_flash("NOT PLAYING");
        } else if (usbb_grid_bpm100() == 0u) {
            c850_ui_flash("NO BEAT GRID");
        } else {
            csync_tx_cmd(CSYNC_TX_CLAIM_MS, 1);
            csync_enter_master(now);
            c850_ui_flash("SYNC MASTER");
        }
    }

    if (csync_role == CSYNC_ROLE_FOLLOWER) {
        u32 timeout = csync_stale_timeout(csync_peer_period_ms);
        if ((u32)(now - pt_last_beat_ms) >= timeout) {
            if (playing_gridded)
                csync_enter_master(now);
            else
                csync_enter_listening(now, 0);
        }
    }

    if (csync_role == CSYNC_ROLE_LISTENING) {
        if (playing_gridded &&
            (s32)(now - pt_holdoff_until) >= 0 &&
            csync_idle_high_ms >= CSYNC_IDLE_CLAIM_MS) {
            csync_enter_master(now);
        }
    }

    if (csync_role == CSYNC_ROLE_MASTER) {
        if (!playing_gridded) {
            csync_enter_listening(now, 1);
        } else {
            u32 bpm100 = 0u, clk = usbb_phase_sample(&bpm100);
            u32 sr = c850_irq_save();

            csync_tel_tx_bpm100 = bpm100;
            csync_tel_tx_period_ms = clk & 0xFFFFu;
            c850_irq_restore(sr);
            csync_update_tx_deadline(now);
        }
    }
}

static const char *csync_utility_value(void)
{
    return c850_ui_flag(C850_UI_FLAG_CONTROL_SYNC) ? "ON" : "OFF";
}

static void csync_utility_select(void)
{
    c850_ui_set_flag(C850_UI_FLAG_CONTROL_SYNC,
                     !c850_ui_flag(C850_UI_FLAG_CONTROL_SYNC));
}

static const c850_ui_utility_item csync_utility_item = {
    55u, "CONTROL SYNC", csync_utility_value, csync_utility_select,
};
C850_UI_UTILITY_ITEM(csync_utility_item);

static u32 csync_buf_str(char *dst, u32 pos, u32 cap, const char *s)
{
    while (*s && pos + 1u < cap)
        dst[pos++] = *s++;
    dst[pos] = '\0';
    return pos;
}

static u32 csync_buf_u32(char *dst, u32 pos, u32 cap, u32 val, u32 max_val)
{
    char rev[10];
    u32 n = 0u;

    if (val > max_val)
        val = max_val;
    do {
        rev[n++] = (char)('0' + (val % 10u));
        val /= 10u;
    } while (val != 0u && n < sizeof rev);
    while (n > 0u && pos + 1u < cap)
        dst[pos++] = rev[--n];
    dst[pos] = '\0';
    return pos;
}

static u32 csync_buf_opt(char *dst, u32 pos, u32 cap, int valid, u32 val, u32 max_val)
{
    return valid ? csync_buf_u32(dst, pos, cap, val, max_val)
                 : csync_buf_str(dst, pos, cap, "--");
}

static u32 csync_buf_bpm100(char *dst, u32 pos, u32 cap, u32 bpm100)
{
    if (bpm100 > 99999u)
        bpm100 = 99999u;
    pos = csync_buf_u32(dst, pos, cap, bpm100 / 100u, 999u);
    pos = csync_buf_str(dst, pos, cap, ".");
    if (pos + 1u < cap)
        dst[pos++] = (char)('0' + (bpm100 / 10u) % 10u);
    if (pos + 1u < cap)
        dst[pos++] = (char)('0' + bpm100 % 10u);
    dst[pos] = '\0';
    return pos;
}

static u8 csync_diag_page;
static u8 csync_diag_slot;
static char csync_diag_buf[2][24];

static const char *csync_diag_utility_value(void)
{
    char tmp[24];
    u32 pos = 0u, i, sr;
    u32 role, rise_last, rise_max, rise_cnt;
    u32 rx_last, bmin, bmax, bcnt, dmin, dmax, dcnt;
    u32 stop_w, claim_w, unclass, unclass_w, faults, cols;
    u32 peer_period, peer_bpm_x25, tx_bpm100, tx_period;
    u32 pf15_high;
    int same = 1;
    char *cur;

    if (!c850_ui_flag(C850_UI_FLAG_CONTROL_SYNC))
        return 0;

    sr = c850_irq_save();
    role = csync_role;
    rise_last = csync_tel_tx_rise_last;
    rise_max = csync_tel_tx_rise_max;
    rise_cnt = csync_tel_tx_rise_cnt;
    rx_last = csync_tel_rx_last_w;
    bmin = csync_tel_beat_min;
    bmax = csync_tel_beat_max;
    bcnt = csync_rx_beats;
    dmin = csync_tel_db_min;
    dmax = csync_tel_db_max;
    dcnt = csync_rx_downbeats;
    stop_w = csync_tel_stop_w;
    claim_w = csync_tel_claim_w;
    unclass = csync_tel_rx_unclass;
    unclass_w = csync_tel_rx_unclass_w;
    faults = csync_rx_faults;
    cols = csync_rx_collisions;
    peer_period = csync_peer_period_ms;
    peer_bpm_x25 = csync_peer_bpm_x25;
    tx_bpm100 = csync_tel_tx_bpm100;
    tx_period = csync_tel_tx_period_ms;
    pf15_high = (C850_PFPRL & C850_PF_CONTI1_BIT) != 0u;
    c850_irq_restore(sr);

    tmp[0] = '\0';
    switch (csync_diag_page) {
    case 0u:
        pos = csync_buf_str(tmp, pos, sizeof tmp, "TR ");
        pos = csync_buf_opt(tmp, pos, sizeof tmp, rise_cnt != 0u, rise_last, 999u);
        pos = csync_buf_str(tmp, pos, sizeof tmp, "/");
        pos = csync_buf_opt(tmp, pos, sizeof tmp, rise_cnt != 0u, rise_max, 999u);
        pos = csync_buf_str(tmp, pos, sizeof tmp,
                            role == CSYNC_ROLE_MASTER ? " M P:" :
                            role == CSYNC_ROLE_FOLLOWER ? " F P:" : " L P:");
        csync_buf_str(tmp, pos, sizeof tmp, pf15_high ? "H" : "L");
        break;
    case 1u:
        pos = csync_buf_str(tmp, pos, sizeof tmp, "BT ");
        if (bcnt == 0u) {
            csync_buf_str(tmp, pos, sizeof tmp, "--/-- #0");
        } else {
            pos = csync_buf_u32(tmp, pos, sizeof tmp, bmin, 999u);
            pos = csync_buf_str(tmp, pos, sizeof tmp, "-");
            pos = csync_buf_u32(tmp, pos, sizeof tmp, bmax, 999u);
            pos = csync_buf_str(tmp, pos, sizeof tmp, " #");
            csync_buf_u32(tmp, pos, sizeof tmp, bcnt, 999u);
        }
        break;
    case 2u:
        pos = csync_buf_str(tmp, pos, sizeof tmp, "DB ");
        if (dcnt == 0u) {
            csync_buf_str(tmp, pos, sizeof tmp, "--/-- #0");
        } else {
            pos = csync_buf_u32(tmp, pos, sizeof tmp, dmin, 999u);
            pos = csync_buf_str(tmp, pos, sizeof tmp, "-");
            pos = csync_buf_u32(tmp, pos, sizeof tmp, dmax, 999u);
            pos = csync_buf_str(tmp, pos, sizeof tmp, " #");
            csync_buf_u32(tmp, pos, sizeof tmp, dcnt, 999u);
        }
        break;
    case 3u:
        pos = csync_buf_str(tmp, pos, sizeof tmp, "L:");
        pos = csync_buf_opt(tmp, pos, sizeof tmp, rx_last != 0u, rx_last, 999u);
        pos = csync_buf_str(tmp, pos, sizeof tmp, " S:");
        pos = csync_buf_opt(tmp, pos, sizeof tmp, stop_w != 0u, stop_w, 999u);
        pos = csync_buf_str(tmp, pos, sizeof tmp, " C:");
        csync_buf_opt(tmp, pos, sizeof tmp, claim_w != 0u, claim_w, 999u);
        break;
    case 4u:
        if (unclass == 0u) {
            pos = csync_buf_str(tmp, pos, sizeof tmp, "BAD:0 F:");
        } else {
            pos = csync_buf_str(tmp, pos, sizeof tmp, "B:");
            pos = csync_buf_u32(tmp, pos, sizeof tmp, unclass, 99u);
            pos = csync_buf_str(tmp, pos, sizeof tmp, "(");
            pos = csync_buf_u32(tmp, pos, sizeof tmp, unclass_w, 999u);
            pos = csync_buf_str(tmp, pos, sizeof tmp, ") F:");
        }
        pos = csync_buf_u32(tmp, pos, sizeof tmp, faults, 99u);
        pos = csync_buf_str(tmp, pos, sizeof tmp, " X:");
        csync_buf_u32(tmp, pos, sizeof tmp, cols, 99u);
        break;
    case 5u:
        if (role == CSYNC_ROLE_FOLLOWER) {
            if (peer_period && peer_bpm_x25) {
                pos = csync_buf_str(tmp, pos, sizeof tmp, "F:");
                pos = csync_buf_bpm100(tmp, pos, sizeof tmp, peer_bpm_x25 * 4u);
                pos = csync_buf_str(tmp, pos, sizeof tmp, " ");
                pos = csync_buf_u32(tmp, pos, sizeof tmp, peer_period, 9999u);
                csync_buf_str(tmp, pos, sizeof tmp, "ms");
            } else {
                csync_buf_str(tmp, pos, sizeof tmp, "F:--.-- --ms");
            }
        } else if (role == CSYNC_ROLE_MASTER) {
            if (tx_period && tx_bpm100) {
                pos = csync_buf_str(tmp, pos, sizeof tmp, "M:");
                pos = csync_buf_bpm100(tmp, pos, sizeof tmp, tx_bpm100);
                pos = csync_buf_str(tmp, pos, sizeof tmp, " ");
                pos = csync_buf_u32(tmp, pos, sizeof tmp, tx_period, 9999u);
                csync_buf_str(tmp, pos, sizeof tmp, "ms");
            } else {
                csync_buf_str(tmp, pos, sizeof tmp, "M:--.-- --ms");
            }
        } else {
            csync_buf_str(tmp, pos, sizeof tmp, "BPM --.-- --ms");
        }
        break;
    default:
        csync_buf_str(tmp, pos, sizeof tmp, "RESET STATS");
        break;
    }

    cur = csync_diag_buf[csync_diag_slot];
    for (i = 0u; i < sizeof tmp; i++) {
        if (cur[i] != tmp[i]) {
            same = 0;
            break;
        }
        if (tmp[i] == '\0')
            break;
    }
    if (!same) {
        u8 next = (u8)(csync_diag_slot ^ 1u);
        char *dst = csync_diag_buf[next];

        for (i = 0u; i < sizeof tmp; i++) {
            dst[i] = tmp[i];
            if (tmp[i] == '\0')
                break;
        }
        csync_diag_slot = next;
        cur = dst;
    }
    return cur;
}

static void csync_diag_utility_select(void)
{
    if (csync_diag_page >= 6u) {
        csync_tel_reset();
        csync_diag_page = 0u;
    } else {
        csync_diag_page++;
    }
}

static const c850_ui_utility_item csync_diag_utility_item = {
    56u, "CONTROL DIAG", csync_diag_utility_value, csync_diag_utility_select,
};
C850_UI_UTILITY_ITEM(csync_diag_utility_item);
