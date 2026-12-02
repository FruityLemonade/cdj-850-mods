#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Turn an Experimental CDJ-850 build into the hires gate-only diagnostic build.

For cdj-850-emulator issue #54 (24-bit 88.2/96 kHz underruns). The diagnostic build is the
Experimental build with the hires halfband filter switched off: 96/88.2 kHz
WAV/AIFF still load (rate gate and tag patches stay), but they go through the
stock resampler instead of the filter. Expect aliasing; this build is only
for counting dropouts, to tell USB throughput apart from CPU load.

What it changes: two pool words in MAIN that the hires mod redirects into its
payload are put back to their stock targets.

    0x0C0BF814  hires_rate_init -> stock pcm_rate_init  0x0C0F95C0
    0x0C0BFA4C  hires_rate_copy -> stock pcm_rate_copy  0x0C0F95E6

Everything else (the other mods, the payload, the rate gate) stays as it is.

Usage, from the root of a checkout of this repository
(Python 3.8+, standard library only):

    python3 tools/hires_diag_build.py Experimental/C850MAIN.UPD diag/C850MAIN.UPD

The input is the C850MAIN.UPD the web patcher made for the Experimental
build. The output gets version 1.16 by default; the updater skips a file
whose version matches the one the deck runs, so pick one that differs
(--version D.DD). To go back, flash the Experimental file again under a
new version number, or the original v1.13 update.
"""
import argparse
import hashlib
import os
import struct
import sys

BASE = 0x0C000000                 # MAIN is decoded to SDRAM here
PAYLOAD = (0x0DE00000, 0x0DF00000)  # where the mod loader puts the payload

# pool word -> (reading mov.l address, its opcode, stock target, name)
RESTORE = {
    0x0C0BF814: (0x0C0BF746, 0xD733, 0x0C0F95C0, "hires_rate_init"),
    0x0C0BFA4C: (0x0C0BF894, 0xDA6D, 0x0C0F95E6, "hires_rate_copy"),
}
GATE = (0x0C08D404, 0x0C08D32C, 0xD335)   # hires rate gate, stays redirected


def find_repack(mods):
    for sub in ("vendor/scripts/firmware", "scripts/firmware"):
        path = os.path.join(mods, sub)
        if os.path.isfile(os.path.join(path, "c850_repack.py")):
            sys.path.insert(0, path)
            import c850_repack
            return c850_repack
    sys.exit("error: no c850_repack.py under %s (pass --mods with a cdj-850-mods checkout)" % mods)


def word32(image, addr):
    return struct.unpack_from(">I", image, addr - BASE)[0]


def word16(image, addr):
    return struct.unpack_from(">H", image, addr - BASE)[0]


def in_payload(value):
    return PAYLOAD[0] <= value < PAYLOAD[1]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--mods", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    help="cdj-850-mods checkout (default: the one this script is in)")
    ap.add_argument("--version", default="1.16", help="output version, D.DD (default 1.16)")
    ap.add_argument("experimental", help="Experimental C850MAIN.UPD from the web patcher")
    ap.add_argument("output", help="where to write the diagnostic C850MAIN.UPD")
    args = ap.parse_args()

    repack = find_repack(args.mods)
    with open(args.experimental, "rb") as f:
        upd = f.read()
    print("input   %s  version %s  sha256 %s" % (args.experimental, repack.get_version(upd),
                                                 hashlib.sha256(upd).hexdigest()))
    problems = repack.check_upd(upd)
    if problems:
        sys.exit("error: input is not a valid CDJ-850 update: " + "; ".join(problems))

    image = bytearray(repack.unpack_main(upd))

    # Make sure this is a MAIN 1.13 build with the hires mod in it.
    pool, reader, opcode = GATE
    if word16(image, reader) != opcode or not in_payload(word32(image, pool)):
        sys.exit("error: no hires rate gate in this file; use the Experimental build "
                 "of the 1.13 web patcher")
    for pool, (reader, opcode, stock, name) in RESTORE.items():
        if word16(image, reader) != opcode:
            sys.exit("error: unexpected code at 0x%08X; is this MAIN 1.13?" % reader)
        value = word32(image, pool)
        if value == stock:
            sys.exit("error: %s is already off; this already is a gate-only build" % name)
        if not in_payload(value):
            sys.exit("error: pool word 0x%08X holds 0x%08X, expected a payload address"
                     % (pool, value))

    for pool, (reader, opcode, stock, name) in RESTORE.items():
        old = word32(image, pool)
        struct.pack_into(">I", image, pool - BASE, stock)
        print("restore 0x%08X  0x%08X -> 0x%08X  (%s off)" % (pool, old, stock, name))

    print("compressing (takes a minute)...")
    out = repack.build_upd(upd, bytes(image), version=args.version)
    problems = repack.check_upd(out, image=repack.normalise_image(bytes(image)))
    if problems:
        sys.exit("error: output failed its check: " + "; ".join(problems))
    folder = os.path.dirname(os.path.abspath(args.output))
    os.makedirs(folder, exist_ok=True)
    with open(args.output, "wb") as f:
        f.write(out)
    print("output  %s  version %s  sha256 %s" % (args.output, args.version,
                                                  hashlib.sha256(out).hexdigest()))


if __name__ == "__main__":
    main()
