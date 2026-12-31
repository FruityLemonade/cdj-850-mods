# SPDX-License-Identifier: GPL-2.0-or-later
"""usbb_link on the SH-2A interpreter: sync left on arms itself for the next track without bending a
track that is already playing, and BEAT SELECT + MASTER TEMPO claims the master role."""
import struct
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "mods"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import payloadbuild  # noqa: E402
import test_cdj850_quant_loops as tq  # noqa: E402
from test_cdj850_hot_cues import _stub  # noqa: E402

pytestmark = pytest.mark.skipif(not payloadbuild.have_toolchain(), reason="sh-elf toolchain not installed")

TICK, TRACK, AUDIO, K0, KEYS = 0x0CE49F54, 0x0C7F6484, 0x0C7F6627, 0x0CE6CA08, 0x0DDFF800
TEMPO_RANGE, FADER = 0x0CE6D0E1, 0x0CE6CA50
BEAT_SELECT, K1_TEMPO, K1_MASTER_TEMPO = 0x0040, 0x0200, 0x0100
LOADING, PLAYING, CUED = 1, 3, 6
OFF, ARMED, FOLLOWING, PICKUP = range(4)
TEMPO, BEAT = "tempo", "beat"
LINK = 0x30000                       # supported, beat control
GRANTED, BUSY, MASTER = LINK | 0x8000, LINK | 0x4000, LINK | 0xC000
OFFER_BEAT = 0x80000
BPM = 130 * 25                       # the other deck; this one's track is 128
CLAIM, YIELD = 16, 32
PITCH = 156                          # 128 -> 130 in 1/100 %


