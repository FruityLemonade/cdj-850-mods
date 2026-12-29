/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * rekordbox's detailed waveform for the zoomed views (CDJ-850 MAIN 1.13).
 *
 * Stock MAIN reads only ANLZ0000.DAT, whose PWAV has 400 columns for the whole
 * track. rekordbox writes ANLZ0000.EXT beside it with PWV3: one byte per 1/150 s
 * (bits 0..4 height, bits 5..7 whiteness), two per 1/75 s frame of the player.
 * This file reads PWV3 of the loaded track into RAM nobody uses.
 *
 * Everything runs in the state tick (playertask, as the settings file and stock's
 * own analysis reads), one file call per pass and only while a second of audio is
 * buffered, so neither the keys nor the decoder wait for more than 4 KB. The
 * display hook reads the data once waveform_ext_ready() says so. A track without
 * a usable .EXT keeps the waveform made from the audio.
 */
#include "c850_ui.h"
#include "wave_ext.h"

#define EXT_FOPEN       C850_FN(0x0C088F74, void *, (const u16 *, u32, const u16 *, const char *))
#define EXT_FREAD       C850_FN(0x0C0890E6, int, (void *, u32, void *))
#define EXT_FSEEK       C850_FN(0x0C089016, int, (void *, u32, int))
#define EXT_FCLOSE      C850_FN(0x0C088FCE, int, (void *))
#define EXT_SLOT_USED(f) C850_U16((u32)(f) + 0x1246u)   /* 0 once usb_volume_close_files closed it */

#define EXT_LOADED_TRACK C850_S16(0x0C7F6484)
#define EXT_BUFFERED    C850_U16(0x0C7F6686)     /* ring sectors ahead of playback */
#define EXT_ANLZ_PATH   0x3C8u                   /* DB record: UTF-16 "C:/PIONEER/USBANLZ/...DAT" */
#define EXT_PATH_MAX    64u

/* 0x0DDF0C30..0x0DE00000, below the loader region: unused by the firmware
 * (docs/cdj850-modding.md section 8.4). 4 KB for the read, the rest for one byte
 * per frame: 12.7 minutes, longer tracks share a byte between 2, 4, ... frames. */
#define EXT_CHUNK       0x0DDF1000u
#define EXT_CHUNK_BYTES 0x1000u
#define EXT_DATA        0x0DDF2000u
#define EXT_DATA_BYTES  (0x0DE00000u - EXT_DATA)

#define EXT_OP_MS       10u                      /* between two file calls */
#define EXT_CHECK_MS    100u                     /* between two looks at the track's record */
#define EXT_AHEAD       75u                      /* 1 s of audio */
#define EXT_MAX_TAGS    32u

enum { EXT_IDLE, EXT_OPEN, EXT_TAGS, EXT_READ, EXT_DONE, EXT_NONE };

volatile u32 waveform_ext_gen;
volatile u32 waveform_ext_loads, waveform_ext_misses;   /* evidence for the tests */
u8 waveform_ext_bar[32], waveform_ext_bar_grid[32];

static volatile u8 ext_state;
static volatile s16 ext_track = -1;
static u32 ext_id;                               /* rekordbox track ID */
static u32 ext_op_ms, ext_check_ms;
static void *ext_file;
static u32 ext_pos, ext_tags;                    /* file position of the next tag / data */
static u32 ext_entries, ext_done;                /* PWV3 entries, read so far */
static u32 ext_shift;                            /* a byte holds 1 << ext_shift frames */
static volatile u32 ext_frames;
static u16 ext_path[EXT_PATH_MAX];

int waveform_ext_ready(int track)
{
    return ext_state == EXT_DONE && ext_track == track && C850_SOURCE_INDEX == 2u;
}

u8 waveform_ext_frame(u32 frame)
{
    if (frame >= ext_frames)
        return 0u;
    return C850_U8(EXT_DATA + (frame >> ext_shift));
}

/* The handle is still ours: usbTask closes every handle when the stick goes. */
static int ext_file_ok(void)
{
    return ext_file != 0 && C850_USB_MOUNTED != 0u && EXT_SLOT_USED(ext_file) != 0u;
}

static void ext_close(void)
{
    if (ext_file_ok())
        EXT_FCLOSE(ext_file);
    ext_file = 0;
}

