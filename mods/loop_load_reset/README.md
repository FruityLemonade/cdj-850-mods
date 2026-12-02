# CDJ-850 loop load reset (stock fix)

Loading a track clears the previous track's loop. Fixes [#55](https://github.com/FruityLemonade/cdj-850-emulator/issues/55).

## The stock bug

Set a beat loop, pause, then load another track. Unmodified v1.13 firmware carries the loop over:

- **RELOOP/EXIT stays lit**, and pressing it starts the old loop (same length) on the new track.
- On hardware the BEAT button of the old loop length keeps blinking.

Seen on two decks (one stock v1.13), reproduced in the emulator.

## Cause

`player_track_load` (`0x0C0D7ED6`) sets `player_state` = 2 (loading) and ends with `player_loop_exit` (`0x0C0DB2E8`). That is RELOOP/EXIT's exit, which keeps the loop for a later RELOOP:

| Byte | Meaning | After stock exit |
|---|---|---|
| `0x0CE6D0ED` | loop active | cleared |
| `0x0C1E1088` | auto-loop beats (1/2/4/8) | moved to `0x0CE6D155`, cleared |
| `0x0CE6D155` | beat count RELOOP restores | old beats |
| `0x0CE6D0EC` | a cue/loop point exists (enables RELOOP/MEMORY) | **kept** |
| `0x0CE6D0EE` | loop flag 2 | **kept** |

## The patch

One pool-word redirect, no hook and no cave bytes:

| Patch | Pool word (reader) | Payload routine | Does |
|---|---|---|---|
| `loop_load_reset` | `0x0C0D8320` (`0x0C0D829A`) | `loop_load_reset_exit` | calls `player_loop_exit`, then clears `0x0CE6D0EC`, `0x0CE6D0EE`, `0x0CE6D155` and `0x0C1E1088` |

After the load the deck is in the state of a fresh boot's first load. RELOOP/EXIT itself is unchanged.

## Results

Emulator (GRID128 4-beat loop, pause, load GRID96, driven with `scripts/debug/cdj850_trace.py`):

| | `D0EC` | `D0EE` | `D155` | beats | RELOOP LED | RELOOP on the new track |
|---|---|---|---|---|---|---|
| stock | 1 | 1 | 4 | 0 | lit | old 4-beat loop |
| `loop_load_reset` | 0 | 0 | 0 | 0 | off | nothing |

With the mod, a new 4-beat loop on the new track, EXIT and RELOOP on the same track behave as stock. The same holds with every Experimental-build mod flashed together.

Hardware (CDJ-850, Experimental build + `loop_load_reset`, label `1.16`): the #55 sequence (BEAT 4 loop, pause, load another track, PLAY) no longer leaves BEAT 4 blinking or RELOOP lit.
