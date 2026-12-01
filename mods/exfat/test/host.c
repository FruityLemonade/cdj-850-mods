/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Host driver for ../payload/exfat_core.c, run by tests/test_cdj850_exfat_core.py.
 *
 *   host IMG ls PATH                 one line per entry: name<TAB>attr<TAB>size<TAB>nofat<TAB>index
 *   host IMG stat PATH               attr size valid nofat first
 *   host IMG cat PATH CHUNK...       the file on stdout, read in chunks of the given sizes
 *                                    (cycled; a trailing 'u' reads into an unaligned buffer)
 *   host IMG pread PATH OFF LEN      LEN bytes from OFF
 *   host IMG write PATH OFF HEX      in-place write (image opened read-write)
 *   host IMG reopen PATH             look up PATH, re-read its set by location, print the name
 *   host IMG script -                operations from stdin, one per line, a result line for each:
 *        create PATH | mkdir PATH | open PATH | seek OFF | write HEX | zeros N | trunc SIZE
 *        | close | free | read N | attr PATH VALUE | rm PATH | mv FROM|TO
 *     open/create leave the file open (writable); write/zeros/read act on it;
 *     rm and mv close it first.
 *
 * Every sector the core asks for is counted on stderr as "reads N writes M". */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "exfat_core.h"

static FILE *img;
static unsigned long reads, writes;

static int rd(void *ctx, exf_u32 lba, void *buf, exf_u32 count)
{
    (void)ctx;
    reads += count;
    if (fseek(img, (long)lba * 512, SEEK_SET))
        return -1;
    return fread(buf, 512, count, img) == count ? 0 : -1;
}

static int wr(void *ctx, exf_u32 lba, void *buf, exf_u32 count)
{
    (void)ctx;
    writes += count;
    if (fseek(img, (long)lba * 512, SEEK_SET))
        return -1;
    return fwrite(buf, 512, count, img) == count ? 0 : -1;
}

static void path16(const char *s, exf_u16 *out)
{
    /* UTF-8 to UTF-16 (BMP only) */
    const unsigned char *p = (const unsigned char *)s;
    while (*p) {
        unsigned c = *p++;
        if (c >= 0xE0) {
            c = (c & 0x0F) << 12 | (p[0] & 0x3F) << 6 | (p[1] & 0x3F);
            p += 2;
        } else if (c >= 0xC0) {
            c = (c & 0x1F) << 6 | (p[0] & 0x3F);
            p += 1;
        }
        *out++ = (exf_u16)c;
    }
    *out = 0;
}

static void put_name(const struct exf_ent *e)
{
    int i;
    for (i = 0; i < e->namelen; i++) {
        unsigned c = e->name[i];
        if (c < 0x80)
            putchar((int)c);
        else if (c < 0x800) {
            putchar((int)(0xC0 | c >> 6));
            putchar((int)(0x80 | (c & 0x3F)));
        } else {
            putchar((int)(0xE0 | c >> 12));
            putchar((int)(0x80 | ((c >> 6) & 0x3F)));
            putchar((int)(0x80 | (c & 0x3F)));
        }
    }
}

static _Alignas(16) exf_u8 win[512];
static _Alignas(16) exf_u8 fbuf[8 * 512];
static _Alignas(16) exf_u8 data[1 << 20];
static struct exf_ent ent;
static struct exf_dir dir;
static exf_u16 p16[1024];

static char line[4 << 20];

static int script(struct exf_vol *v)
{
    static struct exf_file f;
    int open_ = 0, r;
    while (fgets(line, sizeof line, stdin)) {
        char *arg = strchr(line, ' ');
        size_t n = strlen(line);
        if (n && line[n - 1] == '\n')
            line[--n] = 0;
        if (arg)
            *arg++ = 0;
        else
            arg = line + n;
        if (!strcmp(line, "create") || !strcmp(line, "mkdir")) {
            if (open_ && exf_flush(&f))
                return 3;
            open_ = 0;
            path16(arg, p16);
            r = exf_create(v, p16, line[0] == 'm', &ent, &dir);
            if (!r && line[0] == 'c') {
                r = exf_open(v, &ent, &f, fbuf, 8, 1);
                open_ = !r;
            }
            printf("%d\n", r);
        } else if (!strcmp(line, "rm") || !strcmp(line, "mv")) {
            static struct exf_ent src;
            char *to = strchr(arg, '|');
            if (open_ && exf_flush(&f))
                return 3;
            open_ = 0;
            if (to)
                *to++ = 0;
            path16(arg, p16);
            r = exf_lookup(v, p16, &src, &dir);
            if (!r && line[0] == 'r') {
                r = exf_remove(v, &src);
            } else if (!r) {
                path16(to ? to : "", p16);
                r = exf_rename(v, &src, p16, &ent, &dir);
            }
            printf("%d\n", r);
        } else if (!strcmp(line, "attr")) {
            char *val = strrchr(arg, ' ');
            *val++ = 0;
            path16(arg, p16);
            r = exf_lookup(v, p16, &ent, &dir);
            if (!r)
                r = exf_setattr(v, &ent, (exf_u32)strtoul(val, 0, 0));
            printf("%d\n", r);
        } else if (!strcmp(line, "open")) {
            if (open_ && exf_flush(&f))
                return 3;
            path16(arg, p16);
            r = exf_lookup(v, p16, &ent, &dir);
            if (!r)
                r = exf_open(v, &ent, &f, fbuf, 8, 1);
            open_ = !r;
            printf("%d\n", r);
        } else if (!open_) {
            if (!strcmp(line, "free")) {
                exf_u32 c;
                r = exf_free_clusters(v, &c);
                printf("%d %u\n", r, c);
            } else {
                printf("no file\n");
            }
        } else if (!strcmp(line, "seek")) {
            printf("%d\n", exf_seek(&f, (exf_u32)strtoul(arg, 0, 0)));
        } else if (!strcmp(line, "write") || !strcmp(line, "zeros")) {
            exf_u32 len = line[0] == 'w' ? (exf_u32)strlen(arg) / 2 : (exf_u32)strtoul(arg, 0, 0), k;
            if (len > sizeof data - 3)
                return 4;
            for (k = 0; k < len; k++) {
                unsigned b = 0;
                if (line[0] == 'w')
                    sscanf(arg + 2 * k, "%2x", &b);
                data[3 + k] = (exf_u8)b;
            }
            printf("%d\n", exf_write(&f, data + 3, len));
        } else if (!strcmp(line, "read")) {
            exf_u32 len = (exf_u32)strtoul(arg, 0, 0), k;
            r = exf_read(&f, data, len);
            printf("%d ", r);
            for (k = 0; r > 0 && k < (exf_u32)r; k++)
                printf("%02x", data[k]);
            printf("\n");
        } else if (!strcmp(line, "trunc")) {
            printf("%d\n", exf_truncate(&f, (exf_u32)strtoul(arg, 0, 0)));
        } else if (!strcmp(line, "close")) {
            printf("%d\n", exf_flush(&f));
            open_ = 0;
        } else if (!strcmp(line, "free")) {
            exf_u32 c;
            r = exf_free_clusters(v, &c);
            printf("%d %u\n", r, c);
        } else {
            printf("bad\n");
        }
        fflush(stdout);
    }
    if (open_ && exf_flush(&f))
        return 3;
    fprintf(stderr, "reads %lu writes %lu busy %u\n", reads, writes, v->busy);
    fclose(img);
    return 0;
}

