# Browse

Optional CDJ-850 MAIN 1.13 mod for rekordbox USB exports.

- A track gets a `*` prefix (a star with [track_list](../track_list/README.md)) in BROWSE after 60 seconds of playback. The mod tracks up to 1,024 track IDs per mount and accumulates playback time across pauses, loops and reloads. USB stop, dismount or power-off clears the marks.
- Tap MENU while highlighting a track or a category on the top BROWSE menu to cycle through BPM, Key and Default. The deck briefly shows the selected order and refreshes the open track list. The order also applies to every track list you open next. MENU on a playlist name still opens its stock menu. BPM uses the export's analyzed tempo. Key goes around the Camelot wheel with `track_list`, and by the export's rekordbox key IDs without it. Tracks with the same value keep the list's own order. The next track you pick loads from the list in the new order, and TRACK SEARCH keeps the old order until then.

Both patcher builds add the BPM and key to these lists, and marks for matching keys: [track_list](../track_list/README.md).

Enable **Browse** when configuring mods in the emulator. The firmware patcher takes `browse` as the mod name. See the [firmware notes](../../docs/cdj850-modding.md#browse-history-and-sort) for the hooks.

## CDJ-350 (MAIN 1.14)

The same markers and sorting of every USB track list (TRACK, playlists, an artist's or album's
tracks, a key's tracks), with three differences: the order is set in UTILITY (hold
DISPLAY/UTILITY, turn to `SORT`, push to cycle DEFAULT / BPM / KEY; saved), since the CDJ-350's
MENU key is DISPLAY; a SORT change also reorders the list you have open; and a `*` appears the next time the list is built, not on the
open row. See `docs/cdj350.md`, "Browse".

    .venv/bin/python mods/patch_update.py --model cdj350 C350MAIN.UPD out.UPD browse
