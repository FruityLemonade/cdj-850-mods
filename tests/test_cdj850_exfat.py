# SPDX-License-Identifier: GPL-2.0-or-later
"""The exfat mod (mods/exfat, docs/cdj850-modding.md 4b.14): its 27 pool
redirects, their place relative to the boot-critical closure and the
service-mode gate, the validator, and live boots of exFAT and FAT sticks.

The exFAT core itself is tested on the host in test_cdj850_exfat_core.py."""
import importlib.util
import os
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
from emu import EMU  # noqa: E402
sys.path[:0] = [str(ROOT / "mods"), str(EMU / "scripts" / "media"), str(EMU / "scripts" / "debug")]

import patch_main  # noqa: E402
import payloadbuild  # noqa: E402
import sigpatch  # noqa: E402

MAIN = EMU / "extract" / "cdj850" / "main_unpacked.bin"
FLASH = EMU / "extract" / "cdj850" / "flash_cdj850.bin"
BASE = 0x0C000000

needs_toolchain = pytest.mark.skipif(not payloadbuild.have_toolchain(), reason="sh-elf toolchain not installed")
needs_main = pytest.mark.skipif(not MAIN.is_file(), reason="extract/cdj850/main_unpacked.bin is not present (needs CDJ_EMULATOR)")


def _patch_module():
    spec = importlib.util.spec_from_file_location("exfat_patch", ROOT / "mods" / "exfat" / "cdj850" / "patch.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


P = _patch_module()
NAMES = list(P.MODS)


def test_mod_conf_names_every_redirect():
    conf = (ROOT / "mods" / "exfat" / "mod.conf").read_text()
    env = next(line for line in conf.splitlines() if line.startswith("MOD_ENV="))[len("MOD_ENV="):]
    assert [k[len("CDJ_MAIN_"):].lower() for k in env.split("+")] == NAMES
    assert NAMES[0] == "exfat" and len(NAMES) == 27


def test_gated_pools_are_registered():
    from players.cdj850 import EXFAT_POOLS, GATED_BOOT_POOLS
    assert P.GATED == EXFAT_POOLS
    assert EXFAT_POOLS <= GATED_BOOT_POOLS
    assert {pool for name, pool, *_ in P.CALLS if name in ("part_scan", "bpb")}.isdisjoint(GATED_BOOT_POOLS)


@needs_main
def test_anchors_find_their_stock_pool_words():
    from players.cdj850 import MAIN_PROFILE
    stock = MAIN.read_bytes()
    img = sigpatch.Image(MAIN_PROFILE, stock)
    for name, pool, old, sig, index, reader in P.CALLS:
        anchor = sigpatch.Anchor(sig=list(sig), index=index, literal=True)
        assert len(sigpatch.sig_hits(img, list(sig))) == 1, name
        assert sigpatch.anchor_offset(img, anchor) == reader - BASE, name
        assert sigpatch.literal_offset(img, reader - BASE) == pool - BASE, name
        assert struct.unpack_from(">I", stock, pool - BASE)[0] == old, name


@needs_main
def test_only_the_dispatcher_pools_are_boot_critical():
    import bootcrit
    closure = bootcrit.closure(MAIN.read_bytes(), BASE, byteorder=">")
    for name, pool, *_ in P.CALLS:
        assert bool(closure.hit(pool - BASE, pool - BASE + 4)) == (pool in P.GATED), name


@needs_main
@needs_toolchain
def test_patch_applies_and_validates():
    import validate
    from players.cdj850 import GATED_BOOT_POOLS, MAIN_PROFILE
    stock = MAIN.read_bytes()
    report, spans = {}, {}
    out = patch_main.patch(stock, patch_main.with_loader(NAMES, "cdj850"), "cdj850", report, spans)
    assert all(report[n][0] == "applied" for n in NAMES), report
    p = payloadbuild.build(["exfat"], "cdj850")
    for name, pool, old, *_ in P.CALLS:
        symbol = "exfat_" + name
        want = payloadbuild.lookup(p.symbols, payloadbuild.gate_name(symbol))
        assert struct.unpack_from(">I", out, pool - BASE)[0] == want, name
    rep = validate.Report()
    validate.check_main_image(stock, out, MAIN_PROFILE, spans, rep, gated_boot_pools=GATED_BOOT_POOLS)
    assert rep.exit_code == 0, rep.text()


@needs_toolchain
def test_frames_are_small_and_the_payload_fits():
    # 19.5 KB with allocation; what binds is the hot_cues cache above every payload
    # (tests/test_cdj850_hot_cues.py::test_cache_lies_above_every_cdj850_payload)
    p = payloadbuild.build(["exfat"], "cdj850")
    assert len(p.blob) < 24 * 1024


# ---- live ---------------------------------------------------------------------------

def _qemu():
    import cdj850_trace
    return cdj850_trace.qemu_binary()


needs_live = pytest.mark.skipif(not (FLASH.is_file() and _qemu() and os.name != "nt"),
                                reason="needs extract/cdj850/flash_cdj850.bin and the cdj850 QEMU (needs CDJ_EMULATOR)")


def _wav(seconds=20, rate=44100):
    import math
    second = b"".join(struct.pack("<hh", int(12000 * math.sin(2 * math.pi * 440 * i / rate)),
                                  int(12000 * math.sin(2 * math.pi * 660 * i / rate))) for i in range(rate))
    data = second * seconds
    return struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", 36 + len(data), b"WAVE", b"fmt ", 16, 1, 2, rate,
                       rate * 4, 4, 16, b"data", len(data)) + data


