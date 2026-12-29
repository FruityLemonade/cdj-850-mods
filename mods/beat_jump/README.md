# beat_jump (CDJ-850 MAIN 1.13): Beat Jump on BEAT SELECT + TRACK SEARCH

Prototype, default off. While a USB track with a rekordbox grid plays, **BEAT SELECT + TRACK SEARCH >>|**
jumps forward and **BEAT SELECT + |<< TRACK SEARCH** back by N beats. The position inside the beat is kept:
a jump from 0.3 of a beat lands 0.3 into the beat N beats away.

N is the jump size. Once a size was selected (see Jump size) that explicit size is used. Until then
N is the auto beat-loop size last used: BEAT 1/2/4/8 sets it (the loop starts as stock; RELOOP/EXIT
leaves it, MAIN keeps the size in `0x0CE6D155`), and the mod remembers it across a CALL restart or
a track load. 4 beats until a size was used. Whole beats, also in fraction mode. The message
`BEAT JUMP +4` / `BEAT JUMP -2` shows for 1.5 s (sizes 1, 2, 4, 8, 16, 32).

## Jump size
Hold **BEAT SELECT** and press **BEAT 1 / 2 / 4** to set the jump size to 1 / 2 / 4 beats, or **BEAT 8**
for 8. Pressing BEAT 8 again while the size is 8 steps to 16, then 32, then back to 8. The message
`JUMP SIZE n` shows. No loop starts: the combo is hidden from the stock key handlers
(`c850_ui_shift_k1`, which also undoes the BEAT SELECT fraction toggle), and `hot_cues` (pads) and
`loop_roll` (roll start) ignore BEAT presses while BEAT SELECT is held. The selection lives in RAM
only (back to following the auto loop size after a restart of the payload) and wins over the auto
beat-loop size once made. Sizes 16 and 32 go through the same target, range and FAR handling.

The stock TRACK SEARCH does not run on the combo (no track change): BEAT SELECT and TRACK SEARCH are
hidden from the stock key handlers until released (`c850_ui_shift` also undoes the fraction-mode toggle
of the BEAT SELECT press), and TRACK SEARCH alone is stock. SEARCH (`<<` / `>>`) is not used by this mod.

## Target
The grid window in RAM (`0x0C9D2578`: 1000 beats of `{beat_in_bar, BPM*100, time_ms}`, never paged
by this mod) gives the beat i of the read position and the fraction f = (pos - t[i]) / (t[i+1] -
t[i]) in 16.16. The target is `t[j] + f * (t[j+1] - t[j])` for beat j = i +- N, in 84-sample blocks
(`(ms * 21 + 20) / 40`), from the per-beat times: variable-tempo grids are exact, not N x the
current BPM. The position is read from the feeder's read pointer (`c850_read_pos`) in the tick that
does the jump, so the phase is the phase of that moment.

## Loop Move
While a loop plays, the same combo moves the **whole loop** by N beats (N = the jump size, forward
with TRACK SEARCH >>|, back with |<< TRACK SEARCH) and the playhead by the same number of frames: the phase inside
the loop and the loop length stay, and the loop stays active. The message is `LOOP MOVE +4` /
`LOOP MOVE -2` (sizes 1, 2, 4, 8, 16, 32).

It runs when a USB loop plays (`0x0CE6D0ED == 1`, state 4, forward, audio state 3, `0x0C7F6674 == 1`)
and `loop_roll` is not rolling (`loop_roll_busy()`, a weak symbol like `hot_cues_goto`; `loop_roll`
supplies it).
1. The grid gives the new in: `beat_jump_target(in * 7, +-N)` (the same phase of the target beat,
   rounded to the nearest frame so a move forth and back returns to the same frame). The frame delta
   d = in' - in moves the out too: out' = out + d. Refused when out' is past the track end.
2. In one IRQ-masked section (`c850_irq_save`): the in record is rebuilt by MAIN's builder
   `0x0C0F01DC(ring sector of in')` (frame, track, M/S/F, ring sector `0x0C7F64A8`); the read pointer
   moves with `c850_ring_jump(pos + 7 d)` (same phase in the loop, clears the loop segments, which the
   ISR rebuilds from the new records for loops under 0x466 frames); both out records (A `0x0C7F64B0`,
   B `0x0C7F64C4`; the feeder uses A while `0x0C7F64E1 == 0`, else B) and the request word
   `0x0C7F64DC` get out' with track and M/S/F (`0x0C005CC8`), the byte and the ring sector of out'.
   The loop wrap seeks to the start of the in record's ring sector, so it jumps to the new in.
