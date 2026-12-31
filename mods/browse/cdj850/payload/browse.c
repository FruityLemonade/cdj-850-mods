/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "c850_ui.h"

#define PLAYED_MS 60000u
#define HISTORY_SIZE 1024u
#define TITLE_WORDS 128
#define DB_ID_COL 0u
#define DB_BPM_COL 8u
#define DB_KEY_COL 0x14u
#define TITLE_STAR 0x0526u  /* the panel's filled star as a UTF-16 title has it */

/* track_list.c: 1 when that mod is in the build. Without it the titles only
 * get the '*' and KEY sorts by key ID. It draws the open list's rows (1: one
 * is a title without columns), and the star of the loaded track in them. */
int track_list_on(void) __attribute__((weak, noinline));
int track_list_on(void) { return 0; }
int track_list_rows(int link) __attribute__((weak, noinline));
int track_list_rows(int link) { (void)link; return 0; }
int track_list_item(unsigned row) __attribute__((weak, noinline));
int track_list_item(unsigned row) { (void)row; return 0; }
void track_list_star(const volatile u8 *title) __attribute__((weak, noinline));
void track_list_star(const volatile u8 *title) { (void)title; }

/* info_order.c; without that mod no key shows. */
int info_order_camelot(const volatile u8 *text, int *minor) __attribute__((weak, noinline));
int info_order_camelot(const volatile u8 *text, int *minor) { (void)text; (void)minor; return 0; }
int info_order_camelot_shift(int number, int semitones) __attribute__((weak, noinline));
int info_order_camelot_shift(int number, int semitones) { (void)semitones; return number; }
int info_order_semitones(s32 pitch) __attribute__((weak, noinline));
int info_order_semitones(s32 pitch) { (void)pitch; return 0; }

struct played_track {
    u32 id;
    u32 elapsed;
};

/* The display task is the only writer of the table. The database task
 * publishes the mount generation and reads the table to format replies. */
static volatile struct played_track played[HISTORY_SIZE];
static volatile u32 mount_generation;
static volatile u8 export_mounted;
static volatile u32 history_generation;
static u32 previous_id;
static u32 previous_tick;
static volatile u32 displayed_shared_revision;
static u32 pending_played;
static u8 plain_titles;             /* display task: a row has no columns */
static volatile s32 shown_pitch;    /* 1/100 %, BPM LOCK and sync included; read in the display pass as info_order does */

extern int usbb_shared_mark_played(u32 id) __attribute__((weak));
extern int usbb_shared_was_played(u32 id) __attribute__((weak));
extern u32 usbb_shared_played_revision(void) __attribute__((weak));
extern u32 usbb_master_key(void) __attribute__((weak));
extern u32 usbb_sync_bpm(void) __attribute__((weak));
extern int usbb_sync_pitch(u32 bpm100, s32 *pitch) __attribute__((weak));

void browse_mount_export(u32 drive)
{
    C850_FN(C850_DB_LOAD_SORT_MENU, void, (u32))(drive);
    if (drive == C850_DB_USB_DRIVE) {
        displayed_shared_revision = 0;
        mount_generation++;
        export_mounted = 1;
    }
}

int browse_unmount_export(u32 db, u32 drive)
{
    if (drive == C850_DB_USB_DRIVE)
        export_mounted = 0;
    return C850_FN(C850_DB_UNMOUNT, int, (u32, u32))(db, drive);
}

static volatile struct played_track *history_slot(u32 id)
{
    u32 start = (id ^ (id >> 10)) & (HISTORY_SIZE - 1);
    u32 index = start;

    do {
        if (!played[index].id || played[index].id == id)
            return &played[index];
        index = (index + 1) & (HISTORY_SIZE - 1);
    } while (index != start);
    return 0;
}

/* A browse reply only runs when the list changes. Mark a visible loaded
 * row in the display pass as well, once its original title matches the
 * loaded record. A marked row then differs from that original title. */
