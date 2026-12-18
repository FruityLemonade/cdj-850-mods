# SPDX-License-Identifier: GPL-2.0-or-later
"""wav_swap_half on the CDJ-850 MAIN 1.13: the USB WAV decoder byte-swaps only what it decoded.

* static: the one DataPatch (`shll r7` -> `nop` at 0x0C0590EE), the stock bytes around it, the
  two changed bytes, idempotence, outside the boot-critical closure;
* the stock limit computation and swap loop (0x0C0590DC..0x0C05910C, the real bytes) on the
  SH-2A interpreter, stock against patched, for 16/24-bit, mono/stereo, full and short blocks:
  the patched swap runs over exactly the decoded halfwords and its output is the stock output;
* live (QEMU + a baken stick, POSIX, gdbstub): WAVs of each format (16/24-bit, mono/stereo, a
  48 kHz one) and a FLAC (virtual WAV) are decoded by stock and by the patched deck with the
  decode buffer 0x0DFE0000 pre-filled with a sentinel. The patched swap writes exactly 1,280 B
  per 320-frame block (stock 2,560 B), the swapped PCM is the WAV's own samples, and the
  feeder block that pcm_ring_write copies into the ring is byte-identical to stock's.
"""
import os
import random
import socket
import struct
import subprocess
import sys
import tempfile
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
PATCH = modelfw.mod_patch("wav_swap_half", "cdj850")
NAMES = ["wav_swap_half"]

# wav_decode_block FUN_0C058FF2: the limit at 0x0C0590DC.., the swap loop 0x0C0590F6..0x0C05910A
LIMIT_START, SHLL, LOOP_EXIT = 0x0C0590DC, 0x0C0590EE, 0x0C05910C
LOOP_IN = 0x0C0590F2
ENTRY, RATE, RINGW = 0x0C058FF2, 0x0C0F95E6, 0x0C0EFB9A
SHLL_R7, NOP = 0x4700, 0x0009
BLOCK_FRAMES = 320
BUF, BUF_UNCACHED, BUFN = 0x0DFE0000, 0x2DFE0000, 0x4000

needs_main = pytest.mark.skipif(not MAIN.is_file(), reason="extract/cdj850/main_unpacked.bin is not present (needs CDJ_EMULATOR)")


def u16(data, off):
    return struct.unpack_from(">H", data, off)[0]


def swap16(b):
    out = bytearray(b)
    out[0::2], out[1::2] = b[1::2], b[0::2]
    return bytes(out)


# ---- static ----

def test_registry_and_mod_conf():
    assert list(PATCH.MODS) == NAMES
    m = PATCH.MODS["wav_swap_half"]
    assert isinstance(m, sigpatch.DataPatch) and m.fw_versions == ("1.13",) and m.target == "main"
    assert m.edits == (sigpatch.Edit(struct.pack(">HH", SHLL_R7, 0x4784), struct.pack(">HH", NOP, 0x4784)),)
    conf = (ROOT / "mods" / "wav_swap_half" / "mod.conf").read_text()
    assert "MOD_ENV=CDJ_MAIN_WAV_SWAP_HALF\n" in conf and "MOD_DEFAULT=off" in conf
    assert "MOD_MODELS=cdj850,cdj350\n" in conf
    assert patch_main.with_loader(NAMES, "cdj850") == NAMES          # no payload, no loader
    assert patch_main.payload_folders(NAMES, "cdj850") == []