static void ext_drop(u32 state)
{
    if (ext_state == EXT_DONE)
        waveform_ext_gen++;
    ext_state = (u8)state;
    ext_close();
}

static void ext_fail(void)
{
    ext_drop(EXT_NONE);
    waveform_ext_misses++;
}

static u32 ext_be32(const volatile u8 *p)
{
    return (u32)p[0] << 24 | (u32)p[1] << 16 | (u32)p[2] << 8 | p[3];
}

/* "C:/.../ANLZ0000.DAT" of the record -> ".../ANLZ0000.EXT" */
static int ext_make_path(u32 record)
{
    const volatile u16 *src = (const volatile u16 *)(record + EXT_ANLZ_PATH);
    u32 n;

    for (n = 0; n < EXT_PATH_MAX && src[n] != 0; n++)
        ext_path[n] = src[n];
    if (n < 7u || n == EXT_PATH_MAX || ext_path[1] != ':' || ext_path[2] != '/' || ext_path[n - 4u] != '.')
        return 0;
    ext_path[n - 3u] = 'E';
    ext_path[n - 2u] = 'X';
    ext_path[n - 1u] = 'T';
    ext_path[n] = 0;
    return 1;
}

/* (h / 31) ^ 0.6 in 1/256. rekordbox's height is the square of the amplitude, so
 * this is a little steeper than the amplitude itself. */
static const u16 ext_curve[32] = {
    0, 33, 49, 63, 75, 86, 96, 105, 114, 122, 130, 137, 145, 152, 159, 166,
    172, 179, 185, 191, 197, 203, 208, 214, 220, 225, 230, 236, 241, 246, 251, 256
};

/* Fit the heights to the track. In a loud, dense track most columns sit near the
 * top and hide the peaks, so a height is pulled down when few columns of the track
 * lie at or below it. Heights 1 and up start at 3 dots: what is quieter than
 * rekordbox's first step (15 dB below the track's peak) has 1 and 2 (wf_render_ext). */
static __attribute__((noinline)) void ext_fit(void)
{
    static u16 count[32];                        /* off the task stack */
    u32 n = (ext_frames + (1u << ext_shift) - 1u) >> ext_shift;
    u32 group = ext_shift == 0u ? 3u : ext_shift == 1u ? 2u : 1u;   /* about a close-zoom column */
    u32 total = 0, sum = 0, i, j, h;

    for (h = 0; h < 32u; h++)
        count[h] = 0;
    for (i = 0; i < n; i += group) {
        u32 top = 0;
        for (j = i; j < i + group && j < n; j++) {
            h = C850_U8(EXT_DATA + j) & 31u;
            if (h > top)
                top = h;
        }
        if (top != 0u) {
            count[top]++;
            total++;
        }
    }
    waveform_ext_bar[0] = waveform_ext_bar_grid[0] = 1;
    for (h = 1; h < 32u; h++) {
        u32 curve = ext_curve[h], share;
        sum += count[h];
        share = total ? sum * 256u / total : 256u;
        if (share > curve)
            share = curve;
        share = (curve + 3u * share) >> 2;
        waveform_ext_bar[h] = (u8)((2u * 256u + 5u * share + 128u) >> 8);
        waveform_ext_bar_grid[h] = (u8)((2u * 256u + 4u * share + 128u) >> 8);
    }
}

/* Pack a chunk of PWV3 entries, two per frame, keeping the highest of each byte. */
static void ext_pack(u32 n)
{
    u32 i, at = ext_done;

    for (i = 0; i < n; i++, at++) {
        u8 e = C850_U8(EXT_CHUNK + i);
        u8 v = e & 31u;
        volatile u8 *d = (volatile u8 *)(EXT_DATA + (at >> (ext_shift + 1u)));
        u8 old = (at & ((2u << ext_shift) - 1u)) != 0u ? *d : 0u;

        if (e != 0xE0u)                          /* height 0, all white: digital silence */
            old |= WF_EXT_AUDIBLE;
        if (v > (old & 31u))
            old = (u8)((old & WF_EXT_AUDIBLE) | v);
        *d = old;
    }
}

