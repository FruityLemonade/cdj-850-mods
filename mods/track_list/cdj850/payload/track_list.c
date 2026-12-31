/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * track_list -- turns on the list titles of mods/browse/cdj850/payload/browse.c
 * and draws the open list as a table: title | BPM | key, the last two at the
 * far right.
 *
 * browse.c hands every title to the display as "[star]|[=]128|8A|Title". Here,
 * in the display pass before the rows are sent, that becomes the row the panel
 * gets: the title cut to the dots that are left, blank codes up to the next
 * column, '|' (one column of dots, the full height of the text), the BPM, '|',
 * the key. On the USB link a '!' in front of the key is the mark; it takes 2
 * dots. The panel draws the characters itself, in a font where they differ in
 * width, so the cut and the blanks go by that font (advance()). Its codes
 * 0x81..0x9C are small capitals, mostly 3 dots wide and not 5: the key's
 * letter uses those (small()), while titles stay in the normal font.
 *
 * The panel would scroll a row that is too long as a whole, columns included.
 * These rows always fit, so the title under the cursor is moved here instead.
 */
#include "c850_ui.h"

#define ROWS 3u
#define TITLE_MAX 128u
#define DRAWN_MAX 96u
/* From the start of the text to the edge. In display mode 1 the panel starts
 * text at column 14 when TX 0x80 byte 4 (ICON_COL) is 1 (reserving 7 columns
 * for row icons) and at column 7 when it is 0, of 100. In numbered playlists
 * (display mode 4) text starts at column 25 with icons and 18 without. One dot
 * is kept free so a row never ends in "..." and scrolls as a whole. */
#define ROW_DOTS 92u
#define ROW_DOTS_ICON 85u
#define ROW_DOTS_NUMBERED 81u
#define ROW_DOTS_NUMBERED_ICON 74u
#define ICON_COL C850_U8(0x0C9D0AFD)    /* TX 0x80 byte 4: 1 reserves icon columns */
#define DIGIT 6u            /* digits, A, B and the star: 5 dots + 1 */
#define BAR 2u
#define CELL (3u * DIGIT)   /* "128", "12A" */
#define KEY_CELL (2u * DIGIT + 4u)  /* its letter is a small one */
#define BLANK1 0xADu        /* no dots, 1 wide */
#define STAR 0x04u
#define ROW_FLAGS C850_U8(0x0C9D0B14)   /* bits 5..7: that row's cursor has rested for a second */
#define STEP_MS 160u
#define END_MS 1000u

int track_list_on(void);
void track_list_star(const volatile u8 *title);
int track_list_rows(int link);
int track_list_item(unsigned row);

int track_list_on(void)
{
    return 1;
}

static struct column_row {
    u8 shown;               /* 0 until something was drawn */
    u8 star, mark;
    u8 type;                /* the item type stock gave the row */
    u8 bpm[3], key[3];      /* right-aligned, blanks are 0 */
    u8 length, drawn_length;
    u8 title[TITLE_MAX];
    u8 drawn[DRAWN_MAX];
} rows[ROWS];

/* How far a character moves the panel's pen, its blank column included. Read
 * from a video of all codes between '|' on a CDJ-850 (mods/panel_probe). */
