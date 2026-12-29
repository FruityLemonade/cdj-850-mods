/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * waveform (CDJ-350 MAIN 1.14): a scrolling waveform in row 2 of the track
 * view, under the title (see ../patch.py and ../../README.md).
 *
 * The CDJ-350's FL has no waveform strip, but its text is not sent as text:
 * MAIN draws every character itself. Each display pass (DisplayTask, 20 ms)
 * renders the text slot with the font at 0x0C13EB3A into two rows of 13 cells
 * (0x0C9B89F4, 0x0C9B8A48) and packs them into the panel pages 0x11..0x62.
 * The stock phase meter (0x0C0675CC) writes its own patterns to the same
 * cells. A cell is 6 bytes, 5 used: 5x7 dots, 5 bits per dot row, bottom row
 * first, bit 0 = the right dot, little endian. So 13 cells are a 65x7 bitmap.
 *
 *   waveform_meter       pool 0x0C05FCB4, called where stock draws the phase
 *                        meter: draws title + waveform instead while a
 *                        waveform view is chosen.
 *   waveform_info_scroll the INFO rotary (shared c350_info.c): clockwise past
 *                        the phase meter come the views CLOSE, MID and MEDIUM.
 *
 * Levels come from the 2400-sector PCM ring. Only slots between the oldest
 * kept sector and the write index are read: the decoder writes a slot's label,
 * then its audio, and moves the write index last (0x0C0B4B08), so those slots
 * are complete. A level is cached by the (track, frame) label of its slot.
 */
#include "c350_info.h"

#define WF_CELLS            13u
#define WF_CELL_COLS        5u
#define WF_COLS             65          /* WF_CELLS * WF_CELL_COLS */
#define WF_ROWS             7u
#define WF_PLAYHEAD         22          /* middle of the fifth cell, 1/3 of the row */

#define WF_CELLS_ROW1       ((volatile u8 *)0x0C9B89F4)
#define WF_CELLS_ROW2       ((volatile u8 *)0x0C9B8A48)
#define WF_CELL_BYTES       6u
#define WF_TEXT_ROW1        ((const volatile u8 *)0x0C9B85CE)  /* text slot, 13 characters */
#define WF_TEXT_ROW2        ((const volatile u8 *)0x0C9B85DE)
#define WF_FONT             ((const volatile u8 *)0x0C13EB3A)  /* 6 bytes per character code */

#define WF_STOCK_METER      C350_FN(0x0C0675CC, void, (void))
#define WF_METER_PAGE       C350_U8(0x0C9B8ABF)   /* the track view shows INFO page 2 */

#define WF_VIEW_OFF         0u          /* the stock phase meter */
#define WF_VIEW_CLOSE       1u          /* 3 frames a column, 2.6 s */
#define WF_VIEW_MID         2u          /* 6 frames a column, 5.2 s */
#define WF_VIEW_MEDIUM      3u          /* 12 frames a column, 10.4 s */

#define WF_SCANS_PER_PASS   100u        /* new sectors measured in one display pass */
#define WF_REUSE_PASSES     8u          /* render again at least every 160 ms */
#define WF_REF_DEFAULT      29u         /* loudness reference: about -4.5 dBFS */
#define WF_REF_MIN          24u         /* ... lowered to at most about -12 dBFS */
#define WF_REF_SECTORS      150u        /* sounding sectors measured before lowering it */
#define WF_KEY_VALID        0x80000000u

volatile u32 waveform_on = 1;
volatile u32 waveform_view;
volatile u32 waveform_renders;          /* evidence: columns rendered */
volatile u32 waveform_scans;            /* evidence: sectors measured */

static u32 wf_slot_key[C350_PCM_RING_SLOTS];
static u8 wf_slot_level[C350_PCM_RING_SLOTS];
static u8 wf_cols[WF_COLS];             /* 0..7 dots */

static u32 wf_peak, wf_sounding;        /* of the current track */

