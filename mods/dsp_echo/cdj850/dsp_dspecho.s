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
;     bit 7 set, bits 8, 9 and 11 clear   echo on (bits 6..0 are not used yet)
;     anything else                       the routine returns at once: the output is bit-identical to stock
;   (bits 8, 9 and 11 select a stock jog effect; the depth byte alone is ignored by the stock program)
;
;   echo: out[n] = in[n] + 0.5 * out[n - 8192]   (feedback comb, 8192 frames = 185.8 ms, decays 6 dB a repeat)
;   buffer: X:0xC000..0xFFFF, 16384 words, left and right interleaved, circular (modulo addressing, m4)
;   X:0x1000..0x1002: write pointer and the saved r4 and m4 (free RAM that the stock program clears and never uses)
;
;   Registers: r4 and m4 are saved and restored; a and x1 are free at the hook; the stock interrupt handlers
;   save every register they use and do not touch r4 or m4.
        .org    0x0090
        .word   0x0a22c7, exit         ; jclr #7,y:$22,exit
        .word   0x0a22e8, exit         ; jset #8,y:$22,exit
        .word   0x0a22e9, exit         ; jset #9,y:$22,exit
        .word   0x0a22eb, exit         ; jset #11,y:$22,exit
        .word   0x647000, 0x001001     ; move r4,x:$001001
        .word   0x0454a4               ; movec m4,r4
        .word   0x647000, 0x001002     ; move r4,x:$001002
        .word   0x05f424, 0x003fff     ; movec #$003fff,m4
        .word   0x64f000, 0x001000     ; move x:$001000,r4
        .word   0x0ad46e               ; bset #14,r4
        .word   0x0ad46f               ; bset #15,r4
        .word   0x45e400               ; move x:(r4),x1
        .word   0x200051               ; TFR y0,a
        .word   0x0101f2               ; mac +x1,#1,a
        .word   0x565c00               ; move a,x:(r4)+
        .word   0x21c600               ; move a,y0
        .word   0x45e400               ; move x:(r4),x1
        .word   0x200071               ; TFR y1,a
        .word   0x0101f2               ; mac +x1,#1,a
        .word   0x565c00               ; move a,x:(r4)+
        .word   0x21c700               ; move a,y1
        .word   0x647000, 0x001000     ; move r4,x:$001000
        .word   0x64f000, 0x001002     ; move x:$001002,r4
        .word   0x04d4a4               ; movec r4,m4
        .word   0x64f000, 0x001001     ; move x:$001001,r4
exit:   .word   0x4e5813               ; CLR a y0,y:(r0)+
        .word   0x00000c               ; RTS {}