static void ext_step(void)
{
    volatile u8 *b = (volatile u8 *)EXT_CHUNK;
    u32 n, len, head;

    if (ext_state != EXT_OPEN && !ext_file_ok()) {
        ext_fail();
        return;
    }
    switch (ext_state) {
    case EXT_OPEN:
        ext_file = EXT_FOPEN(ext_path, 0, ext_path + 2, "r");    /* drive letter, path after "C:" */
        if (ext_file == 0) {
            ext_fail();
            return;
        }
        ext_pos = 0;
        ext_tags = 0;
        ext_state = EXT_TAGS;
        return;
    case EXT_TAGS:
        if (ext_tags++ >= EXT_MAX_TAGS || EXT_FSEEK(ext_file, ext_pos, 0) != 0 ||
            EXT_FREAD((void *)EXT_CHUNK, 24u, ext_file) != 24) {
            ext_fail();
            return;
        }
        n = ext_be32(b);
        head = ext_be32(b + 4);
        len = ext_be32(b + 8);
        if (ext_pos == 0u) {                     /* file header: its tags follow it */
            if (n != 0x504D4149u /* PMAI */ || head < 12u || head > 0x1000u) {
                ext_fail();
                return;
            }
            ext_pos = head;
            return;
        }
        if (len < 12u || len > 0x01000000u) {
            ext_fail();
            return;
        }
        if (n != 0x50575633u /* PWV3 */) {
            ext_pos += len;
            return;
        }
        ext_entries = ext_be32(b + 16);
        if (ext_be32(b + 12) != 1u || head < 24u || head > len || ext_entries < 2u || ext_entries > len - head ||
            EXT_FSEEK(ext_file, ext_pos + head, 0) != 0) {
            ext_fail();
            return;
        }
        ext_done = 0;
        for (ext_shift = 0; ((ext_entries - 1u) >> (ext_shift + 1u)) >= EXT_DATA_BYTES; ext_shift++)
            ;
        ext_state = EXT_READ;
        return;
    default:
        n = ext_entries - ext_done;
        if (n > EXT_CHUNK_BYTES)
            n = EXT_CHUNK_BYTES;
        if (EXT_FREAD((void *)EXT_CHUNK, n, ext_file) != (int)n) {
            ext_fail();
            return;
        }
        ext_pack(n);
        ext_done += n;
        if (ext_done < ext_entries)
            return;
        ext_close();
        ext_frames = (ext_entries + 1u) / 2u;
        ext_fit();
        waveform_ext_loads++;
        waveform_ext_gen++;
        ext_state = EXT_DONE;
        return;
    }
}

static void waveform_ext_tick(void)
{
    u32 now = C850_TICK_MS, record;
    u8 st = C850_PLAYER_STATE;

    /* no rekordbox track of a USB stick loaded, or another one loading */
    if (c850_ui_flag(C850_UI_FLAG_WAVEFORM_OFF) || C850_SOURCE_INDEX != 2u || C850_IS_USB_MODE != 1u ||
        C850_USB_MOUNTED == 0u || st < C850_STATE_PLAYING || st >= 10u) {
        if (ext_state != EXT_IDLE)
            ext_drop(EXT_IDLE);
        return;
    }
    if (ext_state == EXT_IDLE || EXT_LOADED_TRACK != ext_track || now - ext_check_ms >= EXT_CHECK_MS) {
        ext_check_ms = now;
        record = c850_db_record_of_track(EXT_LOADED_TRACK);
        if (record == 0u) {
            ext_drop(EXT_IDLE);
            return;
        }
        if (ext_state == EXT_IDLE || EXT_LOADED_TRACK != ext_track || C850_DB_RECORD_ID(record) != ext_id) {
            ext_drop(EXT_IDLE);
            ext_track = EXT_LOADED_TRACK;
            ext_id = C850_DB_RECORD_ID(record);
            ext_state = ext_make_path(record) ? EXT_OPEN : EXT_NONE;
        }
    }
    if (ext_state != EXT_OPEN && ext_state != EXT_TAGS && ext_state != EXT_READ)
        return;
    if (now - ext_op_ms < EXT_OP_MS || EXT_BUFFERED < EXT_AHEAD)
        return;
    ext_step();
    ext_op_ms = C850_TICK_MS;
}
C850_UI_TICK_HOOK(waveform_ext_tick);
