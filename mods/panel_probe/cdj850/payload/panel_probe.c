/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * panel_probe: what does the panel CPU (IC1007) draw for values stock MAIN
 * never sends? See ../../README.md for the steps and how to read them.
 *
 * Off until BEAT SELECT + TAG TRACK. While on, panel_probe_tx (last in the
 * text pass, after the stock builders) writes a complete burst of its own over
 * the frame buffer: header, text rows, strip, red strip. It changes no row
 * record or header field the stock builders read, so leaving the probe is
 * simply not overwriting the next burst. All state is RAM: a power cycle
 * always comes back with the probe off. The status pages (which carry the
 * power flags) stay stock except for the BPM number.
 */
#include "c850_ui.h"

#define PP_FRAME(f)     ((volatile u8 *)(0x0C9D07D0u + (f) * 16u))
#define PP_TX_LAST      C850_U32(0x0C9D0AC0u)
#define PP_RED_SEQ      C850_U8(0x0C9D1200u)

#define PP_AUTO_MS      2500u        /* auto-run: time per step */
#define PP_IDLE_MS      60000u       /* no key for this long: back to normal */
#define PP_CELLS        16u          /* characters per text row */
#define PP_TEXT_MAX     70u          /* 5 chunk frames of 14 bytes */

/* The groups. A step's number in the BPM box is `base` + its index. */
enum { PP_CODES, PP_FILL, PP_LEVELS, PP_WAVE_B2, PP_MODES, PP_ATTR,
       PP_TYPES,     /* frame types stock never sends: only entered on purpose */
       PP_GROUPS };
static const struct { u16 base, count; } pp_group[PP_GROUPS] = {
    {100, 32}, {200, 256}, {500, 6}, {600, 14}, {700, 32}, {800, 40}, {900, 69},
};
static const u8 pp_wave_b2[14] = {0, 1, 2, 3, 4, 5, 6, 7, 8, 0x10, 0x20, 0x40, 0x80, 0xFF};

volatile u8 panel_probe_on, panel_probe_auto;
volatile u16 panel_probe_group, panel_probe_index;
static volatile u8 pp_new;           /* the step changed: new sequence numbers */
static volatile u8 pp_leave;         /* one more pass to hand the panel back */
static volatile u32 pp_since;        /* tick of the last key or auto step */
static u8 pp_seq;                    /* text sequence of our bursts */

u32 panel_probe_number(void)
{
    return pp_group[panel_probe_group].base + (u32)panel_probe_index;
}

static void pp_go(u32 group, u32 index)
{
    panel_probe_group = (u16)group;
    panel_probe_index = (u16)index;
    pp_new = 1;
}

static void pp_stop(void)
{
    panel_probe_on = 0;
    panel_probe_auto = 0;
    pp_leave = 1;
}

/* dir +1/-1; past the end of a group the next one starts. The fill group is
 * only entered with TRACK SEARCH: CALL and auto-run pass it by. The frame types
 * group is the end of its own run, and nothing steps into it. */
static void pp_step(int dir)
{
    u32 g = panel_probe_group, i = panel_probe_index;

    if (dir > 0) {
        if (i + 1u < pp_group[g].count) {
            i++;
        } else if (g < PP_ATTR) {
            g += (g == PP_CODES) ? 2u : 1u;
            i = 0;
        } else if (panel_probe_auto) {
            pp_stop();
            return;
        }
    } else if (i > 0u) {
        i--;
    } else if (g > 0u && g != PP_TYPES) {
        g -= (g == PP_LEVELS) ? 2u : 1u;
        i = pp_group[g].count - 1u;
    }
    pp_go(g, i);
}

/* Codes page n and fill step 8n show the same codes, so the group key moves
 * between a page and its first code. Back from the first group is the only way
 * into the frame types, forward from there leads back to the first group. */
static void pp_jump(int dir)
{
    u32 g = panel_probe_group, i = panel_probe_index;

    if (g == PP_TYPES)
        pp_go(dir > 0 ? PP_CODES : PP_TYPES, 0);
    else if (dir < 0 && g == PP_CODES)
        pp_go(PP_TYPES, 0);
    else if (dir > 0 && g < PP_ATTR)
        pp_go(g + 1u, g == PP_CODES ? i * 8u : 0u);
    else if (dir < 0)
        pp_go(g - 1u, g == PP_FILL ? i / 8u : 0u);
}

