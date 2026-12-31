# panel_probe (CDJ-850 MAIN 1.13): what can the panel draw?

A probe, not a feature. Off by default, and not in the browser patcher. Use it on one real
deck to answer one question: **can MAIN make the panel CPU (`IC1007`) draw a waveform taller
than the 100×5 strip, or a second row of it?**

MAIN sends the three text rows as character codes and the panel draws them with its own font
([modding reference §5](../../docs/cdj850-modding.md#5-scif1-panel-protocol-main--panel-cpu-ic1007)).
The panel firmware is not available and the emulator's panel is our own stand-in, so only a real
panel can show what it does with values stock never sends.

## Way back

- **Nothing happens until you arm it** with BEAT SELECT + TAG TRACK. Until then the deck
  sends its stock display data.
- **BACK**, or BEAT SELECT + TAG TRACK again, returns to the normal display.
- **60 seconds without a key** also returns to normal, even if the panel has stopped reporting keys.
- **Power off and on** always returns to normal. The probe is only in RAM and saves nothing.
- It does nothing in the RELOOP power-on update mode, so the stock `C850MAIN.UPD` installs over it
  as over any other build.

The probe leaves the status page with the power and standby flags alone, except for the BPM number.
What the panel does with an unknown value is not known. It could show garbage or stop
responding until the power is switched off. Do not run it during a set, and use an idle deck.

## Build and install

```sh
python3 mods/patch_update.py --model cdj850 C850MAIN.UPD out/C850MAIN.UPD panel_probe
python3 mods/validate.py --model cdj850 --stock C850MAIN.UPD out/C850MAIN.UPD
```

This needs the [SH toolchain](../../tools/sh_elf_toolchain.sh). Install it with the normal service-mode
USB update (USB + RELOOP/EXIT at power-on). To remove it, install the stock file the same way.

## Keys while armed

| key | does |
|---|---|
| CUE/LOOP CALL ▶ / ◀ | next / previous step |
| TRACK SEARCH ▶▶\| / \|◀◀ | next / previous group; between groups 1 and 2 it goes from a page to its first code and back. **\|◀◀ in group 1 enters group 9**, the only way in |
| MEMORY | auto-run on / off: 2.5 s a step, about 5 minutes from the start (3 minutes for group 9), then back to normal |
| BACK | leave |

**The BPM box shows the step number**, so every photo or video frame says which step it is.
Row 1 shows the same group and the index in hex, for example `1-80`.

## What to do

1. Load and pause a track, so the normal loaded view is on the display. Take one photo of it.
2. Press BEAT SELECT + TAG TRACK. The BPM box shows `100`.
3. Start a video of the display, close and in focus, and press MEMORY. Let it run to the end.
4. If any character in group 1 (steps 100–131) looks like a bar, a block or part of one, arm the
   probe again, step to that page, press TRACK SEARCH ▶▶| for its first code, then CALL ▶ to the
   code. Photograph it: 16 of them side by side on two rows show whether cells touch.
5. Note any step where the display goes blank, freezes, or the deck stops reacting, and what
   brought it back.

## Steps, and what each outcome means

| BPM box | what is sent | look for | if you see it |
|---|---|---|---|
| 100–131 | character codes `00`–`FF`, eight a page, a `\|` after each | bars of different heights, blocks, half blocks. A missing `\|` means the code took the next byte with it (a two-byte character) | bars at several heights: a second row of 16 or so coarse columns is possible. Only a full block: an on/off row, not a waveform. Neither: the text rows cannot draw one |
| 200–455 | one code (step − 200) filling rows 2 and 3 | whether neighbouring cells touch, across and between rows | gaps mean separate bars, not a continuous wave |
| 500 | strip levels 1–15 repeating | the reference: this is what stock can do | – |
| 501–503 | strip levels 1–100, 101–200, 156–255, left to right | columns taller than 5 dots, a second band, or a different brightness | taller or a second band: a larger waveform is possible at full 100-column width, the best result. The 1–15 pattern repeating, or all columns full: the panel masks or clamps the level, no gain |
| 504, 505 | all columns at level 31, then 255 | as above | as above |
| 600–613 | `0x70` byte 2 = 0–8, 10, 20, 40, 80, FF (hex); stock always sends 0 | the strip moving, growing or changing style against step 600 | a layout or style switch: a follow-up probe can map it |
| 700–731 | display mode byte 00–1F | any mode where the strip is taller, elsewhere, or drawn twice | that mode is a candidate layout. Known: 1 browser, 7 dialog, 8 message, 10 loaded track, 11 INFO, 12 UTILITY |
| 800–815 | row attribute 1 = 0–15 | graphics beside or in rows 2 and 3 (UTILITY's scroll arrows are `0B`) | a gauge or bar here could carry a coarse level |
| 816–831 | row attribute 2 = 0–15 (stock: 0) | as above | as above |
| 832–839 | header byte 14, one bit at a time (stock: 0) | any change against step 600 | a header switch to follow up |

| 900 | group 9's reference: nothing unusual | – | – |
| 901 | types `78`–`7F` as a second strip, all columns at level 126 | a second band of bars anywhere | the best result: a second waveform row |
| 902–916, 917–924 | one type each: `61`–`6F`, `78`–`7F` | any change against 900 | that type does something: a follow-up probe can map it |
| 925–944 | four types each: `B0`–`FF` | as above | as above |
| 945–968 | four types each: `03`–`5F` | as above | as above |

### Group 9: frame types stock never sends

Run this one on its own, after the others: press BEAT SELECT + TAG TRACK, TRACK SEARCH |◀◀ (the BPM
box shows `900`), start the video, press MEMORY. It ends by itself after about 3 minutes. Stock
sends only the types `01`, `02`, `60`, `70`–`77` and `80`–`AF`, and nobody has the panel's
firmware, so **what another type does is unknown**. On the one deck tried, nothing visible (see the result below). CALL and
auto-run never go from the other groups into this one. The types nearest the known ones come first and
the low ones, beside the status pages, last. Byte 8, which carries the power flags in status page `02`, is 0
in all of them except `78`–`7F`. If the display stops, switch the deck off and on, and note the
last number in the BPM box.

The red strip has a tick every 10 columns (0, 10, …, 90) in all steps, to read a column off a photo.

**If every step only shows normal text, garbage characters and the 5-dot strip**, none of these
values opens a larger waveform.

## Result on a real deck (2026-12-29)

**A waveform twice as tall is not possible with these values. One that fills the whole 9-dot third row is, on this deck.**

- **Strip levels above 15 draw other dot patterns** (501–505). The strip is the full third row of the
  matrix: 100 columns of 9 dots. Levels 1–15 give bars of 1 to 7 dots, not 5, standing one dot above the
  bottom. Levels 16–255 each give one fixed pattern per column, most likely because the panel reads past its
  own table. [`strip_levels.txt`](strip_levels.txt) lists them as read from the video. Level 216 is
  an 8-dot bar and 126 a full 9-dot column, so bars of 1–9 dots exist, as do symmetric ones (53, 94, 15, 126 =
  1, 5, 7, 9 dots about the centre). This is outside the table and differs between decks: on a second CDJ-850 (photo, 2026-12-29)
  126 draws `..##.#.##` and 216 `##.#..###`. Levels 1–15 are the same on both, and both
  report panel firmware 1.00. The first deck kept its patterns after a restart.
  Photos of steps 501–503 on the second deck ([`strip_levels_deck2.txt`](strip_levels_deck2.txt)) show no level with 8 dots
  in a row: the longest bar is still 7. The nearest is 212, `#######.#`. Levels 1–22 match the first deck; above
  that the two agree no more than chance.
- **The font has no bars of graded height** (100–131). `7F` is a solid 5×7 block, `A0` its upper four rows,
  `|` one full-height column. All widths are in `advance()` of `mods/track_list/cdj850/payload/track_list.c`. The font is proportional with a blank column after each character, so
  row 2 could show full-height on/off bars at 50 columns, with one blank dot row above the strip.
  Codes `10`–`1F` draw nothing and take no width.
- **`0x70` byte 2 is a position marker** (600–613): one extra dot under the strip at that column.
- **No display mode moves or enlarges the strip** (700–731). They only change the text margins, a
  scroll bar at the left, a tree line (4, 5) and an item count (3, 13). Modes from 14 up look like mode 1.
- **Text in display mode 10 without the icon column** (photos of the INFO screen, build 1.79, 2026-12-31): with a track loaded,
  a row starts at column 1 and has 99 dots; a character that doesn't fit with its gap is left out. After a track failed to load,
  the panel centered the rows instead: 32 dots started at column 34, 100 dots at 0. What switches between the two is a guess:
  byte 13 of the `0x80` frame (track ready). A row filled to 99 dots works in both.
- **Row attributes 1 and 2 and header byte 14 change nothing visible** (800–839) in display mode 10.

- **Frame types stock never sends change nothing visible** (group 9, 900–968), as reported by the user
  after running it on a deck; there is no video of this run. So no second waveform row was found.

## How it works

`panel_probe_tx` runs last in the text pass (pool `0x0C064DDC`, through the shared
`c850_ui_tx_saved_cues`) and writes a complete burst over the frame buffer `0x0C9D07D0`, after the
stock builders. It never touches the row records, the header context or the cue data they read, so
leaving is just not overwriting the next burst. Keys come through the shared key filter
(pool `0x0C0ED038`); the step number and the time-out run on the tail of `display_stage_bpm`.
All three sit behind the service-mode gate.

## Verified

- Interpreter (`tests/test_cdj850_panel_probe.py`): nothing is written and no key is taken while off;
  every step's burst is well formed and changes one thing at a time; all 256 codes and levels
  1–255 are covered; the keys, auto-run, BACK, the combo and the time-out.
- Emulator, no disc: the probe build boots to `NO DISC`, arms, steps, and BACK brings back the stock
  burst (`test_live_boot_arm_step_and_leave`).
- Emulator, WAV track paused in the loaded view: a full auto-run over all 124 steps, then the same
  view as before by itself, and the track plays on. Only unused padding behind the last (empty) row
  differed: stock does not clear it.
- `mods/validate.py` passes on the built update file.

- A real CDJ-850, 2026-12-29: the full auto-run with a track loaded, filmed. Every step drew something and
  none froze the panel. The video stops during the last step, so the return to normal is not on it.

**Not verified:** the manual group 200–455 on a real deck, and any second deck.
