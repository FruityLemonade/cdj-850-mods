# CDJ-850 WAV swap halved (stock fix)

The USB WAV decoder byte-swaps only the PCM it decoded. Stock firmware swaps twice that, and the second half is stale buffer data nobody reads. The decoded audio does not change; the deck just stops doing 1,280 pointless uncached loads and stores per 320-frame block.

> **Experimental.** Playback works with it on a real CDJ-850. The saving there has not been measured. Keep the original update for recovery.

## The stock waste

`wav_decode_block` (`0x0C058FF2`) turns one block of file PCM (16- or 24-bit, mono or stereo) into 16-bit stereo in the uncached buffer `0x2DFE0000` (cached alias `0x0DFE0000`, `usb_pcm_decode_buf`), then byte-swaps every halfword in place, from little-endian WAV to the big-endian order the ring uses. The swap limit is computed at `0x0C0590DC..0x0C0590F0`:

    r7 = ((r1 * 16) / r11) * 2 / r13        r1 source bytes, r11 bits, r13 channels

That is the number of output **bytes**. The loop (`0x0C0590F6..0x0C05910A`: `movu.w`, swap, `mov.w r0,@r5+`, one halfword per pass) uses it as a **halfword** count. A 320-frame block (1,280 B of output) is therefore swapped over 2,560 B. `pcm_rate_copy` consumes only the first 1,280 B, so the second half is never read. The figures are the same in 16/24-bit, mono/stereo and for the FLAC mod's virtual WAV.

## The patch

One DataPatch, one halfword, no payload and no loader:

| Patch | Site | Change |
|---|---|---|
| `wav_swap_half` | `0x0C0590EE` (between the two `divu`) | `shll r7` (`0x4700`) → `nop` (`0x0009`) |

The limit becomes `((r1 * 16) / r11) / r13`, exactly the halfwords the block produced (`frames * 2`; the division is exact for every frame count). The image changes by two bytes (`47 00` → `00 09`). The site is in the USB decode task, outside the boot-critical closure.

## Checks

`tests/test_cdj850_wav_swap_half.py`:

- static: the stock bytes at the site, the two changed bytes, idempotence, outside the boot-critical closure;
- the real limit and swap code on the SH-2A interpreter, stock against patched, for 16/24-bit, mono/stereo and 320, 319, 100, 7 and 1 frames: the stock loop runs `4·frames` halfwords, the patched one exactly `2·frames` (the halfwords decoded), with the same swapped output and the rest of the buffer left alone;
- live in QEMU (see below).

## Results

Emulator (10 December 2026, cdj-850-emulator `main` 05f5059, one track per run, the first 6 decoded blocks of each, `0x0DFE0000..0x0DFE4000` pre-filled with a sentinel before every block, gdbstub breakpoints at the decode entry, the swap loop, its exit and `pcm_ring_write`):

| Track | Block | Stock limit / bytes swapped | Patched limit / bytes swapped | Decoded PCM | Ring feeder block |
|---|---|---|---|---|---|
| 16-bit stereo WAV, 44.1 kHz | 320 frames, 1,280 B | 1,280 / 2,560 | 640 / 1,280 | the file's own samples | identical |
| 16-bit mono WAV | same | same | same | same, duplicated to stereo | identical |
| 24-bit stereo WAV | same | same | same | bytes 1-2 of each sample | identical |
| 24-bit mono WAV | same | same | same | same, duplicated to stereo | identical |
| FLAC (virtual WAV, flac mod) | same | same | same | the file's own samples | identical |
| 16-bit stereo WAV, 48 kHz | 160 frames, 640 B | 640 / 1,280 | 320 / 640 | the file's own samples | identical (147 frames, resampled) |

- The swapped PCM in `0x0DFE0000` is the file's samples, block after block from the first block, in stock and in patched.
- Patched: bytes `1280..` of the buffer are exactly the sentinel, so the swap writes exactly the 1,280 B (640 B at 48 kHz) of the block. Stock overwrote 2,560 B (the second half byte-swapped sentinel).
- The feeder block `pcm_rate_copy` hands to `pcm_ring_write` (the data that goes into the ring) is byte-identical to stock for every block, at 44.1 kHz also equal to the swapped buffer.
- Per block the patch removes 1,280 uncached halfword loads and 1,280 uncached halfword stores (640 each at 48 kHz).

Not run: other sample rates (the resample branch was checked at 48 kHz only), blocks at a track's end (the interpreter test covers short blocks of 1 to 319 frames), and any timing on hardware.

## Next step

[`wav_one_pass`](../wav_one_pass/README.md) does this: it reads the cached window once and writes the big-endian block once, so the swap is not run at all. It supersedes this mod; `hires` works with it unchanged, because the decode buffer holds the same bytes when the decoder returns.
