/* SPDX-License-Identifier: GPL-2.0-or-later */
/* INFO Page 2 navigation is based on the vendored CDJ-850 phase_meter mod. */
#include "c850_ui.h"
#include "phase_meter.h"
#include "tempo_sync.h"

#define PM_GRID_VALID   C850_U32(C850_GRID_CTX + 0x70u)
#define DSP_SPEED_ONE  0x080000u
#define DSP_SPEED_MASK 0x3FFFFFu /* SHI word 1 without Master Tempo */

/* Read the resident PQTZ window without paging it in from the USB volume. */
static int pm_grid_position(u32 ms, u32 *window, u32 *count, u32 *index)
{
    u32 page = C850_GRID_WINDOW_INDEX;
    u32 first = page * 500u, total = C850_GRID_BEAT_COUNT;
    u32 n, lo, hi;

    if (C850_IS_USB_MODE != 1 || PM_GRID_VALID != 1u || total <= first)
        return 0;
    n = total - first;
    if (n > 1000u)
        n = 1000u;
    if ((ms < C850_GRID_TIME_MS(0) && page != 0u) ||
        (ms >= C850_GRID_TIME_MS(n - 1u) && first + n < total))
        return 0;

    lo = 0;
    hi = n;
    while (hi - lo > 1u) {
        u32 mid = (lo + hi) / 2u;
        if (C850_GRID_TIME_MS(mid) <= ms)
            lo = mid;
        else
            hi = mid;
    }
    *window = page;
    *count = n;
    *index = lo;
    return 1;
}

static u32 pm_beat_duration(u32 index, u32 count, u32 start)
{
    u32 next = index + 1u < count ? C850_GRID_TIME_MS(index + 1u) : 0;
    u32 bpm = C850_GRID_BPM100(index);
    u32 duration = next > start ? next - start : bpm ? 6000000u / bpm : 0;

    return duration >= 50u && duration <= 6000u ? duration : 0;
}

/* Playing: the block the feeder reads next (1.9 ms), which play_frame trails
 * by up to about 19 ms. Stopped, or with a pointer outside its sector: the
 * frame, because the pause stutter moves the pointer. */
static u32 pm_current_ms(void)
{
    u8 state = C850_PLAYER_STATE;

    if ((state == C850_STATE_PLAYING || state == C850_STATE_LOOPING) &&
        C850_AUDIO_STATE == 3u) {
        u32 sr, s, ptr, base, pos = 0u;
        int have = 0;

        sr = c850_irq_save();
        s = (u32)C850_RING_READ_INDEX;
        ptr = C850_PCM_READ_PTR;
        base = C850_PCM_RING_BASE + s * C850_PCM_SECTOR_BYTES;
        if (s < C850_PCM_RING_SLOTS && ptr >= base && ptr < base + C850_PCM_SECTOR_BYTES) {
            pos = c850_read_pos();
            have = pos < 0x10000000u;
        }
        c850_irq_restore(sr);
        if (have)
            return (pos / 21u) * 40u + ((pos % 21u) * 40u + 10u) / 21u;
    }
    return C850_PLAY_FRAME * 40u / 3u;
}

static u32 pm_grid_clock(u32 *base_bpm, u32 speed)
{
    u32 ms = pm_current_ms();
    u32 window, n, index, start, duration, beat, bpm;
    s32 offset;

    *base_bpm = 0;
    if (!pm_grid_position(ms, &window, &n, &index))
        return 0;
    start = C850_GRID_TIME_MS(index);
    beat = C850_GRID_BEAT_IN_BAR(index);
    if (beat < 1u || beat > 4u)
        return 0;
    duration = pm_beat_duration(index, n, start);
    if (!duration)
        return 0;
    bpm = C850_GRID_BPM100(index);
    if (PM_GRID_VALID != 1u || C850_GRID_WINDOW_INDEX != window)
        return 0;
    *base_bpm = bpm ? bpm : (6000000u + duration / 2u) / duration;
    offset = (s32)(ms - start) % (s32)(4u * duration);
    if (offset < 0)
        offset += 4u * duration;
    if (speed) {
        u32 period = (duration * DSP_SPEED_ONE + speed / 2u) / speed;
        u32 phase = ((beat - 1u) * PHASE_BEAT + (u32)offset * PHASE_BEAT / duration) & PHASE_MASK;
        if (period >= 100u && period <= 3000u)
            return phase << 16 | period;
    }
    return 0;
}