def _tracks(root):
    wav = _wav()
    (root / "Music" / "Älbum").mkdir(parents=True)
    (root / "Music" / "Älbum" / "ALPHA.wav").write_bytes(wav)
    (root / "Music" / "Älbum" / "BETA long name.wav").write_bytes(wav)
    (root / "Other").mkdir()
    (root / "Other" / "GAMMA.wav").write_bytes(wav)
    return root


def _usbmng():
    """PIONEER/USBANLZ/USBMNG.DAT as the deck writes it on a fresh FAT stick:
    a PMNG and a PTBL header, then zeros (400,058 bytes)."""
    head = struct.pack(">4sIII16x", b"PMNG", 0x20, 400058, 1) + struct.pack(">4sIIII", b"PTBL", 0x14, 400026, 2, 200003)
    return head + bytes(400058 - len(head))


@pytest.fixture(scope="module")
def media(tmp_path_factory):
    """Folder mode (no rekordbox export): two folders, WAV tracks, one fragmented,
    and what a CDJ creates on a stick it has seen: PIONEER/CDJ, PIONEER/MPJ and
    PIONEER/USBANLZ/USBMNG.DAT."""
    root = _tracks(tmp_path_factory.mktemp("exfat-media"))
    (root / "PIONEER" / "USBANLZ").mkdir(parents=True)
    (root / "PIONEER" / "CDJ").mkdir()
    (root / "PIONEER" / "MPJ").mkdir()
    (root / "PIONEER" / "USBANLZ" / "USBMNG.DAT").write_bytes(_usbmng())
    return root


@pytest.fixture(scope="module")
def bare_media(tmp_path_factory):
    """The same tracks without PIONEER: the deck wants to create it."""
    return _tracks(tmp_path_factory.mktemp("exfat-bare"))


def _exfat_image(media, out, layout="mbr", cluster_kb=32):
    exfat_image = pytest.importorskip("exfat_image", reason="needs the emulator's scripts/media/exfat_image.py (CDJ_EMULATOR)")
    exfat_image.make_image(str(media), str(out), 64, layout, cluster_kb,
                           fragment=["Music/Älbum/BETA long name.wav"])
    return out


def _flash(tmp, names):
    out = tmp / "flash.bin"
    out.write_bytes(patch_main.patch_flash(FLASH.read_bytes(), names, "cdj850") if names else FLASH.read_bytes())
    return out


# USB, FOLDER, Music, Älbum, cursor to BETA (the fragmented file), load it.
LOAD_BETA = "6000:usb:200,9000:enter:200,11000:enter:200,13000:enter:200,15500:rot+1,17000:enter:200"


