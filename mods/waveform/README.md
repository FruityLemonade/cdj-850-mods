# waveform (CDJ-850 MAIN 1.13): Zoomed Scrolling Half-Waveform on INFO Page 1

Streams a live 50 Hz zoomed/scrolling half-waveform into the existing VFD strip (up to 9 dots tall) on INFO Page 1 while keeping Rows 1–2 untouched (fully compatible with `info_order`).

## Controls

On INFO Page 1 (top cursor position, Row 1 highlighted):

- **Scroll counterclockwise (CCW)**: zoom out through four levels:
  1. **Close** (default) shows a 4.0 s window (3 CD frames per column).
  2. **Mid** shows an 8.0 s window (6 CD frames per column).
  3. **Medium** shows a 16.0 s window (12 CD frames per column).
  4. **Overview**: whole-track 100-column stock overview.
- **Scroll clockwise (CW)**: zoom back in (`overview → medium → mid → close`), then advance normally through INFO Page 1 Row 2 and Page 2+ (`info_order`, usbb_link, etc.).

Hold **MENU/UTILITY**, turn the selector past **VERSION No.** to **WAVE PLAYHEAD**, then press the selector to cycle positions:

- **LEFT 1/3** (default) places the playhead at 1/3 of the width (column 33, zero-based).
- **CENTER** places the playhead at the center (column 50).
- **LEFT** starts the waveform at the playhead (column 0) and uses the whole window for upcoming audio.

**BEAT GRID**, the item after it (visible while **WAVEFORM** is ON), chooses where the beats of the rekordbox grid are shown:

- **WAVEFORM** (default): the playhead is a 9-dot bar in the waveform (and still the tick on the red strip), and each beat an 8-dot bar, downbeats included. The music is drawn between them with up to 7 dots, so the bottom dot is lit by beats and the playhead only. A bar takes the place of one column of music. Close and mid zoom show every beat; medium shows downbeats only, because beats are about 3 columns apart there. Without a beat grid there are no beat bars and the music stays at up to 7 dots.
- **RED BAR**: the beats are ticks on the red strip at close and mid zoom, and the music uses all 9 dots.

In all zoomed views (close, mid, medium), whole-track saved memory cues are cleared from the bottom white/blue cue bar (`0x0C9D0AEF`, via `waveform_cue_column`) so the zoomed active cue / loop-in point is shown there, while the top 100-bit red strip (`0x60`, via `waveform_center_marker`) is used only for:

- **Active `[loop-in..loop-out]` spans**.
- **Beat markers**, only with **BEAT GRID** on **RED BAR** (1 column per beat from the loaded rekordbox beat grid at **close** and **mid** zoom): lit on the empty strip, and dark/inverted inside active loop spans.
- **Playhead tick**: lit outside active loop spans, and dark/inverted inside active loop spans.

The green progress bar stays stock. In overview mode both strips behave like stock.

With `quant_loops` built in, `QUANTIZE` / `QUANTIZE SIZE` sit in the shared `c850_ui` UTILITY list. The deck saves the choice with its UTILITY settings. With a rekordbox stick in, the choice is also saved on the stick (`/PIONEER/MODSET.DAT`, `waveform_usb_settings`) and comes back on any deck with this build. Without a stick, if the HISTORY name is longer than 29 characters, the choice lasts until power-off because the name occupies the shared mod settings bytes (`+0x21..+0x22`).

## How It Works

