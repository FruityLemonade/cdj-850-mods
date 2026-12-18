# SPDX-License-Identifier: GPL-2.0-or-later
"""pcm_zero_copy on the CDJ-850 MAIN 1.13: no staging copy at 44.1 kHz.

* static: the two pool redirects (0x0C0BFA4C -> c850_rate_copy, 0x0C0C056C -> c850_pcm_write),
  their one reader each, the shared targets with hires, waveform and hot_cues, the staging
  buffer 0x0CE541BC read by nothing but usb_decode_fill;
* interpreter: pcm_zero_copy_rate against stock pcm_rate_copy (the real bytes) at 44.1 kHz
  (frames_out, nothing written) and 48 kHz (stock's own copy), pcm_zero_copy_source inside,
  across and outside the recorded range;
* live (QEMU + a stick, POSIX, gdbstub): every byte stock pcm_ring_write receives, stock against
  pcm_zero_copy (and with cached_decode_buf), for 44.1 kHz WAV, MP3, FLAC (flac), 88.2 kHz WAV
  (hires) and 48 kHz WAV (the resampler path, untouched), before and after a CUE restart.
"""
import os
import shutil
import socket
import struct
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
from emu import EMU  # noqa: E402
sys.path.insert(0, str(ROOT / "mods"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import modelfw  # noqa: E402
import patch_main  # noqa: E402
import payloadbuild  # noqa: E402
import sigpatch  # noqa: E402
from sh2a import Memory, Sh2a  # noqa: E402

MAIN = EMU / "extract" / "cdj850" / "main_unpacked.bin"
FLASH = EMU / "extract" / "cdj850" / "flash_cdj850.bin"
BASE = 0x0C000000
PATCH = modelfw.mod_patch("pcm_zero_copy", "cdj850")
NAMES = ["pcm_zero_copy", "pcm_zero_copy_write"]
RATE_POOL, WRITE_POOL = 0x0C0BFA4C, 0x0C0C056C
RATE_COPY, RING_WRITE = 0x0C0F95E6, 0x0C0EFB9A
STAGING, RATE_WORD = 0x0CE541BC, 0x0CE6DBAC
WRITE_SLOT, WRITE_POS = 0x0CE6DB94, 0x0CE6DB90

needs_main = pytest.mark.skipif(not MAIN.is_file(), reason="extract/cdj850/main_unpacked.bin is not present (needs CDJ_EMULATOR)")
needs_toolchain = pytest.mark.skipif(not payloadbuild.have_toolchain(), reason="sh-elf toolchain not installed")


def u32(data, addr):
    return struct.unpack_from(">I", data, addr - BASE)[0]


def loaders(data, addr):
    out = []
    for a in range(max(BASE, addr - 1024), addr, 2):
        op = struct.unpack_from(">H", data, a - BASE)[0]
        if op & 0xF000 == 0xD000 and (a & ~3) + 4 + (op & 0xFF) * 4 == addr:
            out.append(a)
    return out


def test_registry_and_mod_conf():
    assert list(PATCH.MODS) == NAMES
    assert PATCH.PAYLOAD_COMMON == ("c850_rate", "c850_pcm")
    rate, write = (PATCH.MODS[n] for n in NAMES)
    assert isinstance(rate, sigpatch.PoolRedirect) and rate.old == RATE_COPY
    assert rate.routine == "payload:c850_rate_copy"
    assert write.old == RING_WRITE and write.routine == "payload:c850_pcm_write"
    # the same targets as the other owners of the two words
    assert modelfw.mod_patch("hires", "cdj850").MODS["hires_rate_copy"].routine == rate.routine
    assert modelfw.mod_patch("waveform", "cdj850").MODS["waveform_pcm_write"].routine == write.routine
    conf = (ROOT / "mods" / "pcm_zero_copy" / "mod.conf").read_text()
    assert "MOD_ENV=CDJ_MAIN_PCM_ZERO_COPY+CDJ_MAIN_PCM_ZERO_COPY_WRITE\n" in conf
    assert "MOD_DEFAULT=off" in conf


@needs_main
def test_stock_words_have_one_reader_and_staging_one_user():
    stock = MAIN.read_bytes()
    assert u32(stock, RATE_POOL) == RATE_COPY and loaders(stock, RATE_POOL) == [0x0C0BF894]
    assert u32(stock, WRITE_POOL) == RING_WRITE and loaders(stock, WRITE_POOL) == [0x0C0C02F8]
    words = [BASE + o for o in range(0, len(stock) - 3, 4) if struct.unpack_from(">I", stock, o)[0] == STAGING]
    # 0x0C0BF820: pcm_rate_copy's dst (frame slot @(12,r15)); 0x0C0BFA54: what FUN_0C0C02D4 is given
    assert words == [0x0C0BF820, 0x0C0BFA54]
    assert loaders(stock, 0x0C0BF820) == [0x0C0BF758]
    assert loaders(stock, 0x0C0BFA54) == [0x0C0BF8A2, 0x0C0BF8D0]


@needs_main
@needs_toolchain
def test_together_with_hires_waveform_and_hot_cues():
    stock = MAIN.read_bytes()
    others = list(modelfw.mod_patch("hires", "cdj850").MODS) + list(modelfw.mod_patch("waveform", "cdj850").MODS)
    a = patch_main.patch(stock, patch_main.with_loader(NAMES + others, "cdj850"), "cdj850")
    b = patch_main.patch(stock, patch_main.with_loader(others + NAMES, "cdj850"), "cdj850")
    assert a == b
    p = payloadbuild.build(patch_main.payload_folders(NAMES + others, "cdj850"), "cdj850")
    # through the service-mode gates payloadbuild puts in front of every redirect target
    assert u32(a, RATE_POOL) == payloadbuild.lookup(p.symbols, "__gate_c850_rate_copy")
    assert u32(a, WRITE_POOL) == payloadbuild.lookup(p.symbols, "__gate_c850_pcm_write")


# ---- interpreter ----

SRC, DST, OUT, STACK = 0x0DFE0000, STAGING, 0x0CE5AC6C, 0x0DE00000


def _mem(p, rate):
    mem = Memory()
    mem.add(0x0DE00020, p.blob)
    mem.add(0x0DDF0000, bytes(0x10020))
    stock = MAIN.read_bytes()
    lo, hi = 0x0C0F9000, 0x0C111000                       # pcm_rate_copy, its resampler and memcpy
    mem.add(lo, stock[lo - BASE:hi - BASE])
    mem.add(0x0CE541A0, bytes(0x8000))                    # staging and the decoder's variables
    mem.add(0x0CE5AC00, bytes(0x100))
    mem.add(0x0CE6DB00, bytes(0x400))
    mem.add(0x0CE703B0, bytes(0x1000))
    mem.add(0x0CE92AF0, bytes(0x2000))
    mem.add(SRC, bytes((i * 7 + 3) & 0xFF for i in range(0x4000)))
    mem.put32(RATE_WORD, rate)
    return mem


def _run(p, mem, fn, *args):
    cpu = Sh2a(mem)
    cpu.r[15] = STACK
    for i, a in enumerate(args[:4]):
        cpu.r[4 + i] = a
    if len(args) > 4:
        cpu.r[15] -= 4
        mem.put32(cpu.r[15], args[4])
    cpu.run(fn, Sh2a.RET, limit=5000000)
    return cpu.r[0]


@needs_main
@needs_toolchain
@pytest.mark.parametrize("samples", [640, 2304, 638, 8])
def test_interpreter_rate_44k_sets_frames_and_copies_nothing(samples):
    p = payloadbuild.build(patch_main.payload_folders(NAMES, "cdj850"), "cdj850")
    sym = lambda n: payloadbuild.lookup(p.symbols, n)
    ref = _mem(p, 44100)
    _run(p, ref, RATE_COPY, SRC, DST, 2, samples, OUT)
    assert ref.read(DST, samples * 2) == ref.read(SRC, samples * 2)  # stock: a plain copy
    mem = _mem(p, 44100)
    _run(p, mem, sym("c850_rate_copy"), SRC, DST, 2, samples, OUT)
    assert mem.u32(OUT) == ref.u32(OUT) == samples // 2
    assert mem.read(DST, samples * 2) == bytes(samples * 2)        # nothing written
    assert mem.u32(sym("pcm_zero_copy_blocks")) == 1
    src = lambda a, n: _run(p, mem, sym("pcm_zero_copy_source"), a, n)
    assert src(DST, samples // 2) == SRC                             # the whole block
    assert src(DST + 8, samples // 2 - 2) == SRC + 8                 # from the trim offset on
    assert src(DST + 4 * (samples // 4), samples // 2 - samples // 4) == SRC + 4 * (samples // 4)
    assert src(DST, samples // 2 + 1) == DST                         # past the block: as it is
    assert src(DST - 4, 1) == DST - 4
    assert src(0x0DDF0000, 4) == 0x0DDF0000                          # hot_cues' cache restore etc.
    assert mem.u32(sym("pcm_zero_copy_writes")) == 3


@needs_main
@needs_toolchain
def test_interpreter_rate_48k_is_stock_and_drops_the_record():
    p = payloadbuild.build(patch_main.payload_folders(NAMES, "cdj850"), "cdj850")
    sym = lambda n: payloadbuild.lookup(p.symbols, n)
    mem = _mem(p, 44100)
    _run(p, mem, sym("c850_rate_copy"), SRC, DST, 2, 640, OUT)
    assert _run(p, mem, sym("pcm_zero_copy_source"), DST, 160) == SRC
    # stock pcm_rate_copy replaced by a marker: mov #0x48,r1; mov.l r1,@r4; rts; nop
    mem.write(RATE_COPY, bytes.fromhex("e148 2412 000b 0009"))
    mem.put32(RATE_WORD, 48000)
    mem.put32(OUT, 0)
    _run(p, mem, sym("c850_rate_copy"), OUT, DST, 2, 640, OUT)    # r4 = OUT: the marker lands there
    assert mem.u32(OUT) == 0x48                                    # the stock copy ran
    assert mem.read(DST, 16) == bytes(16)
    assert _run(p, mem, sym("pcm_zero_copy_source"), DST, 16) == DST    # staging is real now
    assert mem.u32(sym("pcm_zero_copy_blocks")) == 1


# ---- live ----

FOLDER_SCRIPT = "6000:usb:200,9000:enter:200,11500:enter:200,16000:play:400"
LIVE = [
    ("wav44", "pcm_s16le", 44100, "wav", []),
    ("mp3", "libmp3lame", 44100, "mp3", []),
    ("flac", "flac", 44100, "flac", ["flac"]),
    ("wav88", "pcm_s24le", 88200, "wav", ["hires"]),
    ("wav48", "pcm_s16le", 48000, "wav", []),
]
RING, SLOT_BYTES, SLOTS = 0x0C1E8E5C, 2352, 2401
LABELS = 0x0C750C3C                              # 16 B per slot: +0 USB frame (u32, 1/75 s per slot)
AHEAD = 0x0C7F6686                               # u16 sectors buffered ahead of playback
MIN_SLOTS = 600                                  # 88.2 kHz (hires) buffers about 900 sectors ahead


def _stick(work, label, codec, rate, ext):
    music = work / "music"
    music.mkdir(parents=True, exist_ok=True)
    src = "sine=frequency=331:sample_rate=%d:duration=20,volume='0.2+0.8*abs(sin(t*1.7))':eval=frame" % rate
    out = music / ("Track." + ext)
    if ext == "wav":
        # ffmpeg writes WAVE_FORMAT_EXTENSIBLE above 16 bits or 48 kHz, which the deck refuses
        raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", src, "-ac", "2",
                              "-f", codec[4:], "-"], check=True, timeout=120, capture_output=True).stdout
        bits = int(codec[5:7])
        block = 2 * bits // 8
        out.write_bytes(b"RIFF" + struct.pack("<I", 36 + len(raw)) + b"WAVEfmt " +
                        struct.pack("<IHHIIHH", 16, 1, 2, rate, rate * block, block, bits) +
                        b"data" + struct.pack("<I", len(raw)) + raw)
    else:
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", src, "-ac", "2",
                        "-c:a", codec, str(out)], check=True, timeout=120)
    image = work / (label + ".img")
    subprocess.run([sys.executable, str(EMU / "scripts" / "media" / "make_usb_image.py"), str(music),
                    str(image), "32"], check=True, timeout=300)
    return image


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _read(g, addr, n):
    out = bytearray()
    while len(out) < n:
        k = min(0x800, n - len(out))
        out += g.mem(addr + len(out), k)
    return bytes(out)


def _ring_slots(image, flash):
    """The PCM ring once the track is buffered: {16-byte slot label: slot bytes} for every slot
    with a unique label from frame 1 on, leaving out the slot being written. The track (20 s)
    fits the ring, so nothing wraps."""
    sys.path.insert(0, str(EMU / "scripts" / "debug"))
    import cdj850_trace as tr
    port = _free_port()
    with tr.Deck(image, script=FOLDER_SCRIPT, flash=flash, gdb_port=port):
        g = tr.Gdb(port)
        g._send("c")
        t0, last, ahead = time.monotonic(), None, 0
        while time.monotonic() - t0 < 900:
            time.sleep(10)
            g.stop()
            ahead = struct.unpack(">H", g.mem(AHEAD, 2))[0]
            wslot = struct.unpack(">H", g.mem(WRITE_SLOT, 2))[0]
            if ahead >= MIN_SLOTS and wslot == last:        # filled and the decoder has stopped
                break
            last = wslot
            g._send("c")
        assert ahead >= MIN_SLOTS, "only %d sectors buffered" % ahead
        labels = _read(g, LABELS, SLOTS * 16)
        keys = [labels[s * 16:s * 16 + 16] for s in range(SLOTS)]
        seen = {}
        for k in keys:
            seen[k] = seen.get(k, 0) + 1
        slots = {}
        for s, k in enumerate(keys):
            # unwritten slots are zero; a label seen twice (stale slots of an earlier start) is ambiguous
            if s != wslot and seen[k] == 1 and k[:4] != bytes(4):
                slots[k] = _read(g, RING + s * SLOT_BYTES, SLOT_BYTES)
        g._send("c")
    return slots


@pytest.mark.skipif(not FLASH.is_file(), reason="extract/cdj850/flash_cdj850.bin is not present (needs CDJ_EMULATOR)")
@needs_toolchain
@pytest.mark.parametrize("case", LIVE, ids=[c[0] for c in LIVE])
def test_live_ring_receives_what_stock_writes(case, tmp_path):
    if os.name == "nt":
        pytest.skip("QMP socket descriptor inheritance requires POSIX")
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg is needed to make the tracks")
    label, codec, rate, ext, base_mods = case
    base = [n for m in base_mods for n in modelfw.mod_patch(m, "cdj850").MODS]
    image = _stick(tmp_path, label, codec, rate, ext)
    flashes = {}
    for tag, names in (("stock", base), ("zc", base + NAMES),
                       ("zc_cached", base + NAMES + ["cached_decode_buf", "cached_decode_buf_rate"])):
        f = tmp_path / ("%s.bin" % tag)
        f.write_bytes(patch_main.patch_flash(FLASH.read_bytes(), patch_main.with_loader(names, "cdj850"), "cdj850")
                      if names else FLASH.read_bytes())
        flashes[tag] = f
    want = _ring_slots(image, flashes["stock"])
    assert len(want) >= MIN_SLOTS, len(want)
    for tag in ("zc", "zc_cached"):
        got = _ring_slots(image, flashes[tag])
        common = set(want) & set(got)
        assert len(common) >= MIN_SLOTS, (tag, len(common), len(want), len(got))
        bad = sorted(k for k in common if want[k] != got[k])
        assert not bad, (tag, len(bad), bad[:5])
