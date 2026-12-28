#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Build the offline deep-paging table without starting an input engine.

Source: ibus-table 1.17.4-2, data/pinyin_table.txt.bz2,
Copyright (c) 2008-2009 Yu Yuwei <acevery@gmail.com>, LGPL-2.1-or-later.
The project's syllables.json supplies the supported spellings and preferred
readings (rime-ice and local vocabulary, documented in NOTICE.md).
The output is a UTF-8 JSON object mapping each spelling to a string of
distinct Han characters. Append unseen characters after the decoder page.
"""
import argparse
import bz2
from hashlib import sha256
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TABLE = Path('/usr/share/ibus-table/data/pinyin_table.txt.bz2')
# Hash the uncompressed text so repacking the same data does not affect builds.
TABLE_SHA256 = '5be9fedaf4a02e56ea7e84956907793b3da4d2ae58110dd439e2c2b135ccc80f'


def characters(table, vocab):
    source = bz2.decompress(table.read_bytes())
    if sha256(source).hexdigest() != TABLE_SHA256:
        raise ValueError(f'Unexpected ibus-table data: {table}')
    native = dict(json.loads(vocab.read_bytes()))
    readings = {py: {} for py in native}
    for line in source.decode('utf-8').splitlines():
        if not line.strip() or line.startswith('#'):
            continue
        char, codes, count = line.split('\t')
        # Stay within the same single UTF-16 unit as dictionary.bin. Skip
        # compatibility glyphs, which may duplicate a unified ideograph.
        if not (0x3400 <= ord(char) <= 0x4DBF or 0x4E00 <= ord(char) <= 0x9FFF):
            continue
        for index, code in enumerate(codes.split()):
            py = code.rstrip('12345')
            if py in readings:
                # Multiple tones can refer to the same untoned spelling.
                readings[py].setdefault(char, (index > 0, -int(count)))

    result = {}
    for py, letters in native.items():
        ranks = readings[py]
        # The system frequency is per character, not per pronunciation.
        # A rare alternate reading of a common character belongs late.
        ordered = sorted(set(letters).union(ranks),
                         key=lambda c: (c not in letters, ranks.get(c, (False, 0)), c))
        result[py] = ''.join(ordered)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--table', type=Path, default=TABLE)
    parser.add_argument('--syllables', type=Path, default=ROOT / 'syllables.json')
    parser.add_argument('--output', type=Path, default=ROOT / 'characters.json')
    args = parser.parse_args()
    result = characters(args.table, args.syllables)
    data = json.dumps(result, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(data)
    letters = ''.join(result.values())
    print(f'{len(result)} syllables, {len(set(letters))} characters, {len(letters)} pairs, '
          f'{len(data)} bytes, sha256 {sha256(data).hexdigest()}')


if __name__ == '__main__':
    main()