static int pm_snap_delta(u32 pos, u32 phase, u32 index, u32 count, s32 *delta)
{
    u32 start = C850_GRID_TIME_MS(index);
    u32 duration = pm_beat_duration(index, count, start);
    /* Seven PCM blocks per 75 Hz frame gives 21 blocks per 40 ms. */
    u32 scale = 40u * PHASE_BEAT;
    u32 target;

    if (!duration)
        return 0;
    target = start / 40u * 21u +
        (((start % 40u) * PHASE_BEAT + duration * phase) * 21u + scale / 2u) / scale;
    *delta = (s32)target - (s32)pos;
    return 1;
}

/* Find the closest occurrence of the master's fractional beat. Adjacent
 * intervals can have different lengths on a variable grid. */
int usbb_grid_snap_delta(u32 pos, u32 phase, s32 *delta)
{
    u32 ms = pos / 21u * 40u + pos % 21u * 40u / 21u;
    u32 window, n, index;
    s32 current, adjacent;

    if (!pm_grid_position(ms, &window, &n, &index) ||
        !pm_snap_delta(pos, phase, index, n, &current))
        return 0;
    if (((current < 0 && index + 1u < n) || (current > 0 && index > 0)) &&
        pm_snap_delta(pos, phase, current < 0 ? index + 1u : index - 1u, n, &adjacent)) {
        s32 distance = current < 0 ? -current : current;
        s32 other_distance = adjacent < 0 ? -adjacent : adjacent;
        if (other_distance < distance)
            current = adjacent;
    } else {
        /* Don't substitute a long jump when the nearest occurrence could
         * lie outside the resident grid or before the first beat. */
        u32 duration = pm_beat_duration(index, n, C850_GRID_TIME_MS(index));
        if ((u32)(current < 0 ? -current : current) > duration * 21u / 80u)
            return 0;
    }
    if (PM_GRID_VALID != 1u || C850_GRID_WINDOW_INDEX != window)
        return 0;
    *delta = current;
    return 1;
}

u32 usbb_grid_clock(void)
{
    u32 base;

    return pm_grid_clock(&base, DSP_SPEED_ONE);
}

u32 usbb_grid_bpm100(void)
{
    u32 base;

    pm_grid_clock(&base, DSP_SPEED_ONE);
    return base;
}

u32 usbb_phase_sample(u32 *bpm100)
{
    u8 state = C850_PLAYER_STATE;

    *bpm100 = 0;
    if ((state == C850_STATE_PLAYING || state == C850_STATE_LOOPING) &&
        C850_AUDIO_STATE == 3 && !C850_AUDIO_REVERSE && !C850_SPEED_SUBSTATE) {
        /* The phase estimate follows the stock DSP rate during a rim nudge.
         * Keep BPM at the underlying pitch so the follower's tempo stays put. */
        u32 base, clock = pm_grid_clock(&base, C850_DSP_TARGET_SPEED & DSP_SPEED_MASK);
        if (clock)
            *bpm100 = usbb_playing_bpm100(base);
        return clock;
    }
    return 0;
}

u32 usbb_beat_clock(void)
{
    u32 base;

    if (C850_AUDIO_STATE == 3 && !C850_AUDIO_REVERSE && !C850_SPEED_SUBSTATE &&
        !C850_JOG_TOUCHED && !(C850_K0 & (C850_K0_CUE | C850_K0_REV |
                                        C850_K0_SEARCH_REV | C850_K0_SEARCH_FWD)))
        return pm_grid_clock(&base, C850_DSP_TARGET_SPEED & DSP_SPEED_MASK);
    return 0;
}

enum { MODE_TITLE = 10, MODE_INFO = 11, COLUMNS = 100, DISPLAY_BEATS = 8, CENTER_COL = 50 };
#define PM_BLANK1      0xADu
/* With a track loaded, the panel starts a text row at column 8 of the title view,
 * and at 1 without the icon column, which leaves it 99 dots. The strips below
 * start at 0. While no track is ready it centers the rows instead, so a row is
 * filled to its 99 dots (photos and video of a CDJ-850). */
#define TEXT_START     1u
#define TX_FRAME(i) ((volatile u8 *)(0x0C9D07D0u + (i) * 16u))
#define TX_LAST        C850_U32(0x0C9D0AC0)
#define TX_TEXT_LAST   C850_U8(0x0C9D0B15)
#define RED_SEQUENCE   C850_U8(0x0C9D1200)
#define RED_DIRTY      C850_U32(0x0C9D1214)

