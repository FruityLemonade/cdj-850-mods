/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * exfat_core.h -- a small exFAT reader with in-place writes, for the CDJ-850
 * `exfat` mod (docs/cdj850-modding.md section 4b.14).
 *
 * Freestanding C: no libc, no allocation, no globals. All state lives in the
 * structs the caller owns; sector I/O goes through two callbacks. The same
 * file builds into the SH-2A payload and into the host test
 * (mods/exfat/test/), which runs it against images written by
 * scripts/media/exfat_image.py.
 *
 * What it does: finds the volume (MBR partition of type 0x07, a GPT basic
 * data partition, or a volume at LBA 0), walks directories (File, Stream
 * Extension and File Name entry sets, set checksums verified), looks up
 * paths (exact match, else ASCII/Latin-1 case folding), reads files through
 * the FAT or as NoFatChain runs, and writes inside a file's valid data
 * length. It never allocates clusters, creates or renames entries or changes
 * any metadata, so a write cannot change the volume's structure.
 */
#ifndef EXFAT_CORE_H
#define EXFAT_CORE_H

typedef unsigned char exf_u8;
typedef unsigned short exf_u16;
typedef unsigned int exf_u32;

#define EXF_SECTOR      512u
#define EXF_NAME_MAX    255
#define EXF_ATTR_RO     0x01
#define EXF_ATTR_DIR    0x10

/* Errors (all negative). */
#define EXF_EIO        (-1)   /* the sector callback failed */
#define EXF_ENOFS      (-2)   /* no exFAT volume found */
#define EXF_ECORRUPT   (-3)   /* a structure is out of range or a checksum is wrong */
#define EXF_ENOENT     (-4)   /* no such file or directory */
#define EXF_ENOTDIR    (-5)   /* a path component is a file */
#define EXF_EROFS      (-6)   /* the file was opened read-only */
#define EXF_ESPACE     (-7)   /* the write would need new space (past the valid data length) */
#define EXF_EINVAL     (-8)

/* Sector I/O: `count` sectors of 512 bytes at absolute `lba`; 0 = success. */
typedef int (*exf_io_fn)(void *ctx, exf_u32 lba, void *buf, exf_u32 count);

struct exf_vol {
    exf_io_fn read, write;
    void *ctx;
    exf_u8 *win;            /* one sector, 16-byte aligned, owned by the caller */
    exf_u32 win_lba;
    exf_u8 win_valid;
    exf_u8 spc_shift;       /* sectors per cluster = 1 << spc_shift */
    exf_u32 vol_lba;        /* the boot sector */
    exf_u32 vol_sectors;    /* low 32 bits of VolumeLength */
    exf_u32 fat_lba, heap_lba, clusters, root;
    exf_u32 serial;
    exf_u8 percent_in_use;
};

/* A run of clusters: a directory or a file's data. size 0xFFFFFFFF = until the chain ends. */
struct exf_run {
    exf_u32 first;
    exf_u32 size;
    exf_u8 nofat;
};

/* One directory entry set, decoded. */
struct exf_ent {
    exf_u16 attr;
    exf_u8 namelen;
    struct exf_run data;    /* the file's or directory's clusters, size capped at 4 GB - 1 */
    exf_u32 valid;          /* ValidDataLength, capped likewise */
    exf_u32 size_hi;        /* high word of DataLength (non-zero: a file of 4 GB or more) */
    struct exf_run dir;     /* the directory holding the set */
    exf_u32 index;          /* entry index of the File entry in `dir` */
    exf_u32 mtime;          /* LastModifiedTimestamp (DOS date << 16 | time) */
    exf_u16 name[EXF_NAME_MAX + 1];
};

struct exf_dir {
    struct exf_run run;
    exf_u32 index;          /* next entry to read */
    exf_u32 cl_idx, cl;     /* cluster cache: cluster number of cluster index cl_idx */
};

struct exf_file {
    struct exf_vol *vol;
    struct exf_run data;
    exf_u32 valid;
    exf_u32 pos;
    exf_u32 cl_idx, cl;
    exf_u8 *buf;            /* buf_sectors sectors, 16-byte aligned, owned by the caller */
    exf_u32 buf_sectors;
    exf_u32 buf_lba;        /* first sector held */
    exf_u32 buf_n;          /* sectors held (0 = empty) */
    exf_u8 buf_dirty;
    exf_u8 writable;
};

int exf_mount(struct exf_vol *v);
int exf_root(struct exf_vol *v, struct exf_dir *d);
int exf_dir_open(const struct exf_ent *e, struct exf_dir *d);
/* 1 = an entry set was decoded into *e, 0 = end of the directory, < 0 error. */
int exf_dir_next(struct exf_vol *v, struct exf_dir *d, struct exf_ent *e);
/* `path` is 16-bit, NUL-terminated, relative to the root, '/' or '\\' separated.
 * An empty path (or only separators) yields the root directory. `d` is scratch. */
int exf_lookup(struct exf_vol *v, const exf_u16 *path, struct exf_ent *e, struct exf_dir *d);
/* Re-reads the entry set at `dir`/`index` (the location exf_dir_next reported). */
int exf_entry_at(struct exf_vol *v, const struct exf_run *dir, exf_u32 index, struct exf_ent *e);

/* The volume label (up to 11 characters, NUL-terminated; empty when there is none). */
int exf_label(struct exf_vol *v, exf_u16 out[12]);
/* Bytes in use, as the boot sector's PercentInUse says (0..100), or -1 when it is not given. */
int exf_percent_in_use(struct exf_vol *v);

int exf_open(struct exf_vol *v, const struct exf_ent *e, struct exf_file *f,
             exf_u8 *buf, exf_u32 buf_sectors, int writable);
int exf_read(struct exf_file *f, void *dst, exf_u32 n);           /* bytes read, or < 0 */
int exf_write(struct exf_file *f, const void *src, exf_u32 n);    /* bytes written, or < 0 */
int exf_seek(struct exf_file *f, exf_u32 pos);                    /* 0, or < 0 past the end */
int exf_flush(struct exf_file *f);

#endif
