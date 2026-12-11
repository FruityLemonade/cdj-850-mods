# Handoff: Opt 5 — Cut Waveform & Display-Task Cache Churn

Prepared 2026-12-10. Target: `mods/waveform` on CDJ-850 MAIN v1.13.
Baseline context: [handoff-2026-12-10-cdj850-firmware.md](../handoff-2026-12-10-cdj850-firmware.md) ("Waveform sector cache", PR #67), [waveform.c](../../mods/waveform/cdj850/payload/waveform.c).

---

## Goal

Eliminate redundant `sector_to_track` / `ring_sector_to_frame` calls and redundant 50 Hz full renders in `waveform_hook` without changing a single pixel, refresh timing, or visual behavior of the zoomed waveform.

## Profile Evidence (1.48 USB-A WAV run)

| Function | Fetches | O-read misses | Share of O-read misses | Write-backs |
| --- | --- | --- | --- | --- |
| `sector_to_track` (`0x0C00586C`, stock) | 4.20 M | 209,440 | **5.24%** (#3 overall) | 73,723 (1.96%) |
| `_wf_render_zoomed` (payload) | 20.14 M | 107,166 | **2.68%** (#8 overall) | 28,633 (0.76%) |
| `ring_sector_to_frame` (`0x0C00851E`, stock) | 2.90 M | 21,787 | 0.55% | 3,807 |
| `display_set_row_flag` (`0x0C068EBA`, stock) | 2.98 M | 42,755 | 1.07% | 14,647 (54.9k wr-miss) |

Together, `_wf_render_zoomed` + `sector_to_track` cause **~7.9% of all operand read misses** during playback.

## Prerequisite

Build on top of **PR #67** (`cdj850-waveform-invalidate`, commit `c60c604`), which adds per-slot cache invalidation via the shared `c850_pcm_write` dispatcher (`waveform_ring_changed(slot, count)`) and a ring-invalidation generation counter (`wf_ring_gen` or equivalent).

## Exact Optimization Points in `waveform.c`

### 1. Check `wf_slot_key[s]` *before* calling stock `sector_to_track` / `ring_sector_to_frame`
In `wf_render_zoomed` (`mods/waveform/cdj850/payload/waveform.c:660-698`):
* Currently, every inner-loop iteration (`100 cols × step`, 50×/sec) calls:
  ```c
  if (c850_ring_sector_to_frame(s) != (u32)f ||
      c850_sector_to_track(s) != cur_track) {
      continue;
  }
  lvl = wf_pcm_level_cached((u32)s, cur_track, (u32)f);
  ```
* Because `wf_slot_key[s]` already encodes `WF_SLOT_VALID_BIT | ((track & 0x7FF) << 20) | (frame & 0xFFFFF)` and PR #67 invalidates `wf_slot_key[s]` whenever slot `s` is overwritten (plus `wf_adapt_reset` clears the table on source/track change):
  * Compute `expected_key = WF_SLOT_VALID_BIT | ((cur_track & 0x7FFu) << 20) | ((u32)f & 0xFFFFFu)`.
  * **Fast path (cache hit):** If `wf_slot_key[s] == expected_key`, immediately use `wf_slot_level[s]` — **zero calls** to `c850_ring_sector_to_frame(s)` or `c850_sector_to_track(s)`.
  * **Slow path (cache miss):** Only when `wf_slot_key[s] != expected_key` do we call `c850_ring_sector_to_frame(s)` and `c850_sector_to_track(s)` to verify the slot belongs to `(cur_track, f)`, then scan PCM and populate `wf_slot_level[s]` / `wf_slot_key[s]` (preserving PR #67's post-store generation check!).
* **Caveat to check:** Verify whether CD mode (which bypasses `pcm_ring_write`) can leave a stale `wf_slot_key[s]` for the same `(track, frame)` in the same slot; if so, either restrict the fast path to USB (`source == 2`) or invalidate on disc ring writes too.

### 2. Skip `wf_render_zoomed` when inputs haven't changed
In `waveform_hook` (`mods/waveform/cdj850/payload/waveform.c:818-855`):
* Currently, `wf_render_zoomed` runs unconditionally on every 50 Hz tick even while paused/cued or when `play_frame` hasn't stepped.
* Track the last rendered tuple: `(play_frame, zoom, playhead_col, r_idx, w_idx, wf_ring_gen, source, track)`.
* If all match and `!wf_force_redraw` and `wf_was_zoomed`:
  * Skip `wf_render_zoomed` completely.
  * **Important edge case (`waveform.c:833`):** Stock's stager can overwrite `C850_WAVEFORM_SAMPLES` (`0x0C9D1199`), so still perform the cheap 100-byte copy `wf_last_sent` → `C850_WAVEFORM_SAMPLES` (or copy only if `dst[i] != wf_last_sent[i]`, setting `C850_WAVEFORM_CHANGED = 1` if stock clobbered it).
  * Including `w_idx` and `wf_ring_gen` ensures that while paused/cued, newly buffered PCM ahead of the playhead still triggers an immediate redraw.

## Verification & Acceptance Criteria

1. **Exact output identity:** Add an interpreter/unit test in `tests/test_cdj850_waveform.py` comparing the 100-byte `wf_buf` output of the optimized path against the unoptimized path across:
   * Close / mid / medium zoom levels
   * Playing, paused, cued, ring refill while paused, wrap across slot 2399→0
   * Source/track change and PR #67's silent-to-loud refill regression test (`test_interpreter_refilled_ring_slot_is_rescanned_not_stale`)
2. **Existing test suite:** All tests in `tests/test_cdj850_waveform.py` pass (including live emulator tests).
3. **Cache profile (`scripts/cache/cache_run.py`):**
   * Zero coherency findings.
   * Verify sharp drop in `sector_to_track` fetches/O-read misses and `_wf_render_zoomed` fetches/O-read misses during playback and paused/cued states.
4. **Payload budget:** Check `__payload_end <= HC_CACHE_BASE` (`0x0DE763F0`).
