/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * info_order: the loaded-track / INFO screens in the order
 *
 *   screen 1 (title view)   Track, "128.23 12A *****" (actual BPM, Camelot key, rating), waveform
 *   screen 2 (jog on)       Artist, Rating, Key
 *   screen 3                Album, Comment, then any other item
 *
 * instead of stock Track, Artist, waveform / Album, BPM, Comment / Key, Rating.
 * See ../patch.py and docs/cdj850-modding.md section 4b.8.
 *
 * Where the order comes from (MAIN 1.13, traced): when a USB track loads, the
 * track-metadata reader (0x0C0387xx) appends the code of each field it gets to
 * a list, and FUN_0C038642 copies the count and the codes into the track's DB
 * record (3 slots at 0x0C9D44D4, 0x864 bytes each, valid when +0 == 3):
 * +0x851 = count, +0x852.. = codes (rekordbox field IDs: 04 title, 07 artist,
 * 02 album, 0D BPM, 23 comment, 0F key, 0A rating, ...). The INFO screen walks
 * that list: cursor 0/1 is the title view (mode word 10), which always shows
 * the title and artist (FUN_0C0669D6 formats codes 4 and 7, row 2 is the
 * waveform); cursor >= 2 shows list entries three at a time (mode 11). Each
 * row record carries the code of its item in attr0 (byte 1).
 *
 * info_order_hook (tail of display_stage_bpm, the bpm999 span; DisplayTask,
 * after the row filler and before the text serialiser, so a row written here
 * is the one the panel gets) does two things in every pass:
 *   1. puts each valid record's list in the order above (title, BPM first:
 *      list entries 0 and 1 are the ones the title view stands for), when the
 *      list has both a title and a BPM entry; otherwise the list stays stock;
 *   2. in the title view of a track whose list is in that order, shows in row 1
 *      (attr0 0x0D, the BPM item) instead of the artist: the BPM the deck plays
 *      with two decimals, the key in Camelot notation and the rating as asterisks.
 *        BPM  mods/bpm_decimals' grid value at the current beat when that mod
 *             is built and the grid gave the tempo (bpm_decimals_actual_x100,
 *             weak here), else the record's BPMx100 (+0x1C) times the pitch.
 *        key  the record's key text (+0x730, what the INFO key item shows:
 *             "Am", "F#m", "Db", "8A" or Open Key "1m"), as Camelot; with
 *             MASTER TEMPO off it moves by the semitones the pitch is away
 *             from 0 (nearest semitone; +1 semitone = +7 on the wheel).
 *        rating  filled stars in the record's INFO item, one asterisk per star.
 *      Row and text source are both written (the source is not in the stock
 *      "NNN.N bpm" form, so bpm_decimals leaves the row alone).
 * The database request wrapper enables the USB rating field for the stock
 * metadata builder. The display hook only reorders the resulting fields.
 */
#include "c850.h"
#include "c850_ui.h"

#define IO_RECORDS          0x0C9D44D4u          /* 3 DB records of loaded tracks */
#define IO_RECORD_SIZE      0x864u
#define IO_RECORD_VALID     3u                   /* +0: 3 = in use (FUN_0C073F7C) */
#define IO_REC_TRACK(rec)   C850_S16((rec) + 0x14)
#define IO_REC_BPM_OK(rec)  C850_U32((rec) + 0x18)   /* FUN_0C0745F8: 1 = the BPM item has a value */
#define IO_REC_TENTHS(rec)  C850_U32((rec) + 0x1C)   /* FUN_0C07460C: DB tempo, BPM x 100 [emu: 12800] */
#define IO_REC_COUNT(rec)   C850_U8((rec) + 0x851)
#define IO_REC_ITEM(rec, i) C850_U8((rec) + 0x852 + (i))
#define IO_MAX_ITEMS        18                   /* FUN_0C038642 copies 18 bytes */
#define IO_TRACK            C850_S16(0x0C9D1D96) /* track the INFO screens show */
#define IO_DISPLAY_MODE     C850_U32(0x0C9D0AF8)
#define IO_MODE_TITLE       10
#define IO_ROW_SOURCE(r)    (0x0C9D196F + (r) * 0x100)

#define IO_CODE_TITLE       0x04
#define IO_CODE_ARTIST      0x07
#define IO_CODE_RATING      0x0A
#define IO_CODE_BPM         0x0D
#define IO_TEXT_MAX         32
#define IO_RATED_ROW_MAX    16                   /* full BPM, Camelot key and five stars */