static void mark_loaded_row(u32 record)
{
    const volatile u8 *title = (const volatile u8 *)C850_DB_RECORD_TITLE(record);
    unsigned r;

    if (C850_NAV_VIEW != C850_NAV_BROWSE || (C850_DISPLAY_MODE != 1 && C850_DISPLAY_MODE != 4) ||
        C850_BROWSE_MENU_LEVEL >= 2)
        return;
    if (track_list_on()) {
        track_list_star(title);
        return;
    }
    for (r = 0; r < 3; r++) {
        volatile u8 *row = (volatile u8 *)C850_MATRIX_ROW(r);
        unsigned i, length = row[4];

        if (row[1] != 0x5A || (row[0] & 0x10) || !length || length == 255)
            continue;
        for (i = 0; i < length && title[i] && row[5 + i] == title[i]; i++)
            ;
        if (i != length || title[i])
            continue;
        for (i = length; i > 0; i--)
            row[5 + i] = row[5 + i - 1];
        row[5] = '*';
        row[4] = (u8)(length + 1);
    }
}

/* Use elapsed transport time so pitch changes, cue jumps and loop wraps
 * cannot advance the timer by jumping the playhead forward. */
void browse_playback_tick(u32 *regs, u32 *sp)
{
    volatile struct played_track *slot;
    u32 generation = mount_generation;
    u32 now = C850_TICK_MS;
    u32 elapsed = now - previous_tick;
    u32 state, record, id, i;

    (void)regs;
    (void)sp;
    previous_tick = now;
    shown_pitch = c850_effective_pitch();
    plain_titles = (u8)track_list_rows(usbb_master_key && usbb_master_key());
    if (c850_ui_flag(C850_UI_FLAG_BROWSE_OFF)) {
        previous_id = 0;
        return;
    }
    if (generation != history_generation) {
        for (i = 0; i < HISTORY_SIZE; i++) {
            played[i].id = 0;
            played[i].elapsed = 0;
        }
        previous_id = 0;
        pending_played = 0;
        history_generation = generation;
    }
    if (!export_mounted || C850_SOURCE_INDEX != 2 || !C850_IS_USB_MODE) {
        previous_id = 0;
        return;
    }
    if (pending_played && usbb_shared_mark_played(pending_played))
        pending_played = 0;
    state = C850_PLAYER_STATE;
    if ((state != C850_STATE_PLAYING && state != C850_STATE_LOOPING) ||
        !C850_DSP_TARGET_SPEED) {
        previous_id = 0;
        return;
    }
    /* db_record_of_track only returns records of the USB source. Record
     * +0x16 is the size of the list the track was loaded from, not a drive. */
    record = c850_db_record_of_track(C850_INFO_TRACK);
    id = record ? C850_DB_RECORD_ID(record) : 0;
    if (id && id == previous_id && elapsed < PLAYED_MS) {
        slot = history_slot(id);
        if (slot && slot->elapsed < PLAYED_MS) {
            elapsed += slot->elapsed;
            slot->elapsed = elapsed < PLAYED_MS ? elapsed : PLAYED_MS;
            slot->id = id;
            if (slot->elapsed == PLAYED_MS && usbb_shared_mark_played &&
                !usbb_shared_mark_played(id))
                pending_played = id;
        }
        if (slot && slot->elapsed >= PLAYED_MS)
            mark_loaded_row(record);
    }
    previous_id = id;
}

static int title_label(u16 *out, int n, u32 id);

/* What the marks of a list go by. */
struct key_marks {
    u32 key;            /* the key heard on the master deck, 0: no marks */
    s32 semitones;      /* this deck's tempo moves a key by */
    u32 sync_bpm;       /* the tempo sync would give a track, x 25; 0 without */
};

static struct key_marks shown_marks;        /* what the open list is marked for */
static struct key_marks marks_now(void);
static int marks_outdated(const struct key_marks *shown, const struct key_marks *now);

/* Replace only the title pointer handed to the stock browse reply builder.
 * The cached title and ID are also used by selection and track navigation. */
void browse_mark_title(u32 *regs, u32 *sp)
{
    static u16 marked_title[TITLE_WORDS];
    const volatile u16 *title = (const volatile u16 *)regs[7];
    volatile struct played_track *slot;
    u32 type = regs[0] & 0xFFu;  /* stock JSR delay slot moves r0 to r5 */
    u32 id;
    int n = 0, i;

    (void)sp;
    if (c850_ui_flag(C850_UI_FLAG_BROWSE_OFF) ||
        !export_mounted || history_generation != mount_generation ||
        C850_SOURCE_INDEX != 2 || C850_NAV_VIEW != C850_NAV_BROWSE ||
        (type != 0x04 && type != 0x5A && type != 0x5D))
        return;
    id = C850_U32((u32)title - C850_BROWSE_CACHE_TITLE_OFFSET);
    if (!id || id == 0xFFFFFFFFu || !title[0])
        return;
    slot = history_slot(id);
    if ((slot && slot->id == id && slot->elapsed >= PLAYED_MS) ||
        (usbb_shared_was_played && usbb_shared_was_played(id)))
        marked_title[n++] = track_list_on() ? TITLE_STAR : '*';
    n = title_label(marked_title, n, id);
    if (!n)
        return;
    for (i = 0; n < TITLE_WORDS - 1 && title[i]; i++)
        marked_title[n++] = title[i];
    if (marked_title[n - 1] >= 0xD800 && marked_title[n - 1] <= 0xDBFF)
        n--;
    marked_title[n] = 0;
    regs[7] = (u32)marked_title;
}

