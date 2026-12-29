# CDJ-850 WAV decode in one pass

The USB WAV decoder reads each block of file PCM once and writes it to the decode buffer once, as the big-endian 16-bit stereo the rest of the chain reads, with one 32-bit store per frame. Stock firmware copies the block into the uncached buffer and then byte-swaps that buffer in place. The decoded audio does not change.

> **Experimental.** Playback works with it on a real CDJ-850. The saving there has not been measured. Keep the original update for recovery.

## The stock decoder

`wav_decode_block` (`0x0C058FF2`, called only by the `bsr` at `0x0C058CEA` in `usb_decoder_read`) gets the destination `0x2DFE0000` (the uncached alias of `usb_pcm_decode_buf`) and a pointer to the frame count. It reads the block through the USB reader (`0x0C0592A6`), which returns a pointer into its cached window, and then:

1. copies the block into the destination as 16-bit stereo, still little-endian: `memcpy` for 16-bit stereo, a halfword loop that writes each sample twice for 16-bit mono, byte loops that keep bytes 1-2 of each 24-bit sample;
2. byte-swaps the destination in place, one uncached halfword load and store at a time, over twice the block (see [`wav_swap_half`](../wav_swap_half/README.md)).

Every output halfword is so written, loaded and written again through the uncached alias.

## The patch

One EntryRedirect, one payload routine:

| Patch | Site | Change |
|---|---|---|
| `wav_one_pass` | `0x0C058FF2..0x0C058FFB`, the entry of `wav_decode_block` | `movmu.l r9,@-r15; add #-8,r15; mov.l @(0x0C059210),r7; mov.l @r7,r1; mov r5,r12` → `mov.l @(1,pc),r0; jmp @r0; nop; .long __gate_wav_one_pass_decode_block` |

The moved entry `wav_one_pass_stock` (`payload/stock.S`) runs the five instructions and jumps to `0x0C058FFC`: it is the stock function. The stock `mov.l @(0x0C059210),r7` is pc-relative, so the moved copy loads the same word (`0x0C9CECA0`) from a literal of its own; `sigpatch.EntryRedirect` got a `pcrel` field for this, and the redirect is refused unless the stock literal still holds that word. The literal pool at `0x0C059210` is not written (AIFF and the WAV seek read it too). No branch in MAIN lands inside the 10 bytes and no word holds an address in them. The site is in the USB decode task, outside the boot-critical closure.

`wav_one_pass_decode_block` (`payload/wav_one_pass.c`) has the stock ABI. For 16- and 24-bit, mono and stereo, it does the stock steps up to the read (the same global reads and writes in the same order, the same calls of `0x0C059306`, `0x0C0592A6` and `0x0C059316`), then one pass from the cached source to the destination (`payload/wav1_loops.s`, one loop per source alignment), then the stock count (`frames * 2`) and end-of-file handling (`-107`, the file position one past the end). Every other format, and a destination that is not 4-aligned, go to the moved entry: stock, including the `-105` path. In the service modes the gate also sends the call to stock.

Per output frame, one 32-bit store of `hi(L) lo(L) hi(R) lo(R)`:

| Format | Source alignment | Loads | Instructions per frame (loop) |
|---|---|---|---|
| 16-bit stereo | 4-aligned | one word, `swap.b`/`swap.w` ×2 | 6.75 |
| 16-bit stereo | 2 mod 4 | two halfwords, `swap.b` ×2, `swap.w`, `xtrct` | 7.75 |
| 16-bit stereo | odd | four bytes | 12.5 |
| 16-bit mono | even | one halfword, `swap.b`, `swap.w`, `xtrct` | 5.75 |
| 16-bit mono | odd | two bytes | 8.5 |
| 24-bit stereo | any | four bytes (bytes 2, 1 of each sample) | 12.5 |
| 24-bit mono | any | two bytes | 8.5 |

