# dsp_echo (CDJ-850, MAIN 1.13, prototype)

A stereo echo inside the DSP56371 audio program. MAIN uploads that program at every boot (SHI,
segment 4 = `P:0000..0EEF`), so it can be patched like MAIN itself. Off by default.

## What it does

`P:0895` is the last stage of the steady-state output path: `CLR a y0,y:(r0)+`, with `y0`/`y1` the
left and right samples headed for the ESAI TX ring. It becomes `JSR $0090`. The routine at `P:0090`
(unused vector space; `P:0080..00FD` is free) runs this when enabled:

    out[n] = in[n] + 0.5 * out[n - 8192]      (per channel)

8192 frames = 185.8 ms at 44.1 kHz. The delay line is a 16384-word ring (8192 per channel) at
`X:0xC000..0xFFFF`, which the stock program never touches (checked by tracing clean, JET, WAH,
BUBBLE and ROLL). The state (pointer, saved `r4`/`m4`) sits at `X:0x1000..0x1002`. `r4`/`m4` are saved
and restored; the interrupt handlers do not use them. `a` and `x1` are free at the hook.

## Control

Enabled when SHI word 0 (`Y:$22`) has bit 7 set and bits 8, 9 and 11 clear (the stock effect select
and the depth-byte-only case, which is bit-identical to no effect in stock). So `0x0080` in the low
16 bits with no effect bits turns it on; `0x0000` is stock. Nothing in MAIN sends it yet: it needs a
`jog_fx`-style hook.

## Verified (emulator DSP core, interpreter and JIT)

- Echo off: output bit-identical to stock.
- Echo on: L = R, lag exactly 8192 frames, gain 0.494; residual to the model 0.2 LSB after the first
  0.5 s.
- Cost estimate 10-20 instructions per slot (about 2040 per slot at 180 MHz is assumed, not
  confirmed; stock needs 320-640 by emulator sweep). Not measured on hardware.

## Caveats

- The tail keeps decaying while paused (the stage runs every frame), and the buffer is not cleared on
  disable, so stale echo can replay on re-enable.
- Real chip RAM sizes come from the segment-2 clear ranges, not the datasheet PDF.
- Not tested on hardware.

## Files

`dsp_dspecho.s` is the opcode listing (annotated), `make_bin.py` builds `dsp_dspecho.bin` from it
(`--check` verifies), `patch.py` declares the `DspMod`.
