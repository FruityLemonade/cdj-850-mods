; SPDX-License-Identifier: GPL-2.0-or-later
; dsp_echo: a stereo echo for the CDJ-850 audio DSP (DSP56371, MAIN 1.13, SHI segment 4).
;
; Hand assembled (no DSP56300 assembler is needed or used): every instruction is listed as its
; 24-bit opcode words, with the mnemonic as scripts/dsp/dis563.py (cdj-850-emulator) decodes it.
; make_bin.py turns this file into dsp_dspecho.bin (big-endian 24-bit words, loaded at .org).
;
; The hook (patch.py) replaces P:0895, `CLR a y0,y:(r0)+`, with `JSR $0080`. P:0895 is the last stage of
; the output path: y0 and y1 hold the left and right sample that are about to go to the ESAI TX ring
; (a is cleared by the replaced instruction and x1 is loaded by the next one, so both are free here).
;
;   word 0 of the SHI command, low 16 bits (Y:$22):
;     bit 14 clear, bits 8, 9 and 11 clear              the depth byte is the echo's:
;       10llllll   echo on; the low 6 bits of the delay, kept until the high half comes
;       11hhhhhh   echo on; the high 6 bits: delay = (high x 64 + low) x 4 frames, up to 16380 (371 ms)
;       01ffffff   echo on; the feedback, 1/64 each (0 at boot: MAIN sends it with every delay)
;       001xxxxx   tail: the repeats ring on with the delay and the feedback they have, the track plays
;                  on top and is not repeated any more
;     bit 14 set and bit 11 clear, or bits 14, 11 and 7 set   hold: echo on with the delay it has. The first
;       goes with an effect (WAH + bit 14, for the backspin), the second is TRANS's mute with bit 7: the
;       mute is upstream of this stage, so the repeats go on alone
;     anything else                       the output is not touched, the echo is off
;   (bits 8, 9 and 11 select a stock jog effect; the stock program ignores bit 14 beside an effect, and the
;   depth byte without one. Bits 12 and 14 alone are not free: a change restarts its speed ramp. Leaving an
;   effect it fades it out on the old word, then clears bits 8, 9, 11)
;
;   echo: out[n] = in[n] + feedback * out[n - delay]   (comb; the sum is limited)
;   tail: echo[n] = feedback * echo[n - delay], out[n] = in[n] + echo[n]
;   A new delay is taken in one step while the echo is silent: its level (the feedback) falls to nothing in
;   about 8 ms, the delay changes, and the level comes back in 2 ms. So the pitch never moves and nothing
;   clicks. A new feedback is reached the same smooth way.
;   After switching on, the echo is silent until `delay` + 2048 frames have gone by: nothing older than the
;   switch-on is heard, and MAIN's first values are in.
;
;   buffer: left X:0xC000..0xFFFF, right Y:0xC000..0xFFFF, 16384 frames
;   X:0x1000 last slot written, 0x1001 saved r4, 0x1002 low half, 0x1003 target delay, 0x1004 delay in use,
;   0x1005 frames recorded since switch-on (from -2048, stops at 0x4000), 0x1006 feedback, 0x1007 saved r5,
;   0x1008 saved x0, 0x1009 the level in use; X:0x1700 and Y:0x1700 are read as 0
;   (all of it RAM that the stock program clears at boot and never uses)
;
;   Registers: r4, r5 and x0 are saved and restored; a and x1 are free at the hook; the stock interrupt
;   handlers save every register they use and do not touch r4 and r5.
        .org    0x0080
        .word   0x647000, 0x001001     ; move r4,x:$001001
        .word   0x657000, 0x001007     ; move r5,x:$001007
        .word   0x447000, 0x001008     ; move x0,x:$001008
        .word   0x0a22ce, normal       ; jclr #14,y:$22,normal
        .word   0x0a22cb, count        ; jclr #11,y:$22,count  -- hold (also while the DSP fades the effect out)
        .word   0x0a22e7, count        ; jset #7,y:$22,count  -- hold through the mute; else TRANS's own mute
off:    .word   0x56f400, 0xfff800     ; move #$fff800,a  -- -2048: 46 ms for MAIN's first values to come in
        .word   0x547000, 0x001005     ; move a1,x:$001005
        .word   0x0c0000+done          ; jmp done
normal: .word   0x0a22e8, off          ; jset #8,y:$22,off  -- a stock jog effect has the word
        .word   0x0a22e9, off          ; jset #9,y:$22,off  -- a stock jog effect has the word
        .word   0x0a22eb, off          ; jset #11,y:$22,off  -- a stock jog effect has the word
        .word   0x5ea200               ; move y:$22,a
        .word   0x017f86               ; and #$3f,a  -- 6 bits of a value
        .word   0x0a22e7, half         ; jset #7,y:$22,half
        .word   0x0a22e6, feed         ; jset #6,y:$22,feed
        .word   0x0a22c5, off          ; jclr #5,y:$22,off
        .word   0x0c0000+count         ; jmp count  -- tail