enum sort_mode { SORT_DEFAULT, SORT_BPM, SORT_KEY };
enum { BROWSE_REFRESH_SORT = 12, KEEP_CURSOR = 1 };

static volatile u8 selected_sort;
static u8 request_sort;  /* database task, the order of the request being served */
static u8 menu_held;
static u32 menu_pressed;

static u32 cursor_row(void)
{
    u32 r = 0;

    while (r < 3 && !(*(const volatile u8 *)C850_MATRIX_ROW(r) & C850_MATRIX_ROW_CURSOR))
        r++;
    return r;
}

static u8 highlighted_item(void)
{
    u32 r = cursor_row();
    u8 item = r < 3 ? ((const volatile u8 *)C850_MATRIX_ROW(r))[1] : 0;

    return item || r == 3 ? item : (u8)track_list_item(r);
}

static void browse_sort_menu(void)
{
    static u8 came_back;
    u32 held = C850_K2 & C850_K2_MENU;
    u32 now = C850_TICK_MS;
    u32 display = C850_DISPLAY_MODE;
    u8 item = highlighted_item();
    int track = item == C850_DB_ITEM_TRACK || item == 0x5A || item == 0x5D;

    if (c850_ui_flag(C850_UI_FLAG_BROWSE_OFF) ||
        !export_mounted || C850_SOURCE_INDEX != 2 || C850_NAV_VIEW != C850_NAV_BROWSE ||
        (display != 1 && display != 4) || C850_BROWSE_MENU_LEVEL >= 2 || C850_UI_LOCK ||
        (!track && item != C850_ITEM_MENU_CATEGORY)) {
        menu_held = 0;
        if (C850_NAV_VIEW != C850_NAV_BROWSE)
            came_back = 1;
        return;
    }
    if (held) {
        if (!menu_held) {
            menu_pressed = now;
            menu_held = 1;
        }
    } else if (menu_held) {
        menu_held = 0;
        if (now - menu_pressed < 1000u) {
            selected_sort = selected_sort == SORT_KEY ? SORT_DEFAULT : selected_sort + 1;
            if (track)
                C850_FN(0x0C039C4C, int, (u32, u32))(BROWSE_REFRESH_SORT, 0);
            if (selected_sort == SORT_BPM)
                c850_ui_flash("SORT BPM");
            else if (selected_sort == SORT_KEY)
                c850_ui_flash("SORT KEY");
            else
                c850_ui_flash("SORT DEFAULT");
        }
    } else if (track) {
        u32 revision = usbb_shared_played_revision ? usbb_shared_played_revision() : 0;
        struct key_marks marks = marks_now();

        /* While a track loads the player fetches the rows around it outside
         * BROWSE, where the titles stay as they are. */
        if (((revision && revision != displayed_shared_revision) || marks_outdated(&shown_marks, &marks) ||
             (came_back && plain_titles)) &&
            C850_FN(0x0C039C4C, int, (u32, u32))(BROWSE_REFRESH_SORT, KEEP_CURSOR) == 0) {
            came_back = 0;
            displayed_shared_revision = revision;
            shown_marks = marks;
        }
    }
}
C850_UI_TICK_HOOK(browse_sort_menu);

