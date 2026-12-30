# waveform (CDJ-850 MAIN 1.13): Zoomed Scrolling Half-Waveform on INFO Page 1

Streams a live 50 Hz zoomed/scrolling half-waveform into the existing VFD strip on INFO Page 1 while keeping Rows 1–2 untouched (fully compatible with `info_order`).

## Controls

On INFO Page 1 (top cursor position, Row 1 highlighted):

- **Scroll counterclockwise (CCW)**: zoom out through five levels:
  1. **Closer** shows a 2.7 s window (2 CD frames per column); turn clockwise once to reach it.
  2. **Close** (default) shows a 4.0 s window (3 CD frames per column).
  3. **Mid** shows an 8.0 s window (6 CD frames per column).
  4. **Medium** shows a 16.0 s window (12 CD frames per column).
  5. **Overview**: whole-track 100-column stock overview.
- **Scroll clockwise (CW)**: zoom back in (`overview → medium → mid → close → closer`), then advance normally through INFO Page 1 Row 2 and Page 2+ (`info_order`, usbb_link, etc.).

Hold **MENU/UTILITY**, turn the selector past **VERSION No.** to **WAVE PLAYHEAD**, then press the selector to cycle positions:

- **LEFT 1/3** (default) places the playhead at 1/3 of the width (column 33, zero-based).
- **CENTER** places the playhead at the center (column 50).
- **LEFT** starts the waveform at the playhead (column 0) and uses the whole window for upcoming audio.

**BEAT GRID**, the item after it (visible while **WAVEFORM** is ON), draws the beats of the rekordbox grid and the playhead into the waveform as bars taller than the music:

- **OFF** (default): the music alone, up to 7 dots, with the beats as ticks on the red strip above it. The playhead is a tick on the red strip too, the one that doesn't move; it stays in the other settings.
- **DECK A**: each beat is an 8-dot bar, downbeats included, and the playhead a 9-dot bar. The red strip shows no beats. A bar takes the place of one column of music. Up to mid zoom every beat is shown; medium shows downbeats only, because beats are about 3 columns apart there. Without a beat grid there are no beat bars.
- **DECK B**: the same for displays on which DECK A's bars come out broken: beats and playhead are as tall, with one dot missing near the bottom.