static void panel_probe_key_filter(const u16 *k, const u16 *p, u16 *own)
{
    if (c850_ui_shift_k1(k, p, own, C850_K1_TAG_TRACK)) {
        if (panel_probe_on) {
            pp_stop();
        } else {
            pp_go(PP_CODES, 0);
            panel_probe_auto = 0;
            pp_leave = 0;
            pp_since = C850_TICK_MS;
            panel_probe_on = 1;
        }
        return;
    }
    if (!panel_probe_on)
        return;
    /* the probe's keys never reach the stock handlers */
    own[0] |= k[0] & (C850_K0_TRACK_NEXT | C850_K0_TRACK_PREV);
    own[1] |= k[1] & C850_K1_BACK;
    own[2] |= k[2] & (C850_K2_CALL_NEXT | C850_K2_CALL_PREV | C850_K2_MEMORY);
    if (p[0] | p[1] | p[2])
        pp_since = C850_TICK_MS;
    if (p[1] & C850_K1_BACK) {
        pp_stop();
    } else if (p[2] & C850_K2_MEMORY) {
        panel_probe_auto = !panel_probe_auto;
    } else if (p[2] & C850_K2_CALL_NEXT) {
        panel_probe_auto = 0;
        pp_step(1);
    } else if (p[2] & C850_K2_CALL_PREV) {
        panel_probe_auto = 0;
        pp_step(-1);
    } else if (p[0] & C850_K0_TRACK_NEXT) {
        panel_probe_auto = 0;
        pp_jump(1);
    } else if (p[0] & C850_K0_TRACK_PREV) {
        panel_probe_auto = 0;
        pp_jump(-1);
    }
}
C850_UI_KEY_FILTER(panel_probe_key_filter);

/* Tail of display_stage_bpm, once per DisplayTask pass. */
void panel_probe_stage(u32 *regs, u32 *sp)
{
    u32 idle;

    (void)regs;
    (void)sp;
    if (!panel_probe_on)
        return;
    idle = C850_TICK_MS - pp_since;
    if (panel_probe_auto && idle >= PP_AUTO_MS) {
        pp_since = C850_TICK_MS;
        pp_step(1);
    } else if (!panel_probe_auto && idle >= PP_IDLE_MS) {
        pp_stop();
    }
    if (panel_probe_on)
        C850_BPM_STAGING = (u16)panel_probe_number();
}

/* ---- the burst ---- */

static u8 *pp_row(u8 *o, u32 tag, u32 attr1, u32 attr2, const u8 *text, u32 len)
{
    u32 i;

    *o++ = (u8)tag;
    *o++ = 0;
    *o++ = (u8)attr1;
    *o++ = (u8)attr2;
    *o++ = (u8)len;
    for (i = 0; i < len; i++)
        *o++ = text[i];
    return o;
}

static u8 pp_hex(u32 v)
{
    v &= 15u;
    return (u8)(v < 10u ? '0' + v : 'A' + v - 10u);
}

/* Strip column c (0..99) of the current step. */
static u8 pp_column(u32 c)
{
    if (panel_probe_group == PP_LEVELS) {
        switch (panel_probe_index) {
        case 0:  break;                     /* reference: the ramp below */
        case 1:  return (u8)(c + 1u);       /* 1..100 */
        case 2:  return (u8)(c + 101u);     /* 101..200 */
        case 3:  return (u8)(c + 156u);     /* 156..255 */
        case 4:  return 31u;
        default: return 255u;
        }
    }
    return (u8)(c % 15u + 1u);              /* 1..15 repeating: stock levels */
}

/* The frame types of step n of PP_TYPES: *count types from the returned one.
 * Next to the known ones first (0x60 red strip, 0x70..0x77 strip), then past the
 * text chunks (0x81..0xAF), and the low ones beside the status pages last. */
static u32 pp_types(u32 n, u32 *count)
{
    *count = 1;
    if (n == 0u) {                          /* reference: none */
        *count = 0;
        return 0;
    }
    if (n == 1u) {                          /* as a second strip */
        *count = 8;
        return 0x78u;
    }
    if (n <= 16u)
        return 0x61u + (n - 2u);            /* 61..6F */
    if (n <= 24u)
        return 0x78u + (n - 17u);           /* 78..7F */
    *count = 4;
    if (n <= 44u)
        return 0xB0u + (n - 25u) * 4u;      /* B0..FF */
    if (n == 68u)
        *count = 1;                         /* 5F */
    return 0x03u + (n - 45u) * 4u;          /* 03..5F */
}