int browse_sort_refresh(u32 operation, u32 argument)
{
    static const u16 request[20] = {1, 3, 4};
    u32 row;

    if (operation != BROWSE_REFRESH_SORT)
        return C850_FN(0x0C03C938, int, (u32, u32))(operation, argument);
    if (!export_mounted || C850_SOURCE_INDEX != 2 || C850_NAV_VIEW != C850_NAV_BROWSE)
        return 9;
    /* Submit the same request as opening a list, without a row selection. The
     * browser rebuilds the current level and retains the scroll position. Its
     * cursor goes to the row stored for the level, which stock sets only when
     * a deeper level is opened: it would jump to row 1. */
    row = argument ? cursor_row() : 0;
    C850_BROWSER_LEVEL_CURSOR(C850_BROWSER) = row < 3 ? row : 0;
    return C850_FN(0x0C036070, int, (u32, const u16 *))(0x709u, request) ? 0 : 9;
}

static int usb_request(u32 selection)
{
    return !c850_ui_flag(C850_UI_FLAG_BROWSE_OFF) && export_mounted &&
           (selection & 0xFFFFu) == C850_DB_USB_SELECTION;
}

/* ---- the list a track was loaded from ----
 *
 * The player remembers that list twice, and neither memory knows of the order
 * in word 7: after a sort change the picked row was looked up in the old order,
 * so the display showed the picked title and the deck played the track that
 * stood on that row before.
 *
 *   the known tracks  the browser client's tracks around the loaded one, by row
 *                     number. A pick (0x0C038AF8) takes the track from there
 *                     when the list is the same (16 bytes: type, IDs). They are
 *                     dropped when a track of another list comes in (0x0C037B62).
 *   the player's copy the database's results (selection byte 2 = 3 or 4, one
 *                     per player number), with a compare of its own (0x0C0BC456)
 *                     that stops at argument word 5.
 *
 * player_order is the order of the list at the last pick. A pick in another
 * order counts as another list, asks the database with the new order, and the
 * copy and the known tracks of the old order go. Until then TRACK SEARCH stays
 * in the order the track was loaded from.
 *
 * Found by irvingjrrr-debug on the CDJ-350 (cdjs-350-mod,
 * src/library/right-song); the CDJ-850 also takes the pick from the known
 * tracks, which browse_pick covers. */
#define PLAYER_LIST(selection) (((selection) >> 16 & 0xFFu) == 3u || ((selection) >> 16 & 0xFFu) == 4u)
#define PLAYER_COPIES 5u
#define STOCK_MEMCMP  C850_FN(C850_MEMCMP, int, (const void *, const void *, u32))

static volatile u8 player_order;
static volatile u32 copies_renewed;  /* +1 per copy made in a new order */

static void renew_copy(u32 cache, u32 selection, u8 order)
{
    static u8 copy_order[PLAYER_COPIES];
    u32 player = selection >> 24;
    u32 copy;

    if (player >= PLAYER_COPIES || copy_order[player] == order)
        return;
    copy_order[player] = order;
    if (C850_BROWSE_KNOWN_LIST)     /* empty: stock takes the loaded track without a compare, and the
                                     * next one would then drop it (the first load after a sort) */
        copies_renewed++;
    copy = C850_DB_PLAYER_COPY(cache, player);
    if (copy && !(copy & 3u))
        C850_DB_COPY_REQUEST(copy) = 0;  /* empty: stock makes it anew */
}

/* Pool 0x0C038CF0 (read at 0x0C038B16, a track picked in the browser, and at
 * 0x0C038B7A before it for one list type). Is the list the known one? */
int browse_pick(const void *known, const void *list, u32 size)
{
    u32 pr = (u32)__builtin_return_address(0);
    int changed;

    if (pr != C850_BROWSE_PICK_RETURN)
        return STOCK_MEMCMP(known, list, size);
    changed = player_order != selected_sort;
    player_order = selected_sort;
    return changed ? 1 : STOCK_MEMCMP(known, list, size);
}

/* Pool 0x0C037C50 (read at 0x0C037B7C, a track of the player's list comes in):
 * a difference once after a copy was made in a new order. */
int browse_known_tracks(const void *known, const void *list, u32 size)
{
    static u32 seen;
    u32 now = copies_renewed;

    if (now != seen) {
        seen = now;
        return 1;
    }
    return STOCK_MEMCMP(known, list, size);
}

/* Every database request passes the menu cache, which compares the request,
 * the selection's media byte and argument words 1..7. Word 7 is zero in
 * every USB browse request, so it carries the order: a list cached in one
 * order is never reused in another, and the requests that bypass the cache
 * (playlists, 0x1105) are rebuilt anyway. */
