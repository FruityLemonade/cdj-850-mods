# SPDX-License-Identifier: GPL-2.0-or-later
"""Helpers for the tests that boot the emulator (QEMU, cdj850/cdj350 machines).

The emulator is not part of this repository. Point CDJ_EMULATOR at a
cdj-850-emulator checkout (with its QEMU build, extract/ firmware images and
tools/baken) to run those tests; without it they skip. Copied from the
emulator's tests/test_cdj850_usb.py, test_cdj850_controls.py and
test_cdj850_panel_peer.py, which keep the full emulator-side suite.
"""
import json
import math
import os
import socket
import struct
import time
from pathlib import Path

import pytest

NO_EMULATOR = "CDJ_EMULATOR is not set (path to a cdj-850-emulator checkout)"
_here = Path(__file__).resolve().parent.parent
# Without CDJ_EMULATOR this is a path that does not exist, so every is_file()
# check on a file below it is false and the dependent tests skip.
EMU = Path(os.environ["CDJ_EMULATOR"]).resolve() if os.environ.get("CDJ_EMULATOR") else _here / ".cdj-emulator-unset"


def qemu_eb():
    """The big-endian SH4 QEMU (cdj850 and cdj350 machines), or None."""
    candidates = [
        os.environ.get("GUI_QEMU", ""),
        os.path.join(os.environ["QEMU_EB_BUILD"], "qemu-system-sh4eb") if os.environ.get("QEMU_EB_BUILD") else "",
        str(EMU / "qemu-build-eb" / "qemu-system-sh4eb"),
    ]
    for binary in candidates:
        if binary and os.path.isfile(binary):
            return binary
    return None


def _cdj850_binary():
    binary = qemu_eb()
    if binary is None:
        pytest.skip("qemu-system-sh4eb is not available (" + NO_EMULATOR + " and a built qemu-build-eb)")
    return binary


# MAIN player state for the USB deck (0x0CE6D25D + source index 2). After a
# load it is 3 = playing (auto-play), 5 = paused/braking, 4 = paused in CDJ
# mode; the audio command and audio-task state follow (1/3 play, 3/4 pause).
PLAYER_STATE = 0x0CE6D25F
SPEED = 0x0CE6C940          # speed sent to the DSP, 0x080000 = 1.0x
READ_INDEX = 0x0C7F645C     # sector index the IRQ7 feeder reads next


def _qmp_execute(qmp, command, **arguments):
    qmp.write(json.dumps({"execute": command, "arguments": arguments}).encode() + b"\n")
    while True:
        line = qmp.readline()
        assert line, f"QMP disconnected during {command}"
        result = json.loads(line)
        assert "error" not in result, (command, result)
        if "return" in result:
            return result["return"]


def _qmp_read(qmp, addr, unit="b"):
    """Read one guest-physical byte/halfword/word through HMP `xp` over QMP."""
    value = _qmp_execute(qmp, "human-monitor-command",
                        **{"command-line": f"xp /1{unit}x {addr:#x}"})
    return int(value.split(":")[-1].strip(), 16)


def _fat16_lfn_entry(name, short_name_11, order=0x41):
    csum = 0
    for b in short_name_11:
        csum = (((csum & 1) << 7) + (csum >> 1) + b) & 0xFF
    u16 = [ord(ch) for ch in name] + [0]
    u16.extend([0xFFFF] * (13 - len(u16)))
    return struct.pack(
        "<B10sBBB12sH4s",
        order,
        b"".join(struct.pack("<H", c) for c in u16[:5]),
        0x0F, 0, csum,
        b"".join(struct.pack("<H", c) for c in u16[5:11]),
        0,
        b"".join(struct.pack("<H", c) for c in u16[11:13]),
    )