typedef struct {
    u32 source, track, length;
} wf_track;
static wf_track wf_cur;

typedef struct {
    u32 view, bin, write, oldest, ref;
} wf_inputs;
static wf_inputs wf_last;
static u32 wf_reuse;                    /* passes left that may keep wf_cols */

static void wf_reset(void)
{
    u32 i;

    for (i = 0; i < C350_PCM_RING_SLOTS; i++)
        wf_slot_key[i] = 0;
    wf_peak = 0;
    wf_sounding = 0;
    wf_reuse = 0;
}

/* ---- levels ---- */

/* 1.5 dB steps from -46.5 dBFS to -3 dBFS (as the CDJ-850's waveform). */
static const u16 wf_steps[30] = {
    0x009B, 0x00B8, 0x00DB, 0x0104, 0x0135, 0x0170, 0x01B5, 0x0207, 0x0269, 0x02DD,
    0x0368, 0x040C, 0x04D0, 0x05B8, 0x06CC, 0x0814, 0x0999, 0x0B68, 0x0D8F, 0x101D,
    0x1327, 0x16C3, 0x1B0D, 0x2027, 0x2636, 0x2D6B, 0x35FA, 0x4027, 0x4C3F, 0x5A9F,
};

/* Amplitude to level: 0 = silence, 1..31. */
u32 waveform_level(u32 amp)
{
    u32 k = 0;

    if (amp < 0x48u)
        return 0;
    while (k < 30u && amp > wf_steps[k])
        k++;
    return k + 1u;
}

/* Level to dots against the track's reference. Buffered audio is always at
 * least one dot (the baseline). 3 dB a dot at the top, so that beats stand out
 * of the sound between them; more at the bottom, so that quiet parts show. */
u32 waveform_dots(u32 level, u32 ref)
{
    static const u8 first[6] = { 17, 21, 24, 26, 28, 30 };  /* of 2..7 dots */
    u32 k = 0;

    if (level == 0)
        return 1;
    level += 31u - ref;
    while (k < 6u && level >= first[k])
        k++;
    return k + 1u;
}

/* The level of one ring sector: mean and peak of 64 of its 588 stereo
 * samples, so that short hits stand out from sustained sound. */
static u32 wf_measure(u32 slot)
{
    const volatile s16 *pcm = (const volatile s16 *)(C350_PCM_RING_BASE + slot * C350_PCM_SECTOR_BYTES);
    u32 sum = 0, peak = 0, i;

    for (i = 0; i < 64u; i++, pcm += 18) {
        s32 l = pcm[0], r = pcm[1];
        u32 al = (u32)(l < 0 ? -l : l), ar = (u32)(r < 0 ? -r : r);

        if (al > peak)
            peak = al;
        if (ar > peak)
            peak = ar;
        sum += al + ar;
    }
    return waveform_level(((sum >> 7) + peak) >> 1);
}

static u32 wf_reference(void)
{
    u32 ref = WF_REF_DEFAULT;

    if (wf_sounding >= WF_REF_SECTORS)
        ref = wf_peak < WF_REF_MIN ? WF_REF_MIN : wf_peak;
    else if (wf_peak > ref)
        ref = wf_peak;
    return ref;
}

/* ---- columns ---- */

/* The ring's read, write and oldest slot. An index may stand at 2400, one past
 * the last slot, until its next step wraps it: the write index does whenever
 * the decoder pauses there. 0 = not a ring position. */
typedef struct {
    u32 read, write, oldest;
} wf_ring;

static int wf_ring_get(wf_ring *r)
{
    r->read = C350_RING_READ_INDEX;
    r->write = C350_RING_WRITE_INDEX;
    r->oldest = C350_RING_OLDEST;
    if (r->read > C350_PCM_RING_SLOTS || r->write > C350_PCM_RING_SLOTS || r->oldest > C350_PCM_RING_SLOTS)
        return 0;
    if (r->read == C350_PCM_RING_SLOTS)
        r->read = 0;
    if (r->write == C350_PCM_RING_SLOTS)
        r->write = 0;
    if (r->oldest == C350_PCM_RING_SLOTS)
        r->oldest = 0;
    return 1;
}