int browse_track_cache(u32 cache, u32 selection, u32 request, volatile u32 *arguments)
{
    request_sort = SORT_DEFAULT;
    if (usb_request(selection)) {
        if (PLAYER_LIST(selection)) {
            if (!C850_BROWSE_KNOWN_TRACKS)
                player_order = selected_sort;   /* the first pick has nothing to compare */
            request_sort = player_order;
            renew_copy(cache, selection, request_sort);
        } else {
            request_sort = selected_sort;
        }
        arguments[C850_DB_REQUEST_SPARE_ARG] = request_sort;
    }
    return C850_FN(C850_DB_MENU_CACHE, int, (u32, u32, u32, volatile u32 *))
        (cache, selection, request, arguments);
}

struct id_row {
    u32 id;
    u32 row;
};

static int id_row_before(const struct id_row *a, const struct id_row *b)
{
    return a->id < b->id;
}

static void sort_id_rows(struct id_row *v, u32 n)
{
    u32 gap, i, j;

    for (gap = n / 2; gap; gap /= 2)
        for (i = gap; i < n; i++) {
            struct id_row t = v[i];

            for (j = i; j >= gap && id_row_before(&t, &v[j - gap]); j -= gap)
                v[j] = v[j - gap];
            v[j] = t;
        }
}

static const struct id_row *find_id(const struct id_row *v, u32 n, u32 id)
{
    u32 lo = 0, hi = n;

    while (lo < hi) {
        u32 mid = (lo + hi) / 2;

        if (v[mid].id < id)
            lo = mid + 1;
        else
            hi = mid;
    }
    return lo < n && v[lo].id == id ? &v[lo] : 0;
}

static u32 column_u32(u32 row, u32 column)
{
    u8 converted = 0;
    u32 *value = C850_FN(C850_DB_ROW_COLUMN, u32 *, (u32, u32, u8 *))(row, column, &converted);
    u32 v = value ? *value : 0;

    if (converted)
        C850_FN(C850_DB_FREE, void, (void *))(value);
    return v;
}

/* One pass over djdbContent: the sort value of every result row, by the
 * row's content ID. Rows whose ID the table lacks keep 0xFFFFFFFF (last). */
static int content_values(u32 selection, const struct id_row *ids, u32 count, u32 *values)
{
    u32 (*query)(u32, u32, u32, u32, u32, u32) =
        C850_FN(C850_DB_TRACK_QUERY, u32, (u32, u32, u32, u32, u32, u32));
    u32 column = request_sort == SORT_BPM ? DB_BPM_COL : DB_KEY_COL;
    u32 cursor, row, error = 0, i;

    for (i = 0; i < count; i++)
        values[i] = 0xFFFFFFFFu;
    cursor = query(0, 4, 0xFFFFFFFFu, 0xFFFFFFFFu, 0xFFFFFFFFu, selection);
    if (!cursor)
        return 0;
    while ((row = C850_FN(C850_DB_CURSOR_NEXT, u32, (u32, u32 *))(cursor, &error)) != 0) {
        const struct id_row *hit = find_id(ids, count, column_u32(row, DB_ID_COL));

        if (hit) {
            u32 v = column_u32(row, column);
            const struct id_row *first = hit;

            /* a playlist may hold the same track twice */
            while (first > ids && first[-1].id == hit->id)
                first--;
            for (; first < ids + count && first->id == hit->id; first++)
                values[first->row] = v;
        }
    }
    C850_FN(C850_DB_CURSOR_CLOSE, int, (u32))(cursor);
    return 1;
}

/* ---- keys ---- */

/* Camelot order: 2 * number, + 1 for major ("8A" 16, "8B" 17). 0: no key. */
#define KEY_RANK_MAX 25u
#define KEY_IDS 40u

/* Work space of rank_keys and read_tags, which run one after the other in the database task. */
static union {
    struct seen_key { u32 id, rank; } seen[KEY_IDS];
    u32 ids[KEY_IDS];
} key_work;

static u32 key_rank(const volatile u8 *text)
{
    int minor = 0, n = info_order_camelot(text, &minor);

    return n ? (u32)n * 2u + (minor ? 0u : 1u) : 0u;
}

static u32 key_id_rank(u32 id)
{
    u32 text = 0, i = 0;
    u8 name[8];

    if (!id || id == 0xFFFFFFFFu ||
        C850_FN(C850_DB_KEY_NAME, int, (u32, u32 *))(id, &text) != 0 || !text)
        return 0;
    for (; i < sizeof name - 1 && C850_U16(text + 2 * i) >= 0x20 && C850_U16(text + 2 * i) < 0x7F; i++)
        name[i] = (u8)C850_U16(text + 2 * i);
    name[i] = 0;
    return key_rank(name);
}