def _build_fat16_usb_image(img_path, track_names, track_seconds=10):
    bps, spc, res, fats, roots, spf = 512, 4, 1, 2, 512, 64
    part_lba, part_secs, total_secs = 63, 65473, 65536
    cluster_bytes = bps * spc
    data_lba = part_lba + res + fats * spf + (roots * 32) // bps

    img = bytearray(total_secs * bps)
    # MBR partition entry 1 (FAT16B, type 0x06)
    struct.pack_into("<B3sB3sII", img, 446, 0x80, b"\x01\x01\x00", 0x06,
                     b"\xfe\xff\xff", part_lba, part_secs)
    struct.pack_into("<H", img, 510, 0xAA55)

    # FAT16 VBR
    vbr_off = part_lba * bps
    struct.pack_into("<3s8sHBHBHHBHHHII", img, vbr_off,
                     b"\xeb\x3c\x90", b"MSDOS5.0", bps, spc, res, fats, roots,
                     part_secs, 0xF8, spf, 63, 255, part_lba, 0)
    struct.pack_into("<BBBI11s8s", img, vbr_off + 36,
                     0x80, 0, 0x29, 0x12345678, b"CDJ        ", b"FAT16   ")
    struct.pack_into("<H", img, vbr_off + 510, 0xAA55)

    fat = [0] * (spf * bps // 2)
    fat[0] = 0xFFF8
    fat[1] = 0xFFFF

    root_off = (part_lba + res + fats * spf) * bps
    # Root entry 0: volume label
    struct.pack_into("<11sB10sHHHI", img, root_off,
                     b"CDJ        ", 0x08, b"\x00" * 10, 0, 0, 0, 0)
    ent_off = root_off + 32
    next_clus = 2
    wav_blob = _make_pcm_wav(seconds=track_seconds)

    for name in track_names:
        stem, ext = name.rsplit(".", 1)
        assert len(name) <= 12 and len(stem) <= 8 and len(ext) <= 3
        short11 = f"{stem.upper():<8}{ext.upper():<3}".encode("ascii")
        nclus = (len(wav_blob) + cluster_bytes - 1) // cluster_bytes
        first_clus = next_clus
        for c in range(first_clus, first_clus + nclus):
            fat[c] = 0xFFFF if c == first_clus + nclus - 1 else c + 1
        data_off = (data_lba + (first_clus - 2) * spc) * bps
        img[data_off:data_off + len(wav_blob)] = wav_blob
        next_clus += nclus

        lfn = _fat16_lfn_entry(name, short11)
        img[ent_off:ent_off + 32] = lfn
        ent_off += 32
        struct.pack_into("<11sB10sHHHI", img, ent_off,
                         short11, 0x20, b"\x00" * 10, 0, 0, first_clus, len(wav_blob))
        ent_off += 32

    fat_bytes = struct.pack(f"<{len(fat)}H", *fat)
    for fi in range(fats):
        foff = (part_lba + res + fi * spf) * bps
        img[foff:foff + len(fat_bytes)] = fat_bytes

    img_path.write_bytes(img)


def _make_pcm_wav(seconds=10, rate=44100):
    """16-bit stereo PCM: 440 Hz left, 660 Hz right, about -8.7 dBFS.

    Non-silent and long enough that playback does not hit end-of-track
    at once, so an audio-path check can tell real samples from silence.
    Both tones repeat exactly every second, so one second is tiled.
    """
    second = b"".join(
        struct.pack("<hh",
                    int(12000 * math.sin(2 * math.pi * 440 * i / rate)),
                    int(12000 * math.sin(2 * math.pi * 660 * i / rate)))
        for i in range(rate))
    data = second * seconds
    hdr = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF", 36 + len(data), b"WAVE",
        b"fmt ", 16, 1, 2, rate, rate * 4, 4, 16,
        b"data", len(data),
    )
    return hdr + data


def _captured_status_pages(prefix):
    """Read valid status frames independently of the replay executable."""
    reset_ns = -1
    for record in prefix.read_text().splitlines()[1:]:
        cols = record.split()
        if cols[0] == "R":
            reset_ns = int(cols[1])
            yield None
        elif int(cols[2]) > reset_ns and int(cols[4]) >= 2:
            frame = bytes.fromhex(cols[5].split(":")[1])
            if sum8ec(frame[:15]) == frame[15]:
                yield frame


def sum8ec(data):
    s = 0
    for b in data:
        s += b
        if s > 0xFF:
            s = (s + 1) & 0xFF
    return s


# MAIN SHI TX word 0 (0x0CE6C938): bit 15 = HOLD ("apply speed without ramp").
SHI_CMD0 = 0x0CE6C938


def _free_udp_port():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _send_udp(port, msg):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.sendto(msg.encode("ascii"), ("127.0.0.1", port))
    finally:
        s.close()


def _tap(port, off, mask, dur_ms=160):
    _send_udp(port, f"0x{off:02x}:{mask}:{dur_ms}:or")


def _wait_cond(fn, timeout=45.0, interval=0.25, pump=None):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        if pump:
            pump()
        last = fn()
        if last:
            return last
        time.sleep(interval)
    return None


def _drain_stderr(sel, buf_ref, panel_logs):
    for key, _ in sel.select(timeout=0.05):
        chunk = os.read(key.fileobj.fileno(), 4096).decode(errors="replace")
        if not chunk:
            continue
        buf_ref[0] += chunk
        while "\n" in buf_ref[0]:
            ln, buf_ref[0] = buf_ref[0].split("\n", 1)
            if "cdj850-panel:" in ln:
                panel_logs.append(ln)