- **Analysed USB tracks** (`wave_ext.c`): drawn from rekordbox's detailed waveform, not from the audio. Stock MAIN only reads `ANLZ0000.DAT`, whose `PWAV` has 400 columns for the whole track; rekordbox writes `ANLZ0000.EXT` beside it with `PWV3`, 150 columns per second (height 0–31, whiteness 0–7), two per player frame. `waveform_tick` (shared state tick, pool `0x0C0EC838`) reads it after the load: one file call of at most 4 KB per 10 ms, and only while at least 1 s of audio is buffered. It is kept in RAM the firmware does not use (`0x0DDF1000..0x0DE00000`), one byte per frame up to 12.7 minutes; longer tracks share a byte between 2, 4, … frames. Until it is read, or without a usable `.EXT` (older exports, other files, CD), the audio is used as below.
- **Heights of analysed tracks**: rekordbox's height is the square of the amplitude relative to the track's peak. The mod fits it to the track once, after reading it (`ext_fit`): a height is pulled down when only few columns of the track lie at or below it, so in a loud, dense track the body stays around 4 dots and the peaks reach 9 (7 with the beat grid in the waveform). rekordbox's lowest step starts 15 dB below the peak, so a quiet intro has height 0, like a gap. There the buffered audio decides: 2 dots from −30 dBFS, 1 dot below, 0 for silence. Without buffered audio, only what rekordbox marked as digital silence is empty.
- **Everything else, from the audio**: Samples the 2400-sector (32 s) PCM ring buffer (`0x0C1E8E5C`), blending the mean (3/4) and peak (1/4) amplitude per sector into a 1.5 dB/step logarithmic scale (`0..31`, `-46.5 dBFS` to `-3 dBFS`, `0` below the silence floor) so quiet transients remain legible above quiet sustain while only the track's loudest columns reach the top dot.
- **Bar heights**: the strip is the whole 9-dot third row of the matrix. Bars have 1–7 dots (stock levels 1, 2, 8, 11, 13, 14, 15) 8 (level 216, for a beat) or all 9 (level 126, for the playhead, or the track's peak with **BEAT GRID** on **RED BAR**), as read from a real deck ([`strip_levels.txt`](../panel_probe/strip_levels.txt)). The 1–7 dot bars stand one dot above the bottom, so only the 8 and 9 dot bars light the bottom dot. The panel has no 2, 3, 5 or 6 dot bars standing on the bottom dot. Levels 126 and 216 are beyond what stock sends: another panel firmware may draw something else in those columns. The overview keeps stock's 7 dots.
- **Level cache**: each ring slot's level is cached by (track, frame). `waveform_pcm_write` (pool `0x0C0C056C`, the decoder's `pcm_ring_write`, shared with hot_cues through `c850_pcm_write`) drops the entries of every slot the decoder writes, and so does hot_cues' cache restore; a source or track change clears the whole table, so a refilled slot never shows its old amplitude.
- **Render reuse (USB)**: a zoomed render is skipped when nothing it reads changed since the last one: zoom, play frame, playhead column, the ring's read and write indexes, the read slot's frame and track, the ring generation (bumped on every slot drop), and, when the last render used analysis columns, a hash of the `PWAV` and overview bytes. The skipped tick repeats the render's counters and adaptation, so the strip and the level scale come out exactly as if it had rendered. A slot whose cached level carries the column's track and frame is used without the two stock label lookups; on USB a slot's label changes only with its PCM, which drops the cached level (gdb watchpoints, see the modding doc §4b.16). CD and other sources render every tick as before. In `tests/sh2a.py` a 150-tick scenario runs in 2.1 M instead of 5.6 M instructions with byte-identical strips, and makes over 10× fewer label lookups.
- **Per-track adaptation**: Tracks the current track's PCM peak (guided by ANLZ `PWAV` when available, or sustained PCM activity with a conservative cap when absent) so quietly mastered tracks use the full 9-dot range without boosting quiet intros of loud tracks into looking loud.
- **True silence (0 dots)**: `waveform_tx_waveform` (gated pool `0x0C064DD8` → `panel_tx_waveform` `0x0C0662AE`) transmits all 100 columns verbatim when zoomed so silent gaps show `0` dots without truncating later columns. *(Overview falls back to stock `0x0C0662AE`.)*
- **Fallback & aggregation**: Columns outside the PCM ring fall back to the 400-column ANLZ `PWAV` buffer (`0x0CE65862`) or 100-column overview (`0x0CE65B82`). Close zoom uses the peak sector level, mid zoom blends `2/3` max + `1/3` mean, and medium zoom blends `1/3` max + `2/3` mean. During a brief PCM dropout the display can hold the last detailed waveform for up to 250 ms while playback stays near the same position.
- **Display hook** (`waveform_hook`): Hooks the shared `display_stage_bpm` tail (`0x0C0642AA`, outside the boot-critical closure) after `info_order`, writing 100 strip bytes into `0x0C9D1199` and setting `0x0C9D1188 = 1` so `waveform_tx_waveform` transmits `0x70..0x77` at up to 50 Hz.
- **Rotary hook** (`waveform_rotary_hook`): Hooks `0x0C0E782E` inside `FUN_0C0E655C` (INFO screen rotary branch, outside the boot-critical closure and after the BPM Lock edit check).

## Verified

- Interpreter (`tests/test_cdj850_waveform.py`): heights, zoom levels, both places of the beat grid, a missing, broken or truncated `.EXT`, long tracks, track changes and a stick pulled while the file is open. The longest state-tick pass (fitting a 25-minute track) takes 0.8 M instructions, once per load.
- Emulator, with every mod of the development build: a brickwalled test track with a quiet intro and a gap, exported and analysed with [baken](https://github.com/M-Igashi/baken) (its `PWV3` follows rekordbox's), draws from the `.EXT` within a second of loading; the same stick without the `.EXT` draws from the audio.
- **Not verified on a real deck**: the 9-dot heights and the beat bars in motion, reading the `.EXT` from a real stick, and an export by rekordbox itself.

## Building

```sh
.venv/bin/python mods/patch_update.py --model cdj850 C850MAIN.UPD C850MAIN_MOD.UPD waveform
```

Combines cleanly with `info_order`, `usbb_link`, `bpm_decimals`, `bpm999`, `hot_cues`, `quant_loops`, `loop_resize`, `tempo_wide`, and `flac`.