/* Key IDs to Camelot ranks, so KEY sorts around the wheel. A key that is no
 * Camelot key comes after those, by its ID; a track without one last. */
static void rank_keys(u32 *key, u32 count)
{
    struct seen_key *seen = key_work.seen;
    u32 used = 0, i, k;

    for (i = 0; i < count; i++) {
        u32 id = key[i], rank;

        if (!id || id == 0xFFFFFFFFu) {
            key[i] = 0xFFFFFFFFu;
            continue;
        }
        for (k = 0; k < used && seen[k].id != id; k++)
            ;
        rank = k < used ? seen[k].rank : key_id_rank(id);
        if (k == used && used < KEY_IDS) {
            seen[used].id = id;
            seen[used++].rank = rank;
        }
        key[i] = rank ? rank : (id & 0x7FFFFFFFu) + KEY_RANK_MAX + 1u;
    }
}

/* ---- the BPM and key of every track on the stick, for the titles ----
 *
 * Read once per mounted export, when the first track list is made, in one
 * pass over djdbContent like the one each sorted list takes. The database
 * task makes it, the browse reply reads it. Without the memory for it the
 * titles just have no labels. */
struct tag {
    u32 id;
    u16 bpm;    /* x 100, 0 unknown or above 655 */
    u8 key;     /* index into the pass's key IDs, then the Camelot rank */
};
#define TAG_STEP 1024u
#define TAG_LIMIT 32768u

static struct tag *tags;            /* sorted by id */
static volatile u32 tag_count;
static u32 tag_generation;          /* the mount they were tried for */

static void sort_tags(struct tag *v, u32 n)
{
    u32 gap, i, j;

    for (gap = n / 2; gap; gap /= 2)
        for (i = gap; i < n; i++) {
            struct tag t = v[i];

            for (j = i; j >= gap && t.id < v[j - gap].id; j -= gap)
                v[j] = v[j - gap];
            v[j] = t;
        }
}

static void read_tags(u32 selection)
{
    u32 *key_ids = key_work.ids;
    void *(*alloc)(u32) = C850_FN(C850_DB_MALLOC, void *, (u32));
    void (*release)(void *) = C850_FN(C850_DB_FREE, void, (void *));
    u32 cursor, row, error = 0, n = 0, room = 0, keys = 1, i, k;
    struct tag *v = 0, *old = tags;

    tag_generation = mount_generation;
    tag_count = 0;
    tags = 0;
    release(old);
    cursor = C850_FN(C850_DB_TRACK_QUERY, u32, (u32, u32, u32, u32, u32, u32))
        (0, 4, 0xFFFFFFFFu, 0xFFFFFFFFu, 0xFFFFFFFFu, selection);
    if (!cursor)
        return;
    while (n < TAG_LIMIT &&
           (row = C850_FN(C850_DB_CURSOR_NEXT, u32, (u32, u32 *))(cursor, &error)) != 0) {
        u32 bpm, key;

        if (n == room) {
            struct tag *more = alloc((room + TAG_STEP) * sizeof *more);

            for (i = 0; more && i < n; i++)
                more[i] = v[i];
            release(v);
            v = more;
            room += TAG_STEP;
            if (!v)
                break;
        }
        bpm = column_u32(row, DB_BPM_COL);
        key = column_u32(row, DB_KEY_COL);
        for (k = 1; k < keys && key_ids[k] != key; k++)
            ;
        if (k == keys) {
            if (keys < KEY_IDS)
                key_ids[keys++] = key;
            else
                k = 0;
        }
        v[n].id = column_u32(row, DB_ID_COL);
        v[n].bpm = bpm > 0xFFFFu ? 0 : (u16)bpm;
        v[n++].key = (u8)k;
    }
    C850_FN(C850_DB_CURSOR_CLOSE, int, (u32))(cursor);
    if (!v)
        return;
    for (k = 1; k < keys; k++)
        key_ids[k] = key_id_rank(key_ids[k]);
    for (i = 0; i < n; i++)
        v[i].key = (u8)key_ids[v[i].key];
    sort_tags(v, n);
    tags = v;
    tag_count = n;
}

