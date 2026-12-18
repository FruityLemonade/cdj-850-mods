# SPDX-License-Identifier: GPL-2.0-or-later
"""hires on the CDJ-350 MAIN 1.14: 96 kHz and 88.2 kHz WAV and AIFF.

* hires: EntryRedirect on track_check_rate (0x0C084886, sole caller at
  0x0C08390C). Accepts WAV/AIFF at rate index 0 (96000) or 1 (88200).
* hires_rate_init: pool 0x0C0B426C (pcm_rate_init 0x0C0E4ED8).
* hires_rate_copy: pool 0x0C0B4284 (pcm_rate_copy 0x0C0E4EFE) -> c350_rate_copy
  (shared with pcm_zero_copy).
* hires_wav_tags: wav_tag_read at 0x0C0801FC (cmp/eq -> cmp/ge on 48000).
* hires_aiff_tags: aiff_tag_read at 0x0C080750 (cmp/eq -> cmp/ge on 48000).
"""
from sigpatch import Anchor, DataPatch, Edit, EntryRedirect, PoolRedirect

PAYLOAD_COMMON = ('c350_rate',)


def _redirect(what, sig, index, old, routine):
    return PoolRedirect(what=what, target='main', fw_versions=('1.14',),
                        anchor=Anchor(sig=sig, index=index, literal=True),
                        old=old, routine='payload:' + routine)


MODS = {
    # 0x0C084886: movu.w @(826,r4),r0; mov #-5,r2; mov.l @(0x0C0848F4),r1; shld r2,r0; and #15,r0
    'hires': EntryRedirect(
        what='96/88.2 kHz WAV/AIFF: sample-rate check called through the payload',
        target='main', fw_versions=('1.14',),
        anchor=Anchor(sig=[0xC90F, 0x4008, 0x051E, 0x504F, 0x8801], index=-5, literal=False),
        old=bytes.fromhex('3041919de2fbd119402d'),
        routine='payload:hires_track_check_rate',
        stock='payload:hires_track_check_rate_stock',
        pcrel=((3, 0x0C176EB4),)),
    # usb_decode_fill 0x0C0B411A: bsr; nop; mov r11,r4; mov.l @(0x0C0B426C),r7; jsr @r7; mov #0,r11; mov.l
    'hires_rate_init': _redirect(
        '96/88.2 kHz WAV/AIFF: rate setup for the decimated stream',
        [0xB1A2, 0x0009, 0x64B3, 0xD752, 0x470B, 0xEB00, 0xD252], 3,
        0x0C0E4ED8, 'hires_pcm_rate_init'),
    # usb_decode_fill 0x0C0B41EA: same pool word as pcm_zero_copy
    'hires_rate_copy': _redirect(
        '96/88.2 kHz WAV/AIFF: halfband decimation by 2 before the stock copy',
        [0xD423, 0x55F4, 0x34AC, 0x57F1, 0xDA24, 0x4A0B, 0xE602], 4,
        0x0C0E4EFE, 'c350_rate_copy'),
    # wav_tag_read 0x0C0801FC: cmp/eq r13,r0; bt/s; mov r0,r14; movi20 #48000,r13; cmp/eq -> cmp/ge
    'hires_wav_tags': DataPatch(
        what='96/88.2 kHz WAV/AIFF: WAV tag reader accepts rates from 48000 up (title)',
        target='main', fw_versions=('1.14',),
        table=bytes.fromhex('30d08d066e030d00bb80'), before=0, reach=14,
        edits=(Edit(bytes.fromhex('3ed08901'), bytes.fromhex('3ed38901')),)),
    # aiff_tag_read 0x0C080750: bt/s; lds r7,fpscr; movi20 #48000,r6; cmp/eq -> cmp/ge
    'hires_aiff_tags': DataPatch(
        what='96/88.2 kHz WAV/AIFF: AIFF tag reader accepts rates from 48000 up (title)',
        target='main', fw_versions=('1.14',),
        table=bytes.fromhex('8d06476a0600bb80'), before=0, reach=12,
        edits=(Edit(bytes.fromhex('34608901'), bytes.fromhex('34638901')),)),
}
