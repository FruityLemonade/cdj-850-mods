# SPDX-License-Identifier: GPL-2.0-or-later
"""panel_probe on the CDJ-850 MAIN 1.13: the panel glass test.

* static: the three patches apply to stock MAIN, alone and next to waveform (shared pool word);
* interpreter: nothing is written while off; the burst of every step is well formed and carries the
  values the README lists; the keys, auto-run and every way out (BACK, combo, time-out);
* live (QEMU): boots to the idle display with stock bursts, armed it steps, and after BACK the
  bursts are stock again.
"""
import json
import os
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

import patch_main  # noqa: E402
import payloadbuild  # noqa: E402
from sh2a import Memory, Sh2a  # noqa: E402
from test_cdj850_hot_cues import _stub  # noqa: E402

MAIN = EMU / "extract" / "cdj850" / "main_unpacked.bin"
FLASH = EMU / "extract" / "cdj850" / "flash_cdj850.bin"
MODS = ["panel_probe", "panel_probe_keys", "panel_probe_tx"]
BASE = 0x0C000000
TX, TX_LAST = 0x0C9D07D0, 0x0C9D0AC0
BPM = 0x0C9D0AE0
K0, TICK, D154 = 0x0CE6CA08, 0x0CE49F54, 0x0CE6D154
BEAT_SELECT, TRACK_NEXT, TRACK_PREV = 0x0040, 0x0008, 0x0004       # K0
TAG_TRACK, BACK = 0x8000, 0x0008                                    # K1
CALL_NEXT, CALL_PREV, MEMORY = 0x0200, 0x0100, 0x0800               # K2

needs_toolchain = pytest.mark.skipif(not payloadbuild.have_toolchain(), reason="sh-elf toolchain not installed")
needs_main = pytest.mark.skipif(not MAIN.is_file(), reason="extract/cdj850/main_unpacked.bin is not present (needs CDJ_EMULATOR)")


@needs_main
@needs_toolchain
@pytest.mark.parametrize("extra", [[], ["waveform", "waveform_center_marker"]])
def test_patches_apply(extra):
    report = {}
    out = patch_main.patch(MAIN.read_bytes(), MODS + extra, "cdj850", report)
    assert {n: report[n][0] for n in MODS + extra} == {n: "applied" for n in MODS + extra}, report
    p = payloadbuild.build(["panel_probe"] + (["waveform"] if extra else []), "cdj850")
    for pool, name in ((0x0C0ED038, "c850_ui_keys"), (0x0C064DDC, "c850_ui_tx_saved_cues")):
        gate = payloadbuild.lookup(p.symbols, payloadbuild.gate_name(name))
        assert struct.unpack_from(">I", out, pool - BASE)[0] == gate


