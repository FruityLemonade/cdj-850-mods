/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "decoder.h"
#include "flac_stock.h"
#include <string.h>

/* Stock USB file calls, reached through the per-model address map. */
#define stock_read ((int (*)(void *, int, int, void *))FLAC_STOCK_READ)
#define stock_seek ((int (*)(void *, int, int))FLAC_STOCK_SEEK)
#define stock_tell ((int (*)(void *))FLAC_STOCK_TELL)
#define stock_size ((int (*)(void *, uint32_t *))FLAC_STOCK_SIZE)
#define stock_close ((int (*)(void *))FLAC_STOCK_CLOSE)
extern int flac_stock_classify(unsigned drive, const void *entry, int mode, int flags);
/* flac_stack.s: calls fn(op, arg, value) on the decoder's private stack. */
extern int flac_on_stack(int (*fn)(int, void *, uint32_t), int op, void *arg, uint32_t value);

enum { WAV_HEADER_SIZE = 56, FILE_SLOTS = 8 };
typedef struct {
    void *handle;
    uint32_t compressed_size;
    uint32_t size;
    int raw_offset;
    uint32_t rate; /* from STREAMINFO */
} VirtualFile;

static VirtualFile files[FILE_SLOTS];
static VirtualFile *active;
static uint32_t pcm[FLAC_SECTOR_FRAMES]; /* one sector, WAV byte order */
static uint32_t cached_sector = UINT32_MAX;
static uint32_t next_frame;

/* Emulator diagnostics. Kept in the payload and read through the monitor. */
volatile struct {
    uint32_t opened, virtual_bytes, seeks, failures, read_aheads;
} flac_diagnostics;

static VirtualFile *find(void *handle)
{
    for (unsigned i = 0; i < FILE_SLOTS; ++i)
        if (handle && files[i].handle == handle)
            return &files[i];
    return NULL;
}

/* Read-ahead for tracks above 48 kHz (FLAC, and the hires mod's WAV and AIFF).
 * MAIN reads audio in 8 KB pieces and dr_flac in 4 KB ones at any offset, on
 * the task that also decodes. The FAT layer holds one cluster per file: it
 * loads the clusters a read touches only in part whole, and gathers whole ones
 * into one command. So on a stick with small clusters a piece costs one or two
 * USB commands. Once a track is read in sequence, the file is fetched in 32 KB
 * blocks on 32 KB boundaries into the end of the FLAC arena: one or two
 * commands each at any cluster size, and no cluster is loaded twice. Anything
 * out of sequence (a seek) takes the direct way. One buffer; every caller runs
 * on the audio task. */
enum { AHEAD_STEP = 32 * 1024, AHEAD_MAX = 8 * 1024 /* longest request */, AHEAD_ALIGN = 2048, AHEAD_RUN = 2 };
typedef int (*Fetch)(void *context, uint32_t offset, void *dst, uint32_t size); /* bytes, < 0: error */
static struct {
    void *key;            /* the file handle the state belongs to */
    uint32_t start, size; /* what is buffered, the file from start on.. */
    const uint8_t *data;  /* ..and where */
    uint32_t last, next;  /* the last request: its start and end */
    unsigned run;         /* requests in sequence so far */
    int off;              /* a fetch came back short: no more until the track moves back */
} ahead;

static void ahead_forget(void)
{
    ahead.key = NULL;
}

/* Serves [offset, offset + size) from the buffer, filling it if the track is
 * read in sequence. 0: nothing done, the caller reads directly. */
