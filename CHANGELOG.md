# Changelog

All notable releases of the CDJ-850 firmware patcher are documented in this file.

## Normal 1.61 / Development 1.60 — 2026-12-30

Tested on real CDJ-850s together with [USBdjLink 0.2.0](https://github.com/FruityLemonade/USBdjLink/releases/tag/v0.2.0).

This combined release supersedes PRs #47, #48, #50, #52, #54, #55, #59, and #61.

### Promoted to Normal build (1.61)
These mods moved from development into the normal build alongside the existing core and switchable mods:
- **Zoomed waveform (`waveform`):** drawn from rekordbox's analysis where available (up to 7 dots tall), with closer zoom, per-deck **BEAT GRID** (`OFF`, `DECK A`, `DECK B`), and beat ticks on the red strip when **BEAT GRID** is `OFF`.
- **exFAT USB sticks (`exfat`):** fixes the freeze on stick insertion from development 1.51 and supports clusters over 64 KB (common on sticks above 32 GB). Firmware updates still require FAT32.
- **88.2 and 96 kHz playback (`hires`, `flac`):** adds 88.2 and 96 kHz FLAC support with read-ahead buffering, alongside WAV and AIFF.
- **Performance & loading optimizations:** faster USB WAV/FLAC decode (`wav_swap_half`, `wav_one_pass`), cached decode buffer and zero-copy 44.1 kHz PCM path (`cached_decode_buf`, `pcm_zero_copy`), and shorter `MEMORY CALL` prefill (`fast_prefill`).

### USB link & sync (`usbb_link`, both builds)
- **Sync controls:** **BEAT SELECT + TEMPO** toggles Beat Sync on and off (replacing `BEAT SELECT + INFO`). Sync stays enabled across track loads (`SYNC WAIT`).
- **Master role shortcut:** **BEAT SELECT + MASTER TEMPO** on a playing deck claims or passes the sync master role (`SYNC MASTER`). Requires [USBdjLink 0.2.0](https://github.com/FruityLemonade/USBdjLink); older bridges return `MASTER REFUSED`.
- **Sync master indicator:** in USB link mode, the sync master lights **PC** alongside **USB**; the follower lights only **USB**.
- **Finer USB beat clock:** tracks audio position in 1.9 ms steps for Beat Sync over the USB link (both linked decks need 1.60/1.61).
- **Late quantized presses:** pressing **PLAY** with Beat Sync (or releasing slip / triggering a hot cue) up to a quarter beat late counts for the beat just passed.
- **Phase meter scope:** the INFO Page 2 phase meter now shows in USB link mode only, not on USB sticks or CDs.

### Development build (1.60) only
Everything in Normal 1.61, plus:
- **Hot cues (`hot_cues`)** and **Slip mode (`loop_roll`)** with late quantized press support.
- **Beat Jump (`beat_jump`)**, **loop cleared on track load (`loop_load_reset`)**, and **CDJ-400 jog effects (`jog_fx`)**.
- **Jog effects tuning:** full range now takes about two turns of the jog wheel instead of half a turn.

### Patcher site
- Shows the combined patch count from both the CDJ-850 and CDJ-350 patchers.

### Known issues
- Pieces of the waveform can briefly flash up in the phase meter ([#56](https://github.com/FruityLemonade/cdj-850-mods/issues/56)).
- Left out of this release: Master Tempo splice search (#51) showed no audible gain on hardware.

## Normal 1.50 / Development 1.51 — 2026-12-28

- Four-step browser patcher with fixed build names (**normal** and **development**).
- USBdjLink stick eject via **USB STOP** (Linux), Beat Jump moved to **BEAT SELECT + TRACK SEARCH**, and CDJ-400 jog effects added to the development build.
- Known issue in 1.51: inserting an exFAT stick could freeze the deck (fixed in 1.60 / 1.61).
