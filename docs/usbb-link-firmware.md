# USB link firmware (USBdjLink)

These mods are the firmware side of [USBdjLink](https://github.com/FruityLemonade/USBdjLink), which lets a CDJ-850 browse and play rekordbox exports on a computer through its rear USB-B port. The computer side, `cdj850-bridge`, is in the USBdjLink repository, along with [how it works](https://github.com/FruityLemonade/USBdjLink/blob/main/docs/how-it-works.md) and the [wire protocol](https://github.com/FruityLemonade/USBdjLink/blob/main/docs/cdj850-block-layer.md).

All three are payload mods for CDJ-850 MAIN 1.13. Only `usbb_link` ships in the [patcher](https://fruitylemonade.github.io/cdj-850-mods/) builds; the other two were proof-of-concept steps and are kept for the emulator checks.

| Mod | Routines to select | What it does |
| --- | --- | --- |
| `usbb_sector` | `usbb_sector` | Serves one 512-byte sector over EP0 in PC mode (milestone 1). |
| `usbb_ramdisk` | `usbb_ramdisk` | Mounts a FAT image linked into the payload as drive `C`. The image is `cdj850/payload/include/usbb_ramdisk.img`, built by `tools/make_ram_image.py`. |
| `usbb_link` | All entries in [`mods/usbb_link/mod.conf`](../mods/usbb_link/mod.conf) | Opens a computer-drive selector on USB+PC and mounts the selected export as `C`. Holding USB STOP asks the bridge to unmount the stick (a Linux bridge that supports it). Decks on the same export share memory cues and loops; a writable source also gets those edits in the track's ANLZ. With the Browse mod, they also share played markers. A press of the rotary selector on INFO Page 1 opens the phase meter, which compares beat grids; the INFO screen shows the sync role. BEAT SELECT + TEMPO starts Beat Sync and picks the smallest tempo range that reaches the master; it supports quantized Play and master handoff, and switches it off again. A jog nudge drops to Tempo Sync. Sync carries over to the next track until it is switched off. BEAT SELECT + MASTER TEMPO makes the deck the sync master. The master lights the PC button next to USB. |

## Build an emulator flash

Run from this checkout, with `CDJ_EMULATOR` pointing at a [cdj-850-emulator](https://github.com/FruityLemonade/cdj-850-emulator) checkout that has the stock flash in `extract/`:

```sh
python3 mods/patch_main.py --model cdj850 --flash "$CDJ_EMULATOR/extract/cdj850/flash_cdj850.bin" \
  /tmp/usbdjlink-link-flash.bin usbb_link usbb_link_irq usbb_link_source usbb_link_keys \
  usbb_link_display usbb_phase_display usbb_phase_tx \
  usbb_tempo_keys usbb_tempo_pitch usbb_tempo_display usbb_master_led usbb_tempo_flash \
  usbb_save_cue usbb_delete_cue usbb_store_memory_cue \
  usbb_remove_memory_cue usbb_remove_legacy_cue usbb_create_history usbb_record_history usbb_prepare_toggle
python3 mods/payloadbuild.py /tmp/usbb_link_payload.bin usbb_link
```

The flash and the payload map (`/tmp/usbb_link_payload.map`) are what the USBdjLink check scripts take; see [Running USBdjLink against the emulator](https://github.com/FruityLemonade/USBdjLink/blob/main/docs/emulator-and-tests.md).

## Build records

[usbb-link-builds](usbb-link-builds) holds the build notes for each experimental USB link update, `cdj850-1.27` to `cdj850-1.49`.