static int ahead_read(void *key, uint32_t offset, void *dst, uint32_t size, Fetch fetch, void *context)
{
    uint8_t *buffer = flac_read_ahead_buffer();
    if (ahead.key != key) {
        ahead.key = key;
        ahead.size = ahead.last = ahead.next = 0;
        ahead.run = 0;
        ahead.off = 0;
    }
    if (offset < ahead.last)
        ahead.off = 0;
    /* MAIN's window may step back by up to 2 KB for a block across its end. */
    ahead.run = offset > ahead.last && offset <= ahead.next ? ahead.run + 1 : 0;
    ahead.last = offset;
    ahead.next = offset + size;
    if (offset < ahead.start || offset - ahead.start > ahead.size ||
        size > ahead.size - (offset - ahead.start)) {
        if (ahead.off || ahead.run < AHEAD_RUN || size > AHEAD_MAX)
            return 0;
        /* Fetched data goes AHEAD_MAX into the buffer. When the request starts
         * in what is buffered, that part moves in front of it and the fetch goes
         * on where the last one ended. */
        uint8_t *block = buffer + AHEAD_MAX;
        uint32_t carry = 0, from = offset & ~(uint32_t)(AHEAD_ALIGN - 1);
        if (offset >= ahead.start && offset - ahead.start < ahead.size) {
            carry = ahead.size - (offset - ahead.start);
            from = offset + carry;
            memmove(block - carry, ahead.data + (offset - ahead.start), carry);
        }
        uint32_t end = (from + AHEAD_STEP) & ~(uint32_t)(AHEAD_STEP - 1);
        if (end < offset + size)
            end += AHEAD_STEP; /* at most 32 KB + 10 KB */
        ahead.size = 0;
        int count = fetch(context, from, block, end - from);
        ahead.off = count != (int)(end - from);
        if (count < 0 || (uint32_t)count > end - from)
            return 0;
        ahead.start = from - carry;
        ahead.data = block - carry;
        ahead.size = carry + (uint32_t)count;
        ++flac_diagnostics.read_aheads;
        if (ahead.size < offset - ahead.start + size)
            return 0; /* the end of the file: the direct read reports it */
    }
    memcpy(dst, ahead.data + (offset - ahead.start), size);
    return 1;
}

static int compressed_fetch(void *context, uint32_t offset, void *dst, uint32_t size)
{
    VirtualFile *file = context;
    if (file->raw_offset != (int)offset && stock_seek(file->handle, (int)offset, 0) != 0) {
        file->raw_offset = -1;
        return -1;
    }
    int count = stock_read(dst, 1, (int)size, file->handle);
    file->raw_offset = count < 0 || (uint32_t)count > size ? -1 : (int)offset + count;
    return count;
}

static size_t compressed_read(void *context, uint32_t offset, void *dst, size_t size)
{
    VirtualFile *file = context;
    if (file->rate > 48000 && ahead_read(file->handle, offset, dst, size, compressed_fetch, file))
        return size;
    int count = compressed_fetch(file, offset, dst, size);
    return count < 0 || (size_t)count > size ? 0 : (size_t)count;
}

/* The decoder runs on its own stack: dr_flac's open alone takes a 4.4 KB
 * frame, more than the MAIN task stacks can spare. One caller at a time. */
enum { DECODER_OPEN, DECODER_SEEK, DECODER_READ, DECODER_CLOSE };
static volatile int stack_busy;

static int decoder(int op, void *arg, uint32_t value)
{
    switch (op) {
    case DECODER_OPEN: {
        VirtualFile *file = arg;
        FlacSource source = {file, compressed_read, file->compressed_size, FLAC_HIGH_RATES};
        return (int)flac_open(source);
    }
    case DECODER_SEEK: return flac_seek(value);
    case DECODER_READ: return flac_read_sector(arg);
    default: flac_close(); return 0;
    }
}

static int on_stack(int op, void *arg, uint32_t value)
{
    if (stack_busy) {
        ++flac_diagnostics.failures;
        return op == DECODER_OPEN ? 0 : -1;
    }
    stack_busy = 1;
    int result = flac_on_stack(decoder, op, arg, value);
    stack_busy = 0;
    return result;
}

#define decoder_open(file) ((uint32_t)on_stack(DECODER_OPEN, (file), 0))
#define decoder_seek(frame) on_stack(DECODER_SEEK, NULL, (frame))
#define decoder_read(pcm) on_stack(DECODER_READ, (pcm), 0)
#define decoder_close() ((void)on_stack(DECODER_CLOSE, NULL, 0))

static uint32_t start(VirtualFile *file)
{
    ahead_forget(); /* the arena is about to be written */
    uint32_t frames = decoder_open(file);
    active = frames ? file : NULL;
    next_frame = 0;
    cached_sector = UINT32_MAX;
    return frames;
}

