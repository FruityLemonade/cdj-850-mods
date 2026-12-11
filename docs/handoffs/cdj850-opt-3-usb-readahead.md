# Handoff: Opt 3 — Enlarge USB Audio Read-Ahead & Reduce Transfer Poll Latency

Prepared 2026-12-10. Target: CDJ-850 MAIN v1.13 (`C850MAIN.UPD`).
Baseline context: [handoff-2026-12-10-cdj850-firmware.md](../handoff-2026-12-10-cdj850-firmware.md), [cdj850-modding.md](../cdj850-modding.md).

---

## Goal

Reduce USB/FAT transaction overhead during audio streaming, track loads, and seeks by:
1. Increasing `usb_audio_buffered_read` (`0x0C05825A`) from **8 KB (`0x2000`)** chunks to a larger read-ahead window (e.g. **32 KB or 64 KB** in free SDRAM).
2. Investigating replacing the 1 ms RTOS polling loop on USB transfer completion with an IRQ-driven task wake (benefits both USB-A and USB-B link).

## Current Stock Behavior (verified in Ghidra)

In `usb_audio_buffered_read` (`0x0C05825A`):
* Maintains a static 8 KB window at `0x0C9CCC94` (literal pools `0x0C05842C` and `0x0C05843C`).
* On a miss, calls `usb_audio_read_retry(offset & ~0x7FF, 0x2000, &bytes_read)` (`0x0C0583AA`), aligned to 2 KB (`0x800`).
* `usb_audio_read_retry` dispatches:
  * CD/sector mode (`*PTR_DAT_0c058408 == 0`): `PTR_FUN_0c05844c(handle, offset >> 11, len >> 11, ...)`
  * USB/file mode (`*PTR_DAT_0c058408 != 0`): `PTR_wav_pcm_read_0c0585f4(handle, offset, len, &bytes_read, buf)` (`0x0C0BE3E4`, hooked by `mods/flac` → `flac_wav_pcm_read`).
* Underneath, `usb_dma_start` (`0x0C019006`) receives into a 6 KB buffer (`0x0C9CD494`, which is `0x0C9CCC94 + 0x800`) and calls `ocache_purge_range` (`0x0C0FB97E`) before every DMA arm (674 DMA arms in a short WAV run).
* Note: The `0x800` bytes before `0x0C9CD494` (`0x0C9CCC94..0x0C9CD493`) appear to be the overlap/prefix area used when `usb_audio_buffered_read` copies the unread tail (`iVar10 = uVar5 - param_1`) backwards to `PTR_DAT_0c05843C - iVar10`! **Verify exact layout of `0x0C9CCC94` before moving the buffer.**

## Confirmed Addresses (MAIN v1.13)

| Address | Symbol / Value | Role |
| --- | --- | --- |
| `0x0C05825A` | `usb_audio_buffered_read` | Buffered file reader (requests `0x2000` bytes) |
| `0x0C0583AA` | `usb_audio_read_retry` | Retries read up to 10× with 10 ms delay |
| `0x0C05842C` | `0x0C9CCC94` | Base pointer of read buffer |
| `0x0C05843C` | `0x0C9CCC94` | Base pointer used for tail overlap copy + hit pointer |
| `0x0C0585F4` | `0x0C0BE3E4` | Pool word for `wav_pcm_read` (**hooked by `mods/flac`**) |
| `0x0C019006` | `usb_dma_start` | Purges cache range and arms DMAC ch7 |
| `0x0C019878` | `usb_host_handle_interrupt` | USB host ISR (#6 in I-cache misses, 222k) |

## Open Questions to Verify First in Ghidra

1. **Buffer layout around `0x0C9CCC94`:** Confirm whether `0x0C9CCC94` has a negative-offset prefix region (since `usb_audio_buffered_read` writes to `PTR_DAT_0c05843C + (-iVar10)`). Determine the maximum `iVar10` (must be `< max_read_request`, typically ≤ 2–4 KB).
2. **Downstream transfer cap in `0x0C0BE3E4` / FAT / USB MSC:** Does stock's FAT file read (`0x0C0BE3E4`) issue a single large SCSI `READ(10)` when asked for 32 KB or 64 KB, or does the USB MSC layer chunk it into 6 KB / 8 KB DMA transfers anyway? Trace `0x0C0BE3E4` down to `usb_dma_start` (`0x0C019006`) before allocating a larger buffer.
3. **`mods/flac` interaction:** Inspect `flac_wav_pcm_read` (`mods/flac/payload/firmware.c`) to ensure it handles `len > 0x2000` cleanly (and doesn't assume 8 KB max).
4. **CD mode safety:** Make sure CD reads (`*PTR_DAT_0c058408 == 0`) still use their expected sector count or stay untouched if the CD drive's sector reader caps transfer size.
5. **RAM budget:** Remember `hot_cues` cache starts at `HC_CACHE_BASE` (`0x0DE763F0` at 144 sectors), and the full experimental payload ends around `0x0DE72490` (~16 KB free). A 32–64 KB read-ahead buffer **cannot** come from the payload `.bss` unless either:
   * FLAC's 256 KB arena is shrunk (measured peak is 37–41 KB for normal files, 128 KB covers ~4,400 seek points — see parent handoff), or
   * Unused stock SDRAM is identified and verified free across all modes (USB, CD, service, update).
6. **IRQ-safe RTOS wake:** Identify which TOPPERS/µITRON ISR primitives (`iset_flg`, `iwup_tsk`, `isig_sem`) exist in MAIN and verify whether USB transfer completion currently sleeps via `kernel_delay_ms(1)` (`0x0C0CE5E8`, #2 in I-cache misses with 402k).

## Verification & Acceptance Criteria

1. **Emulator + cache model:**
   * Run `scripts/cache/cache_run.py` on WAV, MP3, FLAC, and 96 kHz Hi-Res.
   * Confirm **0 coherency findings** (especially `dma-read-stale` / `stale-read` on the new buffer).
   * Count DMAC `ch7` arms and USB MSC `READ(10)` transactions before vs. after.
2. **Real hardware (required — QEMU USB stick is unrealistically fast at ~7 MB/s):**
   * Measure track load time, distant cue prefill time, repeated SEARCH/jog seeks, and sustained 96 kHz WAV / FLAC playback on a physical CDJ-850 over both USB-A (real flash drive) and USB-B (`usbb_link`).
   * Verify zero audio dropouts or USB stalls.