class Deck:
    def __init__(self, p):
        self.p = p
        self.mem = mem = tq._mem(p, tq.GRIDS["128 @0.35"], state=PLAYING)
        mem.add(0x0CE6C900, bytes(0x900 - 0x48))
        mem.add(0x0CE649A0, bytes(0x30))
        mem.add(0x0C7F6400, bytes(0x400))
        mem.add(TICK, bytes(4))
        _stub(mem, 0x0C0C688A, "rts\nmov #0,r0")
        _stub(mem, 0x0C0C6894, "rts\nnop")
        mem.write(TEMPO_RANGE, b"\x01")                   # +-6 %
        mem.write(0x0C7F647C, struct.pack(">I", 237))
        self.now, self.pressed = 10000, 0
        self.track(1)
        self.play()

    def play(self):
        self.mem.write(tq.PLAYER_STATE, bytes([PLAYING] * 4))
        self.mem.write(AUDIO, b"\x03")

    def cue(self, state=CUED):
        self.mem.write(tq.PLAYER_STATE, bytes([state] * 4))
        self.mem.write(AUDIO, b"\x05")

    def track(self, number):
        self.mem.write(TRACK, struct.pack(">H", number))

    def fader(self, pitch):
        self.mem.write(FADER, struct.pack(">h", pitch))

    def get(self, name, size=4):
        return int.from_bytes(self.mem.read(payloadbuild.lookup(self.p.symbols, name), size), "big")

    def key(self, bit):
        self.mem.write(KEYS, struct.pack(">9H", BEAT_SELECT, bit, 0, 0, bit, 0, 0, 0, 0))
        tq._call(self.p, self.mem, "sync_keys", KEYS, KEYS + 6, KEYS + 12)
        assert self.mem.u16(KEYS + 14) == bit, "the stock handler still sees the key"

    def run(self, reference, ms=10, link=1):
        for _ in range(ms // 10):
            self.now += 10
            self.mem.write(TICK, struct.pack(">I", self.now))
            tq._call(self.p, self.mem, "usbb_tempo_tick", link, reference, 0)

    @property
    def state(self):
        return self.get("usbb_tempo_state")

    @property
    def wanted(self):
        return self.get("usbb_sync_wanted")

    @property
    def beat(self):
        return self.get("beat_enabled", 1)

    @property
    def flags(self):
        return tq._call(self.p, self.mem, "usbb_tempo_flags")

    def pitch(self):
        return tq._s32(tq._call(self.p, self.mem, "usbb_tempo_pitch", 9, 0, 0))


@pytest.fixture(scope="module")
def payload():
    return payloadbuild.build(["usbb_link"], "cdj850")


@pytest.fixture
def deck(payload):
    d = Deck(payload)
    d.run(LINK | BPM, 1000)
    return d


def text(deck):
    a, out = deck.get("fl_text"), b""
    while a and (c := deck.mem.read(a + len(out), 1)) != b"\0":
        out += c
    return out.decode()


def nudge(deck):
    jog = deck.mem.u16(0x0CE6C988) + 64
    deck.mem.write(0x0CE6C988, struct.pack(">H", jog))
    deck.run(GRANTED | BPM)


def follow(deck, mode=BEAT):
    deck.key(K1_TEMPO)
    deck.run(GRANTED | BPM, 50)
    assert deck.state == FOLLOWING and deck.beat
    if mode == TEMPO:
        nudge(deck)
        assert deck.state == FOLLOWING and not deck.beat


@pytest.mark.parametrize("mode", [BEAT, TEMPO])
def test_the_sync_combo_switches_off_and_on(deck, mode):
    """CDJ-3000X manual, Beat Sync: off keeps the tempo until the slider meets it."""
    follow(deck, mode)
    deck.fader(PITCH)                       # no control while synced
    deck.run(GRANTED | BPM, 50)
    deck.fader(0)
    deck.run(GRANTED | BPM, 50)
    assert deck.state == FOLLOWING
    deck.key(K1_TEMPO)
    deck.run(GRANTED | BPM)
    assert (deck.state, deck.wanted, deck.pitch()) == (PICKUP, 0, PITCH)
    deck.key(K1_TEMPO)
    deck.run(LINK | BPM, 50)
    deck.run(GRANTED | BPM, 50)
    assert deck.state == FOLLOWING and deck.beat
    deck.key(K1_TEMPO)
    deck.run(GRANTED | BPM)
    deck.fader(PITCH + 5)
    deck.run(LINK | BPM)
    assert deck.state == OFF and text(deck) == ""


def test_a_playing_deck_left_with_sync_on_follows_on_a_press(deck):
    follow(deck)
    deck.cue(LOADING)
    deck.track(2)
    deck.run(LINK, 1000)
    deck.play()
    deck.run(LINK, 2000)
    deck.key(K1_TEMPO)
    deck.run(LINK | BPM, 50)                # the other deck plays: follow it
    deck.run(GRANTED | BPM, 50)
    assert deck.state == FOLLOWING
    deck.run(LINK, 2000)
    assert deck.state == PICKUP
    deck.key(K1_TEMPO)
    deck.run(LINK)                          # nothing plays: off
    assert not deck.wanted and text(deck) == ""


@pytest.mark.parametrize("mode", [BEAT, TEMPO])
def test_sync_stays_on_for_the_next_track(deck, mode):
    follow(deck, mode)                      # a nudge lasts for its track only
    assert deck.wanted and deck.pitch() == PITCH
    deck.cue(LOADING)
    deck.run(GRANTED | BPM, 800)
    assert deck.state == ARMED and deck.flags & 1
    deck.track(2)
    deck.run(GRANTED | BPM, 100)
    deck.cue()
    deck.run(GRANTED | BPM, 50)
    assert deck.state == FOLLOWING and deck.beat and deck.pitch() == PITCH


def test_switching_sync_off_is_kept_too(deck):
    follow(deck, TEMPO)
    deck.key(K1_TEMPO)
    deck.run(GRANTED | BPM)
    assert deck.state == PICKUP and not deck.wanted
    deck.cue(LOADING)
    deck.track(2)
    deck.run(LINK | BPM, 3000)
    deck.cue()
    deck.run(LINK | BPM, 3000)
    assert deck.state == PICKUP and not deck.flags & 1


def test_a_deck_playing_alone_is_not_pulled_along_later(deck):
    follow(deck)
    deck.cue(LOADING)
    deck.track(2)
    deck.run(LINK, 1000)
    deck.play()
    deck.run(LINK, 2000)
    assert deck.state == PICKUP and deck.wanted and not deck.flags & 1
    deck.run(LINK | BPM, 1000)              # the other deck starts
    assert deck.state == PICKUP
    deck.cue()
    deck.run(LINK | BPM, 600)               # stopped: armed again, the held pitch kept
    assert deck.state == ARMED and deck.pitch() == PITCH
    deck.run(GRANTED | BPM, 20)
    assert deck.state == FOLLOWING


@pytest.mark.parametrize("why", ["grid", "range"])
def test_a_track_that_cannot_sync_waits_and_the_next_one_can(deck, why):
    follow(deck)
    deck.cue(LOADING)
    deck.track(2)
    deck.run(GRANTED | BPM, 500)
    grid = deck.mem.read(tq.GRID_CTX + 0x74, 4)
    far = 300 * 25 if why == "range" else BPM
    if why == "grid":
        deck.mem.write(tq.GRID_CTX + 0x74, bytes(4))
        deck.mem.write(tq.BASE_TENTHS, b"\0\0")
    deck.cue()
    deck.run(GRANTED | far, 2000)
    assert deck.state == ARMED and text(deck) == ""
    deck.play()
    deck.run(GRANTED | far, 2000)
    assert deck.state == PICKUP and deck.wanted
    deck.mem.write(tq.GRID_CTX + 0x74, grid)
    deck.mem.write(tq.BASE_TENTHS, struct.pack(">H", 1280))
    deck.cue(LOADING)
    deck.track(3)
    deck.run(GRANTED | BPM, 500)
    deck.cue()
    deck.run(GRANTED | BPM, 50)
    assert deck.state == FOLLOWING


@pytest.mark.parametrize("bpm, start, want", [
    (130, 1, 1), (130, 3, 1), (124, 4, 1),            # as small as it can be
    (135.52, 1, 2), (118, 1, 2), (140, 1, 2),
    (145, 1, 3), (110, 2, 3),
    (160, 1, 4), (90, 2, 4), (256, 1, 4),
])
def test_sync_picks_the_smallest_tempo_range_that_fits(deck, bpm, start, want):
    deck.mem.write(TEMPO_RANGE, bytes([start]))
    deck.key(K1_TEMPO)
    deck.run(GRANTED | int(bpm * 25), 50)
    assert deck.state == FOLLOWING
    assert deck.pitch() == pytest.approx((bpm / 128 - 1) * 10000, abs=1)
    assert deck.mem.read(TEMPO_RANGE, 1)[0] == want
    # what the TEMPO key leaves behind for each range
    assert start == want or deck.mem.u16(0x0CE6CA4E) == {1: 300, 2: 200, 3: 320, 4: 200}[want]
    assert start == want or deck.mem.read(0x0CE6CA4C, 1)[0] == (want == 4)


def test_the_range_only_grows_while_following_and_stays_after_sync(deck):
    follow(deck)
    assert deck.mem.read(TEMPO_RANGE, 1) == b"\x01"
    deck.run(GRANTED | 140 * 25, 50)                  # the master speeds up
    assert deck.state == FOLLOWING and deck.mem.read(TEMPO_RANGE, 1) == b"\x02"
    deck.run(GRANTED | BPM, 50)
    assert deck.state == FOLLOWING and deck.mem.read(TEMPO_RANGE, 1) == b"\x02"
    deck.key(K1_TEMPO)
    deck.run(GRANTED | BPM)
    assert deck.state == PICKUP and deck.pitch() == PITCH
    assert deck.mem.read(TEMPO_RANGE, 1) == b"\x02"


def test_sync_comes_back_after_the_link_dropped(deck):
    follow(deck)
    deck.run(0, 1000, link=0)
    assert deck.state == PICKUP and deck.wanted and deck.pitch() == PITCH
    deck.cue(LOADING)
    deck.track(0)
    deck.run(0, 1000, link=0)
    deck.track(2)
    deck.run(LINK, 1000)
    deck.cue()
    deck.run(GRANTED | BPM, 50)
    assert deck.state == FOLLOWING and deck.beat


def test_the_master_follows_with_its_next_track(deck):
    follow(deck)
    deck.run(MASTER | BPM, 100)
    assert deck.get("usbb_sync_master") and deck.state == PICKUP and deck.wanted
    for wanted in (0, 1):
        deck.key(K1_TEMPO)                  # sets what the next track does
        deck.run(MASTER | BPM)
        assert deck.wanted == wanted and text(deck) == ""
    deck.cue(LOADING)
    deck.track(2)
    deck.run(LINK | BPM, 600)
    assert deck.state == ARMED
    deck.cue()
    deck.run(GRANTED | BPM, 50)
    assert deck.state == FOLLOWING


def test_claim_is_sent_until_the_role_arrives(deck):
    follow(deck)
    deck.key(K1_MASTER_TEMPO)
    deck.run(GRANTED | BPM, 50)
    assert deck.flags & CLAIM
    deck.run(MASTER | BPM)
    assert not deck.flags & CLAIM and text(deck) == ""
    assert deck.state == PICKUP and deck.pitch() == PITCH


def test_claim_refusals(deck):
    deck.key(K1_MASTER_TEMPO)
    deck.run(LINK | BPM, 1100)              # an older bridge, or a master on the LAN
    assert not deck.flags & CLAIM and text(deck) == ""
    deck.cue()
    deck.key(K1_MASTER_TEMPO)
    deck.run(LINK | BPM)
    assert not deck.flags & CLAIM and text(deck) == ""


def test_the_combo_on_the_master_passes_the_role_on(deck):
    deck.run(MASTER | BPM, 100)
    deck.key(K1_MASTER_TEMPO)
    deck.run(MASTER | BPM, 100)
    assert deck.flags & YIELD
    deck.run(GRANTED | BPM | OFFER_BEAT)
    assert not deck.flags & YIELD and deck.state == FOLLOWING
    deck.run(MASTER, 100)                   # nobody to pass it to
    deck.key(K1_MASTER_TEMPO)
    deck.run(MASTER, 1100)
    assert not deck.flags & YIELD and text(deck) == ""


@pytest.mark.parametrize("mode", [BEAT, TEMPO])
def test_the_old_master_takes_the_offered_place(deck, mode):
    deck.run(MASTER | BPM, 100)
    assert not deck.flags & 1
    deck.run(GRANTED | BPM | (OFFER_BEAT if mode == BEAT else 0), 10)
    assert deck.state == FOLLOWING and deck.wanted and deck.beat == (mode == BEAT)
    assert not deck.get("beat_snap_pending", 1), "a playing deck must not jump"


def test_a_late_grant_is_not_an_offer(deck):
    follow(deck, TEMPO)
    deck.key(K1_TEMPO)
    deck.run(GRANTED | BPM, 100)            # the bridge has not seen the release yet
    assert deck.state == PICKUP
    deck.run(LINK | BPM, 300)
    assert deck.state == PICKUP


@pytest.mark.parametrize("reference,playing,link,lit", [
    (MASTER, True, 1, True), (GRANTED, True, 1, False), (LINK, True, 1, False),
    (MASTER, False, 1, False), (MASTER, True, 0, False)])
def test_the_pc_led_marks_the_master(deck, reference, playing, link, lit):
    """The shared LED hook keeps every stock bit and adds PC on the master in link mode only."""
    _stub(deck.mem, 0x0C06664E, "rts\nmov #7,r0")
    status = payloadbuild.lookup(deck.p.symbols, "usbb_link_status")
    if not playing:
        deck.cue()
    deck.run(reference | BPM, 50)
    deck.mem.write(status, struct.pack(">I", 0 if link else 1))      # MOUNTED / OFF
    deck.mem.add(0x0C9D0AE8, bytes(4))
    for stock in (0x80, 0xF2):
        deck.mem.write(0x0C9D0AE9, bytes([stock]))
        assert tq._call(deck.p, deck.mem, "c850_ui_leds") == 7
        assert deck.mem.read(0x0C9D0AE9, 1)[0] == stock | (4 if lit else 0)


def test_master_nudge_switches_playing_follower_to_tempo_sync(deck):
    NUDGE_FLAG, MASTER_NUDGE = 64, 0x100000
    deck.run(MASTER | BPM, 50)
    assert not deck.flags & NUDGE_FLAG
    deck.mem.write(0x0CE6C988, struct.pack(">H", deck.mem.u16(0x0CE6C988) + 64))
    deck.run(MASTER | BPM, 20)
    assert deck.flags & NUDGE_FLAG
    deck.run(MASTER | BPM, 300)
    assert not deck.flags & NUDGE_FLAG

    # A cued follower keeps Beat Sync; a playing one drops to Tempo Sync.
    deck.cue()
    deck.key(K1_TEMPO)
    deck.run(GRANTED | BPM, 50)
    assert deck.state == FOLLOWING and deck.beat
    deck.run(GRANTED | BPM | MASTER_NUDGE, 20)
    assert deck.state == FOLLOWING and deck.beat
    deck.play()
    deck.run(GRANTED | BPM | MASTER_NUDGE, 20)
    assert deck.state == FOLLOWING and not deck.beat and text(deck) == ""
