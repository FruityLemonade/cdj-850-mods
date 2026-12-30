# CDJ-850 exFAT mod

Lets a CDJ-850 (MAIN 1.13) use USB sticks formatted **exFAT**. Stock firmware
only knows FAT12, FAT16 and FAT32: it rejects an exFAT stick and shows
`NO USB`.

With the mod an exFAT stick mounts, browses (rekordbox database or folders)
and plays every format the deck plays, FLAC included with the `flac` mod. The
deck can also write to it as it does to a FAT stick: hot cues, UTILITY
settings (`MODSET.DAT`), `USBMNG.DAT` and the `PIONEER` folders. FAT sticks
keep running the stock FAT code.

## What works on exFAT, and what does not (yet)

| | exFAT | notes |
|---|---|---|
| Mount (MBR partition type 07, GPT, or no partition table) | yes | 512-byte sectors, any cluster size |
| rekordbox database browse, track load, playback, search | yes | `export.pdb` is opened `r+` and its pages are rewritten in place, as on FAT |
| Folder browse | yes | long names, Unicode; lookups are exact first, then case-insensitive (ASCII and Latin-1) |
| Writes inside an existing file | yes | |
| New files and folders, growing and truncating files | yes | names the deck creates (ASCII); see below |
| Hot cues saved to the stick, UTILITY settings in `MODSET.DAT`, `USBMNG.DAT`, `/PIONEER` on a new stick | yes | |
| Attributes (read-only, hidden, system, archive) | yes | the deck hides `PIONEER` after creating it |
| Renaming, deleting files | yes | disc cue memory (`/PIONEER/CDJ`, `/PIONEER/MPJ`) saves through a rename to `.BAK`; a file that is open is refused like on FAT; folders are not deleted, and are renamed only in place |
| Firmware updates from an exFAT stick | **no** | service mode runs stock code by design: use a FAT32 stick for `C850MAIN.UPD` |

How writes are kept safe:

- New space comes from the allocation bitmap. A file that was one contiguous
  run (NoFatChain) and cannot grow in place gets a FAT chain.
- Data goes to the stick before the directory entry that points at it, and a
  shrinking file's entry is written before its clusters are freed. Pulling the
  stick mid-write can lose clusters (a checker reclaims them) but cannot make
  two files share one.
- A removed file's directory entries are marked unused before its clusters
  are freed. A rename writes the entries under the new name before the old
  ones are marked unused, so a pulled stick shows the file under both names
  (a checker reports the shared clusters) and never under neither.
- While a change is in flight the boot sector's `VolumeDirty` flag is set, so
  Windows and macOS offer to check the stick if it was pulled. A stick that
  was already dirty is left marked. `PercentInUse` is set to "not known"
  (`0xFF`), which the spec allows; computers recount it.
- The deck has no clock, so new files and folders are dated 2026-01-01.
- Volumes with two FATs (TexFAT, rare on sticks) and volumes without an
  allocation bitmap only take writes inside existing files.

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
- **The exFAT code** ([`exfat_core.c`](payload/exfat_core.c)) is freestanding
  C written from the specification. It reads the FAT or NoFatChain runs,
  checks every entry set's checksum, and allocates through the bitmap.

## Build and run

Switch on **exFAT USB sticks** in the launcher setup, choose the browser
patcher's **development** build (which includes it), or build an update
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
  in several chunk shapes, and broken entry sets are skipped. Writes cover what
  the deck creates on a new stick, NoFatChain-to-chain conversion, truncation,
  directories growing past a cluster, a full volume, and random operation
  sequences against a model. After each one an independent reader checks every
  checksum, name hash and the bitmap, and on macOS `fsck_exfat` checks the
  volume.
- `tests/test_cdj850_exfat.py`: anchors, boot-critical placement, the
  validator, and live boots. These show stock `NO USB`, folder browse and
  playback on MBR and GPT exFAT, a FAT stick that runs no exFAT code, exFAT
  next to every other production mod, and a stick without `/PIONEER` that the
  deck sets up itself (checked with `fsck_exfat` afterwards).
- `tests/test_make_exfat_image.py`: the image writer.

- `tests/test_cdj850_exfat_cache.py`: the compiled payload of both players
  behind a model of the SH7263's write-back operand cache: mount, folder
  listing, read and write.

**Flashing a modified firmware update is at your own risk.** On real decks the
first version (development build 1.51) froze a CDJ-850 when an exFAT stick was
inserted. Its lock byte was accessed around the cache but shared a cache line
with the directory entry buffer, so after the first folder listing the byte came
back "taken" and the next call waited for ever. The lock is now accessed only
through the cache. The same version refused sticks with clusters over 64 KB
(`NO USB`; usual above 32 GB), because the stock mount checks the cluster size
the mod reports. The freeze fix has been
tested on a real CDJ-850. Clusters over 64 KB have run in the emulator only, and
the CDJ-350 copy of both fixes has not run on a real deck.
