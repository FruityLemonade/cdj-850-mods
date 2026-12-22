; SPDX-License-Identifier: GPL-2.0-or-later
; dsp_echo: a stereo echo for the CDJ-850 audio DSP (DSP56371, MAIN 1.13, SHI segment 4).
;
; Hand assembled (no DSP56300 assembler is needed or used): every instruction is listed as its
; 24-bit opcode words, with the mnemonic as scripts/dsp/dis563.py (cdj-850-emulator) decodes it.
; make_bin.py turns this file into dsp_dspecho.bin (big-endian 24-bit words, loaded at .org).
;
; The hook (patch.py) replaces P:0895, `CLR a y0,y:(r0)+`, with `JSR $0090`. P:0895 is the last stage of
; the output path: y0 and y1 hold the left and right sample that are about to go to the ESAI TX ring
; (a is cleared by the replaced instruction and x1 is loaded by the next one, so both are free here).
;
;   word 0 of the SHI command, low 16 bits (Y:$22):
;     bit 14 clear, bit 7 set, bits 8, 9 and 11 clear   echo on, and bits 6..0 carry half of the delay:
;       bit 6 clear   bits 5..0 = the low 6 bits, kept until the high half comes
;       bit 6 set     bits 5..0 = the high 6 bits: delay = (high x 64 + low) x 4 frames, up to 16380 (371 ms)
;     bit 14 set and bit 11 clear, or bits 14, 11 and 7 set   hold: echo on with the delay it has. The first
;       goes with an effect (WAH + bit 14, for the backspin), the second is TRANS's mute with bit 7: the
;       mute is upstream of this stage, so the repeats go on alone
;     anything else                       the output is not touched, the echo is off
;   (bits 8, 9 and 11 select a stock jog effect; the stock program ignores bit 14 without bit 11, and the
;   depth byte without an effect. Leaving an effect it fades it out on the old word, then clears bits 8, 9, 11)
;
;   echo: out[n] = in[n] + 0.5 * out[n - delay]   (feedback comb, 6 dB down a repeat; the sum is limited)
;   A new delay is reached one frame of delay per 16 frames, so a tempo change glides instead of clicking.
;   After switching on, the echo is silent until `delay` + 2048 frames have gone by: nothing older than the
;   switch-on is heard, and MAIN's first pair of halves is in (it takes the target at once while silent).
;
;   buffer: left X:0xC000..0xFFFF, right Y:0xC000..0xFFFF, 16384 frames
;   X:0x1000 last slot written, 0x1001 saved r4, 0x1002 low half, 0x1003 target delay, 0x1004 delay in use,
;   0x1005 frames recorded since switch-on (from -2048, stops at 0x4000); X:0x1700 and Y:0x1700 are read as 0
;   (all of it RAM that the stock program clears at boot and never uses)
;
;   Registers: r4 is saved and restored; a and x1 are free at the hook; the stock interrupt handlers
;   save every register they use and do not touch r4.
        .org    0x0090
        .word   0x647000, 0x001001     ; move r4,x:$001001
        .word   0x0a22ce, normal       ; jclr #14,y:$22,normal
        .word   0x0a22cb, count        ; jclr #11,y:$22,count  -- hold (also while the DSP fades the effect out)
        .word   0x0a22e7, count        ; jset #7,y:$22,count  -- hold through the mute
        .word   0x0c0000+off           ; jmp off  -- TRANS's own mute
normal: .word   0x0a22c7, off          ; jclr #7,y:$22,off  -- echo wanted?
        .word   0x0a22e8, off          ; jset #8,y:$22,off  -- a stock jog effect has the word
        .word   0x0a22e9, off          ; jset #9,y:$22,off  -- a stock jog effect has the word
        .word   0x0a22eb, off          ; jset #11,y:$22,off  -- a stock jog effect has the word
        .word   0x5ea200               ; move y:$22,a
        .word   0x017f86               ; and #$3f,a  -- 6 bits of the delay
        .word   0x0a22e6, high         ; jset #6,y:$22,high
        .word   0x547000, 0x001002     ; move a1,x:$001002  -- low half: keep it for the high half
        .word   0x0c0000+count         ; jmp count