Not every CDJ-850 display draws the same bars above 7 dots (see [How It Works](#how-it-works)). Try DECK A first, and DECK B if its bars show gaps. The deck remembers this setting itself, not the stick, so two decks can differ.

**WAVEFORM** set to **OFF** brings back the stock waveform strip and hides these settings.

In all zoomed views (closer to medium), whole-track saved memory cues are cleared from the bottom white/blue cue bar (`0x0C9D0AEF`, via `waveform_cue_column`) so the zoomed active cue / loop-in point is shown there, while the top 100-bit red strip (`0x60`, via `waveform_center_marker`) is used only for:

- **Active `[loop-in..loop-out]` spans**.
- **Beat ticks**, with **BEAT GRID** set to **OFF**: one column per beat, downbeats only at medium zoom, and dark/inverted inside active loop spans.
- **Playhead tick**: lit outside active loop spans, and dark/inverted inside active loop spans.

The green progress bar stays stock. In overview mode both strips behave like stock.

With `quant_loops` built in, `QUANTIZE` / `QUANTIZE SIZE` sit in the shared `c850_ui` UTILITY list. The deck saves the choice with its UTILITY settings. With a rekordbox stick in, the choice is also saved on the stick (`/PIONEER/MODSET.DAT`, `waveform_usb_settings`) and comes back on any deck with this build. Without a stick, if the HISTORY name is longer than 29 characters, the choice lasts until power-off because the name occupies the shared mod settings bytes (`+0x21..+0x22`).

## How It Works

- **Analysed USB tracks** (`wave_ext.c`): drawn from rekordbox's detailed waveform, not from the audio. Stock MAIN only reads `ANLZ0000.DAT`, whose `PWAV` has 400 columns for the whole track; rekordbox writes `ANLZ0000.EXT` beside it with `PWV3`, 150 columns per second (height 0–31, whiteness 0–7), two per player frame. `waveform_tick` (shared state tick, pool `0x0C0EC838`) reads it after the load: one file call of at most 4 KB per 10 ms, and only while at least 1 s of audio is buffered. It is kept in RAM the firmware does not use (`0x0DDF1000..0x0DE00000`), one byte per frame up to 12.7 minutes; longer tracks share a byte between 2, 4, … frames. Until it is read, or without a usable `.EXT` (older exports, other files, CD), the audio is used as below.
- **Heights of analysed tracks**: rekordbox's height is the square of the amplitude relative to the track's peak. The mod fits it to the track once, after reading it (`ext_fit`): a height is pulled down when only few columns of the track lie at or below it, so in a loud, dense track the body stays around 4 dots and the peaks reach 7. rekordbox's lowest step starts 15 dB below the peak, so a quiet intro has height 0, like a gap. There the buffered audio decides: 2 dots from −30 dBFS, 1 dot below, 0 for silence. Without buffered audio, only what rekordbox marked as digital silence is empty.
- **Everything else, from the audio**: Samples the 2400-sector (32 s) PCM ring buffer (`0x0C1E8E5C`), blending the mean (3/4) and peak (1/4) amplitude per sector into a 1.5 dB/step logarithmic scale (`0..31`, `-46.5 dBFS` to `-3 dBFS`, `0` below the silence floor) so quiet transients remain legible above quiet sustain while only the track's loudest columns reach the top dot.
- **Bar heights**: the strip is the whole 9-dot third row of the matrix, but stock's levels (1, 2, 8, 11, 13, 14, 15) draw bars of 1–7 dots that stand one dot above the bottom ([`strip_levels.txt`](../panel_probe/strip_levels.txt)). Higher levels draw other patterns, which differ between decks: on one CDJ-850 216 is a solid 8-dot bar and 126 a solid 9-dot bar (**DECK A**), on another both are broken. That deck has no solid 8 or 9-dot bar at any level ([`strip_levels_deck2.txt`](../panel_probe/strip_levels_deck2.txt)), so **DECK B** uses the nearest: 86 (`.######.#`, top to bottom) and 212 (`#######.#`). The setting is bits 2 and 3 of `+0x21` in the deck's settings record. Both decks report panel firmware 1.00 (`u16 0x0CE6D2A8`, shown as `Panel :` on the version screen, RELOOP held for 10 s), so the mod cannot tell them apart.
- **Level cache**: each ring slot's level is cached by (track, frame). `waveform_pcm_write` (pool `0x0C0C056C`, the decoder's `pcm_ring_write`, shared with hot_cues through `c850_pcm_write`) drops the entries of every slot the decoder writes, and so does hot_cues' cache restore; a source or track change clears the whole table, so a refilled slot never shows its old amplitude.
- **Render reuse (USB)**: a zoomed render is skipped when nothing it reads changed since the last one: zoom, play frame, playhead column, the ring's read and write indexes, the read slot's frame and track, the ring generation (bumped on every slot drop), and, when the last render used analysis columns, a hash of the `PWAV` and overview bytes. The skipped tick repeats the render's counters and adaptation, so the strip and the level scale come out exactly as if it had rendered. A slot whose cached level carries the column's track and frame is used without the two stock label lookups; on USB a slot's label changes only with its PCM, which drops the cached level (gdb watchpoints, see the modding doc §4b.16). CD and other sources render every tick as before. In `tests/sh2a.py` a 150-tick scenario runs in 2.1 M instead of 5.6 M instructions with byte-identical strips, and makes over 10× fewer label lookups.
- **Per-track adaptation**: Tracks the current track's PCM peak (guided by ANLZ `PWAV` when available, or sustained PCM activity with a conservative cap when absent) so quietly mastered tracks use the full range without boosting quiet intros of loud tracks into looking loud.
- **True silence (0 dots)**: `waveform_tx_waveform` (gated pool `0x0C064DD8` → `panel_tx_waveform` `0x0C0662AE`) transmits all 100 columns verbatim when zoomed so silent gaps show `0` dots without truncating later columns. *(Overview falls back to stock `0x0C0662AE`.)*
- **Fallback & aggregation**: Columns outside the PCM ring fall back to the 400-column ANLZ `PWAV` buffer (`0x0CE65862`) or 100-column overview (`0x0CE65B82`). Closer and close zoom use the peak sector level, mid zoom blends `2/3` max + `1/3` mean, and medium zoom blends `1/3` max + `2/3` mean. During a brief PCM dropout the display can hold the last detailed waveform for up to 250 ms while playback stays near the same position.
- **Display hook** (`waveform_hook`): Hooks the shared `display_stage_bpm` tail (`0x0C0642AA`, outside the boot-critical closure) after `info_order`, writing 100 strip bytes into `0x0C9D1199` and setting `0x0C9D1188 = 1` so `waveform_tx_waveform` transmits `0x70..0x77` at up to 50 Hz.
- **Rotary hook** (`waveform_rotary_hook`): Hooks `0x0C0E782E` inside `FUN_0C0E655C` (INFO screen rotary branch, outside the boot-critical closure and after the BPM Lock edit check).

## Verified

- Interpreter (`tests/test_cdj850_waveform.py`): heights, zoom levels, both places of the beat grid, a missing, broken or truncated `.EXT`, long tracks, track changes and a stick pulled while the file is open. The longest state-tick pass (fitting a 25-minute track) takes 0.8 M instructions, once per load.
- Emulator, with every mod of the development build: a brickwalled test track with a quiet intro and a gap, exported and analysed with [baken](https://github.com/M-Igashi/baken) (its `PWV3` follows rekordbox's), draws from the `.EXT` within a second of loading; the same stick without the `.EXT` draws from the audio.
- Real decks: the taller waveform with BEAT GRID was checked on two CDJ-850s (29 December 2026), one of each display type. DECK B's missing dot shows and was accepted.
- **Not verified on a real deck**: the beat ticks on the red strip with BEAT GRID off, which came after that check.

## Building

```sh
.venv/bin/python mods/patch_update.py --model cdj850 C850MAIN.UPD C850MAIN_MOD.UPD waveform
```

Combines cleanly with `info_order`, `usbb_link`, `bpm_decimals`, `bpm999`, `hot_cues`, `quant_loops`, `loop_resize`, `tempo_wide`, and `flac`.