int main(int argc, char **argv)
{
    struct exf_vol v;
    struct exf_file f;
    int r;

    if (argc < 4)
        return 2;
    img = fopen(argv[1], strcmp(argv[2], "write") && strcmp(argv[2], "script") ? "rb" : "r+b");
    if (!img)
        return 2;
    memset(&v, 0, sizeof v);
    v.read = rd;
    v.write = wr;
    v.win = win;
    r = exf_mount(&v);
    if (r) {
        printf("mount %d\n", r);
        return 1;
    }
    if (!strcmp(argv[2], "script"))
        return script(&v);
    path16(argv[3], p16);
    r = exf_lookup(&v, p16, &ent, &dir);
    if (r) {
        printf("lookup %d\n", r);
        return 1;
    }
    if (!strcmp(argv[2], "ls")) {
        r = exf_dir_open(&ent, &dir);
        if (r) {
            printf("opendir %d\n", r);
            return 1;
        }
        while ((r = exf_dir_next(&v, &dir, &ent)) > 0) {
            put_name(&ent);
            printf("\t%u\t%u\t%u\t%u\n", ent.attr, ent.data.size, ent.data.nofat, ent.index);
        }
        if (r < 0) {
            printf("next %d\n", r);
            return 1;
        }
    } else if (!strcmp(argv[2], "stat")) {
        printf("%u %u %u %u %u\n", ent.attr, ent.data.size, ent.valid, ent.data.nofat, ent.data.first);
    } else if (!strcmp(argv[2], "reopen")) {
        struct exf_run d = ent.dir;
        exf_u32 index = ent.index;
        memset(&ent, 0, sizeof ent);
        r = exf_entry_at(&v, &d, index, &ent);
        if (r) {
            printf("entry_at %d\n", r);
            return 1;
        }
        put_name(&ent);
        putchar('\n');
    } else if (!strcmp(argv[2], "cat") || !strcmp(argv[2], "pread")) {
        int i = 4;
        exf_u32 left = 0xFFFFFFFFu;
        r = exf_open(&v, &ent, &f, fbuf, 8, 0);
        if (r) {
            printf("open %d\n", r);
            return 1;
        }
        if (!strcmp(argv[2], "pread")) {
            if (exf_seek(&f, (exf_u32)strtoul(argv[4], 0, 0)))
                return 1;
            left = (exf_u32)strtoul(argv[5], 0, 0);
        }
        for (;;) {
            const char *spec = argc > 4 && strcmp(argv[2], "pread") ? argv[i] : "65536";
            exf_u32 n = (exf_u32)strtoul(spec, 0, 0);
            exf_u8 *to = data + (spec[strlen(spec) - 1] == 'u' ? 3 : 0);
            if (n > left)
                n = left;
            if (!n)
                break;
            r = exf_read(&f, to, n);
            if (r < 0) {
                fprintf(stderr, "read %d\n", r);
                return 1;
            }
            if (!r)
                break;
            fwrite(to, 1, (size_t)r, stdout);
            left -= (exf_u32)r;
            if (argc > 4 && ++i == argc)
                i = 4;
        }
    } else if (!strcmp(argv[2], "write")) {
        const char *hex = argv[5];
        exf_u32 n = (exf_u32)strlen(hex) / 2, k;
        for (k = 0; k < n; k++) {
            unsigned b;
            sscanf(hex + 2 * k, "%2x", &b);
            data[3 + k] = (exf_u8)b;      /* deliberately unaligned source */
        }
        r = exf_open(&v, &ent, &f, fbuf, 8, 1);
        if (!r)
            r = exf_seek(&f, (exf_u32)strtoul(argv[4], 0, 0));
        if (!r)
            r = exf_write(&f, data + 3, n);
        if (r >= 0)
            r = exf_flush(&f) ? EXF_EIO : r;
        printf("write %d\n", r);
    }
    fprintf(stderr, "reads %lu writes %lu\n", reads, writes);
    fclose(img);
    return 0;
}