/* The wanted order; codes not named here follow in their stock order. */
static const u8 io_order[] = { 0x04 /* title */, 0x0D /* BPM */,
                               0x13, 0x14, 0x15 /* usbb_link phase meter Page 2 */,
                               0x07 /* artist */, IO_CODE_RATING,
                               0x0F /* key */, 0x02 /* album */, 0x23 /* comment */ };

volatile u32 info_order_on = 1;        /* run-time switch: 0 = stock */
volatile u32 info_order_lists;         /* lists put in order (evidence, tests) */
volatile u32 info_order_rows;          /* title-view rows rewritten with the BPM */

/* Order list[0..n) into out; 0 when the list has no title or no BPM entry. */
int info_order_sort(const volatile u8 *list, int n, u8 *out)
{
    u8 used[IO_MAX_ITEMS];
    int i, k, m = 0, title = 0, bpm = 0;

    if (n < 0 || n > IO_MAX_ITEMS)
        return 0;
    for (i = 0; i < n; i++) {
        used[i] = 0;
        title |= list[i] == IO_CODE_TITLE;
        bpm |= list[i] == IO_CODE_BPM;
    }
    if (!title || !bpm)
        return 0;
    for (k = 0; k < (int)sizeof(io_order); k++)
        for (i = 0; i < n; i++)
            if (!used[i] && list[i] == io_order[k]) {
                out[m++] = list[i];
                used[i] = 1;
                break;
            }
    for (i = 0; i < n; i++)
        if (!used[i])
            out[m++] = list[i];
    return 1;
}

static u8 io_orig[3][IO_MAX_ITEMS];
static u8 io_orig_n[3];
static s16 io_orig_track[3];
static u8 io_orig_valid[3];

/* Put one record's list in order (written only when it differs). */
static void io_order_record(int slot, u32 rec)
{
    u8 out[IO_MAX_ITEMS];
    int i, n = IO_REC_COUNT(rec), same = 1;
    s16 track = IO_REC_TRACK(rec);

    if (!info_order_sort((const volatile u8 *)(rec + 0x852), n, out))
        return;
    for (i = 0; i < n; i++)
        same &= IO_REC_ITEM(rec, i) == out[i];
    if (same)
        return;
    if (!io_orig_valid[slot] || io_orig_track[slot] != track) {
        int m = 0;
        for (i = 0; i < n && i < IO_MAX_ITEMS; i++) {
            u8 c = IO_REC_ITEM(rec, i);
            if (c != 0x13 && c != 0x14 && c != 0x15)
                io_orig[slot][m++] = c;
        }
        io_orig_n[slot] = (u8)m;
        io_orig_track[slot] = track;
        io_orig_valid[slot] = 1;
    }
    for (i = 0; i < n; i++)
        IO_REC_ITEM(rec, i) = out[i];
    info_order_lists++;
}

static void io_restore_record(int slot, u32 rec)
{
    int i, n;

    if (!io_orig_valid[slot] || io_orig_track[slot] != IO_REC_TRACK(rec))
        return;
    n = io_orig_n[slot];
    for (i = 0; i < n; i++)
        IO_REC_ITEM(rec, i) = io_orig[slot][i];
    IO_REC_COUNT(rec) = (u8)n;
    if (IO_REC_TRACK(rec) == IO_TRACK)
        C850_INFO_COUNT = (u8)n;
    io_orig_valid[slot] = 0;
}

/* The 0x2002 server request builds and caches its metadata synchronously.
 * Enable the rating field for that request when USB INFO has it disabled.
 * The stock builder reads the rating with the other
 * fields and adds its normal type 0x0A item to the response. */
int info_order_track_info(u32 db, u32 request, u32 selection, u32 args)
{
    int (*stock)(u32, u32, u32, u32) = C850_FN(C850_DB_TRACK_INFO, int, (u32, u32, u32, u32));
    int result;

    if (!info_order_on || c850_ui_flag(C850_UI_FLAG_INFO_ORDER_OFF) ||
        (selection & 0xFFFFu) != C850_DB_USB_INFO || C850_DB_USB_INFO_RATING(db))
        return stock(db, request, selection, args);

    C850_DB_USB_INFO_RATING(db) = 1;
    result = stock(db, request, selection, args);
    C850_DB_USB_INFO_RATING(db) = 0;
    return result;
}