def _session(img, flash, script, secs=300, stats=None, keep=None):
    """Runs until the track has played 200 sectors (emulated time, so a busy
    host only makes it slower) or `secs` of wall time pass. `keep`: a path
    that gets the stick as the deck left it."""
    import cdj850_trace as t
    with t.Deck(img, script=script, flash=flash, writable=keep is not None) as d:
        written = d.usb
        t0, samples = time.monotonic(), []
        while time.monotonic() - t0 < secs:
            time.sleep(5)
            samples.append((d.rb(0x0CE6D147), d.rb(0x0CE6D25F), d.rh(0x0C7F645C)))
            if samples[-1][1] == 3 and samples[-1][2] > 200:
                break
        lines = [ln for ln in d.lines if "display mode" in ln]
        st = struct.unpack(">8Ii", d.dump(stats, 36)) if stats else None
    if keep is not None:
        shutil.copyfile(written, keep)
    return samples, lines, st


def _stats_symbol(mods):
    p = payloadbuild.build(mods, "cdj850")
    return payloadbuild.lookup(p.symbols, "exfat_stats")


@needs_live
def test_live_stock_says_no_usb(media, tmp_path):
    img = _exfat_image(media, tmp_path / "x.img")
    import cdj850_trace as t
    with t.Deck(img, script="6000:usb:200", flash=_flash(tmp_path, [])) as d:
        d.wait_line("NO USB", timeout=300)
        mounted = d.rb(0x0CE6D147)
    assert mounted == 0


@needs_live
@needs_toolchain
@pytest.mark.parametrize("layout, cluster_kb", [("mbr", 32), ("gpt", 32), ("mbr", 128)])
def test_live_exfat_folder_browse_load_and_play(media, tmp_path, layout, cluster_kb):
    img = _exfat_image(media, tmp_path / "x.img", layout, cluster_kb)
    flash = _flash(tmp_path, NAMES)
    samples, lines, st = _session(img, flash, LOAD_BETA, stats=_stats_symbol(["exfat"]))
    mounted, state, sector = samples[-1]
    assert mounted == 1
    assert any("[Music]" in ln for ln in lines) and any("BETA long name" in ln for ln in lines), lines[-8:]
    assert not any("USB ERROR" in ln for ln in lines), lines
    assert state == 3 and sector > 200, samples
    mounts, opens, reads, writes, dirs, refused, errors, last_refused, last_error = st
    assert mounts >= 1 and opens >= 1 and reads > 50 and dirs >= 2 and errors == 0, st


