# SPDX-License-Identifier: GPL-2.0-or-later
"""Make the tools importable the way they import each other.

The scripts are not a package: each directory puts itself on sys.path and
imports its siblings by bare name, so the tests do the same. launcher/,
models/ and scripts/firmware/ are the emulator code vendored under vendor/.

Tests that boot the emulator need a cdj-850-emulator checkout: set
CDJ_EMULATOR to its path. Its helper scripts then join sys.path too; without
it those tests skip (see tests/emu.py).
"""
import os
import sys

import pytest

TESTS = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(TESTS)
EMULATOR = os.environ.get("CDJ_EMULATOR")

# Later entries end up first on sys.path.
here = ["vendor", "vendor/scripts/firmware", "mods"]
emulator = ["midi", "scripts/run", "scripts/net", "scripts/media"] if EMULATOR else []
for base, subs in ((ROOT, here), (EMULATOR, emulator)):
    for sub in subs:
        path = os.path.join(base, *sub.split("/"))
        if path not in sys.path:
            sys.path.insert(0, path)
if TESTS not in sys.path:
    sys.path.insert(0, TESTS)
if EMULATOR:
    # Reference helpers some live tests import from the emulator's own tests (test_make_exfat_image);
    # last, so this repo's tests of the same name win.
    sys.path.append(os.path.join(EMULATOR, "tests"))


@pytest.fixture
def synthetic_main(monkeypatch):
    """A made-up MAIN image has no tasks to walk from; give the validator an
    empty boot-critical set instead."""
    import bootcrit
    monkeypatch.setattr(bootcrit, "closure",
                        lambda img, base=0, every_task=False: bootcrit.Closure([], {}, 0, {"UpDtae_TASK": 0}, []))


@pytest.fixture(scope="session")
def xdj700_main():
    """The unpacked MAIN of the XDJ-700 v1.15 update."""
    import main_decode
    import modelfw
    from emu import EMU
    update = os.path.join(EMU.parent, "fw", "crossmodel", "XDJ700_v115", "XDJ700.UPD")
    if not os.path.exists(update):
        pytest.skip("XDJ700.UPD 1.15 not present (set CDJ_EMULATOR; it is looked up in ../fw of the checkout)")
    with open(update, "rb") as f:
        data = f.read()
    sizes, header = modelfw.parse_manifest(data)
    _, _, _, image = main_decode.decode(data[header:header + sizes[0]], modelfw.load("xdj700").main_off,
                                        verify=False)
    return bytes(image)