@needs_main
def test_stock_site_is_the_limit_computation():
    stock = MAIN.read_bytes()
    table = PATCH.MODS["wav_swap_half"].table
    assert stock.count(table) == 1 and stock.find(table) == LIMIT_START - BASE
    ops = struct.unpack_from(">13H", stock, LIMIT_START - BASE)
    assert ops == (0x51F1,      # mov.l @(4,r15),r1      source bytes of the block
                   0x60B3,      # mov r11,r0             bits per sample
                   0x65A3,      # mov r10,r5             destination
                   0xE400,      # mov #0,r4              index
                   0x6713,      # mov r1,r7
                   0x4708, 0x4708,   # shll2 r7, shll2 r7 (x16)
                   0x4784,      # divu r0,r7             / bits
                   0x60D3,      # mov r13,r0             channels
                   SHLL_R7,     # shll r7                x2  <- the byte count, not halfwords
                   0x4784,      # divu r0,r7             / channels
                   0xA009, 0x0009)    # bra to the compare; nop
    assert u16(stock, SHLL - BASE) == SHLL_R7
    # the loop counts halfwords: movu.w @r5,r2; ...; mov.w r0,@r5+; cmp/hs r7,r4; bf back
    loop = struct.unpack_from(">9H", stock, 0x0C0590F6 - BASE)
    assert loop == (0x3251, 0x9000, 0xEEF8, 0x7401, 0x6023, 0x40EC, 0x4218, 0x202B, 0x459B), [hex(w) for w in loop]
    assert struct.unpack_from(">2H", stock, 0x0C059108 - BASE) == (0x3472, 0x8BF4)       # cmp/hs r7,r4; bf


@needs_main
def test_patch_changes_exactly_the_shll_and_is_idempotent():
    stock = MAIN.read_bytes()
    report, spans = {}, {}
    out = patch_main.patch(stock, NAMES, "cdj850", report, spans)
    assert report["wav_swap_half"][0] == "applied" and len(out) == len(stock)
    diff = [a for a in range(len(stock)) if stock[a] != out[a]]
    assert diff == [SHLL - BASE, SHLL - BASE + 1]
    assert (u16(stock, SHLL - BASE), u16(out, SHLL - BASE)) == (SHLL_R7, NOP)
    assert spans["wav_swap_half"] == [(SHLL - BASE, 2, "site")]
    report2 = {}
    assert patch_main.patch(out, NAMES, "cdj850", report2) == out
    assert report2["wav_swap_half"][0] == "present"


@needs_main
def test_boot_critical_closure_holds_no_written_byte():
    import bootcrit
    closure = bootcrit.closure(MAIN.read_bytes(), BASE, byteorder=">")
    assert not closure.hit(SHLL - BASE, SHLL - BASE + 2)


# ---- interpreter: the stock limit and swap loop, stock bytes against patched bytes ----

SRC, STACK, DST = 0x0C300000, 0x0DF00800, 0x0C310000
FORMATS = [(16, 2), (16, 1), (24, 2), (24, 1)]                # bits, channels