/* Probe only the stock USB audio descriptor. */
int flac_audio_source_size(void *handle, uint32_t *size)
{
    ahead_forget(); /* a file was opened: its handle may be a reused one */
    VirtualFile *file = find(handle);
    if (file) {
        *size = file->size;
        return 0;
    }
    int result = stock_size(handle, size);
    if (result != 0 || *size < 42)
        return result;
    uint8_t magic[4];
    int position = stock_tell(handle);
    if (position < 0 || stock_seek(handle, 0, 0) != 0)
        return result;
    int count = stock_read(magic, 1, 4, handle);
    if (stock_seek(handle, position, 0) != 0)
        return -1;
    if (count != 4 || memcmp(magic, "fLaC", 4) != 0)
        return result;
    for (unsigned i = 0; i < FILE_SLOTS; ++i) {
        if (!files[i].handle) {
            file = &files[i];
            break;
        }
    }
    if (!file)
        return -1;
    *file = (VirtualFile){handle, *size, 0, position, 0};
    uint32_t frames = start(file);
    if (!frames || frames > (INT32_MAX - WAV_HEADER_SIZE) / 4) {
        file->handle = NULL;
        active = NULL;
        decoder_close();
        ++flac_diagnostics.failures;
        return -1;
    }
    file->rate = flac_sample_rate();
    file->size = WAV_HEADER_SIZE + frames * 4;
    *size = file->size;
    ++flac_diagnostics.opened;
    return result;
}

int flac_file_classify(unsigned drive, const void *entry, int mode, int flags)
{
    int type = flac_stock_classify(drive, entry, mode, flags);
    if (type != -1 || ((*(const uint8_t *const *)entry)[0x0b] & 0x1e))
        return type;
    const uint16_t *name = (const uint16_t *)((const uint8_t *)entry + 0x12);
    size_t len = 0;
    while (len < 256 && name[len])
        ++len;
    if (len >= 5 && len < 256 && name[len - 5] == '.' &&
        (name[len - 4] | 0x20) == 'f' && (name[len - 3] | 0x20) == 'l' &&
        (name[len - 2] | 0x20) == 'a' && (name[len - 1] | 0x20) == 'c')
        return 11;
    return type;
}

static void write_le32(uint8_t *p, uint32_t value)
{
    for (unsigned i = 0; i < 4; ++i)
        p[i] = (uint8_t)(value >> (i * 8));
}

/* The stock WAV path resamples 48 kHz to 44.1 kHz for the DSP; 88.2 and 96 kHz
 * are first halved by the hires mod, which FLAC_HIGH_RATES asks for. */
static void wav_header(uint8_t *header, uint32_t size, uint32_t rate)
{
    static const uint8_t template[WAV_HEADER_SIZE] = {
        'R','I','F','F',0,0,0,0,'W','A','V','E',
        'f','m','t',' ',16,0,0,0,1,0,2,0,0,0,0,0,0,0,0,0,4,0,16,0,
        'J','U','N','K',4,0,0,0,0,0,0,0,
        'd','a','t','a',0,0,0,0
    };
    memcpy(header, template, WAV_HEADER_SIZE);
    write_le32(header + 4, size - 8);
    write_le32(header + 24, rate);
    write_le32(header + 28, rate * 4);
    write_le32(header + 52, size - WAV_HEADER_SIZE);
}

static void *current_audio_file(void)
{
    /* The stock open dispatcher records 0 for USB and 1 for optical media. */
    if (*(const volatile int *)FLAC_AUDIO_SOURCE != 0)
        return NULL;
    return *(void *volatile *)FLAC_AUDIO_HANDLE;
}

