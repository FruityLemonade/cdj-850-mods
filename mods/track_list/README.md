# track_list (CDJ-850 MAIN 1.13): BPM, key and key matches in the track lists

> Only run in the emulator so far.

Needs `browse`, and `info_order` for the keys. On USB tracks from a rekordbox export:

- A list sorted by BPM shows the BPM before each title (`128 Title`), one sorted by key shows the key (`8A Title`).
- Tap **MENU** in **BROWSE** to change the order, as before. Keys sort around the Camelot wheel instead of by rekordbox's key IDs.
- With two decks on the USB link, a `=` before the title marks the tracks whose key mixes with the track on the **master** deck: the same key, one step around the Camelot wheel, or the same number's other letter. For 8A that is 8A, 7A, 9A and 8B. The master compares with its own track. Without the link, or while no deck is the sync master, there are no marks: press **BEAT SELECT + MASTER TEMPO** on a playing deck, or switch sync on with **BEAT SELECT + TEMPO** on the other one, to get one.
- Played tracks get the display's filled star instead of `*`, after 60 seconds of playback as before.

The marks go by the key you hear, worked out as on the INFO screen: with `MASTER TEMPO` off, a tempo change moves a track's key by a semitone for about every 6 %, rounded to whole semitones. That counts for the master's track, and on the deck you browse on for every track in the list: at the master's BPM with sync on (if the tempo range reaches it), at the deck's own tempo otherwise. With `MASTER TEMPO` on, a deck's tempo changes nothing. The key shown in the list is always rekordbox's.

An open list is made again when that key, the tempo or `MASTER TEMPO` changes. The marks stay for 3 seconds after the master stops, so that a press of **CUE** there does not redraw the list.

A deck cannot know another one's key by itself, so the marks need a USBdjLink that passes it on (0.4.1 or later), and this build or a later one on both decks. `usbb_link` has that exchange (`link.c`, `serve_key`).

The code is in `browse` (`browse.c`, `title_label`), because one routine writes the whole title. It reads the BPM and key of every track once per stick, when you open the first track list, and takes 8 bytes of memory per track. This mod switches it on, so a build without it is unchanged.

Based on [list-view and match-filter](https://github.com/irvingjrrr-debug/cdjs-350-mod/tree/main/src/library/list-view) by irvingjrrr-debug (GPL-2.0-or-later).