/* ---- BPM, key and rating text ---- */

#define IO_REC_KEY(rec)     ((rec) + 0x730)      /* key text, NUL-terminated (FUN_0C074824 case 0x0F) */
#define IO_KEY_MAX          16

/* mods/bpm_decimals: the actual BPM x100 from the grid, 0 when it cannot say
 * (no grid gave the tempo). Weak default for builds without that mod. */
u32 bpm_decimals_actual_x100(void) __attribute__((weak, noinline));
u32 bpm_decimals_actual_x100(void)
{
    return 0;
}

/* round(bpm100 * (10000 + pitch) / 10000); pitch in 1/100 %, +-100 % at most. */
u32 info_order_x100(u32 bpm100, s32 pitch)
{
    u32 x;

    if (pitch < -10000)
        pitch = -10000;
    if (pitch > 10000)
        pitch = 10000;
    x = (bpm100 * (u32)(10000 + pitch) + 5000u) / 10000u;
    return x > 99999u ? 99999u : x;
}

/* Pitch thresholds (1/100 %) of semitones 1..12: ratio 2^((k - 1/2) / 12). */
static const s16 io_semi_up[12] = { 294, 906, 1554, 2241, 2969, 3740, 4557, 5423, 6340, 7311, 8341, 9431 };
static const s16 io_semi_down[12] = { -285, -830, -1345, -1831, -2289, -2722, -3131, -3516, -3880, -4224,
                                      -4548, -4854 };

/* Semitones the pitch moves the key, to the nearest one (-12..12). */
int info_order_semitones(s32 pitch)
{
    int k = 0;

    if (pitch > 0) {
        while (k < 12 && pitch >= io_semi_up[k])
            k++;
        return k;
    }
    while (k < 12 && pitch <= io_semi_down[k])
        k++;
    return -k;
}

/* Parse a key text into Camelot (number 1..12, minor = A); 0 if it is none.
 * Accepts classic ("Am", "F#m", "Dbm", "C", "Ebmaj", "Amin"), Camelot ("8A",
 * "12b") and Open Key ("1m", "6d"). */
int info_order_camelot(const volatile u8 *t, int *minor)
{
    static const u8 pc_of[7] = { 9, 11, 0, 2, 4, 5, 7 };  /* A..G */
    int i = 0, n = 0, pc;
    u8 c;

    while (t[i] == ' ')
        i++;
    c = t[i];
    if (c >= '0' && c <= '9') {
        while (t[i] >= '0' && t[i] <= '9' && n < 100)
            n = n * 10 + (t[i++] - '0');
        c = t[i] | 0x20;
        if (n < 1 || n > 12)
            return 0;
        if (c == 'a' || c == 'b') {          /* Camelot */
            *minor = c == 'a';
            return n;
        }
        if (c == 'm' || c == 'd') {          /* Open Key: 1m = Am = 8A */
            *minor = c == 'm';
            return (n - 1 + 7) % 12 + 1;
        }
        return 0;
    }
    c |= 0x20;
    if (c < 'a' || c > 'g')
        return 0;
    pc = pc_of[c - 'a'];
    i++;
    if (t[i] == '#') {                       /* "F#m" */
        pc++;
        i++;
    } else if (t[i] == 'b') {                /* "Bb", "Ebm": the note letter is upper case */
        pc += 11;
        i++;
    }
    pc %= 12;
    *minor = t[i] == 'm' && t[i + 1] != 'a';  /* "m", "min"; not "maj" */
    return (int)((7u + 7u * (u32)(pc + 12 - (*minor ? 9 : 0))) % 12u) + 1;
}

/* Camelot number moved by s semitones (+1 semitone = +7 on the wheel). */
int info_order_camelot_shift(int n, int s)
{
    u32 v;

    if (s < -12)
        s = -12;
    if (s > 12)
        s = 12;
    v = (u32)(n - 1) + 7u * (u32)(s + 12);   /* unsigned: no negative operand of % */
    return (int)(v % 12u) + 1;
}

static int io_put_u(u8 *out, u32 v)
{
    u8 digits[10];
    int k = 0, len = 0;

    do {
        digits[k++] = (u8)('0' + v % 10u);
        v /= 10u;
    } while (v && k < 10);
    while (k)
        out[len++] = digits[--k];
    return len;
}