class Deck:
    def __init__(self):
        self.p = payloadbuild.build(["panel_probe"], "cdj850")
        self.mem = m = Memory()
        m.add(0x0DE00020, self.p.blob)
        m.add(0x0DDFE000, bytes(0x2000))
        m.add(0x0C9D07D0, bytes(0xB00))
        m.add(K0, bytes(6))
        m.add(TICK, bytes(4))
        m.add(0x0CE6D140, bytes(0x20))
        _stub(m, 0x0C0DD492, "rts\nmov #0x55,r0\n")
        _stub(m, 0x0C0664A8, "rts\nmov #0x66,r0\n")
        self.stock(1)

    def stock(self, seq):
        """What the stock builders leave before the hook: a two-frame burst."""
        self.mem.write(TX, bytes([0x80, seq, 8]) + bytes(13) + bytes([0x81]) + b"stock".ljust(15, b"\0"))
        self.mem.put32(TX_LAST, 1)

    def call(self, name):
        cpu = Sh2a(self.mem)
        cpu.r[15] = 0x0DDFFF00
        cpu.run(payloadbuild.lookup(self.p.symbols, name), Sh2a.RET)
        return cpu.r[0]

    def keys(self, k0=0, k1=0, k2=0):
        self.mem.write(K0, struct.pack(">HHH", k0, k1, k2))
        assert self.call("c850_ui_keys") == 0x55
        return struct.unpack(">HHH", self.mem.read(K0, 6))

    def tap(self, **k):
        seen = self.keys(**k)
        self.keys()
        return seen

    def arm(self):
        self.keys(k0=BEAT_SELECT)
        seen = self.keys(k0=BEAT_SELECT, k1=TAG_TRACK)
        self.keys()
        return seen

    def on(self):
        return self.mem.read(payloadbuild.lookup(self.p.symbols, "panel_probe_on"), 1)[0]

    def tick(self, ms):
        self.mem.put32(TICK, self.mem.u32(TICK) + ms)
        self.call("panel_probe_stage")

    def burst(self, seq=1):
        self.stock(seq)
        assert self.call("c850_ui_tx_saved_cues") == 0x66
        n = self.mem.u32(TX_LAST) + 1
        assert n < 0x2F
        return [self.mem.read(TX + 16 * f, 16) for f in range(n)]

    def step(self):
        """(number, header, rows, strip levels, 0x70 byte 2) of the current step.
        self.extra: the frames after the known ones."""
        self.tick(0)
        fr = self.burst()
        head, chunks = fr[0], fr[0][12]
        known = chunks + 10
        self.extra = fr[known:]
        assert [f[0] for f in fr[:known]] == [0x80 + i for i in range(chunks + 1)] + list(range(0x70, 0x78)) + [0x60]
        text, rows = b"".join(f[1:15] for f in fr[1:chunks + 1]), []
        for r in range(3):
            assert text[0] == r + 1
            rows.append((text[:4], text[5:5 + text[4]]))
            text = text[5 + text[4]:]
        assert not any(text) and len(text) < 14
        wave = fr[chunks + 1:chunks + 9]
        strip = (wave[0][3:15] + b"".join(w[1:15] for w in wave[1:]))
        assert not any(strip[100:])
        return self.mem.u16(BPM), head, rows, strip[:100], wave[0][2]


@needs_toolchain
def test_off_changes_nothing():
    d = Deck()
    before = d.mem.read(0x0C9D07D0, 0xB00)
    d.tick(100000)
    d.burst()
    assert d.mem.read(0x0C9D07D0, 0xB00) == before
    keys = dict(k0=TRACK_NEXT, k1=BACK | TAG_TRACK, k2=CALL_NEXT | MEMORY)
    assert d.tap(**keys) == tuple(keys.values())          # stock keeps every key
    assert not d.on()


