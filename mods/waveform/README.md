# waveform (CDJ-850 MAIN 1.13): Zoomed Scrolling Half-Waveform on INFO Page 1

Streams a live 50 Hz zoomed/scrolling half-waveform into the existing 100×5 VFD strip on INFO Page 1 while keeping Rows 1–2 untouched (fully compatible with `info_order`).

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

In all zoomed views (close, mid, medium), whole-track saved memory cues are cleared from the bottom white/blue cue bar (`0x0C9D0AEF`, via `waveform_cue_column`) so the zoomed active cue / loop-in point is shown there, while the top 100-bit red strip (`0x60`, via `waveform_center_marker`) is used only for:

- **Active `[loop-in..loop-out]` spans**.
- **Beat markers** (1 column per beat from the loaded rekordbox beat grid at **close** and **mid** zoom): lit on the empty strip, and dark/inverted inside active loop spans.
- **Playhead tick**: lit outside active loop spans, and dark/inverted inside active loop spans.

The green progress bar stays stock. In overview mode both strips behave like stock.

With `quant_loops` built in, `QUANTIZE` / `QUANTIZE SIZE` sit in the shared `c850_ui` UTILITY list. The deck saves the choice with its UTILITY settings. With a rekordbox stick in, the choice is also saved on the stick (`/PIONEER/MODSET.DAT`, `waveform_usb_settings`) and comes back on any deck with this build. Without a stick, if the HISTORY name is longer than 29 characters, the choice lasts until power-off because the name occupies the shared mod settings bytes (`+0x21..+0x22`).

## How It Works

- **Data source**: Samples the 2400-sector (32 s) PCM ring buffer (`0x0C1E8E5C`), blending mean and peak amplitude per sector into a 1.5 dB/step logarithmic scale (`0..31`, `-46.5 dBFS` to `-3 dBFS`, `0` below the silence floor) so quiet transients remain legible above quiet sustain while loud peaks reserve the 5th dot row.
- **Level cache**: each ring slot's level is cached by (track, frame). `waveform_pcm_write` (pool `0x0C0C056C`, the decoder's `pcm_ring_write`, shared with hot_cues through `c850_pcm_write`) drops the entries of every slot the decoder writes, and so does hot_cues' cache restore; a source or track change clears the whole table, so a refilled slot never shows its old amplitude.
- **Render reuse (USB)**: a zoomed render is skipped when nothing it reads changed since the last one: zoom, play frame, playhead column, the ring's read and write indexes, the read slot's frame and track, the ring generation (bumped on every slot drop), and, when the last render used analysis columns, a hash of the `PWAV` and overview bytes. The skipped tick repeats the render's counters and adaptation, so the strip and the level scale come out exactly as if it had rendered. A slot whose cached level carries the column's track and frame is used without the two stock label lookups; on USB a slot's label changes only with its PCM, which drops the cached level (gdb watchpoints, see the modding doc §4b.16). CD and other sources render every tick as before. In `tests/sh2a.py` a 150-tick scenario runs in 2.1 M instead of 5.6 M instructions with byte-identical strips, and makes over 10× fewer label lookups.
- **Per-track adaptation**: Tracks the current track's PCM peak (guided by ANLZ `PWAV` when available, or sustained PCM activity with a conservative cap when absent) so quietly mastered tracks use the full 5-dot dynamic range without boosting quiet intros of loud tracks into looking loud.
- **True silence (0 dots)**: `waveform_tx_waveform` (gated pool `0x0C064DD8` → `panel_tx_waveform` `0x0C0662AE`) transmits all 100 columns (`0..15`, mapped to `0..5` dots) verbatim when zoomed so silent gaps show `0` dots without truncating later columns. *(Overview falls back to stock `0x0C0662AE`.)*
- **Fallback & aggregation**: Columns outside the PCM ring fall back to the 400-column ANLZ `PWAV` buffer (`0x0CE65862`) or 100-column overview (`0x0CE65B82`). Close zoom uses the peak sector level, mid zoom blends `2/3` max + `1/3` mean, and medium zoom blends `1/3` max + `2/3` mean. During a brief PCM dropout the display can hold the last detailed waveform for up to 250 ms while playback stays near the same position.
- **Display hook** (`waveform_hook`): Hooks the shared `display_stage_bpm` tail (`0x0C0642AA`, outside the boot-critical closure) after `info_order`, writing 100 bytes (`0..15`) into `0x0C9D1199` and setting `0x0C9D1188 = 1` so `waveform_tx_waveform` transmits `0x70..0x77` at up to 50 Hz.
- **Rotary hook** (`waveform_rotary_hook`): Hooks `0x0C0E782E` inside `FUN_0C0E655C` (INFO screen rotary branch, outside the boot-critical closure and after the BPM Lock edit check).

## Building

```sh
.venv/bin/python mods/patch_update.py --model cdj850 C850MAIN.UPD C850MAIN_MOD.UPD waveform
```

Combines cleanly with `info_order`, `usbb_link`, `bpm_decimals`, `bpm999`, `hot_cues`, `quant_loops`, `loop_resize`, `tempo_wide`, and `flac`.

# On the CDJ-350 (MAIN 1.14)

A bar waveform scrolls through row 2 of the track view, under the title. The CDJ-350 has no waveform strip; its two text rows are 13 cells of 5×7 dots, which makes row 2 a 65×7 dot picture.

Emulator tested only; not yet tried on a real CDJ-350.

## Controls

Turn the INFO rotary clockwise past the phase meter: **close** (2.6 s across the row, 3 frames per column) → **mid** (5.2 s) → **medium** (10.4 s). Counterclockwise goes back to the phase meter. The view stays when the next track is loaded; power-on starts without it. There is no UTILITY item.

- The playhead is the inverted column at one third of the row (column 22, zero-based).
- Bars stand on the bottom row, 1 to 7 dots. One dot is silence or very quiet audio, 7 dots the loudest parts; near the top a dot is about 3 dB. A quiet track is raised by at most about 7.5 dB.
- A column without dots is not buffered: before the start, after the end, or not decoded yet.
- It works for any source that plays through the PCM ring (USB and CD). It shows nothing further ahead than the deck has decoded, and no cue points, loops or beat marks.

## How it works

- **Drawing**: MAIN renders its text itself, from the font at `0x0C13EB3A` into cell buffers for row 1 (`0x0C9B89F4`) and row 2 (`0x0C9B8A48`), and sends the panel only dots (layout in the emulator's `docs/cdj350.md`, "MAIN to panel"). `waveform_meter` (pool `0x0C05FCB4`, gated for service mode) stands in for the stock phase meter `0x0C0675CC`, under the same conditions, once per display pass (20 ms).
- **Levels**: from the 2400-sector (32 s) PCM ring, measured and scaled as on the CDJ-850, cached by the (track, frame) label of each slot. Only slots between the oldest kept sector and the write index are read; the decoder moves that index after the audio is in.
- **Cost**: at most 100 sectors are measured per pass, so opening the medium view fills in over about 0.2 s. On the test interpreter a pass takes about 0.2 M instructions while it fills, 50 to 100 k when the waveform moves a column, and 13 k otherwise.
- **Rotary**: `c350_info_scroll` (pool `0x0C0C9048`, `payload/common/c350_info.c`) is shared with `info_order`, whose rating page stays before the phase meter.

```sh
.venv/bin/python mods/patch_update.py --model cdj350 C350MAIN.UPD C350MAIN_MOD.UPD waveform
```

Tests: `tests/test_cdj350_waveform.py`.