static int io_rating(u32 rec)
{
    const volatile u8 *text = (const volatile u8 *)C850_INFO_RATING_TEXT(rec);
    int i, n = IO_REC_COUNT(rec), stars = 0;

    for (i = 0; i < n && i < IO_MAX_ITEMS; i++) {
        if (IO_REC_ITEM(rec, i) == IO_CODE_RATING) {
            for (i = 0; i < C850_INFO_RATING_MAX && text[i]; i++)
                stars += text[i] == C850_INFO_RATING_FILLED;
            return stars;
        }
    }
    return 0;
}

/* The parts that have a value, separated by spaces. Returns the length. */
int info_order_title_text(u8 *out, u32 x100, int bpm_ok, const volatile u8 *key,
                          int mt_on, s32 pitch, int stars)
{
    int len = 0, n, minor = 0, i, key_limit = IO_TEXT_MAX - 1;

    if (stars < 0 || stars > C850_INFO_RATING_MAX)
        stars = 0;
    if (stars)
        key_limit = IO_RATED_ROW_MAX - 3;

    if (bpm_ok) {
        len += io_put_u(out + len, x100 / 100u);
        out[len++] = '.';
        out[len++] = (u8)('0' + x100 / 10u % 10u);
        out[len++] = (u8)('0' + x100 % 10u);
    }
    if (key[0]) {
        if (len)
            out[len++] = ' ';
        n = info_order_camelot(key, &minor);
        if (n) {
            if (!mt_on)
                n = info_order_camelot_shift(n, info_order_semitones(pitch));
            len += io_put_u(out + len, (u32)n);
            out[len++] = minor ? 0x81u : 0x82u; /* small capital A / B */
        } else {                               /* not a key we know: as it is */
            for (i = 0; i < IO_KEY_MAX && len < key_limit && key[i]; i++)
                out[len++] = key[i];
        }
    }
    if (stars) {
        if (len)
            out[len++] = ' ';
        out[len++] = 0x04u;                    /* filled star */
        out[len++] = (u8)('0' + stars);
    }
    out[len] = 0;
    return len;
}

/* The record of the track the INFO screens show, 0 if none is in the table. */
static u32 io_shown_record(void)
{
    u32 rec = IO_RECORDS;
    int i;

    for (i = 0; i < 3; i++, rec += IO_RECORD_SIZE)
        if (C850_U32(rec) == IO_RECORD_VALID && IO_REC_TRACK(rec) == IO_TRACK)
            return rec;
    return 0;
}

extern int usbb_phase_active(void) __attribute__((weak));
extern u32 usbb_master_key(void) __attribute__((weak));
extern u32 usbb_grid_clock(void) __attribute__((weak));
extern u32 usbb_phase_peer(void) __attribute__((weak));
extern const char *usbb_tempo_status(void) __attribute__((weak));

#define IO_ROW_DOTS         99u
#define IO_BLANK1           0xADu
#define IO_SCROLL_STEP_MS   160u
#define IO_SCROLL_END_MS    1000u
#define IO_LINE_MAX         112

/* Panel glyph advance in dots (matches track_list.c). */
static u32 io_advance(u8 c)
{
    static const u8 capitals[] = {      /* 0x80..0x9F, small capitals */
        6, 4, 4, 4, 4, 3, 3, 4, 4, 2, 5, 4, 4, 4, 5, 4,
        4, 5, 4, 3, 4, 4, 4, 4, 4, 4, 4, 3, 3, 0, 0, 0,
    };

    if (c >= 0x80u && c < 0xA0u)
        return capitals[c - 0x80u];
    if (c >= 0xE0u && c < 0xF0u)
        c = (u8)(c - 0x20u);
    switch (c) {
    case 0xA9: case 0xAD: case 0xAE: case 0xB6: case 0xBC: case 0xBE:
        return 1;
    case '!': case '|': case 0xA1: case 0xA6:
        return 2;
    case ' ': case '\'': case ',': case '.': case ':': case ';': case 0xB7: case 0xCC: case 0xCD:
        return 3;
    case '"': case '(': case ')': case 'I': case '[': case ']': case '`': case 'i': case 'l':
    case '{': case '}': case 0xB0: case 0xB2: case 0xB3: case 0xB4: case 0xB8: case 0xB9:
    case 0xCE: case 0xCF:
        return 4;
    case 0x06: case 0x07: case '<': case '>': case 'c': case 'j': case 'k': case '~':
        return 5;
    }
    return c >= 0x0Fu && c < 0x20u ? 0 : 6;
}

