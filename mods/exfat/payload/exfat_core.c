/* SPDX-License-Identifier: GPL-2.0-or-later */
/* exfat_core.c -- see include/exfat_core.h. Written from the exFAT
 * specification (Microsoft, 2019); on-disk values are little-endian and are
 * read byte by byte, so the code is the same on the big-endian SH-2A. */
#include "exfat_core.h"

#define EOC 0xFFFFFFFFu
#define EXF_MAX_IO 64u                     /* sectors per sector call */

static exf_u32 le16(const exf_u8 *p) { return (exf_u32)p[0] | (exf_u32)p[1] << 8; }
static exf_u32 le32(const exf_u8 *p)
{
    return (exf_u32)p[0] | (exf_u32)p[1] << 8 | (exf_u32)p[2] << 16 | (exf_u32)p[3] << 24;
}

static void copy(void *dst, const void *src, exf_u32 n)
{
    exf_u8 *d = dst;
    const exf_u8 *s = src;
    while (n--)
        *d++ = *s++;
}

static void zero(void *dst, exf_u32 n)
{
    exf_u8 *d = dst;
    while (n--)
        *d++ = 0;
}

static int aligned16(const void *p) { return ((unsigned long)p & 15u) == 0; }

/* ---- the metadata window (one sector) ------------------------------------ */

static const exf_u8 *win(struct exf_vol *v, exf_u32 lba)
{
    if (!v->win_valid || v->win_lba != lba) {
        v->win_valid = 0;
        if (v->read(v->ctx, lba, v->win, 1))
            return 0;
        v->win_lba = lba;
        v->win_valid = 1;
    }
    return v->win;
}

/* ---- clusters -------------------------------------------------------------- */

static exf_u32 cluster_lba(const struct exf_vol *v, exf_u32 cl)
{
    return v->heap_lba + ((cl - 2) << v->spc_shift);
}

static int valid_cluster(const struct exf_vol *v, exf_u32 cl)
{
    return cl >= 2 && cl - 2 < v->clusters;
}

static int fat_next(struct exf_vol *v, exf_u32 cl, exf_u32 *next)
{
    const exf_u8 *s = win(v, v->fat_lba + (cl >> 7));
    if (!s)
        return EXF_EIO;
    *next = le32(s + (cl & 127) * 4);
    return 0;
}

/* Cluster number of cluster index `idx` of `run`: 0 and *out = EOC past the
 * end of a chain. The cache (ci, cc) keeps the last answer; cc == 0 means none. */
static int run_cluster(struct exf_vol *v, const struct exf_run *run, exf_u32 idx,
                       exf_u32 *ci, exf_u32 *cc, exf_u32 *out)
{
    exf_u32 i, cl;
    int r;

    if (run->nofat) {
        cl = run->first + idx;
        if (cl < run->first || !valid_cluster(v, cl))
            return EXF_ECORRUPT;
        *out = cl;
        return 0;
    }
    if (*cc && *ci <= idx) {
        i = *ci;
        cl = *cc;
    } else {
        i = 0;
        cl = run->first;
    }
    while (i < idx) {
        if (!valid_cluster(v, cl))
            return EXF_ECORRUPT;
        r = fat_next(v, cl, &cl);
        if (r)
            return r;
        if (cl >= 0xFFFFFFF8u) {
            *out = EOC;
            return 0;
        }
        i++;
    }
    if (!valid_cluster(v, cl))
        return EXF_ECORRUPT;
    *ci = i;
    *cc = cl;
    *out = cl;
    return 0;
}

/* ---- mount ----------------------------------------------------------------- */

static int is_vbr(const exf_u8 *s)
{
    static const char name[8] = {'E', 'X', 'F', 'A', 'T', ' ', ' ', ' '};
    int i;
    for (i = 0; i < 8; i++)
        if (s[3 + i] != (exf_u8)name[i])
            return 0;
    for (i = 11; i < 64; i++)
        if (s[i])
            return 0;
    return s[510] == 0x55 && s[511] == 0xAA && s[108] == 9 && s[109] <= 16 && (s[110] == 1 || s[110] == 2);
}

