# SPDX-License-Identifier: GPL-2.0-or-later
"""cached_decode_buf on the CDJ-350 MAIN 1.14: the USB decode buffer is cached.

On the CDJ-350, usb_decode_fill loads the uncached decode-buffer alias
0x2DFE0000 from a single literal word at 0x0C0B4278 (read both at 0x0C0B4130
for the decoder write and at 0x0C0B41EA for pcm_rate_copy's source). Changing
it to the cached alias 0x0DFE0000 caches both write and read with no DMA
aliasing. No payload and no loader needed.
"""
from sigpatch import DataPatch, Edit

MODS = {
    # pool 0x0C0B4270..: 0CD3E6E0, 0C0DCA0E, 2DFE0000 (decode buffer), 0C056098, 0C0FA9E4
    'cached_decode_buf': DataPatch(
        what='USB decode: decoders and pcm_rate_copy use the cached decode buffer alias',
        target='main',
        fw_versions=('1.14',),
        table=bytes.fromhex('0cd3e6e00c0dca0e'),
        before=0,
        reach=12,
        edits=(Edit(bytes.fromhex('2dfe0000'), bytes.fromhex('0dfe0000')),),
    ),
}