static int io_pad_dots(u8 *out, int pos, u32 dots, int limit)
{
    while (dots >= 3u && pos < limit) {
        out[pos++] = ' ';
        dots -= 3u;
    }
    while (dots > 0u && pos < limit) {
        out[pos++] = IO_BLANK1;
        dots--;
    }
    return pos;
}

static int io_keys_fit(u32 a, u32 b)
{
    u32 d;

    if (a < 2u || b < 2u || a > 25u || b > 25u)
        return 0;
    if (a / 2u == b / 2u)
        return 1;
    d = (a / 2u + 12u - b / 2u) % 12u;
    return (a & 1u) == (b & 1u) && (d == 1u || d == 11u);
}

/* Format key for row 1: "[!]12A" with small A/B (max 18 dots). */
static int io_format_key(u8 *out, const volatile u8 *key, int mt_on, s32 pitch, u32 *dots)
{
    int len = 0, minor = 0, n, i;
    u32 d = 0;

    if (!key[0]) {
        *dots = 0;
        return 0;
    }
    n = info_order_camelot(key, &minor);
    if (n) {
        u32 rank;

        if (!mt_on)
            n = info_order_camelot_shift(n, info_order_semitones(pitch));
        rank = (u32)n * 2u + (minor ? 0u : 1u);
        if (usbb_master_key && io_keys_fit(rank, usbb_master_key()))
            out[len++] = '!';
        len += io_put_u(out + len, (u32)n);
        out[len++] = minor ? 0x81u : 0x82u;
    } else {
        for (i = 0; i < 3 && key[i]; i++)
            out[len++] = key[i];
    }
    for (i = 0; i < len; i++)
        d += io_advance(out[i]);
    *dots = d;
    return len;
}

static int io_title_fits(const u8 *title, int tlen, int from, u32 max_dots)
{
    u32 used = 0;
    int i;

    for (i = from; i < tlen; i++) {
        used += io_advance(title[i]);
        if (used > max_dots)
            return 0;
    }
    return 1;
}

#define IO_RIGHT_COL_DOTS   33u                 /* width of "128.00" */
#define IO_LEFT_COL_DOTS    (IO_ROW_DOTS - 4u - IO_RIGHT_COL_DOTS) /* 62 dots; '|' sits at col 63 */

/* Build row 0: scrolling title on the left (62 dots), "| 128.00" pinned on the right (33 dots). */
static int io_build_row0(u8 *out, u32 rec, u32 x100, int bpm_ok)
{
    static s16 scroll_track = -1;
    static u32 scroll_from, scroll_since;
    static u8 scroll_at_end;
    const volatile u8 *src = (const volatile u8 *)C850_DB_RECORD_TITLE(rec);
    u8 title[96], bpm_cell[12];
    int tlen = 0, blen = 0, len = 0, i;
    u32 bdots = 0, title_dots, used = 0, now = C850_TICK_MS;

    if (!src[0])
        src = (const volatile u8 *)IO_ROW_SOURCE(0);
    while (tlen < (int)sizeof(title) - 1 && src[tlen]) {
        title[tlen] = src[tlen];
        tlen++;
    }
    title[tlen] = 0;

    if (bpm_ok) {
        blen += io_put_u(bpm_cell + blen, x100 / 100u);
        bpm_cell[blen++] = '.';
        bpm_cell[blen++] = (u8)('0' + x100 / 10u % 10u);
        bpm_cell[blen++] = (u8)('0' + x100 % 10u);
        for (i = 0; i < blen; i++)
            bdots += io_advance(bpm_cell[i]);
    }
    title_dots = blen ? IO_LEFT_COL_DOTS : IO_ROW_DOTS;

    if (IO_TRACK != scroll_track || io_title_fits(title, tlen, 0, title_dots)) {
        scroll_track = IO_TRACK;
        scroll_from = 0;
        scroll_since = now;
        scroll_at_end = 0;
    } else if (scroll_from == 0 && !scroll_at_end) {
        if (now - scroll_since >= IO_SCROLL_END_MS) {
            scroll_from = 1u;
            scroll_since = now;
            if (io_title_fits(title, tlen, (int)scroll_from, title_dots))
                scroll_at_end = 1;
        }
    } else if (scroll_at_end) {
        if (now - scroll_since >= IO_SCROLL_END_MS) {
            scroll_from = 0;
            scroll_since = now;
            scroll_at_end = 0;
        }
    } else if (now - scroll_since >= IO_SCROLL_STEP_MS) {
        scroll_since = now;
        if ((int)scroll_from + 1 < tlen)
            scroll_from++;
        if (io_title_fits(title, tlen, (int)scroll_from, title_dots))
            scroll_at_end = 1;
    }

    for (i = (int)scroll_from; i < tlen && len < IO_LINE_MAX - 16; i++) {
        u32 w = io_advance(title[i]);
        if (used + w > title_dots)
            break;
        out[len++] = title[i];
        used += w;
    }
    if (blen) {
        len = io_pad_dots(out, len, title_dots - used, IO_LINE_MAX - blen - 12);
        out[len++] = IO_BLANK1;
        out[len++] = '|';
        out[len++] = IO_BLANK1;
        if (bdots < IO_RIGHT_COL_DOTS)
            len = io_pad_dots(out, len, IO_RIGHT_COL_DOTS - bdots, IO_LINE_MAX - blen - 1);
        for (i = 0; i < blen && len < IO_LINE_MAX - 1; i++)
            out[len++] = bpm_cell[i];
    }
    out[len] = 0;
    return len;
}

