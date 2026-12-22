# jog_fx (CDJ-850 MAIN 1.13): the CDJ-400's jog effects

Prototype, emulator tested only. It's in the patcher's Experimental build (always on, armed on
the deck with BEAT SELECT + VINYL); elsewhere it's off by default. The CDJ-850's DSP program already has the CDJ-400's jog effects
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
  - HOLD stays on across effect keys. Disarming FX mode, a track or source change, or hot-cue
    mode taking over turns it off.
  - BEAT SELECT + BEAT n stays `beat_jump`'s jump size.
- **The BEAT LEDs** show FX mode instead of the beat loop while it is armed: the selected effect's
  key is lit, and blinks (250 ms on, 250 ms off) while the effect sounds. BEAT 8 is lit while HOLD
  is on. With no effect and HOLD off all four are dark, so you can see FX mode is armed. During a
  ROLL the RELOOP LED stays dark (ROLL plays on a stock loop).
- **The jog** plays the effect the CDJ-400's way for each jog mode, while the deck plays:
  - **CDJ jog mode** (the CDJ-400's Digital Jog Break: JET, WAH, ROLL). Touching the top engages
    the effect, and from then on the jog sets the depth instead of bending the pitch. Before the
    touch, and once the depth is falling after a release, the jog is stock's again: turning it
    bends the pitch (and the depth goes on falling). ROLL takes the jog only while the top is
    held. Each panel frame adds the jog turn to a depth clamped to ±255, at an eighth of a unit
    per jog count (about one turn from 0 to full depth, two from one extreme to the other; the scale
    is still to be calibrated). Turning backwards gives the negative
    depth, which sounds different: the CDJ-400's sign bit. When the touch is off, the jog has
    stopped and HOLD is off, JET and WAH fall back to 0 at the CDJ-400's 1.1134 units a
    millisecond (a full depth in about a quarter second). With HOLD on, the depth stays.
  - **VINYL jog mode** (the CDJ-400's Scratch Jog Effect: BUBBLE, TRANS, WAH). The effect sounds
    only while the top is held or scratched, or while HOLD is on, at the CDJ-400's fixed depths:
    BUBBLE `0x09E0` held and `0x09C0` on HOLD, WAH `0x0A95` held and `0x0A80` on HOLD. The jog
    stays stock's: the touch brakes and scratches as usual. Releasing the top with HOLD off ends
    the effect at once.
- **ECHO** (CDJ jog mode, with [`dsp_echo`](../dsp_echo/README.md) in the build) has no BEAT key:
  BEAT SELECT + REV selects it (`ECHO ON`) or turns it off (`ECHO OFF`), and arms FX mode if it was
  off. It sounds while the top is touched, or on HOLD, and its last repeats ring out
  after that. Turning forward makes the repeats faster, backwards longer. BEAT 1, 2 and 4 light
  together for it. VINYL jog mode turns it off.
- **Changing the jog mode** keeps the effect on its key, as the CDJ-400 does: JET and BUBBLE swap,
  TRANS becomes ROLL (on CD it turns off with `ROLL: USB ONLY`) and ROLL becomes TRANS, and WAH
  plays the new mode's way. The new name flashes.

**TRANS** (VINYL jog mode) cuts the sound in and out. As on the CDJ-400 it plays only while the
top is held or scratched, or on HOLD, and it sets no depth:
- It runs the CDJ-400's own free clock: 48 ms open and 48 ms muted, 37 ms each while the held
  jog turns at 200 % or more (HOLD keeps 48 ms). It doesn't follow the track's BPM.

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
  feeds its DSP one block per request. Forward the DSP stops at depth `0x38` (1.66×, less at a raised
  pitch), a cap set when the emulator fed the DSP too slowly (1.8× at most; it may go higher), and the loop itself gets shorter for the rest.
  Backwards the DSP plays it all, to depth `−0x80` (slower than that fades out).
- Master Tempo is off for the roll (as on the CDJ-400) and comes back after it.
- Releasing the touch goes on where the track would have been without the roll (slip), then the
  loop is left. With the DSP rate on, the blocks go by faster or slower than the track, so the
  slip comes from the deck's 1 ms clock times the playback speed.
- The slip needs that audio still in the PCM ring, about 15 s ahead (as `loop_roll`). Past that
  the roll ends where it is.
- The touch never brakes. A stock loop already playing, CUE or a jump during the roll ends it.

The effect turns off when FX mode is disarmed and when the source or the track changes. When the deck is not playing (or looping, on USB), the
effect is suspended: no effect bits, the jog behaves as stock, and the depth is 0.

## How it works
- **`jog_fx_keys`:** the shared key filter chain `c850_ui_keys` (pool `0x0C0ED038`) gets jog_fx's
  filter.
- **`jog_fx_unpack`:** pool `0x0C0ED24C` (read at `0x0C0ED1D6` in the playertask loop) calls
  `jog_fx_unpack` instead of `FUN_0C0D60BC`, the panel frame unpacker that every stock jog reader
  works from. Each call:
  1. Copies the raw frame `0x0CE6C960` with IRQs masked into `jog_fx_frame_buf`. The SCIF1 ISR
     `txi1_panel_isr` can rewrite the raw frame at any time; it checks the checksum before it
     copies a frame in, and nothing checks it after.
  2. Updates the depth from the jog delta. While a CDJ-mode effect plays (JET, WAH, ROLL), it
     shows the stock code a still, untouched platter (jog period 0, the touch, forward and moving
     bits clear). The position the stock code sees is the live one minus every turn taken for the
     depth, so it does not jump when the effect stops. VINYL mode's effects leave the frame as it
     is.
  3. Points the unpacker's only read of the raw frame (pool `0x0C0D62EC`, read at `0x0C0D610E`) at
     the copy, calls the stock unpacker, and puts the pool word back.
  4. Writes word 0 of the runtime SHI command (`0x0CE6C938`): effect, sign and depth, with one
     IRQ-masked read-modify-write that keeps bits 15, 13 and 10 (HOLD, reverse).
- **`jog_fx_send`:** pool `0x0C014EDC` (read only at `0x0C014E08`), DjControlTask's runtime SHI
  send in deck playback, calls `jog_fx_shi_send` through the shared `c850_shi_send` (also
  `dsp_echo`'s). It sets the TRANS gate bits and then calls the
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
- **`jog_fx_leds`:** pool `0x0C063130` (read only at `0x0C062FF2`), `display_stage_status`'s call
  of `display_pack_saved_cues`, the first call after `display_stage_navigation_leds` staged the
  BEAT LEDs (`S[0x13]` bits 0..3, `0x0C9D0AEB`) and before `panel_tx_build_status_pages` copies
  them. In FX mode `jog_fx_leds` calls the stock packer and then replaces the nibble. The word is
  in the boot-critical closure, so it is a gated boot pool. `hot_cues`' LED trick (pool
  `0x0C0ED244`) only runs in hot-cue mode, which FX mode disarms, so the two never meet.
- **`jog_fx_flash`:** the shared `c850_ui_flash_hook` on the tail of `display_stage_bpm`, for the
  messages.

Word 0 values:

| Effect | Bits |
| --- | --- |
| JET | `0x0100` \| depth |
| BUBBLE | `0x09E0` held, `0x09C0` on HOLD |
| WAH | CDJ jog mode `0x0200` \| depth; VINYL `0x0A95` held, `0x0A80` on HOLD |
| TRANS | `0x0800`, plus `0x4000` while muted (held or on HOLD only) |
| ROLL | `0x0300` \| DSP depth, while the roll loop plays (`0x0300` alone passes it through) |

A backwards depth (CDJ jog mode) adds `0x1000`. At depth 0 no bits are sent (an effect at depth 0 is not
transparent).

## Knobs
`CDJ_MAIN_JOG_FX_KEYS`, `CDJ_MAIN_JOG_FX_UNPACK`, `CDJ_MAIN_JOG_FX_SEND`, `CDJ_MAIN_JOG_FX_TICK`,
`CDJ_MAIN_JOG_FX_ROLL`, `CDJ_MAIN_JOG_FX_FLASH` and `CDJ_MAIN_JOG_FX_LEDS`.

## Tests
`tests/test_cdj850_jog_fx.py` covers:
- **Static:** the pool words, their readers, the boot-critical closure, and `validate.py` with the
  gated send and LED pools.
- **Interpreter:** `jog_fx_frame` (CDJ mode: the touch engaging, depth, sign, clamp, the decay
  rate, HOLD, masking only while engaged, the stock bend before the touch and while the depth falls, ROLL hiding
  only the held jog, no jump on release; VINYL mode: BUBBLE and WAH at their fixed depths only
  while held or on HOLD, no masking; TRANS without a depth); the LED nibble (selected, blinking while it
  sounds, HOLD); for ROLL the DSP rate law against the harness measurements, the DSP
  depth cap at four pitches, the loop length for BPM and depth, and `jog_fx_out_hook` on the
  `block_loops` feeder simulation (wrap length, a shorter length at the next wrap, landing on the
  counted shadow, and on the clock's shadow at three speeds once the DSP rate was on).
- **Patcher:** every patch of the browser patcher's Experimental build applies with jog_fx in
  it.
- **Live** (run twice: jog_fx alone, and the whole Experimental build): the staged BEAT LEDs: BEAT 1 lit with BUBBLE selected, blinking while it is held,
  WAH blinking with HOLD lit, all dark with no effect. In VINYL jog mode BUBBLE `0x09E0` only while held, with the stock brake, and off on
  release; WAH `0x0A95` held and `0x0A80` on HOLD; TRANS gating on the free clock while held and on HOLD, and not otherwise,
  and the send rate. The jog-mode change turns TRANS into ROLL. ROLL in CDJ jog mode with Master Tempo on: the touch starts the stock loop
  (state 4), the hook wraps 61 blocks (130 BPM) with word 0 `0x0300`; at depth 16 word 0 is
  `0x0310` and the DSP takes in 1.19× the input; at depth 150 the DSP is at its cap and the loop
  shortens to 29 blocks; Master Tempo is cleared for the sends and kept; the release lands on the
  clock's shadow (the play frame afterwards is within 8 frames of straight play) and leaves the
  loop (state 3). Then JET in CDJ jog mode from a touched turn, decaying to 0 after it, and
  BUBBLE again back in VINYL jog mode.

## Not yet
ROLL's forward DSP rate and cap measured again with the emulator's DSP input clock fixed, ROLL with `quant_loops` built (the patches compose, not run
live), the jog scale on hardware, and the sound on
a real deck.
