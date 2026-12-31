/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "c850_ui.h"
#include "phase_meter.h"
#include "tempo_sync.h"

/* Sync status is shown permanently on INFO page 1; don't flash banners over it. */
#define c850_ui_flash(msg) ((void)(msg))

enum { TEMPO_OFF, TEMPO_ARMED, TEMPO_FOLLOWING, TEMPO_PICKUP };
#define TEMPO_GRACE_MS 1500u
/* Shorter gaps in playback (a Hot Cue that has to buffer) are not a stop. */
#define TEMPO_STOPPED_MS 500u
/* The bridge answers a claim within a few of its 32 ms polls. */
#define TEMPO_CLAIM_MS 1000u
/* A role still granted this soon after a request is that request's answer. */
#define TEMPO_OFFER_QUIET_MS 200u
/* Units are hundredths of a percent for pitch and 1/1024 beat for phase.
 * The player samples once per 10 ms against the 1.9 ms c850_read_pos() clock.
 * Limit both the correction and its slew. */
#define BEAT_MAX_BEND 400
#define BEAT_BEND_STEP 12
/* Room a tempo range keeps beyond the master's tempo when sync picks it. */
#define RANGE_ROOM 50
#define BEAT_DEADBAND 16
#define BEAT_LOCK_WINDOW 40
#define BEAT_UNLOCK_WINDOW 64
#define BEAT_LOCK_SAMPLES 30u
#define BEAT_SNAP_TOLERANCE 2
/* A step in the beat error larger than this, on either deck, is a jump: a Hot
 * Cue, a loop wrap or exit, or the offset a scratch or REV left behind. The
 * follower then keeps its tempo in Tempo Sync rather than bending to chase it.
 * The step must persist for several player ticks. */
#define BEAT_JUMP_WINDOW 128
#define BEAT_JUMP_SAMPLES 5u
#define PCM_BEHIND_INDEX C850_U16(0x0C7F6460u)
#define PCM_SEGMENT_SOURCE C850_U32(0x0C7F677Cu)
#define AUDIO_TRACK_FRAMES C850_U32(0x0C7F650Cu)
/* Panel RX type 1, bytes 9–10, unpacked by the stock panel handler. */
#define PANEL_JOG_POSITION C850_U16(0x0CE6C988u)
/* Play passes through the stock player and DSP startup path. Give it one
 * player tick of lead and let the phase loop remove any residual offset. */
#define PLAY_LEAD_MS 10u
#define PLAY_LATE_MS 30
/* A press this soon after a matching beat was meant for that beat. */
#define PLAY_LATE_PHASE (PHASE_BEAT / 4u)

volatile u32 usbb_tempo_state;
volatile s32 usbb_tempo_applied_pitch;
volatile s32 usbb_beat_bend;
volatile u32 usbb_beat_locked;
volatile u32 usbb_beat_snaps;
volatile s32 usbb_beat_snap_blocks;
volatile u32 usbb_sync_master;
volatile u32 usbb_quantized_plays;
volatile u32 usbb_quantized_play_tick_ms;
static u32 reference_at;
static int pickup_side;
static u8 toggle_pending, link_mounted, beat_enabled;
static u8 beat_sample_valid, beat_snap_pending;
/* The beat error before the last gap in samples, in the filter's 1/8 units. */
static u8 beat_anchor_valid, beat_jump_samples, beat_revision;
static s32 beat_anchor;
static u32 beat_good_samples;
static s32 beat_filtered, nominal_pitch;
static u16 last_jog_position;
static u8 play_queued, play_pulse;
static u16 play_track;
static u32 play_phase, play_expires, play_frame, play_revision;
static s32 play_remaining;
volatile u32 usbb_beat_jumps;
/* Sync is switched on. It outlives the track, until it is switched off by hand
 * or the deck is powered off. Tempo Sync is only what a nudge or an off-beat
 * jump leaves of it, so the next track starts in Beat Sync again. */
volatile u32 usbb_sync_wanted;
volatile u32 usbb_master_claims;
static u8 master_pending, claiming, yielding, offer_ready, master_nudged;
/* TEMPO_ARMED by the kept setting, not by a key: it waits quietly while the
 * deck is stopped, and gives up rather than bend a track that is playing. */
static u8 auto_armed, auto_told;
static u8 pitch_held;                /* TEMPO_ARMED, still at the pitch sync left */
static u8 track_changed;
static u16 sync_track;
static u32 claim_at, armed_at, requested_at, playing_at, stopped_at, master_nudge_at;
#define TEMPO_NUDGE_HOLD_MS 250u