static u32 advance(u8 c)
{
    static const u8 capitals[] = {      /* 0x80..0x9F, small capitals */
        6, 4, 4, 4, 4, 3, 3, 4, 4, 2, 5, 4, 4, 4, 5, 4,
        4, 5, 4, 3, 4, 4, 4, 4, 4, 4, 4, 3, 3, 0, 0, 0,
    };

    if (c >= 0x80u && c < 0xA0u)
        return capitals[c - 0x80u];
    if (c >= 0xE0u && c < 0xF0u)
        c = (u8)(c - 0x20u);            /* the accented letters come in the same widths twice */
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

/* A character as the list shows it: small capitals where the panel has them.
 * Accented letters only exist in the large font, so those become large capitals. */
static u8 small(u8 c)
{
    if (c >= 'a' && c <= 'z')
        return (u8)(c - 'a' + 0x81u);
    if (c >= 'A' && c <= 'Z')
        return (u8)(c - 'A' + 0x81u);
    if (c == '[')
        return 0x9Bu;
    if (c == ']')
        return 0x9Cu;
    if (c >= 0xE0u && c < 0xFFu && c != 0xF7u)
        return (u8)(c - 0x20u);
    return c;
}

/* "[star]|[=]128|8A|Title", as title_label writes it, into its parts. */
static int take_row(struct column_row *r, const volatile u8 *text, u32 length)
{
    u32 i, n, k;
    u8 cell[2][3];

    r->star = length && text[0] == STAR;
    i = r->star;
    if (i >= length || text[i++] != '|')
        return 0;
    r->mark = i < length && text[i] == '=';
    i += r->mark;
    for (k = 0; k < 2u; k++) {
        u32 start = i;

        while (i < length && text[i] != '|')
            i++;
        n = i - start;
        if (i++ >= length || n > 3u)
            return 0;
        cell[k][0] = cell[k][1] = cell[k][2] = 0;
        while (n--)
            cell[k][2u - (i - 2u - (start + n))] = text[start + n];
    }
    for (k = 0; k < 3u; k++) {
        r->bpm[k] = cell[0][k];
        r->key[k] = small(cell[1][k]);
    }
    for (n = 0; i < length && n < TITLE_MAX; i++)
        r->title[n++] = text[i];
    r->length = (u8)n;
    return 1;
}

static int still_drawn(const struct column_row *r, const volatile u8 *row)
{
    u32 i;

    if (!r->shown || row[4] != r->drawn_length)
        return 0;
    for (i = 0; i < r->drawn_length; i++)
        if (row[5u + i] != r->drawn[i])
            return 0;
    return 1;
}

static u32 put(u8 *out, u32 n, u8 c)
{
    if (n < DRAWN_MAX)
        out[n++] = c;
    return n;
}

static u32 put_blank(u8 *out, u32 n, u32 dots)
{
    for (; dots >= 3u; dots -= 3u)
        n = put(out, n, ' ');
    while (dots--)
        n = put(out, n, BLANK1);
    return n;
}

/* A cell's characters, right-aligned in `dots`. */
static u32 put_cell(u8 *out, u32 n, const u8 *cell, u32 dots)
{
    u32 i;

    for (i = 0; i < 3u; i++)
        if (cell[i])
            dots -= advance(cell[i]);
    n = put_blank(out, n, dots);
    for (i = 0; i < 3u; i++)
        if (cell[i])
            n = put(out, n, cell[i]);
    return n;
}

/* Draw a row with its title from character `from` on; 1 when its end shows. */
static int draw_row(struct column_row *r, volatile u8 *row, u32 from, int link, u32 dots)
{
    u32 room = dots - (BAR + CELL) - (BAR + KEY_CELL) - (link ? BAR : 0u);
    u8 out[DRAWN_MAX];
    u32 n = 0, i, w;

    if (r->star) {
        n = put(out, n, STAR);
        room -= DIGIT;
    }
    for (i = from; i < r->length; i++) {
        w = advance(r->title[i]);
        if (w > room || n >= 60u)
            break;
        out[n++] = r->title[i];
        room -= w;
    }
    n = put_blank(out, n, room);
    n = put(out, n, '|');
    n = put_cell(out, n, r->bpm, CELL);
    n = put(out, n, '|');
    if (link)
        n = r->mark ? put(out, n, '!') : put_blank(out, n, BAR);
    n = put_cell(out, n, r->key, KEY_CELL);
    for (w = 0; w < n; w++)
        row[5u + w] = r->drawn[w] = out[w];
    row[4] = r->drawn_length = (u8)n;
    row[1] = 0;             /* no note in front of the title */
    r->shown = 1;
    return i >= r->length;
}

/* The loaded track has just counted as played: its row, if it shows. */
void track_list_star(const volatile u8 *title)
{
    u32 r, i;

    for (r = 0; r < ROWS; r++) {
        if (!rows[r].shown || rows[r].star)
            continue;
        for (i = 0; i < rows[r].length && title[i] == rows[r].title[i]; i++)
            ;
        if (i && i == rows[r].length && !title[i])
            rows[r].star = 1;
    }
}

/* The item type of a row that is drawn here, else 0: the panel gets none. */
int track_list_item(unsigned r)
{
    return still_drawn(&rows[r], (const volatile u8 *)C850_MATRIX_ROW(r)) ? rows[r].type : 0;
}

/* Every display pass, before the rows are sent. `link`: a deck is the sync
 * master, so the keys get room for a mark. 1 when a track has no columns. */
int track_list_rows(int link)
{
    static u32 from, since;
    static u8 resting, at_end;
    u32 now = C850_TICK_MS;
    u8 rested = 0;
    u8 drawn[ROWS];
    int any_track = 0, any_icon = 0, plain = 0;
    u32 r, dots;

    for (r = 0; r < ROWS; r++) {
        volatile u8 *row = (volatile u8 *)C850_MATRIX_ROW(r);

        drawn[r] = 0;
        if (!still_drawn(&rows[r], row)) {
            /* anything else, such as a message, leaves what was drawn: it may come back */
            if ((row[0] & 0x10u) || row[4] == 255u || !take_row(&rows[r], row + 5, row[4])) {
                if (!(row[0] & 0x10u) && row[4]) {
                    if (row[1])
                        any_icon = 1;
                    if (row[1] == C850_DB_ITEM_TRACK || row[1] == 0x5Au || row[1] == 0x5Du)
                        plain = 1;
                }
                continue;
            }
            rows[r].type = row[1];
        }
        drawn[r] = 1;
        any_track = 1;
    }
    if (C850_DISPLAY_MODE == 1u || C850_DISPLAY_MODE == 4u) {
        if (any_track && !any_icon)
            ICON_COL = 0;
        else if (any_icon)
            ICON_COL = 1;
    }
    if (any_track) {
        if (C850_DISPLAY_MODE == 4u)
            dots = ICON_COL ? ROW_DOTS_NUMBERED_ICON : ROW_DOTS_NUMBERED;
        else
            dots = ICON_COL ? ROW_DOTS_ICON : ROW_DOTS;
        for (r = 0; r < ROWS; r++) {
            volatile u8 *row = (volatile u8 *)C850_MATRIX_ROW(r);
            int cursor, moving;

            if (!drawn[r])
                continue;
            cursor = (row[0] & C850_MATRIX_ROW_CURSOR) != 0;
            moving = cursor && (ROW_FLAGS >> (5u + r) & 1u);
            if (moving) {
                rested = (u8)(r + 1u);
                if (resting != rested) {
                    from = 0;
                    since = now;
                } else if (now - since >= (at_end || !from ? END_MS : STEP_MS)) {
                    since = now;
                    from = at_end ? 0 : from + 1u;
                }
            }
            cursor = draw_row(&rows[r], row, moving ? from : 0, link, dots);
            if (moving)
                at_end = (u8)cursor;
        }
    }
    resting = rested;
    return plain;
}
