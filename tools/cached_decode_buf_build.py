#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Add cached_decode_buf to an Experimental CDJ-850 build (the 1.18 test build).

For cdj-850-mods issue #24 (24-bit 88.2/96 kHz underruns). The Experimental build
of the web patcher already has the hires filter and wav_one_pass. This adds
the cached_decode_buf stock fix: the USB decoders write their PCM through the
cached alias of the decode buffer instead of its uncached mirror, so the
decoded audio is the same but no longer crosses the SDRAM bus twice per sample.
In the SH7263 cache model this roughly halves the CPU cost of 24-bit 96/88.2 kHz
playback together with wav_one_pass.

What it changes: two pool words in MAIN, nothing else.
    0x0C0BF81C  0x2DFE0000 -> 0x0DFE0000  decoder output (loaded at 0x0C0BF756)
    0x0C0BFA48  0x2DFE0000 -> 0x0DFE0000  pcm_rate_copy source (loaded at 0x0C0BF88C)

Usage, from the root of a checkout of cdj-850-mods (Python 3.8+, standard
library only):

    python3 tools/cached_decode_buf_build.py Experimental/C850MAIN.UPD test118/C850MAIN.UPD

The input is the C850MAIN.UPD the web patcher made for the Experimental build
from the original v1.13 update. The output gets version 1.18 by default; the
updater skips a file whose version matches the one the deck runs, so pick one
that differs (--version D.DD). To go back, flash the Experimental file again
under a new version number, or the original v1.13 update.
"""
import argparse
import hashlib
import os
import struct
import sys

BASE = 0x0C000000                 # MAIN is decoded to SDRAM here
PAYLOAD = (0x0DE00000, 0x0DF00000)  # where the mod loader puts the payload
UNCACHED, CACHED = 0x2DFE0000, 0x0DFE0000
# pool word -> (reading mov.l address, its opcode, name)
POOLS = {
    0x0C0BF81C: (0x0C0BF756, 0xD131, "cached_decode_buf (decoder output)"),
    0x0C0BFA48: (0x0C0BF88C, 0xD46E, "cached_decode_buf_rate (pcm_rate_copy source)"),
}
GATE = (0x0C08D404, 0x0C08D32C, 0xD335)    # hires rate gate
ONE_PASS = 0x0C058FF2                       # wav_decode_block entry, redirected by wav_one_pass
ONE_PASS_JUMP = (0xD001, 0x402B, 0x0009)    # mov.l @(1,pc),r0; jmp @r0; nop; .long <payload>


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
    ap.add_argument("--version", default="1.18", help="output version, D.DD (default 1.18)")
    ap.add_argument("experimental", help="Experimental C850MAIN.UPD from the web patcher")
    ap.add_argument("output", help="where to write the test C850MAIN.UPD")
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

    # Make sure this is a MAIN 1.13 Experimental build with hires and wav_one_pass.
    pool, reader, opcode = GATE
    if word16(image, reader) != opcode or not in_payload(word32(image, pool)):
        sys.exit("error: no hires rate gate in this file; use the Experimental build "
                 "of the 1.13 web patcher")
    entry = tuple(word16(image, ONE_PASS + 2 * i) for i in range(3))
    if entry != ONE_PASS_JUMP or not in_payload(word32(image, ONE_PASS + 6)):
        sys.exit("error: no wav_one_pass in this file; make a fresh Experimental build "
                 "with the current web patcher")
    for pool, (reader, opcode, name) in POOLS.items():
        if word16(image, reader) != opcode:
            sys.exit("error: unexpected code at 0x%08X; is this MAIN 1.13?" % reader)
        value = word32(image, pool)
        if value == CACHED:
            sys.exit("error: %s is already in this file" % name)
        if value != UNCACHED:
            sys.exit("error: pool word 0x%08X holds 0x%08X, expected 0x%08X"
                     % (pool, value, UNCACHED))

    for pool, (reader, opcode, name) in POOLS.items():
        struct.pack_into(">I", image, pool - BASE, CACHED)
        print("patch   0x%08X  0x%08X -> 0x%08X  (%s)" % (pool, UNCACHED, CACHED, name))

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
