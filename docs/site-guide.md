# Adding your work to the patcher site

For anyone, person or AI, who adds or changes a mod and wants it on the [patcher site](https://fruitylemonade.github.io/cdj-850-mods/) in the same style and tone as the rest. Follow the checklist, then use the sections below it for the wording.

The site is for DJs who own a CDJ-850. Most of them don't program. They want to know what they get, which buttons to press, and whether they can trust it.

**Merging to `main` puts the site live and releases the builds.** Only the owner decides on a merge, on which build a mod belongs in, and on what counts as tested.

## Checklist

1. **Check the facts in the code.** READMEs in this repository can be out of date. Take button combos, times, limits and menu names from the mod's source.
2. **Put the mod in a build.** Add its folder name to a list in [`patcher.py`](../patcher.py). [Which list](#which-build) is below.
3. **Describe it for the site.** Add an entry to `FEATURES` in the same file. The site makes the build cards, the feature table and the warnings from it, so there is no HTML to write. See [the entry](#the-entry). The buttons and UTILITY items go in the cheat sheet, see [Look](#look).
4. **Say how well it's tested**, with the right [status](#status).
5. **Update the text that is written by hand**, if your change makes it wrong. See [the list](#text-written-by-hand).
6. **Give the build a new number.** `python3 tools/release.py bump`, then write the notes in [`CHANGELOG.md`](../CHANGELOG.md). Text-only changes to the site don't need one. See [Releasing a build](../README.md#releasing-a-build).
7. **Check it.**

   ```sh
   python3 -m pytest tests
   python3 tools/release.py check
   python3 build.py --preview
   node tools/site_shots.cjs /tmp/shots
   ```

   Then look at the pictures, the phone ones too. The preview shows the page without compiling the mods, so patching doesn't work in it and nothing is added to the public total. Delete `dist/` afterwards.
8. **Tell the owner** what changed on the site, what you tested and how, and what is still open. Then ask whether to open or merge a pull request.

## Which build

| The mod | List in `patcher.py` | Build |
|---|---|---|
| Tested on a real deck, no known issues, no menu item | `ALWAYS_ON` | Normal and development |
| Tested on a real deck, no known issues, can be turned off in UTILITY | `SWITCHABLE` | Normal and development |
| Can be turned off in UTILITY, but still has issues | `KNOWN_ISSUES` | Development only |
| Anything else that is new | `UNTESTED` | Development only |
| Not for visitors, such as a probe | `NOT_OFFERED` in `sync_vendor.py` | None |

New mods start in the development build. The normal build promises that every mod was tested on a real CDJ-850, so a mod there can't be marked as emulator-only or dangerous. It can carry a `note` about a limit if the owner decides it's ready anyway, as with 96 kHz files. To move a mod to the normal build, ask the owner, move its name to the right list and take its status out. A test in the emulator is not enough.

There are two builds and no more. Visitors can't pick single mods or type their own version label.

## The entry

```python
{
    "group": "Small fixes and extras",
    "name": "No leftover loops",
    "mods": ("loop_load_reset",),
    "what": "Fixes RELOOP starting the previous track's loop on a new track.",
},
```

| Field | What goes in | Length |
|---|---|---|
| `group` | One of the three groups below, spelled the same | |
| `name` | What the DJ gets, in their words. Not the folder name, no full stop | 40 |
| `mods` | The folder names in `mods/`. Several mods that give one benefit share an entry; one mod that gives two benefits gets two | |
| `what` | What it does, in one or two short sentences. Include a limit that people would trip over | 130 |
| `card` | Its line in the build selection. Lead with what makes people want the build. Related entries share one line, word for word, so the list stays short. Small fixes can leave it out | 60 |
| `emulatorOnly`, `note`, `danger` | Optional. The [status](#status) | 80 |

**Order.** The list runs from the biggest upgrade over a stock deck to the smallest, and the site keeps that order. Put a new entry where it belongs, not at the end.

- **The big upgrades:** something new to perform with, or a new way to play music.
- **Better every day:** makes normal use easier, or lifts a limit.
- **Small fixes and extras:** bug fixes, and things nobody would switch firmware for.

Internal helpers that give a visitor nothing, such as `version_display`, go in `UNLISTED` instead.

## Status

Only a test on a real CDJ-850 counts as tested, and only if the owner or a report on GitHub says so. "It passed in the emulator" and "it should work" don't count. If you aren't sure, ask.

| What we know | Field | The site shows |
|---|---|---|
| Works on a real deck, nothing open | none | nothing |
| Never run on a real deck | `"emulatorOnly": True` | "Only run in the emulator so far", and a line in the patch step |
| Works, with something still open | `"note": "Runs out of buffer on bigger jumps"` | the note, in orange |
| Can freeze the deck or lose data | `"danger": "Can freeze the deck. Don't use exFAT sticks until this is fixed"` | the warning in red, and again above the Patch button |

- Say what happens to the DJ, not why it happens inside the deck.
- Don't claim a gain nobody has measured. "Frees up processor time" is fine, "20% faster" needs a measurement on a deck.
- Take the status out when it stops being true, and look for the same claim in the README, `docs/mods.md` and the mod's own README.

## Tone

Write like a DJ explaining it to another DJ: short, friendly and exact. The text sounds confident because it's specific, not because it's loud.

- **Say what they get, not how it's built.** No words like payload, ring, prefill, decode block or hook. If a technical word is needed, say what it does for them.
- **Use the names on the deck.** Keys and menu items in capitals, as printed: `BEAT SELECT + VINYL`, `UTILITY`, `VERSION No.`. "Hold" and "press" are different things, so pick the right one.
- **Use "you" and "your", and contractions.** "You've already played", not "previously played by the user".
- **Use numbers where they help.** "After loading 2.4 seconds of audio instead of 5.3" beats "much faster".
- **Be open about limits**, in the same calm voice. No jokes about risk and no scare words.
- **Skip** marketing words (ultimate, seamless, powerful), exclamation marks (except the deck's own `COMPLETE!`), em dashes, emoji, and "simply" or "just" in front of instructions.
- **Headings** are a few words. If the text under a heading already says it, don't add a subheading.

| Instead of | Write |
|---|---|
| Faster USB decode buffering, shorter MEMORY CALL prefill | Improved playback performance |
| Loop cleared on track load | No leftover loops |
| Browse history & sort | Two entries: Played track marks, and Sort by key or BPM |
| Implements a shadow playhead during loop rolls | The track keeps running underneath a loop roll |

Change notes in `CHANGELOG.md` use the same voice: one line per change that the person using the deck will notice.

```markdown
- Beat Jump no longer runs out of buffer on bigger jumps.
```

The README may go into more technical detail. The site may not.

## Text written by hand

These don't follow `FEATURES`, so check them when you add something big, or when a status changes:

- `BUILDS` in `patcher.py`: the description on each build card. It names the worst open issue of the development build.
- `web/index.html`: the page description for search engines, the sentence at the top that names the best features, "Play from your computer with USBdjLink" (with the test status of LAN), "Good to know", and the text under "Help make it better".
- `README.md`: the warning at the top, the Builds table and the Mods tables.
- `docs/mods.md` and the README of the mod.

## Things that stay as they are

The owner decided these. Don't change them without asking.

- No links to Pioneer or AlphaTheta websites. Say where to find the file in words.
- The original firmware is never uploaded, renamed or offered for download. Going back to stock is copying the original file, with nothing to patch.
- The page has four steps: choose a build, add the firmware, patch, install.
- The counter shows the CDJ-350 and CDJ-850 patches added together, labeled as combined, and collects nothing else.
- Two calls to follow `@dj_sittenlos` on Instagram after a finished patch, one under the download and one below the cheat sheet, plus the link in the footer. They say that a follow helps, and don't promise new builds there: the owner doesn't post them on Instagram.
- The animations come right after the picture at the top, before the four steps. The feature table says what each mod does, not how to use it: that's in the cheat sheet.
- The header has four links. Links to other projects go in the footer.
- Visitors are invited to report problems and ask for features on GitHub.

## Look

Most changes need no new design. If yours does, build it from what is in [`web/style.css`](../web/style.css):

- **Colors** are the variables at the top. Black glass and grey metal come from the deck. Green (`--lit`) is for the one main action, orange (`--cue`) for something still open, red (`--bad`) for danger. Don't use them as decoration.
- **Parts:** `.button` and `.button.go`, `.note` with `.good` or `.bad`, `.lead` under a heading, `.hint` for small print, `ol.plain` for steps, `.split` for text beside a picture, `details` for questions.
- **Font:** Archivo, from the file in `web/`. No fonts, scripts or trackers from other sites; the patching engine is the one exception.
- **Pictures** of the display are WebP, 1280 × 480, from the emulator, and the caption says so. Give each an `alt` text that says what it shows.
- **Animations** of the display (`web/clip-*.webp`, `web/phase.webp`) are WebP, 800 × 300, under about 300 KB each. Each shows one feature, loads only when scrolled to, and has a `-still.webp` for visitors who prefer reduced motion. Only add one if the change is easy to see on the display, and say in the caption if the feature is only in the development build.
- **The cheat sheet** after the download draws every shortcut with the deck's own keys. A new shortcut or UTILITY item needs a row in `cheatSheetGroups` or `cheatSheetUtility` in [`web/app.mjs`](../web/app.mjs), and a key that isn't there yet goes in `KEYS`. The printed sheet has to fit on one page.
- **Phones:** everything has to work at 390 pixels wide, with no sideways scrolling.
- **Icons and boxes:** none added for looks. If a section needs a box to stand out, shorten the text first.