feed:   .word   0x0c1d22               ; asl #17,a,a  -- 1/64 -> fraction
        .word   0x547000, 0x001006     ; move a1,x:$001006
        .word   0x0c0000+count         ; jmp count
half:   .word   0x0a22e6, high         ; jset #6,y:$22,high
        .word   0x547000, 0x001002     ; move a1,x:$001002  -- low half: keep it for the high half
        .word   0x0c0000+count         ; jmp count
high:   .word   0x0c1d0c               ; asl #6,a,a
        .word   0x45f000, 0x001002     ; move x:$001002,x1
        .word   0x200062               ; OR x1,a
        .word   0x0c1d04               ; asl #2,a,a  -- units of 4 frames
        .word   0x547000, 0x001003     ; move a1,x:$001003  -- target delay, frames
count:  .word   0x45f000, 0x001004     ; move x:$001004,x1  -- delay in use
        .word   0x56f000, 0x001003     ; move x:$001003,a
        .word   0x200065               ; CMP x1,a
        .word   0x56f000, 0x001006     ; move x:$001006,a  -- the level goes to the feedback,
        .word   0x0ea000+level         ; jeq level
        .word   0x200013               ; CLR a  -- or to 0 while another delay waits
level:  .word   0x44f000, 0x001009     ; move x:$001009,x0
        .word   0x200044               ; SUB x0,a
        .word   0x0c1c0a               ; asr #5,a,a  -- 1/32 of the way each frame
        .word   0x200040               ; ADD x0,a
        .word   0x547000, 0x001009     ; move a1,x:$001009
        .word   0x218400               ; move a1,x0  -- for the mix
        .word   0x017f85               ; cmp #$3f,a
        .word   0x0e7000+tick          ; jgt tick
        .word   0x56f000, 0x001003     ; move x:$001003,a  -- silent: take the new delay
        .word   0x547000, 0x001004     ; move a1,x:$001004
tick:   .word   0x56f000, 0x001005     ; move x:$001005,a  -- frames recorded since echo on
        .word   0x014180               ; add #$01,a
        .word   0x0140c5, 0x004000     ; cmp #$004000,a
        .word   0x0e7000+full          ; jgt full
        .word   0x547000, 0x001005     ; move a1,x:$001005
full:   .word   0x200065               ; CMP x1,a
        .word   0x0e7000+read          ; jgt read
        .word   0x64f400, 0x001700     ; move #$001700,r4  -- nothing recorded that far back yet: 0 in X and Y
        .word   0x0c0000+mix           ; jmp mix
read:   .word   0x56f000, 0x001000     ; move x:$001000,a
        .word   0x014180               ; add #$01,a  -- this frame's slot
        .word   0x200064               ; SUB x1,a  -- less the delay
        .word   0x0140c6, 0x003fff     ; and #$003fff,a
        .word   0x0140c2, 0x00c000     ; or #$00c000,a
        .word   0x219400               ; move a1,r4
mix:    .word   0x56f000, 0x001000     ; move x:$001000,a
        .word   0x014180               ; add #$01,a  -- next slot, 0xC000..0xFFFF
        .word   0x0140c6, 0x003fff     ; and #$003fff,a
        .word   0x0140c2, 0x00c000     ; or #$00c000,a
        .word   0x547000, 0x001000     ; move a1,x:$001000
        .word   0x219500               ; move a1,r5
        .word   0x45e400               ; move x:(r4),x1  -- left
        .word   0x4de4a1               ; MPYR +x1,x0,a  y:(r4),x1  -- left echo; right
        .word   0x566550               ; ADD y0,a  a,x:(r5)  -- record the echo alone
        .word   0x21c6a1               ; MPYR +x1,x0,a  a,y0  -- in + echo, limited; right echo
        .word   0x5e6570               ; ADD y1,a  a,y:(r5)
        .word   0x21c700               ; move a,y1
        .word   0x0a22ee, rec          ; jset #14,y:$22,rec
        .word   0x0a22e7, rec          ; jset #7,y:$22,rec
        .word   0x0a22e6, rec          ; jset #6,y:$22,rec
        .word   0x0c0000+done          ; jmp done  -- tail: that was all
rec:    .word   0x466500               ; move y0,x:(r5)  -- record the output
        .word   0x4f6500               ; move y1,y:(r5)
done:   .word   0x64f000, 0x001001     ; move x:$001001,r4
        .word   0x65f000, 0x001007     ; move x:$001007,r5
        .word   0x44f000, 0x001008     ; move x:$001008,x0
        .word   0x4e5813               ; CLR a y0,y:(r0)+  -- the replaced instruction
        .word   0x00000c               ; RTS {}
