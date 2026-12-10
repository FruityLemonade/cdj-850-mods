# beat_jump (CDJ-850 MAIN 1.13): Beat Jump on BEAT SELECT + SEARCH

Prototype, default off. While a USB track with a rekordbox grid plays, **BEAT SELECT + SEARCH >>**
jumps forward and **BEAT SELECT + SEARCH <<** back by N beats. The position inside the beat is kept:
a jump from 0.3 of a beat lands 0.3 into the beat N beats away.

N is the auto beat-loop size last used: BEAT 1/2/4/8 sets it (the loop starts as stock; RELOOP/EXIT
leaves it, MAIN keeps the size in `0x0CE6D155`), and the mod remembers it across a CALL restart or
a track load. 4 beats until a size was used. Whole beats, also in fraction mode. The message
`BEAT JUMP +4` / `BEAT JUMP -2` shows for 1.5 s.

The stock SEARCH does not run on the combo: BEAT SELECT and SEARCH are hidden from the stock key
handlers until released (`c850_ui_shift` also undoes the fraction-mode toggle of the BEAT SELECT
press), and SEARCH alone is stock.

## Target
The grid window in RAM (`0x0C9D2578`: 1000 beats of `{beat_in_bar, BPM*100, time_ms}`, never paged
by this mod) gives the beat i of the read position and the fraction f = (pos - t[i]) / (t[i+1] -
t[i]) in 16.16. The target is `t[j] + f * (t[j+1] - t[j])` for beat j = i +- N, in 84-sample blocks
(`(ms * 21 + 20) / 40`), from the per-beat times: variable-tempo grids are exact, not N x the
current BPM. The position is read from the feeder's read pointer (`c850_read_pos`) in the tick that
does the jump, so the phase is the phase of that moment.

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
| `BEAT JUMP: LOOP ON` | a loop is active (Loop Move is out of scope) |
| `BEAT JUMP: NO GRID` | no grid, not a USB track, or the grid is not the deck's tempo grid (same proof as `quant_loops_grid_ok`: the base BPM word equals a nearby beat's BPM in tenths), or the position is before the first beat |
| `BEAT JUMP: OUT OF GRID` | the target beat is outside the resident window or the grid, or past the track end |
| `BEAT JUMP: FAR` | outside the ring and hot_cues is not built |

CD tracks: the keys are stock.

## How
- `beat_jump_keys` (`0x0C0ED038` -> `c850_ui_keys`) and `beat_jump_tick` (`0x0C0EC838` ->
  `c850_ui_tick`): the shared key filter chain and state tick. The filter only queues the press;
  the jump runs in the tick hook (player context), as hot_cues does.
- `beat_jump_flash`: `c850_ui_flash_hook` on the `display_stage_bpm` tail (one 16-byte trampoline slot).
- Self-contained: its own window reads and trust gate (no dependency on quant_loops or the
  quantize switch); the only cross-mod symbol is the weak `hot_cues_goto`.

Evidence counters for tests: `beat_jump_presses`, `_jumps`, `_restarts`, `_refused`,
`_last_from`, `_last_to`, `_last_beats`, `_last_why`.

## Use
```sh
.venv/bin/python mods/patch_update.py --model cdj850 C850MAIN.UPD C850MAIN_MOD.UPD beat_jump hot_cues
```
Tests: `tests/test_cdj850_beat_jump.py`.
