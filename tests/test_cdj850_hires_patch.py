# SPDX-License-Identifier: GPL-2.0-or-later
"""The 96/88.2 kHz WAV/AIFF mod (mods/hires/cdj850/patch.py, payload/hires.c).

Static: the three PoolRedirects (rate gate, rate init, rate copy), the two tag-reader
DataPatches, their sites in stock MAIN 1.13, the gates, the boot-critical closure, and the
two halfband filters' coefficients. On the SH-2A interpreter: the compiled decimator is
bit-exact against the plain filter and within its instruction budget. Playback is checked in
QEMU (mods/hires/README.md).
"""
import math
from pathlib import Path
import re
import struct
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
from emu import EMU  # noqa: E402
sys.path.insert(0, str(ROOT / "mods"))

import c850loader as L  # noqa: E402
import modelfw  # noqa: E402
import patch_main  # noqa: E402
import payloadbuild  # noqa: E402
import sigpatch  # noqa: E402

MAIN = EMU / "extract" / "cdj850" / "main_unpacked.bin"
BASE = 0x0C000000
HIRES = modelfw.mod_patch("hires", "cdj850")
NAMES = list(HIRES.MODS)
PS = patch_main.PATCH_SETS["cdj850"]
SOURCE = ROOT / "mods" / "hires" / "cdj850" / "payload" / "hires.c"

needs_toolchain = pytest.mark.skipif(not payloadbuild.have_toolchain(), reason="sh-elf toolchain not installed")
needs_main = pytest.mark.skipif(not MAIN.is_file(), reason="extract/cdj850/main_unpacked.bin is not present (needs CDJ_EMULATOR)")

# pool word -> (stock function, payload symbol, the one mov.l that reads it)
POOLS = {
    0x0C08D404: (0x0C08E460, "hires_track_check_rate", 0x0C08D32C),
    0x0C0BF814: (0x0C0F95C0, "hires_pcm_rate_init", 0x0C0BF746),
    0x0C0BFA4C: (0x0C0F95E6, "c850_rate_copy", 0x0C0BF894),     # shared (common/c850_rate.c)
}
# DataPatch -> (address of the rewritten halfword, stock cmp/eq, patched cmp/ge)
TAGS = {
    "hires_wav_tags": (0x0C089A76, 0x3ED0, 0x3ED3),     # cmp/eq r13,r14 -> cmp/ge r13,r14
    "hires_aiff_tags": (0x0C089FD8, 0x3460, 0x3463),    # cmp/eq r6,r4 -> cmp/ge r6,r4
}


def u32(data, off):
    return struct.unpack_from(">I", data, off)[0]


def u16(data, off):
    return struct.unpack_from(">H", data, off)[0]


def test_registry_and_mod_conf():
    assert sorted(NAMES) == sorted(["hires", "hires_rate_init", "hires_rate_copy",
                                    "hires_wav_tags", "hires_aiff_tags"])
    redirects = {n: m for n, m in HIRES.MODS.items() if isinstance(m, sigpatch.PoolRedirect)}
    assert sorted((m.old, sigpatch.payload_symbol(m)) for m in redirects.values()) == \
        sorted((old, sym) for old, sym, _ in POOLS.values())
    assert all(isinstance(HIRES.MODS[n], sigpatch.DataPatch) for n in TAGS)
    conf = (ROOT / "mods" / "hires" / "mod.conf").read_text()
    env = re.search(r"^MOD_ENV=(.*)$", conf, re.M)[1].split("+")
    assert env == ["CDJ_MAIN_" + n.upper() for n in ("hires", "hires_rate_init", "hires_rate_copy",
                                                     "hires_wav_tags", "hires_aiff_tags")]
    assert "MOD_DEFAULT=off" in conf and "experimental" in conf
    assert patch_main.with_loader(["hires"], "cdj850") == ["hires", "loader"]


@needs_main
def test_signatures_find_the_traced_sites_in_stock():
    stock = MAIN.read_bytes()
    img = sigpatch.Image(PS.profile, stock)
    reads = sigpatch.literal_pool_reads(img)
    for name, m in HIRES.MODS.items():
        if name in TAGS:
            continue
        lit = sigpatch.literal_offset(img, sigpatch.anchor_offset(img, m.anchor))
        old, _, reader = POOLS[BASE + lit]
        assert u32(stock, lit) == m.old == old, name
        assert [img.addr_of(i) for i, o, w in reads if o == lit and w == 4] == [reader], name
    for name, (at, before, _) in TAGS.items():
        table = HIRES.MODS[name].table
        assert stock.count(table) == 1, name
        assert stock.find(table) + len(table) == at - BASE and u16(stock, at - BASE) == before, name
    # the 44100 compare right before each patched 48000 compare
    assert stock[0x0C089A60 - BASE:0x0C089A64 - BASE] == bytes.fromhex("0d00ac44")
    assert stock[0x0C089FB8 - BASE:0x0C089FBC - BASE] == bytes.fromhex("0600ac44")