static int take_vbr(struct exf_vol *v, exf_u32 lba)
{
    const exf_u8 *s = win(v, lba);
    if (!s)
        return EXF_EIO;
    if (!is_vbr(s))
        return EXF_ENOFS;
    v->vol_lba = lba;
    v->vol_sectors = le32(s + 72);
    v->fat_lba = lba + le32(s + 80);
    v->heap_lba = lba + le32(s + 88);
    v->clusters = le32(s + 92);
    v->root = le32(s + 96);
    v->serial = le32(s + 100);
    v->spc_shift = s[109];
    v->percent_in_use = s[112];
    if (!v->clusters || !valid_cluster(v, v->root) || le32(s + 84) * 128u < v->clusters + 2)
        return EXF_ECORRUPT;
    return 0;
}

static const exf_u8 basic_data[16] = {0xA2, 0xA0, 0xD0, 0xEB, 0xE5, 0xB9, 0x33, 0x44,
                                      0x87, 0xC0, 0x68, 0xB6, 0xB7, 0x26, 0x99, 0xC7};

static int find_gpt(struct exf_vol *v)
{
    exf_u32 table, count, size, i;
    const exf_u8 *s = win(v, 1);
    if (!s)
        return EXF_EIO;
    if (s[0] != 'E' || s[1] != 'F' || s[2] != 'I' || s[3] != ' ' || s[4] != 'P' || s[5] != 'A'
        || s[6] != 'R' || s[7] != 'T')
        return EXF_ENOFS;
    table = le32(s + 72);
    count = le32(s + 80);
    size = le32(s + 84);
    if (size < 128 || size > EXF_SECTOR || EXF_SECTOR % size || count > 256)
        return EXF_ENOFS;
    for (i = 0; i < count; i++) {
        exf_u32 off = i * size, j;
        const exf_u8 *e = win(v, table + off / EXF_SECTOR);
        if (!e)
            return EXF_EIO;
        e += off % EXF_SECTOR;
        for (j = 0; j < 16 && e[j] == basic_data[j]; j++)
            ;
        if (j == 16 && !le32(e + 36)) {
            exf_u32 first = le32(e + 32);
            int r = take_vbr(v, first);
            if (r != EXF_ENOFS)
                return r;
        }
    }
    return EXF_ENOFS;
}

int exf_mount(struct exf_vol *v)
{
    const exf_u8 *s;
    exf_u8 types[4];
    exf_u32 lbas[4];
    int i, r;

    v->win_valid = 0;
    s = win(v, 0);
    if (!s)
        return EXF_EIO;
    if (is_vbr(s))
        return take_vbr(v, 0);
    if (s[510] != 0x55 || s[511] != 0xAA)
        return EXF_ENOFS;
    for (i = 0; i < 4; i++) {
        types[i] = s[0x1BE + 16 * i + 4];
        lbas[i] = le32(s + 0x1BE + 16 * i + 8);
    }
    for (i = 0; i < 4; i++) {
        if (types[i] == 0x07 && lbas[i]) {
            r = take_vbr(v, lbas[i]);
            if (r != EXF_ENOFS)
                return r;
        } else if (types[i] == 0xEE) {
            r = find_gpt(v);
            if (r != EXF_ENOFS)
                return r;
        }
    }
    return EXF_ENOFS;
}

/* ---- directories ----------------------------------------------------------- */

/* Copies entry `index` of `d`'s run into e32; 0, 1 at the end of the run, or < 0. */
static int read_entry(struct exf_vol *v, struct exf_dir *d, exf_u32 index, exf_u8 *e32)
{
    exf_u32 off = index * 32, cl, cshift = v->spc_shift + 9;
    const exf_u8 *s;
    int r;

    if (index >= 0x8000000u || off >= d->run.size)
        return 1;
    r = run_cluster(v, &d->run, off >> cshift, &d->cl_idx, &d->cl, &cl);
    if (r)
        return r;
    if (cl == EOC)
        return 1;
    s = win(v, cluster_lba(v, cl) + ((off >> 9) & ((1u << v->spc_shift) - 1)));
    if (!s)
        return EXF_EIO;
    copy(e32, s + (off & 511), 32);
    return 0;
}

int exf_root(struct exf_vol *v, struct exf_dir *d)
{
    d->run.first = v->root;
    d->run.size = EOC;
    d->run.nofat = 0;
    d->index = 0;
    d->cl_idx = d->cl = 0;
    return 0;
}

