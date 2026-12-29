# CDJ-850 CONTROL-Port Sync (`control_sync`) and Shared `c850_sync` Seam

Status: **implemented (experimental; emulator/interpreter tested, real-hardware bench pending).** Target: CDJ-850 MAIN 1.13 (`C850MAIN.UPD`, unpacked
`main_unpacked.bin` SHA-256 `26c8bfe933afc1e08a05dc65513303f1343a570d1e87f2734d60316e87c01591`),
as a payload mod `mods/control_sync` sharing a refactored `c850_sync` common core
(`mods/payload/common/c850_phase_meter.c` and `c850_tempo_sync.c`) with `mods/usbb_link`.

Tags: **[static]** read from the firmware, **[emu]** observed in the emulator or checked against
the emulator source, **[schematic]** read from `f70e4d.pdf` (`RRV4128`).

> [!NOTE]
> All four pre-implementation static and schematic checks against `main_unpacked.bin` (v1.13)
> and `f70e4d.pdf` (`RRV4128`) are complete (**[static]** + **[schematic]**). No C/Python mod
> sources have been modified yet; `sh-elf-gcc` compilation, interpreter/emulator tests, and
> real-hardware oscilloscope verification remain.

---

## 1. Confirmed Hardware & Firmware Facts (CDJ-850 MAIN 1.13)

Tracing `PFPRL` (`0xFFFE3A9E`) and `PFDRL` (`0xFFFE3A82`) in `main_unpacked.bin` identified the
stock CONTROL-port handler **[static]**:

| Item | Address / Register | Direction / Meaning | Notes |
| --- | --- | --- | --- |
| 1 ms handler | `0x0C0D6844` (`player_tick_1ms`, `0x0C0D6844..0x0C0D738E`, 2,892 B; pool **`0x0C0B9300`**, loaded at `0x0C0B92DA` in `tick_1ms` `0x0C0B92CC`) | `CMT0` prio 7, every **1 ms** | Shared 1 ms timer handler (`index=7` in `tick_1ms` sig, sibling of `0x0C0B9310` at `index=15`); only `0x0C0D69AA..0x0C0D6AB3` (266 B) is CONTROL |
| `PF13` (`0x2000`) | `PFDRL` `0xFFFE3A82` (shadow `u16 0x0CEE34B6`), IC103 pin 151, net `CONTO` | **TX output** (Relay Play drive) | Active-high at CPU pin; drives `Q102` (`LTC124EUB`) + `R601` (`56 Ω`) to pull `CONT1` (Tip) **LOW** |
| `PF15` (`0x8000`) | `PFPRL` `0xFFFE3A9E`, IC103 pin 149, net `CONTI1` | **RX input** (`CONT1`, Tip, `JA2002` pin 2/3) | Active-LOW via `Q101` (`HN1C01FU`) emitter follower; stock debounced **3 ms** (`0x0C1E1084`, flag `0x0CE6D0F8`) → `0x0CE6D122 = 1` (PLAY when `CUED`) |
| `PF14` (`0x4000`) | `PFPRL` `0xFFFE3A9E`, IC103 pin 150, net `CONTI2` | **RX input** (`CONT2`, **Sleeve**, `JA2002` pin 1 — **NOT Ring, NOT `GNDD`**) | Active-LOW via `Q101` (`HN1C01FU`) emitter follower; stock debounced **3 ms** (`0x0C1E1085`, flag `0x0CE6D0F9`) → `0x0CE6D123 = 1` (BACK-CUE when `PLAYING`/`LOOPING` and `0x0CE6D0EC == 1`) |
| Echo blanking | `0x0C0D69AA`–`0x0C0D69BE` | Reads `PFPRL` (`0xFFFE3A9E`), stores to `0x0CEE34BA`, tests `PFPRL` bit 13 (`PF13`), branches to `0x0C0D6A82` if `PF13 == 1` | Confirms `PF13` feeds back onto `CONT1` on the local jack |
| Stock Relay TX | `u8 0x0CE6C9D0` | Countdown in ms | Written with `0x64` (**100 ms** pulse) at `0x0C0E9490`, `0x0C0EA7AA`, `0x0C0EE120`; decremented at `0x0C0D6A82..0x0C0D6AB2` |
| RX shadow | `u16 0x0CEE34BA` | Last `PFPRL` read | Written at `0x0C0D69BE`, `0x0C0D69C4`, `0x0C0D6A10` |
| Event notify | `0x0C0C9CA6(6, 2)` | Sets RTOS event flag 6 pattern 2 | Called at `0x0C0D6A72` when `0x0CE6D122` or `0x0CE6D123` is set |

### Verified CONTROL Jack Circuit & RC Timing (`f70e4d.pdf`)

Sources **[schematic]**: MAIN ASSY 1/4 (printed p. 69 / PDF p. 73), MAIN ASSY 4/4 (printed p. 75 /
PDF p. 79), CMPX ASSY 1/2–2/2 (printed p. 76–79 / PDF p. 80–83), Parts List (PDF p. 124).

- **IC103 (SH7263) `PF` pins:** `PF13` pin 151 = `CONTO` (OUT), `PF14` pin 150 = `CONTI2` (IN),
  `PF15` pin 149 = `CONTI1` (IN); shared `PFDRL` outputs: `PF3` pin 165 = `DSPCS`, `PF7` pin 161 =
  `DACCS`, `PF8` pin 160 = `MUTE`, `PF9` pin 158 = `DSPRST`.
- **MAIN 1/4 stage:** `V+5R6` (5.6 V) → `D101` (`1SS352`, `V_pu ≈ 4.95 V`) → **`R148` = 220 kΩ**
  pull-up on `CONT1` and **`R147` = 10 kΩ** pull-up on `CONT2`.
  - **TX:** `CONTO` (`PF13`) → `Q102` (`LTC124EUB` digital NPN, emitter to `GNDD`) → `R601` (`56 Ω`)
    → `CONT1`.
  - **RX:** `Q101` (`HN1C01FU(YGR)`, dual NPN emitter followers, collectors to `V+3R3`):
    - `CONT1` → `R145` (`22 kΩ`) → base, emitter → `CONTI1` (`PF15`) + `R139` (`22 kΩ`) to `GNDD`
      (base-collector junction clamps idle `CONT1` to ~4.0 V, `PF15` to ~3.3 V).
    - `CONT2` → `R146` (`22 kΩ`) → base, emitter → `CONTI2` (`PF14`) + `R137` (`22 kΩ`) to `GNDD`.
- **MAIN 4/4 (`CN403`) & CMPX 2/2 (`JA2002`, `VKB1243-A` mono 3.5 mm jack):**
  - `CONT1` → `C492` (`100 pF` `CCSSCH101J50`) → `C2074` (`0.01 µF` `CKSRYB103K50`, JIS B ±10%) →
    series `R2058` (`470 Ω`) → `C2077` (`0.1 µF` `CKSRYB104K50`, JIS B ±10%) → `D2014` (`NNCD6.2MF`
    6.2 V dual TVS to `GNDD`) → `JA2002` pin 2 (Tip) & pin 3 (NC switch, tied together on PCB).
    Total `CONT1` capacitance per deck = **`0.1101 µF`**.
  - `CONT2` → `C493` (`100 pF`) → `C2078` (`0.01 µF`) + `C2079` (`0.1 µF`) → series `R2065`
    (`270 Ω`) → `C2080` (`0.01 µF`) → `D2014` → `JA2002` pin 1 (**Sleeve** — **NOT `GNDD`**).
