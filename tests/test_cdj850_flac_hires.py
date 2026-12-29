# SPDX-License-Identifier: GPL-2.0-or-later
"""88.2 and 96 kHz FLAC (mods/flac with mods/hires) on the SH-2A interpreter.

The compiled payload runs against a file in host memory: the stock USB file calls are answered
here, everything else (firmware.c, dr_flac, the mac.l predictor, the private stack) is the code
the deck runs. Checked: with hires in the build, 88.2/96 kHz files open as a virtual 16-bit WAV
of the right rate and length, read bit-exact in MAIN's 8 KB pieces, also after seeks; without
hires they are refused and a 44.1 kHz file still opens afterwards. The host build of the decoder
covers many more files (test_cdj850_flac_patch.py); playback needs a deck.
"""
from pathlib import Path
import math
import random
import re
import shutil
import struct
import subprocess
import sys
import wave

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "mods"))

import payloadbuild  # noqa: E402
from sh2a import Memory, Sh2a  # noqa: E402

pytestmark = [
    pytest.mark.skipif(not payloadbuild.have_toolchain(), reason="sh-elf toolchain not installed"),
    pytest.mark.skipif(not shutil.which("flac"), reason="the flac encoder is needed"),
]

HANDLE = 0x0C700000
ARGS, BUFFER, STACK = 0x0C300000, 0x0C310000, 0x0DFF0F00
WINDOW = 0x2000                                 # usb_audio_buffered_read's piece


class Deck(Sh2a):
    """The interpreter with the stock USB file calls (flac_stock.h) answered from `data`."""

    def __init__(self, payload, data, model="cdj850"):
        header = ROOT / "mods" / "flac" / model / "payload" / "include" / "flac_stock.h"
        stock = {k: int(v, 16) for k, v in re.findall(r"#define FLAC_(\w+)\s+(0x\w+)", header.read_text())}
        assert stock["AUDIO_SOURCE"] == stock["AUDIO_HANDLE"] + 4
        mem = Memory()
        mem.add(payloadbuild.BASE, payload.blob)
        mem.add(0x0DFF0000, bytes(0x1000))
        mem.add(ARGS, bytes(0x20000))
        mem.add(stock["AUDIO_HANDLE"], struct.pack(">II", HANDLE, 0))
        super().__init__(mem)
        self.payload, self.data, self.pos = payload, data, 0
        self.usb = []                           # (offset, bytes) of every read
        self.calls = {stock["STOCK_READ"]: self.f_read, stock["STOCK_SEEK"]: self.f_seek,
                      stock["STOCK_TELL"]: self.f_tell, stock["STOCK_SIZE"]: self.f_size,
                      stock["STOCK_CLOSE"]: self.f_close, stock["STOCK_PCM"]: self.f_pcm,
                      0x0C0F95C0: lambda: 0}    # pcm_rate_init
        mem.add(0x0CE6D000, bytes(0x1000))      # the block pair it leaves
        self.cap = 1 << 30                      # the most the stock PCM read returns

    def f_read(self):
        dst, size, count, handle = self.r[4:8]
        assert handle == HANDLE
        got = self.data[self.pos:self.pos + size * count]
        self.usb.append((self.pos, len(got)))
        self.mem.write(dst, got)
        self.pos += len(got)
        return len(got) // size

    def f_seek(self):
        assert self.r[4] == HANDLE and self.r[6] == 0 and self.r[5] <= len(self.data)
        self.pos = self.r[5]
        return 0

    def f_tell(self):
        return self.pos

    def f_size(self):
        self.mem.put32(self.r[5], len(self.data))
        return 0

    def f_pcm(self):
        """wav_pcm_read(track, offset, count, &got, dst)."""
        offset, count, got = self.r[5:8]
        data = self.data[offset:offset + min(count, self.cap)]
        self.usb.append((offset, len(data)))
        self.mem.write(self.mem.u32(self.r[15]), data)
        self.mem.put32(got, len(data))
        return 0

    def f_close(self):
        return 0

    def step(self, pc):
        call = self.calls.get(pc)
        if call:
            self.r[0] = call()
            return self.pr
        return super().step(pc)

    def call(self, name, *args):
        self.r[15] = STACK
        for i in range(8, 15):
            self.r[i] = 0xA5000000 + i
        self.mach, self.macl, self.pr = 0x1234, 0x5678, self.RET
        for i, a in enumerate(args):
            if i < 4:
                self.r[4 + i] = a
            else:
                self.mem.put32(STACK + 4 * (i - 4), a)
        self.steps = 0
        self.run(payloadbuild.lookup(self.payload.symbols, name), self.RET, limit=10**9)
        assert self.r[15] == STACK and (self.mach, self.macl) == (0x1234, 0x5678)
        assert all(self.r[i] == 0xA5000000 + i for i in range(8, 15))
        return struct.unpack(">i", struct.pack(">I", self.r[0]))[0]

    def open(self):
        """The virtual WAV's size, or None when the open is refused."""
        return self.mem.u32(ARGS) if self.call("flac_audio_source_size", HANDLE, ARGS) == 0 else None

    def header(self):
        assert self.call("flac_wav_header_read", 0, 0, 56, ARGS, ARGS + 4) == 0
        assert self.mem.u32(ARGS) == 56
        return self.mem.read(self.mem.u32(ARGS + 4), 56)

    def read(self, offset, count=WINDOW):
        assert self.call("flac_wav_pcm_read", 0, offset, count, ARGS, BUFFER) == 0
        return self.mem.read(BUFFER, self.mem.u32(ARGS))