int exf_dir_open(const struct exf_ent *e, struct exf_dir *d)
{
    if (!(e->attr & EXF_ATTR_DIR))
        return EXF_ENOTDIR;
    d->run = e->data;
    d->index = 0;
    d->cl_idx = d->cl = 0;
    return 0;
}

static exf_u32 cap(exf_u32 lo, exf_u32 hi) { return hi ? 0xFFFFFFFFu : lo; }

/* Decodes the set whose File entry is `first` at `index`; returns the number
 * of entries it spans, or < 0 (EXF_ECORRUPT for a broken set). */
static int decode_set(struct exf_vol *v, struct exf_dir *d, exf_u32 index, const exf_u8 *first,
                      struct exf_ent *e)
{
    exf_u8 s[32];
    exf_u32 n = first[1], i, k, sum = 0, name_len = 0;
    int r;

    if (n < 2 || n > 18)
        return EXF_ECORRUPT;
    for (k = 0; k < 32; k++)
        if (k != 2 && k != 3)
            sum = (((sum & 1) ? 0x8000u : 0) + (sum >> 1) + first[k]) & 0xFFFFu;
    e->attr = (exf_u16)le16(first + 4);
    e->mtime = le32(first + 12);
    for (i = 1; i <= n; i++) {
        r = read_entry(v, d, index + i, s);
        if (r)
            return r < 0 ? r : EXF_ECORRUPT;
        for (k = 0; k < 32; k++)
            sum = (((sum & 1) ? 0x8000u : 0) + (sum >> 1) + s[k]) & 0xFFFFu;
        if (i == 1) {
            if (s[0] != 0xC0)
                return EXF_ECORRUPT;
            e->data.nofat = (s[1] & 2) != 0;
            name_len = s[3];
            e->valid = cap(le32(s + 8), le32(s + 12));
            e->data.first = le32(s + 20);
            e->size_hi = le32(s + 28);
            e->data.size = cap(le32(s + 24), e->size_hi);
        } else if (s[0] == 0xC1) {
            for (k = 0; k < 15; k++) {
                exf_u32 at = (i - 2) * 15 + k;
                if (at < EXF_NAME_MAX)
                    e->name[at] = (exf_u16)le16(s + 2 + 2 * k);
            }
        }
    }
    if (sum != le16(first + 2) || !name_len || name_len > (n - 1) * 15)
        return EXF_ECORRUPT;
    e->namelen = (exf_u8)name_len;
    e->name[name_len] = 0;
    e->dir = d->run;
    e->index = index;
    if (e->data.size && !valid_cluster(v, e->data.first))
        return EXF_ECORRUPT;
    if (e->attr & EXF_ATTR_DIR)
        e->valid = e->data.size;
    if (e->valid > e->data.size)
        e->valid = e->data.size;
    return (int)n + 1;
}

int exf_dir_next(struct exf_vol *v, struct exf_dir *d, struct exf_ent *e)
{
    exf_u8 s[32];
    int r;

    for (;;) {
        r = read_entry(v, d, d->index, s);
        if (r)
            return r < 0 ? r : 0;
        if (s[0] == 0)
            return 0;                     /* end of directory marker */
        if (s[0] != 0x85) {
            d->index++;                   /* unused, deleted, bitmap, up-case, label, vendor */
            continue;
        }
        r = decode_set(v, d, d->index, s, e);
        if (r == EXF_ECORRUPT) {
            d->index++;                   /* skip a broken set, keep listing */
            continue;
        }
        if (r < 0)
            return r;
        d->index += (exf_u32)r;
        return 1;
    }
}

int exf_entry_at(struct exf_vol *v, const struct exf_run *dir, exf_u32 index, struct exf_ent *e)
{
    struct exf_dir d;
    exf_u8 s[32];
    int r;

    d.run = *dir;
    d.index = index;
    d.cl_idx = d.cl = 0;
    r = read_entry(v, &d, index, s);
    if (r)
        return r < 0 ? r : EXF_ENOENT;
    if (s[0] != 0x85)
        return EXF_ENOENT;
    r = decode_set(v, &d, index, s, e);
    return r < 0 ? r : 0;
}

