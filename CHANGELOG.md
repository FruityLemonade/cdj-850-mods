# Changelog

What changed in each build of the [patcher](https://fruitylemonade.github.io/cdj-850-mods/), newest first. The number is the one VERSION No. shows on the deck.

## 1.85 Development build, 2026-12-31

- Everything in normal build 1.84.
- The new OFF display has not been tried in the emulator or on a deck yet.

## 1.84 Normal build, 2026-12-31

- In USB link mode the INFO screen shows **OFF** below the BPM while sync is off. That place used to stay blank. A deck that is the sync master still shows MASTR there.
- The new OFF display has not been tried in the emulator or on a deck yet.

## 1.83 Development build, 2026-12-31

- Everything in normal build 1.82.
- Tested on a CDJ-850 over the USB link.

## 1.82 Normal build, 2026-12-31

- **Turning sync on picks the tempo range.** The deck you sync switches to the smallest range that reaches the master's tempo: ±6%, ±10%, ±16% or WIDE. If the master's tempo leaves that range later, the deck switches to a larger one instead of dropping out of sync. After sync, the range stays where it is.
- The key marks and keys in the track list count every tempo sync can reach, not only the range that is set.
- Tested on a CDJ-850 over the USB link, in development build 1.83.

## 1.81 Development build, 2026-12-31

- Everything in normal build 1.80.
- This has only been tried in the emulator so far.

## 1.80 Normal build, 2026-12-31

- The BPM on the INFO screen shows both decimals again. The row was one dot too wide with a track loaded, so the display left out the last digit.
- After a track fails to load, the second row of the INFO screen stays at the left edge instead of sliding to the middle.
- Tracks that would not load over the USB link with `E-8306` need a newer USBdjLink, not this build.
- This has only been tried in the emulator so far.

## 1.79 Development build, 2026-12-31

- Everything in normal build 1.78.
- This has only been tried in the emulator so far.

## 1.78 Normal build, 2026-12-31

- The phase meter's top row was one dot too far right. Its beats and center mark now stand exactly above those of the row below and the red marker.
- If reading from the computer fails once, the deck asks up to twice more before it gives up on a track with `E-8305`.
- **HISTORY** no longer shows the same tracks twice on the USB link. A deck uses the shared `HISTORY` that is already on the drive instead of starting its own. Needs USBdjLink 0.4.1.
- This has only been tried in the emulator so far.

## 1.77 Development build, 2026-12-31

- Everything in normal build 1.76: master jog nudge drops playing Beat Sync followers to Tempo Sync (needs USBdjLink 0.4.1 on both decks), no more sync status flash banners, rearranged flush-left INFO screen with scrolling title + BPM on row 1 and rating, key (`!` match on link), next-cue `bars:beats`, mini nudge meter (`<`/`x`/`>`), and `SYNC`/`MASTR` under the BPM on row 2, rotary knob press in waveform view toggles the Type 2 Phase Meter (preserving zoom), and scrolling down on Phase Meter opens additional track details.
- This has only been tried in the emulator so far.

## 1.76 Normal build, 2026-12-31

- Nudging the jog on the sync master now switches playing Beat Sync followers to Tempo Sync instead of pulling their phase along with the master. Needs USBdjLink 0.4.1 and this build (or development 1.77) on both decks.
- Silenced on-screen sync status flash messages now that sync status is shown permanently on INFO page 1.
- INFO screen page 1 removes the left note icon and gap so both rows start flush left, puts the scrolling title and BPM on row 1, and shows rating (`5★`), Camelot key in small capitals (with `!` when it mixes with the master on link), next-cue `bars:beats` countdown, and the link mini nudge meter (`<`/`x`/`>`) on the left of row 2, with `SYNC` or `MASTR` in its own box directly under the BPM.
- Pressing the rotary knob in waveform view now opens the Type 2 Phase Meter, and pressing it again returns to the waveform at the previous zoom level. Turning the knob on the waveform only changes zoom; scrolling down from the Phase Meter opens the additional INFO details.
- Phase Meter now uses a Type 2 layout: sync status on row 1, master beats (`T` downbeat, `|` beat) on row 2, mirrored local beats on row 3 with no horizontal line, and a center marker aligned across all three strips.
- This has only been tried in the emulator so far.

## 1.75 Development build, 2026-12-30

- Shorter pause at the start and end of scrolling track titles (1 s instead of 1.5 s).
- This has only been tried in the emulator so far.

## 1.74 Development build, 2026-12-30

- Long track titles in track lists scroll faster under the cursor (160 ms per character instead of 250 ms).
- This has only been tried in the emulator so far.

## 1.73 Development build, 2026-12-30

- Also cleared the empty icon column in numbered playlists so titles start right after the track number, giving 7 extra dots of width there too.
- This has only been tried in the emulator so far.

## 1.72 Development build, 2026-12-30

- Track titles in track lists are back in the normal-sized font; only the key letter stays in small capitals.
- Cleared the empty icon column on the left of track lists so titles start right next to the scrollbar, giving 7 extra dots of width.
- This has only been tried in the emulator so far.

## 1.71 Development build, 2026-12-30

- Track lists now fit the display's real width (85 dots, or 74 in numbered playlists) so rows no longer end in `...` and scroll as a whole.
- Removed the note icon in front of track titles in track lists.
- Track lists now show the key you would hear (shifted by tempo when MASTER TEMPO is off, or by sync on the USB link), and the `!` mark follows that key.
- Playing a track for a minute now also puts its star on the open row in numbered playlists.
- This has only been tried in the emulator so far.

## 1.70 Normal build, 2026-12-30

- Playing a track for a minute now also puts `*` on the open row in numbered playlists. Also updates the shared browse code used by development build 1.71.

## 1.69 Development build, 2026-12-30

- Track lists show titles and the letter of the key in the display's small capitals, so about 14 characters of a title fit instead of 9. Digits, punctuation and accented letters stay large, because the display has no small ones.
- The mark for a key that mixes with the master deck's is now a `!` in front of the key instead of a second line.
- This has only been tried in the emulator so far.

## 1.68 Development build, 2026-12-30

- The mark for a key that mixes with the master deck's is now a second line in front of the key instead of `=`. It takes less room, so more of the title fits.

## 1.67 Development build, 2026-12-30

- Track lists on a USB stick show the BPM and the key of every track in two columns at the right edge, whatever the list is sorted by. A long title scrolls when the cursor rests on it, and the columns stay where they are.
- The marks in the track list are only about the key now, and only show with two decks on the USB link: a `=` in front of the key means it mixes with the track on the master deck, going by the Camelot wheel. For 8A that's 8A, 7A, 9A and 8B. While no deck is master, there are no marks.
- The marks go by the key you hear: with MASTER TEMPO off on either deck, the shift from the tempo counts. The key shown in the list is still rekordbox's.
- The BPM mark and the comparison with the deck's own track are gone.
- The marks need USBdjLink 0.4.1 and this build on both decks. This has only been tried in the emulator so far.

## 1.66 Normal build, 2026-12-30

- Tells the other decks the key of its track over the USB link, for the marks in development build 1.67. Nothing else changes.

## 1.65 Development build, 2026-12-30

- Track lists on a USB stick show the BPM or key they're sorted by in front of each title, such as `128 Title` or `8A Title`.
- A mark in front of a title tells you what fits the loaded track: `=` the key, `:` the BPM (within 6 % of what's playing), `+` both.
- Tracks you've already played get a star instead of `*`.
- Sorting by key now goes around the Camelot wheel.
- This has only been tried in the emulator so far. It's based on [irvingjrrr-debug's CDJ-350 mods](https://github.com/irvingjrrr-debug/cdjs-350-mod).

## 1.64 Normal build, 2026-12-30

- Nothing you'd notice. It contains the code for the track list marks of development build 1.65, switched off.

## 1.63 Development build, 2026-12-30

- Everything that's new in normal build 1.62.
- Several Beat Jumps in a row stay on the beat. Each one could be up to 1 ms off, and that added up.
- Moving a loop with Beat Jump no longer pulls it off the beat. It was off by about 6 ms per move.

## 1.62 Normal build, 2026-12-30

- After you change the order of a track list, the deck plays the track you pick. It could play the one that was in that row before.
- Loops you set by hand with LOOP IN and LOOP OUT stay on the beat from the first pass. They could be off by up to 54 ms.
- Loops you halve or double with CALL stay on the beat. Halving could put the track off by up to 42 ms.
- The sorting bug was found by [irvingjrrr-debug](https://github.com/irvingjrrr-debug/cdjs-350-mod) on the CDJ-350, as were most of the loop fixes.

## 1.61 Normal build, 2026-12-29

- New here, from the development build: the waveform, exFAT sticks, and 96 and 88.2 kHz WAV, AIFF and FLAC files. With the highest combinations, such as 96 kHz at 24 bit, the buffer can run short.
- Compared with the earlier development builds, the waveform is taller and drawn from rekordbox's analysis: peaks stand out in loud tracks, and quiet parts no longer look like silence.
- The waveform has one more zoom level, 2.7 seconds. Turn the rotary selector clockwise on INFO page 1.
- New UTILITY item BEAT GRID: beats on the red strip (OFF), or as tall bars in the waveform (DECK A or DECK B, whichever your display draws without gaps).
- exFAT sticks no longer freeze the deck, as they did in development build 1.51.
- Most exFAT sticks above 32 GB, which showed NO USB, now load. This has only been tried in the emulator.
- Memory cues start sooner, after loading 2.4 seconds of audio instead of 5.3.
- WAV and FLAC files take less processor time, and USB playback copies less memory.
- With Beat Sync and Quantize on, pressing PLAY up to a quarter beat late starts on the beat at once, not a beat later.
- Beat Sync follows the other deck more closely. Install the same build on both decks to get the most out of it.
- New sync buttons, like SYNC on Pioneer's own players: BEAT SELECT + TEMPO turns Beat Sync on and off. BEAT SELECT + INFO no longer does anything.
- Nudging the jog while Beat Sync is on keeps only the tempo matched. After you turn sync off, the tempo holds until the fader meets it.
- Sync stays on for the next track, until you turn it off or switch the deck off.
- BEAT SELECT + MASTER TEMPO makes a playing deck the master. This needs [USBdjLink 0.2.0](https://github.com/FruityLemonade/USBdjLink/releases/tag/v0.2.0) or later. With an older bridge the deck shows MASTER REFUSED.
- In USB link mode, the sync master lights PC as well as USB. The other deck lights only USB.
- The phase meter only shows in USB link mode, no longer when you play from a stick.
- Tested on real CDJ-850s together with USBdjLink 0.2.0, except exFAT sticks above 32 GB.

## 1.60 Development build, 2026-12-29

- Everything that's new in normal build 1.61.
- Jog effects: it now takes about two turns of the jog from the lowest to the highest setting instead of half a turn, for finer control.
- With quantize on, a hot cue pressed slightly late stays on the beat.
- With quantize on, letting go of a slip move slightly late lands at once instead of on the next quantize point.
- Tested on real CDJ-850s together with USBdjLink 0.2.0, except exFAT sticks above 32 GB.

## 1.51 Development build, 2026-12-29

- First development build with its own version number, shown under VERSION No. on the deck.
- The mods are the same as in the last Experimental build (0.13).

## 1.50 Normal build, 2026-12-29

- First normal build with its own version number, shown under VERSION No. on the deck.
- The mods are the same as in the last Standard build (0.13).
