# SPDX-License-Identifier: GPL-2.0-or-later
"""wav_one_pass on the CDJ-850 MAIN 1.13: the USB WAV decoder in one pass.

* static: the EntryRedirect at wav_decode_block (0x0C058FF2), its 10 stock bytes, its one
  pc-relative load and the literal it keeps, no branch into the replaced bytes, the patch
  writes those 10 bytes (plus the loader and the payload), idempotence, outside the
  boot-critical closure, the payload's symbols, gate, moved entry and stack, and the mod
  together with wav_swap_half, flac and hires;
* the real code on the SH-2A interpreter: the stock wav_decode_block and the patched one
  (entered through the jump at 0x0C058FF2, the gate, the payload, the moved entry for the
  formats it leaves to stock), with only the USB read 0x0C0592A6 stubbed: 16/24-bit,
  mono/stereo, 640..1 frames, every source alignment, the end of the file, a failed read
  and the formats stock handles alone. Same result, count, file position and decoded bytes;
  nothing written past the block. Instruction and uncached-access counts against stock and
  wav_swap_half;
* live (QEMU, gdbstub): the wav_swap_half cases plus 96 and 88.2 kHz 24-bit WAVs with the
  hires mods, stock deck against one-pass deck: the decoded blocks are the file's samples
  and stock's, nothing is written past them, and the ring feeder blocks are identical.
"""
import os
import random
import struct
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
from emu import EMU  # noqa: E402
sys.path.insert(0, str(ROOT / "mods"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import c850loader as L  # noqa: E402
import modelfw  # noqa: E402
import patch_main  # noqa: E402
import payloadbuild  # noqa: E402
import sigpatch  # noqa: E402
import test_cdj850_wav_swap_half as W  # noqa: E402
from sh2a import Memory, Sh2a  # noqa: E402

MAIN = EMU / "extract" / "cdj850" / "main_unpacked.bin"
FLASH = EMU / "extract" / "cdj850" / "flash_cdj850.bin"
BASE = 0x0C000000
PATCH = modelfw.mod_patch("wav_one_pass", "cdj850")
NAMES = ["wav_one_pass"]
PS = patch_main.PATCH_SETS["cdj850"]

ENTRY, RESUME, AFTER_CALL, CALLER_BSR = 0x0C058FF2, 0x0C058FFC, 0x0C058CEE, 0x0C058CEA
FN_END = 0x0C059146                       # rts/n at 0x0C059144 is the function's last instruction
REC_LITERAL, REC_PTR, POS, HANDLE = 0x0C059210, 0x0C9CECA0, 0x0C9CED6C, 0x0C9CED1C
READ = 0x0C0592A6                         # usb read wrapper, stubbed on the interpreter
SWAP_SHLL = 0x0C0590EE                    # wav_swap_half's site
GATE_BYTES = (0x0C1E109A, 0x0C1E10AA)     # the CDJ-850 service-mode gate bytes
ENTRY_BYTES = bytes.fromhex("49f07ff8d78661726c53")
BUF, BUF_UNCACHED, BUFN = 0x0DFE0000, 0x2DFE0000, 0x4000
EOF = -107 & 0xFFFFFFFF
HIRES_NAMES = ["hires", "hires_rate_init", "hires_rate_copy", "hires_wav_tags", "hires_aiff_tags"]

needs_main = pytest.mark.skipif(not MAIN.is_file(), reason="extract/cdj850/main_unpacked.bin is not present (needs CDJ_EMULATOR)")
needs_toolchain = pytest.mark.skipif(not payloadbuild.have_toolchain(), reason="sh-elf toolchain not installed")


def u32(data, off):
    return struct.unpack_from(">I", data, off)[0]


def sentinel():
    return bytes((i * 37 + 11) & 0xFF for i in range(BUFN))


# ---- static ----

def test_registry_and_mod_conf():
    assert list(PATCH.MODS) == NAMES
    e = PATCH.MODS["wav_one_pass"]
    assert isinstance(e, sigpatch.EntryRedirect) and e.fw_versions == ("1.13",) and e.target == "main"
    assert e.old == ENTRY_BYTES and e.pcrel == ((2, REC_PTR),)
    assert sigpatch.payload_symbol(e) == "wav_one_pass_decode_block"
    assert sigpatch.stock_symbol(e) == "wav_one_pass_stock"
    assert PS.entries["wav_one_pass"] is e
    conf = (ROOT / "mods" / "wav_one_pass" / "mod.conf").read_text()
    assert "MOD_ENV=CDJ_MAIN_WAV_ONE_PASS\n" in conf and "MOD_DEFAULT=off\n" in conf
    assert "MOD_MODELS=cdj850\n" in conf and "MOD_DESCRIPTION=" in conf
    assert patch_main.with_loader(NAMES, "cdj850") == NAMES + ["loader"]
    assert patch_main.payload_folders(NAMES, "cdj850") == ["wav_one_pass"]


def test_entry_jump_is_ten_bytes_at_the_unaligned_entry():
    # mov.l @(1,pc),r0 (the literal at 0x0C058FF8 = (0x0C058FF2 & ~3) + 4 + 4); jmp @r0; nop; .long
    assert sigpatch.entry_jump(ENTRY, 0x0DE01234) == bytes.fromhex("d001402b00090de01234")


@needs_main
def test_stock_entry_bytes_literal_and_callers():
    stock = MAIN.read_bytes()
    img = sigpatch.Image(PS.profile, stock)
    e = PATCH.MODS["wav_one_pass"]
    assert sigpatch.anchor_offset(img, e.anchor) == ENTRY - BASE
    assert stock[ENTRY - BASE:RESUME - BASE] == ENTRY_BYTES
    # movmu.l r9,@-r15; add #-8,r15; mov.l @(0x0C059210),r7; mov.l @r7,r1; mov r5,r12
    assert (((ENTRY + 4) & ~3) + 4 + 0x86 * 4) == REC_LITERAL and u32(stock, REC_LITERAL - BASE) == REC_PTR
    assert sigpatch.entry_pcrel(img, e, ENTRY - BASE) == {2}
    # what follows writes r0 before reading it (the moved entry jumps through r0) and r2
    assert stock[RESUME - BASE:RESUME - BASE + 12] == bytes.fromhex("6a43e900301183a262125514")
    # the only call: bsr at 0x0C058CEA in usb_decoder_read; no word anywhere holds an address in
    # the replaced bytes, and no branch in MAIN lands inside them
    calls, inside = [], []
    for off in range(0, len(stock) - 1, 2):
        op = struct.unpack_from(">H", stock, off)[0]
        pc = BASE + off
        if op >> 12 in (0xA, 0xB):
            disp = op & 0xFFF
            target = pc + 4 + (disp - 0x1000 if disp & 0x800 else disp) * 2
        elif op & 0xF900 == 0x8900:
            disp = op & 0xFF
            target = pc + 4 + (disp - 0x100 if disp & 0x80 else disp) * 2
        else:
            continue
        if target == ENTRY:
            calls.append((pc, op >> 12))
        if ENTRY < target < RESUME:
            inside.append(pc)
    assert calls == [(CALLER_BSR, 0xB)], [(hex(a), k) for a, k in calls]
    assert inside == [], [hex(a) for a in inside]
    words = [off for off in range(0, len(stock) - 3, 2) if ENTRY <= u32(stock, off) < RESUME]
    assert words == []
    # the stock literal pool behind the function is read, never written by the patch
    reads = sigpatch.literal_pool_reads(img)
    assert sorted(img.addr_of(i) for i, lit, w in reads if lit == REC_LITERAL - BASE and w == 4) == \
        [0x0C058F7C, 0x0C058FF6, 0x0C059038, 0x0C059162, 0x0C0591A6]


def test_entry_redirect_checks_the_pcrel_literal():
    e = PATCH.MODS["wav_one_pass"]
    profile = PS.profile._replace(loadtab_n=0, flash_base=BASE, gate=())
    syms = {"_wav_one_pass_decode_block": 0x0DE00100, "_wav_one_pass_stock": 0x0DE00200}

    def image(literal):
        img = bytearray(0x400)
        img[0x102:0x10C] = ENTRY_BYTES                               # entry at BASE + 0x102, unaligned
        img[0x10C:0x118] = struct.pack(">6H", *e.anchor.sig)
        lit = ((0x102 + 4) & ~3) + 4 + 0x86 * 4                     # the mov.l is at 0x106
        img[lit:lit + 4] = struct.pack(">I", literal)
        return bytes(img)
    for literal, want in ((REC_PTR, "applied"), (REC_PTR + 4, "skipped")):
        report = {}
        out = sigpatch.patch_entries(profile, image(literal), {"x": e}, ["x"], syms, "t", report, {})
        assert report["x"][0] == want, report
        if want == "applied":
            assert out[0x102:0x10C] == sigpatch.entry_jump(BASE + 0x102, 0x0DE00100)
        else:
            assert "holds" in report["x"][1]
    report = {}                                                      # without pcrel: refused as before
    sigpatch.patch_entries(profile, image(REC_PTR), {"x": e._replace(pcrel=())}, ["x"], syms, "t", report, {})
    assert report["x"][0] == "skipped" and "cannot run elsewhere" in report["x"][1]


@pytest.fixture(scope="module")
def patched():
    if not MAIN.is_file() or not payloadbuild.have_toolchain():
        pytest.skip("needs extract/cdj850/main_unpacked.bin and the sh-elf toolchain")
    stock = MAIN.read_bytes()
    report, spans = {}, {}
    out = patch_main.patch(stock, NAMES, "cdj850", report, spans)
    assert {n: s for n, (s, _) in report.items()} == {"wav_one_pass": "applied", "loader": "applied"}
    return stock, out, spans, payloadbuild.build(NAMES, "cdj850")


def _lookup(p, name):
    a = payloadbuild.lookup(p.symbols, name)
    assert a, name
    return a


def test_patch_writes_only_the_entry_and_is_idempotent(patched):
    stock, out, spans, p = patched
    gate = _lookup(p, payloadbuild.gate_name("wav_one_pass_decode_block"))
    assert out[ENTRY - BASE:RESUME - BASE] == sigpatch.entry_jump(ENTRY, gate)
    assert spans["wav_one_pass"] == [(ENTRY - BASE, 10, "site")]
    assert L.installed(out) == p.blob
    diff = [a for a in range(0x0C000100, L.BLOB_ADDR) if stock[a - BASE] != out[a - BASE]]
    assert diff and all(ENTRY <= a < RESUME for a in diff), [hex(a) for a in diff]
    assert out[REC_LITERAL - BASE:REC_LITERAL - BASE + 4] == stock[REC_LITERAL - BASE:REC_LITERAL - BASE + 4]
    report = {}
    assert patch_main.patch(out, NAMES, "cdj850", report) == out
    assert report["wav_one_pass"][0] == "present"


@needs_main
def test_boot_critical_closure_holds_no_written_byte():
    import bootcrit
    closure = bootcrit.closure(MAIN.read_bytes(), BASE, byteorder=">")
    assert not closure.hit(ENTRY - BASE, RESUME - BASE)


def test_payload_symbols_moved_entry_and_stack(patched):
    _, _, _, p = patched
    for name in ("wav_one_pass_decode_block", "wav_one_pass_stock", "wav_one_pass_diagnostics",
                 payloadbuild.gate_name("wav_one_pass_decode_block"),
                 "wav1_s16_w", "wav1_s16_h", "wav1_m16_h", "wav1_s16_b", "wav1_m16_b", "wav1_s24", "wav1_m24"):
        _lookup(p, name)
    diag = _lookup(p, "wav_one_pass_diagnostics")
    assert p.symbols["__bss_start"] <= diag < p.symbols["__bss_end"]
    moved = _lookup(p, "wav_one_pass_stock") - L.PAYLOAD
    # the 10 entry bytes with the pc-relative load re-targeted at a literal of its own, then a
    # jump to 0x0C058FFC through r0
    code = p.blob[moved:moved + 16]
    assert code[0:4] == ENTRY_BYTES[0:4] and code[6:10] == ENTRY_BYTES[6:10]
    op = struct.unpack_from(">H", code, 4)[0]
    assert op & 0xFF00 == 0xD700                                     # mov.l @(disp,pc),r7
    lit = ((L.PAYLOAD + moved + 4) & ~3) + 4 + (op & 0xFF) * 4
    assert u32(p.blob, lit - L.PAYLOAD) == REC_PTR
    op = struct.unpack_from(">H", code, 10)[0]
    assert op & 0xFF00 == 0xD000 and struct.unpack_from(">2H", code, 12) == (0x402B, 0x0009)
    lit = ((L.PAYLOAD + moved + 10) & ~3) + 4 + (op & 0xFF) * 4
    assert u32(p.blob, lit - L.PAYLOAD) == RESUME
    assert all(n <= payloadbuild.STACK_LIMIT for n in p.stack.values()), p.stack
    assert p.stack["wav_one_pass:wav_one_pass_decode_block"] <= 64


@needs_toolchain
@needs_main
def test_together_with_wav_swap_half_flac_and_hires():
    stock = MAIN.read_bytes()
    flac = list(modelfw.mod_patch("flac", "cdj850").MODS)
    names = NAMES + ["wav_swap_half"] + flac + HIRES_NAMES
    report, spans = {}, {}
    out = patch_main.patch(stock, names, "cdj850", report, spans)
    assert all(report[n][0] == "applied" for n in names + ["loader"]), report
    p = payloadbuild.build(patch_main.payload_folders(names, "cdj850"), "cdj850")
    gate = _lookup(p, payloadbuild.gate_name("wav_one_pass_decode_block"))
    assert out[ENTRY - BASE:RESUME - BASE] == sigpatch.entry_jump(ENTRY, gate)
    assert out[SWAP_SHLL - BASE:SWAP_SHLL - BASE + 2] == b"\x00\x09"
    # no two mods write the same byte, and no other mod writes wav_decode_block or its pool
    owned = {}
    for name, ss in spans.items():
        for off, size, _ in ss:
            for a in range(off, off + size):
                assert a not in owned, (name, owned.get(a), hex(BASE + a))
                owned[a] = name
    assert {owned[a] for a in owned if ENTRY - BASE <= a < 0x0C059348 - BASE} == {"wav_one_pass", "wav_swap_half"}
    assert {owned[a] for a in owned if ENTRY - BASE <= a < RESUME - BASE} == {"wav_one_pass"}
    # each order of the two gives the same image
    assert patch_main.patch(stock, ["wav_swap_half", "wav_one_pass"], "cdj850") == \
        patch_main.patch(stock, ["wav_one_pass", "wav_swap_half"], "cdj850")


# ---- interpreter: the stock function against the patched one ----

REC, SRC_BASE, STACK = 0x0C3F0000, 0x0C3F1000, 0x0DF00800
DATA_START = 0x1000                      # rec+0: the data chunk's file offset


class Counting(Sh2a):
    """Sh2a that counts loads and stores through the uncached alias (0x2xxxxxxx) and, like the
    SH-2A, refuses a halfword or word access that is not naturally aligned (address error)."""

    def __init__(self, mem):
        super().__init__(mem)
        self.uc_loads = self.uc_stores = 0

    def load(self, addr, size):
        assert addr % size == 0, "address error: %d-byte load at %#x" % (size, addr)
        if addr >> 28 == 2:
            self.uc_loads += 1
        return super().load(addr, size)

    def store(self, addr, value, size):
        assert addr % size == 0, "address error: %d-byte store at %#x" % (size, addr)
        if addr >> 28 == 2:
            self.uc_stores += 1
        super().store(addr, value, size)


def _image(data, read_ok=True, gate=0):
    """The image with the USB read stubbed: *r7 = the source (literal), return r6 (the bytes asked
    for); or, read_ok False, a failed read: return 0 and leave *r7 alone. `gate`: the first
    service-mode gate byte (0: normal operation)."""
    img = bytearray(data)
    off = READ - BASE
    if read_ok:
        # mov.l @(lit),r0; mov.l r0,@r7; rts; mov r6,r0; nop; .long src (at 0x0C0592B0)
        img[off:off + 10] = struct.pack(">5H", 0xD002, 0x2702, 0x000B, 0x6063, 0x0009)
    else:
        img[off:off + 4] = struct.pack(">2H", 0x000B, 0xE000)       # rts; mov #0,r0
    for g in GATE_BYTES:
        img[g - BASE] = 0                                            # not in a service mode
    img[GATE_BYTES[0] - BASE] = gate
    return img


def _run(image, payload, bits, channels, frames, align=0, pos=None, end_bytes=None, read_ok=True,
         raw=None, gate=0):
    """Run wav_decode_block once from 0x0C058FF2 to its return. Returns a dict of the result,
    *count, the file position, the destination buffer, the counts and the source."""
    img = _image(image, read_ok, gate)
    src = SRC_BASE + 0x40 + align
    struct.pack_into(">I", img, 0x0C0592B0 - BASE, src)
    mem = Memory()
    mem.add(0x0C9CE000, bytes(0x2000))                               # the decoder's globals
    mem.add(REC, bytes(0x1000))                                      # the track record
    mem.add(SRC_BASE, raw if raw is not None else bytes(0x8000))     # the reader's window
    mem.add(BASE, bytes(img))
    if payload is not None:
        mem.add(L.PAYLOAD, payload)
    mem.add(STACK - 0x800, bytes(0x1000))
    mem.add(BUF_UNCACHED, sentinel())
    size = 0x100000 if end_bytes is None else end_bytes
    pos = DATA_START if pos is None else pos
    mem.put32(REC_PTR, REC)
    mem.put32(POS, pos)
    mem.put32(HANDLE, 0x0C0FFEE0)
    mem.put32(REC + 0, DATA_START)
    mem.put32(REC + 16, size)
    mem.write(REC + 85, bytes([bits]))
    mem.write(REC + 930, bytes([channels << 1 | 1]))                 # bit 0 is not the channel count
    count = STACK + 0x200
    mem.put32(count, frames)
    cpu = Counting(mem)
    cpu.r[4], cpu.r[5], cpu.r[15] = BUF_UNCACHED, count, STACK
    for i in range(8, 15):
        cpu.r[i] = 0xA5000000 + i
    cpu.mach, cpu.macl = 0x1234, 0x5678
    cpu.run(ENTRY, Sh2a.RET, limit=10 ** 6)
    assert cpu.r[15] == STACK and (cpu.mach, cpu.macl) == (0x1234, 0x5678)
    assert all(cpu.r[i] == 0xA5000000 + i for i in range(8, 15))
    return dict(ret=cpu.r[0], count=mem.u32(count), pos=mem.u32(POS), buf=mem.read(BUF_UNCACHED, BUFN),
                steps=cpu.steps, uc_loads=cpu.uc_loads, uc_stores=cpu.uc_stores,
                src=mem.read(src, 0x7000), mem=mem)


def _reference(src, got, bits, channels):
    """frames * 4 bytes of big-endian 16-bit stereo from `got` source bytes."""
    width = bits // 8
    frames = got * 16 // (2 * channels * bits)
    out = bytearray()
    for f in range(frames):
        for c in (0, 1):
            s = (f * channels + (c if channels == 2 else 0)) * width
            out += bytes([src[s + width - 1], src[s + width - 2]])
    return bytes(out)


@pytest.fixture(scope="module")
def images():
    """{'stock', 'half', 'one', 'both'}: (image, payload blob or None)."""
    if not MAIN.is_file() or not payloadbuild.have_toolchain():
        pytest.skip("needs extract/cdj850/main_unpacked.bin and the sh-elf toolchain")
    stock = MAIN.read_bytes()
    one = patch_main.patch(stock, NAMES, "cdj850", {})
    both = patch_main.patch(stock, NAMES + ["wav_swap_half"], "cdj850", {})
    return {"stock": (stock, None), "half": (patch_main.patch(stock, ["wav_swap_half"], "cdj850", {}), None),
            "one": (one, L.installed(one)), "both": (both, L.installed(both))}


def _raw(seed):
    rng = random.Random(seed)
    return bytes(rng.randrange(256) for _ in range(0x8000))


FORMATS = [(16, 2), (16, 1), (24, 2), (24, 1)]


def _stock_defined(bits, channels, align):
    # stock reads 16-bit mono with mov.w: an odd source is an address error (on the deck and in
    # Counting); everything else stock reads by bytes or by memcpy
    return not (bits == 16 and channels == 1 and align & 1)


@pytest.mark.parametrize("bits, channels", FORMATS, ids=["16s", "16m", "24s", "24m"])
@pytest.mark.parametrize("frames", [640, 320, 319, 160, 100, 7, 1])
@pytest.mark.parametrize("align", [0, 1, 2, 3])
def test_one_pass_equals_stock(images, bits, channels, frames, align):
    raw = _raw(bits * 1000 + channels * 100 + frames + align)
    one = _run(*images["one"], bits, channels, frames, align, raw=raw)
    n = frames * channels * bits // 8
    want = _reference(one["src"], n, bits, channels)
    assert (one["ret"], one["count"], one["pos"]) == (0, frames * 2, DATA_START + n)
    assert one["buf"][:frames * 4] == want
    assert one["buf"][frames * 4:] == sentinel()[frames * 4:]               # nothing past the block
    assert one["uc_loads"] == 0 and one["uc_stores"] == frames              # one store per frame
    if _stock_defined(bits, channels, align):
        for ref in ("stock", "half", "both"):
            st = _run(*images[ref], bits, channels, frames, align, raw=raw)
            assert (st["ret"], st["count"], st["pos"]) == (one["ret"], one["count"], one["pos"]), ref
            assert st["buf"][:frames * 4] == want, ref


def test_stock_16bit_mono_faults_on_an_odd_source(images):
    """Why test_one_pass_equals_stock skips stock for 16-bit mono at an odd source: stock's
    mov.w @r5 would be an address error. The one pass reads bytes there."""
    with pytest.raises(AssertionError, match="address error: 2-byte load"):
        _run(*images["stock"], 16, 1, 320, 1, raw=_raw(3))


@pytest.mark.parametrize("bits, channels", FORMATS, ids=["16s", "16m", "24s", "24m"])
@pytest.mark.parametrize("left", ["short", "one_byte", "zero", "past"])
def test_end_of_file(images, bits, channels, left):
    """The last block (what is left is not a frame multiple), one byte left, pos == end, pos > end."""
    frame = channels * bits // 8
    if left == "short":
        pos, size, read_ok = DATA_START + 5 * frame, 5 * frame + 3 * frame + frame - 1, True   # 3 frames + 1 short
    elif left == "one_byte":
        pos, size, read_ok = DATA_START, 1, True
    elif left == "zero":
        pos, size, read_ok = DATA_START + 100, 100, True                    # pos == end
    else:
        pos, size, read_ok = DATA_START + 101, 100, True                    # pos > end
    raw = _raw(bits + channels + len(left))
    res = {k: _run(*images[k], bits, channels, 320, 0, pos=pos, end_bytes=size, read_ok=read_ok, raw=raw)
           for k in ("stock", "one", "half")}
    one, st = res["one"], res["stock"]
    for k in ("half",):
        assert (res[k]["ret"], res[k]["count"], res[k]["pos"]) == (st["ret"], st["count"], st["pos"])
    assert (one["ret"], one["count"], one["pos"]) == (st["ret"], st["count"], st["pos"])
    assert one["ret"] == EOF
    nbytes = one["count"] * 2
    assert one["buf"][:nbytes] == st["buf"][:nbytes] == res["half"]["buf"][:nbytes]
    assert one["buf"][nbytes:] == sentinel()[nbytes:]
    if left == "short":
        left_bytes = DATA_START + size - pos
        assert one["count"] == 2 * (left_bytes // frame) == 6 and one["pos"] == pos + left_bytes + 1
    elif left == "past":
        assert one["count"] == 0 and one["pos"] == pos and st["buf"] == sentinel()   # nothing read or written
    else:
        assert one["count"] == 0


@pytest.mark.parametrize("bits, channels", FORMATS, ids=["16s", "16m", "24s", "24m"])
def test_failed_read(images, bits, channels):
    res = {k: _run(*images[k], bits, channels, 320, 0, read_ok=False) for k in ("stock", "one")}
    assert (res["one"]["ret"], res["one"]["count"], res["one"]["pos"]) == \
        (res["stock"]["ret"], res["stock"]["count"], res["stock"]["pos"]) == (0, 0, DATA_START)
    assert res["one"]["buf"] == sentinel()


@pytest.mark.parametrize("bits, channels", [(8, 2), (8, 1), (32, 2), (16, 3), (24, 6), (16, 0), (0, 2), (12, 2)])
def test_other_formats_run_stock(images, bits, channels):
    """Formats the payload leaves alone go through the moved entry: the whole stock function,
    with identical results and buffer (wav_swap_half's limit where it is applied)."""
    raw = _raw(bits * 7 + channels)
    for ref, mine in (("stock", "one"), ("half", "both")):
        st = _run(*images[ref], bits, channels, 320, 0, raw=raw)
        one = _run(*images[mine], bits, channels, 320, 0, raw=raw)
        for k in ("ret", "count", "pos", "buf", "uc_loads", "uc_stores"):
            assert one[k] == st[k], (ref, k)
        diag = _lookup_blob(images[mine][1], "wav_one_pass_diagnostics")
        assert one["mem"].u32(diag) == 0 and one["mem"].u32(diag + 4) == 1          # one stock call
    if channels == 0 or bits == 0:
        assert st["ret"] == (-105 & 0xFFFFFFFF) and st["count"] == 0


_SYMS = {}


def _lookup_blob(blob, name):
    """A symbol of the payload a patched image installs (the build of the same mod set)."""
    if blob not in _SYMS:
        for mods in (["wav_one_pass"], ["wav_one_pass", "wav_swap_half"]):
            p = payloadbuild.build(patch_main.payload_folders(mods, "cdj850"), "cdj850")
            _SYMS[p.blob] = p.symbols
    return payloadbuild.lookup(_SYMS[blob], name)


def test_diagnostics_count_converted_blocks(images):
    one = _run(*images["one"], 16, 2, 320, 0, raw=_raw(1))
    diag = _lookup_blob(images["one"][1], "wav_one_pass_diagnostics")
    assert (one["mem"].u32(diag), one["mem"].u32(diag + 4)) == (1, 0)


def test_service_mode_runs_stock(images):
    """With a service-mode gate byte set, the gate sends the call to the moved entry (stock)."""
    raw = _raw(5)
    st = _run(*images["stock"], 16, 2, 320, 0, raw=raw, gate=1)
    one = _run(*images["one"], 16, 2, 320, 0, raw=raw, gate=1)
    for k in ("ret", "count", "pos", "buf", "uc_loads", "uc_stores"):
        assert one[k] == st[k], k
    diag = _lookup_blob(images["one"][1], "wav_one_pass_diagnostics")
    assert (one["mem"].u32(diag), one["mem"].u32(diag + 4)) == (0, 0)        # the payload never ran


# instructions per 320-frame block (whole function, entry to return, the read stubbed: 5
# instructions) and uncached accesses; one pass: one store per frame and no uncached load
BUDGET = {(16, 2): 8, (16, 1): 8, (24, 2): 14, (24, 1): 10}         # instructions per frame


@pytest.mark.parametrize("bits, channels", FORMATS, ids=["16s", "16m", "24s", "24m"])
def test_cost_against_stock_and_wav_swap_half(images, bits, channels, capsys):
    rows = []
    for frames in (320, 160, 640):
        raw = _raw(frames)
        r = {k: _run(*images[k], bits, channels, frames, 0, raw=raw) for k in ("stock", "half", "one")}
        rows.append((frames, r))
        one = r["one"]
        assert one["uc_loads"] == 0 and one["uc_stores"] == frames
        assert one["steps"] <= BUDGET[(bits, channels)] * frames + 200, one["steps"]
        assert one["steps"] < r["half"]["steps"] < r["stock"]["steps"]
        assert r["half"]["uc_loads"] + r["half"]["uc_stores"] < r["stock"]["uc_loads"] + r["stock"]["uc_stores"]
    with capsys.disabled():
        for frames, r in rows:
            print("\nCOST %d-bit %s %4d frames: " % (bits, "stereo" if channels == 2 else "mono", frames)
                  + "  ".join("%s %6d instr %5d uc-ld %5d uc-st" % (k, r[k]["steps"], r[k]["uc_loads"], r[k]["uc_stores"])
                              for k in ("stock", "half", "one")))


# ---- live ----

# (label, channels, bytes per sample, rate, container): wav_swap_half's six, plus hi-res WAVs
# loaded from a folder with the hires mods on both decks
HIRES_CASES = [("24s96", 2, 3, 96000, "hires"), ("24s88", 2, 3, 88200, "hires")]
CASES = W.CASES + HIRES_CASES
BLOCKS = 6
FOLDER_SCRIPT = "6000:usb:200,9000:enter:200,11500:enter:200"


def _build(work, case):
    label, ch, sw, rate, codec = case
    if codec != "hires":
        return W._build_stick(work, case)
    work.mkdir(parents=True, exist_ok=True)
    music = work / "music"
    music.mkdir(exist_ok=True)
    raw = W.make_pcm(ch, sw, rate, 12)
    W._write_wav(music / "Track.wav", raw, ch, sw, rate)
    image = work / (label + ".img")
    subprocess.run([sys.executable, str(EMU / "scripts" / "media" / "make_usb_image.py"), str(music),
                    str(image), "32"], check=True, timeout=300)
    return image, raw


def _probe(image, flash, folder, diag=None):
    """Decode BLOCKS blocks of the first track under the gdbstub. Per block: the frames asked
    for, the result, *count and the whole decode buffer at the return into usb_decoder_read
    (pre-filled with a sentinel at the entry), and the feeder block pcm_ring_write receives."""
    sys.path.insert(0, str(EMU / "scripts" / "debug"))
    import time
    import cdj850_trace as tr
    port = W._free_port()
    fill = sentinel()
    bps = (ENTRY, AFTER_CALL, W.RINGW)
    blocks, cur = [], None
    script = (FOLDER_SCRIPT if folder else tr.LOAD_SCRIPT) + ",16000:play:400"
    with tr.Deck(image, script=script, flash=flash, gdb_port=port) as d:
        g = tr.Gdb(port)
        for a in bps:
            assert g.cmd("Z0,%x,2" % a) == "OK"
        g._send("c")
        t0 = time.monotonic()
        while len(blocks) < BLOCKS and time.monotonic() - t0 < 900:
            g._recv(300)
            regs = g.regs()
            pc = regs["pc"]
            if pc == ENTRY:
                for o in range(0, BUFN, 2048):
                    assert g.cmd("M%x,%x:%s" % (BUF + o, 2048, fill[o:o + 2048].hex())) == "OK"
                cur = {"asked": struct.unpack(">I", g.mem(regs["r5"], 4))[0], "count_at": regs["r5"],
                       "dst": regs["r4"]}
            elif cur is not None and pc == AFTER_CALL:
                cur["ret"] = regs["r0"]
                cur["count"] = struct.unpack(">I", g.mem(cur["count_at"], 4))[0]
                cur["buf"] = d.dump(BUF, BUFN)
            elif cur is not None and pc == W.RINGW and "buf" in cur:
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
        counts = struct.unpack(">2I", g.mem(diag, 8)) if diag else None
        for a in bps:
            g.cmd("z0,%x,2" % a)
    assert len(blocks) == BLOCKS, "only %d blocks decoded" % len(blocks)
    return blocks, counts


@pytest.fixture(scope="module")
def live_flashes(tmp_path_factory):
    """(stock flash, one-pass flash, payload symbols) per container."""
    tmp = tmp_path_factory.mktemp("w1p")
    made = {}

    def get(tag):
        if tag not in made:
            mods = {"flac": list(modelfw.mod_patch("flac", "cdj850").MODS), "hires": HIRES_NAMES}.get(tag, [])
            stock = tmp / ("stock-%s.bin" % tag)
            one = tmp / ("one-%s.bin" % tag)
            stock.write_bytes(patch_main.patch_flash(FLASH.read_bytes(), mods, "cdj850") if mods else FLASH.read_bytes())
            one.write_bytes(patch_main.patch_flash(FLASH.read_bytes(), mods + NAMES, "cdj850"))
            p = payloadbuild.build(patch_main.payload_folders(mods + NAMES, "cdj850"), "cdj850")
            made[tag] = (stock, one, p.symbols)
        return made[tag]

    return get


@pytest.mark.skipif(not FLASH.is_file(), reason="extract/cdj850/flash_cdj850.bin is not present (needs CDJ_EMULATOR)")
@pytest.mark.skipif(not (EMU / "tools" / "baken" / "baken").is_file(), reason="tools/baken/baken is not present (needs CDJ_EMULATOR)")
@pytest.mark.skipif(not payloadbuild.have_toolchain(), reason="sh-elf toolchain not installed")
@pytest.mark.parametrize("case", CASES, ids=[c[0] for c in CASES])
def test_live_one_pass_decodes_what_stock_decodes(case, live_flashes, tmp_path):
    if os.name == "nt":
        pytest.skip("QMP socket descriptor inheritance requires POSIX")
    label, channels, width, rate, codec = case
    if codec == "flac" and subprocess.run(["which", "flac"], capture_output=True).returncode:
        pytest.skip("the FLAC case needs the flac encoder")
    image, raw = _build(tmp_path / "build", case)
    stream = W._decoded_stream(raw, channels, width)
    stock_flash, one_flash, syms = live_flashes(codec if codec in ("flac", "hires") else "wav")
    folder = codec in ("flac", "hires")
    stock, _ = _probe(image, stock_flash, folder)
    one, counts = _probe(image, one_flash, folder, payloadbuild.lookup(syms, "wav_one_pass_diagnostics"))
    fill = sentinel()
    per_block = {44100: 320, 48000: 160, 96000: 320, 88200: 640}[rate]
    for name, blocks in (("stock", stock), ("one", one)):
        assert all(b["dst"] == BUF_UNCACHED and b["ret"] == 0 for b in blocks), name
        assert [b["asked"] for b in blocks] == [per_block] * BLOCKS, name
        assert [b["count"] for b in blocks] == [2 * per_block] * BLOCKS, name
        n = 4 * per_block
        # the decode is the file's own samples, block after block from the first one
        assert [stream.find(b["buf"][:n]) for b in blocks] == [k * n for k in range(BLOCKS)], name
    for st, b in zip(stock, one):
        n = st["count"] * 2
        assert b["buf"][:n] == st["buf"][:n]                                # the same decoded PCM
        assert b["buf"][n:] == fill[n:]                                     # nothing past the block
        assert st["buf"][n:2 * n] != fill[n:2 * n]                          # stock swapped stale bytes there
        assert b["feeder"] == st["feeder"] and b["feeder_frames"] == st["feeder_frames"]
        if rate == 44100:                                                   # no resampling: the feeder is the PCM
            assert b["feeder"] == b["buf"][:n]
    # the payload converted the blocks (the deck may decode a few more before the probe stops)
    assert counts is not None and counts[0] >= BLOCKS and counts[1] == 0, counts