@needs_live
@needs_toolchain
def test_live_fat_stick_plays_with_the_mod(media, tmp_path):
    pytest.importorskip("pyfatfs")
    img = tmp_path / "f.img"
    r = subprocess.run([sys.executable, str(EMU / "scripts" / "media" / "make_usb_image.py"), str(media), str(img), "64"],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    samples, lines, st = _session(img, _flash(tmp_path, NAMES), LOAD_BETA, stats=_stats_symbol(["exfat"]))
    assert samples[-1][1] == 3 and samples[-1][2] > 200, samples
    assert st[:7] == (0, 0, 0, 0, 0, 0, 0), st                  # nothing went through the exFAT code


@needs_live
@needs_toolchain
def test_live_exfat_with_every_mod(media, tmp_path):
    """exfat next to every other production mod (one payload, shared hook sites)."""
    import patch_update
    folders = ["tempo_wide", "bpm999", "bpm_decimals", "quant_loops", "info_order", "browse", "loop_resize",
               "loop_roll", "hot_cues", "waveform", "auto_standby", "flac",
               "version_display", "exfat"]
    rows, reg = patch_update.conf_rows("cdj850"), patch_update.registry("cdj850")
    names = []
    for f in folders:
        names += [n for n in rows[f] if n in reg and n not in names]
    payload_mods = sorted(set(folders) & set(payloadbuild.payload_mods("cdj850")))
    img = _exfat_image(media, tmp_path / "x.img")
    samples, lines, st = _session(img, _flash(tmp_path, names), LOAD_BETA, stats=_stats_symbol(payload_mods))
    assert samples[-1][0] == 1 and samples[-1][1] == 3 and samples[-1][2] > 200, samples
    assert st[6] == 0, st


@needs_live
@needs_toolchain
def test_live_exfat_without_pioneer_folder(bare_media, tmp_path):
    """The deck creates /PIONEER, its CDJ and MPJ folders and USBMNG.DAT on a
    stick that has none. On exFAT that now works as on FAT: no USB ERROR, the
    stick plays, and afterwards the volume is consistent (reference reader,
    and fsck_exfat on macOS) and holds what the deck made."""
    import test_cdj850_exfat_core as core
    ref = pytest.importorskip("test_make_exfat_image", reason="needs the emulator's tests/test_make_exfat_image.py (CDJ_EMULATOR)")
    img = _exfat_image(bare_media, tmp_path / "x.img")
    after = tmp_path / "after.img"
    samples, lines, st = _session(img, _flash(tmp_path, NAMES), LOAD_BETA, stats=_stats_symbol(["exfat"]),
                                  keep=after)
    img = after
    assert not any("USB ERROR" in ln for ln in lines), lines
    assert samples[-1][1] == 3 and samples[-1][2] > 200, samples
    assert st[5] == 0 and st[6] == 0, st                        # nothing refused, no errors
    fs = ref.ExFat(ref.volume_of(img.read_bytes(), "mbr"))
    pio = fs.listdir()["PIONEER"]
    names = fs.listdir(*pio[1:])
    assert {"CDJ", "MPJ", "USBANLZ"} <= set(names), names
    assert fs.bitmap_matches()
    core.fsck(str(img))


@needs_live
@needs_toolchain
def test_live_utility_settings_saved_to_an_exfat_stick(media, tmp_path):
    """A UTILITY change writes /PIONEER/MODSET.DAT (created, w+) on exFAT as on
    FAT (tests/test_cdj850_usb_settings.py), and another deck takes it from the stick."""
    import test_cdj850_usb_settings as us
    ref = pytest.importorskip("test_make_exfat_image", reason="needs the emulator's tests/test_make_exfat_image.py (CDJ_EMULATOR)")
    import test_cdj850_exfat_core as core
    import cdj850_trace as t
    names = list(us.QUANT + us.WAVE)
    names += [n for n in NAMES if n not in names]
    fresh = patch_main.patch_flash(FLASH.read_bytes(), names, "cdj850")
    (tmp_path / "flash1.bin").write_bytes(fresh)
    (tmp_path / "flash2.bin").write_bytes(fresh)
    p = payloadbuild.build(["quant_loops", "waveform", "exfat"], "cdj850")
    sym = lambda n: payloadbuild.lookup(p.symbols, "c850_ui_usb_" + n)
    stats = payloadbuild.lookup(p.symbols, "exfat_stats")
    img = _exfat_image(media, tmp_path / "x.img")

    script = "6000:usb:200,14000:menu:1700,17000:rot+10,18500:enter:200"
    with t.Deck(img, flash=tmp_path / "flash1.bin", script=script, writable=True) as d:
        written = d.usb
        d.wait_line("[WAVE PLAYHEAD]", "[LEFT 1/3]", timeout=300)
        d.wait_line("[WAVE PLAYHEAD]", "[CENTER]", timeout=120)
        d.wait_line("input release enter", timeout=120)
        time.sleep(2)
        assert (d.rw(sym("loads")), d.rw(sym("saves")), d.rw(sym("errors"))) == (0, 1, 0)
        st = struct.unpack(">8Ii", d.dump(stats, 36))
    assert st[5] == 0 and st[6] == 0, st
    carried = tmp_path / "carried.img"
    shutil.copyfile(written, carried)
    fs = ref.ExFat(ref.volume_of(carried.read_bytes(), "mbr"))
    assert fs.get("PIONEER/MODSET.DAT")[1] == us._file(us.WAVE_CENTER)
    assert fs.bitmap_matches()
    core.fsck(str(carried))

    with t.Deck(carried, flash=tmp_path / "flash2.bin", script="6000:usb:200,14000:menu:1700,17000:rot+10") as d:
        d.wait_line("[WAVE PLAYHEAD]", "[CENTER]", timeout=300)
        assert d.rw(sym("loads")) == 1 and d.rb(us.SETTINGS + 0x21) == 0


@needs_live
@needs_toolchain
def test_live_exfat_remove_and_rename_through_the_stock_wrappers(media, tmp_path):
    """The disc cue memory safe-save (/PIONEER/CDJ/CDJnnnnn.PDJ renamed to .BAK, then removed)
    cannot run in the emulator (no CD), so call the firmware's own wrappers usb_remove
    (0x0C10E52A) and usb_rename (0x0C10E5D6) with UTF-16 paths over the gdbstub, on an idle
    mounted stick. Both end in 0 or -1 like the stock routines."""
    import socket
    import test_cdj850_exfat_core as core
    ref = pytest.importorskip("test_make_exfat_image", reason="needs the emulator's tests/test_make_exfat_image.py (CDJ_EMULATOR)")
    import cdj850_trace as t
    root = tmp_path / "media"
    shutil.copytree(media, root)
    cdj = root / "PIONEER" / "CDJ"
    first = bytes((i * 7 + 1) & 0xFF for i in range(100 * 1024))    # four 32 KB clusters
    cdj.joinpath("CDJ00001.PDJ").write_bytes(first)
    cdj.joinpath("CDJ00002.PDJ").write_bytes(b"second file" * 100)
    img = _exfat_image(root, tmp_path / "x.img")
    flash = _flash(tmp_path, NAMES)
    stats = _stats_symbol(["exfat"])
    USB_VOLUMES, VOL_SIZE, TRAP = 0x0C8167E0, 0x1E4, 0x0C10E692     # TRAP: stock code with no callers
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    with t.Deck(img, script="6000:usb:200", flash=flash, writable=True, gdb_port=port) as d:
        written = d.usb
        end = time.monotonic() + 300
        while time.monotonic() < end and d.rb(0x0CE6D147) != 1:
            time.sleep(2)
        assert d.rb(0x0CE6D147) == 1, "stick did not mount"
        time.sleep(20)                                              # let the deck's own stick traffic settle
        letter = next(chr(d.rb(v + 0x11)) for v in (USB_VOLUMES + i * VOL_SIZE for i in range(4))
                      if d.rb(v + 0x6E) & 0x80)
        g = t.Gdb(port)
        g._send("c")                                                # the stub halts the guest on connect
        time.sleep(1)
        halt = g.stop

        def stop_when_idle():
            """g.call runs the function wherever this halts. In an interrupt handler or in the middle
            of another task every USB transfer can fail, so go on until the deck is in idleTASK
            (0x0C0B8EA2) or its idle_task_state_scan (0x0C0B8ED8), where it spends most of its time."""
            for _ in range(200):
                reply = halt()
                if 0x0C0B8EA2 <= g.regs()["pc"] < 0x0C0B8F24:
                    return reply
                g._send("c")
                time.sleep(0.02)
            raise AssertionError("the deck was never idle")

        g.stop = stop_when_idle
        path = lambda name: (letter + ":\\PIONEER\\CDJ\\" + name + "\0").encode("utf-16-be")
        remove = lambda n: g.call(0x0C10E52A, path(n), trap=TRAP, timeout=90)
        rename = lambda a, b: g.call(0x0C10E5D6, path(a), path(b), trap=TRAP, timeout=90)
        results = [rename("CDJ00001.PDJ", "CDJ00001.BAK"),         # 0
                   rename("CDJ00001.BAK", "CDJ00002.PDJ"),         # onto an existing name: -1 (errno -2)
                   rename("NOSUCH.PDJ", "NOSUCH.BAK"),             # -1 (errno -3)
                   remove("CDJ00001.BAK"),                         # 0
                   remove("CDJ00001.BAK")]                         # gone: -1
        st = struct.unpack(">7IIi", d.dump(stats, 36))
        g._send("c")
    assert results == [0, -1, -1, 0, -1], (results, letter)
    assert st[5] == 0 and st[6] == 0, st                            # nothing refused; not-found and exists are not errors
    after = tmp_path / "after.img"
    shutil.copyfile(written, after)
    fs = ref.ExFat(ref.volume_of(after.read_bytes(), "mbr"))
    pio = fs.listdir()["PIONEER"]
    names = fs.listdir(*fs.listdir(*pio[1:])["CDJ"][1:])
    assert "CDJ00001.PDJ" not in names and "CDJ00001.BAK" not in names, names
    assert fs.get("PIONEER/CDJ/CDJ00002.PDJ")[1] == b"second file" * 100
    assert fs.get("Music/Älbum/ALPHA.wav") is not None
    assert fs.bitmap_matches()
    core.fsck(str(after))
