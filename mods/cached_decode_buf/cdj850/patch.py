# SPDX-License-Identifier: GPL-2.0-or-later
"""cached_decode_buf on the CDJ-850 MAIN 1.13: the USB decode buffer is cached.

usb_decode_fill (0x0C0BF6BA) hands every USB decoder (WAV, MP3, AAC, AIFF,
FLAC's virtual WAV) the buffer usb_pcm_decode_buf through its uncached alias
0x2DFE0000, then passes the same alias plus the trim offset to pcm_rate_copy
(0x0C0F95E6). Every decoded halfword is so written and read again over the
66 MHz SDRAM bus with no cache in between, although no DMA channel ever
touches 0x0DFE0000..0x0DFFFFFF (SSI reads on-chip RAM, USB DMA has its own
purged buffers, the CD DMA ring ends at 0x2DFDFFFF).

The address is in exactly two literal words of MAIN, both in usb_decode_fill:

* cached_decode_buf: 0x0C0BF81C, loaded at 0x0C0BF756 into the frame slot
  @(8,r15) that usb_decoder_read (0x0C058C80) writes into and the short-block
  memset (0x0C1106EC, at 0x0C0BF858) pads.
* cached_decode_buf_rate: 0x0C0BFA48, loaded at 0x0C0BF88C as the source of
  pcm_rate_copy.

Each 2D FE 00 00 becomes 0D FE 00 00. The two must go together: with one
alone the decoder writes one alias and the copy reads the other. Nothing else
in MAIN holds a pointer into 0x2DFE0000..0x2DFFFFFF, so no reader is left on
the uncached alias. The words sit between other pool words, in the USB decode
task, outside the boot-critical closure (tests/test_cdj850_cached_decode_buf.py).
No payload and no loader needed. Compatible with hires (which owns the pool
word 0x0C0BFA4C between the two tables), wav_one_pass and wav_swap_half.
"""
from sigpatch import DataPatch, Edit

_EDIT = (Edit(bytes.fromhex('2dfe0000'), bytes.fromhex('0dfe0000')),)

MODS = {
    # pool 0x0C0BF81C..: 2DFE0000 (decode buffer), 0CE541BC (staging), 0C08F58C
    'cached_decode_buf': DataPatch(
        what='USB decode: decoders write the decode buffer through its cached alias',
        target='main',
        fw_versions=('1.13',),
        table=bytes.fromhex('0ce541bc0c08f58c'),
        before=4,
        reach=4,
        edits=_EDIT,
    ),
    # pool 0x0C0BFA48..: 2DFE0000 (rate copy source), 0C0F95E6 (pcm_rate_copy,
    # hires redirects it), 0CE5A9EC, 0CE541BC
    'cached_decode_buf_rate': DataPatch(
        what='USB decode: pcm_rate_copy reads the decode buffer through its cached alias',
        target='main',
        fw_versions=('1.13',),
        table=bytes.fromhex('0ce5a9ec0ce541bc'),
        before=8,
        reach=4,
        edits=_EDIT,
    ),
}
