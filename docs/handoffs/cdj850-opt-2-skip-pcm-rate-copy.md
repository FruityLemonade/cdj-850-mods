# Handoff: Opt 2 — Eliminate Redundant Copies in `pcm_rate_copy` (`0x0C0F95E6`)

Prepared 2026-12-10. Target: CDJ-850 MAIN v1.13 (`C850MAIN.UPD`).
Baseline context: [handoff-2026-12-10-cdj850-firmware.md](../handoff-2026-12-10-cdj850-firmware.md), [cdj850-modding.md](../cdj850-modding.md), [cdj850-cache-model.md](../cdj850-cache-model.md).

---

## Goal

Remove redundant PCM copies between the USB decoder output buffer and the PCM sector ring (`0x0C1E8E5C`):
1. **Phase A (44.1 kHz fast path):** Skip the useless `memcpy_block32` into the intermediate staging buffer (`0x0CE541BC`) and feed the decode buffer straight to `FUN_0c0c02d4` / `pcm_ring_write`.
2. **Phase B (non-44.1 kHz, e.g. 48 kHz):** Collapse the four `memcpy`s per resample block inside `pcm_rate_copy` (`0x0C0F95E6`).

## Current Stock Behavior (verified in Ghidra)

In `usb_decode_fill` (`0x0C0BF6BA`):
1. `usb_decoder_read` writes decoded big-endian stereo PCM into `0x2DFE0000` (or `0x0DFE0000` with Opt 1).
2. Calls `pcm_rate_copy(src, dst=0x0CE541BC, channels=2, halfwords=local_34, out_frames=PTR_DAT_0c0bfa44)` via pool `0x0C0BFA4C` (`0x0C0F95E6`).
   * At **44.1 kHz** (`*(int*)PTR_DAT_0c0f979c == 0xAC44`), `pcm_rate_copy` does nothing except:
     ```c
     memcpy_block32(0x0CE541BC, src, halfwords << 1);
     *out_frames = halfwords >> 1;
     ```
   * At **other rates (e.g. 48 kHz)**, `pcm_rate_copy` copies `src` into a staging buffer (`PTR_DAT_0c0f97a4`), then in a loop copies each chunk into `puVar4` (`PTR_DAT_0c0f97b0`), calls `pcm_resample_cubic` (`0x0C0F97B8`, `puVar4 -> puVar3`), copies `puVar3` into `0x0CE541BC`, and finally shifts the leftover tail down in `PTR_DAT_0c0f97a4` with another `memcpy_block32`.
3. `usb_decode_fill` then hands `puVar13` (`0x0CE541BC`, optionally advanced by `uVar11 * 4` when `*(int*)PTR_DAT_0c0bfa3c == 1`) to `FUN_0c0c02d4`, which calls `pcm_ring_write` (`0x0C0EFB9A`) to copy those bytes **again** into the PCM ring (`0x0C1E8E5C`).

In the 1.48 WAV cache profile, `memcpy_block32` (`0x0C1105D4`) is **#1 in O-read misses (246k, 6.17%)** and **#4 in O-write misses (315k, 9.32%)**.

## Confirmed Addresses (MAIN v1.13)

| Address | Symbol / Pool Value | Role |
| --- | --- | --- |
| `0x0C0BF6BA` | `usb_decode_fill` | Main USB decode-to-ring loop |
| `0x0C0BF820` | `0x0CE541BC` | `puStack_28` (dst passed to `pcm_rate_copy`) |
| `0x0C0BFA44` | `0x0CE5AC6C` | `out_frames` pointer |
| `0x0C0BFA48` | `0x2DFE0000` | Decode buffer base (source to `pcm_rate_copy`) |
| `0x0C0BFA4C` | `0x0C0F95E6` | Pool word for `pcm_rate_copy` (**already hooked by `mods/hires`**) |
| `0x0C0BFA54` | `0x0CE541BC` | `puVar13` base passed to `FUN_0c0c02d4` |
| `0x0C0F95E6` | `pcm_rate_copy` | Rate check (`0xAC44`) + copy / cubic resample |
| `0x0C0F97B8` | `pcm_resample_cubic` | Cubic interpolator |
| `0x0C0C02D4` | `FUN_0c0c02d4` | Splits/forwards PCM buffer to `pcm_ring_write` (`0x0C0EFB9A`) |