3. After it, the beat-resize references `0x0CE6CA90` / `0x0CE6CA8C` and the last auto out
   `0x0CE6D1C0` move by d when they are set (BEAT 1/2/4/8 inside the loop resize from the moved loop).
`0x0C7F64E1`, `0x0C7F6674` and `0x0C7F6677` are left alone.

Checked first, refusal with nothing changed (`BEAT JUMP: FAR`): the sector table holds in' and out' at
the computed ring sectors, in' is not before the frame of the ring's behind start (`0x0C7F6460`), out'
keeps 8 sectors before the write index (`0x0C7F645E`), and the playhead can follow (`c850_ring_jump`).
The builder exits without writing when the slot's track key is newer; the in frame is compared
afterwards and a failure (or a refused pointer move) rebuilds the old in record. There is no hot_cues
fallback for a loop.

`quant_loops` (not verified): a block loop's out hook returns "not mine" while `C850_LOOP_IN_FRAME`
differs from its recorded in frame, until its tick re-derives from the new records; a whole-beat move
keeps the grid alignment. This mod does not depend on it.

## Seek
1. `c850_ring_jump(block)` (`mods/payload/common/c850_loop_out.c`, as Beat Sync, quant_loops' wraps
   and loop_roll use it): block-precise and IRQ-safe, when the target audio is in the PCM ring
   (ahead while buffered, up to 1000 sectors behind). No gap.
2. Otherwise `hot_cues_goto(frame)` (new in `mods/hot_cues`, linked only when hot_cues is built):
   the CALL restart of a hot-cue jump out of the ring (180-sector prefill, PLAY presses until the
   deck plays). Frame precise, the audio restarts after the ring refills (about a second in the
   emulator).
3. Without hot_cues: `BEAT JUMP: FAR`. Never a silent retry.

## Refusals (message, no movement)
| Message | Cause |
|---|---|
| `BEAT JUMP: PLAY ONLY` | not playing (paused, cued, searching, reverse) |
| `BEAT JUMP: LOOP ON` | a loop is active and cannot be moved: `loop_roll` is rolling, reverse, or the loop records do not describe the playing loop (in sector, playhead outside the loop) |
| `BEAT JUMP: NO GRID` | no grid, not a USB track, or the grid is not the deck's tempo grid (same proof as `quant_loops_grid_ok`: the base BPM word equals a nearby beat's BPM in tenths), or the position is before the first beat |
| `BEAT JUMP: OUT OF GRID` | the target beat is outside the resident window or the grid, or past the track end (a loop move: the new in is before the track start or the new out past its end) |
| `BEAT JUMP: FAR` | outside the ring and hot_cues is not built; a loop move whose new in or out is not in the ring |

CD tracks: the keys are stock.

## How
- `beat_jump_keys` (`0x0C0ED038` -> `c850_ui_keys`) and `beat_jump_tick` (`0x0C0EC838` ->
  `c850_ui_tick`): the shared key filter chain and state tick. The filter only queues the press;
  the jump runs in the tick hook (player context), as hot_cues does.
- `beat_jump_flash`: `c850_ui_flash_hook` on the `display_stage_bpm` tail (one 16-byte trampoline slot).
- Self-contained: its own window reads and trust gate (no dependency on quant_loops or the
  quantize switch); the only cross-mod symbols are the weak `hot_cues_goto` and `loop_roll_busy`.

Evidence counters for tests: `beat_jump_presses`, `_jumps`, `_restarts`, `_refused`,
`_last_from`, `_last_to`, `_last_beats`, `_last_why`, `_size_sets` (size selections), `_size`
(the effective jump size in beats), `_loop_moves` (loops moved), `_last_loop_in` / `_last_loop_out`
(the new in and out frames of the last loop move).

## CDJ-350 messages
On the CDJ-350 (`cdj350/`) the messages (`BJUMP +4`, `LMOVE -8`, `JUMP SIZE 16`, `BJ: NO GRID`) take
row 1, the track title, for 1.5 s; row 2 (artist, album, waveform) stays. `beat_jump_flash` (pool
`0x0C0654F4`, `c350_ui_panel_pack` in `payload/common/c350_ui.c`, shared with `loop_resize_flash`)
draws them into the row 1 cells just before MAIN packs the cells into the panel pages. The UTILITY
list, which shows the jump size itself, is not covered. Emulator tested only
(`tests/test_cdj350_messages.py`).

## Use
```sh
.venv/bin/python mods/patch_update.py --model cdj850 C850MAIN.UPD C850MAIN_MOD.UPD beat_jump hot_cues
```
Tests: `tests/test_cdj850_beat_jump.py`.