static u8 pm_open;
static u8 pm_toggled;
static u32 pm_local, pm_peer;

int usbb_phase_active(void)
{
    return pm_open;
}

int usbb_phase_available(void)
{
    return usbb_link_mode() && C850_IS_USB_MODE == 1 &&
           !c850_ui_flag(C850_UI_FLAG_PHASE_METER_OFF);
}

void usbb_phase_toggle(void)
{
    if (!usbb_phase_available() || C850_DISPLAY_MODE != MODE_TITLE || C850_INFO_CURSOR >= 2u) {
        pm_toggled = 0;
        pm_open = 0;
        return;
    }
    pm_toggled = !pm_toggled;
    if (!pm_toggled) {
        pm_open = 0;
        C850_WAVEFORM_CHANGED = 1u;
        RED_DIRTY = 1u;
    }
}

static unsigned pm_column(u32 clock, unsigned beat)
{
    unsigned span = DISPLAY_BEATS * PHASE_BEAT;
    unsigned distance = (span + beat * PHASE_BEAT - (clock >> 16)) % span;

    return (CENTER_COL + distance * COLUMNS / span) % COLUMNS;
}

static void pm_row(int r, u8 type, const char *text)
{
    volatile u8 *row = (volatile u8 *)C850_MATRIX_ROW(r);
    volatile u8 *source = (volatile u8 *)C850_ROW_SOURCE(r);
    unsigned n;

    row[0] = (u8)(r + 1);
    row[1] = type;
    row[2] = row[3] = 0;
    for (n = 0; text[n]; n++) {
        row[5 + n] = (u8)text[n];
        source[n] = (u8)text[n];
    }
    source[n] = 0;
    row[4] = (u8)n;
}

/* Draw master/peer beats on a text row, in the strips' columns: 'T' for downbeats (width 6, stem at +2),
 * '|' for beats (width 2), plus a '|' center marker at CENTER_COL. */
static void pm_row_beats(int r, u32 clock)
{
    u8 m_left[DISPLAY_BEATS + 1], m_ch[DISPLAY_BEATS + 1], m_width[DISPLAY_BEATS + 1];
    unsigned count = 0, i, j, x = TEXT_START, n = 0;
    int center_covered = 0;
    char buf[96];

    if (clock) {
        for (i = 0; i < DISPLAY_BEATS; i++) {
            unsigned col = pm_column(clock, i);
            int downbeat = i % (PHASE_BAR / PHASE_BEAT) == 0;
            u8 left, ch, width;

            if (downbeat && col >= TEXT_START + 2u && col <= 96u) {
                left = (u8)(col - 2u);
                ch = 'T';
                width = 6u;
            } else if (col >= TEXT_START && col <= 98u) {
                left = (u8)col;
                ch = '|';
                width = 2u;
            } else {
                continue;
            }
            if (left <= CENTER_COL && left + width > CENTER_COL)
                center_covered = 1;
            m_left[count] = left;
            m_ch[count] = ch;
            m_width[count] = width;
            count++;
        }
    }
    if (!center_covered) {
        m_left[count] = CENTER_COL;
        m_ch[count] = '|';
        m_width[count] = 2u;
        count++;
    }
    for (i = 1; i < count; i++) {
        u8 left = m_left[i], ch = m_ch[i], width = m_width[i];
        for (j = i; j > 0 && m_left[j - 1] > left; j--) {
            m_left[j] = m_left[j - 1];
            m_ch[j] = m_ch[j - 1];
            m_width[j] = m_width[j - 1];
        }
        m_left[j] = left;
        m_ch[j] = ch;
        m_width[j] = width;
    }
    for (i = 0; i < count && n + 2u < sizeof(buf); i++) {
        unsigned gap;

        if (m_left[i] < x)
            continue;
        gap = m_left[i] - x;
        while (gap >= 3u && n + 2u < sizeof(buf)) {
            buf[n++] = ' ';
            gap -= 3u;
            x += 3u;
        }
        while (gap > 0u && n + 2u < sizeof(buf)) {
            buf[n++] = (char)PM_BLANK1;
            gap--;
            x++;
        }
        buf[n++] = (char)m_ch[i];
        x += m_width[i];
    }
    /* Fill the row, ending in a character of its own and not in a space. */
    for (; x + 3u < COLUMNS && n + 2u < sizeof(buf); x += 3u)
        buf[n++] = ' ';
    for (; x < COLUMNS && n + 2u < sizeof(buf); x++)
        buf[n++] = (char)PM_BLANK1;
    buf[n] = 0;
    pm_row(r, 0, buf);
}

