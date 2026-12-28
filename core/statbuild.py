#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compile portable read-only indexes from the unmodified Ubuntu models.

This is a lossless layout change. The SQL word rows retain their original order,
UTF-16 text, syllable lengths, exact counts and double precision features.
Every table has a little-endian count, count+1 relative byte offsets and rows
sorted by key. No training, user directory or evaluation input is involved.
"""
import argparse
from contextlib import closing
from hashlib import sha256
import json
import math
from pathlib import Path
import sqlite3
from struct import pack
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def latin(code):
    if not code.isascii() or not code.isalpha() or not code.islower():
        raise ValueError('Invalid key')
    return pack('<B', len(code)) + code.encode('ascii')


def wide(text):
    encoded = text.encode('utf-16le')
    if not text or len(encoded) != len(text)*2 or '\x00' in text:
        raise ValueError('Unexpected character')
    return pack('<B', len(text)) + encoded


def number(value):
    if not math.isfinite(value):
        raise ValueError('Invalid feature')
    return pack('<d', value)


def words(db):
    for key, blob in db.execute('SELECT code,payload FROM words ORDER BY code'):
        entries = json.loads(blob)
        row = bytearray(latin(key) + pack('<B', len(entries)))
        for text, py, count, role, before, after, skips, anchors in entries:
            parts = py.split()
            if len(text) != len(parts) or ''.join(parts) != key:
                raise ValueError('Pinyin alignment mismatch')
            row.extend(wide(text))
            row.extend(map(len, parts))
            row.extend(pack('<H5B', count, role, len(before), len(after), len(skips), len(anchors)))
            for group in (before, after):
                for cue, n in group.items():
                    row.extend(wide(cue) + pack('<H', n))
            for cue, weight in skips.items():
                row.extend(wide(cue) + number(weight))
            for cue in anchors:
                row.extend(wide(cue))
        yield row


def table(rows):
    data = bytearray()
    offsets = [0]
    for row in rows:
        data.extend(row)
        offsets.append(len(data))
    return pack(f'<I{len(offsets)}I', len(offsets)-1, *offsets) + data


def verified(path, magic, offset):
    data = path.read_bytes()
    digest = sha256(memoryview(data)[offset:]).digest()
    if not data.startswith(magic) or data[offset-32:offset] != digest:
        raise ValueError('Invalid resource: ' + str(path))
    return digest


def build(root, dest):
    db = root/'language.sqlite'
    ngram = root/'ngram.bin'
    digest = sha256(db.read_bytes()).digest()
    if ngram.read_bytes()[8:40] != digest:
        raise ValueError('Mismatched ngram and database')
    body = bytearray(digest)
    body.extend(verified(ngram, b'HSMWNG18', 72))
    body.extend(verified(root/'phrase_prior.bin', b'HSMWpri1', 40))
    english = (root/'english.txt').read_text('ascii').splitlines()
    if sorted(set(english)) != english:
        raise ValueError('Expected sorted English words')
    body.extend(table(latin(key) for key in english))
    chars = json.loads((root/'characters.json').read_bytes())
    body.extend(table(latin(key)+pack('<H',len(row))+row.encode('utf-16le')
                      for key, row in sorted(chars.items())))
    usage = json.loads((root/'usage.json').read_bytes())
    if usage.get('format') != 1 or 'bias' not in usage['weights']:
        raise ValueError('Invalid usage model')
    body.extend(table(wide(key)+number(w) for key, w in sorted(usage['weights'].items())))
    with closing(sqlite3.connect(db.resolve().as_uri()+'?mode=ro&immutable=1', uri=True)) as con:
        con.execute('PRAGMA trusted_schema=OFF')
        if con.execute('PRAGMA user_version').fetchone()[0] != 12:
            raise ValueError('Incompatible word model')
        body.extend(table(words(con)))
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as tmp:
        tmp.write(b'DEVSTA21'+sha256(body).digest())
        tmp.write(body)
    Path(tmp.name).replace(dest)
    print(dest.name, len(body)+40, 'bytes')


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--models',type=Path,default=ROOT)
    ap.add_argument('--output',type=Path,required=True)
    args=ap.parse_args()
    build(args.models, args.output)