int exf_label(struct exf_vol *v, exf_u16 out[12])
{
    struct exf_dir d;
    exf_u8 s[32];
    exf_u32 i, n;
    int r;

    out[0] = 0;
    exf_root(v, &d);
    for (; d.index < 4096; d.index++) {
        r = read_entry(v, &d, d.index, s);
        if (r)
            return r < 0 ? r : 0;
        if (s[0] == 0)
            return 0;
        if (s[0] == 0x83) {
            n = s[1] > 11 ? 11 : s[1];
            for (i = 0; i < n; i++)
                out[i] = (exf_u16)le16(s + 2 + 2 * i);
            out[n] = 0;
            return 0;
        }
    }
    return 0;
}

int exf_percent_in_use(struct exf_vol *v)
{
    return v->percent_in_use <= 100 ? v->percent_in_use : -1;
}

static exf_u32 fold(exf_u32 c)
{
    if (c >= 'a' && c <= 'z')
        return c - 32;
    if (c >= 0xE0 && c <= 0xFE && c != 0xF7)
        return c - 32;
    if (c == 0xFF)
        return 0x178;
    return c;
}

/* 0 = equal exactly, 1 = equal when folded, 2 = different. */
static int name_cmp(const exf_u16 *a, exf_u32 alen, const exf_u16 *b, exf_u32 blen)
{
    exf_u32 i;
    int folded = 0;
    if (alen != blen)
        return 2;
    for (i = 0; i < alen; i++)
        if (a[i] != b[i]) {
            if (fold(a[i]) != fold(b[i]))
                return 2;
            folded = 1;
        }
    return folded;
}

static int is_sep(exf_u16 c) { return c == '/' || c == '\\'; }

int exf_lookup(struct exf_vol *v, const exf_u16 *path, struct exf_ent *e, struct exf_dir *d)
{
    exf_u32 len, best_index = 0;
    struct exf_run best_dir = {0, 0, 0};
    int r, have;

    exf_root(v, d);
    while (is_sep(*path))
        path++;
    if (!*path) {
        zero(e, sizeof *e);
        e->attr = EXF_ATTR_DIR;
        e->data = d->run;
        e->valid = e->data.size;
        return 0;
    }
    for (;;) {
        for (len = 0; path[len] && !is_sep(path[len]); len++)
            ;
        if (len > EXF_NAME_MAX)
            return EXF_ENOENT;
        have = 0;
        /* An exact match wins; the first folded match is the fallback. */
        while ((r = exf_dir_next(v, d, e)) > 0) {
            int c = name_cmp(e->name, e->namelen, path, len);
            if (c == 0) {
                have = 2;
                break;
            }
            if (c == 1 && !have) {
                have = 1;
                best_dir = e->dir;
                best_index = e->index;
            }
        }
        if (r < 0)
            return r;
        if (have == 1) {
            r = exf_entry_at(v, &best_dir, best_index, e);
            if (r)
                return r;
        } else if (!have) {
            return EXF_ENOENT;
        }
        path += len;
        while (is_sep(*path))
            path++;
        if (!*path)
            return 0;
        r = exf_dir_open(e, d);
        if (r)
            return r;
    }
}

/* ---- files ----------------------------------------------------------------- */

int exf_open(struct exf_vol *v, const struct exf_ent *e, struct exf_file *f,
             exf_u8 *buf, exf_u32 buf_sectors, int writable)
{
    if (e->attr & EXF_ATTR_DIR)
        return EXF_EINVAL;
    if (!buf || !buf_sectors || !aligned16(buf))
        return EXF_EINVAL;
    f->vol = v;
    f->data = e->data;
    f->valid = e->valid;
    f->pos = 0;
    f->cl_idx = f->cl = 0;
    f->buf = buf;
    f->buf_sectors = buf_sectors;
    f->buf_lba = 0;
    f->buf_n = 0;
    f->buf_dirty = 0;
    f->writable = writable ? 1 : 0;
    return 0;
}

int exf_flush(struct exf_file *f)
{
    if (f->buf_dirty) {
        if (f->vol->write(f->vol->ctx, f->buf_lba, f->buf, f->buf_n))
            return EXF_EIO;
        f->buf_dirty = 0;
    }
    return 0;
}

