# CDJ-850 PCM zero copy (stock fix)

At 44.1 kHz, the USB decoder's blocks go from the decode buffer straight into the PCM ring. Stock firmware first copies each block into a staging buffer and then copies it again into the ring. The decoded audio does not change.

> **Experimental.** USB playback works with it on a real CDJ-850. The saving there has not been measured. Keep the original update for recovery.

## The stock waste

In every pass of its loop, `usb_decode_fill` (`0x0C0BF6BA`) does the following:

1. Decodes one block into `usb_pcm_decode_buf`.
2. Calls `pcm_rate_copy(src, 0x0CE541BC, 2, samples, &frames_out)` (`0x0C0F95E6`, pool `0x0C0BFA4C`). At 44.1 kHz (`*0x0CE6DBAC == 44100`, which also holds for 88.2 kHz after `hires`), this is a plain `memcpy` into the staging buffer `0x0CE541BC`, with `frames_out = samples / 2`.
3. Hands the staging buffer, from the trim offset on, to `FUN_0C0C02D4`. Its `pcm_ring_write` (pool `0x0C0C056C`) copies the block into the ring.

At the end of a ring request, step 3 runs twice: once for the request's rest, then again for the remainder after the next request is set up. Both calls happen before the next block is decoded (`0x0C0BF760..0x0C0BF9B8`). Nothing else reads the staging buffer: its address is in two pool words, both loaded only by `usb_decode_fill`.

## The patch

Two PoolRedirects into the payload, both through shared dispatchers:

| Patch | Pool word | Shared target | Other users |
|---|---|---|---|
| `pcm_zero_copy` | `0x0C0BFA4C` (read at `0x0C0BF894`) | `c850_rate_copy` (`payload/common/c850_rate.c`) | `hires` |
| `pcm_zero_copy_write` | `0x0C0C056C` (read at `0x0C0C02F8`) | `c850_pcm_write` (`payload/common/c850_pcm.c`) | `hot_cues`, `waveform` |

- `pcm_zero_copy_rate`: at 44.1 kHz it sets `frames_out` as stock does, copies nothing and records the block's source, the staging buffer and the byte count. At any other rate it calls the stock copy and clears the record.
- `pcm_zero_copy_source`: when a ring write's source lies inside the recorded staging range, it moves the source to the same offset in the decoded block. The ring therefore receives the bytes stock's copy would have put there. Any other source, such as `hot_cues`' cache restore, is left alone.

With `hires`, `c850_rate_copy` first calls `hires_pcm_rate_copy`, which decimates in place, and then the zero-copy step.

## Checks

`tests/test_cdj850_pcm_zero_copy.py` covers:

- **Static:** the redirects, their one reader each, shared targets identical to the other owners', and that the staging buffer has no other users. Applied together with `hires` and `waveform`, the result is the same in either order.
- **Interpreter:** at 44.1 kHz, `frames_out` matches the real stock `pcm_rate_copy`, nothing is written, and the source is moved inside, across and outside the range. At 48 kHz, the stock copy runs and the record is dropped.
- **Live** (QEMU, gdbstub): once a 20 s track is buffered, every PCM ring slot with a unique label is read and compared, stock against this mod (alone and with `cached_decode_buf`), for:
  - 44.1 kHz WAV, MP3 and FLAC (`flac`);
  - 88.2 kHz 24-bit WAV (`hires`);
  - 48 kHz WAV, the untouched resampler path.
