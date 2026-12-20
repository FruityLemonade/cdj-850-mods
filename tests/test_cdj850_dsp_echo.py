# SPDX-License-Identifier: GPL-2.0-or-later
"""dsp_echo: the listing matches its blob, the patch applies cleanly and is idempotent."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "mods"))
sys.path.insert(0, str(ROOT / "mods" / "dsp_echo" / "cdj850"))
sys.path.insert(0, str(ROOT / "vendor" / "scripts" / "firmware"))

import dsppatch
import make_bin
import patch_main
import validate

SITE, BASE = 0x0895, 0x0090


def _blob():
    s1 = [0x300013, 0x04D03F, 0, 0, 0, 0, 0, 0x0AF080, 0xFF0000]
    s2 = [0] * 10 + [0x0AF080, 0xFF0000]
    s3 = [0] * 10 + [0x0AF080, 0xFF0000]
    s4 = [0] * 0x0EF0
    s4[0], s4[1] = 0x0AF080, 0x000102
    s4[SITE] = 0x4E5813
    out = []
    for words in (s1, s2, s3, s4):
        out.append(len(words).to_bytes(3, "big") + (0).to_bytes(3, "big"))
        out.extend(w.to_bytes(3, "big") for w in words)
    blob = b"".join(out)
    return dsppatch.DspShiProfile(head=(9, 0, 0x300013, 0x04D03F), length=len(blob),
                                  seg_count=4, free=(0x0080, 0x00FE)), blob


def test_bin_matches_listing():
    assert make_bin.build() == open(make_bin.BIN, "rb").read()


def test_routine_fits_and_ends_with_the_replaced_instruction():
    org, words = make_bin.parse(open(make_bin.SRC).read())
    assert org == BASE and BASE + len(words) <= 0x00FE
    assert words[-2:] == [0x4E5813, 0x00000C]          # CLR a y0,y:(r0)+ ; RTS
    # every jump to `exit` lands on the replaced instruction
    exit_at = org + len(words) - 2
    assert words[1] == exit_at


def test_patch_applies_once_and_validates():
    profile, blob = _blob()
    image = b"\xAA" * 0x40 + blob + b"\xBB" * 0x40
    mod = patch_main.DSP_SETS["cdj850"].mods["dspecho"]
    bp = lambda n: patch_main.dsp_blob_path(n, "cdj850")
    report, spans = {}, {}
    patched = dsppatch.patch(profile, image, {"dspecho": mod}, ["dspecho"],
                             report=report, spans=spans, blob_path=bp)
    assert report == {"dspecho": ("applied", "")}

    segs = dsppatch.shi_segments(blob, 4)
    data = 0x40 + segs[3][3]
    word = lambda img, i: int.from_bytes(img[data + 3 * i:data + 3 * i + 3], "big")
    assert word(patched, SITE) == 0x0D0090             # JSR $0090
    assert word(patched, BASE) == 0x0A22C7             # first word of the routine

    rep = validate.Report()
    flat = validate.check_writes("main", image, patched, patch_main.PATCH_SETS["cdj850"].profile,
                                 spans, rep, dsp=(0x40, 0x40 + len(blob)))
    validate.check_dsp_writes(image, flat, profile, 0x40, rep, out_img=patched)
    assert not rep.failed, rep.text()

    report2 = {}
    again = dsppatch.patch(profile, patched, {"dspecho": mod}, ["dspecho"],
                           report=report2, blob_path=bp)
    assert report2 == {"dspecho": ("present", "")} and again == patched


def test_patch_refuses_other_firmware_word():
    profile, blob = _blob()
    segs = dsppatch.shi_segments(blob, 4)
    img = bytearray(blob)
    off = segs[3][3] + 3 * SITE
    img[off:off + 3] = (0x123456).to_bytes(3, "big")
    report = {}
    dsppatch.patch(profile, bytes(img), {"dspecho": patch_main.DSP_SETS["cdj850"].mods["dspecho"]},
                   ["dspecho"], report=report,
                   blob_path=lambda n: patch_main.dsp_blob_path(n, "cdj850"))
    assert report["dspecho"][0] != "applied"
