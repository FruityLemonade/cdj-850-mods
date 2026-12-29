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

# Two mod builds, both with the USB link. Every Standard mod has been tested
# on a real CDJ-850; jog_fx, exfat, cached_decode_buf, pcm_zero_copy and
# fast_prefill have run in the emulator only. Standard holds the ones with no known issues;
# Experimental adds the ones that still have kinks to iron out or no hardware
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
# Experimental only, always on, no UTILITY item. Still being refined. exfat,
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

ALWAYS_ON_LABELS = [
    "Version display (VERSION No. in UTILITY)",
    "BPM up to 999",
    "USB FLAC playback (16/24-bit, 44.1/48 kHz)",
    "USB WIDE tempo (±100%)",
    "Loop resize (CUE/LOOP CALL ◀ / ▶ in a loop)",
    "Auto standby (20 / 40 / 60 / 120 min, set in UTILITY)",
]
SWITCHABLE_LABELS = [
    "Quantized loops (UTILITY: QUANTIZE, QUANTIZE SIZE + BEAT SELECT + LOOP IN)",
    "BPM decimals in INFO (UTILITY: BPM DECIMALS)",
    "INFO screen order (UTILITY: INFO ORDER)",
    "Browse played markers & BPM/key sort (UTILITY: BROWSE MODS)",
]
LINK_LABELS = [
    "USBdjLink: rear USB-B exports, Tempo Sync (BEAT SELECT + TEMPO) and Beat Sync (BEAT SELECT + INFO)",
]
KNOWN_ISSUES_LABELS = [
    "Hot cues on BEAT 1/2/4 (UTILITY: HOT CUES + BEAT SELECT + RELOOP)",
    "Zoomed scrolling waveform (UTILITY: WAVEFORM, WAVE PLAYHEAD)",
    "Slip mode: loop roll, reverse, scratch & pause (UTILITY: SLIP MODE + BEAT SELECT + LOOP OUT)",
]
UNTESTED_LABELS = [
    "96/88.2 kHz WAV/AIFF playback",
    "Faster USB WAV decode (byte-swaps only the decoded PCM)",
    "USB WAV decode in one pass",
    "Beat Jump (prototype): BEAT SELECT + TRACK SEARCH |◀◀ / ▶▶| by the beat-loop size",
    "Jog effects from the CDJ-400 (prototype, emulator tested only): BEAT SELECT + VINYL, then JET/BUBBLE, WAH, TRANS/ROLL and HOLD on BEAT 1/2/4/8",
    "exFAT USB sticks (emulator tested only; firmware updates still need FAT32)",
    "USB decoders write through the cached decode buffer (emulator tested only)",
    "44.1 kHz USB decode straight into the PCM ring, one copy less (emulator tested only)",
    "Faster resume after USB MEMORY CALL: 2.4 s prefill instead of 5.3 s (emulator tested only)",
    "Loading a track clears the previous track's loop (stock fix)",
]

# Experimental only, switchable in UTILITY (not yet hardware tested).
EXPERIMENTAL_SWITCHABLE = (
    "control_sync",
)
EXPERIMENTAL_SWITCHABLE_LABELS = [
    "CONTROL-port deck-to-deck sync (UTILITY: CONTROL SYNC, 3.5 mm TS cable; emulator/bench pending)",
]

BUILDS = {
    "stable": {
        "title": "Standard build",
        "badge": "Hardware tested",
        "description": (
            "Every mod with no known issues, all tested on a CDJ-850, plus USBdjLink, "
            "which mounts a computer's rekordbox export as the deck's USB source over the rear USB-B port. "
            "Optional mods are switched on the deck."
        ),
        "alwaysOn": ALWAYS_ON_LABELS + LINK_LABELS,
        "toggleable": SWITCHABLE_LABELS,
        "mods": ALWAYS_ON + SWITCHABLE + LINK,
    },
    "experimental": {
        "title": "Experimental build",
        "badge": "Some kinks left",
        "description": (
            "Standard plus Hot cues, the zoomed scrolling waveform, Slip mode (loop roll, reverse, scratch, pause), "
            "96/88.2 kHz WAV/AIFF playback, faster USB WAV decoding, Beat Jump, the CDJ-400's jog effects, "
            "exFAT USB sticks, faster USB decode buffering, a shorter MEMORY CALL prefill, a loop-on-load fix, "
            "and CONTROL-port deck-to-deck sync. "
            "The jog effects, exFAT, the decode-buffer changes, the shorter prefill and CONTROL-port sync have not run on a real deck yet; "
            "the rest are tested on a CDJ-850 but still have kinks to iron out."
        ),
        "alwaysOn": ALWAYS_ON_LABELS + UNTESTED_LABELS + LINK_LABELS,
        "toggleable": SWITCHABLE_LABELS + KNOWN_ISSUES_LABELS + EXPERIMENTAL_SWITCHABLE_LABELS,
        "mods": ALWAYS_ON + SWITCHABLE + KNOWN_ISSUES + UNTESTED + LINK + EXPERIMENTAL_SWITCHABLE,
    },
    "stock": {
        "title": "Restore stock",
        "badge": "Original",
        "description": (
            "The unmodified Pioneer v1.13 firmware with a new version number, "
            "to roll back over a modded build."
        ),
        "alwaysOn": [],
        "toggleable": [],
        "mods": (),
    },
}

rows = conf_rows()
MODS = {name: rows[name] for name in ALWAYS_ON + SWITCHABLE + LINK + KNOWN_ISSUES + UNTESTED + EXPERIMENTAL_SWITCHABLE}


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

    selections = BUILDS[build_id]["mods"]
    relabelled = repack.set_version(stock, version)
    if not selections:
        progress("Verifying the stock update…")
        if repack.check_upd(relabelled):
            raise ValueError("The stock update did not pass validation.")
        return relabelled

    progress("Applying modifications…")
    image = repack.unpack_main(stock)
    names = list(dict.fromkeys(patch for key in selections for patch in MODS[key]))
    names = patch_main.with_loader(names, MODEL)
    report, spans = {}, {}
    patched = patch_main.patch(image, names, MODEL, report, spans)
    if any(report.get(name, (None,))[0] not in ("applied", "present") for name in names):
        raise ValueError("A modification could not be applied.")
    if patched == image:
        raise ValueError("The selected build produced no changes.")

    progress("Compressing the modified firmware…")
    output = repack.build_upd(stock, patched, version=version)
    progress("Verifying the repacked update…")
    profile = patch_main.PATCH_SETS[MODEL].profile
    checks = validate.verify(
        stock, output, MODEL, {"main"}, {"main": spans}, {"main": profile}
    )
    if checks.exit_code:
        print(checks.text())
        raise ValueError("The repacked firmware did not pass validation.")
    return output