static s32 wf_ring_dist(u32 from, u32 to)
{
    s32 d = (s32)to - (s32)from;

    return d < 0 ? d + (s32)C350_PCM_RING_SLOTS : d;
}

/* One column: the `step` frames from f0. 0 = none of them is buffered.
 * *budget: how many sectors may still be measured in this pass. */
static u32 wf_column(const wf_ring *r, s32 f0, s32 step, s32 read_frame, u32 ref, u32 *budget)
{
    s32 ahead = wf_ring_dist(r->read, r->write), behind = wf_ring_dist(r->oldest, r->read);
    u32 n = 0, sum = 0, max = 0, level;
    s32 f;

    for (f = f0; f < f0 + step; f++) {
        s32 delta = f - read_frame, s;
        u32 key;

        if (f < 0 || delta < -behind || delta >= ahead)
            continue;
        s = (s32)r->read + delta;
        if (s < 0)
            s += (s32)C350_PCM_RING_SLOTS;
        else if (s >= (s32)C350_PCM_RING_SLOTS)
            s -= (s32)C350_PCM_RING_SLOTS;
        if (c350_ring_sector_to_frame(s) != (u32)f || c350_sector_track(s) != wf_cur.track)
            continue;
        key = WF_KEY_VALID | (wf_cur.track & 0x7FFu) << 20 | ((u32)f & 0xFFFFFu);
        if (wf_slot_key[s] != key) {
            if (*budget == 0)
                continue;
            (*budget)--;
            level = wf_measure((u32)s);
            wf_slot_level[s] = (u8)level;
            wf_slot_key[s] = key;
            waveform_scans++;
            if (level)
                wf_sounding++;
            if (level > wf_peak)
                wf_peak = level;
        }
        level = wf_slot_level[s];
        n++;
        sum += level;
        if (level > max)
            max = level;
    }
    if (n == 0)
        return 0;
    /* wider columns lean towards the mean, or every one holds a kick */
    if (step == 6)
        max = (max * 2u + sum / n) / 3u;
    else if (step == 12)
        max = (max + sum * 2u / n) / 3u;
    return waveform_dots(max, ref);
}

static void wf_render(u32 view)
{
    s32 step = view == WF_VIEW_CLOSE ? 3 : view == WF_VIEW_MID ? 6 : 12;
    u32 budget = WF_SCANS_PER_PASS;
    s32 col, read_frame;
    wf_ring ring;
    wf_inputs in;
    wf_track t;

    if (!wf_ring_get(&ring)) {
        for (col = 0; col < WF_COLS; col++)
            wf_cols[col] = 0;
        wf_reuse = 0;
        return;
    }
    t.source = C350_SOURCE_INDEX;
    t.track = c350_sector_track((int)ring.read);
    t.length = C350_TRACK_LENGTH;
    if (t.source != wf_cur.source || t.track != wf_cur.track || t.length != wf_cur.length) {
        wf_cur = t;
        wf_reset();
    }

    in.view = view;
    /* whole columns: a sound keeps its shape while it moves across the row */
    in.bin = C350_PLAY_FRAME / (u32)step;
    in.write = ring.write;
    in.oldest = ring.oldest;
    in.ref = wf_reference();
    if (wf_reuse && in.view == wf_last.view && in.bin == wf_last.bin && in.write == wf_last.write &&
        in.oldest == wf_last.oldest && in.ref == wf_last.ref) {
        wf_reuse--;
        return;
    }
    wf_last = in;
    read_frame = (s32)c350_ring_sector_to_frame((int)ring.read);
    for (col = 0; col < WF_COLS; col++)
        wf_cols[col] = (u8)wf_column(&ring, ((s32)in.bin + col - WF_PLAYHEAD) * step, step, read_frame, in.ref, &budget);
    wf_reuse = budget ? WF_REUSE_PASSES : 0;
    waveform_renders++;
}