@needs_toolchain
def test_every_step_and_its_values():
    d = Deck()
    assert d.arm() == (0, 0, 0) and d.on()
    got = {}
    while True:
        n, head, rows, strip, b2 = d.step()
        if n in got:
            break
        got[n] = (head, rows, strip, b2)
        assert rows[0][1] == (b"%d-" % (n // 100)) + rows[0][1][2:]
        assert d.tap(k2=CALL_NEXT) == (0, 0, 0)
    assert sorted(got) == [*range(100, 132), *range(500, 506), *range(600, 614), *range(700, 732), *range(800, 840)]
    assert b"".join(got[100 + p][1][1][1][::2] for p in range(32)) == bytes(range(256))
    assert got[116][1][0][1] == b"1-80"
    levels = b"".join(got[n][2] for n in (501, 502, 503))
    assert set(levels) == set(range(1, 256))
    assert set(got[504][2]) == {31} and set(got[505][2]) == {255}
    assert max(got[500][2]) == 15 and min(got[500][2]) == 1
    assert [got[600 + i][3] for i in range(14)] == [0, 1, 2, 3, 4, 5, 6, 7, 8, 16, 32, 64, 128, 255]
    assert [got[700 + i][0][2] for i in range(32)] == list(range(32))
    assert [got[800 + i][1][1][0][2] for i in range(16)] == list(range(16))
    assert [got[816 + i][1][1][0][3] for i in range(16)] == list(range(16))
    assert [got[832 + i][0][14] for i in range(8)] == [1 << i for i in range(8)]
    for n, (head, rows, strip, b2) in got.items():        # one thing varies at a time
        assert n // 100 == 7 or head[2] == 10
        assert n // 100 == 6 or b2 == 0
        assert n // 100 == 5 or max(strip) == 15
    d.tap(k2=CALL_NEXT)
    d.step()
    assert not d.extra                                    # 839 is the end: CALL never enters 900


def _known(t):
    return t in (0x01, 0x02, 0x60) or 0x70 <= t <= 0x77 or 0x80 <= t <= 0xAF


@needs_toolchain
def test_frame_types_only_on_purpose_and_never_a_known_one():
    d = Deck()
    d.arm()
    d.tap(k0=TRACK_PREV)
    n, _, _, strip, _ = d.step()
    assert n == 900 and not d.extra and max(strip) == 15   # the reference
    d.tap(k2=CALL_PREV)
    d.tap(k0=TRACK_PREV)
    assert d.step()[0] == 900
    d.tap(k2=MEMORY)
    sent = {}
    while d.on():
        n, _, rows, _, _ = d.step()
        sent[n] = [f[0] for f in d.extra]
        assert rows[0][1] == b"9-%02X" % (sent[n] or [0])[0]
        for f in d.extra:
            assert set(f[3:8] + f[9:15]) == {0x7E}
            assert f[8] == (0x7E if 0x78 <= f[0] <= 0x7F else 0)   # the power flags of page 02
        d.tick(2500)
    assert sorted(sent) == list(range(900, 969))           # auto-run ends there by itself
    assert sent[901] == list(range(0x78, 0x80))
    single = [t for n in range(902, 969) for t in sent[n]]
    assert len(single) == len(set(single)) and not any(map(_known, single))
    assert set(single) == {t for t in range(1, 256) if not _known(t)}
    d.arm()
    d.tap(k0=TRACK_PREV)
    d.tap(k0=TRACK_NEXT)
    assert d.step()[0] == 100


@needs_toolchain
def test_group_keys_move_between_a_page_and_its_codes():
    d = Deck()
    d.arm()
    for _ in range(3):
        d.tap(k2=CALL_NEXT)
    assert d.step()[0] == 103
    d.tap(k0=TRACK_NEXT)
    n, _, rows, _, _ = d.step()
    assert n == 200 + 24 and rows[1][1] == bytes([24]) * 16 == rows[2][1]
    d.tap(k2=CALL_NEXT)
    d.tap(k0=TRACK_PREV)
    assert d.step()[0] == 103
    d.tap(k2=CALL_PREV)
    assert d.step()[0] == 102


@needs_toolchain
def test_sequences_change_once_per_step():
    d = Deck()
    d.arm()
    a, b = d.burst(7)[0][1], d.burst(8)[0][1]
    assert a == b != 7
    d.tap(k2=CALL_NEXT)
    c = d.burst(9)[0][1]
    assert c not in (a, 9)
    d.tap(k1=BACK)
    assert d.burst(c)[0][1] != c                          # the first stock burst looks new


@needs_toolchain
@pytest.mark.parametrize("leave", ["back", "combo", "idle"])
def test_ways_out(leave):
    d = Deck()
    d.arm()
    d.tick(59999)
    assert d.on()
    if leave == "back":
        assert d.tap(k1=BACK) == (0, 0, 0)
    elif leave == "combo":
        d.arm()
    else:
        d.tick(1)
    assert not d.on()
    d.mem.write(BPM, b"\xff\xff")
    d.tick(1)
    assert d.mem.u16(BPM) == 0xFFFF
    assert len(d.burst()) == 2 and len(d.burst()) == 2    # stock bursts from the first pass on


@needs_toolchain
def test_auto_run_ends_by_itself():
    d = Deck()
    d.arm()
    d.tap(k2=MEMORY)
    seen = []
    for _ in range(300):
        if not d.on():
            break
        seen.append(d.step()[0])
        d.tick(2500)
    assert not d.on()
    assert len(seen) == 124 and seen[0] == 100 and seen[-1] == 839 and not any(200 <= n < 500 for n in seen)


def _bursts(capture):
    """Every valid MAIN -> panel frame after the last reset, in order."""
    import emu as tu
    reset, out = -1, []
    for record in capture.read_text().splitlines()[1:]:
        cols = record.split()
        if cols[0] == "R":
            reset, out = int(cols[1]), []
        elif int(cols[2]) > reset and int(cols[4]) >= 2:
            for frame in cols[5:]:
                f = bytes.fromhex(frame.split(":")[1])
                if tu.sum8ec(f[:15]) == f[15]:
                    out.append(f)
    return out


@pytest.mark.skipif(not FLASH.is_file(), reason="extract/cdj850/flash_cdj850.bin is not present (needs CDJ_EMULATOR)")
@needs_toolchain
def test_live_boot_arm_step_and_leave(tmp_path):
    """No stick: NO DISC as stock, arm at 9 s, three steps, one group on, BACK at 15 s, stock again."""
    if os.name == "nt":
        pytest.skip("QMP socket descriptor inheritance requires POSIX")
    import emu as tu
    flash, capture, errlog = tmp_path / "flash.bin", tmp_path / "frames.scif1", tmp_path / "stderr.log"
    flash.write_bytes(patch_main.patch_flash(FLASH.read_bytes(), MODS, "cdj850"))
    env = os.environ.copy()
    for k in ("CDJ850_DSP_BOOT_HLE", "CDJ850_PF16_HIGH", "CDJ850_DSP_PLAY_PF"):
        env.pop(k, None)
    env["CDJ850_PANEL_SCRIPT"] = ("9000:beat_select:600,9300:tag_track:200,10500:call_next:150,11200:call_next:150,"
                                  "11900:call_next:150,13000:next:150,15000:back:150")
    env["CDJ850_SCIF1_CAPTURE"] = str(capture)
    qmp_s, qmp_c = socket.socketpair()
    with qmp_s, qmp_c, open(errlog, "wb") as err:
        p = subprocess.Popen(
            [tu._cdj850_binary(), "-M", "cdj850", "-display", "none", "-monitor", "none", "-serial", "none",
             "-icount", "shift=2,sleep=off", "-drive", f"if=pflash,format=raw,file={flash},snapshot=on",
             "-chardev", f"socket,id=qmp,fd={qmp_c.fileno()}", "-mon", "chardev=qmp,mode=control"],
            stdout=subprocess.DEVNULL, stderr=err, pass_fds=(qmp_c.fileno(),), env=env)
        qmp_c.close()
        qmp_s.settimeout(30)
        with qmp_s.makefile("rwb", buffering=0) as qmp:
            try:
                assert "QMP" in json.loads(qmp.readline())
                tu._qmp_execute(qmp, "qmp_capabilities")
                tu._wait_cond(lambda: tu._qmp_read(qmp, TICK, "w") > 18000, timeout=150)
                assert tu._qmp_read(qmp, TICK, "w") > 18000, "the deck stopped"
                tu._qmp_execute(qmp, "quit")
                p.wait(timeout=10)
            finally:
                p.kill()
    frames = _bursts(capture)
    heads = [(f[2], f[9] << 8 | f[10]) for f in frames if f[0] == 0x80]
    probe = [i for i, h in enumerate(heads) if h == (10, 0x200)]          # no track: only the probe sends this
    assert probe, sorted(set(heads))
    assert set(heads[:probe[0]]) and heads[-1] == heads[probe[0] - 1], "the stock burst did not come back"
    bpm = []
    for f in frames:
        if f[0] == 1 and (not bpm or bpm[-1] != (f[8] << 8 | f[9])):
            bpm.append(f[8] << 8 | f[9])
    print("panel_probe live, BPM words:", bpm)
    assert [b for b in bpm if b != 0xFFFF] == [100, 101, 102, 103, 224]
    assert bpm[-1] == 0xFFFF