/* Beats remaining until the nearest upcoming memory cue or hot cue (1..399),
 * or 0 when none is ahead or BPM is unknown. */
static u32 io_next_cue_beats(u32 base_bpm100)
{
    u32 now_ms, best_ms = 0, ctx, beat_ms, beats;
    int found = 0;
    unsigned i, count;

    if (base_bpm100 < 2000u)
        return 0;
    now_ms = C850_PLAY_FRAME * 40u / 3u;
    count = C850_MEMCUE_COUNT;
    if (count > 10u)
        count = 10u;
    for (i = 0; i < count; i++) {
        const volatile u32 *e = (const volatile u32 *)(C850_MEMCUE_LIST + i * 0x24u);
        u32 ms;

        if (e[0] == 0xFFFFFFFFu)
            break;
        ms = e[3] * 40u / 3u;
        if (ms > now_ms && (!found || ms < best_ms)) {
            best_ms = ms;
            found = 1;
        }
    }
    ctx = C850_ANLZ_CTX;
    if (ctx >= 0x0C000000u && ctx < 0x0E000000u) {
        static const u32 hc_off[3] = { 0xF90u, 0xFC8u, 0x1000u };
        for (i = 0; i < 3u; i++) {
            u32 rec = ctx + hc_off[i];
            u32 type = C850_U32(rec + 0x1Cu);
            u32 ms = C850_U32(rec + 0x20u);

            if ((type == 1u || type == 2u) && ms > now_ms && (!found || ms < best_ms)) {
                best_ms = ms;
                found = 1;
            }
        }
    }
    if (!found)
        return 0;
    beat_ms = 6000000u / base_bpm100;
    if (!beat_ms)
        return 0;
    beats = (best_ms - now_ms + beat_ms / 2u) / beat_ms;
    if (!beats)
        beats = 1u;
    return beats > 399u ? 399u : beats;
}

/* Link mini phase meter (fixed 10 dots): "<<" / " <" (nudge back), "><" (on beat),
 * "> " / ">>" (nudge forward). Returns 0 when not linked or no peer/local grid. */
static int io_mini_phase(u8 *out)
{
    u32 local, peer;
    s32 delta;

    if (!usbb_grid_clock || !usbb_phase_peer)
        return 0;
    local = usbb_grid_clock();
    peer = usbb_phase_peer();
    if (!local || !peer)
        return 0;
    delta = (s32)((peer >> 16) & 255u) - (s32)((local >> 16) & 255u);
    if (delta >= 128)
        delta -= 256;
    else if (delta < -128)
        delta += 256;

    if (delta < -48) {
        out[0] = '<';
        out[1] = '<';
        return 2;
    }
    if (delta < -12) {
        out[0] = ' ';
        out[1] = IO_BLANK1;
        out[2] = IO_BLANK1;
        out[3] = '<';
        return 4;
    }
    if (delta <= 12) {
        out[0] = '>';
        out[1] = '<';
        return 2;
    }
    if (delta <= 48) {
        out[0] = '>';
        out[1] = ' ';
        out[2] = IO_BLANK1;
        out[3] = IO_BLANK1;
        return 4;
    }
    out[0] = '>';
    out[1] = '>';
    return 2;
}