def music(frames, rate, bits):
    """Correlated stereo tones over noise: (WAV data at `bits`, the same cut to 16 bits)."""
    rnd = random.Random(rate + bits)
    full, top = bytearray(), bytearray()
    scale = 1 << (bits - 16)
    for i in range(frames):
        t = i / rate
        s = 9000 * math.sin(346 * t) + 5000 * math.sin(2080 * t) + 1500 * math.sin(31400 * t)
        for v in (s + rnd.gauss(0, 60), 0.8 * s + rnd.gauss(0, 60)):
            data = int(v * scale).to_bytes(bits // 8, "little", signed=True)
            full += data
            top += data[-2:]
    return bytes(full), bytes(top)


def encode(folder, rate, bits, frames, *options):
    full, top = music(frames, rate, bits)
    wav, flac = folder / "a.wav", folder / "a.flac"
    with wave.open(str(wav), "wb") as f:
        f.setparams((2, bits // 8, rate, 0, "NONE", ""))
        f.writeframes(full)
    subprocess.run(["flac", "-f", "-s", *options, "-o", flac, wav], check=True, stderr=subprocess.DEVNULL)
    return flac.read_bytes(), top


@pytest.fixture(scope="module")
def with_hires():
    return payloadbuild.build(["flac", "hires"], "cdj850")


@pytest.mark.parametrize("rate, bits, block", [
    (48000, 16, 4096), (88200, 16, 4096), (96000, 16, 8192), (88200, 24, 8192), (96000, 24, 4096),
    (96000, 24, 16384),
])
def test_high_rate_flac_reads_as_a_bit_exact_16_bit_wav(with_hires, tmp_path, rate, bits, block):
    frames = max(12000, block + 1000)
    data, pcm = encode(tmp_path, rate, bits, frames, "-8", "-b", str(block), "--no-seektable")
    deck = Deck(with_hires, data)
    size = deck.open()
    assert size == 56 + 4 * frames
    header = deck.header()
    assert header[:4] == b"RIFF" and header[8:16] == b"WAVEfmt " and header[48:52] == b"data"
    assert struct.unpack_from("<HHIIHH", header, 20) == (1, 2, rate, rate * 4, 4, 16)
    assert struct.unpack_from("<I", header, 52)[0] == 4 * frames
    wav = header + pcm
    # forward from the start, then the landings of a seek: near the end, back, and into the tail
    for offset in (0, WINDOW, (size - 9000) & ~0x7FF, 0x3000, (size - 100) & ~0x7FF):
        assert deck.read(offset) == wav[offset:offset + WINDOW], offset
    assert deck.call("flac_file_close", HANDLE) == 0
    assert deck.open() == size                  # the slot and the arena are free again


@pytest.mark.parametrize("model, mods", [
    ("cdj850", ["flac"]),                       # the Standard build
    ("cdj350", ["flac"]), ("cdj350", ["flac", "hires"]),    # shares the decoder; never takes high rates
])
@pytest.mark.parametrize("rate, bits", [(88200, 16), (96000, 24)])
def test_elsewhere_high_rate_flac_is_refused_and_the_next_file_opens(model, mods, tmp_path, rate, bits):
    data, _ = encode(tmp_path, rate, bits, 5000, "-5")
    deck = Deck(payloadbuild.build(mods, model), data, model)
    for _ in range(10):                         # more often than there are file slots (8)
        assert deck.open() is None
        assert deck.call("flac_file_close", HANDLE) == 0
    deck.data, pcm = encode(tmp_path, 44100, 16, 5000, "-5")
    assert deck.open() == 56 + 4 * 5000
    assert deck.read(0) == deck.header() + pcm[:WINDOW - 56]


def test_high_rate_flac_is_read_in_large_aligned_pieces(with_hires, tmp_path):
    """In sequence: 32 KB per USB read, on 32 KB boundaries, instead of dr_flac's unaligned 4 KB."""
    data, pcm = encode(tmp_path, 96000, 24, 24000, "-0")
    deck = Deck(with_hires, data)
    size = deck.open()
    wav = deck.header() + pcm
    deck.usb = []
    for offset in range(0, size, WINDOW):
        assert deck.read(offset) == wav[offset:offset + WINDOW], offset
    big = [(o, n) for o, n in deck.usb if n > 4096]
    assert len(big) >= 2 and all(o % 2048 == 0 for o, _ in big)
    assert all((o + n) % 32768 == 0 or o + n == len(data) for o, n in big)
    assert len(deck.usb) < len(data) / 32768 + 8


def test_48_khz_flac_reads_the_stick_as_before(with_hires, tmp_path):
    data, _ = encode(tmp_path, 48000, 16, 20000, "-0")
    deck = Deck(with_hires, data)
    size = deck.open()
    for offset in range(0, size, WINDOW):
        deck.read(offset)
    assert max(n for _, n in deck.usb) <= 4096


# rate handed to hires_pcm_rate_init, most bytes stock returns per read, read-ahead expected
@pytest.mark.parametrize("rate, cap, ahead", [(96000, 1 << 30, True), (88200, 1 << 30, True),
                                              (44100, 1 << 30, False), (96000, WINDOW, False)])
def test_wav_read_ahead(with_hires, rate, cap, ahead):
    """The WAV/AIFF read behind usb_audio_buffered_read's window: the same bytes in every order,
    in about a quarter of the USB reads while a 96/88.2 kHz track plays in sequence, stock else."""
    data = random.Random(1).randbytes(500_000)
    deck = Deck(with_hires, data)
    deck.cap = cap
    deck.call("hires_pcm_rate_init", rate)
    deck.usb = []

    def play(offsets):
        for offset in offsets:
            assert deck.read(offset) == data[offset:offset + WINDOW], offset
    play(range(0, 400_000, WINDOW))
    reads = len(deck.usb)
    if ahead:
        assert reads <= 50 / 4 + 5
    else:
        assert reads <= 50 + 1 and max(n for _, n in deck.usb) <= max(WINDOW, min(cap, WINDOW))
    play((300_032, 100_352, 100_352 + 6144, 100_352 + 12288, 100_352 + 20480, 4096))    # seeks, a stepped-back window
    play(range(430_080, 500_000, WINDOW))       # through the end of the file, twice (a loop)
    play(range(430_080, 500_000, WINDOW))
    # another file under the same handle must not see this one's bytes
    deck.call("flac_file_close", HANDLE)
    deck.data = data = random.Random(2).randbytes(300_000)
    play(range(0, 300_000, WINDOW))
    deck.data = data = random.Random(3).randbytes(300_000)
    deck.open()                                 # opened after an unhooked close (stick pulled)
    play(range(163_840, 300_000, WINDOW))


def test_wav_after_flac_and_back(with_hires, tmp_path):
    """The read-ahead buffer is the end of the FLAC arena: switching either way keeps both right."""
    flac, pcm = encode(tmp_path, 96000, 16, 16000, "-0")
    wav = random.Random(4).randbytes(120_000)
    deck = Deck(with_hires, flac)
    for _ in range(2):
        deck.data = flac
        size = deck.open()
        virtual = deck.header() + pcm
        for offset in range(0, size, WINDOW):
            assert deck.read(offset) == virtual[offset:offset + WINDOW]
        deck.call("flac_file_close", HANDLE)
        deck.data = wav
        assert deck.open() == len(wav)
        deck.call("hires_pcm_rate_init", 96000)
        for offset in range(0, len(wav), WINDOW):
            assert deck.read(offset) == wav[offset:offset + WINDOW]
        deck.call("flac_file_close", HANDLE)
