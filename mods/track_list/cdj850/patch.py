# SPDX-License-Identifier: GPL-2.0-or-later
"""track_list on the CDJ-850 MAIN 1.13: BPM, key and match marks in the track lists.

Needs browse, whose routine this is (the same word and symbol as
browse_sort_results): the mod's payload only switches it on. See ../README.md.
"""
from sigpatch import Anchor, PoolRedirect

MODS = {
    'track_list': PoolRedirect(
        what='Prefix track titles with BPM, key and match marks (needs browse)',
        target='main', fw_versions=('1.13',),
        anchor=Anchor(sig=[0x6CD3, 0x3C6C, 0xD75E, 0x470B, 0x64C3, 0x60F0, 0x8801],
                      index=2, literal=True),
        old=0x0C0BABAC, routine='payload:browse_sort_results'),
}
