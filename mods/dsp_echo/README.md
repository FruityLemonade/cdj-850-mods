# dsp_echo (CDJ-850, MAIN 1.13, prototype)

A stereo echo inside the DSP56371 audio program, in time with the track. MAIN uploads that program at
every boot (SHI, segment 4 = `P:0000..0EEF`), so it can be patched like MAIN itself. Off by default.

| On the deck | What happens |
|---|---|
| CDJ jog mode: hold BEAT SELECT, press REV | the echo is armed (`ECHO ON`), the same again: disarmed (`ECHO OFF`). Off at power-on, not saved |
| touch the jog while the track plays | the echo sounds until the release, then its last repeats ring out over the track (about 2.3 s at 128 BPM and the middle setting) |
| turn it forward while touched ([`jog_fx`](../jog_fx/README.md) in the build) | faster repeats, in steps on the beat: 1/2, 1/4, 1/8, 1/16 beat, with a little more feedback so they last |
| turn it backwards while touched | the repeats stay at 1/2 beat and ring longer: 0.5 up to 0.8 of the level each. About one turn from one end to the middle |
| BEAT 8 while armed (needs `jog_fx`) | `HOLD ON`: the echo goes on as set without a hand on the jog; again: `HOLD OFF` |
| change to VINYL jog mode | the echo is disarmed |
| VINYL jog mode: hold BEAT SELECT, press REV | not the echo's: [`backspin`](../backspin/README.md), which uses the echo for its tail, or stock |

With `jog_fx` the echo is one of its effects: one effect at a time, a new track disarms it, turns of the
touched jog do not bend the pitch, and the BEAT keys are effect keys while it is armed. The combo arms FX
mode for that if it was off, and takes it away again. BEAT 1, 2 and 4 are lit together while the echo is
armed and blink while it sounds. Another effect cuts the last repeats. Each touch starts from the middle setting.
Without `jog_fx` there is no HOLD, and a turn bends the pitch as in stock and does not change the echo.

## What it does

    out[n]  = in[n] + feedback * out[n - delay]                                 (per channel)
    echo[n] = feedback * echo[n - delay],  out[n] = in[n] + echo[n]             (the tail)

The delay is **half a beat at the tempo heard**: base BPM (`0x0C9D23EC`) times the pitch
(`0x0CE6CA50`). At 128.0 BPM that is 10336 frames, 234 ms. The buffer holds 16380 frames (371 ms), so
below 80.8 BPM the echo is a quarter beat (below 40.4 an eighth). Without a BPM it is 130.0, as for
`jog_fx`'s ROLL. The jog halves it up to three times. Jog bends and scratching do not change the delay.

A new delay is taken in one step, so the pitch of the repeats never moves: the DSP lets the echo's level
fall to nothing in about 8 ms, changes the delay and brings the level back in 2 ms. MAIN sends a jog step at
once and the change of a moving tempo fader at most four times a second.

## The DSP side (`dspecho`)

`P:0895` is the last stage of the steady-state output path: `CLR a y0,y:(r0)+`, with `y0`/`y1` the
left and right samples headed for the ESAI TX ring. It becomes `JSR $0080`; the 126-word routine is at
`P:0080..00FD`, all of the unused vector space.

- The left channel is recorded in `X:0xC000..0xFFFF` and the right in `Y:0xC000..0xFFFF`, which the
  stock program never touches (checked by tracing clean, JET, WAH, BUBBLE and ROLL). The state is at
  `X:0x1000..0x1009`.
- `r4`, `r5` and `x0` are saved and restored; `a` and `x1` are free at the hook.
- After switching on, the echo stays silent for the delay plus 2048 frames (46 ms), so nothing recorded
  before is replayed.

**Control: SHI word 0** (`Y:$22`), low 16 bits. The stock program ignores the depth byte while no jog
effect is selected, so the echo uses it:

| Bits | Meaning |
|---|---|
| 14 | set with bit 11 clear (WAH + bit 14), or with bits 11 and 7 (TRANS's mute + bit 7): hold, the echo stays on with the delay it has. Stock ignores both. The mute is upstream, so the repeats ring on alone |
| 11, 9, 8 | any set otherwise: a jog effect has the word, no echo |
| 7..0 = `10llllll` | echo on; the low 6 bits of the delay (kept until the high half comes), in units of 4 frames |
| `11hhhhhh` | echo on; the high 6 bits |
| `01ffffff` | echo on; the feedback, in 1/64 |
| `001xxxxx` | the tail: repeats only, nothing new goes in |
| 0 | off |

Bits 12 and 14 cannot be used without an effect: a change of either restarts the stock program's speed
ramp. [bench]

## The MAIN side (`dsp_echo_send`)

`payload/dsp_echo.c` runs before each runtime SHI send in deck playback (pool `0x0C014EDC`, about every
9.3 ms) and sends the two halves and the feedback in turn, all from one calculation, so a new delay is in
the DSP after three sends. The task also sends out of turn (`0x0C005F24`, pools
`0x0C0149F4` and `0x0C01543C`); a stock word there would end the echo, so those go through
`c850_shi_send_now`. The pool word points at the shared `c850_shi_send`
(`mods/payload/common/c850_shi_send.c`), which `jog_fx` uses too. While a jog effect is on, the word is
its own and the echo stops.

## Verified

In the emulator's DSP core alone, white noise in, real 1.13 program:

- Echo off: bit-identical to stock. JET, WAH and BUBBLE selected during playback: bit-identical too. (An
  effect that is already selected when the DSP starts can differ for its first 0.1 to 0.4 s: any
  change in timing does that, also a hook that does nothing.)
- Echo on at delays of 4096, 10336 and 16380 frames, feedback 0.5 and 0.8: `out = in + feedback *
  out[-delay]` within one 16-bit step, L = R.
- The tail: `echo = feedback * echo[-delay]` within one step, and what plays meanwhile is not repeated.
- Hold: through WAH and then the mute, `out = 0.5 * out[-delay]` within one step; the bits change
  nothing in the stock program.
- A new delay: at every moment the echo is a repeat at the old or the new delay, never one in between;
  switching off and on again replays nothing old.

In the whole emulated deck (stock MAIN 1.13, a white-noise track, the echo switched on),
the delay measured in the recorded sound: 10176 frames without a BPM, 10336 at 128.0, 10080 with the
fader at +2.55 %, no echo once off. The same with `jog_fx` in the build.

## Caveats

- Not tested on hardware. The free memory was found in the emulator and from the program's own clear
  loops, not on a real chip.
- The echo is added to the full dry signal, so a loud track is limited (it does not wrap).
- The tail keeps decaying while paused (the stage runs every frame). Another jog effect cuts it.
- The echo is as long as half a beat but is not placed on the beat grid: what is on the beat repeats
  on the half beat.
- On a track without a beat grid the BPM is the deck's own counter, and the delay follows it when it
  wanders.
- In PC mode (USB audio) MAIN ignores the word, so there is no echo.

## Files

`cdj850/dsp_dspecho.s` is the annotated opcode listing, `cdj850/make_bin.py` builds
`dsp_dspecho.bin` from it (`--check` verifies), `cdj850/payload/dsp_echo.c` is MAIN's half,
`cdj850/patch.py` declares both. Tests: `tests/test_cdj850_dsp_echo.py`.