/* Phase moved on purpose (snap, queued start, pause, new master). */
static void forget_beat_anchor(void)
{
    beat_anchor_valid = 0;
    beat_jump_samples = 0;
}

unsigned usbb_tempo_requested(void)
{
    return usbb_tempo_state == TEMPO_ARMED || usbb_tempo_state == TEMPO_FOLLOWING;
}

static int usb_source(void)
{
    return C850_SOURCE_INDEX == 2u && C850_IS_USB_MODE == 1u;
}

static int transport_playing(u8 state)
{
    /* A VINYL pause can leave audio state 3, and a finished track can
     * leave player state 3 (audio state 8 at its final frame). */
    return (state == C850_STATE_PLAYING || state == C850_STATE_LOOPING) &&
           C850_AUDIO_STATE == 3;
}

unsigned usbb_tempo_flags(void)
{
    u8 state = C850_PLAYER_STATE;
    unsigned flags = usbb_tempo_requested() ? TEMPO_FLAGS_REQUESTED : 0;

    if (beat_enabled)
        flags |= TEMPO_FLAGS_BEAT_SYNC;
    if (usbb_tempo_state == TEMPO_FOLLOWING)
        flags |= TEMPO_FLAGS_FOLLOWING;
    if (usb_source() && transport_playing(state))
        flags |= TEMPO_FLAGS_PLAYING;
    if (claiming)
        flags |= TEMPO_FLAGS_CLAIM;
    if (yielding)
        flags |= TEMPO_FLAGS_YIELD;
    if (usbb_sync_master && master_nudged)
        flags |= TEMPO_FLAGS_NUDGE;
    return flags;
}

static int owns_pitch(void)
{
    u32 state = usbb_tempo_state;

    return (state == TEMPO_FOLLOWING || state == TEMPO_PICKUP ||
            (state == TEMPO_ARMED && pitch_held)) &&
           usb_source() && !C850_BPMLOCK_ACTIVE && !C850_BPMLOCK_EDIT;
}

/* Command 9 from player_keys_latch_prev goes through this provider. The
 * stock speed calculation still handles jog, key lock, scratch, and ramps. */
s32 usbb_tempo_pitch(u32 command, u32 a, u32 b)
{
    if (command == 9u && owns_pitch())
        return usbb_tempo_applied_pitch;
    return (s32)c850_bpm_lock_cmd(command, a, b);
}

u32 usbb_playing_bpm100(u32 base)
{
    s32 speed = 10000 + c850_effective_pitch();
    u32 bpm = speed > 0 ? (base * (u32)speed + 5000u) / 10000u : 0;
    return bpm > 65535u ? 65535u : bpm;
}

static int play_ready(void)
{
    u8 state = C850_PLAYER_STATE;
    u8 audio = C850_AUDIO_STATE;

    /* A VINYL pause leaves the DSP task in its play state. A cued deck
     * must have finished its stock audio prefill before it accepts Play. */
    return link_mounted && usb_source() && C850_UI_LOCK == 0 && !C850_JOG_TOUCHED &&
           (state == C850_STATE_PAUSED_CDJ ||
            (state == C850_STATE_CUED && (audio == 5 || audio == 6)));
}

static int quantized_play_ready(void)
{
    return beat_enabled && usbb_tempo_state == TEMPO_FOLLOWING &&
           !C850_BPMLOCK_ACTIVE && !C850_BPMLOCK_EDIT && play_ready() && c850_ui_quantize();
}

static int play_clock_valid(u32 reference, u32 peer)
{
    return peer && (reference & (TEMPO_REF_BEAT_CONTROL | TEMPO_REF_ROLE)) ==
                       (TEMPO_REF_BEAT_CONTROL | TEMPO_REF_GRANTED);
}

static s32 wrap_phase(s32 value, u32 units)
{
    return (s32)((u32)(value + (s32)(units / 2u)) & (units - 1u)) - (s32)(units / 2u);
}