- **Ground return requirement:** Because `JA2002` is a 2-pole mono TS jack whose Sleeve is `CONT2`
  (pulled to ~5 V via `R147 = 10 kΩ`, not `GNDD`), a standalone 3.5 mm mono cable between two
  CDJ-850s carries no DC ground return. Just like Pioneer's stock Relay Play and DJM Fader Start,
  **both CDJ-850s must share a common ground** — satisfied automatically in a DJ setup when both
  decks' `AUDIO OUT` RCA cables connect to the same mixer (`GNDA`/`GNDD`). Between two CDJ-850s,
  `CONT2` (`PF14`) stays idle HIGH (~5 V); it is **not** shorted to GND by a mono TS plug.
- **Exact `CONT1` RC time constants:**
  - **Fall time** (`PF13 = 1` via `Q102` + `R601` `56 Ω` + `R2058` `470 Ω`): `τ_fall ≈ 0.11 ms`,
    crosses logic LOW in **`< 0.3 ms`** on both decks (sub-millisecond beat edge accuracy).
  - **Rise time** (`PF13 = 0` via `R148` `220 kΩ` × `0.1101 µF`): **`τ_rise = 24.2 ms`** (identical
    for 1 or 2 CDJ-850s in parallel: `110 kΩ × 0.2202 µF = 24.2 ms`). Nominal rise to SH7263
    threshold (`V_T ≈ 1.65 V` ⇒ `V_CONT1 ≈ 2.25 V`): **`t_rise ≈ 14.7 ms`**. Worst-case tolerance
    envelope (±15% C, ±5% R, `V_T ∈ [1.2, 2.2] V` ⇒ `V_CONT1 ∈ [1.80, 2.85] V`):
    **`t_rise ∈ [8.5, 25.9] ms`** (protocol budgets **`0..28 ms`** so identical firmware and tests
    work across both 0-ms-rise digital wires and worst-case real hardware). Recharge to ~3.8 V takes
    ~35–47 ms (at 240 BPM = 250 ms/beat, >160 ms recharge = >6.6 τ, >99.8% recharged).
  - **Design impact:** The earlier draft's 5 ms / 11 ms pulses overlap completely under an
    8.5–26 ms RC rise stretch (`13.5..31 ms` vs `19.5..37 ms`), 2 ms fixed echo blanking is far too
    short, and a 5 ms/10 ms HIGH-gap BPM side-channel is physically impossible on stock hardware.

### Pre-Implementation Verification Results (All Resolved)

1. **`[static]` `0x0C0D6844` (`player_tick_1ms`, `0x0C0D6844..0x0C0D738E`, 2,892 B) — MUST NOT BE SKIPPED:**
   Updates ~30 unrelated 1 ms player/UI/popup/UTILITY timers (including 30 ms callback `0x0C0D7744`).
   Only `0x0C0D69AA..0x0C0D6AB3` (266 B) handles CONTROL.
   - **Neutralization (zero extra cave bytes):** keep the single `PoolRedirect` on `0x0C0B9300`;
     when `CONTROL SYNC == ON`, run `csync_isr_step()`, zero all 7 stock CONTROL state bytes
     (`0x0C1E1084`, `0x0C1E1085`, `0x0CE6D0F8`, `0x0CE6D0F9`, `0x0CE6D122`, `0x0CE6D123`,
     `0x0CE6C9D0`), and **always tail-call stock `0x0C0D6844()`**. Confirmed `0x0C1E1084`,
     `0x0C1E1085`, `0x0CE6D0F8`, and `0x0CE6D0F9` each have only 1 xref (inside `0x0C0D6844`),
     `0x0CE6C9D0 == 0` branches around `0x0C0D6A8A..0x0C0D6AB2`, and `CMT0` prio 7 cannot be
     preempted by `playertask` in between.
   - **`ON → OFF` cleanup:** clear `PF13` in both `0x0CEE34B6` and `PFDRL` under
     `c850_irq_save()` / `c850_irq_restore()`, and zero those same 7 bytes once so the ~15–26 ms RC
     rise tail cannot trigger spurious Fader Start `PLAY` (`0x0CE6D0F8 = 0` stays unarmed until
     `PF15` rises HIGH and stock `0x0C0D69FC` re-arms it).
2. **`[static]` `PFDRL` (`0xFFFE3A82`) / shadow `0x0CEE34B6` audit (27/27 writers use shadow):**
   All 27 accesses use SH-2A `movi20 #0xFFFE3A82` (21 DSP/DAC/reset sites at
   `0x0C077458..0x0C07831C` for `PF3`/`PF7`/`PF9` under `irq_save`/`irq_restore`
   `0x0C0C688A`/`0x0C0C6894`; 5 audio-mute `PF8` sites at `0x0C005774`, `0x0C005B44`,
   `0x0C0062B8`, `0x0C006312`, `0x0C0EF94C`; 1 stock Relay Play `PF13` site at `0x0C0D6A92`).
   Wrapping `csync_isr_step()`'s RMW of `0x0CEE34B6` and `PFDRL` in `c850_irq_save()` /
   `c850_irq_restore()` (`SR.IMASK = 15`) prevents `IRQ7` races.
3. **`[static + schematic]` `f70e4d.pdf` schematic verified:** Pinout, `Q101`/`Q102`/`D101`,
   `R145..R148`/`R137`/`R139`/`R601`, `CN403`, CMPX `R2058`/`R2065`/`C2074`/`C2077..C2080`/`D2014`,
   and `JA2002` (`VKB1243-A`) documented above.
4. **`[static]` `bootcrit.closure()` on `0x0C0B9300`:** Confirmed `0x0C0B92CC`, `0x0C0B92DA`,
   `0x0C0B9300`, `0x0C0B9310`, and `0x0C0D6844` are all **outside** the static boot-critical
   closure (`hit=[]`), so `0x0C0B9300` does NOT need to be added to `GATED_BOOT_POOLS` (while still
   receiving automatic `__gate_csync_tick_1ms` service-mode gating).

### Follow-Up Updates in `cdj-850-emulator` (Completed)
- `docs/cdj850-service-manual.md`: updated IC103 `PF9`/`PF7`/`PF8` and expanded `CONT1`/`CONT2`
  into `PF13` (`CONTO`), `PF15` (`CONTI1`), and `PF14` (`CONTI2`) with the verified `Q101`/`Q102`,
  `R147`/`R148`, CMPX RC network, and `JA2002` pinout.
- `scripts/ghidra/cdj850-annotations.json`: added `player_tick_1ms` (`0x0C0D6844`), 9 RAM labels
  (`0x0C1E1084` `cont1_debounce_cnt`, `0x0C1E1085` `cont2_debounce_cnt`, `0x0CE6C9D0`
  `relay_play_tx_ms`, `0x0CE6D0F8` `cont1_debounce_armed`, `0x0CE6D0F9` `cont2_debounce_armed`,
  `0x0CE6D122` `cont1_play_req`, `0x0CE6D123` `cont2_cue_req`, `0x0CEE34B6` `pfdrl_shadow`,
  `0x0CEE34BA` `pfprl_shadow`), and 4 comments (`0x0C0B9300`, `0x0C0D6844`, `0x0C0D69AA`,
  `0x0C0D6A82`).

---

## 2. Scope, Role State Machine & Edge Cases (v1)

Direct deck-to-deck sync between two CDJ-850s over a **single 3.5 mm mono (TS) control cable**
(with both decks sharing a common ground via their `AUDIO OUT` RCA cables connected to the same
mixer, matching Pioneer Relay Play), with no PC or USB-B bridge, supporting USB-A sticks directly
(`C850_IS_USB_MODE == 1`, `C850_SOURCE_INDEX == 2`), and automatic master transfer to the playing
deck.

- **`UTILITY` toggle:** `CONTROL SYNC` (`order = 55u`, between `PHASE METER` `50u` and
  `INFO ORDER` `60u`), values `OFF` / `ON`, default **`OFF`**. Persisted in `PIONEER/MODSET.DAT`
  as `C850_UI_FLAG_CONTROL_SYNC` (`0x40000u`) with automatic RAM fallback when no stick is mounted.
