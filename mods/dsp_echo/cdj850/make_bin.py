#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Build dsp_dspecho.bin from dsp_dspecho.s: big-endian 24-bit DSP56300 program words.

    python3 mods/dsp_echo/cdj850/make_bin.py            write dsp_dspecho.bin
    python3 mods/dsp_echo/cdj850/make_bin.py --check    fail if the .bin is not what the .s gives

The .s is not assembly for a tool: it is a listing of opcode words (`.word 0x0a22c7, exit`), a `.org`
and labels, one instruction per line with its mnemonic in the comment. A label used as a word is the
DSP program address it stands for; `0x0c0000+exit` adds it to an opcode (short jumps).
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, 'dsp_dspecho.s')
BIN = os.path.join(HERE, 'dsp_dspecho.bin')


def parse(text):
    """(load address, [24-bit words]) of a listing."""
    org, words, labels, fixups = None, [], {}, []
    for line in text.splitlines():
        line = line.split(';', 1)[0].strip()
        if not line:
            continue
        m = re.match(r'(\w+):\s*(.*)$', line)
        if m:
            if org is None:
                raise SystemExit('label before .org')
            labels[m.group(1)] = org + len(words)
            line = m.group(2)
        if not line:
            continue
        op, _, args = line.partition(' ')
        if op == '.org':
            org = int(args, 0)
        elif op == '.word':
            for tok in (t.strip() for t in args.split(',')):
                if re.fullmatch(r'0x[0-9a-fA-F]+|\d+', tok):
                    value = int(tok, 0)
                    if not 0 <= value < 1 << 24:
                        raise SystemExit('%s is not a 24-bit word' % tok)
                    words.append(value)
                else:                       # label, or opcode+label (a jump with a 12-bit address)
                    base, _, name = tok.rpartition('+')
                    fixups.append((len(words), name))
                    words.append(int(base, 0) if base else 0)
        else:
            raise SystemExit('unknown directive %r' % op)
    for at, name in fixups:
        if name not in labels:
            raise SystemExit('unknown label %r' % name)
        words[at] += labels[name]
    if org is None:
        raise SystemExit('no .org')
    return org, words


def build(text=None):
    org, words = parse(open(SRC).read() if text is None else text)
    return b''.join(w.to_bytes(3, 'big') for w in words)


if __name__ == '__main__':
    blob = build()
    if sys.argv[1:] == ['--check']:
        if open(BIN, 'rb').read() != blob:
            raise SystemExit('dsp_dspecho.bin does not match dsp_dspecho.s: run make_bin.py')
        print('dsp_dspecho.bin matches dsp_dspecho.s (%d words)' % (len(blob) // 3))
    else:
        open(BIN, 'wb').write(blob)
        print('wrote %s (%d words)' % (BIN, len(blob) // 3))