/* The reply task asks while the database task may drop the table: interrupts
 * are off for the few steps of the search. */
static int track_tag(u32 id, struct tag *out)
{
    u32 sr = c850_irq_save();
    u32 lo = 0, hi = tag_generation == mount_generation ? tag_count : 0, n = hi;
    int hit;

    while (lo < hi) {
        u32 mid = (lo + hi) / 2;

        if (tags[mid].id < id)
            lo = mid + 1;
        else
            hi = mid;
    }
    hit = lo < n && tags[lo].id == id;
    if (hit)
        *out = tags[lo];
    c850_irq_restore(sr);
    return hit;
}

/* ---- what a title shows in front ---- */

/* The key you hear, by info_order's rule for the INFO screen, so both agree:
 * with MASTER TEMPO off the pitch moves it by whole semitones. */
static u32 heard_key(u32 key, s32 pitch)
{
    if (key < 2u || key > KEY_RANK_MAX || C850_MASTER_TEMPO == 1)
        return key;
    return (u32)info_order_camelot_shift((int)(key / 2u), info_order_semitones(pitch)) * 2u + (key & 1u);
}

/* Keys that mix on the Camelot wheel: the same, one step around it, or the
 * same number's other letter. */
int browse_keys_fit(u32 a, u32 b)
{
    u32 d;

    if (a < 2u || b < 2u || a > KEY_RANK_MAX || b > KEY_RANK_MAX)
        return 0;
    if (a / 2u == b / 2u)
        return 1;
    d = (a / 2u + 12u - b / 2u) % 12u;
    return (a & 1u) == (b & 1u) && (d == 1u || d == 11u);
}

static struct key_marks marks_now(void)
{
    struct key_marks m = { 0, 0, 0 };

    if (!track_list_on())
        return m;
    if (usbb_master_key)
        m.key = usbb_master_key();
    if (C850_MASTER_TEMPO != 1) {
        m.semitones = info_order_semitones(shown_pitch);
        if (usbb_sync_bpm)
            m.sync_bpm = usbb_sync_bpm();
    }
    return m;
}

/* The key you would hear a track with this key and BPM (x 100) in, on this deck.
 * With sync on it would play at the master's tempo, if the tempo range reaches
 * that, else at this deck's. */
static u32 track_heard_key(u32 key, u32 bpm)
{
    s32 pitch;

    if (!usbb_sync_pitch || !usbb_sync_pitch(bpm, &pitch))
        pitch = shown_pitch;
    return heard_key(key, pitch);
}

/* The open list's marks no longer hold: another key, or a tempo that moves
 * some of them, for half a second. */
#define MARKS_SETTLE_MS 500u
static int marks_outdated(const struct key_marks *shown, const struct key_marks *now)
{
    static u32 since;
    s32 bpm = (s32)(now->sync_bpm - shown->sync_bpm);

    if (now->key == shown->key && now->semitones == shown->semitones &&
        (u32)(bpm < 0 ? -bpm : bpm) * 200u <= now->sync_bpm) {
        since = C850_TICK_MS;
        return 0;
    }
    return C850_TICK_MS - since >= MARKS_SETTLE_MS;
}

static int put_number(u16 *out, int n, u32 v)
{
    if (v >= 100u)
        out[n++] = (u16)('0' + v / 100u % 10u);
    if (v >= 10u)
        out[n++] = (u16)('0' + v / 10u % 10u);
    out[n++] = (u16)('0' + v % 10u);
    return n;
}

/* The USB link sends this to the other deck (usbb_link's link.c). */
u32 browse_track_key(int track)
{
    u32 record = c850_db_record_of_track(track);

    return record ? heard_key(key_rank((const volatile u8 *)C850_DB_RECORD_KEY(record)), shown_pitch) : 0;
}

/* With track_list a title goes to the display as "|128|8A|Title", which
 * track_list_rows draws as columns. The key is the one you would hear. On the USB link a '=' after the first bar
 * marks a key that mixes with the track on the master deck. */
static int title_label(u16 *out, int n, u32 id)
{
    struct tag t;
    u32 key;

    if (!track_list_on() || !track_tag(id, &t))
        return n;
    key = track_heard_key(t.key, t.bpm);
    out[n++] = '|';
    if (usbb_master_key && browse_keys_fit(key, usbb_master_key()))
        out[n++] = '=';
    if (t.bpm)
        n = put_number(out, n, (t.bpm + 50u) / 100u);
    out[n++] = '|';
    if (key) {
        n = put_number(out, n, key / 2u);
        out[n++] = key & 1u ? 'B' : 'A';
    }
    out[n++] = '|';
    return n;
}