high:   .word   0x0c1d0c               ; asl #6,a,a
        .word   0x45f000, 0x001002     ; move x:$001002,x1
        .word   0x200062               ; OR x1,a
        .word   0x0c1d04               ; asl #2,a,a  -- units of 4 frames
        .word   0x547000, 0x001003     ; move a1,x:$001003  -- target delay, frames
count:  .word   0x56f000, 0x001005     ; move x:$001005,a  -- frames recorded since echo on
        .word   0x014180               ; add #$01,a
        .word   0x0140c5, 0x004000     ; cmp #$004000,a
        .word   0x0e7000+full          ; jgt full
        .word   0x547000, 0x001005     ; move a1,x:$001005
full:   .word   0x45f000, 0x001004     ; move x:$001004,x1  -- delay in use
        .word   0x200065               ; CMP x1,a
        .word   0x0e7000+glide         ; jgt glide
        .word   0x56f000, 0x001003     ; move x:$001003,a  -- nothing recorded that far back yet:
        .word   0x547000, 0x001004     ; move a1,x:$001004  -- take the target at once
        .word   0x64f400, 0x001700     ; move #$001700,r4  -- and echo silence (0 in X and Y)
        .word   0x0c0000+mix           ; jmp mix
glide:  .word   0x56f000, 0x001000     ; move x:$001000,a
        .word   0x014f86               ; and #$0f,a
        .word   0x0e2000+read          ; jne read  -- one frame of delay per 16 frames
        .word   0x56f000, 0x001003     ; move x:$001003,a
        .word   0x200064               ; SUB x1,a
        .word   0x0ea000+read          ; jeq read
        .word   0x0e9000+less          ; jlt less
        .word   0x200061               ; TFR x1,a
        .word   0x014180               ; add #$01,a
        .word   0x0c0000+step          ; jmp step
less:   .word   0x200061               ; TFR x1,a
        .word   0x014184               ; sub #$01,a
step:   .word   0x547000, 0x001004     ; move a1,x:$001004
read:   .word   0x56f000, 0x001000     ; move x:$001000,a
        .word   0x014180               ; add #$01,a  -- this frame's slot
        .word   0x200064               ; SUB x1,a  -- less the delay
        .word   0x0140c6, 0x003fff     ; and #$003fff,a
        .word   0x0140c2, 0x00c000     ; or #$00c000,a
        .word   0x219400               ; move a1,r4
mix:    .word   0x45e400               ; move x:(r4),x1  -- left echo
        .word   0x200051               ; TFR y0,a
        .word   0x0101f2               ; mac +x1,#1,a  -- in + echo/2
        .word   0x21c600               ; move a,y0  -- limited
        .word   0x4de400               ; move y:(r4),x1  -- right echo
        .word   0x200071               ; TFR y1,a
        .word   0x0101f2               ; mac +x1,#1,a
        .word   0x21c700               ; move a,y1
        .word   0x56f000, 0x001000     ; move x:$001000,a
        .word   0x014180               ; add #$01,a  -- next slot, 0xC000..0xFFFF
        .word   0x0140c6, 0x003fff     ; and #$003fff,a
        .word   0x0140c2, 0x00c000     ; or #$00c000,a
        .word   0x547000, 0x001000     ; move a1,x:$001000
        .word   0x219400               ; move a1,r4
        .word   0x466400               ; move y0,x:(r4)  -- record the output
        .word   0x4f6400               ; move y1,y:(r4)
        .word   0x64f000, 0x001001     ; move x:$001001,r4
        .word   0x0c0000+exit          ; jmp exit
off:    .word   0x56f400, 0xfff800     ; move #$fff800,a  -- -2048: 46 ms for MAIN's first delay to come in
        .word   0x547000, 0x001005     ; move a1,x:$001005
exit:   .word   0x4e5813               ; CLR a y0,y:(r0)+  -- the replaced instruction
        .word   0x00000c               ; RTS {}
