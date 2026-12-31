# track_list (CDJ-850 MAIN 1.13): BPM, key and key matches in the track lists

In both patcher builds. Tested on real CDJ-850s with USBdjLink 0.4.1.

Needs `browse`, and `info_order` for the keys. On USB tracks from a rekordbox export:

- Every track list shows the BPM and the key of each track in two columns at the right edge, whatever it is sorted by: `Title |128| 8A`, with no note icon in front of the title. A title that is too long for the rest of the row scrolls once the cursor has rested on it for a second; the columns stay. Titles stay in the normal font (about 9 characters fit before scrolling, or 7 in numbered playlists) and the key's letter uses the display's small capitals.
- Tap **MENU** in **BROWSE** to change the order, as before. Keys sort around the Camelot wheel instead of by rekordbox's key IDs.
- With two decks on the USB link, a `!` before the key (`|128|! 8A`) marks the tracks whose key mixes with the track on the **master** deck: the same key, one step around the Camelot wheel, or the same number's other letter. For 8A that is 8A, 7A, 9A and 8B. The master compares with its own track. Without the link, or while no deck is the sync master, there are no marks: press **BEAT SELECT + MASTER TEMPO** on a playing deck, or switch sync on with **BEAT SELECT + TEMPO** on the other one, to get one.
- Played tracks get the display's filled star instead of `*`, after 60 seconds of playback as before.

Both the key shown in the list and the `!` mark go by the key you hear, worked out as on the INFO screen: with `MASTER TEMPO` off, a tempo change moves a track's key by a semitone for about every 6 %, rounded to whole semitones. That counts for the master's track, and on the deck you browse on for every track in the list: at the master's BPM with sync on (if the tempo range reaches it), at the deck's own tempo otherwise. With `MASTER TEMPO` on, a deck's tempo changes nothing.

An open list is made again when that key, the tempo or `MASTER TEMPO` changes. The marks stay for 3 seconds after the master stops, so that a press of **CUE** there does not redraw the list.

A deck cannot know another one's key by itself, so the marks need a USBdjLink that passes it on (0.4.1 or later), and this build or a later one on both decks. `usbb_link` has that exchange (`link.c`, `serve_key`).

The columns are made in two steps. `browse` (`browse.c`, `title_label`) puts BPM, mark and key in front of the title the database hands out (`|=128|8A|Title`), because one routine writes the whole title. Before each display pass sends the rows, `track_list_rows` in `track_list.c` turns that into the row for the panel, clears the row's item type so the panel draws no note icon, and clears the header's icon-column flag (`0x0C9D0AFD`, TX `0x80` byte 4) in display modes 1 and 4 when no row has an icon so text starts at column 7 (18 in numbered playlists) instead of 14 (25). The panel only takes characters and draws them in its own proportional font, so the title is cut and filled up by the widths of that font, which were read from a video of the [panel_probe](../panel_probe/README.md) on a CDJ-850: a digit or uppercase letter is 6 dots wide with the gap after it, a small capital mostly 4 (codes `0x81` to `0x9A`, used for the key letter), a space 3, `|` and `!` 2, and `0xAD` 1 without drawing anything, which lines the columns up to the dot. 92 dots are used in display mode 1 without icons (85 if another row has an icon) and 81 in numbered playlists (74 with an icon): 54 for the title (52 while the key marks have room, 2 dots; 43 or 41 in numbered playlists), 2 per line, 18 for the BPM and 16 for the key. The panel scrolls rows that are too long as a whole; these always fit, so `track_list_rows` moves the title itself.

`browse` reads the BPM and key of every track once per stick, when you open the first track list, and takes 8 bytes of memory per track. This mod switches it on, so a build without it is unchanged.

Based on [list-view and match-filter](https://github.com/irvingjrrr-debug/cdjs-350-mod/tree/main/src/library/list-view) by irvingjrrr-debug (GPL-2.0-or-later).
