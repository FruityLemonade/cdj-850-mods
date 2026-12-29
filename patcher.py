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
# on a real CDJ-850; jog_fx, exfat, cached_decode_buf, pcm_zero_copy and
# fast_prefill have run in the emulator only. Normal holds the ones with no known issues;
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
# Development only, always on, no UTILITY item. Still being refined. exfat,
# jog_fx, cached_decode_buf, pcm_zero_copy and fast_prefill have not run on a real deck
# yet (their READMEs); loop_load_reset has (its README). exfat fits beside the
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

# What the site shows about each mod, in page order. "switch" names the
# UTILITY items of a mod that can be turned off on the deck; "emulatorOnly"
# marks one that has not run on a real deck yet. A feature is in every build
# that has its mods.
FEATURES = (
    {
        "group": "Playback",
        "name": "FLAC from USB",
        "mods": ("flac",),
        "what": "Plays stereo FLAC, 16 or 24 bit, at 44.1 or 48 kHz.",
        "use": "Load it like any other track.",
    },
    {
        "group": "Playback",
        "name": "WIDE tempo on USB",
        "mods": ("tempo_wide",),
        "what": "±100% tempo range for USB tracks, as on CD.",
        "use": "Press TEMPO until WIDE lights.",
    },
    {
        "group": "Playback",
        "name": "BPM up to 999",
        "mods": ("bpm999",),
        "what": "Raises the BPM limit from 180, for the beat grid and the display.",
        "use": "Works by itself.",
    },
    {
        "group": "Playback",
        "name": "96 and 88.2 kHz WAV/AIFF",
        "mods": ("hires",),
        "what": "Loads high sample rate files that stock refuses with Not Loaded, and plays them at 44.1 kHz.",
        "use": "Load it like any other track.",
    },
    {
        "group": "Playback",
        "name": "Less processor load for WAV and FLAC",
        "mods": ("wav_swap_half", "wav_one_pass"),
        "what": "The deck skips needless work when it reads WAV and FLAC files, which leaves more processor time for the other features. They sound exactly the same.",
        "use": "Works by itself.",
    },
    {
        "group": "Playback",
        "name": "Less memory copying during USB playback",
        "mods": ("cached_decode_buf", "pcm_zero_copy"),
        "what": "Stock copies the audio around in memory more often than it needs to. Cutting that out leaves the deck more headroom, for every file type. It sounds exactly the same.",
        "use": "Works by itself.",
        "emulatorOnly": True,
    },
    {
        "group": "Loops and cues",
        "name": "Loop resize",
        "mods": ("loop_resize",),
        "what": "Halves or doubles a playing loop, on the beat grid when the track has one.",
        "use": "In a loop, press CUE/LOOP CALL ◀ or ▶.",
    },
    {
        "group": "Loops and cues",
        "name": "Quantized loops",
        "mods": ("quant_loops",),
        "what": "Loop points snap to the rekordbox grid, and loops never drift.",
        "use": "BEAT SELECT + LOOP IN arms or disarms it.",
        "switch": "QUANTIZE, QUANTIZE SIZE",
    },
    {
        "group": "Loops and cues",
        "name": "Hot cues",
        "mods": ("hot_cues",),
        "what": "Three hot cues on BEAT 1, 2 and 4. Reads the ones set in rekordbox and saves new ones to the stick.",
        "use": "BEAT SELECT + RELOOP arms the pads. Hold BEAT 8 and press a pad to delete.",
        "switch": "HOT CUES",
    },
    {
        "group": "Loops and cues",
        "name": "Slip mode",
        "mods": ("loop_roll",),
        "what": "The track keeps running underneath a loop roll, reverse, scratch or pause, then picks up where it would have been.",
        "use": "BEAT SELECT + LOOP OUT arms it. Hold REV for 1.5 s for a slip reverse at any time.",
        "switch": "SLIP MODE",
    },
    {
        "group": "Loops and cues",
        "name": "Beat Jump",
        "mods": ("beat_jump",),
        "what": "Jumps by the beat-loop size. In a loop, it moves the loop. Prototype.",
        "use": "Hold BEAT SELECT and press TRACK SEARCH.",
    },
    {
        "group": "Loops and cues",
        "name": "Faster start from memory cues",
        "mods": ("fast_prefill",),
        "what": "When you call a memory cue, the deck loads 2.4 seconds of audio before it plays instead of 5.3. That leaves less in reserve if your USB stick is slow.",
        "use": "Works by itself.",
        "emulatorOnly": True,
    },
    {
        "group": "Loops and cues",
        "name": "No leftover loops",
        "mods": ("loop_load_reset",),
        "what": "Fixes a stock bug where RELOOP could start the previous track's loop on the track you just loaded.",
        "use": "Works by itself.",
    },
    {
        "group": "Display and browsing",
        "name": "BPM decimals",
        "mods": ("bpm_decimals",),
        "what": "Shows the actual BPM to two decimal places, such as 132.25.",
        "use": "Open INFO on a track with a beat grid.",
        "switch": "BPM DECIMALS",
    },
    {
        "group": "Display and browsing",
        "name": "BPM, key and rating line",
        "mods": ("info_order",),
        "what": "Puts BPM, Camelot key and rating under the track title.",
        "use": "Press INFO on a USB track.",
        "switch": "INFO ORDER",
    },
    {
        "group": "Display and browsing",
        "name": "Played marks and sorting",
        "mods": ("browse",),
        "what": "Marks played tracks with * and sorts the TRACK list by BPM or key.",
        "use": "In BROWSE, tap MENU to change the sort, then open TRACK.",
        "switch": "BROWSE MODS",
    },
    {
        "group": "Display and browsing",
        "name": "Zoomed scrolling waveform",
        "mods": ("waveform",),
        "what": "A live waveform at 4 s or 16 s, with cues, loops and beat markers.",
        "use": "On INFO page 1, turn the rotary selector to zoom.",
        "switch": "WAVEFORM, WAVE PLAYHEAD",
    },
    {
        "group": "Display and browsing",
        "name": "Version display",
        "mods": ("version_display",),
        "what": "Shows which firmware the deck is running.",
        "use": "UTILITY, then VERSION No.",
    },
    {
        "group": "Jog wheel",
        "name": "CDJ-400 jog effects",
        "mods": ("jog_fx",),
        "what": "JET, BUBBLE, WAH, TRANS and ROLL on the jog wheel, with HOLD. Prototype.",
        "use": "BEAT SELECT + VINYL arms it, then pick an effect on the BEAT keys.",
        "emulatorOnly": True,
    },
    {
        "group": "USB and power",
        "name": "USBdjLink",
        "mods": ("usbb_link",),
        "what": "Plays a computer's rekordbox export over the rear USB-B port, with Tempo Sync, Beat Sync and a phase meter between decks.",
        "use": "Run the bridge on the computer, then press USB + PC.",
    },
    {
        "group": "USB and power",
        "name": "exFAT sticks",
        "mods": ("exfat",),
        "what": "Browses, plays from and saves to exFAT sticks. Firmware updates still need FAT32.",
        "use": "Insert the stick.",
        "emulatorOnly": True,
    },
    {
        "group": "USB and power",
        "name": "Auto standby",
        "mods": ("auto_standby",),
        "what": "Standby after 20, 40, 60 or 120 minutes instead of 4 hours, also with a stick inserted.",
        "use": "Set STANDBY TIME in UTILITY.",
        "switch": "AUTO STANDBY",
    },
)

BUILDS = {
    "normal": {
        "title": "Normal build",
        "badge": "Tested on a deck",
        "description": "For playing out. Every mod here has been tested on a real CDJ-850 and has no known issues.",
        "mods": ALWAYS_ON + SWITCHABLE + LINK,
    },
    "development": {
        "title": "Development build",
        "badge": "Work in progress",
        "description": (
            "For trying what's next. Everything in the normal build plus newer mods that still have rough edges. "
            "Some have only run in the emulator."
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


def patch_update(stock, build_id, version, progress):
    if build_id not in BUILDS:
        raise ValueError("Choose a valid firmware build option.")
    if hashlib.sha256(stock).hexdigest() != modelfw.main_file(MODEL)[1]:
        raise ValueError("Choose the original CDJ-850 firmware version 1.13.")

    stock_label = repack.get_version(stock)
    repack.set_version(stock, version)  # rejects a label that is not D.DD
    if not repack.installs_over(stock_label, version):
        raise ValueError(f"Choose a label other than {stock_label}, so the deck can take the stock update back.")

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
