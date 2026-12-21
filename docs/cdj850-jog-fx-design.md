# CDJ-850 jog effects (JET, WAH, BUBBLE, TRANS, ROLL) from the CDJ-400

Status: **partly implemented.** `mods/jog_fx` ([README](../mods/jog_fx/README.md)) has FX mode,
JET, WAH, BUBBLE, TRANS, ROLL, HOLD and the jog wrapper, tested in the emulator
(`tests/test_cdj850_jog_fx.py`), with the BEAT LEDs. Target: CDJ-850 MAIN 1.13. TRANS and ROLL were worked out separately (cdj-850-emulator [#82](https://github.com/FruityLemonade/cdj-850-emulator/pull/82), now on its `main`); TRANS runs
the CDJ-400's free clock.
Tags: **[static]** read from the firmware, **[bench]** measured with the emulator's DSP core
run standalone (`scripts/dsp/fx_harness.c` in cdj-850-emulator, from [#81](https://github.com/FruityLemonade/cdj-850-emulator/pull/81)), **[emulator]** heard in
the full CDJ-850 emulator, **[todo]** still to check.

### Resolved findings
- **The jog wrapper's pre-checks [static].**
  - `FUN_0C0D60BC` (now `panel_rx_frame_unpack`) checks no checksum. Its first call,
    `0x0C102B22`, only scans 41 test-mode flags at `0x0CEE3CF8`. The ISR checks the checksum: it
    copies a frame into `0x0CE6C960` only after the sum8ec checksum and the frame type matched
    (`0x0C0FA1DE`). So an edited frame needs no new checksum.
  - The SCIF1 ISR (`txi1_panel_isr`, `0x0C0FA13C`) can rewrite the raw frame at any time, also
    between the mod's edit and the stock copy.
  - The unpacker reads the raw frame once, at `0x0C0D610E`, through the pool word `0x0C0D62EC`,
    which nothing else reads. `FUN_0C0D60BC` has no caller but pool `0x0C0ED24C`.
  - So `jog_fx_unpack` copies the raw frame with IRQs masked, edits the copy, points `0x0C0D62EC`
    at it for the call, and puts the word back. The image keeps the stock word, so the service-mode
    gate (stock unpacker, no wrapper) still reads the live frame.
  - Both pool words are outside the boot-critical closure, and the patcher accepts the redirect.
- **The mod plays them [emulator].** `mods/jog_fx` on the `cdj850` machine, VINYL jog mode, a
  FAT16 test track:
  - BEAT SELECT + VINYL arms FX mode without changing the jog mode, and BEAT 1 selects BUBBLE
    (no stock beat loop starts).
  - The first build took the depth from touched turns in VINYL mode too (a touched 240-count turn
    gave `0x8978`, BUBBLE depth 120, with the track playing on). It now follows the CDJ-400's two
    modes (see What the CDJ-400 does): holding the top gives BUBBLE `0x09E0` with the stock brake
    (0 play frames in 943 ms), and the release ends it.
  - WAH in VINYL mode is `0x0A95` held and `0x0A80` on HOLD after the release.
  - In CDJ mode a touched 200-count turn with JET gives `0x0164` (depth 100), which decays to 0
    after the release.
- **The DSP already has the effects [static + bench].** The CDJ-850 and CDJ-400 DSP56371
  programs share the SHI command parser and the whole renderer (CDJ-850 seg 4 `P:$44F..$E3F`;
  segment 3 tables byte-identical). With the effect bits set, the CDJ-850 program's output
  matches the CDJ-400 program's sample for sample for JET, WAH and BUBBLE, at every depth tried.
  No DSP patch is needed.
- **The control word [static].** SHI word 0 bits 15:0 (the CDJ-400's `0x311188B0`, the
  CDJ-850's `dsp_shi_word0_flags` `0x0CE6C938`):

  | Bits | Meaning |
  | --- | --- |
  | 15 | HOLD (stock) |
  | 14 | with bit 11 and bits 9:8 = 0: mute (the TRANS gate) |
  | 13 | masked off by both packers |
  | 12 | sign: jog turned backwards |
  | 11 | variant: with effect 1 gives BUBBLE (CDJ-400 VINYL mode) |
  | 10 | reverse (stock) |
  | 9:8 | effect: 1 JET, 2 WAH, 3 ROLL (speeds up a MAIN loop, see ROLL) |
  | 7:0 | depth, the absolute value of the signed jog accumulator |

  `docs/cdj850-modding.md` §6 calls bits 11, 9 and 8 "mode bits"; update it with this table.
- **MAIN passes the bits through [static].** `dsp_build_runtime_shi_command` (`0x0C005D54`)
  copies `0x0CE6C938 & ~0x2000` into word 0. The only writer, `player_compute_dsp_speed_and_hold`
  (`0x0C0D59B8`), does a read-modify-write of bits 15 and 10 only (`0x0C0D59EA..0x0C0D5B56`). So
  bits a mod puts there survive the player tick.
- **Depth 0 is not transparent [bench].** With an effect selected at depth 0, the output
  differs from clean by −31 dB (WAH) to −39 dB (BUBBLE). So clear bits 12:8 and 7:0
  whenever the depth is 0, as the CDJ-400 does (`andl #0xA400`, `0x310670A6`).
- **The sign matters [bench].** At depth 0x80, negative WAH comes out 5.7 dB louder than
  positive (JET's level is the same either way). So turning the jog backwards gives a different
  sound, as on the CDJ-400.
- **DSP headroom [bench].** Every effect needs at least about 768 DSP instructions per ESAI slot. The
  emulator gives the CDJ-850 1024, and a real DSP56371 at 180 MHz has about 2000. So effects plus
  Master Tempo fit. (The CDJ-400 board's 384 starves the DSP as soon as an effect is on; that
  is an emulator setting, tracked separately.)
- **The full CDJ-850 emulator plays them [emulator].** Stock MAIN 1.13 on the `cdj850` machine
  (`-icount shift=2,sleep=off`, audio to a `wav` backend, `fx_slot_budget` 2048), a generated
  120 BPM test track (kick, 220/330 Hz chord, light noise) from a FAT16 stick, loaded and
  playing. Word 0 was set over the gdb stub, 3 s per setting; stock MAIN kept the
  bits, as the read-modify-write above predicts. Against the clean segments:

  | Effect | Word 0 | Measured |
  | --- | --- | --- |
  | JET | `0x0140`, `0x01C0` | a delayed copy is mixed in (autocorrelation peak 0.58, clean 0.08); the delay follows the depth, 0.91 ms at 0x40 and 2.72 ms at 0xC0 |
  | WAH | `0x0240`, `0x02C0` | lows cut harder as depth rises: RMS 0.147 → 0.065 → 0.025, energy below 400 Hz 17% → 4% → 0% |
  | BUBBLE | `0x0940` | a short moving delay (0.2–0.45 ms) and more low end (29% below 400 Hz) |
  | TRANS | `0x0800`, bit 14 toggled every 125 ms | 41% of 10 ms windows silent, about half as expected (the toggles came from the gdb script, so their timing is rough) |

  No dropouts and no extra host-audio underruns; 49 s of audio took 56 s on a 4-core host.
  Not compared sample for sample with the bench. ROLL was not tried: nothing fed the DSP a loop
  then (the MAIN-only ROLL came later, see ROLL, Built).

## What the CDJ-400 does (the behaviour to copy)

- **Keys:** JET/BUBBLE, WAH and ROLL/TRANS select an effect, and pressing the lit one again turns it off. HOLD
  keeps the effect on after the hand leaves the jog. VINYL mode picks BUBBLE/TRANS, CDJ mode
  JET/ROLL (`panel_effect_btn_22fc4` `0x31022FC4`); the key keeps its effect across a jog-mode
  change.
- **Two modes [static + manual].** The manual calls CDJ mode's effects the "Digital Jog Break"
  (JET, ROLL, WAH) and VINYL mode's the "Scratch Jog Effect" (BUBBLE, TRANS, WAH): "The effect is
  produced only while scratching."
- **CDJ mode, depth (`effect_jog_update_3f4f8` `0x3103F4F8`):**
  - The touch handler (`0x3101CA88`) engages the effect when the top is touched: `0x31ED6408`
    for slot 0 (JET), `0x31ED640A` for slot 1 (WAH), `0x3111558F` for ROLL.
  - While engaged, each tick adds the signed jog delta (`0x31115694`) to a per-effect
    accumulator, clamped to ±255 (JET `0x3111569E`, WAH `0x311156A0`, ROLL `0x311156B2`).
    `FUN_31067924` then sends bit 12 = sign and the low byte = |acc|.
  - When the delta is 0, HOLD (`0x311155FF`) is off and neither touch flag (`0x311155EF`,
    `0x3111560E`) is set, it disengages. JET **and WAH** decay back to 0 at 1.1134 units per
    1 ms tick (the double `0x3FF1D07C84B5DCC6`; the clock reads the ThreadX tick `0x317BF630`),
    so a full depth lasts about 230 ms. ROLL clears (`0x3103F988`).
- **VINYL mode, fixed depths (`FUN_31067A8C`):** in VINYL mode the touch only sets the touch
  flags, and the jog doesn't count. While the top is held (`0x311155E7`), BUBBLE is `0x09E0` and
  WAH `0x0A95`; on HOLD with the top free, `0x09C0` and `0x0A80`. With neither, `0x31067B78`
  clears the bits. TRANS gates the same way (see TRANS). The platter scratches as usual.
- **Lamps:** the selected effect's lamp blinks while the effect is on.

## Controls on the CDJ-850

The CDJ-850 has no effect keys, and most BEAT SELECT combos are taken: LOOP IN (`quant_loops`),
LOOP OUT (`loop_roll`), RELOOP (`hot_cues`), SEARCH and BEAT 1/2/4/8 (`beat_jump`), TEMPO and INFO
(`usbb_link`). So the effects get a mode, the way `hot_cues` arms its pads:

- **BEAT SELECT + VINYL** arms or disarms **FX mode** in RAM, with the flash message `JOG FX ON` / `JOG FX OFF`.
  - VINYL is free as a combo key, and `c850_ui_shift_k1` hides it, so the jog mode does not toggle.
  - Arming FX mode disarms hot-cue mode, and the other way round: both want the BEAT keys.
- **In FX mode** the four BEAT keys become the CDJ-400's four effect keys:

  | Key | CDJ jog mode | VINYL jog mode |
  | --- | --- | --- |
  | BEAT 1 | JET | BUBBLE |
  | BEAT 2 | WAH | WAH |
  | BEAT 4 | ROLL | TRANS |
  | BEAT 8 | HOLD toggle | HOLD toggle |

  - Pressing a lit effect key turns it off. Pressing another one switches effect and resets the depth.
  - BEAT 4 follows the CDJ-400's shared ROLL/TRANS key: ROLL in CDJ jog mode, TRANS in VINYL jog
    mode. Changing the jog mode keeps the key's effect: JET and BUBBLE swap, ROLL and TRANS swap
    (TRANS to ROLL turns off on CD, `ROLL: USB ONLY`), and WAH plays the new mode's way.
  - BEAT SELECT + BEAT n stays `beat_jump`'s. The FX filter only takes BEAT presses with BEAT
    SELECT up.
- **LEDs: built [emulator].** In FX mode the selected effect's BEAT LED is lit, and blinks
  (250 ms on, 250 off) while the effect sounds (word-0 bits on). BEAT 8 is lit while HOLD is on;
  the rest are dark. `hot_cues`' technique (faking `0x0CE6D154`/`0x0C1E1088` while playertask
  waits) can't do it: the stage lights all four or none from `0x0CE6D154` and blinks every bit
  set in `0x0C1E1088`, so a steady single LED is impossible **[static]**. Instead `jog_fx_leds`
  takes pool `0x0C063130` (`display_pack_saved_cues`, read only at `0x0C062FF2`): the first call
  in `display_stage_status` after `display_stage_navigation_leds`, before
  `panel_tx_build_status_pages` copies the staging block. It calls the packer and rewrites
  `S[0x13]` bits 0..3; during ROLL it also clears RELOOP (`S[0x12]` bit 0). The word is in the
  boot-critical closure, so it is a gated boot pool. Hot-cue mode and FX mode disarm each other,
  so the two LED hooks never run together.
- **Display:** flash the effect name on selection with `c850_ui_flash` (`JET`, `BUBBLE`, `WAH`,
  `ROLL`, `TRANS`, `HOLD ON/OFF`). There is no persistent indicator in v1.
- **Off conditions:** FX mode disarmed, track load or eject, source change, or player state not
  playing (3) or looping (4). Each one clears the effect bits and the accumulators.

## The jog: depth instead of scratch or bend

While a CDJ-mode effect is engaged (JET, WAH from the touch until the jog stops untouched; ROLL
while touched), the jog must drive the depth and nothing else: turning it must not bend pitch.
The rest of the time the jog is stock's, so the pitch bend still works for beat-matching with an
effect selected, and the depth falls on while it bends. VINYL mode's effects leave the platter to the stock code
(the touch brakes and scratches, as on the CDJ-400) and only need the touch.

- **Hook:** redirect the pool word **`0x0C0ED24C`**, which `jsr`s `FUN_0C0D60BC` at `0x0C0ED1D6`
  in the playertask loop, to `jog_fx_unpack`. No other mod owns it.
  `FUN_0C0D60BC` (`0x0C0D60BC..0x0C0D6842`) copies the raw RX frame `0x0CE6C960` into
  `0x0CE6C980..` and itself reads the jog fields (`0x0C0D64E4`, `0x0C0D6726`). So the masking
  has to happen in the raw frame, before the call.
- **`jog_fx_unpack`:**
  1. Read RX1 bytes 9..10 (`jog_pos`, a rolling u16) and 13..14 (touch `0x2000`, moving
     `0x8000`) from `0x0CE6C960`. Take `delta = (s16)(pos - prev_pos)` and update the
     accumulator: it's clamped to ±255 and decays on release unless HOLD, as on the CDJ-400. JET
     and WAH count once a touch engaged them, until the jog stops untouched; ROLL counts only
     while touched (see ROLL). VINYL mode's effects take no depth: they are on while the top is
     touched or HOLD is on. Read the touch from the raw frame before step 2 clears it.
  2. If a CDJ-mode effect is engaged, rewrite the frame. Set `jog_pos` back to the value frozen when the effect
     started, set `jog_period` (bytes 11..12) to 0 (stopped), and clear the touch/move/forward bits.
     The stock jog code then sees a still, untouched platter.
  3. Call the stock `FUN_0C0D60BC`.
  4. Write bits 12:8 and 7:0 of `0x0CE6C938` with one read-modify-write that keeps bits 15, 13
     and 10, or clear them at depth 0. This runs in the same task as the stock writer, so the
     two read-modify-writes can't interleave.
- **Scale [todo]:** the CDJ-850's `jog_pos` counts per revolution are not known. The mod adds an
  eighth of a depth unit per count (`JF_GAIN_Q8` 32), so about 2,040 counts give full depth. The
  first gain, 128 (half a unit), swung -max to +max in about half a turn, which was too coarse.
  At 32 it takes about a turn from 0 to full depth and about two from -max to +max, if a turn is
  roughly 2,040 counts. Calibrate it on hardware. If the period is in µs, 556 at 100 % (33⅓ rpm)
  would mean about 3,200 counts a turn.
- **Release, as built:** the mod doesn't freeze the position. The stock code sees `jog_pos −
  offset`, and the offset grows by every delta taken for the depth. So the position it sees stands
  still while an effect is engaged and moves on from there afterwards (a bend in between
  included), with no jump to re-seed. The
  touch and moving bits come back with the next frame after the effect stops.

## TRANS

TRANS isn't a DSP effect type. It's a mute gate whose timing comes from MAIN (cdj-850-emulator
[#82](https://github.com/FruityLemonade/cdj-850-emulator/pull/82); details in its `docs/cdj400.md`). The CDJ-400 runs it from a
free clock, and so does the mod. (A first build locked it to the beat grid on HOLD; see Dropped.)

- **On the CDJ-400 [static]:** `FUN_31067A8C` case 2 writes word 0 = `0x0800` (bits 9:8 clear). It adds
  `0x4000` while `0x311155C0` = 1, which the timer at `0x3101C88E` toggles from the 1 ms tick:
  48 ms open, 48 ms muted (10.4 Hz). Each phase is 37 ms while the jog speed is at least
  200 %, and HOLD forces 48 ms. BPM isn't read. As for BUBBLE, the gate runs only while the top
  is held or HOLD is on; otherwise `0x31067B78` clears the bits.
- **[bench]:** `0x4800` silences both DSP programs (re-checked on the CDJ-850 program), and
  `0x0800` or `0x4000` alone change nothing.
- **Bits:** while TRANS is on, set `0x0800` in the low 16 bits of `0x0CE6C938`, plus `0x4000`
  during each muted half-slice. Clear both when TRANS turns off. Leave bits 15 and 10 (HOLD,
  reverse) and Master Tempo (word-1 bit 22) alone. The CDJ-850 packer passes bit 14 through.
  The jog doesn't set a depth for TRANS and stays stock's (it scratches, as on the CDJ-400).
- **As built:** while the top is held or HOLD is on, the gate runs the CDJ-400's free clock: 48 ms
  phases, 37 ms while the held jog turns at 200 % or more (period ≤ 278), 48 forced with HOLD.
  Live: 28 edges in 1439 ms held and 21 in 1044 ms on HOLD with the top free.
- **Built:** `jog_fx_send` redirects `0x0C014EDC` to `jog_fx_shi_send`, which sets the gate and
  calls the builder with the caller's r4..r7 (the `jsr/n` at `0x0C014E0A` sets no argument and
  the builder reads none from the stack) **[static]**. The pool word is inside the boot-critical
  closure, so it is a gated boot pool (`mods/players/cdj850.py` `GATED_BOOT_POOLS`, checked by
  `validate.py`). Both tasks write word 0 through one IRQ-masked routine that combines the jog's
  bits and the gate's.
- **Where [static]:** redirect the pool words `0x0C014EDC` (read only at `0x0C014E08`) and
  `0x0C0159BC` (read only at `0x0C01589A`) to a wrapper. These are DjControlTask's two runtime
  SHI sends. The wrapper updates the two bits, then calls `dsp_build_runtime_shi_command`
  (`0x0C005D54`). The task wakes at least every `audio_task_wait_ticks` (`0x0C7F6638`, 3 or 10)
  ticks, so the gate is re-evaluated every 3–10 ms (assumes a 1 ms tick; not measured). Check
  both pools against the boot-critical closure.
  - **Mode 2 is USB audio [static]:** the second send is DjControlTask's path while `0x0C7F66C8`
    is 2, and in that mode the builder sends word 0 = `0x8000` and ignores the flags. Mode 2 is
    PC mode's USB audio stream (see the SHI mode row in [cdj850-modding.md](cdj850-modding.md)
    §6), not deck playback, which runs in mode 1. So only the first send matters for the jog
    effects; the wrapper can leave the second pool alone, or keep it so the gate does nothing
    there.
- **Dropped: a grid-locked gate.** The first build, on HOLD with the top free, took the gate from
  the track instead: the read position as `t_ms = pos * 40 / 21`, the beat from a read-only search
  of the rekordbox grid in RAM (when `quant_loops_grid_ok`'s proof held), else the base BPM
  `0x0C9D23EC` anchored where TRANS started, muting the second half of each quarter-beat slice.
  The bench kept every edge in one 1/32-beat bin. It was removed to match the CDJ-400, which never
  reads the BPM for TRANS; `jog_fx_trans_grid` and its interpreter tests are in the history
  (the #37 merge, `dbe6f75`).
- **Send rate [emulator]:** in deck playback the send at `0x0C014E08` runs every 9.3 ms on
  average (290 sends in 2690 ms of deck time; 306 in 2843 ms). So each gate edge is up to about
  9 ms late, about a fifth of a 48 ms phase.
  Measured on the free clock: 55 edges in 2690 ms, about 48 ms apart as expected.
## ROLL

ROLL is mostly MAIN's work: a quarter-beat loop, which the DSP then plays faster as the jog
turns (cdj-850-emulator [#82](https://github.com/FruityLemonade/cdj-850-emulator/pull/82), recipe in its `docs/cdj400.md`).

- **On the CDJ-400 [static, emu]:**
  1. Touching the platter reaches `roll_start_stop_3bda0`, which posts audio command 6 with
     BPM ×10 (`0x3111889A`, 1300 if 0).
  2. The audio task (`0x3106D676`) calls `roll_buffer_setup_6b508` for a quarter beat
     (`600000 / bpm_x10 × 0.25` ms in 196-frame units), copies that many sectors into the roll
     buffer `0x31EE8140`, and sets `roll_state` `0x31118912` = 2.
  3. The FPGA refill (`0x3108C50E`) then plays the loop. At 128 BPM it repeated exactly every
     5,292 frames (120 ms), with no FIFO drops.
  4. Only then does word 0 carry `0x0300 | depth`, with `0x1000` as the sign. Depth is the jog
     accumulator `0x311156B2` (±255). The SHI packer clears Master Tempo, word-1 bit 22
     (`0x3106AD8C`). Release sends `0x0000`.
- **DSP side [bench]:** effect 3 has no audio handler (`Y:$B8` points it at the no-effect
  handler, CDJ-850 `P:$7FD`). Depth sets the read rate of the input ring, about
  `2^(3·depth/256)` (3× at `0x80`), so the loop repeats faster and its pitch rises by the same
  factor: 120 ms becomes 71 ms at `0x40` and 40 ms at `0x80`. At depth 0 the loop passes
  through unchanged.
- **Real deck:** in the user's CDJ-400 recording (120 BPM), the repeats start at about 1/4 beat
  (119 ms), shrink to 1/16 beat (31–33 ms) as the jog turns, and grow back to 289 ms when it
  turns the other way. The grains match the dry audio sped up 1.75–2×, as the DSP's rate
  predicts.
- **Emulator budget:** the DSP needs about `rate` times the input, so it starves at a slot
  budget of 1024 and chirps instead of rolling. The emulator raises the budget to 2048 while an
  effect is selected (`fx_slot_budget` in `hw/cdj/common/dsp56300.c`, override `CDJ_DSP_FX_IPS`,
  on its `main` since [#82](https://github.com/FruityLemonade/cdj-850-emulator/pull/82)). The CDJ-850 machine plays JET, WAH, BUBBLE and TRANS with it
  (see Resolved findings). ROLL's DSP rate played there up to about 1.25× (see the rate limit below).
- **For the mod:**
  - **Loop:** on ROLL start, play a quarter-beat loop from the play position with the
    existing `loop_roll` machinery (a block-precise loop with slip). Use `quant_loops` for a
    grid-locked quarter beat when a grid is present, otherwise `60000 / BPM / 4` ms from
    `0x0C9D23EC`. Slip back on release, as `loop_roll` does (whether the CDJ-400 slips wasn't
    checked).
  - **Word 0:** once the loop plays, set `0x0300 | depth` in `0x0CE6C938`, with `0x1000` as
    the sign. Accumulate the depth from the jog delta, clamped to ±255. Clear `0x0300`, the sign
    and the depth on release.
  - **Master Tempo:** clear word-1 bit 22 while the roll plays.
  - **Send path:** the same pool-word wrapper as TRANS (`0x0C014EDC`, `0x0C0159BC`).
  - **Rate limit (corrected):** the DSP is clock master of its input and takes 16-bit slots at
    9.03 MHz (RCCR `$F40309`), 6.4 words per output slot. A 90-word block takes 0.16 ms, not
    1.02, so the input is not limited to 1.87×. That figure, the 1.25× and the underruns
    at `0x48` and `0x80` below came from the emulator, which clocked the input like the output. With
    the clock fixed, plain play is clean to 5× with MAIN 0.2 ms late **[bench]**. ROLL's own
    limits have not been measured again, so its cap stays. What the old emulator showed:
    the input topped out at about 1.87× real time **[bench]**. ROLL at depth `0x40` (1.68×) plays correctly with
    the CDJ-850 program; at `0x80` (3×) it underruns at any budget. Clamp the DSP depth and
    shorten the MAIN loop itself for the rest of the range (down to 1/16 beat). Built with the
    cap at `0x38`; the bench breaks at `0x48`, not `0x50` (see Built).
  - **Key:** BEAT 4 in CDJ jog mode, in FX mode (see Controls). In VINYL jog mode BEAT 4 is TRANS.
  - **Start:** as on the CDJ-400, touching the platter starts the roll and releasing it stops
    the roll. Turning the jog while touched sets the depth. BEAT 4 only selects ROLL.
  - **Touch source:** the raw RX1 touch bit (`0x2000`, bit 5 of `0x0CE6C98C` in the copy; read
    it from the raw frame `0x0CE6C960` before masking, `C850_RX_JOG_TOUCH`). Stock MAIN can't be
    used: `panel_keys_to_internal_words` tests the bit at `0x0C0ECCC0` before any mode check, but
    the touch handler (`0x0C0ED0B4`) stores `jog_touched` (`0x0CE6D0F3`) = 0 unless
    `jog_mode_vinyl` is 1 **[static]**.
  - **Assumption [todo: hardware]:** the design assumes the panel CPU sends the touch bit in CDJ
    jog mode too. The service manual has the touch as a plain sheet switch on the panel CPU
    (JOG_SW, pin 27), and MAIN's handler has a CDJ-mode case, both of which suggest it does. But
    MAIN tells the panel the jog mode (TX byte 2 `0x08`/`0x10`), so the panel could hold the bit
    back, and neither its firmware nor a capture is available. The emulator's panel reports
    whatever is pressed, so it can't show this. If a real deck never sends the touch in CDJ mode,
    fall back to starting the loop on the BEAT 4 press and taking the depth from any jog turn.
- **[todo]:** check on real CDJ-850 hardware that the DSP keeps up at the clamped depth.

### Built [emulator, bench]

- **No `loop_roll`:** `jog_fx` starts a stock loop and wraps it itself. In CDJ jog mode, with
  ROLL selected, a touch while USB plays forward (state 3) makes the shared tick (`c850_ui_tick`)
  press BEAT 1 once, so stock starts its auto beat loop (state 4) and `c850_loop_out_isr` runs
  once per 84-sample block of DSP input.
- **The wrap:** `jog_fx_out_hook`, the dispatcher's first hook (before `loop_roll` and
  `quant_loops`), loops `roll_len` blocks from the first block it sees with `c850_ring_jump`.
  While ROLL owns the loop it returns 0, so stock's out test never runs.
- **The DSP's rate [bench]:** the harness (`scripts/dsp/fx_harness.c`, CDJ-850 program, `850`
  feed, a 120 ms loop) gives the input fed per output, which is the read rate:

  | word 0 | fed / out | repeat | law |
  | --- | --- | --- | --- |
  | `0300` | 1.000 | 120.0 ms | 1 |
  | `0320` | 1.377 | 87.3 ms | 1.375 |
  | `0340` | 1.751 | 68.6 ms | 1.75 |
  | `0348` | 1.845 | broken | 1.84: underruns |
  | `0350` | 1.728 | broken | 1.94: underruns |
  | `1320` | 0.815 | 147.7 ms | 0.8125 |
  | `1340` | 0.627 | 192 ms | 0.625 |
  | `1380` | 0.377 | | 0.375 |
  | `13A0` | 0.283 | | 0.281 (output at 61 % RMS) |
  | `13C0`..`13FF` | 0.21..0 | | fades out (43 % RMS at `13C0`, silent at `13FF`) |

  For `3·|depth|/256 = e.f` the rate is `2^e·(1+f)` forward and `2^-e·(1−f/2)` with the sign
  bit: a piecewise-linear `2^x`, as the exponent/mantissa split at `P:$15B..$178` reads.
- **Length and rate:** what is heard repeats every quarter beat / `T(d)`, with `T` the CDJ-400's
  own rate for the jog depth `d`. The quarter beat is `78750 / base tenths` blocks (`0x0C9D23EC`;
  1300 if 0, the CDJ-400's default), and `T` is capped at 4×, the real deck's 1/16 beat. The DSP
  plays depth `x` of it, and the loop holds `quarter × r(x) / T(d)` blocks of input:
  - **Forward:** `x = min(d, 0x38)`, lowered further while `r(x) × speed` (word 1) would exceed
    `r(0x38)` = 1.66×. The CDJ-850's input is one 90-word SSI block (1.02 ms) per DSPDREQ, about
    1.8× real time (too low, see the rate limit above). The bench plays `0x40` (1.75×) and underruns at `0x48`. On the deck the IRQ7
    and DEI2 handlers add to every block, so `0x38` keeps about 9 % margin. Up to the cap the
    loop stays a quarter beat of input and the DSP shortens it, as on the CDJ-400. Past it the loop
    itself gets shorter.
  - **Backwards:** `x = max(d, −0x80)` (0.375×), all on the DSP with the loop a quarter beat;
    slower fades out. The real deck's longest repeat, 289 ms at 120 BPM (2.3×), is inside that.
  - At least 4 blocks. A new length or rate takes effect as it comes.
- **Word 0:** `0x0300 | |x|`, plus `0x1000` backwards, from the first wrapped block until the
  release. `0x0300` alone passes the loop through.
- **Master Tempo:** `jog_fx_shi_send` clears word-1 bit 22 for each send while ROLL's bits are on,
  as the CDJ-400's packer does (`0x3106AD8C`). The builder `0x0C005D54` copies word 1
  (`0x0CE6C940`) into r13 when it starts (mode 1, `0x0C005D74`). The mod clears the bit with IRQs
  masked, calls the builder, then puts it back, unless the playertask wrote the word meanwhile.
- **Release:** the hook jumps to the shadow (slip), then the tick presses RELOOP/EXIT once and
  stock leaves the loop (state 3). Counting blocks gives the shadow only while the DSP reads at
  1×. Once a roll has used a rate, the landing is the clock's shadow instead: the 1 ms tick
  (`0x0CE49F54`) since the first block × 21/40 × the word-1 speed. A loop that ends another way
  (EXIT, CUE, a jump) ends the roll; no loop within 60 playertask cycles gives up. The shadow must
  still be in the PCM ring, about 15 s ahead as for `loop_roll`. A 14 s roll in the emulator
  missed and stayed where it was.
- **Emulator run** (`test_live_bubble_wah_trans_and_roll_from_the_jog`, 60 s stick without a
  grid or BPM, Master Tempo on):
  - The touch started the stock loop (state 4) within the first poll. The hook wrapped every 61
    blocks (116 ms at 130 BPM) with word 0 `0x0300` and input at 1.00×.
  - At depth 16, word 0 `0x0310` and input 1.19× (law 1.1875), loop still 61 blocks.
  - At depth 150, word 0 `0x0338` and the loop 29 blocks.
  - Master Tempo was cleared for 324–440 sends and still on after the roll.
  - The release landed on the clock's shadow (no misses), state 3, loop flag clear. Across the
    whole roll the play frame moved 369 frames in 4,909 ms against 368.2 for straight play.
  - Input per depth in the full emulator, against the law: backwards exact (0.812, 0.625, 0.375 at
    −32, −64, −128). Forward 1.094 and 1.187 at 8 and 16 (exact), 1.247 at 24 (law 1.281), then it
    starves: 1.07 at 32 and 0.80 at 64. The emulator's DSPDREQ → IRQ7 → DMA → SSI → DEI2 round trip
    costs more than the 1.02 ms block, so it feeds only about 1.25×; the slip stays right because
    it comes from the clock.
- **Still to do:** ROLL's rates again with the emulator's input clock fixed, the cap on a real deck (raise `0x38` if it
  keeps up), a run with `quant_loops` built (the patches compose; its block loop is never asked
  while ROLL owns the dispatcher), and ROLL on CD (left out: on CD state 4 is a pause, and
  `c850_loop_out_isr` is the USB feeder's).

## Plan

1. **Pre-checks: done [static]** (see Resolved findings). There is no checksum after the ISR. The
   ISR race is closed by the IRQ-masked copy and the pool-word swap. The patcher accepts both
   redirects. The only stock writer of `0x0CE6C938` is `player_compute_dsp_speed_and_hold`
   (`0x0C0D59B8`), and it changes only bits 15 and 10 **[static]**. It reads the word once
   (`0x0C0D59EA`) and writes that copy back on its branches, so a TRANS gate edge written by
   DjControlTask in between can be undone until jog_fx's next write. That doesn't reach the
   DSP: `jog_fx_shi_send` sets the gate again right before each send. A gdbstub write
   watchpoint over a jog_fx session saw no other writer besides the boot zero-fill
   **[emulator]**. The watchpoint slows the guest a lot, so the run was trusted only up to the
   first BUBBLE release; the static listing covers the rest.
2. **Bit poke only:** skipped. The mod's own live test checks the word-0 bits it writes.
3. **Keys, mode and messages: done** for JET, WAH, BUBBLE and HOLD (`c850_ui` key filter;
   `c850_ui_set_jog_fx_armed` and `c850_ui_set_hot_cues_armed` disarm each other; `loop_roll`
   ignores the BEAT keys in FX mode). BEAT 4 is TRANS (VINYL) or ROLL (CDJ, USB only).
4. **Jog wrapper: done** for the CDJ-400's two modes: CDJ mode's touch, depth, decay, HOLD and
   masking, and VINYL mode's held and HOLD depths with the stock brake, all live, plus ROLL's
   touch start and stop in CDJ mode. Still to do: switching effects mid-gesture. On a real deck, check first that CDJ mode reports the touch
   (see ROLL).
5. **LEDs: done** (see Controls), tested on the interpreter and live.
6. **Live tests** (`tests/`, needs `CDJ_EMULATOR`):
   - The key sequences give the expected `0x0CE6C938` bits.
   - Jog movement in FX mode leaves the stock player's position and speed unchanged.
   - The DSP output differs from clean while an effect is on and matches it after release.
7. **TRANS: done** (see TRANS above), on the CDJ-400's free clock. The send wrapper is in, and
   the send rate is measured (about 9 ms).
8. **ROLL: done** (see ROLL, Built), with its own wrap on a stock loop instead of the
   `loop_roll` loop and the DSP rate capped at `0x38` forward. Still to do: the cap on a deck.

## Risks

- **Jog masking is the fragile part:** the raw-frame edit, the ISR timing and the checksum.
  If it can't be made safe, a fallback is to accept the stock jog behaviour and take depth
  from the rotary selector instead. That's worse to play, but needs no masking.
- **Hardware:** everything so far is static, the standalone DSP bench, or the full emulator
  with the bits poked from outside. A real deck still has to confirm the sound and the DSP
  load, and the emulator has to check the mod's own controls and LEDs.
- **Shared BEAT keys** with `hot_cues`, `loop_roll` and `beat_jump`: the filter order and the
  mutual exclusion need tests.
