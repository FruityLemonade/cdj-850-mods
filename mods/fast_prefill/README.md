# CDJ-850 fast CALL prefill

After a USB MEMORY CALL, playback resumes once 180 sectors (2.4 s of audio) are buffered instead of 400 (5.3 s). On a slow stick, the deck should be back in play in about half the time.

> **Experimental.** Tested only in the emulator (QEMU). Nothing of this mod has run on a deck yet. Keep the original update for recovery.

## What changes

A MEMORY CALL restarts the PCM ring. The audio task then asks the reader for 400 sectors from ring slot 120: `FUN_0C008C8A(4, .., 400, 120, ..)` at `0x0C0F534E`, through pool `0x0C0F54D8`, which is read only at `0x0C0F534C`. It takes PLAY once about 150 of those sectors are in, then keeps reading ahead as during normal play.

This mod asks for 180 sectors instead. 180 is the floor `hot_cues` already uses for its own hot-cue CALLs: in the emulator, 160 sectors became ready, while 140 left the deck stuck in state 6.

In a gdbstub trace of stock firmware, only a MEMORY CALL sent this request, which also serves `hot_cues`' CALLs and `beat_jump`'s far jumps. Other actions use different requests, which this mod leaves alone:

- SEARCH release: 300 sectors from slot 0, from `0x0C0F1EA2`.
- Loading a track: a kind-1 request from `0x0C0F2888`.
- CUE inside the ring: no restart at all.

| Patch | Pool word | Reader | Target |
|---|---|---|---|
| `fast_prefill` | `0x0C0F54D8` (`FUN_0C008C8A`) | `0x0C0F534C`, the audio task's CALL prefill (boot-critical closure, gated) | `c850_ring_request` (`payload/common/c850_ring_req.c`, shared with `hot_cues`) → `fast_prefill_count` |

`hot_cues` runs first: its cached-cue restore still sees the stock 400, and its own hot-cue count passes through unchanged. `fast_prefill_sectors` (default 180) sets the count. A value below 180 is raised to 180, and 0 or 400 and up means stock.

## Trade-off

When playback resumes, less audio is buffered ahead. A stick that cannot keep up with the stream, or FLAC, which decodes more slowly, has less margin before the ring runs dry. The emulator can't show that, because its USB is faster than a real stick's. Try it on a deck with your slowest stick before relying on it.

## Checks

`tests/test_cdj850_fast_prefill.py` covers:

- **Static:** the redirect, its one reader, the service-mode gate and `validate.py`, and the same image with `hot_cues` in either order.
- **Interpreter:** 400 from slot 120 becomes 180, and every other request passes through. This holds alone and with `hot_cues`, including its cache restore and its own count.
- **Live** (QEMU): a MEMORY CALL on the GRID128 stick sends 180 instead of 400, and playback resumes sooner than with stock. In one run, it took 104 ms from the request to playback instead of 136 ms. The emulated stick reads 400 sectors in a fraction of a second, so a real stick should save more: the time to read the 220 sectors (about 0.5 MB) it no longer waits for.
