# CDJ-850 firmware investigation handoff

Updated 10 December 2026. Parent chat `01a25d69-77bd-7401-b788-d8942345b671`.

The investigation covers realistic CDJ-3000X-style features, improvements to existing mods, and measurable firmware optimizations. Use **1.47 as the working baseline**. Julius confirmed 1.47 worked on his decks. **1.48 is the fallback** built with 1.44's single-buffer USB-B link and the quantized CUE change from 1.46.

## What is confirmed

| Finding | Evidence |
| --- | --- |
| The exact working image is available locally | `~/Documents/USBdjLink/firmware/build/cdj850-1.47-experimental-usbb-link/C850MAIN.UPD`. The update passed container checks. SHA-256 `c3742607f80eebba316b3efed2107fe1d2cedb1136809febcf1357fe9b5e8a9c`. A build from the current vendor sources and 1.47 link code reproduced all 468,080 payload bytes and supplied matching symbols. |
| 1.47 disables the hot-cue PCM snapshot cache | The payload ends at `0x0DE72490`, 26,400 bytes past the first of three 150-sector snapshot slots at `0x0DE6BD70`. `hc_cache_budget_ok()` gates ring capture, background decode, and snapshot restore. The in-ring jump and ordinary cue prefill are separate paths. The QEMU baseline probe found cues available and playback active at 23.6 guest seconds, with a zero cache mask and zero captures or precaches. |
| 1.47 can reuse stale waveform amplitudes after a source change | The sector cache key contains track number and frame and is stored per ring slot. In an SH-2A interpreter test using the packaged 1.47 payload, switching from a silent source to loud PCM with the same track/frame/slot values left the first four columns at `0,0,0,0`. Invalidating the keys yielded `15,15,15,15`. Hardware visibility and frequency are open. |
| 1.47 retains double-buffered USB-B pipes | Its receive handler services one packet per FIFO switch, up to eight per poll, and handles one IN packet at a time. In the build notes, 1.45/1.46 crackled on hardware with the more aggressive FIFO handling. On the same emulator fixture, the build notes report 928 guest ms for 1.44's source and 760 guest ms for 1.47 from Load to playback. Hardware latency still needs measurement. |
| 1.47 already includes quantized CUE | With Quantize and a usable rekordbox grid, CUE pressed while paused or holding the jog in VINYL mode takes the LOOP IN quantize path. See the 1.46 and 1.47 build notes. |

Primary source trees are `~/Documents/USBdjLink/firmware/mods/usbb_link` for the link and `~/Documents/USBdjLink/patcher/vendor/mods` for the bundled mods. The emulator and shared annotations live in `~/Documents/cdj-nxs2`. Both checkouts already had local changes when the investigation started.

## What to verify next

1. **Hot-cue cache.** Compare packaged 1.47 with the temporary 144-sector-per-cue candidate on the same long WAV. The proposed change saves 42,624 bytes and gives up 80 ms of audio per slot. With the original payload size, it leaves 16,224 bytes before the new cache base. Record `cache_mask`, `precaches`, `cache_hits`, and `prefills` before and after the distant B cue. Confirm that playback continues past the cached audio. A lasting fix should enforce the combined RAM budget at build time or derive the slot size from the available region. Test the actual experimental build, which includes USBdjLink and hi-res WAV/AIFF.
2. **Waveform cache.** Tie validity to the loaded track or ring generation so source switches, remounts, and refills cannot reuse old amplitudes. Reuse the interpreter reproduction as a regression test. Check a physical deck before estimating how often it occurs.
3. **1.47 cache profile.** Review the report for model warnings before interpreting the per-PC CSV. Match the payload PCs to the byte-identical symbol map and stock PCs to the shared Ghidra project. A fallback 1.48 USB-A WAV playback run reached the title screen and playback in the SCIF1 replay and reported zero model coherency findings. That run supplies fallback evidence only. QEMU counts cache events and guest time. Real USB latency and audio continuity need deck measurements.
4. **USB-B audio and response.** Measure load, distant cue, repeated jog seeks, and sustained playback on two physical decks using the same export over USB-A and USB-B. Retain analog recordings, bridge logs, and per-operation latency. Investigate larger contiguous reads, a bounded deck-side read cache, and the 1 ms transfer-completion poll. A task wake from USB IRQ remains an option pending identification of an IRQ-safe RTOS primitive.

## Read-only follow-up (Claude Code session, 10 December 2026)

This pass reads and attributes existing artifacts only. It runs no new emulator experiments and changes no source tree. Items 1 and 4 above still need runs or decks.

- **1.47 cache run finished cleanly.** `147-report.txt` shows no unmodelled prefetches or exception pushes and zero coherency findings. It records 0.097% I-cache misses, 0.300% cached-read misses, and **7.077% cached-write misses**, compared with 4.076% in the 1.48 WAV run. The run made 23,465 uncached reads and 221,706 uncached writes, against 3.56 M and 3.75 M in the 1.48 WAV run. The workloads differ, so do not compare the totals directly. The cue probe in `baseline147-cue.txt` shows one jump and one prefill with `cache_mask` 0 and no captures, precaches, or hits.
### Cache profile attribution (1.47 run and 1.48 USB-A WAV run)

Script and per-function CSVs: `/private/tmp/claude-501/s/220043848923/scratchpad/profile/` (`aggregate.py`, `1.47_by_function.csv`, `1.48-play_by_function.csv`). Payload PCs use the matching `payload.map`. Stock PCs use nearest-lower `cdj850-annotations.json` symbols, plus four overrides verified by disassembly. These cover the boot LZSS stage-2 copy at `0x0DDEFA20`, an unannotated zero-fill at `0x0C0B92A0`, the payload copy loop at `0x0C1E2800`, and on-chip RAM boot code. Unattributed PCs carry under 0.02% of fetches. The annotated `main_unpacked.bin` hash differs from both patched MAIN images. That is expected for patched pools, but annotated names past the last function (`0x0C13xxxx`) are unreliable.

- **The 7.077% write-miss rate in 1.47 is a boot artifact.** 67.7% of write misses come from the unannotated zero-fill loop at `0x0C0B92B6` (`mov.l r0,@r2+`, end pointer at `*0x0C14F6F8`). It makes 7,353,488 stores, about 29 MB, with one miss per line. The count is identical in both runs, so it is a one-time clear, not playback. Boot LZSS accounts for 12.4% and `memset` for 12.1%. Excluding the zero-fill, the rate is 2.83%. The payload causes 0.23% of write misses. The 1.47 run is mostly boot and idle (`idle_task_state_scan` is 91% of fetches), and its uncached traffic is the one-time payload copy (48%) plus `memset` (43%). Use it for coherency and regressions, not for playback hot spots.
- **The WAV swap is the measured uncached hot spot in 1.48.** `wav_decode_block` makes 2,822,400 uncached reads and the same number of writes, 77.2% of all uncached accesses (79.2% of reads). The annotation's "~5.5 M of each" double-counts. Its loop reads halfwords. `memcpy_block32` moves 705,600 longwords (2.82 MB) through uncached space, while the swap covers 5.64 MB. **This corroborates the 2× swap-overrun reading above.** A one-pass big-endian decode with the correct count would remove most of the remaining 7.3 M uncached accesses.
- **Mod code is a minor cache cost.** In 1.48 the payload accounts for 0.41% of fetches, 9.6% of I-misses, and 12.9% of read misses. Most of those read misses come from the waveform display. `_wf_render_zoomed` causes 2.68% of read misses, and the stock `sector_to_track` it calls per column causes **5.24% of read misses and 1.96% of write-backs**, so its share is mostly the waveform's doing. That supports the "reuse waveform work on the display task" candidate. After the cache-validity fix, look up track and frame once per ring slot rather than once per column per redraw.
- **Stock I-miss leaders** (both runs): `panel_unpack_buttons` about 6%, `kernel_delay_ms` about 5%, `irq_restore_sr` about 5%, `anlz_save` about 4.5%, `wai_flg` 3–4%. These are stock housekeeping with no mod lever. Nothing here suggests a payload layout change.
- **Unknowns.** The entry and target range of the zero-fill. Function sizes, since nearest-lower attribution can misname code at the end of long functions.

