# Handoff: Opt 4 — Place Hot Audio/ISR Routines in On-Chip High-Speed RAM

Prepared 2026-12-10. Target: CDJ-850 MAIN v1.13 (`C850MAIN.UPD`).
Baseline context: [cdj850-modding.md](../cdj850-modding.md) ("On-Chip RAM Map"), [cdj850-cache-model.md](../cdj850-cache-model.md).

---

## Goal

Relocate the hottest real-time audio / utility routines into the SH7263's unused **single-cycle on-chip high-speed RAM** (`0xFFF8E7A0–0xFFF8FC7F`) so they execute at zero wait states, suffer zero I-cache misses, and stop evicting I-cache lines needed by other tasks.

## Hardware & Memory Map Facts (confirmed in `cdj850-modding.md`)

| Region | Size | Status | Notes |
| --- | --- | --- | --- |
| `0xFFF80000–0xFFF803FF` | 1 KB | Taken | Live vector table (`VBR = 0xFFF80000`) |
| `0xFFF80400–0xFFF80497` | 152 B | Boot only | Bootloader cache routines (unused after boot) |
| `0xFFF80498–0xFFF86497` | 24 KB | MP3 only | Three 8 KB MP3 decoder work buffers (`mp3_decoder_init` `0x0C058DA0`). Completely untouched during WAV/FLAC/AIFF/AAC. |
| `0xFFF86498–0xFFF86637` | 416 B | Taken | SSI PCM TX DMA buffers (`ch1`/`ch2`) |
| `0xFFF86638–0xFFF8E79F` | ~32.3 KB | Taken | RTOS Pool 2 (TCBs, kernel objects, ISR wrapper stubs) |
| **`0xFFF8E7A0–0xFFF8FC7F`** | **5,344 B (~5.2 KB)** | **FREE** | Never written in boot, WAV, or MP3 runs; no literal in boot or MAIN points into it. |
| `0xFFF8FC80–0xFFF8FFFF` | 896 B | Taken | Kernel / interrupt stack (SP reset `0xFFF90000`; deepest write seen `0xFFF8FC80`, runtime `0xFFF8FE00`). |
| `0xFFFF8000–0xFFFFBFFF` | 16 KB | Unused | Retention RAM (peripheral bus, multi-cycle access; **not yet verified enabled on real hardware**). |

**Safe usable budget:** Keep at least **1 KB of stack headroom** above `0xFFF8FC80` (i.e. stop at `0xFFF8F880` or earlier). That leaves **~4,320 bytes (`0xFFF8E7A0–0xFFF8F87F`)** of single-cycle, non-cached, zero-I-miss RAM.
*(Before using it on hardware, verify stack depth under CD playback, nested interrupts, and service mode — and verify `rtos_init_objects` `0x0C0CDDCA` never dynamically allocates from Pool 2 past `0xFFF8E79F` at runtime!)*

## Top Candidates to Relocate (ranked by impact)

1. **`irq7_dspdreq_isr` (`0x0C076624`) + `ssi_prepare_pcm_block` (`0x0C076474`)**
   * Fires every **1.9 ms (525 Hz)** when the DSP requests audio (`PE11/IRQ7`).
   * In the 1.48 WAV run: **45,249 I-cache misses** and **14,158 O-read misses**, plus latency spikes whenever display/FLAC/browse evicts it from the 8 KB I-cache.
   * Moving `ssi_prepare_pcm_block` (and/or the IRQ7 handler) into on-chip RAM makes audio DMA feeding deterministic and zero-I-miss.
2. **`memcpy_block32` (`0x0C1105D4`) & `ocache_purge_range` (`0x0C0FB97E`)**
   * Tiny functions (~100 B each) called across the entire system (`memcpy_block32`: 6.6M fetches, 17k I-misses; `ocache_purge_range`: 382k associative cache writes per USB run).
   * Note: `ocache_purge_range` writes the operand cache address array (`0xF0800000`); running it from on-chip RAM is also cleaner architecturally (similar to how the bootloader runs its own cache routines from `0xFFF80400`).
3. **Optional (Codec-specific):**
   * Hot inner loops of `mods/flac` (e.g. LPC prediction / residual decode) or `mods/hires` (FIR decimation filter) — these can even temporarily reuse the **24 KB MP3 buffer (`0xFFF80498–0xFFF86497`)** *only if* guaranteed that MP3 is not active and `mp3_decoder_init` re-initializes the buffers on every MP3 track load (verify in Ghidra at `0x0C058DA0`!).

## Open Questions to Verify First

1. **Pool 2 high-water mark (`0x0CE4A330`):** Check `rtos_init_objects` (`0x0C0CDDCA`) and all callers of Pool 2 allocation to confirm Pool 2 is boot-time-only and never grows past `0xFFF8E79F` during CD, USB-B, or service mode.
2. **Kernel stack worst case:** Paint `0xFFF8E7A0–0xFFF8FC7F` with a canary (`0xA5A5A5A5`) across full stress runs (FLAC + hot_cues + waveform + USB-B + nested IRQs + service update) to measure the true deepest stack pointer.
3. **Relocation mechanics:**
   * Copy routines into `0xFFF8E7A0+` once at payload init (after `rtos_init_objects` finishes, and gated off in service mode!).
   * Stock routines with PC-relative literal pools or `bsr`/`bra` need either rewriting in C/asm compiled for `VMA = 0xFFF8E7A0` (via a dedicated linker section `.onchip_text` in `payload.ld`, loaded from payload SDRAM at init) or pool-fixup. Using a `.onchip_text` linker section copied at init is far cleaner and safer.
   * For `irq7_dspdreq_isr`, check how vector 71 (`0xFFF80000 + 71*4`) or its Pool-2 ISR wrapper stub dispatches to `0x0C076624` so the redirect is clean.

## Verification & Acceptance Criteria

1. **Stack canary check:** Confirm ≥1 KB untouched canary remains between the end of `.onchip_text` and the deepest kernel stack write across all test suites.
2. **Cache model (`scripts/cache/cache_run.py`):**
   * Zero coherency findings.
   * Confirm I-cache misses for `irq7_dspdreq_isr` / `ssi_prepare_pcm_block` (and any other relocated functions) drop to **0**.
   * Confirm no regressions in service-mode rollback (`scripts/test/cdj850_rollback.py`).
3. **Hardware check:** Sustained WAV/MP3/FLAC/Hi-Res playback + heavy browsing/jogging on a physical CDJ-850, plus CD playback if available.