/* The sector of file offset `pos` and how many sectors of the same cluster follow it (itself included). */
static int locate(struct exf_file *f, exf_u32 pos, exf_u32 *lba, exf_u32 *left)
{
    struct exf_vol *v = f->vol;
    exf_u32 cshift = v->spc_shift + 9, cl, sec;
    int r = run_cluster(v, &f->data, pos >> cshift, &f->cl_idx, &f->cl, &cl);
    if (r)
        return r;
    if (cl == EOC)
        return EXF_ECORRUPT;              /* the chain is shorter than DataLength */
    sec = (pos >> 9) & ((1u << v->spc_shift) - 1);
    *lba = cluster_lba(v, cl) + sec;
    *left = (1u << v->spc_shift) - sec;
    return 0;
}

/* Makes the file buffer hold `lba` (reading ahead up to `left` sectors); returns its slot. */
static int buffer(struct exf_file *f, exf_u32 lba, exf_u32 left, exf_u8 **at)
{
    exf_u32 n;
    int r;
    if (f->buf_n && lba >= f->buf_lba && lba < f->buf_lba + f->buf_n) {
        *at = f->buf + (lba - f->buf_lba) * EXF_SECTOR;
        return 0;
    }
    r = exf_flush(f);
    if (r)
        return r;
    n = left < f->buf_sectors ? left : f->buf_sectors;
    f->buf_n = 0;
    if (f->vol->read(f->vol->ctx, lba, f->buf, n))
        return EXF_EIO;
    f->buf_lba = lba;
    f->buf_n = n;
    *at = f->buf;
    return 0;
}

int exf_read(struct exf_file *f, void *dst, exf_u32 n)
{
    exf_u8 *d = dst, *at;
    exf_u32 done = 0, lba, left, off, k;
    int r;

    if (f->pos >= f->data.size)
        return 0;
    if (n > f->data.size - f->pos)
        n = f->data.size - f->pos;
    while (done < n) {
        exf_u32 pos = f->pos;
        if (pos >= f->valid) {            /* past ValidDataLength the content is zero */
            k = n - done;
            zero(d + done, k);
            f->pos += k;
            done += k;
            break;
        }
        r = locate(f, pos, &lba, &left);
        if (r)
            return done ? (int)done : r;
        off = pos & 511;
        k = n - done;
        if (k > f->valid - pos)
            k = f->valid - pos;
        if (!off && k >= EXF_SECTOR && aligned16(d + done)
            && !(f->buf_n && f->buf_lba < lba + left && lba < f->buf_lba + f->buf_n)) {
            /* Whole sectors straight into the caller's buffer (no buffered sector overlaps them). */
            exf_u32 secs = k >> 9;
            if (secs > left)
                secs = left;
            if (secs > EXF_MAX_IO)
                secs = EXF_MAX_IO;
            if (f->vol->read(f->vol->ctx, lba, d + done, secs))
                return done ? (int)done : EXF_EIO;
            k = secs << 9;
        } else {
            r = buffer(f, lba, left, &at);
            if (r)
                return done ? (int)done : r;
            if (k > EXF_SECTOR - off)
                k = EXF_SECTOR - off;
            copy(d + done, at + off, k);
        }
        f->pos += k;
        done += k;
    }
    return (int)done;
}

int exf_write(struct exf_file *f, const void *src, exf_u32 n)
{
    const exf_u8 *s = src;
    exf_u8 *at;
    exf_u32 done = 0, lba, left, off, k;
    int r;

    if (!f->writable)
        return EXF_EROFS;
    if (f->pos > f->valid || n > f->valid - f->pos)
        return EXF_ESPACE;                /* nothing is written: the caller sees the whole call fail */
    while (done < n) {
        r = locate(f, f->pos, &lba, &left);
        if (r)
            return done ? (int)done : r;
        off = f->pos & 511;
        k = n - done;
        if (k > EXF_SECTOR - off)
            k = EXF_SECTOR - off;
        r = buffer(f, lba, k == EXF_SECTOR ? 1 : left, &at);
        if (r)
            return done ? (int)done : r;
        copy(at + off, s + done, k);
        f->buf_dirty = 1;
        f->pos += k;
        done += k;
    }
    return (int)done;
}

int exf_seek(struct exf_file *f, exf_u32 pos)
{
    if (pos > f->data.size)
        return EXF_EINVAL;
    f->pos = pos;
    return 0;
}