def _run_swap(code, bits, channels, frames, decoded):
    """Run the loop-limit and swap code over a destination holding `decoded` (what the copy stage
    left, little-endian stereo 16-bit) followed by a sentinel; return (r4 at exit, bytes)."""
    mem = Memory()
    mem.add(LIMIT_START, code)
    mem.add(STACK, bytes(0x40))
    sentinel = bytes((i * 37 + 11) & 0xFF for i in range(BUFN))
    mem.add(DST, decoded + sentinel[len(decoded):])
    cpu = Sh2a(mem)
    cpu.r[15] = STACK
    mem.put32(STACK + 4, frames * channels * bits // 8)       # r1: the block's source bytes
    cpu.r[10], cpu.r[11], cpu.r[13] = DST, bits, channels
    cpu.run(LIMIT_START, LOOP_EXIT, limit=400000)
    return cpu.r[4], mem.read(DST, BUFN), sentinel, cpu.r[5] - DST


@needs_main
@pytest.mark.parametrize("bits, channels", FORMATS)
@pytest.mark.parametrize("frames", [BLOCK_FRAMES, 319, 100, 7, 1])
def test_interpreter_swaps_only_the_decoded_halfwords(bits, channels, frames):
    stock = MAIN.read_bytes()
    out = patch_main.patch(stock, NAMES, "cdj850", {})
    rng = random.Random(bits * 100 + channels * 10 + frames)
    decoded = bytes(rng.randrange(256) for _ in range(frames * 4))      # 16-bit stereo, little-endian
    want = swap16(decoded)
    span = slice(LIMIT_START - BASE, LOOP_EXIT - BASE)
    r4s, bs, sent, ends = _run_swap(stock[span], bits, channels, frames, decoded)
    r4p, bp, _, endp = _run_swap(out[span], bits, channels, frames, decoded)
    n = frames * 2                                                       # halfwords the block produced
    assert r4s == 2 * n and ends == 4 * n                                # stock: twice the halfwords
    assert r4p == n and endp == 2 * n                                    # patched: exactly them
    assert bs[:2 * n] == bp[:2 * n] == want                              # same swapped audio
    assert bp[2 * n:] == sent[2 * n:]                                    # patched leaves the rest alone
    assert bs[2 * n:4 * n] == swap16(sent[2 * n:4 * n]) and bs[4 * n:] == sent[4 * n:]


# ---- live ----

# (label, channels, bytes per sample, rate, container)
CASES = [
    ("16s", 2, 2, 44100, "wav"),
    ("16m", 1, 2, 44100, "wav"),
    ("24s", 2, 3, 44100, "wav"),
    ("24m", 1, 3, 44100, "wav"),
    ("16s48", 2, 2, 48000, "wav"),
    ("flac16", 2, 2, 44100, "flac"),
]
BLOCKS = 6

def make_pcm(channels, width, rate, seconds):
    """Pseudo-random 16/24-bit PCM, little-endian as a WAV holds it (24-bit: random low bytes)."""
    import numpy as np
    n = round(seconds * rate)
    rng = np.random.default_rng(1234)
    base = 6000 * np.sin(2 * np.pi * 440 * np.arange(n) / rate)
    cols = [(np.rint(base * (1 + 0.3 * c) + rng.integers(-9000, 9000, n)).astype(np.int64),
             rng.integers(1, 256, n)) for c in range(channels)]
    if width == 2:
        return np.stack([v for v, _ in cols], 1).astype("<i2").tobytes()
    a = np.zeros((n, channels, 3), np.uint8)
    for c, (v, lo) in enumerate(cols):
        a[:, c, 0], a[:, c, 1], a[:, c, 2] = lo, v & 255, (v >> 8) & 255
    return a.tobytes()


def _write_wav(path, raw, channels, width, rate):
    import wave
    with wave.open(str(path), "wb") as w:
        w.setparams((channels, width, rate, 0, "NONE", "not compressed"))
        w.writeframes(raw)


# baken stick: a rekordbox export holding one WAV (rekordbox cannot hold FLAC, which loads from a folder)
BUILDER = r"""
import sys
sys.path.insert(0, sys.argv[1]); sys.path.insert(0, sys.argv[2])
import make_test_stick as stick
import test_cdj850_wav_swap_half as T
spec, out, image, baken = sys.argv[3:7]
ch, sw, rate = [int(v) for v in sys.argv[7:10]]
def render(track, path):
    raw = T.make_pcm(ch, sw, rate, stick.track_length(track))
    T._write_wav(path, raw, ch, sw, rate)
    open(out + '.raw', 'wb').write(raw)
    return True
stick.have_ffmpeg = lambda: True
stick.render_audio = render
stick.file_name = lambda n, title: f'{title}.wav'
raise SystemExit(stick.main(['--spec', spec, '--out', out, '--image', image, '--size-mb', '32', '--baken', baken]))
"""


def _build_stick(work, case):
    import json
    label, ch, sw, rate, codec = case
    work.mkdir(parents=True, exist_ok=True)
    image = work / (label + ".img")
    if codec == "flac":                                  # a music folder with the one file
        music = work / "music"
        music.mkdir(exist_ok=True)
        raw = make_pcm(ch, sw, rate, 16)
        _write_wav(work / "src.wav", raw, ch, sw, rate)
        subprocess.run(["flac", "-f", "-s", "-8", "--no-seektable", "-o", str(music / "Track.flac"),
                        str(work / "src.wav")], check=True, stderr=subprocess.DEVNULL)
        subprocess.run([sys.executable, str(EMU / "scripts" / "media" / "make_usb_image.py"), str(music),
                        str(image), "32"], check=True, timeout=300)
        return image, raw
    spec = work / "spec.json"
    spec.write_text(json.dumps({"device_name": "WSH", "playlist": "Wav", "tracks": [
        {"title": "T" + label.upper(), "bpm": 128, "first_downbeat": 0, "bars": 8}]}))
    subprocess.run([sys.executable, "-c", BUILDER, str(EMU / "scripts" / "media"), str(Path(__file__).parent),
                    str(spec), str(work / "stick"), str(image), str(EMU / "tools" / "baken" / "baken"),
                    str(ch), str(sw), str(rate)], check=True, timeout=600)
    return image, (work / "stick.raw").read_bytes()


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _probe(image, flash, flac=False):
    """Decode BLOCKS blocks of the first track under the gdbstub. Per block: the loop limit
    (r7 at the swap loop), the whole decode buffer after the swap (pre-filled with a sentinel) and
    the feeder block pcm_ring_write receives."""
    sys.path.insert(0, str(EMU / "scripts" / "debug"))
    import time
    import cdj850_trace as tr
    port = _free_port()
    sentinel = bytes((i * 37 + 11) & 0xFF for i in range(BUFN))
    bps = (ENTRY, LOOP_IN, LOOP_EXIT, RINGW)
    blocks, cur = [], None
    # export: boot, USB, first playlist, load; folder (FLAC): boot, USB, first file, load; then PLAY
    script = ("6000:usb:200,9000:enter:200,11500:enter:200" if flac else tr.LOAD_SCRIPT) + ",16000:play:400"
    with tr.Deck(image, script=script, flash=flash, gdb_port=port) as d:
        g = tr.Gdb(port)
        for a in bps:                      # armed from boot: both decks start at the file's first block
            assert g.cmd("Z0,%x,2" % a) == "OK"
        g._send("c")
        t0 = time.monotonic()
        while len(blocks) < BLOCKS and time.monotonic() - t0 < 900:
            g._recv(300)
            regs = g.regs()
            pc = regs["pc"]
            if pc == ENTRY:
                for o in range(0, BUFN, 2048):
                    assert g.cmd("M%x,%x:%s" % (BUF + o, 2048, sentinel[o:o + 2048].hex())) == "OK"
                cur = {}
            elif cur is not None and pc == LOOP_IN:
                cur["limit"] = regs["r7"]
                cur["src_bytes"] = struct.unpack(">I", g.mem(regs["r15"] + 4, 4))[0]
            elif cur is not None and pc == LOOP_EXIT:
                cur["buf"] = d.dump(BUF, BUFN)
            elif cur is not None and pc == RINGW and "buf" in cur:
                cur["feeder"] = g.mem(regs["r4"], regs["r5"] * 4)
                cur["feeder_frames"] = regs["r5"]
                blocks.append(cur)
                cur = None
            for a in bps:
                g.cmd("z0,%x,2" % a)
            g.cmd("s")
            for a in bps:
                g.cmd("Z0,%x,2" % a)
            g._send("c")
        g.stop()
        for a in bps:
            g.cmd("z0,%x,2" % a)
    assert len(blocks) == BLOCKS, "only %d blocks decoded" % len(blocks)
    return blocks


def _decoded_stream(raw, channels, width):
    """What the swap leaves in the buffer for the whole file: 16-bit stereo, big-endian
    (24-bit keeps bytes 1-2 of each sample; mono is duplicated to stereo)."""
    import numpy as np
    if width == 2:
        a = np.frombuffer(raw, "<i2").reshape(-1, channels)
    else:
        a = np.frombuffer(raw, np.uint8).reshape(-1, channels, 3)[:, :, 1:3].copy().view("<i2")[:, :, 0]
    if channels == 1:
        a = np.repeat(a, 2, axis=1)
    return a.astype(">i2").tobytes()


@pytest.fixture(scope="module")
def live_flashes(tmp_path_factory):
    """(stock flash, patched flash) per container, built on first use: the FLAC pair compiles the payload."""
    tmp = tmp_path_factory.mktemp("wsh")
    made = {}

    def get(tag):
        if tag not in made:
            mods = list(modelfw.mod_patch("flac", "cdj850").MODS) if tag == "flac" else []
            stock = tmp / ("stock-%s.bin" % tag)
            patched = tmp / ("patched-%s.bin" % tag)
            stock.write_bytes(patch_main.patch_flash(FLASH.read_bytes(), mods, "cdj850") if mods else FLASH.read_bytes())
            patched.write_bytes(patch_main.patch_flash(FLASH.read_bytes(), mods + NAMES, "cdj850"))
            made[tag] = (stock, patched)
        return made[tag]

    return get


@pytest.mark.skipif(not FLASH.is_file(), reason="extract/cdj850/flash_cdj850.bin is not present (needs CDJ_EMULATOR)")
@pytest.mark.skipif(not (EMU / "tools" / "baken" / "baken").is_file(), reason="tools/baken/baken is not present (needs CDJ_EMULATOR)")
@pytest.mark.parametrize("case", CASES, ids=[c[0] for c in CASES])
def test_live_decoded_audio_unchanged_and_swap_halved(case, live_flashes, tmp_path):
    if os.name == "nt":
        pytest.skip("QMP socket descriptor inheritance requires POSIX")
    label, channels, width, rate, codec = case
    if codec == "flac":
        if not payloadbuild.have_toolchain() or subprocess.run(["which", "flac"], capture_output=True).returncode:
            pytest.skip("the FLAC case needs the sh-elf toolchain and the flac encoder")
    image, raw = _build_stick(tmp_path / "build", case)
    stream = _decoded_stream(raw, channels, width)
    stock_flash, patched_flash = live_flashes("flac" if codec == "flac" else "wav")
    stock = _probe(image, stock_flash, codec == "flac")
    patched = _probe(image, patched_flash, codec == "flac")
    sentinel = bytes((i * 37 + 11) & 0xFF for i in range(BUFN))

    def out_bytes(block):                 # the 16-bit stereo bytes the block decoded
        return block["src_bytes"] * 16 // (8 * width) // channels * 2

    def offset(block, size):
        off = stream.find(block["buf"][:size])
        assert off >= 0, "the decoded block is not in the file"
        return off

    for name, blocks in (("stock", stock), ("patched", patched)):
        # the decode is the file's own samples, block after block from the first one
        sizes = [out_bytes(b) for b in blocks]
        assert [offset(b, n) for b, n in zip(blocks, sizes)] == [sum(sizes[:k]) for k in range(BLOCKS)], name
        if rate == 44100:                                                # the 320-frame, 1,280-byte block
            assert set(sizes) == {BLOCK_FRAMES * 4}, name
    for b in stock:                       # stock: the limit counts bytes, so the swap covers twice the block
        n = out_bytes(b)
        assert b["limit"] == n
        assert b["buf"][n:2 * n] == swap16(sentinel[n:2 * n])
        assert b["buf"][2 * n:] == sentinel[2 * n:]
    for b in patched:                     # patched: the limit is the halfwords, exactly the block is written
        n = out_bytes(b)
        assert b["limit"] == n // 2
        assert b["buf"][n:] == sentinel[n:]
        assert b["buf"][:n] != sentinel[:n]
    for st, pa in zip(stock, patched):
        n = out_bytes(st)
        assert out_bytes(pa) == n
        assert pa["buf"][:n] == st["buf"][:n]                            # the same swapped PCM
        assert pa["feeder"] == st["feeder"] and pa["feeder_frames"] == st["feeder_frames"]   # the same ring input
        if rate == 44100:                                                # no resampling: the feeder is the PCM
            assert pa["feeder"] == pa["buf"][:n]
