# backspin (CDJ-850 MAIN 1.13): the same backspin every time, back in time

Prototype, default off, USB only. Tested in the emulator only, not on a real deck.

| On the deck | What happens |
|---|---|
| hold BEAT SELECT, press REV while playing | the track is braked and thrown back at up to 5x, runs down over two beats, one beat is silent, and the track comes in again where it would have been |
| the same early in the track | a slower throw (down to 2x) if there is too little track behind; `NO SPIN` if not even that fits |
| the same while paused or already in reverse | `NO SPIN` |
| PLAY/PAUSE during the spin | the spin ends and the deck pauses; the next PLAY goes forward from there |
| REV alone | stock |

The beats follow the track's BPM and the pitch fader (130 BPM if the track has none). The jog effects
and the DSP echo are off while it spins. `loop_roll`'s slip mode stands aside.

## How it works

- **Reverse:** the mod presses the stock REV key itself. The stock feeder then plays the PCM ring
  backwards, one block per DSP request, as fast as SHI word 1 (the speed) says.
- **Speed and mute:** the shared SHI send hook (`c850_shi_send`, pool `0x0C014EDC`) puts the spin's
  speed and later the mute into each command, and leaves the player's own words alone.
- **Return:** a shadow playhead (`c850_slip`, shared with `loop_roll`) runs on. In the silence the
  read pointer jumps to it, is measured again once the DSP has settled, and is corrected by
  whole blocks (1.9 ms).
- **Why 5x:** on the DSP bench steady reverse is clean to 7.9x if MAIN answers a block request at once,
  7x at 0.1 ms, 5x at 0.2 ms and 2.5x at 0.5 ms. MAIN's delay on a real deck has not been measured.

## Results in the emulator (recorded audio, 128 BPM)

- Peak about 4.4x, then 3, 2, 1.4, 0.8, 0.3 at 100 ms steps.
- The return was 0.1 to 1.2 ms from where the track would have been, at 0 % and +2.55 %.
- `tests/test_cdj850_backspin.py` repeats this with slip mode off and armed (limit 2 ms).

The emulator needs the DSP input clock fix (`esai_rx_master`); older ones feed the DSP at 1.8x at most.

## Not yet

The low-pass that closes during the spin and the echo at its end; quantize; CD; CUE during the spin
(the CUE key does nothing during play in the emulator, so it could not be tried); a real deck.
