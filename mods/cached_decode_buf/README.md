# CDJ-850 cached decode buffer (stock fix)

The USB decoders write their PCM into `usb_pcm_decode_buf` through its cached address instead of its uncached mirror. The decoded audio does not change. Every decoded halfword then stays in the operand cache between the decoder's write and `pcm_rate_copy`'s read, instead of going over the 66 MHz SDRAM bus twice.

> **Experimental.** Tested only in the emulator (QEMU) and the SH7263 cache model (`scripts/cache/cache_run.py` in the emulator repo). Nothing of this mod has run on a deck yet. Keep the original update for recovery.

## The stock waste

`usb_decode_fill` (`0x0C0BF6BA`) gives every USB decoder (WAV, MP3, AAC, AIFF, the FLAC mod's virtual WAV) the buffer at `0x2DFE0000`, the uncached mirror of `0x0DFE0000`. It then passes the same mirror address, plus the trim offset, to `pcm_rate_copy` (`0x0C0F95E6`). No DMA channel touches `0x0DFE0000..0x0DFFFFFF`:

- SSI output DMA reads on-chip RAM.
- USB DMA has its own buffers, which are purged before each transfer.
- The CD DMA ring ends at `0x2DFDFFFF`.

So there is no reason for the buffer to bypass the cache.

## The patch

There are two DataPatches, with no payload and no loader. They must go together: with only one, the decoder writes one alias and the copy reads the other.

| Patch | Pool word | Loaded at | Change |
|---|---|---|---|
| `cached_decode_buf` | `0x0C0BF81C` | `0x0C0BF756`: the decoder's output pointer, also padded by `memset` at `0x0C0BF858` | `2D FE 00 00` → `0D FE 00 00` |
| `cached_decode_buf_rate` | `0x0C0BFA48` | `0x0C0BF88C`: the source of `pcm_rate_copy` | `2D FE 00 00` → `0D FE 00 00` |

These are the only two words in MAIN that any instruction loads as a pointer into `0x2DFE0000..0x2DFFFFFF`. Two other aligned words in that range are halfword tables that nothing loads. The words sit in the USB decode task, outside the boot-critical closure.

The patch works alongside `hires` (which owns the pool word `0x0C0BFA4C` between the two tables), `wav_one_pass`, `wav_swap_half`, `flac` and `pcm_zero_copy`.

## Checks

`tests/test_cdj850_cached_decode_buf.py` covers:

- the stock words and their loaders, and that no other loaded pointer reaches the uncached range;
- that the image changes by exactly the two bytes, and that applying the patch again changes nothing;
- that no changed byte is in the boot-critical closure;
- that the result is the same together with `hires`, `wav_one_pass` and `wav_swap_half`, applied in either order.

`tests/test_cdj850_pcm_zero_copy.py` also runs this mod live (`zc_cached`): the bytes the ring receives are the same as stock's.

## Cache model

Each `cache_run.py` run covers boot and 37 s of playback (53 s of guest time) for one track, deterministically. No run, stock or modded, has a coherency finding or a model warning. With the mod, I-cache misses are unchanged, and most uncached accesses become cached ones. Some extra cache misses and write-backs come with that, far fewer than the uncached accesses removed:

| Track | Uncached reads + writes | O-cache read misses | O-cache write misses | Write-backs |
|---|---|---|---|---|
| WAV 44.1 kHz | 9,012,408 → 153,712 | +2.3 % | +2.4 % | +3.9 % |
| MP3 | 5,443,244 → 153,712 | +7.4 % | +5.6 % | +6.9 % |
| FLAC (`flac`) | 9,063,813 → 238,213 | +2.0 % | +2.0 % | +3.2 % |
| WAV 96 kHz (`hires`) | 24,857,649 → 155,345 | +9.1 % | +9.3 % | +13.9 % |
| WAV 48 kHz | 14,801,924 → 153,712 | +5.7 % | +4.1 % | +8.9 % |

Most of the change is in `wav_decode_block`: for WAV 44.1 kHz, 7,060,480 uncached accesses become 74,398 read misses and 40,016 write-backs. In `memcpy_entry` and `memcpy_block32`, 1.8 M uncached reads become cached ones.

## Hardware test build (1.18)

`tools/cached_decode_buf_build.py` adds this mod to an Experimental update made by the web patcher, for the 24-bit 88.2/96 kHz underrun tests in issue #24. It changes only the two pool words above, then repacks and checks the update:

```sh
python3 tools/cached_decode_buf_build.py Experimental/C850MAIN.UPD test118/C850MAIN.UPD
```

It refuses an input without the `hires` rate gate and the `wav_one_pass` entry redirect. The output gets version 1.18 by default (`--version D.DD`). Run on a fresh Experimental build, it gives the same MAIN image as the patcher with `cached_decode_buf` added to that build.