static int queue_play(void)
{
    u32 peer, reference = usbb_tempo_reference(&peer);
    u32 period, local;

    if (!quantized_play_ready() || !play_clock_valid(reference, peer))
        return 0;
    local = usbb_grid_clock();
    if (!local)
        return 0;
    period = peer & 0xFFFFu;
    play_phase = peer >> 16;
    play_remaining = (s32)(((local >> 16) - play_phase) & (PHASE_BEAT - 1u));
    /* On the beat, or just after it: the caller plays now and the beat snap
     * makes up the lateness. Waiting would start the cue a whole beat late. */
    if ((u32)play_remaining * period / PHASE_BEAT < PLAY_LEAD_MS ||
        (u32)play_remaining >= PHASE_BEAT - PLAY_LATE_PHASE)
        return 0;
    play_expires = C850_TICK_MS + 2u * period + PHASE_MAX_AGE_MS;
    play_track = USBB_LOADED_TRACK;
    play_frame = C850_PLAY_FRAME;
    play_revision = reference & TEMPO_REF_REVISION;
    play_queued = 1;
    return 1;
}

static void start_queued_play(int quantized)
{
    play_queued = 0;
    C850_K0 |= C850_K0_PLAY;
    play_pulse = 1;
    beat_snap_pending = 0;
    forget_beat_anchor();
    if (quantized) {
        usbb_quantized_play_tick_ms = C850_TICK_MS;
        usbb_quantized_plays++;
    }
}

void usbb_quantized_play_tick(int source_ready)
{
    u32 reference, peer, phase;
    s32 until;

    if (play_pulse) {
        C850_K0 &= ~C850_K0_PLAY;
        play_pulse = 0;
    }
    if (!play_queued)
        return;
    if (!source_ready || !quantized_play_ready() || toggle_pending ||
        USBB_LOADED_TRACK != play_track || C850_PLAY_FRAME != play_frame ||
        (C850_K0 & (C850_K0_PLAY | C850_K0_CUE | C850_K0_REV | C850_K0_SEARCH_REV |
                    C850_K0_SEARCH_FWD | C850_K0_TRACK_NEXT | C850_K0_TRACK_PREV)) ||
        (C850_K2 & (C850_K2_CALL_NEXT | C850_K2_CALL_PREV))) {
        play_queued = 0;
        return;
    }
    reference = usbb_tempo_reference(&peer);
    if (!play_clock_valid(reference, peer) ||
        (reference & TEMPO_REF_REVISION) != play_revision ||
        (s32)(C850_TICK_MS - play_expires) >= 0) {
        /* The original press still applies to this cue. Play it immediately
         * when its scheduled beat can no longer be trusted. */
        start_queued_play(0);
        return;
    }
    /* Track forward progress on the master's bar clock, even across a
     * wrap, while scheduling the start within a single beat. */
    phase = peer >> 16;
    play_remaining -= wrap_phase((s32)phase - (s32)play_phase, PHASE_BAR);
    play_phase = phase;
    until = play_remaining * (s32)(peer & 0xFFFFu) / (s32)PHASE_BEAT;
    if (until <= (s32)PLAY_LEAD_MS)
        start_queued_play(until >= -PLAY_LATE_MS);
}

static void sync_keys(const u16 *keys, const u16 *pressed, u16 *owned)
{
    if (!link_mounted)
        return;
    if (c850_ui_shift_k1(keys, pressed, owned, C850_K1_TEMPO))
        toggle_pending = 1;
    else if (c850_ui_shift_k1(keys, pressed, owned, C850_K1_MASTER_TEMPO))
        master_pending = 1;
    if ((pressed[0] & C850_K0_PLAY) && !(owned[0] & C850_K0_PLAY)) {
        play_pulse = 0;
        if (play_queued) {
            play_queued = 0;
            owned[0] |= C850_K0_PLAY;
        } else if (beat_enabled && play_ready()) {
            if (queue_play())
                owned[0] |= C850_K0_PLAY;
            else
                beat_snap_pending = 1;
        }
    }
}
C850_UI_KEY_FILTER(sync_keys);

static void reset_beat_tracking(void)
{
    beat_sample_valid = 0;
    beat_good_samples = 0;
    usbb_beat_locked = 0;
}

static void set_beat_sync(int enabled)
{
    beat_enabled = enabled;
    beat_snap_pending = enabled;
    play_queued = 0;
    reset_beat_tracking();
    forget_beat_anchor();
}

/* Whether the deck is at a pitch the fader does not have. */
static int hold_pitch(void)
{
    if (usbb_tempo_state == TEMPO_FOLLOWING && C850_PITCH != usbb_tempo_applied_pitch) {
        pickup_side = C850_PITCH < usbb_tempo_applied_pitch ? -1 : 1;
        return 1;
    }
    return usbb_tempo_state == TEMPO_PICKUP || (usbb_tempo_state == TEMPO_ARMED && pitch_held);
}

