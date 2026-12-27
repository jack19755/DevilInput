#!/usr/bin/python3
"""Offline integrity and split checks for the pinned technical corpus."""
import hashlib
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
HASHES = {
    'tech.train.txt': 'ac51d00f1ccb366d387a0ba58f701dcfcd27fe75cc3281540a021ef39e3b7b88',
    'tech.dev.txt': 'd60910e73699b18219e84aa4d0724c95d0d290da34c58163f0eb32c68924bab4',
    'tech.test.txt': '8811148a8475674e4006bbffd69a1893fc69cbe12dd685d46cc8ccee415370df',
    'tech.terms.tsv': '2cd81e1230d1712f1f9394c4081a3bab33fd6e16a3e17668c2f9984a63ad617d',
}


def verify(directory):
    seen, terms = set(), set()
    for name, expected in HASHES.items():
        raw = (directory / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != expected:
            raise ValueError(f'{name} differs from the reference build')
        lines = raw.decode().splitlines()
        for n, line in enumerate(lines, 1):
            if name.endswith('.tsv'):
                if not re.fullmatch(r'[一-鿿]{2,12}\t[0-9]+', line):
                    raise ValueError(f'{name} invalid format at {n}')
                term = line.partition('\t')[0]
                if term in terms:
                    raise ValueError('Duplicate term')
                terms.add(term)
            else:
                key = ''.join(re.findall('[一-鿿]', line))
                if key in seen or len(key) < 6:
                    raise ValueError(f'{name} duplicate/short at {n}')
                if re.search(r'(?i)\d{5}|http|www\.|@|[\x00-\x1f]', line):
                    raise ValueError(f'{name} disallowed pattern at {n}')
                seen.add(key)
        print(f'OK  {name}  {len(lines):,}')
    print(f'{len(seen):,} distinct Han sequences and {len(terms):,} unique IT entries')


if __name__ == '__main__':
    verify(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / 'build/corpus')
