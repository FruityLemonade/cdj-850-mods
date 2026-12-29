# SPDX-License-Identifier: GPL-2.0-or-later
"""Browser adapter for the emulator project's CDJ-850 tools."""
import hashlib
import json
from pathlib import Path

import c850_repack as repack
import modelfw
import patch_main
import payloadbuild
import validate
from patch_update import conf_rows

MODEL = "cdj850"

# Two builds, both with the USB link. Every mod in the normal build has been tested
# on a real CDJ-850. Normal holds the ones with no known issues
# (except the phase meter's flicker, issue 56, in the USB link);
# development adds the ones that still have kinks to iron out or no hardware
# test yet.
ALWAYS_ON = (
    "version_display",
    "bpm999",
    "flac",
    "tempo_wide",
    "loop_resize",
    "auto_standby",
)
SWITCHABLE = (
    "quant_loops",
    "bpm_decimals",
    "info_order",
    "browse",
)
# USBdjLink (mods/usbb_link). Its settings are in UTILITY.
LINK = (
    "usbb_link",
)
KNOWN_ISSUES = (
    "hot_cues",
    "waveform",
    "loop_roll",
)
# Development only, always on, no UTILITY item. Still being refined. exfat fits beside the
# rest only since the hot-cue cache moved up to just below the CD sector ring.
UNTESTED = (
    "hires",
    "wav_swap_half",
    "wav_one_pass",
    "beat_jump",
    "jog_fx",
    "exfat",
    "cached_decode_buf",
    "pcm_zero_copy",
    "fast_prefill",
    "loop_load_reset",
)

