# master_tempo

**Experimental. Tried on a deck on 2026-12-29: no noticeable improvement**, so it is not offered in
the patcher. The figures below are bench measurements only.

The DSP stretches time by playing at 1x and jumping when it has drifted too far from the
tempo. It prefers a jump between two matching points of the waveform, with a long crossfade.
When it finds none before a drift limit, it jumps by exactly that limit with a crossfade of
about 6 ms, whatever the waveform. That roughens bass and chords.

This mod only raises the drift limits (three words of the table at `Y:$3E0`, written by DSP
boot segment 3), so the search runs longer. No DSP code changes.

| Tempo change | Stock base | Mod base |
|---|---|---|
| over 25 % | `0x632` (18 ms) | `0x960` (27 ms) |
| 10 to 25 % | `0x5F3` (17 ms) | `0x960` (27 ms) |
| 0.8 to 10 % | `0x328` (9 ms) | `0x6A4` (19 ms) |

The limit also grows with the tempo change, as in stock. Below 0.8 % nothing changes.

Measured on the emulated DSP with synthetic music (needs the displacement fix in
cdj-850-emulator PR 92):

- No fixed-length jumps from 3 to 14 % either way; at +6 % about two thirds of stock's are.
- A 50 Hz tone comes out with about 45 dB less stray energy at -8, +3 and +6 %, 35 dB less at +14 %.
- Chords don't improve. Hi-hats measured slightly worse at +6 %.
- The largest jumps grow from about 16 to 25 ms at +6 %. Kick timing stays as tight as stock.
