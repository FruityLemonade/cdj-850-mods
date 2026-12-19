# jog_fx (CDJ-850 MAIN 1.13): the CDJ-400's jog effects

Prototype, default off. The CDJ-850's DSP program already has the CDJ-400's jog effects
([design](../../docs/cdj850-jog-fx-design.md)). This mod adds the controls and lets the jog set
the effect depth. It has **JET**, **WAH**, **BUBBLE**, **TRANS** and **ROLL**, with **HOLD**.

## Controls
- **BEAT SELECT + VINYL** arms or disarms **FX mode** and shows `JOG FX ON` or `JOG FX OFF`. The
  mode is kept in RAM only. VINYL is hidden from the stock code on this combo, so the jog mode
  does not change. Arming FX mode disarms hot-cue mode (`hot_cues`, BEAT SELECT + RELOOP), and
  arming hot-cue mode disarms FX mode.
- **In FX mode** the BEAT keys pressed with BEAT SELECT up are effect keys. They never start a
  stock beat loop or a `loop_roll` roll:

  | Key | CDJ jog mode | VINYL jog mode |
  | --- | --- | --- |
  | BEAT 1 | JET | BUBBLE |
  | BEAT 2 | WAH | WAH |
  | BEAT 4 | ROLL (USB; on CD `ROLL: USB ONLY`) | TRANS |
  | BEAT 8 | HOLD on/off | HOLD on/off |

  - The effect's name flashes when it is selected.
  - Pressing the lit effect's key again turns it off (`FX OFF`).
  - Pressing another effect key switches to that effect and resets the depth.
  - BEAT SELECT + BEAT n stays `beat_jump`'s jump size.
- **The jog** sets the depth while an effect is selected and the deck plays. It never scratches,
  brakes or bends pitch while an effect is on.
  - Each panel frame adds the jog turn to a depth clamped to ±255, at half a unit per jog count
    (the scale is still to be calibrated).
  - Turning backwards gives the negative depth, which sounds different: the CDJ-400's sign bit.
  - In VINYL jog mode only turns made while the top is touched count. In CDJ jog mode every turn
    counts.
- **Release:** when the hand leaves (VINYL: the touch is released; CDJ: the jog stops) and HOLD is
  off, JET and BUBBLE fall back to 0 in about a quarter second and WAH stops at once, as on the
  CDJ-400. With HOLD on, the depth stays.

