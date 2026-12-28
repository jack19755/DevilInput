#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Lossless static lookup table for Ubuntu. Never opens an input context."""
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from struct import pack

ROOT = Path(__file__).resolve().parents[1]

def compile_index(db_path, out):
    db = sqlite3.connect(db_path.resolve().as_uri()+'?mode=ro&immutable=1', uri=True)
    data = bytearray()
    rows = 0
    try:
        for prefix, payload in db.execute('SELECT prefix,payload FROM lm ORDER BY prefix'):
            support, choices = json.loads(payload)
            if len(prefix)>4 or any(not 0<ord(ch)<65536 for ch in prefix):
                raise ValueError('Bad context length')
            key = sum(ord(ch) << (16*i) for i,ch in enumerate(reversed(prefix)))
            data.extend(pack('<QII', key, support, len(choices)))
            for ch, count in sorted(choices.items()):
                data.extend(pack('<II', ord(ch), count))
            rows += 1
    finally:
        db.close()
    header = b'HSMWNG18'+sha256(db_path.read_bytes()).digest()+sha256(data).digest()
    out.write_bytes(header+data)
    print(rows,'static contexts,',out.stat().st_size,'bytes')

if __name__=='__main__':
    compile_index(ROOT/'language.sqlite', ROOT/'ngram.bin')
