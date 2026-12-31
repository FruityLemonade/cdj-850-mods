# CDJ-850 Firmware Patcher



<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="web/deck.webp">
    <img src="web/deck-playing.webp" alt="CDJ-850 playing a track, with a loop active, the zoomed waveform on the display and the jog display turning" width="340">
  </picture>
</p>
<p align="center">
  [Open the patcher](https://fruitylemonade.github.io/cdj-850-mods/)
</p>
<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="web/phase-still.webp">
    <img src="web/phase.webp" alt="Deck display with the phase meter: the linked deck's beats scroll above this deck's, past a mark in the center" width="400">
  </picture>
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="web/clip-zoom-still.webp">
    <img src="web/clip-zoom.webp" alt="Deck display with the waveform zooming out from 4 to 8 and 16 seconds and back in, past a break in the track" width="400">
  </picture>
</p>

CDJ-850 in the [emulator](https://github.com/FruityLemonade/cdj-850-emulator). Left: the phase meter with a second deck linked over [USBdjLink](#play-from-a-computer-usbdjlink). Right: the zoomed waveform.

Custom firmware for the Pioneer CDJ-850: FLAC playback, BPM decimals, quantized loops, hot cues, a zoomed waveform, slip mode and more, plus [USBdjLink](#play-from-a-computer-usbdjlink), which lets the deck play a rekordbox library straight from a computer. Choose a build in the browser and download a ready-to-install update file. The patcher runs entirely in your browser. See the [changelog](CHANGELOG.md) for what changed in 1.69 / 1.70.

> [!WARNING]
> The main risk of custom firmware is a crash during playback. If anything goes wrong, you can install Pioneer's original update again. Overall, the risk is similar to any firmware update. Every mod in the normal build, including the USB link, has been tested on a CDJ-850 (with [USBdjLink 0.4.1](https://github.com/FruityLemonade/USBdjLink)). The mods the development build adds still have kinks to iron out. Keep the original Pioneer v1.13 update for recovery.

## How to use it

The [patcher](https://fruitylemonade.github.io/cdj-850-mods/) guides you through four steps:

1. **Choose a build**, normal or development (see below).
2. **Add the original firmware**: Pioneer's CDJ-850 **v1.13** update file, `C850MAIN.UPD`. The patcher checks that it is the unmodified v1.13 update.
3. **Patch it.** The update carries the version number of its build, now `1.69` for normal and `1.70` for development. It installs over stock, over the other build and over earlier releases. The deck skips an update with the number it already runs.
4. **Install it.** Copy the downloaded `C850MAIN.UPD` to the root of a FAT32 USB stick. Power on the deck while holding **USB SELECT + RELOOP**. Insert the stick when prompted. Once the display shows **COMPLETE!**, turn the deck off and back on.

Your firmware file never leaves your computer. All the patching happens in the browser.

## Builds

| Build | What you get |
|---|---|
| **Normal** (1.69) | The mods that are ready to play out with, all tested on a CDJ-850: FLAC, exFAT sticks, 96/88.2 kHz files, the zoomed waveform, quantized loops, BPM and key in track lists, the CDJ-400's jog effects and more, plus the USB link (USBdjLink). Two small limits are known: with the highest sample rates, such as 96 kHz at 24 bit, the buffer can run short, and the USB link's phase meter sometimes [flickers for a moment](https://github.com/FruityLemonade/cdj-850-mods/issues/56). The core mods are always on; the optional ones are switched on or off on the deck. |
| **Development** (1.70) | Everything in the normal build, plus Hot cues, Slip mode and Beat Jump, all tested on a CDJ-850 but with kinks to iron out. What changed in each version is in the [changelog](CHANGELOG.md). |

### Switching mods on the deck

All optional mods appear in the **UTILITY** menu after **VERSION No.** Hold **MENU/UTILITY**, turn the rotary selector to the item and press it to change the value. Optional mods start **ON**.

Only **UTILITY** menu settings are saved to `PIONEER/MODSET.DAT` on the USB stick (or flash), so they travel with the stick. **BEAT SELECT** performance combos (Quantize, Hot cues, Slip mode) toggle only in RAM without writing to the USB stick mid-playback; setting a mod to **OFF** in **UTILITY** disables it and its combo cannot arm it.

## Mods

### Always on (both builds)

| Mod | What it does | How to use it on the deck |
|---|---|---|
| **Version display** | **VERSION No.** shows the custom version followed by the base firmware, for example `Ver. 1.69 (1.13)`. | Open **UTILITY** and turn to **VERSION No.** |
| **BPM up to 999** | Raises the BPM limit from 180 to 999, for both rekordbox beat grids and the BPM display. Useful for very fast genres. | Nothing to do. Fast tracks show and play with their real BPM. |
| **USB FLAC playback** | Plays stereo FLAC from USB at 16 or 24 bits and 44.1 or 48 kHz (88.2 and 96 kHz too, see the next row). The deck resamples 48 kHz audio to 44.1 kHz and uses the upper 16 bits of 24-bit audio, as it does for WAV. | Load and seek through a FLAC track as you would any other track. |
| **96 and 88.2 kHz playback** | Loads 96 kHz and 88.2 kHz WAV, AIFF and FLAC files from USB, which stock firmware refuses with **Not Loaded**. The deck filters 96 kHz audio down to 48 kHz and then resamples it to 44.1 kHz as it does for a 48 kHz file; 88.2 kHz audio is filtered straight down to 44.1 kHz. Either way, content above 20 kHz does not fold back into the audible range. Title and tags show as for other files. 176.4/192 kHz files and WAVE_FORMAT_EXTENSIBLE WAVs are still refused. With the highest combinations, such as 96 kHz at 24 bit, the buffer can run short, which you hear as a dropout. 16-bit WAV files play cleanly on a real deck. 24-bit ones dropped out in the last measured runs; since then 88.2 kHz has worked well on a deck at 16 and 24 bit, and 96 kHz/24-bit WAV and FLAC files have played with a shorter buffer that fills more slowly ([#24](https://github.com/FruityLemonade/cdj-850-mods/issues/24)). | Load the track as you would any other track. |
| **USB WIDE tempo** | Gives you ±100% tempo for USB tracks. | Press **TEMPO** to step through ±6%, ±10%, ±16% and **WIDE**, the same cycle as on a CD. |
| **Loop resize** | Halves or doubles a playing loop, following the beat grid when the track has one. Doubling (`CALL ▶`) and first-half halving continue smoothly without jumping back to Loop-In; halving past the new out wraps immediately to Loop-In. | While a loop plays, press **CUE/LOOP CALL ◀** to halve it or **CALL ▶** to double it. Outside a loop the buttons work as normal. |
| **Auto standby** | Lets you choose a standby timeout of 20, 40, 60 or 120 minutes instead of 4 hours. Also works on USB with a stick mounted (stock firmware never goes to standby there): idle time counts while browsing, paused or cued, and any key, rotary or tempo fader move restarts it. Playing or looping a track keeps the deck awake. | Turn on **AUTO STANDBY** in **UTILITY**, then set **STANDBY TIME** (default 20 MIN). |
| **exFAT USB sticks** | Mounts exFAT sticks (MBR, GPT or unpartitioned) for browsing, the rekordbox database, playback and the deck's own writes (hot cues, settings), as on FAT. Development build 1.51 and older froze a real deck; that is fixed. Includes support for clusters over 64 KB (common on sticks above 32 GB). Those larger sticks have only been tried in the emulator so far. See [exFAT USB support](#exfat-usb-support). | Insert the stick. Firmware updates still need FAT32. |
| **Faster USB WAV decode** | Byte-swaps only the PCM the USB WAV decoder produced, and decodes each block in one pass. Decoded audio is unchanged. | Nothing to do. |
| **Faster USB decode buffering** | The USB decoders write their output through the cached address of the decode buffer, and at 44.1 kHz the decoded block goes straight into the PCM ring (one copy less). Decoded audio is unchanged. See [cached_decode_buf](mods/cached_decode_buf/README.md) and [pcm_zero_copy](mods/pcm_zero_copy/README.md). | Nothing to do. |
| **Shorter MEMORY CALL prefill** | After a USB MEMORY CALL (and hot-cue or Beat Jump restarts) playback resumes once 2.4 s are buffered instead of 5.3 s. See the [mod README](mods/fast_prefill/README.md). | Nothing to do. |
| **Jog effects** | The CDJ-400's jog effects, played by the CDJ-850's own DSP program: **JET** or **BUBBLE**, **WAH**, and **TRANS** or **ROLL** (USB), with **HOLD**. Full range takes about two turns of the jog wheel. In CDJ jog mode a touch engages JET or WAH and the jog sets the depth, which fades after you let go; the pitch bend still works when no effect is engaged. In VINYL jog mode BUBBLE, WAH and TRANS sound while the platter is held (or on HOLD), and the platter scratches as usual. ROLL loops a quarter beat while you touch the jog, faster or slower as you turn it, and slips back on release. The BEAT LEDs show the effect and HOLD. FX mode and hot-cue mode switch each other off. See the [mod README](mods/jog_fx/README.md). | Press **BEAT SELECT + VINYL** to arm FX mode (`JOG FX ON`). Then **BEAT 1** is JET (CDJ mode) or BUBBLE (VINYL mode), **BEAT 2** WAH, **BEAT 4** ROLL (CDJ mode) or TRANS (VINYL mode), **BEAT 8** HOLD; press the lit key again to turn the effect off. |
| **Loop cleared on track load** | Stock fix: loading a track clears the previous track's loop, so RELOOP/EXIT and the BEAT LEDs start clean. See the [mod README](mods/loop_load_reset/README.md). | Nothing to do. |
| **BPM and key in track lists** | USB track lists show each track's BPM and heard key in columns at the right edge, with no note icon in front of the title, and a long title scrolls under the cursor. With two decks on the USB link, a `!` in front of the key marks the tracks whose key mixes with the master deck's on the Camelot wheel; that needs USBdjLink 0.4.1. Played tracks get a star instead of `*`, and keys sort around the Camelot wheel. See the [mod README](mods/track_list/README.md). | Tap **MENU** in **BROWSE** to change the order. The marks show by themselves. |
| **USB link ([USBdjLink](https://github.com/FruityLemonade/USBdjLink))** | Lets the rear USB-B port export a computer's rekordbox library as the deck's USB source, with Tempo Sync and Beat Sync between two decks and a phase meter, shown only in USB link mode. The first **INFO** page shows `SYNC`, `MASTR` or `OFF` below the BPM. The first deck that plays becomes the master. Needs [USBdjLink 0.4.1](https://github.com/FruityLemonade/USBdjLink) or later on the computer; see [below](#play-from-a-computer-usbdjlink). | **BEAT SELECT + TEMPO** switches Beat Sync on and off, as SYNC does on a CDJ-2000NXS2, and picks the smallest tempo range that reaches the master. Nudging the jog drops to Tempo Sync, on the master too. Sync stays on for the next track until you switch it off or turn the deck off; after that the tempo holds until the fader meets it. **BEAT SELECT + MASTER TEMPO** makes a playing deck the sync master. In USB link mode the master lights **PC** as well as **USB**, and the other deck only **USB**. Press the rotary selector on the first **INFO** page to open the phase meter, and again to go back to the waveform; it has a **PHASE METER** item in **UTILITY**. |

### Switchable (both builds)

| Mod | UTILITY item | What it does | How to use it on the deck |
|---|---|---|---|
| **Quantized loops** | **QUANTIZE**, **QUANTIZE SIZE** | Makes auto beat loops, LOOP IN and LOOP OUT snap to the nearest quantize point of the rekordbox grid, behind or ahead. Loops wrap on the deck's 1.9 ms audio blocks taken straight from the grid, so every pass is within a block of the grid length and loops never drift, however many times they repeat. RELOOP, memory and hot-cue loops get the same. Needs USB tracks analysed in rekordbox. | Enable or disable **QUANTIZE** (`ON`/`OFF`, saved) and choose **1 BEAT**, **1/2 BEAT** or **1/4 BEAT** in **UTILITY > QUANTIZE SIZE**. Temporarily arm or disarm quantize in RAM with **BEAT SELECT + LOOP IN** (`QUANTIZE ON`/`OFF`). |
| **BPM decimals** | **BPM DECIMALS** | Shows the actual BPM to two decimal places, for example `132.25`, in place of the rekordbox BPM. | Open the **INFO** view on a track with a beat grid. |
| **INFO screen order** | **INFO ORDER** | A new first page for USB tracks: the scrolling title with the exact BPM beside it, and below them the rating (`5★`), the Camelot key and a countdown to the next memory cue in bars and beats, such as `12:3`. With **MASTER TEMPO** off, the key follows the pitch to the nearest semitone. With two decks on the USB link, a `!` marks a key that mixes with the master's track, `<`, `x` or `>` shows how the beats line up, and `SYNC`, `MASTR` or `OFF` stands below the BPM. | Press **INFO** on a USB track. The first page shows the title, the combined row and the waveform. Artist, Rating and Key, then Album and Comment, are on the next pages. |
| **Browse history &amp; sort** | **BROWSE MODS** | Marks rekordbox USB tracks played for more than a minute with a star in **BROWSE** (up to 1,024 tracks per stick, cleared when the stick is stopped or removed, or the deck is switched off), and sorts the **TRACK** list by BPM or key. | Tap **MENU** in **BROWSE** to cycle **BPM**, **Key** and **Default**, then open the **TRACK** category. |
| **Waveform** | **WAVEFORM**, **WAVE PLAYHEAD**, **BEAT GRID** | Replaces the **INFO** page 1 waveform strip with a live zoomed waveform drawn from rekordbox's own analysis where the stick has it. In close/medium zoom, clears the whole-track bottom cue bar to show only the zoomed active cue, and draws memory cues/loops, hot cues A–C, pending Loop-In red markers, and active loops on the top red strip. | On **INFO** page 1, turn the rotary selector counter-clockwise to zoom out: 4 s, 8 s, 16 s, whole track. Turn clockwise to zoom back in, down to 2.7 s. **WAVE PLAYHEAD** places the playhead at **LEFT 1/3** (default), **CENTER** or **LEFT**. **BEAT GRID** draws the beats as ticks on the red strip (**OFF**, the default), or the beats and the playhead as the tallest bars in the waveform. Displays differ between decks: try **DECK A** first, and **DECK B** if its bars show gaps. The deck remembers **BEAT GRID** itself, not the stick. **WAVEFORM** set to **OFF** brings back the stock waveform. |

### Development only: switchable, kinks left to iron out

| Mod | UTILITY item | What it does | How to use it on the deck |
|---|---|---|---|
| **Hot cues** | **HOT CUES** | Turns **BEAT 1**, **2** and **4** into hot cues A, B and C. Reads the hot cues set in rekordbox and saves new ones to the USB stick. Lit beat LEDs mark set slots, blinking ones empty slots, and **BEAT 8** blinks while active. Triggering a hot cue auto-plays immediately even from pause or cue. With quantize on, a new cue lands on the nearest beat, and a pad pressed up to a quarter of **QUANTIZE SIZE** late lands that much into the cue, so the track stays on the beat. Jumps are instant from anywhere in the track, even on the first press: after a track loads, the first 1.92 seconds of each hot cue are decoded into memory in the background while it plays. Until a cue is ready (the first seconds after loading) a jump prefills 2.4 s instead of 5.3 s. | Enable in **UTILITY > HOT CUES**. Press **BEAT SELECT + RELOOP** to arm or disarm hot cues in RAM (`HOT CUE ON`/`OFF`). Press a pad to jump and play, or set an empty slot. Hold **BEAT 8** and press a pad to delete its cue. |
| **Slip mode** | **SLIP MODE** | Keeps a shadow playhead running at the tempo-fader speed during held beat-button loop rolls, **REV** reverse, **VINYL** scratch/backspin, and pause, then jumps back to where the track would have been. With quantize on it lands on the next quantize point, or at once if you let go up to a quarter of **QUANTIZE SIZE** late. The jog **VINYL** indicator blinks while slip mode is active. Holding **REV** for 0.75 s triggers momentary slip-reverse until released even when slip mode isn't armed; normal **REV** presses stay stock unless armed. | Enable in **UTILITY > SLIP MODE**. Press **BEAT SELECT + LOOP OUT** to arm/disarm slip mode in RAM (`SLIP ON`/`SLIP OFF`). Hold **BEAT 1**, **2**, **4** or **8** to roll, hold **REV** for 0.75 s for momentary slip-reverse, or use **REV**, jog touch (**VINYL**), or **PLAY/PAUSE** while armed. |

### Development only: always on, kinks left to iron out

| Mod | What it does | How to use it on the deck |
|---|---|---|
| **Beat Jump (prototype)** | **BEAT SELECT + TRACK SEARCH** jumps forward or back by the beat-loop size on the rekordbox grid; while a loop plays it moves the loop. See the [mod README](mods/beat_jump/README.md). | Hold **BEAT SELECT** and press **TRACK SEARCH**. |

### See them on the display

<table>
  <tr>
    <td valign="top" width="33%">
      <picture>
        <source media="(prefers-reduced-motion: reduce)" srcset="web/clip-loop-still.webp">
        <img src="web/clip-loop.webp" alt="Deck display with a four beat loop as a red bar above the progress bar, first doubled and then halved three times" width="280">
      </picture><br>
      <b>Loop resize.</b> The red bar is the loop. CUE/LOOP CALL ▶ doubles it, ◀ halves it.
    </td>
    <td valign="top" width="33%">
      <picture>
        <source media="(prefers-reduced-motion: reduce)" srcset="web/clip-hotcue-still.webp">
        <img src="web/clip-hotcue.webp" alt="Deck display showing HOT CUE ON, then the waveform jumping between two hot cues" width="280">
      </picture><br>
      <b>Hot cues.</b> Arm the pads, then jump to the drop and back. Development build only.
    </td>
    <td valign="top" width="33%">
      <picture>
        <source media="(prefers-reduced-motion: reduce)" srcset="web/clip-slip-still.webp">
        <img src="web/clip-slip.webp" alt="Deck display showing SLIP ON, then a short loop roll and a stretch in reverse, each ending further along in the track" width="280">
      </picture><br>
      <b>Slip mode.</b> A loop roll, then REV. Each time, the track lands where it would have been. Development build only.
    </td>
  </tr>
  <tr>
    <td valign="top" width="33%">
      <picture>
        <source media="(prefers-reduced-motion: reduce)" srcset="web/clip-link-still.webp">
        <img src="web/clip-link.webp" alt="Deck display listing three drives on the computer, then opening one, picking a track and playing it" width="280">
      </picture><br>
      <b>Your computer's library.</b> Pick a drive over USBdjLink, then browse and play.
    </td>
    <td valign="top" width="33%">
      <picture>
        <source media="(prefers-reduced-motion: reduce)" srcset="web/clip-sort-still.webp">
        <img src="web/clip-sort.webp" alt="Deck display with the track list and its BPM and key columns, sorted by BPM and then by key, with a star in front of the track that was played" width="280">
      </picture><br>
      <b>Track lists.</b> BPM and key at the right, sorted by either. The star marks what you've played.
    </td>
    <td valign="top" width="33%">
      <picture>
        <source media="(prefers-reduced-motion: reduce)" srcset="web/clip-jump-still.webp">
        <img src="web/clip-jump.webp" alt="Deck display showing BEAT JUMP +8 and BEAT JUMP -8 while the waveform jumps ahead and back" width="280">
      </picture><br>
      <b>Beat Jump.</b> Skip ahead or back on the beat. Development build only.
    </td>
  </tr>
</table>

Recorded in the emulator with demo tracks.

## Play from a computer: USBdjLink

Both builds include the firmware half of [USBdjLink](https://github.com/FruityLemonade/USBdjLink). The other half is a small bridge app for macOS, Linux and Windows. Together they let the deck browse and play rekordbox exports on a computer through its rear **USB-B** port, as if a stick were plugged into the top.

1. Build and start the bridge on the computer: `cdj850-bridge link-usb` ([quick start](https://github.com/FruityLemonade/USBdjLink#quick-start)). Plug a rekordbox USB stick into the computer, or name an export folder or image.
2. Connect the deck's rear USB-B port to the computer with a USB A-to-B cable.
3. Press **USB** and **PC** together. The deck lists the bridge's drives.
4. Turn and push the rotary selector to open one in the normal rekordbox browser. **BACK** at its top menu returns to the list; **USB** alone returns to the top USB port.
5. With the bridge on Linux, such as a Raspberry Pi, hold **USB STOP** for about two seconds before pulling a stick, and wait for `SAFE TO REMOVE` ([messages](https://github.com/FruityLemonade/USBdjLink#eject-a-stick)).

**How it works.** On **USB+PC** the mod switches the deck's single USB controller to the rear port while keeping the deck a player, and adds a vendor interface the bridge talks to. The deck mounts the selected drive as its normal USB drive, and every sector its stock file system reads is sent to the bridge as a block request and answered from the computer. With `--lan`, the bridge also lists the USB and SD media of Pro DJ Link players on the same network, such as a CDJ-2000 or XDJ-1000 ([LAN players](https://github.com/FruityLemonade/USBdjLink#browse-a-lan-players-stick); tested only with a simulated player so far). With several decks on one bridge, memory cues, the Tag List and History are shared, the phase meter shows the other deck's beats above yours, **BEAT SELECT + TEMPO** syncs beats and tempo and switches to the smallest tempo range that reaches the master, and **BEAT SELECT + MASTER TEMPO** picks the master. With Beat Sync and Quantize on, **PLAY** waits for the next matching beat, and a press up to a quarter beat late starts at once, on the beat. For the closest sync, install the same build on both decks. The full explanation is in [How USBdjLink works](https://github.com/FruityLemonade/USBdjLink/blob/main/docs/how-it-works.md); the firmware side is described in [docs/usbb-link-firmware.md](docs/usbb-link-firmware.md).

USBdjLink has been tested on real CDJ-850s.

## exFAT USB support

This repository includes an [exFAT mod](mods/exfat/README.md) for browsing, playing and writing to exFAT media. Normal builds since **1.61** and development builds since **1.60** include it, with support for clusters over 64 KB (common above 32 GB) and the fix for the freeze in development 1.51. Those larger sticks have only been tried in the emulator so far. The mod is also available through the emulator project’s CLI. Install firmware updates from a FAT32 stick.

## Going back to stock firmware

Install Pioneer's original v1.13 `C850MAIN.UPD` with the USB update procedure above. It installs over a patched deck as it is: there is nothing to patch, relabel or rename.

## Feedback

Found a bug or missing a feature? [Open an issue](https://github.com/FruityLemonade/cdj-850-mods/issues/new). Reports from real decks are the most useful, above all for the parts marked as only run in the emulator: say what VERSION No. shows, the file type and the USB stick.

## How the patcher works

The browser checks the SHA-256 of your file to make sure it is the original v1.13 update. It then applies the patches in a Web Worker and offers the result as a download. The worker loads a pinned Pyodide runtime from jsDelivr and compresses the firmware with a JavaScript port of the reference LZSS encoder.

## Development

Want to help? [CONTRIBUTING.md](CONTRIBUTING.md) explains where things go and what a pull request needs.

This repository holds the mod sources for the CDJ-850 (`mods/`: one folder per mod, plus the patching framework `sigpatch.py`, `patch_main.py`, `patch_update.py`, `validate.py`, `payloadbuild.py`, the loader and the shared payload code), their tests (`tests/`), the design notes (`docs/`, start with [docs/mods.md](docs/mods.md) and [docs/cdj850-modding.md](docs/cdj850-modding.md)) and the browser patcher (`patcher.py`, `build.py`, `web/`; the builds and the feature list the site shows are in `patcher.py`). CDJ-350 mods are no longer maintained here and now live in [FruityLemonade/cdj-350-mods](https://github.com/FruityLemonade/cdj-350-mods). The [CDJ-850 emulator](https://github.com/FruityLemonade/cdj-850-emulator) is where the mods are tried out; this repository needs it only for the live tests.

`vendor/` holds copies of emulator code the mods import: `launcher/`, `models/` and `scripts/firmware/`. Do not edit it by hand: `sync_vendor.py` replaces it, and `vendor/UPSTREAM` names the emulator commit.

### Releasing a build

Merging to `main` publishes the site, so a merged mod change is a release. Every release gets its own number, so a bug report's VERSION No. names one exact build. When you change a mod:

1. Run `python3 tools/release.py bump`. It compares your work with `origin/main`, gives every build that changed the next free number in `patcher.py` and adds a heading for it to [CHANGELOG.md](CHANGELOG.md).
2. Write the notes under that heading, for the person using the deck.
3. Open the pull request. The **version numbers** check fails if a build changed but kept its number, if the number was used before, or if the notes are missing.

After the merge, the `pages` workflow publishes the site and then a [GitHub release](https://github.com/FruityLemonade/cdj-850-mods/releases) (`v1.52`, for example) with those notes. Development builds are marked as pre-releases. No firmware is attached.

Changes to the site, READMEs or tests need no new number. The check does not cover `vendor/`, which the hourly sync commits to `main` by itself. If a sync changes the firmware a build makes, raise the numbers by hand.

The updater compares only the first digit and the two after the dot, so a number is always `D.DD`: `1.50.1` would count as `1.50` and be skipped. Files made on the command line with `patch_update.py` still get `0.13`, which marks them as your own builds.

### Tests

```sh
python3 -m pip install -r requirements-dev.txt
python3 -m pytest tests
```

This runs the static tests. Tests that need the stock firmware, the SH toolchain or the emulator skip with a reason. To run the live tests, which boot the emulator's QEMU (`-M cdj850`), point `CDJ_EMULATOR` at an emulator checkout that has its QEMU build, `extract/` firmware images and `tools/baken`:

```sh
CDJ_EMULATOR=/path/to/cdj-850-emulator python3 -m pytest tests
```

`CDJ_EMULATOR` is also where `mods/validate.py` looks for the stock firmware, and where `tools/cdj850_rollback.py` and the other emulator-driving scripts in `tools/` find the emulator's helpers. Build the SH toolchain once with `tools/sh_elf_toolchain.sh` (it installs into `tools/sh-elf`, which `payloadbuild.py` finds by itself; `CDJ850_SH_ELF` can point elsewhere) to run the payload tests. The [tests workflow](.github/workflows/tests.yml) runs the static tests on every push.

### Building the patcher site

Build the SH-2A toolchain once, or put the `sh-elf-*` tools on your PATH, or point `CDJ850_SH_ELF` at the toolchain prefix, for example `/opt/sh-elf/bin/sh-elf-`.

```sh
tools/sh_elf_toolchain.sh
python3 sync_vendor.py ../cdj-850-emulator   # optional: refresh vendor/ from a local emulator checkout
python3 build.py
python3 -m http.server 8000 --directory dist
```

Open `http://localhost:8000/`. The build compiles the mod payloads for each build using the existing compiler driver. It needs no firmware file. `patcher.zip` keeps the layout the browser expects: `launcher/`, `models/`, `mods/` and `scripts/firmware/` side by side, with `mods/` taken from this repository and the rest from `vendor/`. GitHub Pages serves the static build from the `gh-pages` branch.

The [pages workflow](.github/workflows/pages.yml) checks the emulator's `main` branch every hour and commits any change to `vendor/`, then rebuilds the payloads (with the toolchain built from `tools/sh_elf_toolchain.sh`, cached) and publishes the site; a push to `main` rebuilds it as well. A CDJ-850 mod in `mods/` shows up as a warning in `sync_vendor.py` until it is added to one of the build lists (`ALWAYS_ON`, `SWITCHABLE`, `LINK`, `KNOWN_ISSUES` or `UNTESTED`) in `patcher.py`, the browser adapter, or to `NOT_OFFERED` in `sync_vendor.py`. Give it an entry in `FEATURES` there too, which is what the site shows (or in `UNLISTED`); the [site guide](docs/site-guide.md) has the steps, the wording and the look. See [LICENSE](LICENSE). The site's typeface, [Archivo](https://github.com/Omnibus-Type/Archivo), is under the SIL Open Font License (`web/archivo-LICENSE.txt`).

### USB link firmware

The `usbb_link`, `usbb_ramdisk` and `usbb_sector` mods are the firmware side of [USBdjLink](https://github.com/FruityLemonade/USBdjLink). Their build records are in [docs/usbb-link-builds](docs/usbb-link-builds), and [docs/usbb-link-firmware.md](docs/usbb-link-firmware.md) shows how to build an emulator flash with them. The bridge repository runs the end-to-end checks.

### Enabling the patch counter

The total at the top of the page counts every firmware patched with this patcher and the [CDJ-350 one](https://github.com/FruityLemonade/cdj-350-mods), added together. Each patcher raises only its own counter, when the download is ready, and reads the other (`OTHER_COUNTER_URL` in `web/app.mjs`). If either doesn't answer, no total is shown. The browser sends an empty request without cookies or firmware data. The total is an estimate because the service receives reports from the browser.

1. From the repository root, deploy the counter with `npx wrangler deploy --config counter/wrangler.toml` using a Cloudflare account.
2. Set the GitHub Actions repository variable `PATCH_COUNTER_URL` to the deployed Worker URL followed by `/patches`.
3. Run the `pages` workflow on `main` to publish the site with the configured endpoint.

For local development, run `npx wrangler dev --config counter/wrangler.toml --var ALLOWED_ORIGIN:http://localhost:8000` and build the site with `PATCH_COUNTER_URL=http://localhost:8787/patches`. Builds without the variable leave the counter off.

## Related projects

| Project | What it is |
| --- | --- |
| [USBdjLink](https://github.com/FruityLemonade/USBdjLink) | The computer-side bridge for the USB link: play rekordbox exports from a computer on CDJ-850s over the rear USB-B port |
| [cdj-850-emulator](https://github.com/FruityLemonade/cdj-850-emulator) | Emulator for the CDJ-850, CDJ-350 and CDJ-400, where the mods are developed and tested |
| [cdj-350-mods](https://github.com/FruityLemonade/cdj-350-mods) | The CDJ-350 mods and browser patcher (maintained separately; no longer kept in this repository) |