/* Leave the follower role. usbb_sync_wanted stays: only the key clears it. */
static void release_pitch(const char *message)
{
    int fresh = usbb_tempo_state == TEMPO_FOLLOWING;

    set_beat_sync(0);
    usbb_beat_bend = 0;
    if (hold_pitch()) {
        usbb_tempo_state = TEMPO_PICKUP;
        if (fresh)
            message = "MATCH FADER";
    } else {
        usbb_tempo_state = TEMPO_OFF;
    }
    pitch_held = 0;
    auto_armed = 0;
    if (message)
        c850_ui_flash(message);
}

static void arm(int beat, int automatic)
{
    if (usbb_tempo_state == TEMPO_FOLLOWING)
        usbb_tempo_applied_pitch = nominal_pitch;
    pitch_held = (u8)hold_pitch();
    set_beat_sync(beat);
    usbb_beat_bend = 0;
    usbb_tempo_state = TEMPO_ARMED;
    auto_armed = (u8)automatic;
    auto_told = 0;
    reference_at = armed_at = C850_TICK_MS;
}

#define RANGE_WIDE 4u
static const s32 range_limits[] = {0, 600, 1000, 1600, 10000};

static s32 pitch_limit(void)
{
    u32 range = C850_TEMPO_RANGE;

    return range <= RANGE_WIDE ? range_limits[range] : 0;
}

/* The smallest tempo range that reaches this pitch with some room left for the
 * phase correction. Close to the end of WIDE there is no room to ask for. */
static u32 fitting_range(s32 pitch)
{
    u32 range = 1;

    if (pitch < 0)
        pitch = -pitch;
    while (range < RANGE_WIDE && pitch + RANGE_ROOM > range_limits[range])
        range++;
    return range;
}

/* What the TEMPO key does (0x0C0D8E0A, with the leaf 0x0C0E4E52): the range and
 * the fader's scale. Stock takes the fader's pitch from these on every pass. */
static void set_range(u32 range)
{
    static const u16 scales[] = {0, 300, 200, 320, 200};
    u32 sr;

    if (range == C850_TEMPO_RANGE)
        return;
    sr = c850_irq_save();
    C850_TEMPO_RANGE = (u8)range;
    C850_PITCH_WIDE = range == RANGE_WIDE;
    C850_PITCH_SCALE = scales[range];
    c850_irq_restore(sr);
}

static s32 clamp(s32 value, s32 low, s32 high)
{
    if (value < low)
        return low;
    if (value > high)
        return high;
    return value;
}

static int snap_ready(void)
{
    u32 ptr = C850_PCM_READ_PTR;

    return C850_AUDIO_STATE == 3 && !C850_AUDIO_REVERSE && !C850_SPEED_SUBSTATE &&
           !C850_AUDIO_LOOP_PLAYING && PCM_SEGMENT_SOURCE == 0xFFFFFFFFu &&
           ptr >= C850_PCM_RING_BASE &&
           ptr < C850_PCM_RING_BASE + C850_PCM_RING_SLOTS * C850_PCM_SECTOR_BYTES &&
           (ptr - C850_PCM_RING_BASE) % C850_PCM_BLOCK_BYTES == 0;
}

static int snap_to_peer(u32 peer)
{
    u32 sr, position;
    s32 delta, frame_delta, target;
    int moved = 0;

    sr = c850_irq_save();
    if (!snap_ready()) {
        c850_irq_restore(sr);
        return 0;
    }
    position = c850_read_pos();
    c850_irq_restore(sr);

    if (!usbb_grid_snap_delta(position, (peer >> 16) & (PHASE_BEAT - 1u), &delta))
        return 0;
    if (delta >= -BEAT_SNAP_TOLERANCE && delta <= BEAT_SNAP_TOLERANCE)
        return 1;

    /* Rebase the correction on the live read pointer. The feeder can
     * advance while the grid is searched, so move both ring fields together. */
    sr = c850_irq_save();
    if (snap_ready()) {
        position = c850_read_pos();
        target = (s32)position + delta;
        if (target >= 0 && (u32)target / C850_BLOCKS_PER_FRAME < AUDIO_TRACK_FRAMES) {
            u32 behind = (C850_RING_READ_INDEX + C850_PCM_RING_SLOTS - PCM_BEHIND_INDEX) %
                         C850_PCM_RING_SLOTS;
            frame_delta = target / (s32)C850_BLOCKS_PER_FRAME -
                          (s32)(position / C850_BLOCKS_PER_FRAME);
            if (frame_delta >= -(s32)behind)
                moved = c850_ring_jump((u32)target);
        }
    }
    c850_irq_restore(sr);
    if (moved) {
        usbb_beat_snap_blocks = delta;
        usbb_beat_snaps++;
    }
    return moved;
}

