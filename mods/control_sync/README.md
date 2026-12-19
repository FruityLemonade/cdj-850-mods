# CONTROL-Port Sync (`control_sync`, CDJ-850 Experimental)

Direct deck-to-deck Tempo Sync, Beat Sync, Quantized Play, and INFO Page 2 phase meter between two
CDJ-850s over a single **3.5 mm mono (TS) control cable**, with no PC or USB-B bridge. Supports
rekordbox USB-A sticks directly and transfers mastership automatically to the playing deck.

Status: **experimental** (static/SH-2A/emulator tested; real-hardware oscilloscope bench test pending).

## Wiring

- Connect both decks' `CONTROL` mini-jacks (`JA2002`) with a 3.5 mm mono (TS) cable.
- **Common ground required:** On the CDJ-850, `JA2002` pin 1 (Sleeve) is `CONT2` (`PF14`, pulled up
  to ~5 V through `R147 = 10 kΩ`), **not** `GNDD`. Both CDJ-850s must share a common ground — e.g.
  via their `AUDIO OUT` RCA cables connected to the same mixer (matching Pioneer Relay Play).

## Controls

- **`UTILITY` → `CONTROL SYNC`:** `OFF` (default, preserves stock Relay Play / Fader Start) / `ON`.
  Persisted in `PIONEER/MODSET.DAT` (`0x40000u`), with RAM fallback when no stick is mounted.
- **`BEAT SELECT + TEMPO`:** toggle Tempo Sync on the follower.
- **`BEAT SELECT + INFO`:** toggle Beat Sync on the follower.
- **`BEAT SELECT + MASTER TEMPO`:** manually claim `MASTER` (emits `PULSE_CLAIM` `165 ms`; shows
  `NOT PLAYING` or `NO BEAT GRID` if ineligible).
- **`INFO` Page 2:** scrolling beat phase meter.

If `usbb_link` is also mounted, `usbb_link` takes priority and `control_sync` yields automatically.

## RC-Safe Single-Wire Protocol

Stock `CONT1` has `R148 = 220 kΩ` pull-up and `C492 + C2074 + C2077 = 0.1101 µF`
(`τ_fall ≈ 0.11 ms`, `τ_rise = 24.2 ms`, nominal `t_rise ≈ 14.7 ms`, worst-case `8.5–25.9 ms`).
Pulse widths are sized for `t_rise ∈ [0, 28] ms` with no per-deck calibration:

| Event | TX LOW | RX window |
| --- | --- | --- |
| Beat 2, 3, 4 | 4 ms | 2..35 ms |
| Downbeat (Beat 1) | 40 ms | 38..72 ms |
| Stop / Pause | 80 ms | 76..115 ms |
| Claim Master | 165 ms | 120..220 ms |

Widths `> 220 ms` are ignored as stuck-LOW faults. See
[docs/cdj850-control-sync-design.md](../../docs/cdj850-control-sync-design.md) for full details.
