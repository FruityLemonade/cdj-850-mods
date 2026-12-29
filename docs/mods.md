# Mods

Optional changes to the CDJ-850 firmware, each with a folder of its own under
`mods/` (see [adding a mod](#adding-a-mod)). Every mod is off until you switch
it on. All of them target CDJ-850 MAIN 1.13. The CDJ-350 mods have moved to
[cdj-350-mods](https://github.com/FruityLemonade/cdj-350-mods); what this page
says about the CDJ-350 describes the copies still in this repository.

| mod | what it does |
|---|---|
| [`tempo_wide`](../mods/tempo_wide/cdj850/patch.py) | WIDE tempo on USB: TEMPO cycles ±6 % → ±10 % → ±16 % → WIDE (±100 %) → ±6 %, and enables overflow-safe WIDE pitch scaling on USB. |
| [`bpm999`](../mods/bpm999/README.md) | BPM up to 999: the beat-grid clamp goes from 180.0 to 999.0, and the pitched BPM shows up to 999. Also on the CDJ-350 (with BPM LOCK's master BPM). |
| [`bpm_decimals`](../mods/bpm_decimals/README.md) | The actual BPM with two decimals in place of the rekordbox BPM in the INFO view (tracks with a grid). |
| [`quant_loops`](../mods/quant_loops/README.md) | Loops snap to the nearest quantize point of the rekordbox grid (behind or ahead; UTILITY > `QUANTIZE` ON/OFF and `QUANTIZE SIZE`: 1, 1/2 or 1/4 beat, saved to USB): auto beat loops, LOOP IN and LOOP OUT (USB tracks with a grid). On the CDJ-850 the loop wraps to the 84-sample feeder block (1.9 ms) from the grid, so every pass is within a block of the grid length and the loop never drifts; RELOOP, memory and hot-cue loops get the same. BEAT SELECT + LOOP IN arms/disarms quantize in RAM (not saved; requires UTILITY `QUANTIZE` ON). Also on the CDJ-350 (block loops too), where UTILITY has QUANTIZE ON/OFF and Q SIZE (1, 1/2, 1/4 beat) after `Ver`. |
| [`info_order`](../mods/info_order/README.md) | INFO screens in the order Track, `128.23 12A *****` (actual BPM, Camelot key, track rating as asterisks), waveform / Artist, Rating, Key / Album, Comment (USB tracks). On the CDJ-350: `Title - Artist`, `128.23 8A`, `RATING ****` on the INFO rotary. |
| [`browse`](../mods/browse/README.md) | Played markers and BPM or key order in the rekordbox USB browser. Also on the CDJ-350 (order in UTILITY > SORT). |
| [`loop_resize`](../mods/loop_resize/README.md) | While a loop plays, CUE/LOOP CALL < halves it and CALL > doubles it (grid aware); doubling or first-half halving mid-playback continues smoothly without resetting to Loop-In, while halving past the new out wraps immediately to Loop-In; outside a loop CALL works as stock. |
| [`loop_load_reset`](../mods/loop_load_reset/README.md) | In the patcher's development build. Stock fix: loading a track clears the previous track's loop, so RELOOP/EXIT and the BEAT LEDs start clean instead of replaying the old loop on the new track ([#55](https://github.com/FruityLemonade/cdj-850-emulator/issues/55)). |
| [`loop_roll`](../mods/loop_roll/README.md) | Prototype slip mode (UTILITY > `SLIP MODE` ON/OFF, saved): BEAT SELECT + LOOP OUT arms/disarms slip mode in RAM (`SLIP ON`/`SLIP OFF`, not saved; VINYL jog indicator flashes while active); held BEAT 1/2/4/8 loop rolls, REV, VINYL scratch/backspin, and pause land where the track would have been (with quantize on, the next quantize point, or at once up to a quarter of QUANTIZE SIZE after one; flashes `SLIP MISS` past the ring). Holding REV for 0.75 s also enters momentary slip-reverse until released even when slip mode isn't armed. |
| [`hot_cues`](../mods/hot_cues/README.md) | Hot-cue mode (UTILITY > `HOT CUES` ON/OFF, saved; BEAT SELECT + RELOOP arms/disarms in RAM, HOT CUE ON/OFF on the display): BEAT 1/2/4 are hot cues A–C from the rekordbox ANLZ (jump and auto-play even from paused/cued, instant from anywhere in the track: the first 144 sectors (1.92 s) of each cue are pre-decoded into SDRAM `0x0DE801F0..0x0DF79DF0`, just below the CD sector ring, in the background; the shared payload must end at or below `0x0DE801F0`, record, hold 8 + pad to delete, saved to the stick); BEAT LEDs show set/empty slots with BEAT 8 flashing while active. With quantize on, a press up to a quarter of QUANTIZE SIZE late lands that much into the cue. |
| [`beat_jump`](../mods/beat_jump/README.md) | Prototype Beat Jump: BEAT SELECT + TRACK SEARCH >>\| / \|<< jumps forward / back by the jump size (1/2/4/8/16/32 beats) on the rekordbox grid, keeping the position inside the beat. Hold BEAT SELECT + BEAT 1/2/4/8 to pick the size (BEAT 8 again steps 16, 32, back to 8; `JUMP SIZE n`, RAM only); until one is picked it follows the last auto beat-loop size (4 by default). While a loop plays, the same combo is Loop Move: the loop and playhead move by the jump size (`LOOP MOVE ±n`). In-ring jumps are block-precise, a jump past the PCM ring restarts through `hot_cues`' CALL path; refusal messages are in the mod README. Off by default. |
| [`jog_fx`](../mods/jog_fx/README.md) | Prototype jog effects from the CDJ-400, played by the stock DSP program: BEAT SELECT + VINYL arms FX mode (RAM, `JOG FX ON`/`OFF`; disarms hot-cue mode). Then BEAT 1 is JET (CDJ jog mode) or BUBBLE (VINYL), BEAT 2 is WAH, BEAT 4 is TRANS (VINYL; a mute gate) or ROLL (CDJ jog mode, USB: touching the jog loops a quarter beat that the DSP plays faster and higher, or slower and lower, as the jog turns, down to 1/16 beat with a shorter loop past the DSP's 1.66× cap; the release slips back), and BEAT 8 is HOLD. As on the CDJ-400, in CDJ jog mode a touch engages JET or WAH and the jog sets the depth instead of bending, decaying after the release; in VINYL jog mode BUBBLE, WAH and TRANS sound only while the platter is held (or on HOLD) at fixed depths, and the platter scratches as stock. Changing the jog mode swaps JET/BUBBLE and ROLL/TRANS. In FX mode the BEAT LEDs show the selected effect (blinking while it sounds) and HOLD. In the patcher's development build (always on; FX mode is armed in RAM). Works on a real CDJ-850. Off by default elsewhere. |
| [`waveform`](../mods/waveform/README.md) | Zoomed scrolling half-waveform in the INFO Page 1 strip (CCW zooms out: closer 2.7 s → close 4 s → mid 8 s → medium 16 s → whole-track overview; compatible with `info_order`), drawn from rekordbox's detailed waveform (`ANLZ0000.EXT`) when the stick has it, else from the audio. UTILITY > `WAVEFORM`, `WAVE PLAYHEAD` and `BEAT GRID` (OFF: beats on the red strip; DECK A / DECK B: beats and playhead as tall bars, kept in the deck because displays differ). Zoomed view clears the whole-track bottom cue bar to show only the zoomed active cue, and shows memory cues/loops, hot cues A–C, pending Loop-In markers, and active loops on the top red strip. |
| [`auto_standby`](../mods/auto_standby/README.md) | AUTO STANDBY timeout selectable in UTILITY (`STANDBY TIME`: 20 / 40 / 60 / 120 minutes, persisted to USB) instead of 4 hours. |
| [`flac`](../mods/flac/README.md) | FLAC playback from USB (stereo, 16- or 24-bit, 44.1 or 48 kHz; on the CDJ-850 with `hires` also 88.2 and 96 kHz; 96 kHz/24-bit has played on a real deck, 88.2 kHz only in the emulator). |
| [`exfat`](../mods/exfat/README.md) | **Experimental** (patcher development build; the fix for the freeze in 1.51 is tested on a deck, clusters over 64 KB in the emulator only). exFAT USB sticks (MBR, GPT or unpartitioned): mount, rekordbox database or folder browse, playback, and the deck's own writes (hot cues, disc cue memory, UTILITY settings, `USBMNG.DAT`, `/PIONEER` folders), including rename and delete of files; firmware updates still need FAT32. |
| [`hires`](../mods/hires/README.md) | **Experimental.** 96 and 88.2 kHz WAV/AIFF from USB (and FLAC, with `flac`): halfband decimation by 2 (to 48 or 44.1 kHz), then the stock path to 44.1 kHz. |
| `usbb_link` | USBdjLink: the rear USB-B port exports a computer's rekordbox library as the deck's USB source; Tempo Sync (BEAT SELECT + TEMPO), Beat Sync (BEAT SELECT + INFO) and an INFO Page 2 phase meter (UTILITY > `PHASE METER`). Offered by both patcher builds. Seeks through the shared `c850_ring` source. |
| [`wav_swap_half`](../mods/wav_swap_half/README.md) | **Experimental.** Stock fix: the USB WAV decoder byte-swaps only the PCM it decoded instead of twice that (half the uncached writes per block). Decoded audio is unchanged. One two-byte DataPatch, no payload. |
| [`wav_one_pass`](../mods/wav_one_pass/README.md) | **Experimental.** The USB WAV decoder reads each block once and writes big-endian 16-bit stereo once (one uncached store per frame) instead of copying it into the uncached buffer and byte-swapping it there: 4.5-8x fewer instructions and 9-12x fewer uncached accesses per block (interpreter). Decoded audio is unchanged, also with `flac` and `hires`. Supersedes `wav_swap_half`. One EntryRedirect into the payload. |
| [`cached_decode_buf`](../mods/cached_decode_buf/README.md) | **Experimental.** In the patcher's development build. Stock fix: the USB decoders write, and `pcm_rate_copy` reads, the decode buffer through its cached address (`0x0DFE0000`) instead of the uncached mirror `0x2DFE0000`; no DMA touches it. Decoded audio is unchanged. Two one-word DataPatches, no payload. |
| [`pcm_zero_copy`](../mods/pcm_zero_copy/README.md) | **Experimental.** In the patcher's development build. Stock fix: at 44.1 kHz (and 88.2 kHz with `hires`) the decoded block goes straight into the PCM ring instead of through the staging buffer `0x0CE541BC` (one memcpy per block fewer). The ring receives the same bytes. Two PoolRedirects through the shared `c850_rate_copy` and `c850_pcm_write`. |
| [`fast_prefill`](../mods/fast_prefill/README.md) | **Experimental.** In the patcher's development build. After a USB MEMORY CALL (and `hot_cues`/`beat_jump` restarts), playback resumes once 180 sectors (2.4 s) are buffered instead of 400 (5.3 s). One gated PoolRedirect through the shared `c850_ring_request`. |
| [`loader`](../mods/loader/README.md) | Infrastructure: at boot, copies a blob of custom code and data to unused SDRAM (`0x0DE00000..0x0DF79E00`, high guard `0x0DF79DFC`) for payload mods to run from. Added automatically when a mod needs it. |
| [`payload_demo`](../mods/payload_demo/README.md) | Reference payload mod: a C hook and a pool-literal redirect into the SDRAM payload, both only counting calls. |
| [`bpm_probe`](../mods/bpm_probe/README.md) | Hardware probe: the BPM box shows 199 and the frame digits cycle 75–99 (a test of the display segments on one deck). |
| [`panel_probe`](../mods/panel_probe/README.md) | Hardware probe for a taller waveform: BEAT SELECT + TAG TRACK steps the panel through character codes, strip levels and header values stock never sends, with the step number in the BPM box. Nothing changes until armed; BACK, 60 s without a key or a power cycle ends it. |
| [`dsp_probe`](../mods/dsp_probe/cdj850/patch.py) | DSP56371 segment probe: routes a main-loop NOP slot in the audio DSP program through an unused vector subroutine (`P:$0080`). |

See [CDJ-850 Reverse Engineering & Modding Reference](cdj850-modding.md) for the CDJ-850's memory map, code cave, DSP56371 SHI segments, and modding guide.

Each mod with a page lists its knobs and what it patches there.

`./setup.sh` shows the defaults (step 7) and either takes them or asks about
each one, and saves your answers to `cdj.conf`; `./setup.sh --reconfigure`
asks again. You can also edit `cdj.conf` directly,
or override any of them for one run with the environment, e.g.
`CDJ_MAIN_AUTOSTANDBY=1 ./start.sh` (a caller's own environment always wins over
`cdj.conf`).

[SERVICE MODE](using-the-deck.md#service-mode) is a separate boot option, not a mod: it changes
what the deck boots into, not how it behaves once it is up.

## Patching a real firmware update

The mods are firmware code patches, not emulator knobs: the launcher applies
them to a copy of the MAIN image at boot (`mods/patch_main.py`), the same code
a real update would carry. `mods/patch_update.py` makes the same patches to the
real Pioneer update file, `C850MAIN.UPD`, so they end up on an actual player
instead of a copy this emulator throws away on exit; each mod's page gives its
command, for example:

```sh
python mods/patch_update.py C850MAIN.UPD out/C850MAIN.UPD bpm999
```

On the CDJ-350 (`--model cdj350`) a mod name takes the patches of its `MOD_ENV_CDJ350`
list in `mod.conf`.

The CDJ-850 is the default player of `patch_update.py`, `validate.py`,
`mod_check.py` and `./setup.sh`, so none of them needs `--model`.

MAIN has no scatter-load table of its own: it runs in place, so a mod's routine
goes straight into a run of erased flash inside its own address space. A
payload mod (one with sources in `mods/<mod>/cdj850/payload/`) is built into a
single payload that the [`loader`](../mods/loader/README.md) copies to SDRAM at
boot; `patch_main.py` and `patch_update.py` add `loader` themselves when a mod
named needs it.

`python mods/patch_update.py --list` shows what is available and
which firmware version it was verified against; a mismatched version is refused
unless you pass `--force-version`.

**Version label.** The service-mode USB update (USB SELECT + RELOOP at
power-on) skips a file whose label matches the running firmware, then shows
COMPLETE! having written nothing. So `patch_update.py` labels a modded file
`0.13` instead of `1.13` by default: it installs over stock and over any
earlier modded build, the stock `1.13` file always installs over it
(rollback), and the version screen reads "Ver 0.13". `--version D.DD` sets
another label; `--keep-version` keeps the input's.

**Combining mods.** Name as many as you like in one command, e.g.
`python mods/patch_update.py C850MAIN.UPD out/C850MAIN.UPD bpm999 quant_loops hot_cues`.
Each name brings every patch its `mod.conf` switches on. All routines
are placed in a single pass into one free area, so they cannot
overlap, and mods that hook the same spot in the firmware share it: the spot
is replaced once by a stub that runs the original code and then each mod in
turn. The launcher combines the mods you switched on the same way.

**Flashing a modified firmware update is entirely at your own risk.** Keep
the original `C850MAIN.UPD`, and expect that a mistake here could mean a
trip through service mode's recovery path, or worse.

**Checking an update someone else modded.** One command checks any
`C850MAIN.UPD` before you flash it, ours or not:

```sh
python mods/validate.py downloaded.UPD
python mods/validate.py --stock official/C850MAIN.UPD downloaded.UPD   # name the official file yourself
```

The version is read from the file's own section label. If the file is
byte for byte the official update, it says so and passes. Otherwise it looks for
the official file of that version in the folder of the file, in `fw/`
and in the player's firmware folder, and compares. A modded file never has the
official checksums, so none are compared with the official ones: every
checksum in the file (S-record lines, section CRC-16, packed MAIN sum, emergency
image sum) is recomputed from the file's own bytes and has to agree with what
the file stores. Then it prints what changed (sections, size growth, the
firmware address ranges, whether our patcher writes the same bytes) and fails a
change that lands in code the boot, the updater, the panel, the display link or
the USB stick can run, a rewrite of existing code bigger than a call site, a
write into "erased" bytes that something points at or a task can reach, and a
packed MAIN that no longer fits the updater's window.

| exit | meaning |
|---|---|
| 0 | safe as far as this checks |
| 1 | a check failed; do not flash |
| 2 | not shown safe: nothing failed, but there is no official copy of that version to compare with (only the checksums and the updater's window were checked), or a write could not be proven |

NOT CHECKED, and printed after every run: indirect calls through RAM tables
(the code a task reaches is a lower bound), what the firmware itself writes
into a span at run time, that the boot loader and emergency updater in your
unit are the ones in the file, and whether the updater takes an update of equal
version. Nothing here boots the file. A pass does not replace testing on a real
deck, with a way back (the official file and service mode) at hand.

**Then run it.** `mod_check.py` (in the emulator repository, `scripts/test/`) boots a modified MAIN image beside the
installed stock one, takes its pictures at the same points in both (idle, the
browser, a cued track, the menus), and passes when the image matches stock
outside the `--allow` regions the change is meant to touch:

```sh
python scripts/test/mod_check.py my_main.bin /tmp/check \
    --allow X0,Y0,X1,Y1
```

`<out>/summary.txt` gives a verdict per picture and `<out>/diff/` marks every
difference; `mod_check.py --help` has the steps and the verdicts.

<a id="adding-a-mod"></a>

## Adding a mod

Everything about one mod sits in its own folder:

```
mods/bpm999/
  mod.conf                  its row: knobs, on/off values, default, players, description
  README.md                 its page
  cdj850/
    patch.py                where each routine hooks the firmware and what it imports
    main_bpm999.s           a MAIN routine
    main_bpm999.bin         the same, assembled (patch_main.py --assemble)
    payload/                C or assembly for the SDRAM payload, if the mod has any
```

The tools find mods by these folders: setup reads every `mod.conf`, and
`patch_main.py`, `patch_update.py` and the validator read every
`cdj850/patch.py`. A `patch.py` holds a `MODS` dict, one `sigpatch.Mod` per
routine, keyed by the routine's name, whose knob is `CDJ_MAIN_<NAME>` (list
them all in `MOD_ENV`, joined by `+`). What a mod finds in the firmware by
signature and needs only for itself stays in its own `patch.py`. What several
mods share lives in `mods/players/cdj850.py`, where each mod imports it from:
the image profile, a hook site two mods sit on (both are then called from one
stub at that site), and an address more than one mod imports. Words a mod's
routines hand each other at the end of the free space (`FreeEnd`) belong to
that mod; no two mods may take the same bytes, which the tests check. For
payload mods, see
[writing a payload mod](cdj850-modding.md#writing-a-payload-mod) in the
modding reference.

A few patches are neither a routine nor a byte rewrite found by a table. These
are declared as a `sigpatch.ImagePatch`: a function that transforms the whole
image and reports what it wrote. The only one so far is the
[`loader`](../mods/loader/README.md). It changes the first literal of MAIN's
entry, and the validator checks it with its own rule, `validate.check_loader`.
