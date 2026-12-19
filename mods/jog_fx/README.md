# jog_fx (CDJ-850 MAIN 1.13): the CDJ-400's jog effects

Prototype, default off. The CDJ-850's DSP program already has the CDJ-400's jog effects
([design](../../docs/cdj850-jog-fx-design.md)). This mod adds the controls and lets the jog set
the effect depth. This first version has **JET**, **WAH** and **BUBBLE**, with **HOLD**. ROLL and
TRANS are not built yet.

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
  | BEAT 4 | ROLL (`ROLL NOT YET`) | TRANS (`TRANS NOT YET`) |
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

The effect turns off when FX mode is disarmed, when the source or the track changes, and, for
BEAT 1's effect, when the jog mode changes. When the deck is not playing (or looping, on USB), the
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
- **`jog_fx_flash`:** the shared `c850_ui_flash_hook` on the tail of `display_stage_bpm`, for the
  messages.

Word 0 values:

| Effect | Bits |
| --- | --- |
| JET | `0x0100` \| depth |
| BUBBLE | `0x0900` \| depth |
| WAH | `0x0200` \| depth |

A backwards depth adds `0x1000`. At depth 0 no bits are sent (an effect at depth 0 is not
transparent).

## Knobs
`CDJ_MAIN_JOG_FX_KEYS`, `CDJ_MAIN_JOG_FX_UNPACK` and `CDJ_MAIN_JOG_FX_FLASH`.

## Tests
`tests/test_cdj850_jog_fx.py` covers:
- **Static:** the pool words, their readers, and the boot-critical closure.
- **Interpreter:** `jog_fx_frame` (depth, sign, clamp, decay, HOLD, VINYL touch, masking, no jump
  on release).
- **Live:** BUBBLE and WAH from a touched jog turn while the track keeps playing; release, HOLD,
  and turning the effect off.

## Not yet
ROLL and TRANS, the BEAT LEDs (shared with `hot_cues`), the jog scale on hardware, and the sound on
a real deck.