### Revised next steps (from this pass)

1. **Hot-cue cache, cheapest step first.** Add a build-time check that the payload ends below `HC_CACHE_BASE`. Then run the item-1 experiment with `147-short`, not `candidate/`. Note that 1.48 is affected too. **Done and committed in `cdj-nxs2` (`71d0180`): the build check is in, the repo is switched to 144 sectors, and an emulator run shows the cache working at 144 (both sections below). Still open: resync the vendor trees, fix the two failing tests that predate this change, (audio identity and latency on a cached jump: done, see "Cached-jump audio and latency").**

### 144-sector emulator run (10 December 2026, after the read-only pass)

- **Flash.** `/private/tmp/cdj850-roadmap-A8DeNi/147-short-flash.bin`. It was built from the temporary `v147/` tree (`HC_CACHE_SECTORS 144u`) with `patcher.patch_update(stock, 'experimental_link', '1.47')` and padded to 4 MiB. The payload it installs is byte-identical to `147-short/payload.bin`: 468,080 bytes ending at `0x0DE72490`, which is 16,224 bytes below the 144-sector `HC_CACHE_BASE` `0x0DE763F0`. Packing took about 3–4 minutes; the earlier Codex attempt had been interrupted during LZSS compression, not failed.
- **Probe.** `cue_probe.py 147-short 147-short-flash.bin 147-short`, run from the `cdj-nxs2` root, with the same `farcues.img` script as `baseline-147`. Output in `147-short-cue.txt`, log in `147-short-qemu.log`.

| Counter | baseline-147 (150) before → after | 147-short (144) before → after |
|---|---|---|
| `cache_mask` | 0 → 0 | **7 → 7** (all three slots) |
| `cache_captures` | 0 → 0 | **3 → 3** |
| `precaches` | 0 → 0 | **2 → 2** |
| `cache_hits` | 0 → 0 | **0 → 1** |
| `prefills` | 0 → 1 | **0 → 0** |
| `jumps` | 0 → 1 | 0 → 1 |
| frame at "after" | 4785 | 4795 |

- **Reading.** At 144 sectors the cache is enabled. All three slots are captured, and the distant B cue (60 s) is served from the snapshot. The jump needs no 180-sector prefill, whereas at 150 it fell back to the prefill path. This confirms the overlap diagnosis: the only difference between the two images is the hot_cues object.
- **Not covered.** Counters only. Nobody checked that the audio played from the snapshot is sample-identical to the ring after the jump, or measured how long the jump takes. The panel log shows no difference (`HOT CUE ON` at line 276 in both). Cue C (82.5 s) was not exercised.

### Cached-jump audio and latency (10 December 2026)

Emulator, `147-short-flash.bin` (144 sectors, cache on) against `147.bin` (150 sectors, cache off, prefill path), same stick (`farcues.img`) and panel script, point hot cue at frame 4500, jump pressed at guest tick 25563 (1 tick = 1 ms). The emulator has no audio dump (SSI DMA is discarded), so the signal is the guest PCM ring `0x0C1E8E5C` read through gdbstub breakpoints on the IRQ7 feeder `0x0C076624` (one 336-byte block per hit, about 1.9 ms) and on DSP stream start/stop `0x0C005B14`/`0x0C005BB6`. A write watchpoint on the read pointer crashes qemu (`cputlb.c` `cpu_pointer_wrap_notreached`).

| | Cache, playing | Prefill, playing | Cache, paused | Prefill, paused |
|---|---|---|---|---|
| First block from the cue | +1 ms | +103 ms | +2 ms | +104 ms |
| Continuous play from the cue | +1 ms | +137 ms (stream restarted) | +2 ms | +157 ms |
| Write minus play sectors at start | 144 | 180 | 144 | 180 |
| `cache_hits` / `prefills` | 1 / 0 | 0 / 1 | 1 / 0 | 0 / 1 |