## Mod Interactions (CRITICAL)

* **`mods/hires` owns pool `0x0C0BFA4C` (`hires_pcm_rate_copy`)!**
  * At 88.2/96 kHz, `hires_pcm_rate_copy` decimates in place in `src` and then calls stock `pcm_rate_copy` (`0x0C0F95E6`) at half rate (44.1/48 kHz).
  * Therefore, Phase A must **not** conflict with `hires`. Two clean designs:
    1. **Cleanest for 44.1 kHz:** Note that `usb_decode_fill` uses `0x0CE541BC` as both `pcm_rate_copy`'s `dst` and `FUN_0c0c02d4`'s `src`. To skip the copy, `usb_decode_fill` itself (or a small hook around `0x0C0BFA4C` / `FUN_0c0c02d4`) needs `FUN_0c0c02d4` to read from `src` (`0x0DFE0000 + uVar11 * 2`) when no resampling occurred, while still reading `0x0CE541BC` when resampling did occur (48 kHz / 96 kHz).
    2. **Check `uVar11` (skip-samples offset):** When `*(int*)PTR_DAT_0c0bfa3c == 1` (seek/trim alignment), `usb_decode_fill` offsets `src` by `uVar11 * 2` (bytes) before `pcm_rate_copy`, and also checks `*(short*)PTR_DAT_0c0bfa58` after `pcm_rate_copy` to advance `puVar13` by `uVar11 * 4`. Both trim cases must be preserved identically!
* **`mods/hot_cues` and `mods/waveform`:** Hook `pcm_ring_write` (`0x0C0C056C` / `c850_pcm_write`) downstream of `FUN_0c0c02d4`, so they continue to work transparently.

## Implementation Plan

1. Disassemble `usb_decode_fill` around `0x0C0BF880–0x0C0BF960` and `FUN_0c0c02d4` to confirm register layout, `0x0CE541BC` lifetimes, and whether anything else reads `0x0CE541BC` after `usb_decode_fill`.
2. **Phase A (44.1 kHz zero-copy pass-through):**
   * Coordinate with `mods/hires` (either a shared `c850_rate_copy` dispatcher in `mods/payload/common/` or a `weak` hook).
   * When rate == `0xAC44` (including 88.2 kHz after `hires` 2:1 decimation!), skip `memcpy_block32`, set `*out_frames = halfwords >> 1`, and pass `src` directly to `FUN_0c0c02d4`.
3. **Phase B (48 kHz copy collapse):**
   * Inspect `pcm_resample_cubic` (`0x0C0F97B8`) to verify whether it can read directly from `PTR_DAT_0c0f97a4 + iVar7 * 2` and write directly to `param_2 + *param_5 * 2` (eliminating the `puVar4` and `puVar3` intermediate copies).
   * Check whether `PTR_DAT_0c0f97a4` can use a simple offset or ring index to avoid the tail-shift `memcpy` when possible.

## Verification & Acceptance Criteria

1. **Bit-exact PCM comparison:** Compare the PCM ring (`0x0C1E8E5C`) against stock across:
   * 44.1 kHz WAV (16/24-bit, mono/stereo), MP3, FLAC, AIFF
   * 48 kHz WAV, MP3, FLAC
   * 88.2 kHz and 96 kHz WAV with `mods/hires` enabled
   * Seeks / cue jumps that exercise the `PTR_DAT_0c0bfa3c == 1` sample-trim path
2. **Cache profile (`scripts/cache/cache_run.py`):**
   * Zero coherency findings.
   * Measure reduction in `memcpy_block32` fetches, O-read misses, and O-write misses on 44.1 kHz and 48 kHz runs.
3. **Budget check:** Ensure payload growth stays well below `HC_CACHE_BASE` (`0x0DE763F0`, enforced by `payloadbuild.py`).
