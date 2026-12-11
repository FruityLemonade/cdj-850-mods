# Handoff: Opt 6 — Secondary Stock Optimizations (Prefill, `pref`, Boot Zero-Fill, SSU0, Idle `sleep`)

Prepared 2026-12-10. Target: CDJ-850 MAIN v1.13 (`C850MAIN.UPD`).
Baseline context: [handoff-2026-12-10-cdj850-firmware.md](../handoff-2026-12-10-cdj850-firmware.md), [cdj850-modding.md](../cdj850-modding.md), [cdj850-cache-model.md](../cdj850-cache-model.md).

---

This handoff bundles five smaller, independent stock optimizations. Tackle them individually — they have different risk/effort profiles and do not depend on each other.

---

## 6A. Lower Stock Seek/CALL Prefill Threshold (400 → 180 sectors) — *quick win, low risk*

* **Current stock behavior:** After a USB MEMORY CALL or distant seek that restarts the PCM ring, the audio task requests **400 sectors (5.33 s)** from ring slot 120 via `FUN_0C008C8A(4, .., 400, 120, ..)` at `0x0C0F534E` (through pool `0x0C0F54D8`).
* **Precedent:** `mods/hot_cues` (`hot_cues.c:774-875`) already hooks pool `0x0C0F54D8` and lowers this to `HC_PREFILL_MIN = 180` sectors (2.4 s) for hot-cue CALLs — proven safe in emulator and hardware. (Going below ~150–180 sectors stalls the state-6 ready threshold; keep ≥180.)
* **Opportunity:** Apply the 180-sector prefill to **all** USB CALL / distant seek restarts (not only when `hc_prefill_armed` is set), making stock MEMORY CALL and Beat Jump far-jump restarts ~2× faster on real USB sticks.
* **Verify:** Test MEMORY CALL, CUE, SEARCH, and Beat Jump far jumps on a slow real USB stick (no audio underrun after resume) and confirm `hot_cues` cache-restore path is unaffected.

---

## 6B. Add `pref @Rn` Software Prefetching to `memcpy_block32` (`0x0C1105D4`) — *low risk*

* **Profile evidence:** Stock firmware executes **zero** `pref @Rn` instructions across the entire 1.48 run (`pref = 0` in `1.48-play_by_function.csv`). `memcpy_block32` (`0x0C1105D4`) copies 32 bytes/iteration (2 × 16-byte cache lines) with 246k O-read misses (6.17% of all read misses).
* **Opportunity:** For cached SDRAM copies (especially large ones like PCM ring writes and 340 KB hot-cue snapshot restores), prefetching 1–2 cache lines ahead (`pref @r5` before the 8-longword load block) hides SDRAM line-fill latency on the 66 MHz bus.
* **Caveats:**
  * SH7263 `pref @Rn` is safe on uncached/invalid addresses (hardware manual: no exception, ignored for non-cacheable regions), **verify this in SH7263 hardware manual section 8** and in `scripts/cache/cdj850_cache.c`.
  * `memcpy_block32` is small and sits in SDRAM; either patch in place (if space permits) or combine with Opt 4 (place optimized `memcpy_block32` in on-chip RAM).
* **Verify:** Byte-exact test on all alignments/sizes (`0..4096`), `cache_run.py` (0 coherency findings, check `pref` / `pref_miss` counts), and real hardware timing on a large copy.

---

## 6C. Eliminate Boot-Time Write-Allocate Waste in `0x0C0B92B6` Zero-Fill — *boot time only*

* **Profile evidence:** `zero_fill_loop_0c0b92b6` (`0x0C0B92AC–0x0C0B92C2`) zeroes **7,353,488 longwords (29.4 MB)** at boot through cached SDRAM (`*0x0C14F6F4 .. *0x0C14F6F8`).
  * Disassembly confirmed:
    ```
    0c0b92ac: mov.l @(0xc0b92c4,pc), r1   ; 0x0C14F6F4 (start)
    0c0b92ae: mov.l @r1, r2
    0c0b92b0: mov.l @(0xc0b92c8,pc), r4   ; 0x0C14F6F8 (end)
    0c0b92b6: mov.l r0, @r2+              ; 7.35M stores, 1.84M wr-miss, 1.84M writebacks
    ```
  * On SH7263's write-allocate O-cache, each missed 16-byte line is *read from SDRAM*, zeroed, and *written back* — ~59 MB of bus traffic (54.3% of all write-misses in the entire 1.48 run!).
* **Opportunity:** Write through the uncached mirror (`r2 | 0x20000000`) **only if** the range is guaranteed not yet dirty/valid in O-cache (check when `0x0C0B92AC` runs relative to `cache_flush_enable` and whether an O-cache invalidate or write-back is needed before/after).
* **Boot-critical warning:** `0x0C0B92AC` is likely in the boot-critical closure (`mods/bootcrit.py`). Check `mods/validate.py` first; if boot-critical, only pursue if cold boot speed is actually a priority and thoroughly hardware-tested.

---

## 6D. Tighten `ssu0_dsp_exchange` (`0x0C077570`) — *IRQ latency win, hardware-sensitive*

* **Profile evidence:** Top-10 in I-cache misses (**162k, 2.06%**) and **7.41M fetches** in the 1.48 run.
* **What stock does (verified in Ghidra):**
  * Masks interrupts (`PTR_FUN_0c077768`), re-writes all SSU0 control registers (`0xFFFE7000..0xFFFE7004`) via global shadow bytes on **every** 6-byte DSP SPI exchange, and **busy-polls** TX-empty (`bit 2`) and RX-full (`bit 1`) in `0xFFFE7004` while keeping interrupts masked.
  * This adds IRQ-off latency to `IRQ7` (`DSPDREQ`), USB, and SCIF1 panel comms.
* **Opportunity:** Avoid redundant register shadow read-modify-write churn and/or avoid holding interrupts masked across the full SPI byte-transfer wait (or check if SSU0 clock divider / polling can be tightened without violating DSP56371 SHI timing).
* **Risk:** Medium–high. DSP56371 SHI timing is hardware-sensitive and not cycle-accurate in QEMU. Requires physical deck audio + pitch/jog/MT stress testing.

---

## 6E. Use SH-2A `sleep` in `idleTASK` (`0x0C0B8EA2`) — *bus contention & thermal win*

* **Profile evidence:** `idle_task_state_scan` (`0x0C0B8ED8`) + `idleTASK` (`0x0C0B8EA2`) account for **95.1% of all CPU fetches** (6.75 G fetches).
* **What stock does:** Loops continuously calling `idle_task_state_scan()` (scanning RTOS task objects in on-chip RAM Pool 2) at lowest priority.
* **Opportunity:** Execute the SH-2A `sleep` instruction (`0x001B`, wakes on any interrupt such as the 1 ms CMT0 tick, IRQ7, USB, SCIF1) inside the idle loop. While this does not increase peak CPU throughput, it eliminates idle CPU contention on the SDRAM/internal buses with DMAC (`ch1`/`ch2`/`ch7`) and lowers power/heat.
* **Caveats to verify before trying:**
  1. Confirm `STANDBY` / `STBCR` (`0xFFFE0014`) is configured for **Sleep mode** (CPU core sleeps, peripherals + DMAC + CMT0 keep running), NOT Software Standby mode (which would halt clocks and freeze the deck!).
  2. Confirm `idle_task_state_scan` (`0x0C0B8ED8`) is only an error/assertion monitor (which halts in `idleTASK` if non-zero) and has no timing-sensitive side effects.
  3. `idleTASK` is in `mods/bootcrit.py` — treat with extreme care and verify in both QEMU and real hardware.
