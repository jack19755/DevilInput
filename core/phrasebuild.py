#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compile the shared phrase and mixed-initial vocabulary into C++ constants."""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]


def literal(text):
    if not text or any(not 0x3400 <= ord(ch) <= 0x9fff for ch in text):
        raise ValueError(f'Unexpected phrase or cue {text!r}')
    return 'L' + json.dumps(text, ensure_ascii=False)


def build(root, target):
    inventory = json.loads((root / 'syllables.json').read_bytes())
    ids = {sound: i for i, (sound, _) in enumerate(inventory, 1)}
    rows = []
    # Preserve input order: the correction model breaks equal scores in
    # insertion order. The phrase ranker separately adds local topic hints.
    for word, reading, cues in json.loads((root / 'noisy.json').read_bytes())['terms']:
        sounds = reading.split()
        if (not 2 <= len(word) == len(sounds) <= 8 or
                any(ch not in inventory[ids[py]-1][1] for ch, py in zip(word, sounds))):
            raise ValueError(f'Unaligned phrase {word}')
        py = ','.join(str(ids[p]) for p in sounds)
        hints = ','.join(literal(cue) for cue in cues)
        rows.append(f'{{{literal(word)},{{{py}}},{{{hints}}}}},')
    data = ('\n'.join(rows)+'\n').encode('utf-8')
    if not target.exists() or target.read_bytes() != data:
        target.write_bytes(data)


if __name__ == '__main__':
    build(ROOT, Path(sys.argv[1]))
