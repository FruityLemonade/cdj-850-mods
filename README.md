# CDJ-850 Firmware Patcher

Custom firmware for the Pioneer CDJ-850: FLAC, a zoomed waveform, quantized loops, BPM and key in the track lists, jog effects, hot cues, slip mode and more. With [USBdjLink](#play-from-a-computer-usbdjlink), the deck also plays a rekordbox library straight from a computer. Pick a build on the patcher page, add Pioneer's firmware file, and download an update that's ready to install.

<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="web/deck.webp">
    <img src="web/deck-playing.webp" alt="CDJ-850 playing a track, with a loop active, the zoomed waveform on the display and the jog display turning" width="340">
  </picture>
</p>
<p align="center">
  <a href="https://fruitylemonade.github.io/cdj-850-mods/"><b>Open the patcher</b></a> · <a href="CHANGELOG.md">Changelog</a> · <a href="https://github.com/FruityLemonade/cdj-850-mods/issues">Issues</a>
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

Left: the phase meter, with a second deck linked over USBdjLink. Right: the zoomed waveform. All pictures here come from the [emulator](https://github.com/FruityLemonade/cdj-850-emulator).

> [!WARNING]
> The main risk of custom firmware is a crash during playback. If anything goes wrong, you can install Pioneer's original update again, so keep that file. Overall, the risk is similar to any firmware update. Try a new build at home before you play out with it.

**On this page:** [Builds](#builds) · [Install](#install) · [Mods](#mods) · [USBdjLink](#play-from-a-computer-usbdjlink) · [exFAT](#exfat-usb-support) · [Back to stock](#going-back-to-stock-firmware) · [Feedback](#feedback) · [Development](#development) · [Related projects](#related-projects)

## Builds

| Build | What you get |
|---|---|
| **Normal** (1.69) | For playing out. Every mod in it has been tested on a real CDJ-850, including the USB link with [USBdjLink 0.4.1](https://github.com/FruityLemonade/USBdjLink). |
| **Development** (1.70) | Everything in the normal build, plus **hot cues**, **slip mode** and **Beat Jump**. They run on a real CDJ-850 too, but still have rough edges. |

Known limits:

- With the highest sample rates, such as 96 kHz at 24 bit, the buffer can run short, which you hear as a dropout ([#24](https://github.com/FruityLemonade/cdj-850-mods/issues/24)).
- The phase meter sometimes flickers for a moment ([#56](https://github.com/FruityLemonade/cdj-850-mods/issues/56)).
- exFAT sticks with clusters over 64 KB, common above 32 GB, have only been tried in the emulator so far.
- Development only: Beat Jump runs out of buffer on bigger jumps.

## Install

The [patcher](https://fruitylemonade.github.io/cdj-850-mods/) guides you through four steps:

1. **Choose a build.**
2. **Add the original firmware:** Pioneer's CDJ-850 **v1.13** update, `C850MAIN.UPD`. The patcher checks that it's the unmodified file. It never leaves your computer.
3. **Patch it** and download the new `C850MAIN.UPD`.
4. **Install it.** Copy the file to the top level of a FAT32 USB stick. Turn the deck on while holding **USB SELECT + RELOOP**, and insert the stick when the display asks for it. When it shows **COMPLETE!**, turn the deck off and on again.

To check, open **UTILITY** and turn to **VERSION No.** It shows the number of your build, then the firmware it's based on: `Ver. 1.69 (1.13)`.

The update installs over stock, over the other build and over earlier releases. The deck skips an update with the number it already runs.

## Mods

Both builds have every mod below, unless it says **development only**. The patcher page also makes a cheat sheet of all the buttons to print.

### Switch mods on and off

Mods with a menu item are listed in **UTILITY**, after **VERSION No.** Hold **MENU/UTILITY**, turn the rotary selector to the item and press it to change the value. The mods start **ON**. **WAVEFORM**, **QUANTIZE** and the rest are saved in `PIONEER/MODSET.DAT` on your USB stick, so they travel with it. **BEAT GRID** is saved on the deck, because displays differ.

Quantize, jog effects, hot cues and slip mode also have a **BEAT SELECT** shortcut. It isn't saved. Quantize, hot cues and slip mode need their **UTILITY** item **ON** for it to work.

### Loops and performance

| Mod | What it does | On the deck |
|---|---|---|
| **[Quantized loops](mods/quant_loops/README.md)** | LOOP IN, LOOP OUT and auto beat loops snap to the nearest point of the rekordbox grid. Loops never drift, however long they run. | **BEAT SELECT + LOOP IN** turns it off and on again. **UTILITY: QUANTIZE**, and **QUANTIZE SIZE** for 1, 1/2 or 1/4 beat. |
| **[Loop resize](mods/loop_resize/README.md)** | Halves or doubles a playing USB loop, from 1/16 beat to 32 beats, on the grid when the track has one. | While a loop plays, **CUE/LOOP CALL ◀** halves it and **▶** doubles it. |
| **[Jog effects](mods/jog_fx/README.md)** | The CDJ-400's JET, BUBBLE, WAH, TRANS and ROLL on the jog wheel. | **BEAT SELECT + VINYL**, then a BEAT key. See [below](#jog-effects). |
| **[Hot cues](mods/hot_cues/README.md)**<br>development only | Three hot cues, A, B and C. Reads the ones set in rekordbox and saves new ones to the stick. | **BEAT SELECT + RELOOP**, then a BEAT key. See [below](#hot-cues-development-only). |
| **[Slip mode](mods/loop_roll/README.md)**<br>development only | The track keeps running underneath a loop roll, reverse, scratch or pause, then picks up where it would have been. | **BEAT SELECT + LOOP OUT**. See [below](#slip-mode-development-only). |
| **[Beat Jump](mods/beat_jump/README.md)**<br>development only | Jumps 1 to 32 beats on the grid. In a loop, it moves the loop. | **BEAT SELECT + TRACK SEARCH** jumps. **BEAT SELECT + BEAT 1/2/4/8** sets the size; press 8 again for 16 and 32. |

### Display and track lists

| Mod | What it does | On the deck |
|---|---|---|
| **[Waveform](mods/waveform/README.md)** | A live zoomed waveform, drawn from rekordbox's analysis when the track has one, with the loop and the beats. | Turn the rotary selector on the first **INFO** page. See [below](#waveform). |
| **[INFO screen](mods/info_order/README.md)** | A new first page: scrolling title, BPM with two decimals, rating, Camelot key and a countdown to the next memory cue in bars and beats, such as `12:3`. The key is the one you hear: with **MASTER TEMPO** off it follows the tempo. Hot cues don't count in the countdown yet. | Press **INFO** on a USB track. **UTILITY: INFO ORDER**, **BPM DECIMALS** |
| **[BPM and key in track lists](mods/track_list/README.md)** | BPM and the key you hear, in columns at the right edge. Long titles scroll under the cursor. With two decks linked, `!` marks tracks whose key mixes with the master's. | Nothing to do. |
| **[Sort and played marks](mods/browse/README.md)** | Sorts track lists by BPM, or by key around the Camelot wheel. Tracks you've played for 60 seconds get a star, until you stop the stick or turn the deck off. | Tap **MENU** in **BROWSE** for **BPM**, **Key** or **Default**. **UTILITY: BROWSE MODS** |
| **[BPM up to 999](mods/bpm999/README.md)** | Raises the BPM limit from 180, for beat grids and the display. | Nothing to do. |

### Files, playback and small fixes

| Mod | What it does | On the deck |
|---|---|---|
| **[USB link](#play-from-a-computer-usbdjlink)** | Plays your computer's rekordbox library, and links decks with Beat Sync and a phase meter. | Press **USB** and **PC** together. |
| **[FLAC](mods/flac/README.md)** | Plays stereo FLAC from USB, 16 or 24 bit, at 44.1, 48, 88.2 or 96 kHz. | Load it like any other track. |
| **[96 and 88.2 kHz files](mods/hires/README.md)** | Plays WAV, AIFF and FLAC files that stock refuses with **Not Loaded**. 176.4 and 192 kHz files and WAVE_FORMAT_EXTENSIBLE WAVs still don't load. | Load it like any other track. |
| **[exFAT sticks](mods/exfat/README.md)** | Browses, plays from and saves to exFAT sticks. See [exFAT USB support](#exfat-usb-support). | Insert the stick. |
| **WIDE tempo** | ±100% tempo for USB tracks, as on CD. | **TEMPO** steps through ±6%, ±10%, ±16% and **WIDE**. |
| **[Auto standby](mods/auto_standby/README.md)** | Standby after 20, 40, 60 or 120 minutes instead of 4 hours, even with a stick inserted. A playing track keeps the deck awake. | Turn on **AUTO STANDBY** in **UTILITY**, then set **STANDBY TIME**. |
| **[Faster start from cues](mods/fast_prefill/README.md)** | After a memory cue, playback starts once 2.4 seconds are loaded instead of 5.3. | Nothing to do. |
| **Lighter USB playback** | Leaves the processor less to do, with the same sound: [wav_swap_half](mods/wav_swap_half/README.md), [wav_one_pass](mods/wav_one_pass/README.md), [cached_decode_buf](mods/cached_decode_buf/README.md), [pcm_zero_copy](mods/pcm_zero_copy/README.md). | Nothing to do. |
| **[No leftover loops](mods/loop_load_reset/README.md)** | RELOOP/EXIT no longer starts the previous track's loop on a new track. | Nothing to do. |

Quantize, hot cues on the beat, Beat Jump, sorting and the BPM and key columns need USB tracks analysed in rekordbox.

### Waveform

- **Zoom:** on the first **INFO** page, turn the rotary selector counterclockwise to zoom out from 4 seconds to 8, 16 and the whole track. Clockwise zooms back in, down to 2.7 seconds.
- **Zoomed in,** the red strip above the waveform shows the playing loop, the playhead and, with **BEAT GRID** off, the beats. The bar at the bottom shows the current cue point. All memory cues are in the whole-track view.
- **UTILITY: WAVE PLAYHEAD** puts the playhead at **LEFT 1/3**, **CENTER** or **LEFT**.
- **UTILITY: BEAT GRID** draws the beats and the playhead as the tallest bars in the waveform. Try **DECK A** first, and **DECK B** if the bars show gaps. **OFF** is the default.
- **UTILITY: WAVEFORM** set to **OFF** brings back the stock waveform.

### Jog effects

**BEAT SELECT + VINYL** turns effect mode on and off (`JOG FX ON`). Press a lit key again to turn its effect off.

| Key | CDJ jog mode | VINYL jog mode |
|---|---|---|
| **BEAT 1** | JET | BUBBLE |
| **BEAT 2** | WAH | WAH |
| **BEAT 4** | ROLL, a quarter beat (USB only) | TRANS |
| **BEAT 8** | HOLD | HOLD |

In CDJ mode, touch the jog to start the effect and turn it to set the depth, about two turns from one end to the other. In VINYL mode, the effect sounds while you hold the platter, and you can scratch as usual. HOLD keeps it running after you let go. Effect mode and hot cues switch each other off.

### Hot cues (development only)

**BEAT SELECT + RELOOP** turns them on and off (`HOT CUE ON`). **BEAT 1**, **2** and **4** are then hot cues A, B and C.

- **Lit key:** jump there and play, also from pause.
- **Blinking key:** set a hot cue. With quantize on, it lands on the nearest beat.
- **BEAT 8 + key:** delete that hot cue from the stick.
- **Late presses:** with quantize on, a press up to a quarter of **QUANTIZE SIZE** late still keeps the track on the beat.
- **Speed:** jumps are instant once the deck has read the cues, a few seconds after loading.

### Slip mode (development only)

**BEAT SELECT + LOOP OUT** turns it on and off (`SLIP ON`). The **VINYL** mark in the jog display blinks while it's on.

- **Loop roll:** hold **BEAT 1**, **2**, **4** or **8**.
- **Reverse, scratch, pause:** use **REV**, the jog in VINYL mode or **PLAY/PAUSE** as usual.
- **Slip reverse:** hold **REV** for 0.75 seconds. This works without turning slip mode on.

When you let go, the track lands where it would have been. With quantize on, it lands on the next quantize point.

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

Both builds include the firmware half of [USBdjLink](https://github.com/FruityLemonade/USBdjLink). The other half is a small bridge app for macOS, Linux and Windows. Together they let the deck browse and play rekordbox exports on a computer through its rear **USB-B** port, as if a stick were plugged into the top. It has been tested on real CDJ-850s.

1. Get USBdjLink 0.4.1 or later and start it on the computer: `cdj850-bridge link-usb` ([quick start](https://github.com/FruityLemonade/USBdjLink#quick-start)). Plug a rekordbox stick into the computer, or name an export folder or disk image.
2. Connect the deck's rear USB-B port to the computer with a USB A-to-B cable.
3. Press **USB** and **PC** together. The deck lists the computer's drives.
4. Turn and press the rotary selector to open one. **BACK** at its top menu returns to the list, and **USB** alone returns to the top USB port.
5. With the bridge on Linux, such as a Raspberry Pi, hold **USB STOP** for 1.5 seconds before you pull a stick, and wait for `SAFE TO REMOVE` ([messages](https://github.com/FruityLemonade/USBdjLink#eject-a-stick)).

### Two decks on one computer

Install the same build on both decks. They share memory cues, the Tag List, History and played marks, and they can sync:

| Press | What happens |
|---|---|
| **BEAT SELECT + TEMPO** | Beat Sync on or off. The deck picks the smallest tempo range that reaches the master, and sync stays on for the next track. After you switch it off, the tempo holds until the fader meets it. |
| Nudge the jog | Drops to Tempo Sync, which matches only the tempo. Nudging the master does the same to the decks that follow it. |
| **BEAT SELECT + MASTER TEMPO** | Makes a playing deck the master. Until then, it's the first deck that plays. The master lights **PC** as well as **USB**. |
| **PLAY**, with Beat Sync and quantize on | Starts on the next matching beat. A press up to a quarter beat late starts at once, on the beat. |
| Rotary selector on the first **INFO** page | Opens the phase meter, the other deck's beats above yours. Press again for the waveform. **UTILITY: PHASE METER** turns it off. |

While linked, the first **INFO** page shows `SYNC`, `MASTR` or `OFF` below the BPM, a `!` when the key mixes with the master's track, and `<`, `x` or `>` for how the beats line up.

### Pro DJ Link players

With `--lan`, the drive list also shows the USB sticks and SD cards in Pro DJ Link players on the same network, such as a CDJ-2000 or XDJ-1000 ([setup](https://github.com/FruityLemonade/USBdjLink#browse-a-lan-players-stick)). This has only been tested with a simulated player so far.

[How USBdjLink works](https://github.com/FruityLemonade/USBdjLink/blob/main/docs/how-it-works.md) explains the whole path, and [docs/usbb-link-firmware.md](docs/usbb-link-firmware.md) the firmware side.

## exFAT USB support

Both builds browse, play from and save to exFAT sticks (MBR, GPT or unpartitioned), as on FAT32. Two things to know:

- **Firmware updates still need a FAT32 stick.**
- **Large sticks:** clusters over 64 KB, common above 32 GB, are supported but have only been tried in the emulator so far. If you use one, [tell us how it goes](https://github.com/FruityLemonade/cdj-850-mods/issues/new).

Development build 1.51 and older could freeze the deck with an exFAT stick. If you still run one of those, update first. Details are in the [mod README](mods/exfat/README.md).

## Going back to stock firmware

Install Pioneer's original v1.13 `C850MAIN.UPD` the same way. It goes straight over a patched deck: there's nothing to patch or rename.

## Feedback

Found a bug or missing a feature? [Open an issue](https://github.com/FruityLemonade/cdj-850-mods/issues/new) and say what **VERSION No.** shows, the file type and the USB stick. Reports from real decks help most, "works on my deck" included.

## How the patcher works

The browser checks the SHA-256 of your file to make sure it is the original v1.13 update. It then applies the patches in a Web Worker and offers the result as a download. The worker loads a pinned Pyodide runtime from jsDelivr and compresses the firmware with a JavaScript port of the reference LZSS encoder.

## Development

Want to help? [CONTRIBUTING.md](CONTRIBUTING.md) explains where things go and what a pull request needs.

| Path | What's in it |
|---|---|
| `mods/` | One folder per mod, plus the patching framework, the loader and the shared payload code |
| `patcher.py`, `build.py`, `web/` | The browser patcher. The builds and the feature list the site shows are in `patcher.py` |
| `tests/` | The tests, see [below](#tests) |
| `docs/` | Design notes. Start with [docs/mods.md](docs/mods.md) and [docs/cdj850-modding.md](docs/cdj850-modding.md) |
| `vendor/` | Emulator code the mods import. Don't edit it by hand: `sync_vendor.py` replaces it, and `vendor/UPSTREAM` names the emulator commit |

The mods are tried out in the [CDJ-850 emulator](https://github.com/FruityLemonade/cdj-850-emulator). This repository needs it only for the live tests.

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

Build the SH-2A toolchain once with the first command below. If you already have one, put its `sh-elf-*` tools on your PATH or point `CDJ850_SH_ELF` at the prefix, for example `/opt/sh-elf/bin/sh-elf-`.

```sh
tools/sh_elf_toolchain.sh
python3 sync_vendor.py ../cdj-850-emulator   # optional: refresh vendor/ from a local emulator checkout
python3 build.py
python3 -m http.server 8000 --directory dist
```

Open `http://localhost:8000/`. The build compiles the mod payloads for each build using the existing compiler driver. It needs no firmware file. `patcher.zip` keeps the layout the browser expects: `launcher/`, `models/`, `mods/` and `scripts/firmware/` side by side, with `mods/` taken from this repository and the rest from `vendor/`. GitHub Pages serves the static build from the `gh-pages` branch.

The [pages workflow](.github/workflows/pages.yml) checks the emulator's `main` branch every hour and commits any change to `vendor/`, then rebuilds the payloads (with the toolchain built from `tools/sh_elf_toolchain.sh`, cached) and publishes the site; a push to `main` rebuilds it as well. A CDJ-850 mod in `mods/` shows up as a warning in `sync_vendor.py` until it is added to one of the build lists (`ALWAYS_ON`, `SWITCHABLE`, `LINK`, `KNOWN_ISSUES` or `UNTESTED`) in `patcher.py`, the browser adapter, or to `NOT_OFFERED` in `sync_vendor.py`. Give it an entry in `FEATURES` there too, which is what the site shows (or in `UNLISTED`); the [site guide](docs/site-guide.md) has the steps, the wording and the look.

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
|---|---|
| [cdj-350-mods](https://github.com/FruityLemonade/cdj-350-mods) | The CDJ-350 mods and [their patcher](https://fruitylemonade.github.io/cdj-350-mods/), developed separately |
| [USBdjLink](https://github.com/FruityLemonade/USBdjLink) | The computer app for the USB link |
| [cdj-850-emulator](https://github.com/FruityLemonade/cdj-850-emulator) | Emulator for the CDJ-850, CDJ-350 and CDJ-400, where the mods are developed and tried out |

## Credits and license

Thanks to [irvingjrrr-debug](https://github.com/irvingjrrr-debug/cdjs-350-mod), whose CDJ-350 mods led to the fixes for sorting, loops and Beat Jump, and to the BPM, key and key matches in the track lists.

Licensed under [GPL-2.0-or-later](LICENSE). The site's typeface, [Archivo](https://github.com/Omnibus-Type/Archivo), is under the SIL Open Font License (`web/archivo-LICENSE.txt`).