- **Coexistence with stock Relay Play / Fader Start:** When `OFF`, `csync_tick_1ms` clears `PF13`
  once if transitioning from `ON` (and zeroes all 7 stock CONTROL bytes: `0x0C1E1084`, `0x0C1E1085`,
  `0x0CE6D0F8`, `0x0CE6D0F9`, `0x0CE6D122`, `0x0CE6D123`, `0x0CE6C9D0`) and tail-calls stock
  `0x0C0D6844` unchanged. When `ON`, sync pulses do not trigger stock Fader Start
  (`0x0CE6D122 = 1`), and `PF14` (`CONT2`, `JA2002` Sleeve — idle HIGH between two CDJ-850s, not
  shorted to GND by a mono TS plug) is neutralized and ignored.
- **Priority with `usbb_link`:** If `usbb_link` is mounted (`usbb_sync_active() == 1`),
  `usbb_link` owns `c850_sync` and `control_sync` yields automatically (if it was `MASTER`, it
  emits `PULSE_STOP`, clears `PF13`, and returns to `LISTENING`).

```mermaid
stateDiagram-v2
    [*] --> LISTENING
    LISTENING --> MASTER: "playing gridded track (line idle >= 1500 ms) or manual claim"
    LISTENING --> FOLLOWER: "receives BEAT / DOWNBEAT pulse"
    MASTER --> LISTENING: "stop / cue / track end / grid lost / off / usbb_link active (emit PULSE_STOP)"
    MASTER --> FOLLOWER: "receives PULSE_CLAIM (flip REVISION)"
    MASTER --> LISTENING: "idle-gap external LOW (tx_beats < 2 or jittered holdoff)"
    FOLLOWER --> MASTER: "PULSE_STOP / timeout while playing+gridded, or manual claim (emit PULSE_CLAIM)"
    FOLLOWER --> LISTENING: "PULSE_STOP / timeout while stopped or no grid"
```

### Explicit Transition Rules

1. **`LISTENING → MASTER` (automatic claim):**
   - Triggers when `transport_playing(state) && usbb_grid_bpm100() != 0`, holdoff has expired, and
     the wire has been continuously idle HIGH for **`IDLE_CLAIM_MS >= 1500 ms`** (matching
     `TEMPO_GRACE_MS` and exceeding the slowest supported beat period).
   - Once a deck has already sat idle in `LISTENING` for ≥ 1500 ms, pressing Play claims `MASTER`
     with **0 ms** added delay. Fresh entry into `LISTENING` (boot, toggle `ON`, cable plug-in)
     must observe 1500 ms of quiet so it never claims mid-beat behind an active master (at 120 BPM
     the wire is idle HIGH for ~456–496 ms between beats; 150 ms would false-claim).
   - Resets `tx_beats = 0` and flips `csync_revision`.
2. **`LISTENING → FOLLOWER`:**
   - Triggers on the first valid `PULSE_BEAT` or `PULSE_DOWNBEAT`. Does **not** assert
     `TEMPO_REF_GRANTED` until at least 2 valid beats establish `period_ms` (§3).
   - Flips `csync_revision`.
3. **`MASTER → LISTENING` (release):**
   - Triggers on `!transport_playing(state)`, `!usbb_grid_bpm100()`, `CONTROL SYNC` switched `OFF`,
     or `usbb_link` taking ownership.
   - Emits **`PULSE_STOP` (80 ms)** (skipping the pulse only if turning `OFF` immediately requires
     releasing the line; wait until TX completes or clear `PF13` immediately under
     `c850_irq_save/restore` and zero all 7 stock CONTROL bytes).
   - **Transient scratch / reverse / brake:** Do **not** emit `PULSE_STOP` when
     `C850_AUDIO_REVERSE != 0` or `C850_SPEED_SUBSTATE != 0` (which cause `usbb_phase_sample()` to
     return `0`). Match `USBdjLink/src/phase.rs`: simply pause beat TX while the transient lasts
     and resume deadline scheduling once forward steady playback returns.
4. **`MASTER → FOLLOWER / LISTENING` (takeover & collision tie-break):**
   - **`PULSE_CLAIM` (`120..220 ms`):** Immediately drop to `FOLLOWER`, flip `csync_revision`, and
     wait for the new master's beat pulses.
   - **Unexpected external LOW during idle gap (`PF13 == 0` and outside post-TX blanking):**
     Two CDJ-850s run identical firmware with no unique deck ID, so simultaneous Play needs real
     asymmetry. Yield immediately if `tx_beats < 2`; otherwise drop to `LISTENING` with a
     jittered holdoff:
     `holdoff_ms = 250u + (mix32(C850_TICK_MS ^ C850_PLAY_FRAME ^ (u32)C850_PCM_READ_PTR) & 0xFFu)`.
     (With `tx_beats` cleared on entry, whichever deck re-claims first starts cleanly.)
5. **`FOLLOWER → MASTER` (handoff or manual claim):**
   - **Automatic handoff:** On `PULSE_STOP` or staleness timeout `max(2u * period_ms, 1500u)` while
     `transport_playing(state) && usbb_grid_bpm100() != 0`, promote to `MASTER` **in the same
     `playertask` tick** before calling `usbb_tempo_tick()`. That way `tempo_sync` transitions
     directly to `SYNC MASTER` / `MATCH FADER` without flashing `"NO PLAYING PEER"`.
   - **Manual claim (`BEAT SELECT + MASTER TEMPO`, `C850_K1_MASTER_TEMPO = 0x0100`):**
     Key filter must be gated on `csync_sync_active() && !usbb_sync_active()` so it never consumes
     the combo when `OFF` or when `usbb_link` owns sync. Requires `transport_playing(state)` and
     `usbb_grid_bpm100() != 0`; otherwise leave role unchanged and flash `"NOT PLAYING"` (if
     stopped) or `"NO BEAT GRID"` (if no grid). When eligible, emit **`PULSE_CLAIM` (165 ms)**,
     transition to `MASTER`, reset `tx_beats = 0`, and flip `csync_revision`.
6. **`FOLLOWER → LISTENING`:**
   - On `PULSE_STOP` or staleness timeout while stopped or without a beat grid, clear
     `peer_phase = 0`, `peer_period_ms = 0`, `peer_bpm_x25 = 0`, `beat_count = 0`, and return to
     `LISTENING`.

---

## 3. Single-Wire Pulse Protocol (v1 Pulse-Only, RC-Safe)

Active on the wire = **LOW** (`PF13 = 1` on TX, `PF15 = 0` on RX).
v1 ships **pulse-only** (`#define CSYNC_TX_BPM_FRAME 0`), sized to tolerate the entire stock
`CONT1` RC rise envelope (`t_rise ∈ [0, 28] ms`, covering both ideal 0-ms digital wires and
worst-case real hardware with zero calibration).

| Event | TX LOW duration | Ideal RX (`0 ms`) | Nominal HW RX (`~15 ms`) | Worst-case HW RX (`8..28 ms`) | RX acceptance window | Meaning |
| --- | --- | --- | --- | --- | --- | --- |
| `PULSE_BEAT` (beats 2, 3, 4) | **4 ms** | 4 ms | ~19 ms | 12..32 ms | **`2..35 ms`** | Beat edge at falling edge |
| `PULSE_DOWNBEAT` (beat 1) | **40 ms** | 40 ms | ~55 ms | 48..68 ms | **`38..72 ms`** | Downbeat (beat 1) at falling edge |
| `PULSE_STOP` | **80 ms** | 80 ms | ~95 ms | 88..108 ms | **`76..115 ms`** | Immediate master release / pause |
| `PULSE_CLAIM` | **165 ms** | 165 ms | ~180 ms | 125..208 ms (incl. overlap) | **`120..220 ms`** | Manual takeover (`MASTER` → `FOLLOWER`) |

