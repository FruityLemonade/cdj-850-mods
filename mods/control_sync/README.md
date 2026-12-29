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

Widths `> 220 ms` are ignored as stuck-LOW faults.

## Bench Telemetry (`UTILITY` → `CONTROL DIAG`)

When `CONTROL SYNC` is `ON`, a second `UTILITY` item (`CONTROL DIAG`) appears right after it and
reports the exact `PF15` (`CONTI1`) pulse widths and RC rise times measured by the SH7263 every
1 ms — with zero probe loading or external scope required. Press the encoder to cycle pages:

| Page | Format | Meaning |
| --- | --- | --- |
| 0 | `TR <last>/<max> <R> P:<H\|L>` | Local TX release RC rise time (`ms`), role (`L`/`M`/`F`), live `PF15` level |
| 1 | `BT <min>-<max> #<cnt>` | Received `BEAT` pulse widths (`ms`) and count (`BT --/-- #0` when empty) |
| 2 | `DB <min>-<max> #<cnt>` | Received `DOWNBEAT` pulse widths (`ms`) and count (`DB --/-- #0` when empty) |
| 3 | `L:<last> S:<stop> C:<claim>` | Last RX/fault width, last `STOP` width, last `CLAIM` width (`--` when 0) |
| 4 | `BAD:0 F:<f> X:<x>` / `B:<n>(<w>) F:<f> X:<x>` | Unclassified deadband pulses (and last width), stuck-LOW faults, TX collisions |
| 5 | `M:<bpm> <ms>ms` / `F:<bpm> <ms>ms` / `BPM --.-- --ms` | Live TX (master) or decoded RX (follower) BPM and beat period |
| 6 | `RESET STATS` | Press encoder to zero all counters and return to Page 0 |

- **Single-deck RC rise check:** enable `CONTROL SYNC`, play a gridded track, and read Page 0
  (`TR <last>/<max>`); if `t_rise > 35 ms`, Page 0 still shows the measured rise time alongside
  `X:<x>` on Page 4.
- **Two-deck pulse-width check:** connect both decks with the 3.5 mm TS cable and shared RCA
  ground, play/pause/claim on the master, and inspect Pages 1–5 on the follower.
- **Measured on real CDJ-850 hardware:** `TR 12/12 ms`, `BT 15–16 ms`, `DB 51–52 ms`, `S:91 ms`,
  `BAD:0 X:0` (`11–12 ms` rise time with `1 ms` jitter; `13–24 ms` margin inside every window).

## Sync Accuracy

- **Local deck clock (`c850_phase_meter.c`, shared with `usbb_link`):** `pm_grid_clock()` reads
  `c850_read_pos()` (`1.9 ms` PCM block resolution, rounded to `±0.5 ms`) while playing, with
  `C850_PLAY_FRAME` fallback when cued/paused or if the ring pointer is out of bounds.
- **Tighter Beat Sync windows (`c850_tempo_sync.c`, shared with `usbb_link`):** `BEAT_DEADBAND = 16`,
  `BEAT_LOCK_WINDOW = 40`, `BEAT_UNLOCK_WINDOW = 64` (1/1024-beat units).
- **Adaptive multi-beat BPM estimator (`control_sync.c`):** averages beat timestamps over a sliding
  `K = 1..8` beat window (resetting to `K = 1` on `> 3.0 ms` pitch-fader moves and resetting the
  window on `> 15%` outliers so hot cues never skew the span) and extrapolates phase in `1/16 ms`
  units (`csync_peer_period_x16`).

See [docs/cdj850-control-sync-design.md](../../docs/cdj850-control-sync-design.md) for full details.
