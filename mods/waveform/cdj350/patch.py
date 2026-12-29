# SPDX-License-Identifier: GPL-2.0-or-later
"""waveform on the CDJ-350 MAIN 1.14: a scrolling waveform under the title.

Code is C in payload/waveform.c (shared SDRAM payload); the patches are two
pool-word redirects, no cave bytes.

* waveform: pool 0x0C05FCB4 (the phase meter 0x0C0675CC, read at 0x0C05FC74 in
  the display pass): draws the title and the waveform into the two rows of 5x7
  cells while a waveform view is chosen, else the stock meter.
* waveform_scroll: pool 0x0C0C9048 (info_page_scroll 0x0C0D664A, read at
  0x0C0C8F8A), shared with info_order through payload/common/c350_info.c: the
  waveform views follow the phase meter on the INFO rotary.
"""
from sigpatch import Anchor, PoolRedirect

PAYLOAD_COMMON = ('c350_info',)


def _redirect(what, sig, index, old, routine):
    return PoolRedirect(what=what, target='main', fw_versions=('1.14',),
                        anchor=Anchor(sig=sig, index=index, literal=True),
                        old=old, routine='payload:' + routine)


MODS = {
    # 0x0C05FC6C: mov #1,r5; mov #0,r6; bsr; add #1,r4; mov.l @(0x0C05FCB4),r3; jsr/n @r3; mov.l; jsr/n @r3
    'waveform': _redirect(
        'waveform: title and scrolling waveform after the phase meter',
        [0xE501, 0xE600, 0xBC16, 0x7401, 0xD30F, 0x434B, 0xD30F, 0x434B], 4,
        0x0C0675CC, 'waveform_meter'),
    # 0x0C0C8F80: mov.b @(24,r15),r4; mov.b @(28,r15),r5; mov.l @(page),r13; mov.l @(0x0C0C9048),r3; jsr/n @r3
    'waveform_scroll': _redirect(
        'waveform: views after the phase meter on the INFO rotary (shared c350_info)',
        [0x34F1, 0x4018, 0x35F1, 0x401C, 0xDD2E, 0xD32F, 0x434B], 5,
        0x0C0D664A, 'c350_info_scroll'),
}
