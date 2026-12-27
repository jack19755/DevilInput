#!/usr/bin/python3
"""Train a local research database on the training side of the pinned Mandarin export."""
import argparse
import ctypes as C
from contextlib import closing
import hashlib
from pathlib import Path
import re
import sqlite3
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import tatoeba_eval as evaluation
import train


def examples(rows, simplify=lambda s: s):
    # Same sentence grouping as the homophone test. Exclude its entire test side.
    seen, holdout, corpus = set(), set(), {}
    for row in rows:
        fields = row.split('\t')
        if len(fields) < 3 or fields[1] != 'cmn':
            continue
        text = fields[2]
        key = ''.join(re.findall('[一-鿿]', text))
        if not key or key in seen:
            continue
        seen.add(key)
        normalized = simplify(text)
        grouped = ''.join(re.findall('[一-鿿]', normalized))
        if hashlib.sha256(key.encode()).digest()[0] < 64:
            holdout.add(grouped)
            continue
        # Skip obvious contact details and long numeric strings. This is not
        # an anonymizer. Only process appropriately licensed public material.
        if re.search(r'@|://|www\.|\d{5}', text, re.I):
            continue
        corpus.setdefault(grouped, normalized)
    # Also reject orthographic duplicates of held-out sentences after conversion.
    for key, sentence in corpus.items():
        if key not in holdout:
            yield sentence


def simplified_training(rows):
    so = C.CDLL('libopencc.so.1.1')
    f = evaluation.lp.bind
    ptr, raw = C.c_void_p, C.c_char_p
    start = f(so, 'opencc_open', ptr, raw)
    convert = f(so, 'opencc_convert_utf8', ptr, ptr, raw, C.c_size_t)
    free = f(so, 'opencc_convert_utf8_free', None, ptr)
    close = f(so, 'opencc_close', C.c_int, ptr)
    cc = start(b'/usr/share/opencc/t2s.json')
    if cc in (None, ptr(-1).value):
        raise RuntimeError('System OpenCC t2s is required for this corpus')

    def simplified(sentence):
        encoded = sentence.encode()
        out = convert(cc, encoded, len(encoded))
        if not out:
            raise RuntimeError('Simplification failed')
        try:
            return C.string_at(out).decode()
        finally:
            free(out)

    try:
        yield from examples(rows, simplified)
    finally:
        close(cc)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--fetch', action='store_true')
    group.add_argument('--input', type=Path)
    parser.set_defaults(allow_new_snapshot=False)
    parser.add_argument('--lexicon', required=True, action='append', type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--min-docs', type=int, default=3, help='Minimum unique sentences')
    args = parser.parse_args()
    if args.output.exists():
        parser.error('Output already exists. Specify a new filename.')
    hashes = [hashlib.sha256(path.read_bytes()).hexdigest() for path in args.lexicon]
    rows = evaluation.read_archive(args)
    stats = train.build(args.output, args.lexicon, simplified_training(rows), args.min_docs)
    with closing(sqlite3.connect(args.output)) as db:
        db.execute('CREATE TABLE provenance (name TEXT PRIMARY KEY, value TEXT)')
        db.executemany('INSERT INTO provenance VALUES (?, ?)', [
            ('source', evaluation.URL), ('sha256', evaluation.SHA256),
            ('attribution', 'Tatoeba contributors, https://tatoeba.org/en/downloads, CC BY 2.0 FR'),
            ('unit', 'unique sentence on training side after OpenCC t2s, occurrence counts after segmentation'),
            ('seed_sha256', ' '.join(hashes)),
        ])
        db.commit()
        db.execute('VACUUM')
        assert db.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
    print(stats)


if __name__ == '__main__':
    main()