/* ---- cells ---- */

static void wf_draw_text(volatile u8 *cells, const volatile u8 *text)
{
    u32 i, k;

    for (i = 0; i < WF_CELLS; i++)
        for (k = 0; k < WF_CELL_BYTES; k++)
            cells[i * WF_CELL_BYTES + k] = WF_FONT[text[i] * WF_CELL_BYTES + k];
}

static int wf_text_blank(const volatile u8 *text)
{
    u32 i;

    for (i = 0; i < WF_CELLS; i++)
        if (text[i] != ' ' && text[i] != 0x0A && text[i] != 0)
            return 0;
    return 1;
}

/* Columns of 0..7 dots to 13 cells; the playhead column is drawn inverted. */
static void wf_draw_columns(volatile u8 *cells)
{
    u32 cell, c, row, bit;

    for (cell = 0; cell < WF_CELLS; cell++) {
        u8 out[WF_CELL_BYTES] = { 0 };

        for (c = 0; c < WF_CELL_COLS; c++) {
            u32 col = cell * WF_CELL_COLS + c, dots = (1u << wf_cols[col]) - 1u;

            if (col == WF_PLAYHEAD)
                dots ^= (1u << WF_ROWS) - 1u;
            for (row = 0; row < WF_ROWS; row++) {
                if (dots & (1u << row)) {
                    bit = row * WF_CELL_COLS + (WF_CELL_COLS - 1u - c);
                    out[bit >> 3] |= (u8)(1u << (bit & 7u));
                }
            }
        }
        for (c = 0; c < WF_CELL_BYTES; c++)
            cells[cell * WF_CELL_BYTES + c] = out[c];
    }
}

/* ---- hooks ---- */

/* The tests of the stock phase meter (0x0C0675CC): INFO page 2 of the track
 * view, no UTILITY, no other message on the display. */
static int wf_meter_shown(void)
{
    u32 utility = C350_U8(0x0C1CAF1A);

    return C350_U8(0x0C1CAF1D) != 1 && utility != 2 && utility != 3 && C350_U8(0x0CD4843D) != 1 &&
           C350_U8(0x0C9B8AEB) == 0 && WF_METER_PAGE == 1;
}

/* Pool 0x0C05FCB4 (read at 0x0C05FC74), every display pass. */
void waveform_meter(void)
{
    u32 view = waveform_view, state = C350_PLAYER_STATE;

    if (!waveform_on || view == WF_VIEW_OFF || !wf_meter_shown()) {
        WF_STOCK_METER();
        return;
    }
    if (state < 2 || state >= 10) {     /* no track: the audio in the ring is going */
        wf_reset();
        WF_STOCK_METER();
        return;
    }
    wf_draw_text(WF_CELLS_ROW1, WF_TEXT_ROW1);
    if (!wf_text_blank(WF_TEXT_ROW2)) { /* the firmware has text for the row */
        wf_draw_text(WF_CELLS_ROW2, WF_TEXT_ROW2);
        return;
    }
    wf_render(view);
    wf_draw_columns(WF_CELLS_ROW2);
}

/* The INFO rotary (c350_info.c). Stock ends at page 2, the phase meter; the
 * waveform views follow it. 1 = the click is used up. */
int waveform_info_scroll(u32 dir)
{
    if (!waveform_on || C350_INFO_PAGE != 2) {
        waveform_view = WF_VIEW_OFF;
        return 0;
    }
    if (dir == 1u) {
        if (waveform_view < WF_VIEW_MEDIUM)
            waveform_view++;
        return 1;
    }
    if (waveform_view == WF_VIEW_OFF)
        return 0;
    waveform_view--;
    return 1;
}