static int io_append_sep(u8 *out, int len, u32 *used)
{
    if (!len)
        return 0;
    out[len++] = IO_BLANK1;
    out[len++] = '|';
    out[len++] = IO_BLANK1;
    *used += 4u;
    return len;
}

/* Small-capital sync badge for row 1 right column:
 * "MASTR" (19 dots) or "SYNC" (16 dots), or 0 when neither is active. */
static int io_sync_badge(u8 *out, u32 *dots)
{
    static const u8 mastr[5] = { 0x8Du, 0x81u, 0x93u, 0x94u, 0x92u }; /* MASTR */
    static const u8 sync[4]  = { 0x93u, 0x99u, 0x8Eu, 0x83u };        /* SYNC */
    const char *st;
    int i;

    *dots = 0;
    if (!usbb_tempo_status)
        return 0;
    st = usbb_tempo_status();
    if (!st || st[0] == 'M')            /* NULL or "MATCH FADER" */
        return 0;
    if (st[0] == 'S' && st[5] == 'M') { /* "SYNC MASTER" */
        for (i = 0; i < 5; i++)
            out[i] = mastr[i];
        *dots = 19u;
        return 5;
    }
    for (i = 0; i < 4; i++)
        out[i] = sync[i];
    *dots = 16u;
    return 4;
}

/* Build row 1: "[5*] | [!12A] | [88:8]" in 62 dots, then flush "| [SYNC/MASTR] [>>]" in 33 dots. */
static int io_build_row1(u8 *out, const volatile u8 *key, int mt_on, s32 pitch, int stars, u32 beats)
{
    u8 key_cell[12], badge[6], pm[4];
    int len = 0, klen, blen, pmlen, i;
    u32 kdots = 0, bdots = 0, used = 0;

    if (stars > 0 && stars <= C850_INFO_RATING_MAX) {
        out[len++] = (u8)('0' + stars);
        out[len++] = 0x04u;             /* filled star */
        used += 12u;
    }
    klen = io_format_key(key_cell, key, mt_on, pitch, &kdots);
    if (klen) {
        len = io_append_sep(out, len, &used);
        for (i = 0; i < klen; i++)
            out[len++] = key_cell[i];
        used += kdots;
    }
    if (beats) {
        int start;
        len = io_append_sep(out, len, &used);
        start = len;
        len += io_put_u(out + len, beats / 4u);
        out[len++] = ':';
        out[len++] = (u8)('0' + beats % 4u);
        for (i = start; i < len; i++)
            used += io_advance(out[i]);
    }
    blen = io_sync_badge(badge, &bdots);
    pmlen = io_mini_phase(pm);
    if (blen || pmlen) {
        if (used < IO_LEFT_COL_DOTS)
            len = io_pad_dots(out, len, IO_LEFT_COL_DOTS - used, IO_LINE_MAX - 28);
        out[len++] = IO_BLANK1;
        out[len++] = '|';
        out[len++] = IO_BLANK1;
        if (blen && pmlen) {
            /* Badge flush-left, 10-dot nudge meter flush-right in the 33-dot box. */
            for (i = 0; i < blen && len < IO_LINE_MAX - 16; i++)
                out[len++] = badge[i];
            len = io_pad_dots(out, len, IO_RIGHT_COL_DOTS - bdots - 10u, IO_LINE_MAX - pmlen - 1);
            for (i = 0; i < pmlen && len < IO_LINE_MAX - 1; i++)
                out[len++] = pm[i];
        } else if (blen) {
            len = io_pad_dots(out, len, (IO_RIGHT_COL_DOTS - bdots) / 2u, IO_LINE_MAX - blen - 1);
            for (i = 0; i < blen && len < IO_LINE_MAX - 1; i++)
                out[len++] = badge[i];
        } else {
            len = io_pad_dots(out, len, (IO_RIGHT_COL_DOTS - 10u) / 2u, IO_LINE_MAX - pmlen - 1);
            for (i = 0; i < pmlen && len < IO_LINE_MAX - 1; i++)
                out[len++] = pm[i];
        }
    }
    out[len] = 0;
    return len;
}