**TRANS** cuts the sound in and out in time with the track: each quarter beat plays for its first
half and is muted for its second, so every beat starts open. The jog is held still as for the
other effects but sets no depth. The beat comes from, in order:
1. the rekordbox beat grid at the play position (USB, when the grid is the deck's tempo grid);
2. the track's BPM, counted from where TRANS was turned on (USB);
3. the CDJ-400's own free clock, 48 ms open and 48 ms muted (CD, or a track with no BPM).

The gate is set each time MAIN sends the DSP its runtime command, about every 9 ms in the emulator,
so each edge can be up to that late.

**ROLL** (CDJ jog mode, USB) repeats a short slice while the top of the jog is touched, as on the
CDJ-400:
- Touching the jog while the track plays forward starts a loop a quarter beat long at the touch
  point (from the track's BPM, 130 BPM without one; about 117 ms at 128 BPM).
- Turning the jog while touched changes the repeat as the CDJ-400 does: forward plays the slice
  faster and higher, down to 1/16 beat; backwards plays it slower and lower, down to 0.375×. The
  depth follows the CDJ-400's DSP rate, `2^e·(1+f)` forward and `2^-e·(1−f/2)` backwards for
  `3·|depth|/256 = e.f`.
- The DSP does the speeding up (word 0 `0x0300 | depth`, `0x1000` backwards), but the CDJ-850
  feeds its DSP one block per request, about 1.8× real time at most. So forward the DSP stops at
  depth `0x38` (1.66×, less at a raised pitch) and the loop itself gets shorter for the rest.
  Backwards the DSP plays it all, to depth `−0x80` (slower than that fades out).
- Master Tempo is off for the roll (as on the CDJ-400) and comes back after it.
- Releasing the touch goes on where the track would have been without the roll (slip), then the
  loop is left. With the DSP rate on, the blocks go by faster or slower than the track, so the
  slip comes from the deck's 1 ms clock times the playback speed.
- The slip needs that audio still in the PCM ring, about 15 s ahead (as `loop_roll`). Past that
  the roll ends where it is.
- The touch never brakes. A stock loop already playing, CUE or a jump during the roll ends it.

The effect turns off when FX mode is disarmed, when the source or the track changes, and, for
BEAT 1's effect and TRANS, when the jog mode changes. When the deck is not playing (or looping, on USB), the
effect is suspended: no effect bits, the jog behaves as stock, and the depth is 0. There are no LEDs
yet.

## How it works
- **`jog_fx_keys`:** the shared key filter chain `c850_ui_keys` (pool `0x0C0ED038`) gets jog_fx's
  filter.
- **`jog_fx_unpack`:** pool `0x0C0ED24C` (read at `0x0C0ED1D6` in the playertask loop) calls
  `jog_fx_unpack` instead of `FUN_0C0D60BC`, the panel frame unpacker that every stock jog reader
  works from. Each call:
  1. Copies the raw frame `0x0CE6C960` with IRQs masked into `jog_fx_frame_buf`. The SCIF1 ISR
     `txi1_panel_isr` can rewrite the raw frame at any time; it checks the checksum before it
     copies a frame in, and nothing checks it after.
  2. Updates the depth from the jog delta. While an effect plays, it shows the stock code a still,
     untouched platter (jog period 0, the touch, forward and moving bits clear). The position the
     stock code sees is the live one minus every turn taken for the depth, so it does not jump when
     the effect stops.
  3. Points the unpacker's only read of the raw frame (pool `0x0C0D62EC`, read at `0x0C0D610E`) at
     the copy, calls the stock unpacker, and puts the pool word back.
  4. Writes word 0 of the runtime SHI command (`0x0CE6C938`): effect, sign and depth, with one
     IRQ-masked read-modify-write that keeps bits 15, 13 and 10 (HOLD, reverse).
- **`jog_fx_send`:** pool `0x0C014EDC` (read only at `0x0C014E08`), DjControlTask's runtime SHI
  send in deck playback, calls `jog_fx_shi_send`. It sets the TRANS gate bits and then calls the
  stock builder `0x0C005D54` with the caller's registers. The word is inside the boot-critical
  closure, so it is a gated boot pool (`players/cdj850.py`): in the service modes the gate calls
  the stock builder directly. The USB-audio send (pool `0x0C0159BC`, mode 2) ignores the flags and
  stays stock.
- Both tasks write word 0 through one IRQ-masked routine that puts in the jog's bits and the gate's
  bits together, so neither task can wipe the other's.
- **`jog_fx_tick`:** the shared state tick `c850_ui_tick` (pool `0x0C0EC838`) gets jog_fx's tick,
  which starts and ends ROLL's stock loop with one injected key press: BEAT 1 (the stock auto beat
  loop) on the touch, RELOOP/EXIT after the landing. Each is released on the next tick unless the
  key is really held.
- **`jog_fx_roll`:** the loop-out ISR dispatcher `c850_loop_out_isr` (pool `0x0C07730C`, shared with
  `loop_roll` and `quant_loops`), called once per 84-sample block while a loop plays forward. Its
  first hook, `jog_fx_out_hook`, owns ROLL's loop: from the first block it sees it wraps every
  `roll_len` blocks with `c850_ring_jump` and counts a shadow position. On release it jumps to the
  shadow, and stock's own loop-out test never runs while ROLL owns the loop. `jog_fx_send` also
  clears Master Tempo (word 1 bit 22, `0x0CE6C940`) for each send while ROLL's bits are on, and
  puts it back after the send unless the playertask rewrote the word meanwhile.
- **`jog_fx_flash`:** the shared `c850_ui_flash_hook` on the tail of `display_stage_bpm`, for the
  messages.

Word 0 values:

| Effect | Bits |
| --- | --- |
| JET | `0x0100` \| depth |
| BUBBLE | `0x0900` \| depth |
| WAH | `0x0200` \| depth |
| TRANS | `0x0800`, plus `0x4000` while muted |
| ROLL | `0x0300` \| DSP depth, while the roll loop plays (`0x0300` alone passes it through) |

A backwards depth adds `0x1000`. At depth 0 no bits are sent (an effect at depth 0 is not
transparent).

## Knobs
`CDJ_MAIN_JOG_FX_KEYS`, `CDJ_MAIN_JOG_FX_UNPACK`, `CDJ_MAIN_JOG_FX_SEND`, `CDJ_MAIN_JOG_FX_TICK`,
`CDJ_MAIN_JOG_FX_ROLL` and `CDJ_MAIN_JOG_FX_FLASH`.

## Tests
`tests/test_cdj850_jog_fx.py` covers:
- **Static:** the pool words, their readers, the boot-critical closure, and `validate.py` with the
  gated send pool.
- **Interpreter:** `jog_fx_frame` (depth, sign, clamp, decay, HOLD, VINYL touch, masking, no jump
  on release, TRANS without a depth) and `jog_fx_trans_grid` (constant and variable grids, and
  where the grid can't say); for ROLL the DSP rate law against the harness measurements, the DSP
  depth cap at four pitches, the loop length for BPM and depth, and `jog_fx_out_hook` on the
  `block_loops` feeder simulation (wrap length, a shorter length at the next wrap, landing on the
  counted shadow, and on the clock's shadow at three speeds once the DSP rate was on).
- **Live:** BUBBLE and WAH from a touched jog turn while the track keeps playing; release, HOLD,
  and turning the effect off. TRANS on the free clock (the test stick has no grid), the touch not
  braking, and the send rate. ROLL in CDJ jog mode with Master Tempo on: the touch starts the stock loop
  (state 4), the hook wraps 61 blocks (130 BPM) with word 0 `0x0300`; at depth 16 word 0 is
  `0x0310` and the DSP takes in 1.19× the input; at depth 150 the DSP is at its cap and the loop
  shortens to 29 blocks; Master Tempo is cleared for the sends and kept; the release lands on the
  clock's shadow (the play frame afterwards is within 8 frames of straight play) and leaves the
  loop (state 3).

## Not yet
ROLL's forward DSP rate past 1.25× in the full emulator (its DSP feed keeps up to about that only;
the deck's SSI feeds about 1.8×, and the bench plays `0x40`), ROLL with `quant_loops` built (the patches compose, not run
live), TRANS on a real beat grid in the full emulator (the interpreter covers the grid gate; a
grid stick needs `baken`), the BEAT LEDs (shared with `hot_cues`), the jog scale on hardware, and the sound on
a real deck.
