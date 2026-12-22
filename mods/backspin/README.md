# backspin (CDJ-850 MAIN 1.13): the same backspin every time, then the deck stops

Prototype, default off, USB only. Tested in the emulator only, not on a real deck.

| On the deck | What happens |
|---|---|
| VINYL jog mode: hold BEAT SELECT, press REV while playing | the track is braked and thrown back at 3.5x, holds that speed until 3/4 of a beat after the key, then runs down over the rest of four beats while a low-pass opens, and the deck is paused where the record came to rest. PLAY goes on from there |
| the same with [`dsp_echo`](../dsp_echo/README.md) in the build | an echo of half a beat joins in at the third beat and dies away over the pause |
| the same early in the track | a slower throw (down to 2x), then one of two beats, if there is too little track behind; `NO SPIN` if not even that fits |
| the same while paused or already in reverse | `NO SPIN` |
| PLAY/PAUSE during the spin | the spin ends and the deck pauses; the next PLAY goes forward from there |
| PLAY, CUE, a search, a touch of the jog or CDJ jog mode while the echo dies away | the echo ends and the deck does as always |
| CDJ jog mode: BEAT SELECT + REV | no backspin: arms the jog's echo with `dsp_echo` in the build, else REV reverses as in stock |
| REV alone | stock |

The beats follow the track's BPM and the pitch fader (130 BPM if the track has none). The jog effects
are off while it spins. `loop_roll`'s slip mode stands aside: PLAY after a spin does not jump.

## How it works

- **Reverse:** the mod presses the stock REV key itself. The stock feeder then plays the PCM ring
  backwards, one block per DSP request, as fast as SHI word 1 (the speed) says.
- **Speed and mute:** the shared SHI send hook (`c850_shi_send`, pool `0x0C014EDC`, and
  `c850_shi_send_now` for the task's sends out of turn, pools `0x0C0149F4` and `0x0C01543C`) puts the spin's
  speed and later the mute into each command, and leaves the player's own words alone.
- **Low-pass:** the DSP's own WAH with the sign bit set (word 0 `0x1200 | depth`) is a low-pass. The
  depth stays at `0x86` at full speed and goes to `0x28` over the run-down (-3 dB from about 1.5 kHz to 8 kHz on the bench): it
  takes the shrill highs off the fast throw and opens as the record slows down. It
  comes on as the audio turns round and goes off with the mute command.
- **Echo (needs `dsp_echo`):** the brake's commands carry the delay (half a beat; a quarter below about
  81 BPM). Bit 14 beside the WAH bits then keeps the echo on under the low-pass, and bit 7 beside the
  mute keeps it on in the silence. The mute comes before the echo in the DSP, so only the repeats are
  left. The feedback is 0.63 in the spin, so the sum does not clip, and goes to 0.84 with one command
  in the pause: each repeat is then that much of the last. Without
  `dsp_echo` none of these bits are sent.
- **Mute after an effect:** the DSP leaves the effect on the first mute command and mutes on the
  second, so the record stays almost still from the end of the spin until the deck is paused.
- **Stop:** muted, the mod presses REV (forward again) and then PLAY (pause). MAIN goes on sending
  commands in the pause, so the mute and the echo stay the mod's for 24 beats, or until the deck is used.
- **Why 3.5x:** the speed is held for a third of a second, so it must be one the feeder keeps up with. In the
  emulator a held 3.5x is clean, 4x breaks up in about one 10 ms slice in six and 5x in half of them or more. On the DSP
  bench steady reverse is clean to 7.9x if MAIN answers a block request at once, 7x at 0.1 ms, 5x at 0.2 ms and 2.5x at 0.5 ms. MAIN's delay on a real deck has not been measured.

## Results in the emulator (recorded audio, 128 BPM)

- 3.5x from about 100 ms after the key to 3/4 of a beat (352 ms), then 3.1, 2.4, 1.9, 1.4, 0.9, 0.5, 0.2 at
  200 ms steps. No 10 ms slice of the held tone breaks up.
- Against the same spin without the filter (noise, 7 to 11 kHz): -23 dB while the speed is held, then -19
  at 450 ms, -13 at 750, -6 at 1100. Below 1 kHz within 2 dB. After that the record is too slow to compare.
- The deck is paused right after the spin's end, within a block or two of where it came to rest, and
  stays silent. With the echo the pause starts about 5 dB below the track (music), is 50 dB below it
  after about 6.5 s and gone after about 9 s. No sample clips.
- The echo's trail rang until PLAY or its end in 18 of 18 spins. Before `c850_shi_send_now`, about one
  in four was cut off after a second.
- `tests/test_cdj850_backspin.py` repeats this alone, with slip mode armed and with the echo.

The emulator needs the DSP input clock fix (`esai_rx_master`); older ones feed the DSP at 1.8x at most.

## Not yet

Quantize; CD; CUE during the spin (the CUE key does nothing during play in the emulator, so it could
not be tried); a real deck.
