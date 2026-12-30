# track_list (CDJ-850 MAIN 1.13): BPM, key and match marks in the track lists

> Only run in the emulator so far.

Needs `browse`, and `info_order` for the keys. On USB tracks from a rekordbox export:

- A list sorted by BPM shows the BPM before each title (`128 Title`), one sorted by key shows the key (`8A Title`). In the list's own order only the marks show.
- Tap **MENU** in **BROWSE** to change the order, as before. Keys sort around the Camelot wheel instead of by rekordbox's key IDs.
- A mark before the title compares the track with the loaded one: `=` the key fits, `:` the BPM fits, `+` both. A BPM fits within 6 % of the BPM that is playing, tempo fader included. A key fits when it is the same, one step around the wheel, or the same number's other letter.
- Played tracks get the display's filled star instead of `*`, after 60 seconds of playback as before.

Keys are compared as rekordbox has them, without the shift a tempo change causes when `MASTER TEMPO` is off.

The marks are made when the list is built or scrolled, so they follow another track or tempo from then on.

The code is in `browse` (`browse.c`, `title_label`), because one routine writes the whole title. It reads the BPM and key of every track once per stick, when you open the first track list, and takes 8 bytes of memory per track. This mod switches it on, so a build without it is unchanged.

Based on [list-view and match-filter](https://github.com/irvingjrrr-debug/cdjs-350-mod/tree/main/src/library/list-view) by irvingjrrr-debug (GPL-2.0-or-later).
