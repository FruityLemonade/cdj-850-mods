# SPDX-License-Identifier: GPL-2.0-or-later
"""Regression coverage for the CDJ-850's opt-in USB browse patches."""

import importlib
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parent.parent
from emu import EMU  # noqa: E402
sys.path.insert(0, str(ROOT / "mods"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import patch_main
import payloadbuild
from sh2a import Memory, Sh2a


pytestmark = pytest.mark.skipif(not payloadbuild.have_toolchain(),
                                reason="sh-elf toolchain not installed")
MAIN = EMU / "extract" / "cdj850" / "main_unpacked.bin"
RECORD = 0x0C9D44D4
ROW = 0x0DDF0100
REGS = 0x0DDF0000
MATRIX = 0x0C9D0B18


@pytest.mark.skipif(not MAIN.is_file(), reason="CDJ-850 MAIN image missing")
def test_browse_hooks_compose_with_the_shared_display_and_control_hooks():
    browse = list(importlib.import_module("browse.cdj850.patch").MODS)
    names = browse + ["info_order", "hot_cues_tick", "hot_cues_flash", "bpm_decimals"]
    report = {}
    patch_main.patch(MAIN.read_bytes(), names, "cdj850", report)
    assert {name: state for name, (state, _) in report.items()} == {
        name: "applied" for name in names + ["loader"]
    }


def test_played_threshold_pause_track_identity_and_remount():
    payload = payloadbuild.build(["browse"], "cdj850")
    mem = Memory()
    mem.add(payloadbuild.BASE, payload.blob)
    mem.add(0x0DDF0000, bytes(0x1000))
    mem.add(0x0CE49F54, bytes(4))             # millisecond clock
    mem.add(0x0CE6C900, bytes(0xA00))         # transport and browse state
    mem.add(0x0C9D0AF8, b"\0\0\0\1")          # browse display mode
    mem.add(0x0C1E108C, b"\0")                # menu level
    mem.add(MATRIX, bytes(3 * 0x105))
    mem.add(0x0C9D1D96, b"\0\1")             # displayed track number
    mem.add(RECORD, bytes(0x864))
    mem.add(0x0C0750D8, bytes.fromhex("006b"))  # stock mount callback returns
    mem.add(0x0C073F7C, bytes.fromhex("d000006b") + RECORD.to_bytes(4, "big"))
    mem.add(0x0C0E4CF4, (0x0C0D1F14).to_bytes(4, "big"))
    mem.add(0x0C0D1F14, bytes.fromhex("000be000"))  # command 9: no pitch
    mem.write(0x0CE6D252, b"\x02")            # USB source
    mem.write(0x0CE6D25A, b"\x01")            # USB mode
    mem.write(0x0CE6D0FD, b"\x01")            # BROWSE
    mem.put32(0x0CE6C940, 0x80000)            # 1x DSP speed
    mem.put32(RECORD + 0x10, 1)
    mem.write(RECORD + 0x16, b"\0\2")        # loaded from a two-track list
    mem.write(RECORD + 0x38, b"SAME\0")
    mem.write(MATRIX, b"\x25\x5a\0\0\x04SAME")
    mem.put32(ROW, 1)
    mem.write(ROW + 0x14, "SAME\0".encode("utf-16-be"))

    def call(name, *args):
        cpu = Sh2a(mem)
        cpu.r[15] = 0x0DDF0F00
        for register, value in enumerate(args, 4):
            cpu.r[register] = value
        cpu.run(payloadbuild.lookup(payload.symbols, name), Sh2a.RET)

    def sample(ms, state=3):
        mem.put32(0x0CE49F54, ms)
        mem.write(0x0CE6D25F, bytes([state]))
        call("browse_playback_tick", REGS, 0)

    def rendered_title():
        mem.put32(REGS, 0x04)
        mem.put32(REGS + 7 * 4, ROW + 0x14)
        call("browse_mark_title", REGS, 0)
        start = mem.u32(REGS + 7 * 4)
        return mem.read(start, 12).decode("utf-16-be").split("\0", 1)[0]

    call("browse_mount_export", 3)
    sample(0)
    sample(10000)
    sample(12000, state=5)
    sample(25000)
    sample(74999)
    assert rendered_title() == "SAME"
    assert mem.read(MATRIX + 4, 5) == b"\x04SAME"
    sample(75000)
    assert rendered_title() == "*SAME"
    assert mem.read(MATRIX + 4, 6) == b"\x05*SAME"
    sample(76000)
    assert mem.read(MATRIX + 4, 6) == b"\x05*SAME"
    assert mem.read(ROW + 0x14, 10).decode("utf-16-be") == "SAME\0"
    mem.put32(ROW, 2)
    assert rendered_title() == "SAME"
    mem.put32(ROW, 1)
    call("browse_mount_export", 3)
    assert rendered_title() == "SAME"


class StubCpu(Sh2a):
    """Sh2a that runs Python in place of the firmware functions in `stubs`
    ({address: fn(cpu) -> r0 or None}) and returns to pr."""

    def __init__(self, mem, stubs):
        super().__init__(mem)
        self.stubs = stubs

    def step(self, pc):
        if pc in self.stubs:
            r0 = self.stubs[pc](self)
            if r0 is not None:
                self.r[0] = r0 & 0xFFFFFFFF
            return self.pr
        return super().step(pc)


RESULTS = 0x0DDE0000
INDEX = 0x0DDE0100
ROWS = 0x0DDE0200
HEAP = 0x0DDE1000
VALUE = 0x0DDE0F00
# content ID -> (BPM x 100, key ID); the stock list order is by title
CONTENT = {1: (17400, 5), 2: (10000, 9), 3: (12800, 1)}


def sort_rig(row_ids, row_type=0x04, extra_stubs=None, mods=("browse",), content=None):
    content = content or CONTENT
    payload = payloadbuild.build(list(mods), "cdj850")
    sym = lambda name: payloadbuild.lookup(payload.symbols, name)
    mem = Memory()
    mem.add(payloadbuild.BASE, payload.blob)
    mem.add(0x0DDE0000, bytes(0x10000))
    mem.add(0x0DDF0000, bytes(0x1000))
    state = {"heap": HEAP, "rows": [], "calls": []}

    def malloc(cpu):
        p = state["heap"]
        state["heap"] += (cpu.r[4] + 7) & ~3
        return p

    def query(cpu):
        state["calls"].append(("query", cpu.r[4], cpu.r[5]))
        state["rows"] = sorted(content)
        return 0x5000

    def next_row(cpu):
        return state["rows"].pop(0) if state["rows"] else 0

    def column(cpu):
        row, col = cpu.r[4], cpu.r[5]
        value = {0: row, 8: content[row][0], 0x14: content[row][1]}[col]
        mem.put32(VALUE + col * 4, value)
        mem.write(cpu.r[6], b"\0")
        return VALUE + col * 4

    stubs = {
        0x0C0750D8: lambda cpu: None,             # stock sort-menu loader
        0x0C0BBABE: lambda cpu: 0xFFFFFFFF,       # menu cache: miss
        0x0C0BABAC: lambda cpu: 0,                # stock finalizer
        0x0C07C330: query,
        0x0C11D572: next_row,
        0x0C11D5E6: column,
        0x0C11D39C: lambda cpu: 0,
        0x0C088BC4: malloc,
        0x0C088C5C: lambda cpu: None,
    }
    stubs.update(extra_stubs or {})

    def call(name, *args):
        cpu = StubCpu(mem, stubs)
        cpu.r[15] = 0x0DDF0F00
        for register, value in enumerate(args, 4):
            cpu.r[register] = value
        cpu.run(sym(name), Sh2a.RET)
        return cpu.r[0]

    mem.put32(RESULTS + 0x0C, 0x00010301)
    mem.write(RESULTS + 2, len(row_ids).to_bytes(2, "big"))
    mem.put32(RESULTS + 0x2C, INDEX)
    mem.put32(RESULTS + 0x44, ROWS)
    for i, content_id in enumerate(row_ids):
        mem.put32(ROWS + i * 0x14, content_id)
        mem.write(ROWS + i * 0x14 + 0x0C, bytes([row_type]))
        mem.write(INDEX + i * 2, i.to_bytes(2, "big"))
    call("browse_mount_export", 3)
    return mem, sym, call, state


def index_of(mem, n):
    return [int.from_bytes(mem.read(INDEX + i * 2, 2), "big") for i in range(n)]


@pytest.mark.parametrize("order, expected", [(0, [0, 1, 2]), (1, [1, 2, 0]), (2, [2, 0, 1])])
def test_any_usb_track_list_is_reordered_by_bpm_or_key(order, expected):
    mem, sym, call, state = sort_rig([1, 2, 3])
    mem.write(sym("selected_sort"), bytes([order]))
    args = 0x0DDF0800
    call("browse_track_cache", 0x0CE4A3B4, 0x00010301, 0x1105, args)
    assert mem.u32(args + 7 * 4) == order      # the order is part of the cache key
    assert call("browse_sort_results", RESULTS) == 0
    assert index_of(mem, 3) == expected
    assert bool(state["calls"]) == bool(order)


def test_sort_keeps_list_order_among_equal_values_and_repeats():
    # a playlist holding track 2 twice, and a track the content table lacks
    mem, sym, call, _ = sort_rig([2, 9, 1, 2])
    mem.write(sym("selected_sort"), b"\x01")
    call("browse_track_cache", 0x0CE4A3B4, 0x00010301, 0x1105, 0x0DDF0800)
    call("browse_sort_results", RESULTS)
    assert index_of(mem, 4) == [0, 3, 2, 1]


def test_lists_of_other_items_and_other_media_keep_their_order():
    mem, sym, call, state = sort_rig([1, 2, 3], row_type=0x07)  # artists
    mem.write(sym("selected_sort"), b"\x01")
    call("browse_track_cache", 0x0CE4A3B4, 0x00010301, 0x1002, 0x0DDF0800)
    call("browse_sort_results", RESULTS)
    assert index_of(mem, 3) == [0, 1, 2] and not state["calls"]
    mem, sym, call, state = sort_rig([1, 2, 3])
    mem.write(sym("selected_sort"), b"\x01")
    mem.put32(RESULTS + 0x0C, 0x00010201)
    call("browse_track_cache", 0x0CE4A3B4, 0x00010201, 0x1004, 0x0DDF0800)
    call("browse_sort_results", RESULTS)
    assert index_of(mem, 3) == [0, 1, 2] and not state["calls"]


def test_short_menu_press_refreshes_the_open_usb_playlist():
    calls = []

    def queue_scroll(cpu):
        calls.append(("queue", cpu.r[4], cpu.r[5]))
        return 0

    def refresh(cpu):
        request = cpu.mem.read(cpu.r[5], 40)
        calls.append(("refresh", cpu.r[4], request))
        return 1

    mem, sym, call, _ = sort_rig([1, 2, 3], extra_stubs={
        0x0C039C4C: queue_scroll,
        0x0C036070: refresh,
        0x0C03C938: lambda cpu: calls.append(("stock", cpu.r[4], cpu.r[5])) or 0,
    })
    mem.add(0x0CE49F54, bytes(4))
    mem.add(0x0CE6C900, bytes(0xA00))
    mem.add(0x0C1E108C, b"\0")
    mem.add(0x0C9D0AF8, b"\0\0\0\4")          # numbered playlist tracks
    mem.add(MATRIX, b"\x25\x04" + bytes(3 * 0x105 - 2))
    mem.write(0x0CE6D252, b"\x02")            # USB source
    mem.write(0x0CE6D0FD, b"\x01")            # BROWSE
    def menu(hold):
        start = mem.u32(0x0CE49F54)
        mem.write(0x0CE6CA0C, b"\x10\0")
        call("browse_sort_menu")
        mem.put32(0x0CE49F54, start + hold)
        mem.write(0x0CE6CA0C, b"\0\0")
        call("browse_sort_menu")

    menu(1200)
    assert not calls and mem.read(sym("selected_sort"), 1) == b"\0"
    mem.write(MATRIX + 1, b"\x08")             # the playlist name, stock MENU
    menu(300)
    assert not calls and mem.read(sym("selected_sort"), 1) == b"\0"
    mem.write(MATRIX + 1, b"\x04")             # a track inside the playlist
    menu(300)
    assert calls == [("queue", 12, 0)] and mem.read(sym("selected_sort"), 1) == b"\x01"
    browser, level = 0x0DDE4000, 0x0DDE4000 + 40644 + 6432 + 2 * 536     # source 1, level 2 is open
    mem.add(0x0C9A9460, browser.to_bytes(4, "big"))
    mem.add(browser, bytes(0xC200))
    mem.put32(browser + 4, 1)
    mem.put32(browser + 11228 + 4, 2)
    mem.put32(level + 8, 2)
    assert call("browse_sort_refresh", 0, 1) == 0  # ordinary encoder step
    assert call("browse_sort_refresh", 12, 0) == 0
    assert calls == [("queue", 12, 0), ("stock", 0, 1),
                     ("refresh", 0x709, b"\0\1\0\3\0\4" + bytes(34))]
    assert mem.u32(level + 8) == 0             # a new order starts on row 1
    mem.write(MATRIX, b"\x01")                 # the cursor is on row 3
    mem.write(MATRIX + 2 * 0x105, b"\x27")
    assert call("browse_sort_refresh", 12, 1) == 0
    assert mem.u32(level + 8) == 2             # a redraw on its own keeps it there


def test_a_pick_after_a_new_order_asks_for_the_list_anew():
    """The rows the player kept from the old order are dropped once; TRACK SEARCH keeps its order until then."""
    copy, cache, args, known = 0x0DDE2000, 0x0DDE3000, 0x0DDE5000, 0x0DDE5100
    asked = []
    mem, sym, _, _ = sort_rig([1, 2, 3])
    mem.add(0x0C9B0A80, bytes(0x40))
    mem.put32(cache + 4180 + 4, copy)          # player 1's copy

    def call(name, *values, pr=Sh2a.RET):
        cpu = StubCpu(mem, {
            0x0C11008C: lambda cpu: 0,         # memcmp: the same list
            0x0C0BBABE: lambda cpu: asked.append(mem.u32(args + 7 * 4)) or 0,
        })
        cpu.r[15] = 0x0DDF0F00
        cpu.pr = pr
        cpu.r[4:4 + len(values)] = values
        cpu.run(sym(name), pr)
        return cpu.r[0]

    pick = lambda pr=0x0C038B1C: call("browse_pick", known, known, 16, pr=pr)

    def next_tracks():                         # -> was the copy emptied, were the known rows dropped
        mem.write(copy + 0xA, b"\x10\x04")
        call("browse_track_cache", cache, 0x01030301, 0x1004, args)
        return mem.read(copy + 0xA, 2) == b"\0\0", bool(call("browse_known_tracks", known, known, 16))

    assert next_tracks() == (False, False) and asked == [0]
    mem.put32(0x0C9B0A9C, known)               # a track is loaded
    mem.put32(0x0C9B0AA0, known)
    assert pick() == 0
    mem.write(sym("selected_sort"), b"\x01")
    assert next_tracks() == (False, False) and asked == [0, 0]
    assert pick(pr=0x0C038B80) == 0            # the other reader of the pool
    assert pick() == 1
    assert pick() == 0
    assert next_tracks() == (True, True) and asked[-1] == 1
    assert next_tracks() == (False, False) and asked[-1] == 1

    # Nothing known yet, as after power on: the track that comes in after the loaded one must not drop it.
    mem.put32(0x0C9B0A9C, 0)
    mem.put32(0x0C9B0AA0, 0)
    mem.write(sym("selected_sort"), b"\x02")
    assert next_tracks() == (True, False) and asked[-1] == 2


# ---- track_list: BPM, key and match marks ----

TRACK_LIST = ("browse", "info_order", "track_list", "usbb_link")
KEY_NAMES = {1: "9A", 2: "Am", 3: "2B", 4: "?"}       # Am = 8A
# the master deck plays in 8A: 20, 21 and 22 fit, 23 and 24 do not, 25 has no values
MIXED = {20: (12800, 2), 21: (13500, 1), 22: (10000, 1), 23: (12100, 3), 24: (10000, 3), 25: (0, 0), 26: (12800, 4)}
KEY_TEXT = 0x0DDE0E00


MASTER_TEMPO, TEMPO_RANGE = 0x0CE6D0E0, 0x0CE6D0E1


def peer(mem, sym, key, at=0):
    """The USB link hears the key of the track on the master deck."""
    mem.put32(sym("usbb_link_status"), 0)            # MOUNTED
    mem.put32(sym("host_ready"), 1)
    mem.put32(sym("lost_host"), 0)
    mem.put32(sym("master_key"), key)
    mem.put32(sym("master_key_at"), at)


def list_rig(mods=TRACK_LIST):
    state = {"refresh": []}

    def refresh(cpu):
        state["refresh"].append(cpu.r[4])
        return 0

    def key_name(cpu):
        text = KEY_NAMES.get(cpu.r[4])
        if text:
            cpu.mem.write(KEY_TEXT, (text + "\0").encode("utf-16-be"))
        cpu.mem.put32(cpu.r[5], KEY_TEXT if text else 0)
        return 0 if text else 1

    mem, sym, call, rig = sort_rig(list(MIXED), mods=mods, content=MIXED, extra_stubs={
        0x0C0D1F14: lambda cpu: state.get("pitch", 0),  # command 9, the pitch the deck plays at
        0x0C039C4C: refresh, 0x0C085BE0: key_name, 0x0C073F7C: lambda cpu: RECORD,
        0x0C0C688A: lambda cpu: 0, 0x0C0C6894: lambda cpu: None})
    mem.add(0x0CE6C900, bytes(0xA00))
    mem.add(0x0C9D0B14, bytes(4 + 3 * 0x105))          # the panel's row flags, then the rows
    state["calls"] = rig["calls"]
    mem.add(0x0C0E4CF4, (0x0C0D1F14).to_bytes(4, "big"))
    mem.add(0x0CE49F54, bytes(4))
    mem.add(0x0C9D1D96, b"\0\1")
    mem.add(RECORD, bytes(0x864))
    mem.write(0x0CE6D252, b"\x02")                     # USB source
    mem.write(0x0CE6D0FD, b"\x01")                     # BROWSE
    mem.put32(RECORD + 0x10, 20)
    mem.write(RECORD + 0x730, b"Am\0")
    mem.put32(sym("history_generation"), mem.u32(sym("mount_generation")))

    def title(track, text="T"):
        mem.put32(ROW, track)
        mem.write(ROW + 0x14, (text + "\0").encode("utf-16-be"))
        mem.put32(REGS, 0x04)
        mem.put32(REGS + 7 * 4, ROW + 0x14)
        call("browse_mark_title", REGS, 0)
        return mem.read(mem.u32(REGS + 7 * 4), 24).decode("utf-16-be").split("\0", 1)[0]

    def titles():
        return [title(track) for track in MIXED]

    def show(order):
        mem.write(sym("selected_sort"), bytes([order]))
        call("browse_track_cache", 0x0CE4A3B4, 0x00010301, 0x1105, 0x0DDF0800)
        for i in range(len(MIXED)):
            mem.write(INDEX + i * 2, i.to_bytes(2, "big"))
        call("browse_sort_results", RESULTS)
        return [list(MIXED)[i] for i in index_of(mem, len(MIXED))]

    return mem, sym, call, state, title, titles, show


def test_titles_carry_bpm_key_and_what_fits_the_master_deck():
    mem, sym, call, state, title, titles, show = list_rig()
    show(0)
    # no link: the loaded track (8A) marks nothing
    assert titles() == ["|128|8A|T", "|135|9A|T", "|100|9A|T", "|121|2B|T", "|100|2B|T", "|||T", "|128||T"]
    peer(mem, sym, 16)                                  # 8A
    marked = ["|=128|8A|T", "|=135|9A|T", "|=100|9A|T", "|121|2B|T", "|100|2B|T", "|||T", "|128||T"]
    assert titles() == marked
    # around the wheel, then keys with other names, then tracks without a key
    assert show(2) == [23, 24, 20, 21, 22, 26, 25]
    assert titles() == marked                           # in any order
    mem.put32(0x0CE49F54, 3001)                         # the master stopped
    assert title(21) == "|135|9A|T"
    peer(mem, sym, 16, at=3001)
    mem.put32(sym("lost_host"), 1)               # the cable is out
    assert title(21) == "|135|9A|T"


def test_the_list_is_made_again_when_the_master_deck_plays_another_key():
    mem, sym, call, state, title, titles, show = list_rig()
    mem.add(0x0C1E108C, b"\0")
    mem.add(0x0C9D0AF8, b"\0\0\0\1\0\1")
    mem.write(MATRIX, b"\x25\x5a\0\0\x09|128|8A|T" + bytes(3 * 0x105 - 14))
    def after(ms):
        mem.put32(0x0CE49F54, mem.u32(0x0CE49F54) + ms)
        mem.put32(sym("master_key_at"), mem.u32(0x0CE49F54))
        call("browse_sort_menu")
        return len(state["refresh"])

    assert after(0) == after(600) == 0
    peer(mem, sym, 16)
    assert after(10) == 0 and after(600) == 1 and after(600) == 1
    peer(mem, sym, 18)
    assert after(0) == 1 and after(600) == 2 and after(600) == 2
    state["pitch"] = 280                                # not a semitone yet
    call("browse_playback_tick", REGS, 0)
    assert mem.read(MATRIX + 1, 1)[0] == 0              # note symbol cleared, still a track
    assert after(10) == 2 and after(600) == 2
    state["pitch"] = 600
    call("browse_playback_tick", REGS, 0)
    assert after(10) == 2 and after(600) == 3 and after(10) == 3
    mem.write(MASTER_TEMPO, b"\1")
    assert after(10) == 3 and after(600) == 4


@pytest.mark.parametrize("key, master, fits", [
    (16, 16, 1), (18, 16, 1), (14, 16, 1), (17, 16, 1), (19, 16, 0), (20, 16, 0), (24, 2, 1), (0, 0, 0)])
def test_keys_that_fit(key, master, fits):
    _, _, call, _ = sort_rig([1])
    assert call("browse_keys_fit", key, master) == fits


@pytest.mark.parametrize("pitch, key", [(0, 16), (290, 16), (600, 6), (-600, 2), (10000, 16)])
def test_the_link_reports_the_key_you_hear(pitch, key):
    mem, sym, call, state, title, titles, show = list_rig()      # 8A is loaded
    mem.add(0x0C1E108C, b"\0")
    mem.add(0x0C9D0AF8, b"\0\0\0\1\0\1")
    state["pitch"] = pitch & 0xFFFFFFFF
    call("browse_playback_tick", REGS, 0)
    assert call("browse_track_key", 5) == key
    mem.write(MASTER_TEMPO, b"\1")
    assert call("browse_track_key", 5) == 16


def test_marks_go_by_the_key_you_would_hear():
    mem, sym, call, state, title, titles, show = list_rig()
    marked = lambda: {track for track in MIXED if title(track).startswith("|=")}
    show(0)
    mem.add(0x0C1E108C, b"\0")
    mem.add(0x0C9D0AF8, b"\0\0\0\1\0\1")
    peer(mem, sym, 6)                                   # the master sounds in 3A
    assert marked() == set() and title(20) == "|128|8A|T"
    state["pitch"] = 600                                # and so does 8A here at + 6 %
    call("browse_playback_tick", REGS, 0)
    assert marked() == {20, 21, 22} and title(20) == "|=128|3A|T"
    state["pitch"] = 0
    call("browse_playback_tick", REGS, 0)
    # sync on, MASTER TEMPO off: a track plays at the master's 128 BPM
    peer(mem, sym, 16)
    mem.put32(sym("usbb_tempo_state"), 2)
    mem.put32(sym("sync_bpm"), 3200)
    mem.write(TEMPO_RANGE, b"\4")
    assert marked() == {20} and title(21) == "|135|2A|T"  # 21 goes down a semitone, 22 up four
    mem.write(TEMPO_RANGE, b"\1")                       # sync picks the range, so today's doesn't count
    assert marked() == {20}
    mem.write(MASTER_TEMPO, b"\1")
    assert marked() == {20, 21, 22} and title(21) == "|=135|9A|T"


@pytest.mark.parametrize("text, rank", [(b"Am", 16), (b"12B", 25), (b"", 0), (b"?", 0)])
def test_the_key_the_link_reports(text, rank):
    mem, sym, call, state, title, titles, show = list_rig()
    mem.write(RECORD + 0x730, text + b"\0")
    assert call("browse_track_key", 5) == rank


def test_the_stick_is_read_once_per_mount():
    mem, sym, call, state, title, titles, show = list_rig()
    show(0)
    show(0)
    assert len(state["calls"]) == 1
    call("browse_mount_export", 3)
    mem.put32(sym("history_generation"), mem.u32(sym("mount_generation")))
    peer(mem, sym, 16)
    assert title(21) == "T"                             # nothing of the stick before
    show(0)
    assert len(state["calls"]) == 2 and title(21) == "|=135|9A|T"


def test_a_played_track_gets_the_panel_star():
    mem, sym, call, state, title, titles, show = list_rig()
    show(1)
    slot = sym("played") + (21 & 1023) * 8
    mem.put32(slot, 21)
    mem.put32(slot + 4, 60000)
    peer(mem, sym, 16)
    assert title(21) == "\u0526|=135|9A|T"


SMALL = dict(zip(range(0x81, 0x9B), "ABCDEFGHIJKLMNOPQRSTUVWXYZ")) | {0x9B: "[", 0x9C: "]"}


def advance(c):
    """The panel's character widths, measured from the panel_probe video."""
    if ord(c) in SMALL:
        return {"E": 3, "F": 3, "I": 2, "J": 5, "N": 5, "Q": 5, "S": 3, "[": 3, "]": 3}.get(SMALL[ord(c)], 4)
    return {" ": 3, "|": 2, "!": 2, "\xad": 1, "I": 4, "i": 4, "l": 4, "c": 5, "j": 5, "k": 5,
            ".": 3, "'": 3, "(": 4, ")": 4, "[": 4, "]": 4}.get(c, 6)


def read(text):
    """Small capitals as lower case, large ones as they are."""
    return "".join(SMALL[ord(c)].lower() if ord(c) in SMALL else c for c in text)


def row_rig():
    mem, sym, call, state, title, titles, show = list_rig()
    mem.add(0x0C9D0AF8, b"\0\0\0\1\0\1")
    mem.add(0x0C1E108C, b"\0")
    mem.write(0x0CE6D25A, b"\x01")
    mem.put32(0x0CE6C940, 0x80000)
    mem.write(0x0CE6D25F, b"\x03")

    def fill(r, text, cursor=False):
        mem.write(MATRIX + r * 0x105, bytes([r + 1 | (0x24 if cursor else 0), 0x5A, 0, 0, len(text)]) + text.encode("latin-1"))

    def tick(ms):
        mem.put32(0x0CE49F54, ms)
        call("browse_playback_tick", REGS, 0)

    def row(r=0):
        n = mem.read(MATRIX + r * 0x105 + 4, 1)[0]
        return mem.read(MATRIX + r * 0x105 + 5, n).decode("latin-1")

    return mem, sym, fill, tick, row


def bars(text):
    """Where the pen is at each '|', and at the end."""
    at, out = 0, []
    for c in text:
        if c == "|":
            out.append(at)
        at += advance(c)
    return out + [at]


def test_bpm_and_key_stand_in_columns_at_the_right_edge():
    mem, sym, fill, tick, row = row_rig()
    fill(0, "|128|8A|Billie Jean (Single Version)")
    fill(1, "\x04|=98|12B|Icicle", True)
    fill(2, "|||T")
    tick(0)
    assert row(0).startswith("Billie Jea") and row(1).startswith("\x04Icicle")
    assert mem.read(0x0C9D0AFD, 1)[0] == 0              # no icon column: text starts at col 7 (92 dots)
    assert [bars(row(r)) for r in range(3)] == [[54, 74, 92]] * 3
    assert [mem.read(MATRIX + r * 0x105 + 1, 1)[0] for r in range(3)] == [0, 0, 0]  # no note symbol
    assert read(row(0)).endswith("|128|  8a") and read(row(1)).endswith("|  98|12b")
    tick(20)
    assert bars(row()) == [54, 74, 92]
    mem.write(0x0C9D0AF8, b"\0\0\0\4\0\1")              # numbered playlist (display mode 4)
    tick(30)
    assert mem.read(0x0C9D0AFD, 1)[0] == 0 and [bars(row(r)) for r in range(3)] == [[43, 63, 81]] * 3
    peer(mem, sym, 16, at=30)                           # a master deck: the keys get room for the mark
    tick(40)
    assert [bars(row(r)) for r in range(3)] == [[41, 61, 81]] * 3
    mem.write(0x0C9D0AF8, b"\0\0\0\1")
    tick(50)
    assert [bars(row(r)) for r in range(3)] == [[52, 72, 92]] * 3
    assert read(row(1)).endswith("|  98|!12b") and read(row(0)).endswith("|128|\xad\xad  8a")
    fill(0, "FOLDER")
    tick(60)
    assert row() == "FOLDER" and mem.read(MATRIX + 1, 1)[0] == 0x5A
    assert mem.read(0x0C9D0AFD, 1)[0] == 1 and bars(row(1)) == [45, 65, 85]
    fill(0, "|128|8A|Für [7] é")
    tick(80)
    assert mem.read(0x0C9D0AFD, 1)[0] == 0 and row().startswith("Für [7] é") and bars(row()) == [52, 72, 92]


def test_a_long_title_moves_under_the_resting_cursor():
    mem, sym, fill, tick, row = row_rig()
    text = "|128|8A|Billie Jean Live 1983"
    fill(0, text, True)
    tick(0)
    tick(5000)
    assert row().startswith("Billie Jea")
    mem.write(0x0C9D0B14, b"\x20")                      # the panel may scroll row 1 now
    seen = []
    for ms in range(5000, 14000, 20):
        tick(ms)
        assert bars(row()) == [54, 74, 92]
        name = row().split("|")[0].rstrip(" \xad")
        if not seen or seen[-1] != name:
            seen.append(name)
    assert seen[:3] == ["Billie Jea", "illie Jean", "llie Jean L"]
    assert "Live 1983" in "|".join(seen) and seen.count("Billie Jea") > 1
    mem.write(0x0C9D0B14, b"\0")
    fill(0, text)
    tick(14000)
    assert row().startswith("Billie Jea")


@pytest.mark.parametrize("row_text, starred", [
    ("|||SAME", True), ("|=128|12A|SAME", True), ("|128||OTHER", False), ("|128||SAM", False), ("|||SAMEN", False)])
def test_the_open_row_gets_its_star(row_text, starred):
    mem, sym, fill, tick, row = row_rig()
    mem.write(RECORD + 0x38, b"SAME\0")
    fill(0, row_text)
    for ms in (0, 30000, 59000):
        tick(ms)
    assert row()[0] != "\x04"
    tick(60000)
    tick(60010)
    assert (row()[0] == "\x04") == starred and bars(row()) == [54, 74, 92]


def test_nothing_of_this_without_the_track_list_mod():
    mem, sym, call, state, title, titles, show = list_rig(("browse", "info_order"))
    show(0)
    assert not state["calls"] and set(titles()) == {"T"}
    assert show(2) == [25, 21, 22, 20, 23, 24, 26]      # by key ID, as before