/* Returns 1 when the beat error stepped by more than BEAT_JUMP_WINDOW. */
static int apply_beat_bend(u32 local, u32 peer, s32 limit)
{
    s32 bend = usbb_beat_bend;
    s32 wanted = 0;
    s32 low = limit == 10000 ? -9999 : -limit;

    if (beat_enabled && local && peer) {
        s32 delta = (s32)(peer >> 16) - (s32)(local >> 16);
        s32 measurement = wrap_phase(delta * 8, PHASE_BEAT * 8u);
        s32 error, magnitude, step = 0;
        int compare = beat_sample_valid || beat_anchor_valid;

        if (compare)
            step = wrap_phase(measurement - (beat_sample_valid ? beat_filtered : beat_anchor),
                              PHASE_BEAT * 8u);
        if (compare && (step > BEAT_JUMP_WINDOW * 8 || step < -BEAT_JUMP_WINDOW * 8)) {
            /* Hold the correction until the step proves persistent. */
            if (++beat_jump_samples >= BEAT_JUMP_SAMPLES)
                return 1;
            return 0;
        }
        beat_jump_samples = 0;
        if (!beat_sample_valid) {
            beat_filtered = measurement;
            beat_sample_valid = 1;
        } else {
            beat_filtered = wrap_phase(beat_filtered + step / 8, PHASE_BEAT * 8u);
        }
        beat_anchor = beat_filtered;
        beat_anchor_valid = 1;
        error = beat_filtered / 8;
        magnitude = error < 0 ? -error : error;
        if (magnitude > BEAT_DEADBAND)
            wanted = clamp(error * 2, -BEAT_MAX_BEND, BEAT_MAX_BEND);
        if (magnitude <= BEAT_LOCK_WINDOW) {
            if (beat_good_samples < BEAT_LOCK_SAMPLES)
                beat_good_samples++;
            if (beat_good_samples == BEAT_LOCK_SAMPLES)
                usbb_beat_locked = 1;
        } else {
            beat_good_samples = 0;
            if (magnitude >= BEAT_UNLOCK_WINDOW)
                usbb_beat_locked = 0;
        }
    } else {
        reset_beat_tracking();
    }

    bend += clamp(wanted - bend, -BEAT_BEND_STEP, BEAT_BEND_STEP);
    if (limit)
        bend = clamp(bend, low - nominal_pitch, limit - nominal_pitch);
    usbb_beat_bend = bend;
    usbb_tempo_applied_pitch = nominal_pitch + bend;
    return 0;
}

/* The kept setting cannot take effect: 1 if it armed this request. A stopped
 * deck waits; one that plays on goes its own way until it next stops. */
static int auto_wait(int playing, const char *reason)
{
    u32 now = C850_TICK_MS;

    if (usbb_tempo_state != TEMPO_ARMED || !auto_armed)
        return 0;
    if (playing) {
        if (now - playing_at >= TEMPO_GRACE_MS)
            release_pitch(auto_told ? 0 : reason);
    } else if (reason && !auto_told && now - armed_at >= TEMPO_GRACE_MS) {
        auto_told = 1;
        c850_ui_flash(reason);
    }
    return 1;
}

/* The pitch that matches the master; 0 if not even WIDE reaches it. */
static int master_pitch(u32 peer_bpm, u32 base, s32 *pitch)
{
    /* Peer tempo is BPM x 25 and the local grid gives BPM x 100. */
    s32 target = (s32)((peer_bpm * 40000u + base / 2u) / base) - 10000;

    *pitch = target;
    return target > -10000 && target <= range_limits[RANGE_WIDE];
}

/* With sync on here, the master's tempo (BPM x 25) the next track will follow,
 * else 0. The master's place expires sooner than its tempo matters. */
static u32 sync_bpm;

u32 usbb_sync_bpm(void)
{
    return usbb_tempo_requested() ? sync_bpm : 0;
}

/* The pitch at which a track of this BPM (x 100) follows the master, in
 * 1/100 %. 0: sync is off, or no tempo range reaches. */
int usbb_sync_pitch(u32 bpm100, s32 *pitch)
{
    u32 bpm = usbb_sync_bpm();

    return bpm && bpm100 && master_pitch(bpm, bpm100, pitch);
}