void panel_probe_tx(void)
{
    u8 text[PP_TEXT_MAX], line[PP_CELLS], label[8];
    u8 mode = 0x0A, head14 = 0, b2 = 0, attr1 = 0, attr2 = 0;
    u32 g, n, i, c, f, chunks, last, first = 0, types = 0;
    volatile u8 *h = PP_FRAME(0), *fr;
    u8 *o = text;

    if (!panel_probe_on) {
        if (pp_leave) {              /* the stock burst must look new to the panel */
            pp_leave = 0;
            if (h[1] == pp_seq)
                h[1] = (u8)(pp_seq + 1u);
            C850_WAVEFORM_CHANGED = 1u;
        }
        return;
    }
    if (pp_new) {
        pp_new = 0;
        pp_seq = (u8)((h[1] == pp_seq ? pp_seq : h[1]) + 1u);
        C850_WAVEFORM_SEQUENCE++;
    }
    g = panel_probe_group;
    n = panel_probe_index;

    for (i = 0; i < PP_CELLS; i++)
        line[i] = (u8)('A' + i);
    label[0] = (u8)('0' + pp_group[g].base / 100u);   /* as in the BPM box */
    label[1] = '-';
    label[2] = pp_hex(n >> 4);
    label[3] = pp_hex(n);
    switch (g) {
    case PP_CODES:                   /* eight codes with a bar after each */
        for (i = 0; i < 8u; i++) {
            line[2u * i] = (u8)(n * 8u + i);
            line[2u * i + 1u] = '|';
        }
        label[2] = pp_hex(n >> 1);   /* the first code of the page */
        label[3] = pp_hex(n << 3);
        break;
    case PP_FILL:
        for (i = 0; i < PP_CELLS; i++)
            line[i] = (u8)n;
        break;
    case PP_WAVE_B2:
        b2 = pp_wave_b2[n];
        break;
    case PP_MODES:
        mode = (u8)n;
        break;
    case PP_ATTR:
        if (n < 16u)
            attr1 = (u8)n;
        else if (n < 32u)
            attr2 = (u8)(n - 16u);
        else
            head14 = (u8)(1u << (n - 32u));
        break;
    case PP_TYPES:
        first = pp_types(n, &types);
        label[2] = pp_hex(first >> 4);      /* the first type of the step */
        label[3] = pp_hex(first);
        break;
    default:
        break;
    }
    o = pp_row(o, 1, 0, 0, label, 4);
    o = pp_row(o, 2, attr1, attr2, line, PP_CELLS);
    o = pp_row(o, 3, attr1, attr2, line, PP_CELLS);
    n = (u32)(o - text);
    chunks = (n + 13u) / 14u;

    h[0] = 0x80;
    h[1] = pp_seq;
    h[2] = mode;
    h[3] = 0;
    h[4] = 1;
    for (i = 5; i < 15u; i++)
        h[i] = 0;
    h[9] = 0x02;                     /* screen id 0x0200: normal playing view */
    h[12] = (u8)chunks;
    h[13] = 0x04;                    /* track ready */
    h[14] = head14;
    for (f = 1, c = 0; f <= chunks; f++) {
        fr = PP_FRAME(f);
        fr[0] = (u8)(0x80u + f);
        for (i = 1; i < 15u; i++, c++)
            fr[i] = c < n ? text[c] : 0;
    }
    last = chunks;
    for (f = 0, c = 0; f < 8u; f++) {
        fr = PP_FRAME(++last);
        fr[0] = (u8)(0x70u + f);
        i = 1;
        if (f == 0u) {
            fr[1] = C850_WAVEFORM_SEQUENCE;
            fr[2] = b2;
            i = 3;
        }
        for (; i < 15u; i++, c++)
            fr[i] = c < 100u ? pp_column(c) : 0;
    }
    /* red strip: a tick every 10 columns, to read a column off a photo */
    fr = PP_FRAME(++last);
    fr[0] = 0x60;
    fr[1] = ++PP_RED_SEQ;
    for (i = 2; i < 15u; i++)
        fr[i] = 0;
    for (c = 0; c < 100u; c += 10u)
        fr[2u + c / 8u] |= (u8)(0x80u >> (c % 8u));
    /* Frame types stock never sends. 0x7E reads as a full bar in a strip and as
     * six of eight dots in a bitmap. Byte 1 is the sequence, as in 0x60 and 0x70.
     * Byte 8 stays 0 outside 78..7F: in status page 02 it holds the power flags,
     * should the panel take a type for that page. */
    for (f = 0; f < types; f++) {
        fr = PP_FRAME(++last);
        fr[0] = (u8)(first + f);
        for (i = 1; i < 15u; i++)
            fr[i] = 0x7E;
        if ((first & 0xF8u) == 0x78u) {
            if (first + f == 0x78u) {
                fr[1] = C850_WAVEFORM_SEQUENCE;
                fr[2] = 0;
            }
        } else {
            fr[1] = PP_RED_SEQ;
            fr[8] = 0;
        }
    }
    PP_TX_LAST = last;
}