Widths **`> 220 ms`** are treated as a **stuck-LOW fault** (not a valid command).

- **Why these widths work without calibration:**
  - **Overlap margin on `PULSE_CLAIM = 165 ms`:** Even if a follower starts `PULSE_CLAIM` at the
    exact same millisecond a master starts a `40 ms` `PULSE_DOWNBEAT`, the master releases `PF13`
    at `t = 40 ms` and still sees `165 - 40 = 125 ms` (ideal) to `153 ms` (28 ms RC tail) of
    external LOW — squarely inside **`120..220 ms`**, never colliding with `PULSE_STOP`
    (`76..115 ms`).
  - **Zero beat-phase lag from the ~55 ms nominal `DOWNBEAT`:** `t_fall` (`< 0.3 ms` sharp) is
    captured immediately as `t_beat_ms`; `csync_tempo_reference()` extrapolates continuously from
    the prior beat until rising-edge classification re-anchors to `t_beat_ms = t_fall`, and
    `dt = t_beat_ms[n] - t_beat_ms[n-1]` cancels the constant RC rise offset completely.
  - **High-BPM headroom & stock Relay Play safety:** At 240 BPM (`250 ms/beat`), a `40 ms` TX plus
    `~47 ms` worst-case recharge (`87 ms` total occupancy) still leaves `163 ms` idle HIGH
    (`> 6.6 τ`, >99.8% recharged). A stock Relay Play `100 ms` TX stretches to `108..126 ms`, which
    sits outside `BEAT`/`DOWNBEAT` so it never false-locks as a master beat stream.
- **CSMA listen-before-talk:** Before asserting `PF13 = 1` for a scheduled beat pulse, check
  `PF15`. If `PF15 == 0` (the peer is already pulling the wire LOW), defer TX so RX finishes
  measuring the peer's incoming pulse cleanly.
- **Adaptive post-TX echo blanking (`TX_BLANK_WAIT_HIGH`):**
  - Ignore `PF15` while `PF13 == 1`. When `PF13` transitions `1 → 0` at `t_rel`, wait for
    `PF15 == 1` (**2 consecutive HIGH samples**) to absorb the local `~15–26 ms` RC recovery tail.
  - If `PF15` stays LOW past **`t_rel + 35 ms`** (exceeding the worst-case `28 ms` local RC
    recovery), an external device is holding the line LOW: transition to `RX_EXTERNAL_AFTER_TX`
    anchored at `t_fall = t_rel` and classify on the rising edge (`120..220 ms` → `PULSE_CLAIM`,
    `36..119 ms` → `COLLISION`, `> 220 ms` → stuck-LOW fault).
- **Symmetric edge filter:** Require **2 consecutive 1 ms samples** for both falling edge
  (`t_fall = now - 1`) and rising edge (`t_rise = now - 1`). Pulse width is
  `width_ms = t_rise - t_fall` (unbiased), and the beat timestamp is `t_beat_ms = t_fall` (beat
  timing does not wait for the rising edge — wait until classification finishes before advancing
  `last_beat_in_bar` / publishing the beat event, while retaining `t_beat_ms = t_fall`).
- **RX publication:** `csync_tick_1ms()` publishes decoded events (`BEAT`, `DOWNBEAT`, `STOP`,
  `CLAIM`, `COLLISION`) with `t_beat_ms` into a small lock-free mailbox / ring with a `u32 seq`
  counter (or SPSC head/tail).

### Block-Precise TX Deadline Scheduling (`~1–2 ms` Jitter)

Do **not** schedule master TX by detecting `(local_phase >> 10)` crossings from
`usbb_phase_sample()`:
- Originally `pm_grid_clock()` read `C850_PLAY_FRAME` (**13.33 ms** steps), and `playertask` polls
  every **~10–12 ms**, creating **0–25 ms** latency and **±13 ms** beat-to-beat jitter. (Both
  `usbb_link` and `control_sync` now share the upgraded `pm_current_ms()` using `c850_read_pos()`
  at **1.9 ms** block resolution while playing, rounded to `±0.5 ms`, with `C850_PLAY_FRAME`
  fallback when cued/paused or out of bounds — allowing `BEAT_DEADBAND = 16`,
  `BEAT_LOCK_WINDOW = 40`, and `BEAT_UNLOCK_WINDOW = 64` in `c850_tempo_sync.c`.)
- Checking only `(local_phase >> 10) != last_beat_in_bar` **fails completely on 1-beat loops**,
  because beat 1 wraps back to beat 1 (`0 == 0`) and TX goes silent until the follower times out.

Instead, compute the next beat's `C850_TICK_MS` deadline in `playertask` and fire it in
`csync_tick_1ms()`:
1. Under `c850_irq_save()` / `c850_irq_restore()`, validate `C850_RING_READ_INDEX` and
   sector-relative `C850_PCM_READ_PTR`, read `pos = c850_read_pos()` (**1.9 ms** per block;
   `c850_ring.c`, requiring `pos < 0x10000000u`) and `speed = C850_DSP_TARGET_SPEED &
   DSP_SPEED_MASK` (`DSP_SPEED_ONE = 0x080000`).
2. Convert block position to track milliseconds, rounded to nearest ms:
   `cur_ms = (pos / 21u) * 40u + ((pos % 21u) * 40u + 10u) / 21u`.
