#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Pin the lexical resources distributed with the IBus adapter."""
from hashlib import sha256
import json
from pathlib import Path
root=Path(__file__).resolve().parents[1]
table=(root/'dictionary.bin').read_bytes()
overlay=(root/'lexical.bin').read_bytes()
vocab=(root/'syllables.json').read_bytes()
if not table.startswith(b'DEVILPY1'+sha256(vocab).digest()) or not overlay.startswith(b'DEVLEX01'+sha256(table).digest()):
    raise ValueError('Mismatched dictionary, reading inventory or Ubuntu overlay')
meta={'format':3,'sha256':{name:sha256((root/name).read_bytes()).hexdigest()
                           for name in ('dictionary.bin','syllables.json','lexical.bin','lattice.bin','characters.json','english.txt')}}
(root/'core.json').write_text(json.dumps(meta,indent=2)+'\n')