/* Title view: row 0 = "Scrolling title | 128.00",
 * row 1 = "[!12A] | [88:8] | [5*] | >>", with both right dividers flush at col 63. */
static void io_title_row(void)
{
    volatile u8 *row0 = (volatile u8 *)C850_MATRIX_ROW(0);
    volatile u8 *row = (volatile u8 *)C850_MATRIX_ROW(1);
    volatile u8 *src = (volatile u8 *)IO_ROW_SOURCE(1);
    u8 line0[IO_LINE_MAX], text[IO_LINE_MAX];
    u32 rec, x100, beats;
    s32 pitch = c850_effective_pitch();
    int i, len0, len, same, bpm_ok;

    if (IO_DISPLAY_MODE != IO_MODE_TITLE || (usbb_phase_active && usbb_phase_active()) ||
        (row[1] != IO_CODE_ARTIST && row[1] != IO_CODE_BPM && row[1] != 0))
        return;
    rec = io_shown_record();
    if (!rec || IO_REC_COUNT(rec) < 2 || IO_REC_ITEM(rec, 1) != IO_CODE_BPM)
        return;                         /* the list is stock: so is the screen */
    bpm_ok = IO_REC_BPM_OK(rec) == 1;
    x100 = bpm_decimals_actual_x100();
    if (x100 == 0)
        x100 = info_order_x100(IO_REC_TENTHS(rec), pitch);
    else
        bpm_ok = 1;
    beats = bpm_ok ? io_next_cue_beats(IO_REC_TENTHS(rec)) : 0;
    len0 = io_build_row0(line0, rec, x100, bpm_ok);
    len = io_build_row1(text, (const volatile u8 *)IO_REC_KEY(rec),
                        C850_MASTER_TEMPO == 1, pitch, io_rating(rec), beats);
    same = row0[1] == 0 && row[1] == 0 && C850_U8(0x0C9D0AFD) == 0 &&
           row0[4] == (u8)len0 && row[4] == (u8)len;
    for (i = 0; i < len0; i++)
        same &= row0[5 + i] == line0[i];
    for (i = 0; i <= len; i++) {
        same &= i == len || row[5 + i] == text[i];
        src[i] = text[i];               /* NUL included */
    }
    if (same)
        return;
    row0[1] = 0;
    row[1] = 0;
    C850_U8(0x0C9D0AFD) = 0;            /* no icon column: both rows flush left */
    C850_U8(0x0C9D0B14) &= (u8)~0x60u;  /* keep rows 0 and 1 pinned */
    for (i = 0; i < len0; i++)
        row0[5 + i] = line0[i];
    row0[4] = (u8)len0;
    for (i = 0; i < len; i++)
        row[5 + i] = text[i];
    row[4] = (u8)len;
    info_order_rows++;
}

static const char *io_utility_value(void)
{
    if (!info_order_on)
        return 0;
    return c850_ui_flag(C850_UI_FLAG_INFO_ORDER_OFF) ? "OFF" : "ON";
}

static void io_utility_select(void)
{
    c850_ui_set_flag(C850_UI_FLAG_INFO_ORDER_OFF,
                     !c850_ui_flag(C850_UI_FLAG_INFO_ORDER_OFF));
}

static const c850_ui_utility_item io_utility_item = {
    60u, "INFO ORDER", io_utility_value, io_utility_select,
};
C850_UI_UTILITY_ITEM(io_utility_item);

void info_order_pass(void)
{
    u32 rec = IO_RECORDS;
    int i;

    if (!info_order_on || C850_IS_USB_MODE != 1)
        return;
    if (c850_ui_flag(C850_UI_FLAG_INFO_ORDER_OFF)) {
        for (i = 0; i < 3; i++, rec += IO_RECORD_SIZE)
            if (C850_U32(rec) == IO_RECORD_VALID)
                io_restore_record(i, rec);
        return;
    }
    for (i = 0; i < 3; i++, rec += IO_RECORD_SIZE)
        if (C850_U32(rec) == IO_RECORD_VALID)
            io_order_record(i, rec);
    io_title_row();
}

/* Hook routine on display_stage_bpm's tail (contract: regs = saved r0..r7). */
void info_order_hook(u32 *regs, u32 *sp)
{
    (void)regs;
    (void)sp;
    info_order_pass();
}