static int virtual_read(VirtualFile *file, void *dst, uint32_t count, uint32_t position)
{
    if (position >= file->size)
        return 0;
    uint32_t start_position = position;
    uint32_t available = file->size - position;
    uint32_t total = count < available ? count : available;
    uint8_t *out = dst;
    while (total) {
        uint32_t take = total;
        if (position < WAV_HEADER_SIZE) {
            uint8_t header[WAV_HEADER_SIZE];
            wav_header(header, file->size, file->rate);
            if (take > WAV_HEADER_SIZE - position)
                take = WAV_HEADER_SIZE - position;
            memcpy(out, header + position, take);
        } else {
            if (active != file && !start(file))
                break;
            uint32_t sector = (position - WAV_HEADER_SIZE) / FLAC_SECTOR_BYTES;
            uint32_t within = (position - WAV_HEADER_SIZE) % FLAC_SECTOR_BYTES;
            if (cached_sector != sector) {
                uint32_t frame = sector * FLAC_SECTOR_FRAMES;
                if (next_frame != frame) {
                    ++flac_diagnostics.seeks;
                    if (decoder_seek(frame))
                        break;
                }
                int decoded = decoder_read(pcm);
                if (decoded <= 0)
                    break;
                cached_sector = sector;
                next_frame = frame + (uint32_t)decoded;
            }
            if (take > FLAC_SECTOR_BYTES - within)
                take = FLAC_SECTOR_BYTES - within;
            memcpy(out, (const uint8_t *)pcm + within, take);
        }
        out += take;
        position += take;
        total -= take;
    }
    if (total) {
        ++flac_diagnostics.failures;
        active = NULL;
        decoder_close();
    }
    uint32_t bytes = position - start_position;
    flac_diagnostics.virtual_bytes += bytes;
    return total && !bytes ? -1 : (int)bytes;
}

int flac_wav_header_read(int track, uint32_t offset, uint32_t count,
                    uint32_t *read_count, uint8_t **result)
{
    VirtualFile *file = find(current_audio_file());
    if (!file) {
        typedef int (*StockRead)(int, uint32_t, uint32_t, uint32_t *, uint8_t **);
        return ((StockRead)FLAC_STOCK_HEADER)(track, offset, count, read_count, result);
    }
    static uint8_t header_buffer[0x40];
    if (count > sizeof(header_buffer) || offset >= WAV_HEADER_SIZE) {
        *read_count = 0;
        return -1;
    }
    memset(header_buffer, 0, sizeof(header_buffer));
    int bytes = virtual_read(file, header_buffer, count, offset);
    if (bytes < 0) {
        *read_count = 0;
        return -1;
    }
    *read_count = (uint32_t)bytes;
    *result = header_buffer;
    return 0;
}

typedef struct {
    int track;
} StockPcm;

static int stock_pcm(int track, uint32_t offset, uint32_t count, uint32_t *read_count, void *destination)
{
    typedef int (*StockRead)(int, uint32_t, uint32_t, uint32_t *, void *);
    return ((StockRead)FLAC_STOCK_PCM)(track, offset, count, read_count, destination);
}

static int stock_pcm_fetch(void *context, uint32_t offset, void *dst, uint32_t size)
{
    uint32_t count = 0;
    if (stock_pcm(((StockPcm *)context)->track, offset, size, &count, dst) != 0 || count > size)
        return -1;
    return (int)count;
}

int flac_wav_pcm_read(int track, uint32_t offset, uint32_t count,
                 uint32_t *read_count, void *destination)
{
    void *handle = current_audio_file();
    VirtualFile *file = find(handle);
    if (!file) {
        /* The arena is free while no FLAC is open. */
        StockPcm context = {track};
        if (handle && !active && FLAC_WAV_READ_AHEAD &&
            ahead_read(handle, offset, destination, count, stock_pcm_fetch, &context)) {
            *read_count = count;
            return 0;
        }
        return stock_pcm(track, offset, count, read_count, destination);
    }
    int bytes = virtual_read(file, destination, count, offset);
    if (bytes < 0)
        return -1;
    *read_count = (uint32_t)bytes;
    return 0;
}

int flac_file_close(void *handle)
{
    VirtualFile *file = find(handle);
    ahead_forget();
    if (file) {
        if (active == file) {
            decoder_close();
            active = NULL;
        }
        file->handle = NULL;
    }
    return stock_close(handle);
}

int flac_audio_open(int source, int list, int track, uint32_t *size, char *extension)
{
    typedef int (*OpenAudio)(int, int, int, uint32_t *, char *);
    int file = ((OpenAudio)FLAC_STOCK_OPEN)(source, list, track, size, extension);
    if (source == 1 && file >= 0 && memcmp(extension, "FLAC", 4) == 0) {
        extension[0] = 'W';
        extension[1] = 'A';
        extension[2] = 'V';
        extension[3] = '\0';
    }
    return file;
}