@needs_toolchain
@needs_main
def test_patch_writes_only_its_sites_and_is_idempotent():
    stock = MAIN.read_bytes()
    report, spans = {}, {}
    out = patch_main.patch(stock, NAMES, "cdj850", report, spans)
    assert {n: s for n, (s, _) in report.items()} == dict({n: "applied" for n in NAMES}, loader="applied")
    p = payloadbuild.build(["hires"], "cdj850")
    assert L.installed(out) == p.blob
    for pool, (old, sym, _) in POOLS.items():
        gate = payloadbuild.lookup(p.symbols, payloadbuild.gate_name(sym))
        assert u32(stock, pool - BASE) == old and u32(out, pool - BASE) == gate, hex(pool)
    for at, before, after in TAGS.values():
        assert u16(stock, at - BASE) == before and u16(out, at - BASE) == after, hex(at)
    sites = [(pool, 4) for pool in POOLS] + [(at, 2) for at, _, _ in TAGS.values()]
    diff = [a for a in range(0x0C000100, L.BLOB_ADDR) if stock[a - BASE] != out[a - BASE]]
    assert diff and all(any(s <= a < s + n for s, n in sites) for a in diff), [hex(a) for a in diff]
    report2 = {}
    assert patch_main.patch(out, NAMES, "cdj850", report2) == out
    assert all(report2[n][0] == "present" for n in NAMES), report2


@needs_toolchain
@needs_main
def test_boot_critical_closure_holds_no_written_byte():
    import bootcrit
    stock = MAIN.read_bytes()
    closure = bootcrit.closure(stock, BASE, byteorder=">")
    for pool in POOLS:
        assert not closure.hit(pool - BASE, pool - BASE + 4), hex(pool)
    for at, _, _ in TAGS.values():
        assert not closure.hit(at - BASE, at - BASE + 2), hex(at)


def _coefficients(name):
    body = re.search(name + r"\[\d+\] = \{([^}]*)\}", SOURCE.read_text())[1]
    return [int(v) for v in re.findall(r"-?\d+", body)]


