# backspin (CDJ-850 MAIN 1.13): the same backspin every time, then the deck stops

Prototype, default off, USB only. Tested in the emulator only, not on a real deck.

| On the deck | What happens |
|---|---|
| VINYL jog mode: hold BEAT SELECT, press REV while playing | the track is braked and thrown back at about 4x, runs down over two beats while a low-pass closes, and the deck is paused where the record came to rest. PLAY goes on from there |
| the same with [`dsp_echo`](../dsp_echo/README.md) in the build | an echo of half a beat joins in at the second beat and dies away over the pause |
| the same early in the track | a slower throw (down to 2x) if there is too little track behind; `NO SPIN` if not even that fits |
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
- **Speed and mute:** the shared SHI send hook (`c850_shi_send`, pool `0x0C014EDC`) puts the spin's
  speed and later the mute into each command, and leaves the player's own words alone.
- **Low-pass:** the DSP's own WAH with the sign bit set (word 0 `0x1200 | depth`) is a low-pass. The
  depth goes from `0x28` to `0xB0` over the spin (-3 dB from about 10 kHz to 1 kHz on the bench). It
  comes on as the audio turns round and goes off with the mute command.
- **Echo (needs `dsp_echo`):** the brake's commands carry the delay (half a beat; a quarter below about
  81 BPM). Bit 14 beside the WAH bits then keeps the echo on under the low-pass, and bit 7 beside the
  mute keeps it on in the silence. The mute comes before the echo in the DSP, so only the repeats are
  left. The feedback is 0.5 in the spin, so the sum does not clip, and goes to 0.75 with one command
  in the pause: each repeat is then at three quarters of the last. Without
  `dsp_echo` none of these bits are sent.
- **Mute after an effect:** the DSP leaves the effect on the first mute command and mutes on the
  second, so the record stays almost still from the end of the spin until the deck is paused.
- **Stop:** muted, the mod presses REV (forward again) and then PLAY (pause). MAIN goes on sending
  commands in the pause, so the mute and the echo stay the mod's for fourteen beats, or until the deck is used.
- **Why 5x:** on the DSP bench steady reverse is clean to 7.9x if MAIN answers a block request at once,
  7x at 0.1 ms, 5x at 0.2 ms and 2.5x at 0.5 ms. MAIN's delay on a real deck has not been measured.

## Results in the emulator (recorded audio, 128 BPM)

- Peak about 3.9x, then 3.3, 2.4, 1.7, 1.0, 0.5, 0.1 at 100 ms steps. The speed curve starts at 5x, but
  the brake and the throw take up its first 90 ms.
- Against the same spin without the filter (noise, 7 to 11 kHz): -7 dB at 50 ms, -15 at 250, -26 at
  450. Below 1 kHz within about 4 dB until the last 100 ms.
- The deck is paused 13 to 25 ms after the spin's end, within a block or two of where it came to rest,
  and stays silent. With the echo the pause starts about 8 dB below the track and has died away in
  about 6 s.
- `tests/test_cdj850_backspin.py` repeats this alone, with slip mode armed and with the echo.

The emulator needs the DSP input clock fix (`esai_rx_master`); older ones feed the DSP at 1.8x at most.

## Not yet

Quantize; CD; CUE during the spin (the CUE key does nothing during play in the emulator, so it could
not be tried); a real deck.