static const char *pm_utility_value(void)
{
    return c850_ui_flag(C850_UI_FLAG_PHASE_METER_OFF) ? "OFF" : "ON";
}

static void pm_utility_select(void)
{
    c850_ui_set_flag(C850_UI_FLAG_PHASE_METER_OFF,
                    !c850_ui_flag(C850_UI_FLAG_PHASE_METER_OFF));
}

static const c850_ui_utility_item pm_utility_item = {
    50u, "PHASE METER", pm_utility_value, pm_utility_select,
};
C850_UI_UTILITY_ITEM(pm_utility_item);

void usbb_phase_display(u32 *regs, u32 *sp)
{
    const char *status;
    int was_open = pm_open;

    (void)regs;
    (void)sp;
    pm_open = 0;
    if (!usbb_phase_available() || C850_DISPLAY_MODE != MODE_TITLE || C850_INFO_CURSOR >= 2u) {
        pm_toggled = 0;
        goto leave;
    }
    if (!pm_toggled)
        goto leave;

    pm_local = usbb_grid_clock();
    pm_peer = usbb_phase_peer();
    status = usbb_tempo_status();
    if (!status)
        status = !pm_local ? "NO BEAT GRID" : !pm_peer ? "NO PLAYING PEER" : "YOU / PEER";
    pm_row(0, 0, status);
    pm_row_beats(1, pm_peer);
    pm_row(2, 0, "");
    /* Title mode gives the bottom matrix row to the 100-column strip packets. */
    C850_DISPLAY_MODE = MODE_TITLE;
    C850_U8(0x0C9D0AFCu) = C850_U8(0x0C9D0AFDu) = 0;
    C850_U16(0x0C9D0AFEu) = C850_U16(0x0C9D0B00u) = 0;
    C850_U8(0x0C9D0B14u) &= 0x1Fu;
    pm_open = 1;
leave:
    if (was_open && !pm_open) {
        C850_WAVEFORM_CHANGED = 1u;
        RED_DIRTY = 1u;
    }
}

/* Emit the two auxiliary displays just before MAIN publishes the TX length.
 * The stock serializer still owns the header, text rows and SCIF1 checksum. */
void usbb_phase_tx(void)
{
    unsigned i, beat, last = TX_TEXT_LAST;
    u8 local[COLUMNS];
    volatile u8 *frame;

    if (!pm_open || TX_FRAME(0)[2] != MODE_TITLE || last > 0x25u)
        return;

    for (i = 0; i < COLUMNS; i++)
        local[i] = 0;
    if (pm_local) {
        for (beat = 0; beat < DISPLAY_BEATS; beat++) {
            unsigned col = pm_column(pm_local, beat);
            int downbeat = beat % (PHASE_BAR / PHASE_BEAT) == 0;

            if (downbeat) {
                /* Inverted 'T' (bottom bar + tall stem) mirroring row 2's 'T'. */
                if (col >= 2u && local[col - 2u] < 1u)
                    local[col - 2u] = 1u;
                if (col >= 1u && local[col - 1u] < 1u)
                    local[col - 1u] = 1u;
                local[col] = 15u;
                if (col + 1u < COLUMNS && local[col + 1u] < 1u)
                    local[col + 1u] = 1u;
                if (col + 2u < COLUMNS && local[col + 2u] < 1u)
                    local[col + 2u] = 1u;
            } else if (local[col] < 14u) {
                local[col] = 14u;
            }
        }
    }
    /* Center marker on row 3, aligned with row 2 and the red strip below. */
    local[CENTER_COL] = 15u;
    i = 0;
    for (beat = 0; beat < 8; beat++) {
        unsigned b = beat == 0 ? 3u : 1u;
        frame = TX_FRAME(++last);
        frame[0] = (u8)(0x70u + beat);
        if (beat == 0) {
            frame[1] = ++C850_WAVEFORM_SEQUENCE;
            frame[2] = 0;
        }
        for (; b < 15u; b++)
            frame[b] = i < COLUMNS ? local[i++] : 0;
    }

    frame = TX_FRAME(++last);
    frame[0] = 0x60u;
    frame[1] = ++RED_SEQUENCE;
    for (i = 2; i < 15; i++)
        frame[i] = 0;
    /* Center marker on the red strip. */
    frame[2 + CENTER_COL / 8u] |= (u8)(0x80u >> (CENTER_COL % 8u));
    TX_LAST = last;
}