static void claim_tick(int pressed, int playing, u32 reference)
{
    if (pressed) {
        if (!link_mounted || !(reference & TEMPO_REF_BEAT_CONTROL)) {
            c850_ui_flash("SYNC NEEDS LINK");
        } else if (!playing) {
            c850_ui_flash("NOT PLAYING");
        } else if (!usbb_grid_bpm100()) {
            c850_ui_flash("NO BEAT GRID");
        } else {
            claiming = 1;
            claim_at = C850_TICK_MS;
            usbb_master_claims++;
        }
    } else if (claiming && (!playing || C850_TICK_MS - claim_at >= TEMPO_CLAIM_MS)) {
        /* A bridge without the claim, or a master on the LAN. */
        claiming = 0;
        c850_ui_flash("MASTER REFUSED");
    }
}

/* Keep following the master's tempo without the phase correction. */
static void leave_beat_sync(void)
{
    set_beat_sync(0);
    usbb_beat_bend = 0;
    usbb_tempo_applied_pitch = nominal_pitch;
    c850_ui_flash("TEMPO SYNC ON");
}

void usbb_tempo_tick(int mounted, u32 reference, u32 peer_phase)
{
    u32 now = C850_TICK_MS;
    u32 peer_bpm = reference & TEMPO_REF_BPM_MASK;
    u8 state = C850_PLAYER_STATE;
    u16 jog_position = PANEL_JOG_POSITION;
    int jog_moved = jog_position != last_jog_position;
    int toggle = toggle_pending;
    int master_key = master_pending;
    int playing = transport_playing(state);
    s32 limit, target;
    u32 base, range;

    toggle_pending = 0;
    master_pending = 0;
    if (playing)
        stopped_at = now;
    else
        playing_at = now;
    if (USBB_LOADED_TRACK != sync_track) {
        sync_track = USBB_LOADED_TRACK;
        track_changed = 1;
    } else if (playing && now - playing_at >= TEMPO_GRACE_MS) {
        track_changed = 0;
    }
    last_jog_position = jog_position;
    link_mounted = mounted && usb_source();
    if (peer_bpm)
        sync_bpm = peer_bpm;

    if (!usb_source() || C850_BPMLOCK_ACTIVE || C850_BPMLOCK_EDIT) {
        usbb_tempo_state = TEMPO_OFF;
        usbb_sync_master = 0;
        set_beat_sync(0);
        usbb_beat_bend = 0;
        pitch_held = auto_armed = claiming = yielding = offer_ready = master_nudged = 0;
        if (toggle || master_key)
            c850_ui_flash("BPM LOCK ACTIVE");
        return;
    }
    if ((usbb_tempo_state == TEMPO_PICKUP || (usbb_tempo_state == TEMPO_ARMED && pitch_held)) &&
        (pickup_side < 0 ? C850_PITCH >= usbb_tempo_applied_pitch :
                           C850_PITCH <= usbb_tempo_applied_pitch)) {
        if (usbb_tempo_state == TEMPO_PICKUP)
            usbb_tempo_state = TEMPO_OFF;
        pitch_held = 0;
        c850_ui_flash("FADER ACTIVE");
    }
    if (playing &&
        (reference & (TEMPO_REF_BEAT_CONTROL | TEMPO_REF_ROLE)) ==
            (TEMPO_REF_BEAT_CONTROL | TEMPO_REF_MASTER)) {
        if (!usbb_sync_master) {
            usbb_sync_master = 1;
            master_nudged = 0;
            if (usbb_tempo_requested()) {
                /* Hold the master's tempo, not a phase correction on top. */
                if (usbb_tempo_state == TEMPO_FOLLOWING)
                    usbb_tempo_applied_pitch = nominal_pitch;
                release_pitch("SYNC MASTER");
            }
        }
        if (jog_moved && !C850_JOG_TOUCHED && !C850_AUDIO_REVERSE) {
            master_nudged = 1;
            master_nudge_at = now;
        } else if (master_nudged && now - master_nudge_at >= TEMPO_NUDGE_HOLD_MS) {
            master_nudged = 0;
        }
        if (toggle) {
            /* How this deck follows once it is no longer the master. */
            usbb_sync_wanted = !usbb_sync_wanted;
            c850_ui_flash(usbb_sync_wanted ? "BEAT SYNC ON" : "SYNC OFF");
        }
        if (claiming)
            c850_ui_flash("SYNC MASTER");
        claiming = 0;
        if (master_key) {
            yielding = 1;
            claim_at = now;
        } else if (yielding && now - claim_at >= TEMPO_CLAIM_MS) {
            yielding = 0;
            c850_ui_flash("NO PLAYING PEER");
        }
        offer_ready = 1;
        return;
    }
    usbb_sync_master = 0;
    yielding = 0;
    master_nudged = 0;
    if (master_key || claiming)
        claim_tick(master_key, playing, reference);
    if (usbb_tempo_requested()) {
        offer_ready = 0;
        requested_at = now;
    } else if (!(reference & TEMPO_REF_GRANTED)) {
        if (now - requested_at >= TEMPO_OFFER_QUIET_MS)
            offer_ready = 1;
    } else if (offer_ready && playing && link_mounted && !toggle &&
               (reference & TEMPO_REF_BEAT_CONTROL) && peer_bpm) {
        /* The follower took over as master and this deck, which did not ask
         * for sync, is offered its place. Both are at the same tempo. */
        base = usbb_grid_bpm100();
        if (base && master_pitch(peer_bpm, base, &target)) {
            arm((reference & TEMPO_REF_OFFER_BEAT) != 0, 0);
            beat_snap_pending = 0;
        }
    }
    if (usbb_sync_wanted && link_mounted && !toggle &&
        (track_changed || (!usbb_tempo_requested() && !playing &&
                           now - stopped_at >= TEMPO_STOPPED_MS))) {
        /* Sync was left on: arm it for the new track, or while stopped. */
        arm(1, 1);
    }
    track_changed = 0;
    if (toggle) {
        if (usbb_tempo_requested()) {
            /* Off from Tempo Sync too, as on Pioneer's players. */
            usbb_sync_wanted = 0;
            release_pitch("SYNC OFF");
            return;
        }
        if (usbb_sync_wanted && !peer_bpm) {
            /* Left on with nothing to follow: this press switches it off. */
            usbb_sync_wanted = 0;
            c850_ui_flash("SYNC OFF");
            return;
        }
        if (!link_mounted || !(reference & TEMPO_REF_SUPPORTED)) {
            c850_ui_flash("SYNC NEEDS LINK");
            return;
        }
        if (state < 3u || state > 6u || !usbb_grid_bpm100()) {
            c850_ui_flash("NO BEAT GRID");
            return;
        }
        arm(1, 0);
        c850_ui_flash("SYNC WAIT");
    }
    if (!usbb_tempo_requested())
        return;
    if (!link_mounted) {
        release_pitch("SYNC NEEDS LINK");
        return;
    }
    if (state < 3u || state > 6u) {
        /* No track, or one still loading. */
        if (!usbb_sync_wanted)
            release_pitch("SYNC OFF");
        else if (usbb_tempo_state == TEMPO_FOLLOWING || !auto_armed)
            arm(beat_enabled, 1);
        return;
    }
    if (reference & TEMPO_REF_BUSY) {
        if (auto_wait(playing, 0))
            return;
        release_pitch("PEER SYNC ON");
        return;
    }
    if (beat_enabled && usbb_tempo_state == TEMPO_FOLLOWING && playing &&
        ((reference & TEMPO_REF_MASTER_NUDGE) ||
         (jog_moved && !C850_JOG_TOUCHED && !C850_AUDIO_REVERSE))) {
        /* Let the stock jog bend set the new phase while retaining live BPM sync. */
        leave_beat_sync();
    }
    if ((state != C850_STATE_PLAYING && state != C850_STATE_LOOPING) ||
        !(reference & TEMPO_REF_REVISION) != !beat_revision) {
        /* A pause, cue or new master starts a new phase relation. */
        beat_revision = (reference & TEMPO_REF_REVISION) != 0;
        forget_beat_anchor();
        reset_beat_tracking();
    }
    if (!(reference & TEMPO_REF_GRANTED) || !peer_bpm) {
        if (usbb_tempo_state == TEMPO_FOLLOWING &&
            (reference & (TEMPO_REF_BEAT_CONTROL | TEMPO_REF_GRANTED)) ==
                (TEMPO_REF_BEAT_CONTROL | TEMPO_REF_GRANTED)) {
            /* The bridge still names a master but its phase sample is stale,
             * as at the end of its track before its transport stops. Keep the
             * last tempo in either sync mode, slewing off any phase correction,
             * so this deck is still following when the bridge promotes it. */
            reference_at = now;
            apply_beat_bend(0, 0, pitch_limit());
        } else if (auto_wait(playing, 0))
            return;
        else if (now - reference_at >= TEMPO_GRACE_MS)
            release_pitch("NO PLAYING PEER");
        else if (beat_enabled && (reference & TEMPO_REF_BEAT_CONTROL))
            reset_beat_tracking();
        else if (usbb_tempo_state == TEMPO_FOLLOWING && (beat_enabled || usbb_beat_bend))
            apply_beat_bend(0, 0, pitch_limit());
        return;
    }
    base = usbb_grid_bpm100();
    if (!base) {
        if (auto_wait(playing, "NO BEAT GRID"))
            return;
        if (now - reference_at >= TEMPO_GRACE_MS)
            release_pitch("NO BEAT GRID");
        else if (usbb_tempo_state == TEMPO_FOLLOWING && (beat_enabled || usbb_beat_bend))
            apply_beat_bend(0, 0, pitch_limit());
        return;
    }
    if (!master_pitch(peer_bpm, base, &target)) {
        if (auto_wait(playing, "OUT OF RANGE"))
            return;
        release_pitch("OUT OF RANGE");
        return;
    }
    reference_at = now;
    /* Turning sync on picks the range. After that it only grows, when the
     * master's tempo leaves it. */
    range = C850_TEMPO_RANGE;
    limit = pitch_limit();
    if (usbb_tempo_state == TEMPO_ARMED || target < -limit || target > limit)
        range = fitting_range(target);
    limit = range_limits[range];
    if (usbb_tempo_state == TEMPO_ARMED) {
        c850_ui_flash(beat_enabled ? "BEAT ALIGN" : "TEMPO SYNC ON");
        if (!auto_armed)
            usbb_sync_wanted = 1;
        auto_armed = pitch_held = 0;
    }
    nominal_pitch = target;
    if (beat_enabled || usbb_beat_bend) {
        u32 local = 0;

        if (beat_enabled && !jog_moved && state == C850_STATE_PLAYING && !C850_AUDIO_LOOP_PLAYING)
            local = usbb_beat_clock();
        if (beat_snap_pending && local && peer_phase) {
            if (snap_to_peer(peer_phase)) {
                beat_snap_pending = 0;
                forget_beat_anchor();
            }
            /* Wait for the next sample after a jump, or try again when the
             * destination is buffered. Keep matching the master's tempo. */
            local = 0;
        }
        if (apply_beat_bend(local, peer_phase, limit)) {
            usbb_beat_jumps++;
            leave_beat_sync();
        }
    } else {
        usbb_tempo_applied_pitch = target;
    }
    usbb_tempo_state = TEMPO_FOLLOWING;
    /* Last: from here on the fader's pitch, which jumps with it, is not used. */
    set_range(range);
}