- **Audio identical and correct.** 1 s (44,100 samples) from the cue: both builds equal the baken WAV samples at frame 4500 (max diff 0, L==R), and cache equals prefill (max diff 0, lag 0). No block was played from at or past the write sector.
- **Prefill path feeds the cue start twice:** it starts at +103 ms in state 6, runs 22 blocks (1,848 samples, about 42 ms), then stops and restarts from the cue at +137 ms. Whether the first pass is audible on hardware is unknown. The cache path has no such restart.
- The press-to-firmware delay itself cannot be read (the mod's key filter clears BEAT 2 from K1 `0x0CE6CA0A`); the 25 ms panel poll phase is the same in all runs, so the between-build difference is the reliable figure.
- **Not covered:** the paused loop cue C that `test_live_hot_cues_with_every_branch_mod` fails at (only a paused point cue was tested); the exact shipped USBdjLink image (differs from `147-short` by the 4-byte ceiling word); real hardware.
- Scripts and data: `/private/tmp/claude-501/s/220043848923/scratchpad/cuejump/` (`probe.py`, `events.py`, `cmp2.py`, `*.pkl`); rerun with `.venv/bin/python events.py s147b b150b` and `cmp2.py` from the `cdj-nxs2` root.

### Pushed and PRs opened (10 December 2026)

Each PR is one commit cherry-picked onto the remote `main` (branch `hot-cues-144` everywhere), so none carries other work:
- cdj-850-emulator (`standalone` remote of `cdj-nxs2`): https://github.com/FruityLemonade/cdj-850-emulator/pull/66 (`29437f2`). On that `main` the full mod set ends at `0x0DE6B488` (44,904 B headroom at 144; it still fit at 150 by 2,280 B).
- USBdjLink: https://github.com/FruityLemonade/USBdjLink/pull/1 (`8353090`); build: 427,920 B, 56,384 B headroom.
- cdj-850-mods: https://github.com/FruityLemonade/cdj-850-mods/pull/17 (`b78c621`); build: 416,180 B, 68,124 B headroom. Merging it fixes the site built from `main`.
- `hires-fast-filter` pushed with `45cb346` (it was already on GitHub; only that commit was new).
- Not pushed: `cdj-nxs2` `cdj400-bringup` (`71d0180` stays local; the PR carries the same change), USBdjLink local `hot-cues-144-cache` (it sits on 13 unpushed `main` commits), `usbb-link-gated-pools` (`8118cd5`; pushing would publish the unpushed `48f3f6b`).

### Beat Jump follow-ups (10 December 2026, uncommitted in `worktrees/beat-jump`, branch `cdj850-beat-jump`, PR #68)

- **Jump size selector.** Hold BEAT SELECT and press BEAT 1/2/4/8 to set the size. Pressing BEAT 8 again steps 16, 32, then back to 8. It is RAM only, and no loop starts (`c850_ui_shift_k1`).
  - An explicit size wins; until one is set, the auto-loop size applies as before.
  - Message `JUMP SIZE n`. Counters `beat_jump_size_sets`, `beat_jump_size`.
  - hot_cues pads and loop_roll's roll start now ignore BEAT n while BEAT SELECT is held.
- **Loop Move.** While a loop plays, BEAT SELECT + SEARCH moves the loop and the playhead by the jump size, keeping the phase inside the loop.
  - It is done directly, under the IRQ mask: stock `0x0C0F01DC(s')` rebuilds the in record (verified through `0x0C7F6498`), then `c850_ring_jump(pos + d*7)`, then both out records A `0x0C7F64B0` and B `0x0C7F64C4`, plus request `0x0C7F64DC` and `0x0C7F6468`.
  - Byte `0x0C7F64E1` selects which out record the feeder uses (0 = A).
  - After the mask, `0x0CE6CA90`, `0x0CE6CA8C` and `0x0CE6D1C0` shift by d, so later BEAT resizes stay right.
  - The new in is rounded to the nearest frame, so moving forward and back returns exactly.
  - Refusals:
    - FAR: the moved loop is not in the ring (no restart for loops).
    - LOOP ON: a roll is active, reverse play, or inconsistent records.
  - Counters `beat_jump_loop_moves`, `_last_loop_in`, `_last_loop_out`; message `LOOP MOVE +-N`.
- **RE (objdump on `extract/cdj850/main_unpacked.bin`, load 0x0C000000; the Ghidra MCP was refusing connections):**
  - During a loop the ring writer holds ~918-1047 sectors ahead (it refills on demand and is capped at 1200), with the behind start constant.
  - `audio_apply_loop_out` runs only on cmd 6/30 and on the seek/start path, never on its own.
  - RELOOP rebuilds the out from `0x0C7F64DC` and seeks to in sector `0x0C7F64A8`.
  - The BEAT-resize reference is CA90, else CA8C, else out A.
- **Far-jump mute: dropped.**
  - The CALL-gap is already digital silence (the stock path, and the emulator's underrun output).
  - In-ring jumps are hard splices; whether they click is a hardware question.
  - The emulator's WAV capture (`-audio wav`, template `tests/test_cdj350.py:134`) could measure it.
- **Tests:**
  - Non-live: 60 passed, 1 failed. The failure, `test_cache_lies_above_every_cdj850_payload`, is expected: the full payload ends at 0x0DE6C4E8, 1,912 bytes past the 150-sector cache base 0x0DE6BD70 but about 40 KB under PR #66's 144-sector base 0x0DE763F0. **So #68 must merge after #66.**
  - Live: 3/3 passed. Loop move fwd 4: in 1772 -> 1913, out 1912 -> 2053 (+141). Back: exact.
- **Unverified:**
  - The quant_loops block loop after a move (it should re-derive from the new records).
  - Audio at the splice on hardware.
  - A BEAT resize after a move (live).

### Live emulator tests (10 December 2026, QEMU; test fixes pushed: #67 `d4cbeaa`, #68 `eba0a71`)

The live tests had never been run for #67/#68 (nothing was missing: toolchain, `flash_cdj850.bin`, baken, pyfatfs and numpy are all present; they were only left out for time). First run: hot cues + waveform on `cdj850-waveform-invalidate` 3 passed, 1 failed; Beat Jump on `cdj850-beat-jump` 1 passed, 2 failed. All failures were test timing, no mod bug found:

- **Hot cues (`test_live_hot_cues_with_every_branch_mod`, also on `main`):** the driver paces by wall-clock sleeps, and the emulated deck runs ~3-10x slower than wall time, varying per run. Two steps failed in turn (first frame after C while paused 50-70 frames late against `late=45`; once the A loop press not yet handled when sampled). The deck always did jump and play. Fix in `worktrees/waveform-invalidate/tests/test_cdj850_hot_cues.py`: a `jumped(d, key)` helper presses and waits for `hot_cues_jumps` to move, used for the A-loop and C-paused steps (the 2.5 s sleep before sampling C is gone). Result: 3 of 3 live passed twice; 30 non-live passed.
- **Beat Jump far jump (`test_live_far_jump_restarts_or_is_refused`):** (1) presses paced by 0.6 s wall with a 100 virtual-ms press overlapped at emulator speed, so two presses merged and the edge was lost; now paced on the deck's 1 ms tick `0x0CE49F54` and a press the deck never saw is repeated. (2) Forward jumps cannot leave the ring in the emulator: the virtual stick refills ~1050 sectors ahead within ~300 guest ms (about 7 MB/s, much faster than a real stick), so six 900-frame jumps all stayed in the ring and the seventh hit the track end (`BJ_WHY_RANGE`). Behind is deterministic: `c850_ring_jump` (`c850_loop_out.c:126`) needs the sector table to still hold the frame, and the writer has overwritten anything more than ~1350 frames back. The driver now jumps forward twice then back: the first back jump stays in the ring, the second leaves it (restart to frame ~613 with hot_cues, `BJ_WHY_FAR` refusal without). Result: 3 of 3 live passed twice; 9 non-live passed.
- **Hardware note:** on a real deck a slower stick may let quick forward jumps outrun the ring, which the emulator cannot reproduce; check far forward jumps on hardware.

### Build check and 144-sector switch in `cdj-nxs2` (committed as `71d0180` on `cdj400-bringup`)

Committed 10 December 2026 as `71d0180` on branch `cdj400-bringup`: `payloadbuild.py`, `hot_cues.c`, the hot_cues README and the two test files, plus only the two hot-cue hunks of `docs/cdj850-modding.md`. The user's other uncommitted work (including the MENU-press line in that doc) stays unstaged. On the staged tree alone, `test_cdj850_payload.py` gives 8 passed, 6 skipped, including the cave test that fails in the full working tree. The USBdjLink vendor copy is still uncommitted, and `vendor/UPSTREAM` still names `7f75171`.

- **Build check.** `hot_cues.c` exports `const u32 payload_ceiling_hot_cues = HC_CACHE_BASE` (4 bytes of `.rodata`). `payloadbuild.check()` reads every `_payload_ceiling_<mod>` word from the image and raises `PayloadError` when `__payload_end` is past it. Example message: "the payload ends at 0x0de6e8e0, 11120 bytes past hot_cues' ceiling 0x0de6bd70". The convention is documented in the `payloadbuild.py` docstring. The unit test is `test_payload_ceiling_symbols_are_enforced` in `tests/test_cdj850_payload.py`.
- **Repo numbers.** The 11 payload folders of the patcher's full set (`bpm_decimals`, `bpm_lock`, `flac`, `hires`, `hot_cues`, `info_order`, `loop_resize`, `loop_roll`, `quant_loops`, `usbb_link`, `waveform`) end at `0x0DE6E8E0`, which is 452,800 bytes. This is smaller than the 1.47 vendored build's 468,080 bytes.
  - At 150 sectors the build fails, 11,120 bytes past the ceiling.
  - At 144 it passes with 31,504 bytes of headroom.
  - Every folder in `payload_mods('cdj850')` together fails to link: the untracked `usbb_ramdisk` work overflows the whole region by 192,256 bytes. Without it, the payload ends at `0x0DE7294C` with 15,012 bytes of headroom at 144.
- **Switched to 144.** The edits cover `HC_CACHE_SECTORS 144u` and its comments in `hot_cues.c`. In `tests/test_cdj850_hot_cues.py`, a new `HC_SECTORS = 144` now drives the cache constants, `hc_bg_want`, the decode stand-in and the slot-count assert; the "divisor 150" tuples are left alone. `mods/hot_cues/README.md` and `docs/cdj850-modding.md` (lines ~408 and ~689) carry the new addresses and sizes. The ceiling is now 484,304 bytes from `0x0DE00020`.
  - Left at 150: the prefill (`HC_PREFILL_MIN 180`) and its ~150-sector ready threshold, which apply only to the cache-miss path.
  - `HC_CACHE_MIN_SECTORS 26` still holds: the cached restore needs more than 25 sectors.
- **Tests.**
  - `test_cdj850_payload.py`: 12 passed, 1 skipped, 1 failed. The failure is `test_cave_reservation_and_room_left` (expects 944, gets 992). It passes on a `git archive HEAD` tree, so it comes from other uncommitted patch work in the tree, not from this change.
  - `test_cdj850_hot_cues.py`: 30 passed, 2 failed in 15 minutes.
    - `test_cache_lies_above_every_cdj850_payload` fails in the link because of the `usbb_ramdisk` overflow above, before it reaches the ceiling assert.
    - `test_live_hot_cues_with_every_branch_mod` passes its cache asserts (`cache_mask` 7, `cache_hits` 1, `prefills` 0 for B), then fails at the paused-C jump step (~:1150). It fails at that step on the HEAD tree as well, so it predates the 144 change. HEAD lacks the `usbb_*` mods, though, so the two runs are not like-for-like.
- **USBdjLink vendor synced (committed as `de7f27d` on new branch `hot-cues-144-cache`, off `main`; `Cargo.lock` left uncommitted).** `patcher/vendor/mods/payloadbuild.py` and `patcher/vendor/mods/hot_cues/cdj850/payload/hot_cues.c` were copied from the `cdj-nxs2` working tree. Both vendor files were identical to `cdj-nxs2` HEAD beforehand, so the vendor diff contains only these changes. `sync_vendor.py` was not used, because it copies the whole working tree, including unrelated uncommitted work and the untracked `usbb_ramdisk`. `vendor/UPSTREAM` still names `7f75171`, so a later `sync_vendor.py` run from a commit that lacks these changes would revert them. Commit them in `cdj-nxs2` first.
  - `patcher/build.py` succeeds. The single Experimental + USB link payload is 468,080 bytes ending at `0x0DE72490`. Its `_payload_ceiling_hot_cues` word reads `0x0DE763F0`, so headroom is 16,224 bytes.
  - No Python tests cover the patcher.
  - Not emulator-run: this exact image. It carries the 4-byte ceiling word, which `147-short` lacked, but it is otherwise the same configuration as the probe run above.
- **Patcher-site worktrees synced (committed: `45cb346` on `hires-fast-filter`, `8118cd5` on `usbb-link-gated-pools`; not pushed).** In `cdj-850-mods` (the `sites/cdj850-patcher` repo), the worktrees `cdj850-emu/worktrees/patcher-hires` (`hires-fast-filter`) and `patcher-usbb-link-pools` (`usbb-link-gated-pools`) had both files identical to the pre-`71d0180` versions; the two files were copied from `cdj-nxs2` `71d0180`. `build.py` passes in both (2 payloads each, byte-identical across the two worktrees): the full build is 416,180 B, ends 0x0DE659D4, 68,124 B below the cache, ceiling word 0x0DE763F0; the build without hot_cues is 377,064 B. `vendor/UPSTREAM` is unchanged (245e117 and 7f75171).
- **Left alone:** the `sites/cdj850-patcher` checkout itself is on `hot-cues-precache`, whose vendor `hot_cues.c` (from 029c102) predates the cache, so there is nothing to change. Other `cdj-850-mods` branches not checked out still vendor 150 (`origin/main`, `hires-diag-build`, `hires-experimental`). `cdj850-emu/worktrees/hires-notes` is a `cdj-nxs2` worktree (`cdj850-hires-fast-filter`) still at 150; it gets the change by merging `71d0180`, not by copying. The `cdj850-emu/.claude/worktrees/*` copies belong to other sessions and were not touched.
2. **Waveform.** Invalidate per slot from a shared `pcm_ring_write` dispatcher. Commit the silent-to-loud interpreter test. Settle 2400 vs 0x961 ring slots first. **Status (10 Dec):** the ring has 2401 slots; per-slot invalidation via a shared `c850_pcm_write` and the regression test are prototyped, PR #67 (see "Waveform sector cache").
3. **WAV.** Confirm the 2× swap span with an emulator write watch on `0x0DFE0000` (expected used extent: 1,280 bytes per 320-frame block). Then prototype a one-pass decode, checked byte-for-byte against stock for 16-bit, 24-bit, mono, and stereo, and for FLAC virtual WAV. **Status (10 Dec):** the 2x swap is confirmed in every format and is waste only (see "WAV decode and byte swap"). The loop limit is halved by the new mod `wav_swap_half` (done, see "WAV decode and byte swap"); next: the one-pass decode.
4. **RAM.** Instrument the FLAC arena peak and stack paint before resizing either region. **Status (10 Dec):** measured. Stack peak 5.4 KB of 16 KB; arena peak = 4,404 + 8·maxblock + 20·seekpoints (see "Static RAM, hot-cue cache budget, and stacks"). No resize made.
5. **Beat Jump.** Prototype it on BEAT SELECT + SEARCH with `c850_ring_jump` and the hot-cue CALL fallback, as sketched above. **Status (10 Dec):** prototyped and passing in the emulator PR #68 (see "Beat Jump and Loop Move building blocks").

### Static RAM, hot-cue cache budget, and stacks (maps and `.su` files, nothing run)

- **Builds under `/private/tmp/cdj850-roadmap-A8DeNi`.** `147-short` is byte-identical to `147-orig` except the hot_cues object, which changes `HC_CACHE_SECTORS` from 150 to 144. Both payloads are 468,080 bytes. **`candidate/` is not hot-cue-only.** It also contains the 1.48-style `usbb_link/link.c` (single-buffer pipes, no 1.45 read-ahead, +8 bytes), which matches `symbols/`. Use `147-short` for the hot-cue comparison. The `HC_CACHE_SECTORS 144u` edit exists only in the temporary `v147/` and `vendor/` copies. The repo copy is still 150. The `symbols/` (1.48) hot_cues object is 150-sector, so **1.48 also overlaps by 26,408 bytes and also runs with the cache disabled.**
- **Arithmetic confirmed** (`hot_cues.c:139-151,209-212`). Slots are 150 × (2352 + 16) = 355,200 bytes each, and the base is `0x0DF6FFF0 − 3 × stride`. 150 sectors gives base `0x0DE6BD70` and 26,400 bytes of overlap. 144 sectors gives base `0x0DE763F0`, a gain of 42,624 bytes of address space (the image size does not change), and leaves 16,224 bytes of headroom. The largest payload that fits is 441,680 bytes with 150 sectors and 484,304 bytes with 144. Each slot then holds 1.92 s. The comment at `:130-138` claiming ">35 KB clear" is out of date. The overlapped range is live `.bss` from `shared_media`, `waveform`, `c850_ui`, and `tempo_sync`, so the runtime gate is the only thing preventing corruption. The comment on `HC_CACHE_MIN_SECTORS` (`:143`) has not been rechecked against 144.
- **No build-time guard** (since added, `cdj-nxs2` commit `71d0180`; see "Build check and 144-sector switch"). `payload.ld` and `payloadbuild.py:343-361` check only against `0x0DF6FFFC`. Nothing references `HC_CACHE_BASE`. Add a linker `ASSERT(__payload_end <= HC_CACHE_BASE)` or a check in `payloadbuild.py`, or derive the sector count from `_payload_end` at runtime. With only 16 KB of headroom, the next feature will cause the same silent failure.
- **`.bss` composition (340,124 bytes in all).** `_arena` takes 262,144 bytes (77%) and `flac_stack` 16,384. The rest: `shared_media` `_edits` 14,464, `_played_ids` 8,192, and `_tagged` 4,096; `wf_slot_key` 9,600 and `wf_slot_level` 2,400; browse `_played` 8,192; FLAC `_pcm` 2,352. Cheaper sources of the missing 26 KB if 150-sector slots must stay: shrink the FLAC arena once its peak is measured, or narrow `wf_slot_key`, which would save about 4.8 KB with a 16-bit generation tag.
- **FLAC arena and stack.** The arena is a bump allocator at `flac/payload/decoder.c:21-27,179-190` that returns NULL when exhausted. The private stack is at `flac_stack.s:35-43`, entered through `firmware.c:80-90`. **No high-water tracking exists for either.** The longest statically known chain is 5,432 bytes (`decoder` → `flac_open` → `drflac_open_with_metadata_private` 4,420 → … → `reload_cache`), leaving about 10.9 KB of margin. Not counted: stock USB read and seek callees reached through a function pointer, libgcc, and interrupts. The build checks only per-frame limits (`patch.py:56-58`, `payloadbuild.py:358`), not the chain. Below the stack sit FLAC `_pcm` and its diagnostics, with no guard word. Before resizing either region, add an arena peak counter and paint the stack with a pattern. Then read both after a sweep of valid files and seek-table variants.
- **Measured in the emulator (10 December 2026; cdj-850-emulator `main` 05f5059, flac mod alone and with 15 payload mods; nothing edited).**
  - **Method:** the stack was painted with `0xA5A5A5A5` at the first `flac_file_classify`. Breakpoints on `allocate`/`flac_open`/`flac_close`, plus polling of the bump offset `_used`. The sweep covered 25 FLAC variants, each loaded, played, scanned with SEARCH, jogged, restarted and played again.
  - **The arena is per file:** `flac_open` calls `flac_close`, which sets `used = 0`. dr_flac makes a single allocation per open and none while seeking or decoding. Peak = `4,404 + 8·maxblock + 20·seekpoints` B (matches every run within 4 B):

    | File | Arena peak |
    |---|---|
    | block 4096, few seek points | 37 KB |
    | block 4608 | 41 KB |
    | block 192 | 6 KB |
    | 8,000 seek points | 197 KB |

    Sample rate, bit depth, LPC order, noise, and PICTURE/VORBIS_COMMENT/PADDING blocks (up to 8 MB / 900 KB / 1 MB) add nothing.
  - **Where it fails:** more than about 11,200 seek points (about 10,700 at block 4608) fails the open cleanly: `allocate` returns NULL and nothing is corrupted. Blocks above 4608 are rejected before any allocation.
  - **Stack:** at most 5,388 B of 16,384. Plain files reach 4,760 B, big metadata 5,192 B, and the worst combination (48k/24, LPC 32, block 4608, 4,000 seek points, 2 MB picture, 900 KB comment) 5,388 B, close to the static 5,432 B. The deepest painted word was never touched. The 15-mod build gives the same figures.
  - **Interrupts run on the private stack:** SR `0x40000001` at decoder entry, and many ISR entries had r15 inside `flac_stack`, the deepest at 4,548 B from the top. Their frames are included in the painted figures, but the ISR chain on top of the worst decode point was not isolated. The handler addresses came from the vector table at VBR `0xFFF80000` and were not confirmed to be the OS ISR entries. `_pcm` sits directly below the stack with no guard word.
  - **Recommendation:** keep the 16 KB stack (about 3× the measured worst case, including interrupts). The arena can shrink if very dense seek tables are given up: 64 KiB covers about 1,300 seek points at block 4608 (1,500 at 4096), and 128 KiB about 4,400. The `flac` CLI's default seek table (one point every 10 s) is far below either. A failed allocation only rejects the file. Optionally add a guard word below `flac_stack`.
  - **Not run:** variable block size (flac 1.4.2 cannot produce it), rekordbox-export sticks, and rates other than 44.1/48 kHz (rejected by design).
  - **Scripts and data:** `/private/tmp/claude-501/s/220043848923/scratchpad/ram/` (`ramprobe.py`, `isr.py`, `gen.py`, `logs/table.txt`).

- **Other stacks.** The largest frames outside the private stack are `usbb_link_display` 188, `info_order_pass` 140, `usbb_phase_tx` 132, `usbb_link_poll` 128, and `wf_render_zoomed` 120 bytes. All 319 functions have static frames.

### Beat Jump and Loop Move building blocks (static reading, no Beat Jump code exists yet)

Paths are relative to `USBdjLink/patcher/vendor/mods`. The usbb_link payload is identical in `firmware/mods/usbb_link`.

- **Seek primitive.** `c850_ring_jump(target_block)` (`payload/common/c850_loop_out.c:126-149`) is block-precise (84 samples, 7 blocks per frame). It accepts a target ahead when `ahead+2 <= (write-read) mod 2400`, or behind by up to 1000 sectors, once the sector table confirms the frame. It writes `PCM_READ_PTR` and `RING_READ_INDEX` and clears loop segments. It is IRQ-safe and is already used by Beat Sync (`usbb_link/.../tempo_sync.c:305-345`), quant_loops wraps (`quant_loops.c:759,774`), and loop_roll and slip (`loop_roll.c:180-190,374-398`). When the target is outside the ring it returns 0. Beat Sync then retries every tick with no timeout and never refills. The only fallback that refills is the hot-cue CALL path: `hc_jump` (`hot_cues.c:1147-1185`) restarts the ring with a 180-sector (2.4 s) prefill instead of the stock 400.
- **Grid math already exists.** The resident window holds 1000 beats of `{beat_in_bar, BPM*100, time_ms}` at `0x0C9D2578` (`c850.h:233-241`). The mods never page it. Beyond the window they extrapolate with one BPM or return `QL_AWAY`. Available helpers: `quant_loops_beat_at_or_before` (`:179-200`), `quant_loops_beat_ms_after` (`:268-274`), `quant_loops_grid_ms` (1/16-beat points, `:277-284`), `QL_BLK(ms)` (`:329`), and the variable-tempo-aware `pm_grid_clock` and `usbb_grid_snap_delta` (`phase_meter.c:149-225`). The trust gate `quant_loops_grid_ok` (`:302-319`) applies here too.
- **Loop endpoints.** No mod moves both. loop_resize moves only the OUT point, through stock `0x0C0E5390` or `c850_resize_req` (`c850_loop_out.c:42-65`). LOOP IN moves only the IN point. Both are written together only at creation: `quant_loops_auto_in` and `auto_send` (`:974-1055`) and `hot_cues_select`. The block loop is re-armed through `qb_set` and `qb_arm` (`:650-703`).
- **Free controls.** BEAT 1/2/4/8 are owned by hot-cue mode and roll. CALL `<` `>` are redirected by loop_resize inside a loop and by hot_cues after a hot-cue jump. No mod consumes BEAT SELECT + SEARCH, TRACK, or CUE, or TIME MODE, DELETE, or VINYL. Feedback can use `c850_ui_flash` (40 characters, 1.5 s, `c850_ui.c:542-560`).
- **Recommended shape (orchestrator judgement).**
  - Map Beat Jump to **BEAT SELECT + SEARCH `<<` / `>>`**. The direction matches and nothing else owns those combos.
  - Use the current auto-beat-loop size (`AUTO_LOOP_BEATS`) as the jump size and flash it. This avoids a new size selector.
  - Compute the target as the grid position ± N beats with the same fractional offset. Use per-beat times, not N × the current BPM. Seek with `c850_ring_jump`.
  - On a miss, fall back to the hot-cue CALL restart with its 180-sector prefill instead of retrying silently.
  - Refuse while the grid is untrusted or the target is outside the resident window until paging cost is measured.
  - Loop Move uses the same keys while `LOOP_ACTIVE`. It shifts both endpoints with one cmd-6 send, following `quant_loops_auto_send`, then calls `qb_set`.
- **Gaps.** The audio-task loop functions `0x0C009E5A` and `0x0C0F01DC` are known only from the docs. The cost of `c850_grid_page_window` and its callers are unknown. Hardware should settle whether the stock panel is a VFD or a dot matrix. The firmware writes a 100×27 dot-matrix text model (`cdj850-modding.md` §7).

**Prototype (10 December 2026, PR https://github.com/FruityLemonade/cdj-850-emulator/pull/68, commit `e0da151` from `cdj850-emu/worktrees/beat-jump`, branch `cdj850-beat-jump` off cdj-850-emulator `main` 05f5059).**
- **New mod `mods/beat_jump`** (`mod.conf`, `cdj850/patch.py`, `cdj850/payload/beat_jump.c`, 263 lines, plus a README). It has its own grid reads and trust gate (the same proof as `quant_loops_grid_ok`, without the quantize switch).
- **Patches:** it shares pool words `0x0C0ED038` (`c850_ui_keys`) and `0x0C0EC838` (`c850_ui_tick`), and hooks `display_stage_bpm` for its flash messages. That hook adds one 16-byte trampoline, so `test_cdj850_payload.py` now expects a 960-byte cave with 156 bytes free.
- **Keys:** BEAT SELECT + SEARCH `<<`/`>>`. The stock handlers don't see SEARCH or BEAT SELECT until release, and the BEAT SELECT fraction toggle is undone. The jump itself runs on the UI tick, in player context.
- **Jump size:** the last-used auto beat-loop size (from `0x0C1E1088`, else `0x0CE6D155`), remembered by the mod because a CALL restart clears both. The default is 4. Whole beats only.
- **Target:** grid beat i±N, keeping the fractional position within the beat, using per-beat times. The window is not paged.
- **Seek:** `c850_ring_jump` first. If that misses, the new `hot_cues_goto(frame)` in `hot_cues.c` (36 lines; builds a synthetic point cue and takes the CALL restart with its 180-sector prefill). Without hot_cues the press is refused with `FAR`.
- **Refusals**, each with a flash message: `PLAY ONLY`, `LOOP ON`, `NO GRID`, `OUT OF GRID`, `FAR`. In CD mode the keys pass through to stock.
- **Size:** +1,632 B on the full mod set, which then ends at `0x0DE6BC18`, 43,000 B below the 144-sector ceiling.
- **Tests:** `tests/test_cdj850_beat_jump.py` has 12 tests, all passing. They cover static checks, an interpreter check against a Python reference on constant, 127.96 BPM and variable-tempo grids, and three live tests. The quant_loops and payload non-live suites still pass (23 passed, 1 skipped).
- **Live results (128 BPM):**

  | Press | Measured | Expected |
  |---|---|---|
  | `>>` 4 beats | +140.6 frames | 140.6 |
  | `<<` 4 beats | −140.7 frames | 140.6 |
  | `<<` 2 beats | −70.3 frames | 70.3 |

  - Phase is kept to within 2.5 blocks.
  - SEARCH alone still scans.
  - With a loop active or the deck paused, the press is refused.
  - A far jump at 40 BPM restarts at the exact target frame through `hot_cues_goto`; without hot_cues it is refused with `FAR`.
- **Open:**
  - The fallback lands on the right frame but not the right block, and leaves an audible refill gap (not timed).
  - Sizes under one beat are not reachable, and there is no size selector beyond starting a loop.
  - A jump near the track end is checked only against the track length.
  - No Loop Move.
  - The `hot_cues.c` addition must be rebased on PR #66.
  - The hot_cues live tests have not been run.
  - Untested on hardware.

### Waveform sector cache (`patcher/vendor/mods/waveform/cdj850/payload/waveform.c`, byte-identical to the 1.47 snapshot in `v147/`)

- **Structure.** `wf_slot_level[2400]` and `wf_slot_key[2400]` are defined at `:446-447`. The key at `:525` is `0x80000000 | (track & 0x7FF) << 20 | (frame & 0xFFFFF)`. It contains no source and no generation. `track` comes from stock `sector_to_track` `0x0C00586C`, not from `info_track`. The lookup is at `:528-529`. The only write is at `:532-533`, and its only caller is `wf_render_zoomed` at `:696`. Silence is cached as a valid level 0 (`:518-519`).
- **No invalidation site exists.** Entries are cleared only by BSS zero-init. `wf_adapt_reset` (`:595-603`) runs on a source or INFO-track change but leaves the slot cache intact. Adaptation state `wf_pcm_peak` and `wf_pcm_active` is then fed from stale cached levels (`:702-705`). That matches the interpreter result exactly. Two smaller risks are inferred: a slot scanned while its data is partly rewritten is cached as final, and 11-bit track and 20-bit frame fields can alias.
- **Hooks the fix can use.** `pcm_ring_write` `0x0C0EFB9A` is already redirected by hot_cues through pool `0x0C0C056C`. `pcm_ring_set_sector` is also redirected (pool `0x0C0BF818`), as is `player_tick_usb_playback` (pool `0x0C014E90`). `player_track_load` `0x0C0D7ED6` ends through pool `0x0C0D8320`, which `loop_load_reset` already redirects. The ANLZ mount hook `usb_anlz_mount` (pool `0x0C0C11E8`) is already registered by waveform. A generation pattern exists in `browse/cdj850/payload/browse.c:19-36,94-113`. No stock global counts loads, source changes, mounts, or refills.
- **Recommended fix (orchestrator judgement).** Invalidate `wf_slot_key[slot]` wherever a ring slot is written. That ties validity to ring content and covers source switches, remounts, refills, and SEARCH restarts with one rule. The cleanest route is a shared `pcm_ring_write` dispatcher in `common`, because hot_cues already owns that pool entry. Also clear the whole table in `wf_adapt_reset` as a cheap backstop. Track and source keys alone would miss a refill of the same track and frame with different data.
- **Regression test.** The silent-to-loud reproduction is not in any committed test, and no repro script was found on disk. Add it to `cdj-nxs2/tests/test_cdj850_waveform.py`, next to `test_interpreter_quiet_master_adaptation_and_zero_tx` (`:590-650`). That file builds from the older `cdj-nxs2/mods` copy, so point it at the vendor tree or sync first.
- **Same class elsewhere.** `hot_cues` `hc_cache` is keyed by path hash and loaded track, with no source or generation. Two USB sources with the same path and track would not invalidate it (inferred, low risk). `info_order` `io_orig_track[3]` is in the same class but only affects text. Not examined: `quant_loops`, `loop_roll`, and the hires `hb_*` arrays.
- **Unknowns.** The values `active_source_index` (`0x0CE6D252`) takes for USB-A, USB-B, and disc, and whether USB-A and USB-B share one. Who writes it. The bodies of `sector_to_track` and `player_track_load`. The `pcm_ring_write` annotation says 0x961 slots, while `c850.h` says 2400 (0x960). Resolve that before writing a slot-indexed invalidation.

**Prototype fix (10 December 2026, PR https://github.com/FruityLemonade/cdj-850-emulator/pull/67, commit `c60c604` from `cdj850-emu/worktrees/waveform-invalidate`, branch `cdj850-waveform-invalidate` off cdj-850-emulator `main` 05f5059).**
- **Correction (10 Dec, ring audit, PR https://github.com/FruityLemonade/cdj-850-emulator/pull/70, commit `8100cbd`):** the logical ring is 2400 slots (feeder, indices, sector table, job counter and distance helpers are all mod 2400; the helpers' "+2401" form is an inclusive count). Only the writer's private counter reaches 2400, and in the emulator stock never writes slot 2400: the job layer stops a decode job at the ring end, so the counter only reads 2400 until the next `set_sector(0)`. All audited mods use 2400 and stay in range; no fix needed. The paragraph below is the earlier reading.
- **Slot count settled: the ring has 2401 slots (0x961).** Stock `pcm_ring_write` keeps its write slot in u16 `0x0CE6DB94` and its frame position in u32 `0x0CE6DB90`. After 588 frames it does `add #1; cmp/gt 2400; … mov #0`, so slot 2400 is used and the wrap comes after it. The ring end `0x0C74BC0C` is still below the sector records `0x0C750C3C`. Stock's own distance helpers mix 2400 and 2401. `C850_PCM_RING_SLOTS = 2400` in `c850.h` is what the mods wrap on (hot_cues, loop_out, waveform); this was left as is. **Open:** check whether any mod's ring arithmetic (for example `c850_ring_jump`'s `(write-read) mod 2400`) goes wrong around slot 2400. This finding is from disassembly only, not checked in the emulator.
- **Shared dispatcher:** `mods/payload/common/c850_pcm.c` `c850_pcm_write` now owns pool `0x0C0C056C`. It reads the write slot and position, calls `hot_cues_pcm_write`, then calls `waveform_ring_changed(slot, count)` for every slot the write touched. Both hooks are weak, so either mod works alone. hot_cues' cache restore (a memcpy into the ring) calls `c850_pcm_ring_changed` itself.
- **Waveform changes:** invalidation clears the touched slot keys and bumps a generation counter, and `wf_adapt_reset` clears the whole table as a backstop. A scan that overlaps an invalidation is not cached. The orchestrator moved the generation check to after the store, which closes a preemption window between the check and the store.
- **Tests:**
  - New test `test_interpreter_refilled_ring_slot_is_rescanned_not_stale` (refill, wrap across 2399/2400/0, and track change). It fails on the old code (`assert 0 >= 13`) and passes with the fix.
  - waveform and payload suites: 22 passed, 1 skipped. hot_cues non-live: 30 passed. `check_main_image` passes for waveform alone, hot_cues alone, and both.
  - Not run: the live hot-cue test.
- **Size:** waveform +332 B, hot_cues +132 B, both together +300 B.
- **Not covered:** ring writers other than `pcm_ring_write` (for example the disc path). A disc refill of the same track and frame could still show a stale level; source and track changes are covered by the backstop.
- **`active_source_index` `0x0CE6D252`:** 0 = disc, 2 = USB (one USB port on the CDJ-850). Writers found: `0x0C0DC4C8` and `0x0C0EEFE8` (values from callers, not traced), and `0x0C0EF128` (stores 5, meaning unknown).

### WAV decode and byte swap (stock MAIN 1.13 addresses, read in Ghidra)

- **Chain.** The `mp3ActTask` job (around `0x0C0BEC00`) calls `usb_decode_fill` `0x0C0BF6BA`, which calls `usb_decoder_read` `0x0C058C80`. Codec 5 goes to `wav_decode_block` `0x0C058CEA`. The source arrives through `usb_audio_buffered_read` `0x0C05825A`, an 8 KB cached SDRAM window. `usb_audio_read_retry` `0x0C0583AA` fills it by DMA after `usb_dma_start` `0x0C019006` calls `ocache_purge_range` `0x0C0FB97E`.
- **Copy and swap.** 16-bit PCM is copied with `memcpy_block32` `0x0C1105D4`. Mono is duplicated to stereo. 24-bit keeps bytes 1 and 2, so it becomes 16-bit. The Ghidra decompile names the wrong bytes there, so read the disassembly at `0x0C0590C0`. The swap loop at `0x0C0590F6`–`0x0C05910A` does `movu.w`, `(w>>8)|(w<<8)`, then `mov.w`. It writes `0x2DFE0000`, the uncached mirror of `usb_pcm_decode_buf` `0x0DFE0000`.
- **Consumers.** `pcm_rate_copy` `0x0C0F95E6` copies at 44.1 kHz and resamples otherwise. `pcm_ring_write` `0x0C0EFB9A` fills the cached big-endian stereo ring at `0x0C1E8E5C`. `ssi_prepare_pcm_block` `0x0C076474` builds blocks in on-chip RAM for DMAC to SSI. **No DMA reads `0x0DFE0000`.** The swap only converts the little-endian file into CPU-native big-endian. The uncached alias is not required for coherency.
- **Probable overrun (inferred, not run).** The swap count at `0x0C0590DC` is `(bytes*16/bits)*2/channels`, which is twice the halfwords produced in every format. The 2,560-byte used extent in the annotations is exactly twice the 1,280-byte (320-frame) block. If confirmed, half of the swap traffic is waste.
- **Precedent.** The MP3 output stage `0x0C140B0C` already packs final-order 16-bit pairs straight into `0x2DFE0000`.
- **Mods.** hires decimates in place in that buffer at `hires.c:242-252`, downstream of the swap. At 96 kHz this probably adds uncached traffic. FLAC feeds little-endian PCM through pool `0x0C0585F4` into the same window (`flac/payload/firmware.c:196-285`), so the stock swap also handles FLAC. The FLAC decoder supports only 44.1/48 kHz stereo and truncates 24-bit audio to its top 16 bits (`decoder.c:255-300`).
- **Implication.** A one-pass decode that reads the cached window and writes big-endian halfwords once would reduce uncached accesses from about three per sample to one (inferred). If hires decimation stays, it needs a different destination. Verify the overrun first. An emulator write-range watch on `0x0DFE0000` would settle it. Open gaps: the 24-bit stereo branch is not disassembled, and the destination of `pcm_rate_copy` at `r15+0x10` is unresolved.

**Measured in the emulator (10 December 2026): the 2x swap is confirmed, and it is waste, not corruption.**
- `wav_decode_block` is `FUN_0C058FF2`. At the loop (entry `0x0C0590F2`, exit `0x0C05910C`) the limit is `r7 = ((r1*16)/r11)*2/r13`, where `r1` = `[r15+4]` holds the bytes produced, `r11` the bits and `r13` the channels. `r7` is therefore the count of output **bytes**, but the loop (`mov.w r0,@r5+` at `0x0C059106`) uses it as a **halfword** count.
- The figures are the same in every format: 16-bit stereo/mono, 24-bit stereo/mono, and FLAC virtual WAV (16-bit stereo). Each 320-frame block produces 1,280 B, the swap runs 1,280 halfwords and writes 2,560 B, and `pcm_rate_copy` consumes 1,280 B (`r7` = 0x280 halfwords, source `0x2DFE0000`, destination the cached 1,280-byte buffer `0x0CE541BC`, which is also the `r15+0x10` word). `pcm_ring_write` then copies 0x140 frames from `0x0CE541BC` into the ring.
- A sentinel fill of `0x0DFE0000..0x0DFE4000` confirmed the layout in all 20 sampled blocks:
  - bytes 0..1279 equal the source samples (for 24-bit, bytes 1-2 of each sample; mono is duplicated to stereo);
  - bytes 1280..2559 are the sentinel, byte-swapped;
  - everything past 2560 is untouched.
- The buffer is 128 KB (`0x0DFE0000..0x0E000000`, the top of SDRAM). Only the USB decode-fill path references it (literals at `0x0C0BF81C` and `0x0C0BFA48`). The MP3 path uses up to 0x1200 B of it, but never while WAV is playing. The waste is 1,280 uncached halfword loads and 1,280 uncached stores per block. The annotation's WAV "used extent" (`..0x0DFE09FF`) is the write extent. The real used extent is `..0x0DFE04FF`.
- The 24-bit stereo branch is confirmed (`0x0C0590C2..0x0C0590DA`, keeps bytes 1-2). Not run: sample rates other than 44.1 kHz (the resample branch from `0x0C0F96AA`), and 24-bit FLAC (its virtual WAV is always 16-bit).
- **Cheapest fix: done (10 Dec), PR https://github.com/FruityLemonade/cdj-850-emulator/pull/69, commit `92c8569` from `cdj850-emu/worktrees/wav-swap-half`, branch `cdj850-wav-swap-half` off cdj-850-emulator `main` 05f5059.** New mod `mods/wav_swap_half` (`mod.conf`, `cdj850/patch.py`, README, `tests/test_cdj850_wav_swap_half.py`). It is a mod of its own because this is stock behaviour that neither `hires` nor `flac` touches (they only hook the pool words around it), and it needs no payload or loader.
  - **The change is two bytes:** one `DataPatch` rewrites the halfword at `0x0C0590EE`, `shll r7` (`0x4700`), to `nop` (`0x0009`). The limit becomes `((r1*16)/r11)/r13`, which is exactly `frames*2` halfwords (the division is exact for every frame count). Nothing else in MAIN changes; the site is outside the boot-critical closure.
  - **Interpreter:** the real stock and patched bytes of `0x0C0590DC..0x0C05910C` run on `tests/sh2a.py` for 16/24-bit × mono/stereo × 320, 319, 100, 7 and 1 frames. Stock loops `4·frames` halfwords, patched `2·frames`, same swapped output, the rest of the buffer untouched.
  - **Emulator (gdbstub, sentinel fill, first 6 blocks, decoded from the first block):** 16/24-bit × mono/stereo WAV, a FLAC virtual WAV and a 48 kHz WAV. At 44.1 kHz the limit goes 1,280 → 640 and the swap writes exactly 1,280 B (stock 2,560 B). At 48 kHz (160-frame blocks) it goes 640 → 320 and 640 B are written (stock 1,280 B). The swapped PCM is the file's own samples, and the block `pcm_ring_write` receives is byte-identical to stock in every case.
  - **Run:** `tests/test_cdj850_wav_swap_half.py` (24 static and interpreter tests, 6 live; a live case takes 2 to 4 minutes, e.g. `-k "live and 24m"`). The mod is off by default; nothing has run on hardware.
  - **Next:** the one-pass decode (cached window → big-endian halfwords, written once) can build on this. `hires` decimates in place in the same buffer and would need another destination.
- Scripts and data: `/private/tmp/claude-501/s/220043848923/scratchpad/wav/` (`wavprobe.py`, `verify.py`, `analyze.py`, `build_sticks.py`, `*.pkl`).

## Feature candidates

These are proposals from the current investigation. Implementation and hardware qualification remain open.

| Priority | Candidate | Starting point |
| --- | --- | --- |
| High | Beat Jump and Loop Move | Reuse the rekordbox grid and the existing in-ring seek used by Beat Sync. Start with a few selectable jump sizes, preserve fractional phase on variable grids, and define the refill behavior for an unbuffered destination. Add moving both loop endpoints after the normal jump works. |
| High | Gate Cue and Smart Cue | Build on A–C after restoring reliable distant cueing. Gate Cue needs a release action with defined behavior while a cue is loading. Smart Cue can make the triggered point the current CUE target. Banked cue slots also need explicit controls and a RAM budget. |
| High | Track Filter and beat countdown | The browser already sorts by BPM/key and marks played tracks. Add BPM range and compatible-key filters first. Use the existing grid and saved points for a compact bars/beats countdown on the VFD. |
| Medium | Active Loops and better waveform markers | Reuse memory-loop records and existing loop activation. Establish how to read and persist the active flag in compatible rekordbox analysis. Cue and phrase markers need to fit the 100-column VFD and share it with the loop and phase displays. |
| Medium | Mixed-deck link and media compatibility | The bridge already offers shared USB-B media, two-deck phase/tempo/beat sync, and some Pro DJ Link functions. Follow the [USBdjLink integration notes](../../USBdjLink/docs/pro-dj-link-integration.md) for what has run on loopback and what still needs a physical LAN deck. Native exFAT code exists in the vendor tree outside the 1.47 preset. USB-B already presents supported host volumes as FAT32. OneLibrary translation is a possible bridge feature. |

Modern behavior references include the [CDJ-3000X Beat Jump and Loop Move manual](https://downloads.support.alphatheta.com/manuals/dj-players/CDJ-3000X/html/en/000_CDJ-3000X_IM_01_EN_DRI1956-A_en/Beat_Jump_Loop_Move/Beat_Jump_Loop_Move.htm), [Hot Cue and Gate Cue manual](https://downloads.support.alphatheta.com/manuals/dj-players/CDJ-3000X/html/en/000_CDJ-3000X_IM_01_EN_DRI1956-A_en/Hot_Cue_Gate_Cue/Hot_Cue_Gate_Cue.htm), and [Track Filter manual](https://downloads.support.alphatheta.com/manuals/dj-players/CDJ-3000X/html/en/000_CDJ-3000X_IM_01_EN_DRI1956-A_en/Track_selection/Track_selection.htm). The stock panel has a narrow monochrome VFD and the two USB ports share a switched controller. See the [service manual digest](cdj850-service-manual.md).

## Performance candidates

- **Reduce uncached WAV traffic.** Ghidra confirms the WAV path copies or unpacks PCM, then swaps each sample in the uncached output buffer. The earlier stock profile attributes 79% of uncached accesses in its WAV workload to the in-place swap. Try decoding directly to the required byte order in one pass. Compare PCM byte for byte with stock for stereo, mono, and 16-/24-bit cases. Verify FLAC's virtual WAV and hi-res fallback paths independently. The [SH7263 cache model notes](cdj850-cache-model.md) document the workload and model limits.
- **Reuse waveform work on the display task.** After correcting cache validity, profile repeated ring metadata lookups and equal-position redraws. Consider refreshing the display only when the playhead, waveform availability, visible markers, or a control change requires it.
- **Measure static RAM use.** The 1.48 fallback symbol map showed a 256 KiB FLAC decoder arena and a 16 KiB private stack. Measure actual peak allocation across valid files and seek-table variants before resizing either. The smaller hot-cue slots are a narrower initial experiment.

## Local evidence and resume points

Temporary artifacts live under `/private/tmp/cdj850-roadmap-A8DeNi`. Keep the packaged updates in USBdjLink as the reproducible inputs if macOS clears the temporary directory.

| File in that directory | Role |
| --- | --- |
| `147.bin`, `147.payload`, `147-orig/payload.map` | Packaged 1.47 flash padded to 4 MiB for QEMU, uncompressed mod payload, and symbols rebuilt from matching sources. |
| `147-short/payload.map`, `cue_probe.py`, `farcues.img` | Candidate symbols, counter probe, and synthetic 128 BPM WAV export with cue B at 60 s and C at 82.5 s. |
| `baseline147-cue.txt`, `baseline-147-qemu.log` | Baseline cue counters and panel log for the packaged image. |
| `panel147.capture`, `147-report.txt`, `147-profile.csv` | 1.47 panel and cache run. The report and CSV are written when QEMU exits. See the parent chat for current status. |
| `panel.capture`, `play-report.txt`, `play-profile.csv` | 1.48 fallback USB-A WAV workload. The report contains 0.111% I-cache misses, 0.351% operand read misses, and zero coherency findings. |

Use the [modding reference](cdj850-modding.md) and the [shared annotation bundle](../scripts/ghidra/cdj850-annotations.json) when carrying verified firmware behavior into the implementation. Keep the notes above current as tests finish, including the exact build, workload, result, and remaining hardware check.