/* Reorder the published index by value, keeping the stock order (title,
 * playlist position, ...) among equal values. */
static void order_index(volatile u16 *index, u32 count, const u32 *values, struct id_row *work)
{
    u32 gap, i, j;

    for (i = 0; i < count; i++) {
        work[i].id = values[index[i]];
        work[i].row = (i << 16) | index[i];
    }
    for (gap = count / 2; gap; gap /= 2)
        for (i = gap; i < count; i++) {
            struct id_row t = work[i];

            for (j = i; j >= gap && (t.id < work[j - gap].id ||
                 (t.id == work[j - gap].id && t.row < work[j - gap].row)); j -= gap)
                work[j] = work[j - gap];
            work[j] = t;
        }
    for (i = 0; i < count; i++)
        index[i] = (u16)work[i].row;
}

static int is_track_list(u32 results)
{
    u32 rows = C850_DB_RESULTS_ROWS(results);

    return rows && C850_DB_RESULTS_COUNT(results) && C850_DB_ROW_TYPE(rows) == C850_DB_ITEM_TRACK;
}

static void sort_results(u32 results)
{
    void *(*alloc)(u32) = C850_FN(C850_DB_MALLOC, void *, (u32));
    void (*release)(void *) = C850_FN(C850_DB_FREE, void, (void *));
    volatile u16 *index = (volatile u16 *)C850_DB_RESULTS_INDEX(results);
    u32 rows = C850_DB_RESULTS_ROWS(results);
    u32 count = C850_DB_RESULTS_COUNT(results);
    struct id_row *ids;
    u32 *values;
    u32 i;

    if (!index || !rows || count < 2)
        return;
    for (i = 0; i < count; i++)
        if (C850_DB_ROW_TYPE(rows + i * C850_DB_ROW_SIZE) != C850_DB_ITEM_TRACK)
            return;  /* not a track list (artists, playlists, keys, ...) */
    ids = alloc(count * sizeof *ids);
    values = alloc(count * sizeof *values);
    if (ids && values) {
        for (i = 0; i < count; i++) {
            ids[i].id = C850_DB_ROW_ID(rows + i * C850_DB_ROW_SIZE);
            ids[i].row = i;
        }
        sort_id_rows(ids, count);
        if (content_values(C850_DB_RESULTS_SELECTION(results), ids, count, values)) {
            if (request_sort == SORT_KEY && track_list_on())
                rank_keys(values, count);
            order_index(index, count, values, ids);
            if (C850_DB_RESULTS_NUMBERED(results))
                for (i = 0; i < count; i++)
                    C850_DB_ROW_POSITION(rows + index[i] * C850_DB_ROW_SIZE) = (u16)(i + 1);
        }
    }
    release(ids);
    release(values);
}

/* Every list's results pass the stock finalizer, which builds the index in
 * the list's own order. Track lists are then reordered by BPM or key: TRACK,
 * playlists, an artist's or album's tracks, a key's tracks, HISTORY, ... */
int browse_sort_results(u32 results)
{
    int status = C850_FN(C850_DB_FINISH_RESULTS, int, (u32))(results);

    if (status == 0 && results && usb_request(C850_DB_RESULTS_SELECTION(results))) {
        if (track_list_on() && tag_generation != mount_generation && is_track_list(results))
            read_tags(C850_DB_RESULTS_SELECTION(results));
        if (request_sort != SORT_DEFAULT)
            sort_results(results);
    }
    return status;
}

static const char *browse_utility_value(void)
{
    return c850_ui_flag(C850_UI_FLAG_BROWSE_OFF) ? "OFF" : "ON";
}

static void browse_utility_select(void)
{
    int off = !c850_ui_flag(C850_UI_FLAG_BROWSE_OFF);

    if (off)
        selected_sort = SORT_DEFAULT;
    c850_ui_set_flag(C850_UI_FLAG_BROWSE_OFF, off);
}

static const c850_ui_utility_item browse_utility_item = {
    70u, "BROWSE MODS", browse_utility_value, browse_utility_select,
};
C850_UI_UTILITY_ITEM(browse_utility_item);
