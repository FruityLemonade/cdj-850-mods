# CDJ-850 exFAT mod

Lets a CDJ-850 (MAIN 1.13) use USB sticks formatted **exFAT**. Stock firmware
only knows FAT12, FAT16 and FAT32: it rejects an exFAT stick and shows
`NO USB`.

With the mod an exFAT stick mounts, browses (rekordbox database or folders)
and plays every format the deck plays, FLAC included with the `flac` mod.
FAT sticks keep running the stock FAT code.

## What works on exFAT, and what does not (yet)

| | exFAT | notes |
|---|---|---|
| Mount (MBR partition type 07, GPT, or no partition table) | yes | 512-byte sectors, any cluster size |
| rekordbox database browse, track load, playback, search | yes | `export.pdb` is opened `r+` and its pages are rewritten in place, as on FAT |
| Folder browse | yes | long names, Unicode; lookups are exact first, then case-insensitive (ASCII and Latin-1) |
| Writes inside an existing file | yes | never past the file's valid data length |
| New files and folders, growing or truncating files, renaming, deleting, attributes | **no** | refused with an error, like a full stick |
| Hot cues *saved* to the stick, UTILITY settings in `MODSET.DAT`, history | **no** | they need new space on the stick; everything still works for the session |
| Firmware updates from an exFAT stick | **no** | service mode runs stock code by design: use a FAT32 stick for `C850MAIN.UPD` |

On a stick it has not seen before, the deck creates `/PIONEER/CDJ` and
`/PIONEER/MPJ` at mount and `/PIONEER/USBANLZ/USBMNG.DAT`. A stick without
`/PIONEER` also needs `/PIONEER` and `/PIONEER/USBANLZ` created. On exFAT these
are refused, so `USB ERROR` shows for about 2 seconds: once at mount (a
missing folder) and once at the first track load (a missing `USBMNG.DAT`).
Browsing and playback then work as normal. To avoid the message, copy the
`PIONEER` folder from a FAT stick the deck has used once onto the exFAT stick.
It holds those folders and a 400 KB `USBMNG.DAT`, and the rekordbox export
next to them is kept.

## How it works

See [the modding reference, section 4b.14](../../docs/cdj850-modding.md) for the
firmware side. In short:

- **Mount.** Two pool redirects inside the stick's mount
  (`usb_volume_mount`, `0x0C01D10A`, outside the boot-critical closure). When
  the stock partition scan finds no FAT partition,
  [`payload/exfat_core.c`](payload/exfat_core.c) looks for an exFAT volume.
  Then the volume struct gets figures the stock code accepts.
- **Files.** 25 redirects of the file-system dispatcher's FAT backend pool
  words. The dispatcher is boot-critical (the USB firmware update reads
  through it), so every redirect goes through the service-mode gate
  (`players/cdj850.EXFAT_POOLS`). In normal use each routine checks whether
  the path, handle or directory belongs to the exFAT volume. If not, it calls
  the stock function it replaced. Handles and directories use the stock slot
  tables, so the stock removal and cleanup paths treat them like their own.
- **The exFAT code** ([`exfat_core.c`](payload/exfat_core.c), about 5 KB) is
  freestanding C written from the specification. It reads the FAT or
  NoFatChain runs, checks every entry set's checksum, and never allocates or
  changes metadata. The whole mod adds about 13 KB to the shared SDRAM
  payload.

## Build and run

Switch on **exFAT USB sticks** in the launcher setup, or build an update
(labelled 0.13 like every mod build). The toolchain is `tools/sh-elf` or
`$CDJ850_SH_ELF`.

```sh
python3 mods/patch_update.py --model cdj850 C850MAIN.UPD build/C850MAIN.UPD exfat
python3 mods/patch_update.py --model cdj850 C850MAIN.UPD build/C850MAIN.UPD \
  exfat flac hot_cues quant_loops browse waveform
python3 mods/validate.py --model cdj850 --stock C850MAIN.UPD build/C850MAIN.UPD
```

Test sticks for the emulator:

```sh
python3 scripts/media/make_usb_image.py <folder> extract/usbmedia-exfat.img 256 --fs exfat
python3 scripts/media/make_usb_image.py <folder> x.img 256 --fs exfat --exfat-layout gpt --exfat-cluster-kb 128
```

## Tests

- `tests/test_cdj850_exfat_core.py`: the exFAT code on the host (ASan/UBSan)
  against images in three layouts and four cluster sizes. Every file is read
  in several chunk shapes, writes are checked with an independent reader,
  refusals leave the image untouched, and broken entry sets are skipped.
- `tests/test_cdj850_exfat.py`: anchors, boot-critical placement, the
  validator, and live boots. These show stock `NO USB`, folder browse and
  playback on MBR and GPT exFAT, a FAT stick that runs no exFAT code, exFAT
  next to every other production mod, and a stick without `/PIONEER`.
- `tests/test_make_exfat_image.py`: the image writer.

**Flashing a modified firmware update is at your own risk.** This mod has run
in the emulator only, not on a real deck.