@pytest.mark.parametrize("name, fs, stop_from, floor", [
    ("hb_coef_96", 96000, 28000, -75),     # 24-28 kHz folds to 20-24 kHz at 48 kHz
    ("hb_coef_88", 88200, 24100, -75),     # 22.05-24.1 kHz folds to 20-22.05 kHz at 44.1 kHz
])
def test_halfband_filter_passband_and_stopband(name, fs, stop_from, floor):
    """The Q15 taps as hires.c uses them: centre 16384, symmetric odd taps at 1, 3, ..; unity DC gain."""
    taps = _coefficients(name)
    assert abs(16384 + 2 * sum(taps) - 32768) <= 2   # DC gain within 0.001 dB
    assert len(taps) <= 27                     # fits HB_NMAX (the T/C history and hb_cf)

    def gain(f):
        w = 2 * math.pi * f / fs
        return abs(16384 + sum(2 * c * math.cos(w * (2 * k + 1)) for k, c in enumerate(taps))) / 32768

    assert all(abs(20 * math.log10(gain(f))) < 0.01 for f in range(0, 20001, 250))
    assert all(20 * math.log10(max(gain(f), 1e-9)) < floor for f in range(stop_from, fs // 2 + 1, 100))


@needs_toolchain
def test_payload_routines_and_state():
    p = payloadbuild.build(["hires"], "cdj850")
    s = p.symbols
    for _, sym, _ in POOLS.values():
        assert payloadbuild.lookup(s, sym) and payloadbuild.lookup(s, payloadbuild.gate_name(sym))
    lo, hi = s["__bss_start"], s["__bss_end"]
    for name in ("hb_tl", "hb_tr", "hb_cl", "hb_cr", "hb_cf", "hires_diagnostics"):
        assert lo <= payloadbuild.lookup(s, name) < hi, name
    assert all(n <= payloadbuild.STACK_LIMIT for n in p.stack.values())


# --- the decimator on the SH-2A interpreter ---------------------------------------------------

PCM_RATE_STUBS = 0x0C0F9500          # c850_pcm_rate_init 0x0C0F95C0, c850_pcm_rate_copy 0x0C0F95E6: rts
PCM_RATIO = 0x0CE6D000               # C850_PCM_RATIO_IN/OUT live here
BLOCK, DST, FRAMES_OUT = 0x0C300000, 0x0C310000, 0x0C300F00
STACK = 0x0DF00800
# Odd sizes, chunk boundaries (512), a phase flip per odd block, and a re-init (0) mid-stream.
SIZES = [512, 1, 2, 3, 511, 0, 513, 7, 160, 1280, 5, 1025, 2]


def _reference(taps, frames, state):
    """The plain form of the filter (what hires.c computed before the MAC.W version): keeps
    the whole input in `state`, returns the outputs of the new frames as signed samples."""
    hist = 2 * len(taps) - 1
    out = []
    for f in frames:
        state["x"].append(f)
        if state["phase"]:
            x, p = state["x"], len(state["x"]) - 1
            for ch in (0, 1):
                at = lambda i: x[i][ch] if i >= 0 else 0
                c = p - hist
                acc = at(c) << 14
                for k, t in enumerate(taps):
                    acc += t * (at(c - 2 * k - 1) + at(c + 2 * k + 1))
                out.append(max(-32768, min(32767, (acc + (1 << 14)) >> 15)))
        state["phase"] ^= 1
    return out


@pytest.fixture(scope="module")
def payload():
    if not payloadbuild.have_toolchain():
        pytest.skip("sh-elf toolchain not installed")
    return payloadbuild.build(["hires"], "cdj850")


def _call(mem, payload, name, args):
    """Run a payload routine; the callee-saved registers, MACH and MACL must come back unchanged."""
    from sh2a import Sh2a
    cpu = Sh2a(mem)
    for i, a in enumerate(args):
        cpu.r[4 + i] = a
    cpu.r[15] = STACK
    for i in range(8, 15):
        cpu.r[i] = 0xA5000000 + i
    cpu.mach, cpu.macl = 0x1234, 0x5678
    cpu.run(payloadbuild.lookup(payload.symbols, name), Sh2a.RET, limit=10**8)
    assert cpu.r[15] == STACK and (cpu.mach, cpu.macl) == (0x1234, 0x5678)
    assert all(cpu.r[i] == 0xA5000000 + i for i in range(8, 15))
    return cpu.steps


@pytest.mark.parametrize("rate, name, budget", [
    (96000, "hb_coef_96", 70),       # instructions per input frame; the plain form took 194
    (88200, "hb_coef_88", 95),       # the plain form took 293
])
def test_decimator_matches_the_plain_filter(payload, rate, name, budget):
    """Bit-exact against the plain filter on full-scale random input (so outputs clip), across
    odd block sizes, chunk boundaries, phase carried between calls and a re-init; the cost of a
    1280-frame block stays within `budget` instructions per input frame."""
    import random
    from sh2a import Memory
    mem = Memory()
    mem.add(0x0DE00020, payload.blob)
    mem.add(PCM_RATE_STUBS, struct.pack(">HH", 0x000B, 0x0009) * 0x200)
    mem.add(BLOCK, bytes(0x10000))
    mem.add(0x0DF00000, bytes(0x1000))
    mem.add(PCM_RATIO, bytes(0x2000))
    diag = payloadbuild.lookup(payload.symbols, "hires_diagnostics")
    taps = _coefficients(name)
    rnd = random.Random(rate)
    _call(mem, payload, "hires_pcm_rate_init", [rate])
    state = {"x": [], "phase": 0}
    for frames in SIZES:
        if not frames:
            _call(mem, payload, "hires_pcm_rate_init", [rate])
            state = {"x": [], "phase": 0}
            continue
        data = [(rnd.choice((-32768, 32767, rnd.randint(-32768, 32767))),
                 rnd.choice((-32768, 32767, rnd.randint(-32768, 32767)))) for _ in range(frames)]
        mem.write(BLOCK, struct.pack(">%dh" % (2 * frames), *[v for f in data for v in f]))
        before = mem.u32(diag + 12)
        steps = _call(mem, payload, "hires_pcm_rate_copy", [BLOCK, DST, 2, 2 * frames, FRAMES_OUT])
        n = mem.u32(diag + 12) - before
        got = list(struct.unpack(">%dh" % (2 * n), mem.read(BLOCK, 4 * n)))
        assert got == _reference(taps, data, state), frames
        if frames == 1280:
            assert steps / frames < budget, steps / frames