The source pointer has the alignment of the file position (the reader's window starts at a 2 KB file offset, its buffer is 4-aligned). 16-bit data at 2 mod 4 is common (a `fmt ` chunk of 18 bytes); an odd 16-bit position should not happen, and stock would fault on it in mono (`mov.w`).

The destination is written only through the pointer the caller passes (`0x2DFE0000`, uncached; the operand cache is write-back), never through `0x0DFE0000`. Bytes past `frames * 4` are not written. Nothing reads them: `usb_decode_fill` hands `pcm_rate_copy` (or `hires_pcm_rate_copy`, which decimates in place) the samples `[skip * 2, count)` of the buffer, `count` being what the decoder returned, and its status helpers do not read the buffer; its zero fill on an empty block writes `frames * 4` bytes and sets the count to match.

`hires` keeps working unchanged: the buffer holds the same bytes when the decoder returns, and the in-place decimation reads only those (640 frames, 2,560 B per block at 88.2 kHz; 320 frames at 96 kHz). `wav_swap_half` does not overlap: with both mods only the formats the payload leaves to stock reach its site. Neither depends on the other.

## Cost

`tests/sh2a.py`, the whole function from its entry to its return (the patched one from the jump at `0x0C058FF2`, through the gate), the USB read stubbed (5 instructions), source 4-aligned. Instructions / uncached loads + stores per block:

| Block | Stock | `wav_swap_half` | One pass |
|---|---|---|---|
| 16-bit stereo, 320 frames | 13,709 / 1,280 + 1,600 | 7,309 / 640 + 960 | 2,219 / 0 + 320 |
| 16-bit mono, 320 frames | 15,468 / 1,280 + 1,920 | 9,068 / 640 + 1,280 | 1,898 / 0 + 320 |
| 24-bit stereo, 320 frames | 18,024 / 1,280 + 2,560 | 11,624 / 640 + 1,920 | 3,974 / 0 + 320 |
| 24-bit mono, 320 frames | 16,744 / 1,280 + 2,560 | 10,344 / 640 + 1,920 | 2,694 / 0 + 320 |
| 16-bit stereo, 160 frames (48 kHz) | 6,929 / 640 + 800 | 3,729 / 320 + 480 | 1,179 / 0 + 160 |
| 24-bit stereo, 640 frames (88.2 kHz) | 35,944 / 2,560 + 5,120 | 23,144 / 1,280 + 3,840 | 7,814 / 0 + 640 |

These are instruction counts, not cycles: cache and bus waits are not modelled. The uncached accesses are the larger part of the stock cost on the deck.

## Checks

`tests/test_cdj850_wav_one_pass.py`:

- static: the 10 stock bytes, the pc-relative load and its literal, the one caller, no branch or pointer into the replaced bytes, the patch writes only those bytes (plus the loader and the payload), idempotence, outside the boot-critical closure, the payload's symbols, gate, moved entry and stack, and the mod applied together with `wav_swap_half`, `flac` and `hires` (no byte written twice);
- the real code on the SH-2A interpreter, stock image against patched image, entered at `0x0C058FF2` with only the USB read stubbed: 16/24-bit, mono/stereo, 640, 320, 319, 160, 100, 7 and 1 frames, source alignments 0-3 (stock 16-bit mono at an odd source is skipped: it is an address error), the last block of a file (not a frame multiple), one byte left, position at and past the end, a failed read, other formats (8, 12, 32-bit; 0, 3, 6 channels), the service-mode gate. Result, count, file position and decoded bytes equal stock's (and `wav_swap_half`'s); nothing past the block written; one uncached store per frame, no uncached load; every access naturally aligned;
- live in QEMU (see below).

## Results

Emulator (10 December 2026, QEMU `cdj850` machine, one track per run, the first 6 decoded blocks, `0x0DFE0000..0x0DFE4000` pre-filled with a sentinel at every entry of `wav_decode_block`, the buffer dumped at the return into `usb_decoder_read` (`0x0C058CEE`), the feeder block at `pcm_ring_write`), stock deck against one-pass deck:

| Track | Block | Decoded PCM | Past the block | Ring feeder block |
|---|---|---|---|---|
| 16-bit stereo WAV, 44.1 kHz | 320 frames, 1,280 B | the file's samples, identical to stock | sentinel (stock: swapped stale bytes) | identical |
| 16-bit mono WAV | same | same, duplicated to stereo | same | identical |
| 24-bit stereo WAV | same | bytes 1-2 of each sample | same | identical |
| 24-bit mono WAV | same | same, duplicated | same | identical |
| 16-bit stereo WAV, 48 kHz | 160 frames, 640 B | the file's samples | same | identical (resampled) |
| FLAC (virtual WAV, flac mod on both decks) | 320 frames | the file's samples | same | identical |
| 24-bit stereo WAV, 96 kHz (hires mods on both decks, folder) | 320 frames | the file's samples | same | identical (decimated) |
| 24-bit stereo WAV, 88.2 kHz (same) | 640 frames, 2,560 B | the file's samples | same | identical (decimated) |

Every block returned 0 and a count of `frames * 2`. The payload's counters show it converted the blocks and handed none to stock.

Not run: any timing on hardware; other sample rates than 44.1, 48, 88.2 and 96 kHz; blocks at a track's end in QEMU (the interpreter covers them).