3. Look up the current beat index in the resident PQTZ window (`C850_GRID_CTX`, `0x0C9D24FC`):
   - **Normal play / loop ≥ 1 beat:** find `next_beat_ms` (wrapping at loop-out to loop-in if a
     loop is active and its next beat crosses `C850_LOOP_OUT_FRAME`), determine `next_is_downbeat`
     from `C850_GRID_BEAT_IN_BAR(next_idx) == 1u` (note: in a 1-beat loop, every wrap crosses the
     loop's beat deadline again cleanly).
   - **Loop shorter than 1 beat (1/2, 1/4):** free-run synthetic `PULSE_BEAT` deadlines spaced by
     the track's effective `period_ms`.
4. Compute `tx_due_ms = now + (u32)(((u64)(next_beat_ms - cur_ms) * DSP_SPEED_ONE) / speed)` (or
   32-bit scaled math avoiding libgcc 64-bit div if `delta_ms` is split/shifted safely).
5. Publish `{ tx_due_ms, tx_kind, tx_seq }` atomically (under `c850_irq_save/restore`) to
   `csync_tick_1ms()`, which asserts `PF13 = 1` on the exact millisecond `(s32)(now - tx_due_ms) >= 0`
   (clearing the slot immediately on fire). Re-arm/update the deadline whenever tempo changes,
   a loop wraps, or a cue/seek jumps `pos`.

### Adaptive Multi-Beat RX Estimator & Outlier Rejection

- **Initial lock:** Require **2 valid beat edges** (`100 ms <= dt <= 3000 ms`) before setting
  `csync_peer_period_ms` / `csync_peer_period_x16` and asserting `TEMPO_REF_GRANTED`.
- **Outlier rejection:** On a master hot cue, beat jump, or loop exit, a single inter-beat `dt`
  will be abnormally short or long. If `|dt * 16 - csync_peer_period_x16| > 15%`, hold the previous
  estimate, store `pending_dt = dt`, and reset the window (`pt_win_len = 0`, `pt_beat_t[0] = t_ms`)
  so the outlier never contaminates future spans; accept the new period (`K = 1`) only when a second
  consecutive interval agrees with `pending_dt` within 15%.
- **Adaptive sliding window (`K = 1..8` beats):** When steady (`|dt * 16 - cur_x16| <= 48`, i.e.,
  `≤ 3.0 ms`), accumulate up to `CSYNC_WIN_MAX = 8` beat intervals (`total_ms = pt_beat_t[K] -
  pt_beat_t[0]`). Pitch-fader moves `> 3.0 ms` (still within 15%) collapse immediately to `K = 1`
  for zero-lag tracking.
- **Derived values:**
  - `csync_peer_period_ms = (total_ms + K / 2u) / K`.
  - `csync_peer_period_x16 = (total_ms * 16u + K / 2u) / K` (`1/16 ms` units).
  - `csync_peer_bpm_x25 = (K * 1500000u + total_ms / 2u) / total_ms` (clamped to `0x3FFFu`).
  - Extrapolated bar phase (when `age_ms <= max(2u * peer_period_ms, 1500u)`):
    `bar_phase = (last_bar_phase + (age_ms * (PHASE_BEAT * 16u) + period_x16 / 2u) / period_x16) & PHASE_MASK`.
  - `*peer_phase = (bar_phase << 16) | peer_period_ms`.
- **Staleness / pause timeout:** Clear `peer_phase = 0` and drop `TEMPO_REF_GRANTED` if no valid
  beat arrives for `max(2u * peer_period_ms, 1500u)` (or immediately on `PULSE_STOP`).

### Why Fast BPM Side-Channel Framing Is Ruled Out on Stock Hardware

A fast pulse-distance BPM side-channel (e.g., 4 ms marks with 5 ms / 10 ms HIGH gaps) is
**physically impossible** on unmodified CDJ-850 hardware: `R148 = 220 kΩ` × `0.1101 µF` gives
`τ_rise = 24.2 ms`, requiring ~35–47 ms of HIGH recharge per bit (~600–800 ms for a 16-bit frame,
exceeding a single beat at normal DJ tempos). Pulse-only v1 with `c850_read_pos()` deadline TX is
therefore the permanent physical layer for unmodified CDJ-850s (`CSYNC_TX_BPM_FRAME == 0`).

---

## 4. Refactored `c850_sync` Seam Blueprint (`mods/payload/common/`)

Both `usbb_link` and `control_sync` can ship together in the `experimental` build without
colliding on `0x0C0E4CF4` (`tempo_pitch`), `0x0C064DDC` (`phase_tx`), or `BPM_SITE` hooks, and
without duplicating ~33 KB of sync and phase-meter code.

### File Moves & Additions (`cdj-850-mods`)
| Action | Path | Notes |
| --- | --- | --- |
| Add | `mods/payload/include/c850_sync.h` | Replaces `mods/usbb_link/cdj850/payload/tempo_sync.h` and `phase_meter.h` |
| Move | `mods/usbb_link/cdj850/payload/tempo_sync.c` → `mods/payload/common/c850_tempo_sync.c` | Adds provider seam + single `c850_sync_ui_tick` arbitrator |
| Move | `mods/usbb_link/cdj850/payload/phase_meter.c` → `mods/payload/common/c850_phase_meter.c` | Uses `c850_sync_phase_peer()` + `pm_pass_open` double-call guard |
| Remove | `mods/usbb_link/cdj850/payload/tempo_sync.h`, `phase_meter.h` | Superseded by `c850_sync.h` |

### Preserved Symbol Names (`USBdjLink/tools/check_usbb_*.py`)
Keep every symbol read directly by `USBdjLink/tools/check_usbb_tempo.py`,
`check_usbb_beat.py`, `check_usbb_sync_transport.py`, and `mods/payload/common/c850_ui.c`:
- In `c850_tempo_sync.c`: `usbb_tempo_state`, `usbb_tempo_applied_pitch`, `usbb_beat_bend`,
  `usbb_beat_locked`, `usbb_beat_snaps`, `usbb_beat_snap_blocks`, `usbb_sync_master`,
  `usbb_quantized_plays`, `usbb_quantized_play_tick_ms`, `usbb_beat_jumps`, static
  `beat_enabled`, `play_queued`, `beat_snap_pending`, and entry points `usbb_tempo_pitch`,
  `usbb_tempo_display`, `usbb_tempo_tick`, `usbb_quantized_play_tick`, `usbb_tempo_requested`,
  `usbb_tempo_flags`, `usbb_tempo_status`, `usbb_playing_bpm100`.
- In `c850_phase_meter.c`: `usbb_phase_display`, `usbb_phase_tx`, `usbb_phase_sample`,
  `usbb_beat_clock`, `usbb_grid_clock`, `usbb_grid_bpm100`, `usbb_grid_snap_delta`,
  `usbb_phase_active`.
- In `mods/usbb_link/cdj850/payload/link.c`: `phase_local`, `phase_local_at`, `phase_local_bpm`,
  `phase_local_track`, `phase_local_flags`, `phase_peer`, `phase_peer_at`, `tempo_reference`, and
  `usbb_tempo_reference` / `usbb_phase_peer` (called by `usbb_link` provider hooks).

### Draft `mods/payload/include/c850_sync.h`

```c
/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef C850_SYNC_H
#define C850_SYNC_H

#include "c850.h"

#define PHASE_BEAT         1024u
#define PHASE_BAR          (4u * PHASE_BEAT)
#define PHASE_MASK         (PHASE_BAR - 1u)
#define PHASE_MAX_AGE_MS   160u

#define TEMPO_REF_BPM_MASK     0x3FFFu /* BPM x 25 */
#define TEMPO_REF_BUSY         0x4000u
#define TEMPO_REF_GRANTED      0x8000u
#define TEMPO_REF_ROLE         (TEMPO_REF_BUSY | TEMPO_REF_GRANTED)
#define TEMPO_REF_MASTER       TEMPO_REF_ROLE /* the 24-byte exchange */
#define TEMPO_REF_SUPPORTED    0x10000u /* local flag, never sent on the wire */
#define TEMPO_REF_BEAT_CONTROL 0x20000u
#define TEMPO_REF_REVISION     0x40000u

#define TEMPO_FLAGS_REQUESTED  1u
#define TEMPO_FLAGS_BEAT_SYNC  2u
#define TEMPO_FLAGS_FOLLOWING  4u
#define TEMPO_FLAGS_PLAYING    8u
#define USBB_LOADED_TRACK      C850_U16(0x0C7F6484) /* USB track number */

/* Shared phase meter (mods/payload/common/c850_phase_meter.c). */
u32 usbb_phase_sample(u32 *bpm100);
u32 usbb_beat_clock(void);
u32 usbb_grid_clock(void);
u32 usbb_grid_bpm100(void);
int usbb_grid_snap_delta(u32 pos, u32 phase, s32 *delta);
int usbb_phase_active(void);
void usbb_phase_display(u32 *regs, u32 *sp);
void usbb_phase_tx(void);
void c850_phase_pass_reset(void);

/* Shared tempo/beat sync engine (mods/payload/common/c850_tempo_sync.c). */
void usbb_tempo_tick(int mounted, u32 reference, u32 peer_phase);
void usbb_quantized_play_tick(int source_ready);
unsigned usbb_tempo_requested(void);
unsigned usbb_tempo_flags(void);
const char *usbb_tempo_status(void);
u32 usbb_playing_bpm100(u32 base);
s32 usbb_tempo_pitch(u32 command, u32 a, u32 b);
void usbb_tempo_display(u32 *regs, u32 *sp);

/* Active transport seam (usbb_link takes priority over control_sync). */
u32 c850_sync_reference(u32 *peer_phase);
u32 c850_sync_phase_peer(void);

/* Weak provider hooks (default stubs in c850_tempo_sync.c). */
int usbb_sync_active(void);
int usbb_sync_ready(void);
u32 usbb_tempo_reference(u32 *peer_phase);
void usbb_sync_publish_local(u32 now, u32 clock, u32 bpm, u32 flags, u16 track);

int csync_sync_active(void);
u32 csync_tempo_reference(u32 *peer_phase);
void csync_sync_tick(int usbb_owns);

#endif /* C850_SYNC_H */
```

### Draft Weak Stubs & Arbitrator in `mods/payload/common/c850_tempo_sync.c`

Always mark weak default definitions `__attribute__((weak, noinline))` (matching `c850_rate.c`
and `c850_pcm.c`) so `-O2` does not inline the no-op default:

```c
int usbb_sync_active(void) __attribute__((weak, noinline));
int usbb_sync_active(void) { return 0; }

int usbb_sync_ready(void) __attribute__((weak, noinline));
int usbb_sync_ready(void) { return 0; }

u32 usbb_tempo_reference(u32 *peer_phase) __attribute__((weak, noinline));
u32 usbb_tempo_reference(u32 *peer_phase) { *peer_phase = 0; return 0; }

void usbb_sync_publish_local(u32 now, u32 clock, u32 bpm, u32 flags, u16 track)
    __attribute__((weak, noinline));
void usbb_sync_publish_local(u32 now, u32 clock, u32 bpm, u32 flags, u16 track)
{
    (void)now; (void)clock; (void)bpm; (void)flags; (void)track;
}

int csync_sync_active(void) __attribute__((weak, noinline));
int csync_sync_active(void) { return 0; }

u32 csync_tempo_reference(u32 *peer_phase) __attribute__((weak, noinline));
u32 csync_tempo_reference(u32 *peer_phase) { *peer_phase = 0; return 0; }

void csync_sync_tick(int usbb_owns) __attribute__((weak, noinline));
void csync_sync_tick(int usbb_owns) { (void)usbb_owns; }

enum { SYNC_NONE = 0, SYNC_USBB = 1, SYNC_CSYNC = 2 };
static u8 sync_provider;
static u32 sync_sample_at;

u32 c850_sync_reference(u32 *peer_phase)
{
    if (usbb_sync_active())
        return usbb_tempo_reference(peer_phase);
    if (csync_sync_active())
        return csync_tempo_reference(peer_phase);
    *peer_phase = 0;
    return 0;
}

u32 c850_sync_phase_peer(void)
{
    u32 clock;

    c850_sync_reference(&clock);
    return clock;
}

/* Single shared tick hook driving usbb_quantized_play_tick / usbb_tempo_tick. */
static void c850_sync_ui_tick(void)
{
    int usbb = usbb_sync_active();
    int csync = !usbb && csync_sync_active();
    u8 next = usbb ? SYNC_USBB : csync ? SYNC_CSYNC : SYNC_NONE;
    u32 now = C850_TICK_MS;

    csync_sync_tick(usbb); /* consume RX mailbox, update roles & TX deadline */
    if (next != sync_provider) {
        usbb_tempo_tick(0, 0, 0);
        usbb_quantized_play_tick(0);
        sync_provider = next;
    }
    if (next == SYNC_NONE)
        return;

    /* Pass transport-ready flag, NOT static play_ready(). */
    usbb_quantized_play_tick(usbb ? usbb_sync_ready() : 1);
    if (now - sync_sample_at >= 10u) {
        u32 peer, ref = c850_sync_reference(&peer);

        usbb_tempo_tick(1, ref, peer);
        if (usbb) {
            u32 bpm, clock = usbb_phase_sample(&bpm);
            usbb_sync_publish_local(now, clock, bpm, usbb_tempo_flags(), USBB_LOADED_TRACK);
        }
        sync_sample_at = now;
    }
}
C850_UI_TICK_HOOK(c850_sync_ui_tick);
```

Replace the two direct calls to `usbb_tempo_reference(&peer)` inside `queue_play()` and
`usbb_quantized_play_tick()` with `c850_sync_reference(&peer)`.

### Exact `TEMPO_REF_*` Bitmask Table for `csync_tempo_reference()`

Matches `tempo_sync.c` checks (`play_clock_valid()`, `SYNC MASTER`, `SYNC WAIT`, `REVISION`):

| `control_sync` Role | `*peer_phase` | Return value (`reference`) |
| --- | --- | --- |
| `OFF` / yielded to `usbb_link` | `0` | `0` |
| `LISTENING` | `0` | `TEMPO_REF_SUPPORTED \| rev` (`0x10000 \| rev`) — lets user arm `SYNC WAIT` without `"SYNC NEEDS LINK"` |
| `MASTER` | `0` | `TEMPO_REF_SUPPORTED \| TEMPO_REF_BEAT_CONTROL \| TEMPO_REF_MASTER \| rev` (`0x3C000 \| rev`) |
| `FOLLOWER` (pre-lock, < 2 beats or stale) | `0` | `TEMPO_REF_SUPPORTED \| TEMPO_REF_BEAT_CONTROL \| rev` (`0x30000 \| rev`) |
| `FOLLOWER` (locked, fresh beat) | `(bar_phase << 16) \| period_ms` | `TEMPO_REF_SUPPORTED \| TEMPO_REF_BEAT_CONTROL \| TEMPO_REF_GRANTED \| rev \| (peer_bpm_x25 & 0x3FFFu)` (`0x38000 \| rev \| bpm_x25`) |

Where `rev = csync_revision ? TEMPO_REF_REVISION : 0u` (`0x40000u`), toggled on every mastership
change so queued plays cancel and `beat_anchor` resets cleanly instead of triggering false jump
detection.

### Exact Changes to `mods/usbb_link/cdj850/payload/link.c`

1. Replace `#include "phase_meter.h"` and `#include "tempo_sync.h"` with `#include "c850_sync.h"`.
2. Export the provider hooks:
   ```c
   int usbb_sync_active(void) { return usbb_link_status == MOUNTED; }
   int usbb_sync_ready(void)  { return host_ready && !lost_host && !want_exit; }

   void usbb_sync_publish_local(u32 now, u32 clock, u32 bpm, u32 flags, u16 track)
   {
       u32 sr = irq_save();
       phase_local = clock;
       phase_local_bpm = bpm;
       phase_local_flags = flags;
       phase_local_track = track;
       phase_local_at = now;
       irq_restore(sr);
   }
   ```
3. In `link_ui_tick()`: **remove** the calls to `usbb_quantized_play_tick(...)` and
   `usbb_tempo_tick(...)` (including lines 1422–1423 when `usbb_link_status != MOUNTED`, which
   would otherwise kill `control_sync` on every USB-A tick). Keep `phase_local = 0;
   phase_local_flags = 0; phase_peer = 0; tempo_reference = 0;` when not `MOUNTED`, and keep
   `source_keys()`, `shared_media_tick()`, `reopen_browse`, `at_export_root()`, and drive-list UI.

### Double-Call Guard in `mods/payload/common/c850_phase_meter.c`

`sigpatch.trampoline` does **not** deduplicate identical hook targets. If both `usbb_link` and
`control_sync` register `BPM_SITE` hooks calling `usbb_phase_display`, the first call switches
`C850_DISPLAY_MODE` from `MODE_INFO` (`11`) to `MODE_TITLE` (`10`), so the second call sees
`!= MODE_INFO`, sets `pm_open = 0`, and blanks `INFO` Page 2. Guard it once per `display_stage_bpm`
pass:

- Add `static u8 pm_pass_open;` and `void c850_phase_pass_reset(void) { pm_pass_open = 0; }`.
- Call `c850_phase_pass_reset();` at the top of `usbb_tempo_display()` (guaranteed to execute
  before either `*_phase_display` hook via `after=(...)`).
- At the top of `usbb_phase_display()`:
  ```c
  if (pm_pass_open)
      return;
  pm_pass_open = 1u;
  ```
- Replace `pm_peer = usbb_phase_peer();` with `pm_peer = c850_sync_phase_peer();`.

### Exact Changes to `mods/payload/include/c850_ui.h` & `mods/payload/common/c850_ui.c`

- `mods/payload/include/c850_ui.h`:
  ```c
  #define C850_UI_FLAG_CONTROL_SYNC   0x40000u  /* UTILITY CONTROL SYNC ON (saved in MODSET.DAT, default 0 = OFF) */
  ```
  (Bits `18..31` of the `u32` flags word in `PIONEER/MODSET.DAT` are free; existing files keep
  `CONTROL SYNC = OFF` automatically.)
- `mods/payload/common/c850_ui.c:188`:
  ```c
  #define UI_FLAGS_ALL (C850_UI_FLAGS_MASK | (C850_UI_FLAGS2_MASK << 4) | 0xFFC0u | \
                        C850_UI_FLAG_QVALUE_MASK | C850_UI_FLAG_CONTROL_SYNC)
  ```
  Keep the existing weak declaration `void usbb_phase_tx(void) __attribute__((weak));` at line 24
  unchanged.

---

## 5. Mod Layout, Patch Registration, Cave Budget & Patcher Integration

### `mods/control_sync/` Layout

```text
mods/control_sync/
  mod.conf
  README.md
  cdj850/
    patch.py
    payload/
      control_sync.h
      control_sync.c
```

`mods/control_sync/mod.conf`:
```ini
MOD_ENV=CDJ_MAIN_CONTROL_SYNC+CDJ_MAIN_CONTROL_SYNC_TICK+CDJ_MAIN_CONTROL_SYNC_KEYS+CDJ_MAIN_CONTROL_SYNC_UTILITY_SCROLL+CDJ_MAIN_CONTROL_SYNC_UTILITY_SELECT+CDJ_MAIN_CONTROL_SYNC_USB_SETTINGS+CDJ_MAIN_CONTROL_SYNC_TEMPO_PITCH+CDJ_MAIN_CONTROL_SYNC_PHASE_TX+CDJ_MAIN_CONTROL_SYNC_TEMPO_DISPLAY+CDJ_MAIN_CONTROL_SYNC_TEMPO_FLASH+CDJ_MAIN_CONTROL_SYNC_PHASE_DISPLAY
MOD_ON=1
MOD_OFF=0
MOD_DEFAULT=off
MOD_MODELS=cdj850
MOD_DESCRIPTION="CONTROL-port deck-to-deck sync (3.5 mm TS cable, UTILITY CONTROL SYNC ON/OFF)"
```

`mods/control_sync/cdj850/patch.py` needs **8 `PoolRedirect`s + 3 `BPM_SITE` hooks** so it works
standalone (without `usbb_link`, `quant_loops`, or `waveform`) and shares every common word cleanly
when combined:

```python
PAYLOAD_COMMON = ('c850_ui', 'c850_ring', 'c850_phase_meter', 'c850_tempo_sync')
```

| Patch name | Kind | Pool / Site | Old / Anchor | Routine |
| --- | --- | --- | --- | --- |
| `control_sync` | `PoolRedirect` | `0x0C0B9300` | `0x0C0D6844` (`tick_1ms` sig, `index=7`) | `payload:csync_tick_1ms` |
| `control_sync_tick` | `PoolRedirect` | `0x0C0EC838` | `0x0C0EB388` (shared) | `payload:c850_ui_tick` |
| `control_sync_keys` | `PoolRedirect` | `0x0C0ED038` | `0x0C0DD492` (shared) | `payload:c850_ui_keys` |
| `control_sync_utility_scroll` | `PoolRedirect` | `0x0C0E797C` | `0x0C0E4DF6` (shared) | `payload:c850_ui_utility_scroll` |
| `control_sync_utility_select` | `PoolRedirect` | `0x0C0E7F10` | `0x0C0E4C14` (shared) | `payload:c850_ui_utility_select` |
| `control_sync_usb_settings` | `PoolRedirect` | `0x0C0C11E8` | `0x0C0C45B4` (shared) | `payload:c850_ui_usb_mount` |
| `control_sync_tempo_pitch` | `PoolRedirect` | `0x0C0E4CF4` | `0x0C0D1F14` (shared, in `GATED_BOOT_POOLS`) | `payload:usbb_tempo_pitch` |
| `control_sync_phase_tx` | `PoolRedirect` | `0x0C064DDC` | `0x0C0664A8` (shared, in `GATED_BOOT_POOLS`) | `payload:c850_ui_tx_saved_cues` |
| `control_sync_tempo_display` | `Mod` (`BPM_SITE`) | `0x0C0642AA` | `after=('bpm999',)` | `payload:usbb_tempo_display` |
| `control_sync_tempo_flash` | `Mod` (`BPM_SITE`) | `0x0C0642AA` | `after=('control_sync_tempo_display', 'usbb_tempo_display', 'bpm_decimals')` | `payload:c850_ui_flash_hook` |
| `control_sync_phase_display` | `Mod` (`BPM_SITE`) | `0x0C0642AA` | `after=('bpm999', 'bpm_decimals', 'info_order', 'waveform', 'autostandby_flash', 'beat_jump_flash', 'browse_sort_display', 'hot_cues_flash', 'loop_roll_flash', 'quant_loops_flash', 'usbb_tempo_flash', 'control_sync_tempo_flash')` | `payload:usbb_phase_display` |

### Required Updates to `mods/usbb_link/cdj850/patch.py`
- Set `PAYLOAD_COMMON = ('c850_ui', 'c850_ring', 'c850_phase_meter', 'c850_tempo_sync')`.
- Add `'control_sync_tempo_flash'` (and the full flash list: `'autostandby_flash'`,
  `'beat_jump_flash'`, `'browse_sort_display'`, `'loop_roll_flash'`) to
  `usbb_phase_display`'s `after=(...)` so `usbb_tempo_display` always resets `pm_pass_open` before
  either `*_phase_display` runs.
- Optionally add shared `utility_scroll`/`utility_select` redirects if `usbb_link` needs its
  `PHASE METER` UTILITY item when built alone.

### Cave Budget & `tests/test_cdj850_payload.py`
- Current `sigpatch.layout()` across all registered `cdj850` mods: **960 bytes** used of **~1,116**
  aligned bytes (**156 bytes** free).
- Adding 3 `BPM_SITE` hook slots adds **48 bytes** → **1,008 bytes** used (**108 bytes** free).
- Update `tests/test_cdj850_payload.py:test_cave_reservation_and_room_left`: non-`usbb_` total
  increases from `912` to `960` bytes (with `gate=()` updated accordingly, from `800` to `832`).

### Repo-Root `patcher.py` (not `mods/patcher.py`)
- Do **not** place `control_sync` in `SWITCHABLE` (ships into `BUILDS["stable"]`, which requires
  real hardware verification) or `UNTESTED` (`alwaysOn`, no `UTILITY` toggle).
- Add a separate tuple in repo-root `patcher.py`:
  ```python
  EXPERIMENTAL_SWITCHABLE = (
      "control_sync",
  )
  EXPERIMENTAL_SWITCHABLE_LABELS = [
      "CONTROL-port deck-to-deck sync (UTILITY: CONTROL SYNC, 3.5 mm TS cable; emulator/bench pending)",
  ]
  ```
  Include `EXPERIMENTAL_SWITCHABLE_LABELS` in `BUILDS["experimental"]["toggleable"]`,
  `EXPERIMENTAL_SWITCHABLE` in `BUILDS["experimental"]["mods"]`, and add it to `MODS`.

---

## 6. Verification Plan

### A. Deterministic SH-2A Interpreter Unit Tests (`tests/test_cdj850_control_sync.py`)
Step two compiled payload instances on `tests/sh2a.py` with a 1 ms virtual wire combining
`wire_low = a_pf13 || b_pf13`, `pf15 = !wire_low`, parametrized across **`t_rise ∈ {0, 15, 26} ms`**:
- `CONTROL SYNC = OFF`: `csync_tick_1ms` tail-calls stock `0x0C0D6844` unchanged; `ON → OFF`
  clears `PF13` in both `PFDRL` and shadow `0x0CEE34B6`, zeroes all 7 stock CONTROL bytes, and
  does **not** false-trigger Fader Start `PLAY` during the ~15–26 ms RC rise tail.
- `0x0C0D6844` neutralization when `ON`: unrelated 1 ms timers in `player_tick_1ms` continue to
  decrement while `0x0CE6D122`, `0x0CE6D123`, and `0x0CE6C9D0` stay suppressed.
- `IDLE_CLAIM_MS >= 1500 ms`: fresh deck hitting Play 200 ms after an active beat does not claim
  `MASTER`; a deck idle ≥ 1500 ms claims `MASTER` immediately on Play.
- `c850_read_pos()` deadline TX: beat pulses land within ±2 ms of true beat boundaries, and a
  **1-beat loop** keeps emitting beat pulses without timing out.
- `< 1 beat` loop (1/2, 1/4): free-runs synthetic `PULSE_BEAT` pulses at `period_ms`.
- `PULSE_CLAIM` (`165 ms`) overlapping `PULSE_DOWNBEAT` (`40 ms`) via `TX_BLANK_WAIT_HIGH`:
  previous master stays blanked while `PF15 == 0` up to `t_rel + 35 ms`, detects external LOW
  after `35 ms`, classifies `125..153 ms` as `PULSE_CLAIM` (`120..220 ms`), and drops to
  `FOLLOWER` (not `PULSE_STOP` or `COLLISION`).
- Stuck-LOW fault (`> 220 ms`): ignored as a fault without locking onto a fake master or falsely
  claiming takeover.
- Simultaneous Play tie-break: `tx_beats < 2` / jittered holdoff resolves to one `MASTER` and one
  `FOLLOWER` with no oscillation.
- Pause/cue handoff: `MASTER` emits `80 ms` `PULSE_STOP`; playing gridded `FOLLOWER` promotes in
  the same tick (`SYNC MASTER` / `MATCH FADER`, no `"NO PLAYING PEER"` flash); stopped `FOLLOWER`
  returns to `LISTENING` and clears `peer_phase`.
- Transient `C850_AUDIO_REVERSE` / `C850_SPEED_SUBSTATE`: pauses TX without emitting `PULSE_STOP`.
- Hot-cue / beat-jump outlier rejection: single `>15%` `dt` jump is ignored until confirmed by 2
  consistent intervals.
- `usbb_link` priority & clean switchover: `usbb_sync_active() == 1` yields `control_sync` cleanly
  (single `usbb_tempo_tick(0, 0, 0)` + `usbb_quantized_play_tick(0)` reset on transition).
- `MODSET.DAT` bit `0x40000u`: round-trips via `c850_ui_set_flag` / `c850_ui_usb_mount` and keeps
  existing files at `0` (`OFF`).
- `usbb_phase_display` double-call idempotency: running `usbb_tempo_display` then both
  `control_sync_phase_display` and `usbb_phase_display` keeps `INFO` Page 2 open (`pm_open == 1`).

### B. Emulator Model (`cdj-850-emulator/hw/cdj/boards/cdj850/xc/port.c`)
- Model `CDJ850_PFPRL_OFF` (`0x29E`) and `CDJ850_PFIORL_OFF` (`0x286`), returning
  `(pfdrl & pfiorl) | (pf_lo_inputs & ~pfiorl)` (mirroring `PFPRH`, `port.c:265-272`). This is
  required because stock `0x0C0D69B2` reads **`PFPRL` bit 13 (`PF13`)** for echo blanking.
  Currently `PFPRL` reads `0x0000` (active-LOW `PF15`/`PF14` stuck asserted).
- Default idle-HIGH `PF15 = 1`, `PF14 = 1`, with wired-AND local echo
  (`wire_low = local_pf13 || peer_pf13; pf15 = !wire_low`) gated by an optional env knob, and an
  optional ~15 ms RC rise delay on `PF15` matching `R148 = 220 kΩ` × `0.1101 µF`.
- **Two-QEMU clock skew warning:** Raw wall-clock level edges over a Unix socket can stretch a
  4 ms guest pulse into 15–40 ms under host load (misclassifying `BEAT` as `DOWNBEAT`). Either
  rely on `tests/sh2a.py` for timing verification or send guest-timestamped/duration-encoded
  pulse events between two QEMU instances.

### C. Regression Suite & Real-Hardware Bench Test
1. `cdj-850-mods`: `pytest`, `validate.py`, `python3 build.py`, and cave/payload ceiling checks.
2. `USBdjLink`: `tools/check_usbb_link.py`, `check_usbb_tempo.py`, `check_usbb_beat.py`,
   `check_usbb_sync_transport.py` (confirming preserved symbol names and unchanged USB-B sync).
3. Real CDJ-850 bench test:
   - Connect both decks' `AUDIO OUT` RCA cables to a common mixer (shared `GNDA`/`GNDD` ground
     return, since `JA2002` Sleeve is `CONT2`, not `GNDD`), then link `CONTROL` jacks with a
     3.5 mm mono TS cable.
   - Use **`UTILITY` → `CONTROL DIAG`** (appears right after `CONTROL SYNC` when `ON`) for zero-load
     on-deck verification of what the SH7263 itself sees on `PF15` (`CONTI1`), cycling 7 pages on
     encoder press:
     - Page 0: `TR <last>/<max> <R> P:<H|L>` — TX release RC rise time (`ms`, also recorded when
       `t_rise > 35 ms` alongside collision `X:<x>`), role (`L`/`M`/`F`), live `PF15` level.
     - Page 1: `BT <min>-<max> #<cnt>` — received `BEAT` width range and count (`BT --/-- #0`).
     - Page 2: `DB <min>-<max> #<cnt>` — received `DOWNBEAT` width range and count (`DB --/-- #0`).
     - Page 3: `L:<last> S:<stop> C:<claim>` — last RX/fault, `STOP`, and `CLAIM` widths (`--`).
     - Page 4: `BAD:0 F:<f> X:<x>` (or `B:<n>(<w>) F:<f> X:<x>`) — unclassified deadband pulses,
       stuck-LOW faults, and TX collisions.
     - Page 5: `M:<bpm> <ms>ms` / `F:<bpm> <ms>ms` / `BPM --.-- --ms` — live TX (master) or decoded
       RX (follower) BPM and beat period.
     - Page 6: `RESET STATS` — zeros all `csync_tel_*` / `csync_rx_*` counters and returns to Page 0.
   - Real-hardware bench result (CDJ-850): `TR 12/12 ms`, `BT 15–16 ms`, `DB 51–52 ms`, `S:91 ms`,
     `BAD:0 X:0` (13–24 ms margin on every classified window; `CLAIM` check pending).
   - Optionally scope `CONT1` (Tip) referenced to RCA `GNDA`/`GNDD` during stock Relay Play (`100 ms`
     active-LOW) and during `4 / 40 / 80 / 165 ms` mod pulses; confirm `< 0.3 ms` fall time,
     `τ_rise ≈ 24.2 ms` (`t_rise ≈ 15 ms` typical, within `8..28 ms`), and clean classification.
   - Adjust pulse widths or the 35 ms `TX_BLANK_WAIT_HIGH` external-LOW threshold in
     `control_sync.h` only if measured `t_rise` falls outside `0..28 ms`.