# What the site shows about each mod, biggest upgrade over stock first. How to
# write an entry: docs/site-guide.md. "switch" names the UTILITY items of a mod
# that can be turned off on the deck; "emulatorOnly" marks one that has not run
# on a real deck yet, "note" says what is still open, "danger" what nobody
# should use for now. A feature is in every build that has its mods. UNLISTED mods are in the builds but no upgrade to advertise:
# version_display only shows the custom version label.
UNLISTED = ("version_display",)
FEATURES = (
    {
        "group": "The big upgrades",
        "name": "Link support",
        "mods": ("usbb_link",),
        "what": "Play your computer's rekordbox library over one USB cable, and link two decks with Tempo Sync, Beat Sync and a phase meter.",
        "use": "Run the free USBdjLink app on the computer, then press USB + PC.",
    },
    {
        "group": "The big upgrades",
        "name": "Hot cues",
        "mods": ("hot_cues",),
        "what": "Three hot cues on BEAT 1, 2 and 4. Reads the ones set in rekordbox and saves new ones to the stick.",
        "use": "BEAT SELECT + RELOOP arms the pads. Hold BEAT 8 and press a pad to delete.",
        "switch": "HOT CUES",
        "note": "Still being tested",
    },
    {
        "group": "The big upgrades",
        "name": "Slip mode",
        "mods": ("loop_roll",),
        "what": "The track keeps running underneath a loop roll, reverse, scratch or pause, then picks up where it would have been.",
        "use": "BEAT SELECT + LOOP OUT arms it. Hold REV for 0.75 s for a slip reverse at any time.",
        "switch": "SLIP MODE",
    },
    {
        "group": "The big upgrades",
        "name": "Quantize",
        "mods": ("quant_loops",),
        "what": "Loop points snap to the rekordbox grid, and loops never drift. The development build also keeps hot cues on the beat.",
        "use": "BEAT SELECT + LOOP IN arms or disarms it.",
        "switch": "QUANTIZE, QUANTIZE SIZE",
    },
    {
        "group": "The big upgrades",
        "name": "FLAC playback",
        "mods": ("flac",),
        "what": "Plays stereo FLAC, 16 or 24 bit, at 44.1 or 48 kHz.",
        "use": "Load it like any other track.",
    },
    {
        "group": "The big upgrades",
        "name": "Waveform",
        "mods": ("waveform",),
        "what": "A live waveform from rekordbox's analysis, at four zoom levels from 2.7 s to 16 s, with cues, loops and beats.",
        "use": "On INFO page 1, turn the rotary selector to zoom. BEAT GRID sets how beats look.",
        "switch": "WAVEFORM, WAVE PLAYHEAD, BEAT GRID",
        "note": "Tracks without rekordbox analysis can briefly run out of buffer",
    },
    {
        "group": "The big upgrades",
        "name": "Beat Jump",
        "mods": ("beat_jump",),
        "what": "Jumps by the beat-loop size. In a loop, it moves the loop. Prototype.",
        "use": "Hold BEAT SELECT and press TRACK SEARCH.",
        "note": "Runs out of buffer on bigger jumps",
    },
    {
        "group": "The big upgrades",
        "name": "CDJ-400 jog effects",
        "mods": ("jog_fx",),
        "what": "JET, BUBBLE, WAH, TRANS and ROLL on the jog wheel, with HOLD. Prototype.",
        "use": "BEAT SELECT + VINYL arms it, then pick an effect on the BEAT keys.",
    },
    {
        "group": "Better every day",
        "name": "Loop resize and divide",
        "mods": ("loop_resize",),
        "what": "Halves or doubles a playing loop, on the beat grid when the track has one.",
        "use": "In a loop, press CUE/LOOP CALL ◀ or ▶.",
    },
    {
        "group": "Better every day",
        "name": "exFAT sticks",
        "mods": ("exfat",),
        "what": "Browses, plays from and saves to exFAT sticks. Firmware updates still need FAT32.",
        "use": "Insert the stick.",
        "note": "Most sticks above 32 GB have only been tried in the emulator",
    },
    {
        "group": "Better every day",
        "name": "96 and 88.2 kHz files",
        "mods": ("hires",),
        "what": "Plays WAV, AIFF and FLAC that stock refuses to load. 24-bit files load more slowly and keep less buffer.",
        "use": "Load it like any other track.",
        "note": "24-bit files can still drop out. 88.2 kHz FLAC has only run in the emulator",
    },
    {
        "group": "Better every day",
        "name": "WIDE tempo on USB",
        "mods": ("tempo_wide",),
        "what": "±100% tempo range for USB tracks, as on CD.",
        "use": "Press TEMPO until WIDE lights.",
    },
    {
        "group": "Better every day",
        "name": "2-decimal BPM display",
        "mods": ("bpm_decimals", "info_order"),
        "what": "Shows the exact BPM, such as 128.23, under the track title, with the key and rating beside it.",
        "use": "Press INFO on a USB track.",
        "switch": "BPM DECIMALS, INFO ORDER",
    },
    {
        "group": "Better every day",
        "name": "Played track marks",
        "mods": ("browse",),
        "what": "Puts a * in front of tracks you've already played.",
        "use": "Look for it in BROWSE.",
        "switch": "BROWSE MODS",
    },
    {
        "group": "Better every day",
        "name": "Sort by key or BPM",
        "mods": ("browse",),
        "what": "Puts the TRACK list in key or BPM order.",
        "use": "In BROWSE, tap MENU to change the order, then open TRACK.",
        "switch": "BROWSE MODS",
    },
    {
        "group": "Better every day",
        "name": "BPM up to 999",
        "mods": ("bpm999",),
        "what": "Raises the BPM limit from 180, for the beat grid and the display.",
        "use": "Works by itself.",
    },
    {
        "group": "Small fixes and extras",
        "name": "Auto standby",
        "mods": ("auto_standby",),
        "what": "Standby after 20 to 120 minutes instead of 4 hours, even with a stick inserted.",
        "use": "Set STANDBY TIME in UTILITY.",
        "switch": "AUTO STANDBY",
    },
    {
        "group": "Small fixes and extras",
        "name": "Faster start from memory cues",
        "mods": ("fast_prefill",),
        "what": "A called memory cue plays after loading 2.4 seconds of audio instead of 5.3. Slow sticks get less reserve.",
        "use": "Works by itself.",
    },
    {
        "group": "Small fixes and extras",
        "name": "No leftover loops",
        "mods": ("loop_load_reset",),
        "what": "Fixes RELOOP starting the previous track's loop on a new track.",
        "use": "Works by itself.",
    },
    {
        "group": "Small fixes and extras",
        "name": "Less processor load for WAV and FLAC",
        "mods": ("wav_swap_half", "wav_one_pass"),
        "what": "Frees up processor time while these files play. Same sound.",
        "use": "Works by itself.",
    },
    {
        "group": "Small fixes and extras",
        "name": "Less memory copying during USB playback",
        "mods": ("cached_decode_buf", "pcm_zero_copy"),
        "what": "Frees up more processor time, for every file type. Same sound.",
        "use": "Works by itself.",
    },
)