const char *usbb_tempo_status(void)
{
    if (usbb_sync_master)
        return "SYNC MASTER";
    switch (usbb_tempo_state) {
    case TEMPO_ARMED: return "SYNC WAIT";
    case TEMPO_FOLLOWING:
        if (!beat_enabled)
            return "TEMPO SYNC";
        if (usbb_beat_locked)
            return "BEAT SYNC";
        return beat_sample_valid ? "BEAT ALIGN" : "BEAT WAIT";
    case TEMPO_PICKUP: return "MATCH FADER";
    default: return 0;
    }
}

/* USB is the source in link mode, so stock lights USB and keeps PC dark. The
 * master lights both. */
void usbb_master_led(void)
{
    if (usbb_sync_master && usbb_link_mode())
        C850_LEDS_PAGE2_B5 |= C850_LED_PC;
}

void usbb_tempo_display(u32 *regs, u32 *sp)
{
    s32 pitch;
    u32 base, bpm;
    u8 sign;

    (void)regs;
    (void)sp;
    if (!owns_pitch())
        return;
    base = usbb_grid_bpm100();
    if (base && C850_BPM_STAGING != 0xFFFFu) {
        bpm = (usbb_playing_bpm100(base) + 50u) / 100u;
        C850_BPM_STAGING = bpm < 1000u ? (u16)bpm : 999u;
    }
    pitch = usbb_tempo_applied_pitch;
    sign = pitch > 0 ? 3u : pitch < 0 ? 2u : 0u;
    C850_STAGING_S18 = (C850_STAGING_S18 & ~3u) | sign;
    if (pitch < 0)
        pitch = -pitch;
    C850_PITCH_STAGING = (u16)(C850_PITCH_WIDE ? pitch / 10 : pitch);
}
