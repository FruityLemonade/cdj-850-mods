# Handoff: Opt 1 — Make `usb_pcm_decode_buf` Cached (`0x2DFE0000` → `0x0DFE0000`)

Prepared 2026-12-10. Target: CDJ-850 MAIN v1.13 (`C850MAIN.UPD`).
Baseline context: [handoff-2026-12-10-cdj850-firmware.md](../handoff-2026-12-10-cdj850-firmware.md), [cdj850-modding.md](../cdj850-modding.md), [cdj850-cache-model.md](../cdj850-cache-model.md).

---

## Goal

Switch `usb_pcm_decode_buf` from the uncached SDRAM mirror (`0x2DFE0000`) to its cached address (`0x0DFE0000`). This eliminates uncached 66 MHz SDRAM bus traffic for **every** USB audio codec (WAV, MP3, AAC, AIFF, FLAC virtual WAV, and `hires` in-place decimation) with a 2-word patch and zero payload code.

## Why It Works

* In stock MAIN 1.13, `usb_decode_fill` (`0x0C0BF6BA`) passes `0x2DFE0000` to `usb_decoder_read` (`0x0C058C80`), pads short blocks with `memset`, and then passes `0x2DFE0000 + offset` to `pcm_rate_copy` (`0x0C0F95E6`).
* **No DMA channel ever reads or writes `0x0DFE0000–0x0DFFFFFF`.** Verified in `cdj850-modding.md` ("Uncached Buffers & DMA Map") and across all cache-model runs:
  * SSI output DMA (`ch1`/`ch2`) reads on-chip RAM (`0xFFF86498`, `0xFFF86568`).
  * USB DMA (`ch7`) transfers into/out of cached SDRAM buffers with `ocache_purge_range` (`0x0C0FB97E`).
  * CD-ROM DMA (`ch4`) writes the CD sector ring (`0x2DF79F50–0x2DFDFFFF`), which stops strictly below `0x2DFE0000`.
* Because the active slice of `usb_pcm_decode_buf` is tiny (1,280 B for 44.1 kHz WAV, 4,608 B for MP3), keeping it cached lets decoded PCM stay hot in the 8 KB write-back operand cache between decoder write and `pcm_rate_copy` read.

## Confirmed Addresses (MAIN v1.13, verified in Ghidra)

Only two literal pool words in MAIN reference `0x2DFE0000`:

| Address | Stock bytes (BE) | Patched bytes (BE) | Role in `usb_decode_fill` (`0x0C0BF6BA`) |
| --- | --- | --- | --- |
| `0x0C0BF81C` | `2D FE 00 00` | `0D FE 00 00` | `uStack_2c`: output pointer passed to `usb_decoder_read` (`0x0C058C80`) and `memset` padding |
| `0x0C0BFA48` | `2D FE 00 00` | `0D FE 00 00` | Source base passed to `pcm_rate_copy` (`0x0C0F95E6`, pool `0x0C0BFA4C`) |

## Mod & Codec Interactions to Check

1. **`mods/hires`:** `hires_pcm_rate_copy` hooks pool `0x0C0BFA4C` and decimates in place in `param_1` (whatever `usb_decode_fill` passes). Confirm `hires.c` uses its `src` argument rather than hardcoding `0x2DFE0000` (static `rg` found zero `2DFE0000` literals in `mods/hires/`).
2. **`mods/wav_swap_half` & one-pass WAV decode:** Fully orthogonal; this patch speeds up `wav_decode_block`, `mp3_pcm_out` (`0x0C140B0C`), AAC, AIFF, FLAC virtual WAV, and `hires` simultaneously.
3. **CD playback:** `0x2DF79F50–0x2DFDFFFF` is untouched, so CD DMA coherency is unaffected.
4. **Boot-critical closure:** Verify `0x0C0BF81C` and `0x0C0BFA48` pass `mods/validate.py` (`bootcrit.py`).

## Implementation Plan

1. Create a standalone, payload-free mod `mods/cached_decode_buf/` (`mod.conf`, `cdj850/patch.py`, `README.md`) with two 4-byte `DataPatch` entries at `0x0C0BF81C` and `0x0C0BFA48` (`2D FE 00 00` → `0D FE 00 00`).
2. Verify no other code in `main_unpacked.bin` references `0x2DFE0000–0x2DFFFFFF` (confirm via Ghidra scalar/pointer search for `0x2DFE`..`0x2DFF`).
3. Update `scripts/ghidra/cdj850-annotations.json` if any new symbols/comments are discovered.

## Verification & Acceptance Criteria

1. **Static & validation:** `mods/validate.py` passes with zero boot-critical violations; standalone and combined with `hires`, `flac`, `wav_swap_half`, and the full 1.47/experimental mod set.
2. **Cache coherency + profile (`scripts/cache/cache_run.py`):**
   * Run USB WAV (16/24-bit, 44.1/48 kHz), USB MP3, USB FLAC, and 96 kHz Hi-Res WAV workloads.
   * **Must report 0 coherency findings** (`stale-read`, `writeback-clobber`, `uncached-stale`, `dma-read-stale`, etc.) and no model warnings.
   * Compare `unc_total` (uncached reads/writes) in `<out>-profile.csv` before vs. after: `wav_decode_block`, `mp3_pcm_out`, and `memcpy_block32` uncached accesses on `0x2DFE0000` should drop to **0**.
3. **Audio identity:** Confirm PCM written into the ring (`0x0C1E8E5C`) is bit-identical to stock for WAV, MP3, FLAC, and 96 kHz Hi-Res.
4. **Hardware check:** Test sustained playback + seeks + track changes on a physical CDJ-850 for WAV, MP3, AAC, AIFF, FLAC, and 96 kHz WAV.