# "version" is what the deck shows and what its updater compares: the first digit
# and the two after the dot. A file with the number the deck already runs is
# skipped, so a changed build needs a new, never used number:
# tools/release.py bump sets it, and the tests of a pull request check it.
BUILDS = {
    "normal": {
        "title": "Normal build",
        "version": "1.55",
        "badge": "Tested on a deck",
        "description": "For playing out. Every mod here has been tested on a real CDJ-850. One small issue is open: the phase meter can flicker.",
        "mods": ALWAYS_ON + SWITCHABLE + LINK,
    },
    "development": {
        "title": "Development build",
        "version": "1.57",
        "badge": "Work in progress",
        "description": (
            "For trying what's next. Everything in the normal build plus newer mods that still have rough edges. "
            "Beat Jump still runs out of buffer on bigger jumps."
        ),
        "mods": ALWAYS_ON + SWITCHABLE + KNOWN_ISSUES + UNTESTED + LINK,
    },
}


def site_features():
    """FEATURES as the site needs them: the builds each one is in, no mod folder names."""
    return [
        {
            **{key: value for key, value in feature.items() if key != "mods"},
            "builds": [build_id for build_id, spec in BUILDS.items() if set(feature["mods"]) <= set(spec["mods"])],
        }
        for feature in FEATURES
    ]


rows = conf_rows()
MODS = {name: rows[name] for name in ALWAYS_ON + SWITCHABLE + LINK + KNOWN_ISSUES + UNTESTED}


def prebuilt_payload(folders, model):
    """Load the exact payload combination that the site compiled at build time."""
    key = "+".join(sorted(folders))
    base = Path(__file__).with_name("payloads") / key
    try:
        blob = base.with_suffix(".bin").read_bytes()
        symbols = json.loads(base.with_suffix(".json").read_text(encoding="utf-8"))
    except OSError as error:
        raise payloadbuild.PayloadError("Missing prebuilt payload for " + key) from error
    return payloadbuild.Payload(blob, symbols, tuple(folders), "", {})


def patch_update(stock, build_id, progress):
    if build_id not in BUILDS:
        raise ValueError("Choose a valid firmware build option.")
    if hashlib.sha256(stock).hexdigest() != modelfw.main_file(MODEL)[1]:
        raise ValueError("Choose the original CDJ-850 firmware version 1.13.")

    version = BUILDS[build_id]["version"]
    selections = BUILDS[build_id]["mods"]
    progress("Adding the mods…")
    image = repack.unpack_main(stock)
    names = list(dict.fromkeys(patch for key in selections for patch in MODS[key]))
    names = patch_main.with_loader(names, MODEL)
    report, spans = {}, {}
    patched = patch_main.patch(image, names, MODEL, report, spans)
    if any(report.get(name, (None,))[0] not in ("applied", "present") for name in names):
        raise ValueError("A modification could not be applied.")
    if patched == image:
        raise ValueError("The selected build produced no changes.")

    progress("Compressing the firmware…")
    output = repack.build_upd(stock, patched, version=version)
    progress("Checking the finished update…")
    profile = patch_main.PATCH_SETS[MODEL].profile
    checks = validate.verify(
        stock, output, MODEL, {"main"}, {"main": spans}, {"main": profile}
    )
    if checks.exit_code:
        print(checks.text())
        raise ValueError("The repacked firmware did not pass validation.")
    return output
